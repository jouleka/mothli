export type PositionSyncState =
  | "idle"
  | "pending"
  | "saving"
  | "queued"
  | "saved"
  | "conflict"
  | "error";

export type PendingPosition = {
  cfi: string;
  offset: number;
  completedChapter: number;
  positionEpoch: number;
};
/** "kept": the server answered and kept newer progress (another device's), which already covers
 * this page; shown as a conflict ("Newer progress kept") but the position is settled. "conflict":
 * the report belongs to a pass or version the server no longer has; not confirmed. */
type DeliveryResult = "saved" | "kept" | "conflict" | "queued" | void | undefined;

/** A write handed to `put`: which report, in which generation, whether it is the Finish book
 * affirmation, whether `put` has answered it (the server or the outbox has it) and whether it has
 * settled either way. */
type ActiveWrite = {
  report: PendingPosition; generation: number; completing: boolean; answered: boolean; settled: boolean;
  /** Run once it settles (`restore` decides then whether it was lost). */
  whenSettled?: () => void;
};

/** What `cancel` discarded, so that a reset the server refuses can hand it back (`restore`). */
export type CancelledPositions = {
  pending: PendingPosition | null;
  completion: PendingPosition | null;
  /** The write in flight when cancelled; its outcome is ignored from then on. */
  inFlight: ActiveWrite | null;
};

/**
 * A serialized, debounced position outbox. Failed network deliveries remain queued and retry with
 * bounded backoff; a newer relocation replaces an older queued relocation without allowing two
 * writes to race each other.
 */
export class PositionReporter {
  private timer: ReturnType<typeof setTimeout> | undefined;
  private pending: PendingPosition | null = null;
  private completion: PendingPosition | null = null;
  private inFlight = false;
  private active: ActiveWrite | null = null;
  private delivery: Promise<void> | null = null;
  private deliveryFailure: Error | null = null;
  private retryAttempt = 0;
  private generation = 0;
  private closed = false;

  constructor(
    private readonly put: (
      cfi: string,
      offset: number,
      completedChapter: number,
      positionEpoch: number,
    ) => DeliveryResult | Promise<DeliveryResult>,
    private readonly delayMs = 700,
    private readonly onState: (state: PositionSyncState) => void = () => {},
    private readonly shouldRetry: (error: unknown) => boolean = () => true,
  ) {}

  schedule(
    cfi: string,
    offset: number,
    completedChapter = 0,
    positionEpoch = 0,
  ): void {
    if (this.closed) return;
    this.pending = { cfi, offset, completedChapter, positionEpoch };
    clearTimeout(this.timer);
    this.onState(this.inFlight ? "queued" : "pending");
    this.timer = setTimeout(() => void this.fire(), this.delayMs);
  }

  /** An explicit final-page affirmation must survive later relocations and network retries. */
  complete(
    cfi: string,
    offset: number,
    completedChapter: number,
    positionEpoch = 0,
  ): void {
    if (this.closed) return;
    this.pending = null;
    this.completion = { cfi, offset, completedChapter, positionEpoch };
    clearTimeout(this.timer);
    this.onState(this.inFlight ? "queued" : "pending");
    void this.fire();
  }

  /** Deliver the pending report now. The keepalive fetch itself may outlive page teardown. */
  flush(): void {
    if ((this.pending || this.completion) && !this.closed) void this.fire();
  }

  /** A page-source confirmation must follow the position PUT that admits its chapter. */
  async flushAndWait(): Promise<void> {
    const generation = this.generation;
    while (!this.closed && generation === this.generation) {
      if (!this.inFlight && !this.pending && !this.completion) {
        if (this.deliveryFailure) throw this.deliveryFailure;
        return;
      }
      await this.fire();
      if (this.closed || generation !== this.generation)
        throw new Error("The reading pass changed while saving its position.");
      if (this.deliveryFailure) throw this.deliveryFailure;
      // A newer relocation may have arrived during the PUT. Drain that report too;
      // waiting for only the original request could authorize an outdated page.
    }
    throw new Error("The reading position reporter is no longer active.");
  }

  /** Persist both the high-water affirmation and the newest cursor before page teardown. */
  retain(persist: (report: Readonly<PendingPosition>) => void): void {
    if (this.closed) return;
    if (this.active?.generation === this.generation) persist(this.active.report);
    if (this.completion) persist(this.completion);
    if (this.pending) persist(this.pending);
  }

  /** A durable successor waits for the current PUT, rather than racing its older cursor. */
  drainAndDispose(
    persist: (report: Readonly<PendingPosition>) => void,
  ): Promise<void> {
    let retentionFailed = false;
    let retentionError: unknown;
    try {
      this.retain(persist);
    } catch (error) {
      retentionFailed = true;
      retentionError = error;
    }
    this.flush();
    const delivery = this.delivery;
    this.dispose();
    const drained = delivery ?? Promise.resolve();
    // Storage may be full or unavailable. Teardown must still stop timers and release the view;
    // report retention failure asynchronously after the best-effort live write has settled.
    return retentionFailed ? drained.then(() => { throw retentionError; }) : drained;
  }

  /** Retry a retained failure immediately, notably after the browser's `online` event. */
  retry(): void {
    if ((!this.pending && !this.completion) || this.closed || this.inFlight)
      return;
    clearTimeout(this.timer);
    this.retryAttempt = 0;
    this.onState("pending");
    this.timer = setTimeout(() => void this.fire(), 0);
  }

  /** Discard pre-reset work and invalidate the result of a write already in flight. Returns what
   * was discarded, for `restore`. */
  cancel(): CancelledPositions {
    const cancelled: CancelledPositions = {
      pending: this.pending,
      completion: this.completion,
      inFlight: this.active?.generation === this.generation ? this.active : null,
    };
    this.generation += 1;
    this.deliveryFailure = null;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.pending = null;
    this.completion = null;
    this.retryAttempt = 0;
    this.onState("idle");
    return cancelled;
  }

  /** Take back what `cancel` discarded, when the reset it was cancelled for did not happen (the
   * server refused it): the Finish book affirmation, then the newest cursor, as if they had never
   * left. A write that was in flight is taken back only if it failed (`put` threw): once cancelled
   * its failure was ignored, so it would be lost; one the server or the outbox answered is not sent
   * twice. Still in flight, it is decided when it settles. */
  restore(cancelled: CancelledPositions): void {
    if (this.closed) return;
    const takeBack = (completion: PendingPosition | null, pending: PendingPosition | null) => {
      if (completion)
        this.complete(completion.cfi, completion.offset, completion.completedChapter, completion.positionEpoch);
      if (pending)
        this.schedule(pending.cfi, pending.offset, pending.completedChapter, pending.positionEpoch);
    };
    const { inFlight } = cancelled;
    if (inFlight && !inFlight.settled) {
      takeBack(cancelled.completion, cancelled.pending);
      inFlight.whenSettled = () => {
        if (inFlight.answered || this.closed) return;
        // Failed while set aside: back in the queue, behind nothing newer (sent as it settles).
        if (inFlight.completing) this.completion ??= inFlight.report;
        else this.pending ??= inFlight.report;
        this.onState("pending");
      };
      return;
    }
    const failed = inFlight && !inFlight.answered ? inFlight : null;
    takeBack(
      cancelled.completion ?? (failed?.completing ? failed.report : null),
      cancelled.pending ?? (failed && !failed.completing ? failed.report : null),
    );
  }

  /** Stop timers after an unmount while allowing a flush's already-started keepalive fetch to run. */
  dispose(): void {
    this.cancel();
    this.closed = true;
  }

  private fire(): Promise<void> {
    clearTimeout(this.timer);
    this.timer = undefined;
    if (this.closed || this.inFlight || (!this.pending && !this.completion))
      return this.delivery ?? Promise.resolve();
    const completing = this.completion !== null;
    const report = this.completion ?? this.pending!;
    if (completing) this.completion = null;
    else this.pending = null;
    this.inFlight = true;
    this.deliveryFailure = null;
    const generation = this.generation;
    const active: ActiveWrite = { report, generation, completing, answered: false, settled: false };
    this.active = active;
    this.onState("saving");
    this.delivery = this.deliver(report, completing, generation, active);
    return this.delivery;
  }

  private async deliver(
    report: PendingPosition,
    completing: boolean,
    generation: number,
    active: ActiveWrite,
  ): Promise<void> {
    try {
      const result = await this.put(
        report.cfi,
        report.offset,
        report.completedChapter,
        report.positionEpoch,
      );
      active.answered = true;
      if (generation !== this.generation || this.closed) return;
      if (result === "queued" || result === "conflict")
        this.deliveryFailure = new Error("The reading position has not been confirmed by the server.");
      this.retryAttempt = 0;
      if (this.pending || this.completion) {
        this.onState("pending");
        this.timer = setTimeout(() => void this.fire(), 0);
      } else {
        this.onState(
          result === "conflict" || result === "kept"
            ? "conflict"
            : result === "queued"
              ? "queued"
              : "saved",
        );
      }
    } catch (error) {
      if (generation !== this.generation || this.closed) return;
      this.deliveryFailure = error instanceof Error ? error : new Error("The reading position could not be confirmed.");
      // A newer relocation is more representative than the failed one; otherwise retain the failure.
      if (completing) this.completion ??= report;
      else this.pending ??= report;
      if (!this.shouldRetry(error)) {
        this.onState("error");
        return;
      }
      const retryMs = Math.min(1_000 * 2 ** this.retryAttempt, 30_000);
      this.retryAttempt += 1;
      this.onState("queued");
      this.timer = setTimeout(() => void this.fire(), retryMs);
    } finally {
      this.inFlight = false;
      this.active = null;
      this.delivery = null;
      active.settled = true;
      active.whenSettled?.();
      // A reset can schedule a new pass while the old request is settling. Its epoch stays bound
      // to that pass, and the physical writes remain serialized even across cancel().
      if (
        !this.closed && generation !== this.generation && (this.pending || this.completion)
      )
        this.timer = setTimeout(() => void this.fire(), 0);
    }
  }
}
