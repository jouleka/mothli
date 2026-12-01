/** The native end of the reader bridge (reader-webview.md 3.1, 3.5): what the mobile app runs to
 * talk to the host page, given only a transport. It
 * - accepts one `hello` per page instance, checks the protocol major, and answers with `init`
 *   carrying a fresh `nativeKey` (1.8 layer 4);
 * - validates every page message (`protocol.ts`), drops any without the page's key, and breaks the
 *   instance on a flood (more than 500 messages a second) or on 20 rejected messages in a minute;
 * - processes page messages strictly in `seq` order through a reorder buffer, acknowledges them
 *   (`ackThrough` every 250 ms or 32 messages), asks for a `replay` when a gap stays open 300 ms,
 *   and breaks the instance when the page's ring cannot fill it within 2 s of that first request;
 * - numbers every command (`cseq`), awaits acknowledgements and replies with timeouts (3 s
 *   `anchors`, 10 s `sceneCfi`, 5 s others: a timeout rejects with `PageUnavailable` and leaves the
 *   instance alone), and rejects everything pending with `PageUnavailable` when the instance breaks
 *   or the page process is gone;
 * - gives the reading session the page's anchors as an `AnchorSource` that resolves once every
 *   earlier page message has been processed (`drainThrough`, 3.5 step 3a).
 *
 * No DOM, no network, no storage: it bundles anywhere (Metro/Hermes, Node). */
import {
  COMMAND_REPLY, ERROR_CODES, KEY_BYTES, LIMITS, PageUnavailable, PROTOCOL_V, READER_PROTOCOL,
  REQUEST_REPLIES, SEQUENCING, TIMEOUTS, base64url, parsePageMessage, replyPayload, sameKey,
  type CommandPayload, type CommandType, type EventPayload, type EventType, type NativeRefusal, type PageEnvelope, type PageMessage, type PageRequest,
  type PageRequestReply, type ReadAnchor, type ReplyPayload,
} from "./protocol";

/** How native code reaches the page: `__mothliDeliver(json)` in the main frame (1.3). */
export interface ReaderTransport {
  send(json: string): void;
}
export interface ClientClock {
  now(): number;
  setTimeout(callback: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}
export type HelloPayload = EventPayload<"hello">;
/** A page event, in `seq` order. */
export type PageEventListener = <T extends EventType>(type: T, payload: EventPayload<T>, seq: number) => void;

export type ClientOptions = {
  transport: ReaderTransport;
  init: CommandPayload<"init">;
  /** Secure random bytes (Hermes: `expo-crypto`'s `getRandomValues`). */
  randomBytes?: (length: number) => Uint8Array;
  clock?: ClientClock;
  /** Every page event, in `seq` order, once validated. */
  onEvent?: <T extends EventType>(type: T, payload: EventPayload<T>, seq: number) => void;
  /** A page instance said hello and was answered (`init` sent). */
  onInstance?: (instance: string, hello: HelloPayload) => void;
  /** The page speaks another protocol major: "this reader needs an app update" (3.1 rule 7). */
  onIncompatible?: (hello: HelloPayload) => void;
  /** The instance is broken: remount the page (3.1 rule 3, 5.10). */
  onBroken?: (why: string) => void;
  /** Page requests: only the iOS bridge fallback's `readBytes` (2.3). */
  onReadBytes?: (payload: PageRequest["payload"]) => Promise<PageRequestReply["readBytes"]>;
  /** A rejected page message (counted; the reason is for logs). */
  onRejected?: (reason: string) => void;
  /** A message of the live page, in its place in `seq` order, whose content failed the schema: it
   * is dropped (see `INDISPENSABLE`). The reason names the path that failed. */
  onInvalid?: (notice: InvalidNotice) => void;
};

export type InvalidNotice = { seq: number; kind: "event" | "request" | "reply"; type: string | null; reason: string };
/** A numbered page message whose content failed the schema, held in its place in `seq` order. */
type InvalidMessage = { kind: "invalid"; seq: number; of: PageEnvelope["kind"]; type: string | null; id: string | null; reason: string };

/** Events the reading session cannot go on without: an invalid one breaks the instance at once,
 * with its cause (the host remounts the page and restores the book). Any other invalid event is
 * dropped and reported (`onInvalid`): a later one of its kind supersedes it (a relocation, a
 * selection), or it only informs (a log). */
const INDISPENSABLE: ReadonlySet<string> = new Set<EventType>([
  "opened", // the section map and contents: the book cannot be placed or reported without them
  "ready", // the open waits for it
  "converted", // a chunk of the book being imported
  "resend", // the page's request to repair native's commands
]);

export type Ack<T extends CommandType> = { watermark: number; seq: number; payload: T extends keyof ReplyPayload ? ReplyPayload[T] : Record<string, never> };

type Pending = { type: CommandType; resolve: (reply: { watermark: number; seq: number; payload: unknown }) => void; reject: (error: Error) => void; timer: unknown };
/** Commands kept to send again when the page reports a gap (the page keeps 512 messages too). */
const SENT_KEPT = 512;

const realClock: ClientClock = {
  now: () => Date.now(),
  setTimeout: (callback, ms) => setTimeout(callback, ms),
  clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};
function defaultRandom(length: number): Uint8Array {
  const crypto = (globalThis as { crypto?: { getRandomValues?: (array: Uint8Array) => Uint8Array } }).crypto;
  if (!crypto?.getRandomValues) throw new Error("No secure random source: pass randomBytes.");
  return crypto.getRandomValues(new Uint8Array(length));
}

export type ClientState = "waiting" | "live" | "broken" | "incompatible";

export class ReaderHostClient {
  state: ClientState = "waiting";
  instance: string | null = null;
  /** Counters for tests and logs. */
  readonly stats = {
    received: 0, processed: 0, duplicates: 0, rejected: 0, invalid: 0, replays: 0, maxBuffered: 0, resent: 0, reboots: 0,
    /** Native's refusals (`nativeRefused`), by reason. */
    refused: { notMainFrame: 0, notString: 0, tooLong: 0 },
  };
  private pageKey: string | null = null;
  private nativeKey: string | null = null;
  private cseq = 0;
  private nextSeq = 1;
  private readonly buffer = new Map<number, PageMessage | InvalidMessage>();
  private readonly pending = new Map<string, Pending>();
  /** cseq -> the command as sent, for `resend` (review S1). */
  private readonly sent = new Map<number, string>();
  /** A new page's hello waiting on whether the live page still answers (review S2). */
  private rebootCandidate: { instance: string; key: string; hello: HelloPayload } | null = null;
  private drainWaiters: { through: number; resolve: () => void; reject: (error: Error) => void }[] = [];
  private gapTimer: unknown = null;
  /** The open gap: when its timer was due, when its first replay was asked for (null until then),
   * how many replays were asked, and whether a stall of this thread has been forgiven. */
  private gap = { due: 0, firstReplay: null as number | null, replays: 0, stallForgiven: false };
  private ackTimer: unknown = null;
  private sinceAck = 0;
  private second = { start: 0, count: 0 };
  private rejections: number[] = [];
  private brokenWhy: string | null = null;
  private readonly clock: ClientClock;
  private readonly random: (length: number) => Uint8Array;
  private readonly listeners = new Set<PageEventListener>();

  constructor(private readonly options: ClientOptions) {
    this.clock = options.clock ?? realClock;
    this.random = options.randomBytes ?? defaultRandom;
  }

  /** Listen to every page event in `seq` order (besides `options.onEvent`); returns the unsubscribe. */
  on(listener: PageEventListener): () => void {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  }

  /** Everything the page posts (the module's `onPageMessage`, main frame only). */
  receive(raw: unknown): void {
    const now = this.clock.now();
    if (now - this.second.start >= 1000) this.second = { start: now, count: 0 };
    if (++this.second.count > LIMITS.messagesPerSecond && this.state === "live") {
      this.breakInstance(`more than ${LIMITS.messagesPerSecond} messages in a second`);
      return;
    }
    const parsed = parsePageMessage(raw);
    if (!parsed.ok) {
      if ("envelope" in parsed && this.takeInvalid(parsed.envelope, parsed.reason)) return;
      return this.reject(parsed.reason);
    }
    const m = parsed.message;
    if (m.instance !== this.instance) {
      // A new instance: only its hello (seq 1). While one is live, a page that reloaded without
      // native noticing (review S2) and a forged second page look the same; the live one is asked
      // (`ping`): if it answers, the newcomer is refused, and if it does not, it is gone and the
      // newcomer is the reader's page.
      if (m.kind !== "event" || m.type !== "hello" || m.seq !== 1) return this.reject("first message is not hello");
      if (this.state === "live") return this.considerReboot(m.instance, m.key, m.payload as HelloPayload);
      if (this.state === "incompatible") return this.reject(`message from another instance ${m.instance}`);
      this.adopt(m.instance, m.key, m.payload as HelloPayload);
      return;
    }
    if (this.state !== "live" || !this.pageKey || !sameKey(m.key, this.pageKey)) return this.reject("wrong key");
    this.stats.received += 1;
    if (m.seq < this.nextSeq || this.buffer.has(m.seq)) {
      this.stats.duplicates += 1;
      // The page sends what it thinks native lacks; say again how far native is.
      if (this.ackTimer === null) this.ackTimer = this.clock.setTimeout(() => { this.ackTimer = null; this.ack(); }, SEQUENCING.ackEveryMs);
      return;
    }
    this.buffer.set(m.seq, m);
    this.stats.maxBuffered = Math.max(this.stats.maxBuffered, this.buffer.size);
    this.drain();
  }

  /** An acknowledged command: resolves with the page's watermark once applied. */
  command<T extends CommandType>(type: T, payload: CommandPayload<T>, timeoutMs: number = TIMEOUTS.default): Promise<Ack<T>> {
    return this.send(type, payload, timeoutMs) as Promise<Ack<T>>;
  }

  /** A request answered with a value (`anchors`, `search`, `sceneCfi`, `ping`, `convert`). */
  request<T extends CommandType>(type: T, payload: CommandPayload<T>, timeoutMs?: number): Promise<Ack<T>> {
    const ms = timeoutMs ?? (type === "anchors" ? TIMEOUTS.anchors : type === "sceneCfi" ? TIMEOUTS.sceneCfi : TIMEOUTS.default);
    return this.send(type, payload, ms) as Promise<Ack<T>>;
  }

  /** A command nobody answers (`speechEvent`, `cancelSearch`). */
  notify<T extends CommandType>(type: T, payload: CommandPayload<T>): void {
    if (COMMAND_REPLY[type] !== "none") throw new Error(`${type} is answered: use command or request.`);
    if (this.state === "live") this.post({ kind: "command", type, payload });
  }

  /** Resolves once every page message up to `seq` has been processed (3.5 step 3a). */
  drainThrough(seq: number): Promise<void> {
    if (this.nextSeq - 1 >= seq) return Promise.resolve();
    if (this.state !== "live") return Promise.reject(new PageUnavailable(this.brokenWhy ?? "no page"));
    return new Promise((resolve, reject) => this.drainWaiters.push({ through: seq, resolve, reject }));
  }

  /** The page's anchor at an edge of the page on screen, for the session's barrier (3.5 step 3):
   * the page answers once it is not navigating; the reply is processed in `seq` order, so every
   * relocation the page emitted before answering has been run by then. */
  anchors(edge: "start" | "end"): Promise<{ anchor: ReadAnchor | null; drained: Promise<void> }> {
    return this.request("anchors", { edge }).then((reply) => ({
      anchor: reply.payload.anchor,
      drained: this.drainThrough(reply.watermark),
    }));
  }

  /** Native refused something posted to it, before `receive` (see `NativeRefusal`). None of it
   * comes from the page's own code: the page posts only from the main frame, only strings, and
   * never one over the limit (it sends a short stand-in under the same seq, `pageChannel.ts`). So
   * none breaks the instance at once (reader-view module review, F1: a script in a book frame can
   * post through the main frame's handler). `notMainFrame` is only recorded: the page cannot cause
   * it, and a book frame posting through its own handler reaches nothing. `notString` and `tooLong`
   * arrive as main-frame posts and count as rejected messages, like any junk posted through the
   * main frame's handler, toward the per-minute limit. */
  nativeRefused(notice: NativeRefusal): void {
    this.stats.refused[notice.reason] += 1;
    if (notice.reason === "notMainFrame") return;
    this.reject(`native refused a page message: ${notice.reason}, ${notice.chars} characters`);
  }

  /** The page's process is gone (`onProcessGone`), or native gave up on it. */
  pageGone(why = "page process gone"): void {
    this.breakInstance(why);
  }

  /** The last page message processed. */
  get processedThrough(): number {
    return this.nextSeq - 1;
  }

  // -------------------------------------------------------------------------------------------

  private adopt(instance: string, pageKey: string, hello: HelloPayload): void {
    this.reset();
    this.instance = instance;
    this.pageKey = pageKey;
    if (hello.protocol.major !== READER_PROTOCOL.major) {
      this.state = "incompatible";
      this.options.onIncompatible?.(hello);
      return;
    }
    this.state = "live";
    this.nativeKey = base64url(this.random(KEY_BYTES));
    this.nextSeq = 2; // hello was seq 1
    this.stats.received += 1;
    this.stats.processed += 1;
    // `init` is the one command whose key is the newly announced nativeKey.
    void this.command("init", this.options.init).catch(() => {});
    this.options.onInstance?.(instance, hello);
    this.emitEvent("hello", hello, 1);
  }

  private considerReboot(instance: string, key: string, hello: HelloPayload): void {
    const probing = this.rebootCandidate !== null;
    this.rebootCandidate = { instance, key, hello };
    if (probing) return;
    this.send("ping", {}, TIMEOUTS.rebootProbe, false).then(
      () => {
        this.rebootCandidate = null;
        this.reject(`a second page (${instance}) said hello while the reader's page answers`);
      },
      () => {
        const candidate = this.rebootCandidate;
        this.rebootCandidate = null;
        // Not `onBroken`: the host learns of the new page through `onInstance` and restores the
        // book into it; nothing is to be remounted.
        if (this.state === "live") this.breakInstance("the page reloaded without notice", false);
        if (candidate && this.state === "broken") {
          this.stats.reboots += 1;
          this.adopt(candidate.instance, candidate.key, candidate.hello);
        }
      },
    );
  }

  /** A message whose envelope names the live page, with its key, and whose content failed the
   * schema: its seq counts as received, so it never leaves a gap (replaying it would only bring the
   * same invalid message). It is still a rejected message for the flood limit. Anything else that
   * fails (no key, wrong key, another instance, no sound envelope) is dropped and counted, as before. */
  private takeInvalid(envelope: PageEnvelope, reason: string): boolean {
    if (envelope.instance !== this.instance || this.state !== "live" || !this.pageKey || !sameKey(envelope.key, this.pageKey)) return false;
    this.reject(`invalid ${envelope.type ?? envelope.kind} at seq ${envelope.seq}: ${reason}`);
    if (this.state !== "live") return true;
    this.stats.received += 1;
    if (envelope.seq < this.nextSeq || this.buffer.has(envelope.seq)) {
      this.stats.duplicates += 1;
      return true;
    }
    this.buffer.set(envelope.seq, { kind: "invalid", seq: envelope.seq, of: envelope.kind, type: envelope.type, id: envelope.id, reason });
    this.stats.maxBuffered = Math.max(this.stats.maxBuffered, this.buffer.size);
    this.drain();
    return true;
  }

  /** Its turn in `seq` order: a reply fails its command, a request is refused, an event is reported,
   * and an indispensable event breaks the instance with its cause. */
  private dispatchInvalid(m: InvalidMessage): void {
    this.stats.invalid += 1;
    this.options.onInvalid?.({ seq: m.seq, kind: m.of, type: m.type, reason: m.reason });
    if (m.of === "reply") {
      const pending = m.id ? this.pending.get(m.id) : undefined;
      if (!pending || !m.id) return;
      this.pending.delete(m.id);
      this.clock.clearTimeout(pending.timer);
      pending.reject(Object.assign(new Error(`the page's reply to ${pending.type} was invalid: ${m.reason}`), { code: ERROR_CODES.invalidMessage }));
      return;
    }
    if (m.of === "request") {
      if (m.id) this.post({ kind: "reply", id: m.id, ok: false, error: { code: ERROR_CODES.invalid, message: m.reason.slice(0, 400) } });
      return;
    }
    if (m.type && INDISPENSABLE.has(m.type)) this.breakInstance(`the page sent an invalid ${m.type} (seq ${m.seq}): ${m.reason}`);
  }

  /** Send again every kept command from `fromCseq` on, the same strings: the page drops what it
   * already applied (`cseq` order) and fills its gap with the rest. */
  private resend(fromCseq: number): void {
    if (this.state !== "live") return;
    if (!this.sent.has(fromCseq)) {
      if (fromCseq > this.cseq) return;
      this.breakInstance(`command ${fromCseq} was lost and is no longer kept`);
      return;
    }
    for (let cseq = fromCseq; cseq <= this.cseq; cseq += 1) {
      const json = this.sent.get(cseq);
      if (json === undefined) continue;
      this.stats.resent += 1;
      this.options.transport.send(json);
    }
  }

  private reset(): void {
    this.sent.clear();
    this.clearTimers();
    this.buffer.clear();
    this.drainWaiters = [];
    this.cseq = 0;
    this.nextSeq = 1;
    this.sinceAck = 0;
    this.brokenWhy = null;
    this.rejections = [];
    this.pageKey = null;
    this.nativeKey = null;
  }

  private reject(reason: string): void {
    this.stats.rejected += 1;
    this.options.onRejected?.(reason);
    const now = this.clock.now();
    this.rejections = this.rejections.filter((at) => now - at < 60_000);
    this.rejections.push(now);
    if (this.rejections.length > LIMITS.rejectedPerMinute && this.state === "live")
      this.breakInstance(`more than ${LIMITS.rejectedPerMinute} rejected messages in a minute`);
  }

  private drain(): void {
    while (this.buffer.has(this.nextSeq)) {
      const m = this.buffer.get(this.nextSeq)!;
      this.buffer.delete(this.nextSeq);
      this.nextSeq += 1;
      this.stats.processed += 1;
      this.dispatch(m);
      if (this.state !== "live") return;
      if (++this.sinceAck >= SEQUENCING.ackEveryMessages) this.ack();
    }
    const through = this.nextSeq - 1;
    const ready = this.drainWaiters.filter((waiter) => waiter.through <= through);
    this.drainWaiters = this.drainWaiters.filter((waiter) => waiter.through > through);
    for (const waiter of ready) waiter.resolve();
    if (this.buffer.size && this.gapTimer === null) {
      this.gap = { due: this.clock.now() + SEQUENCING.gapReplayMs, firstReplay: null, replays: 0, stallForgiven: false };
      this.gapTimer = this.clock.setTimeout(() => this.onGap(), SEQUENCING.gapReplayMs);
    } else if (!this.buffer.size && this.gapTimer !== null) {
      this.clock.clearTimeout(this.gapTimer);
      this.gapTimer = null;
    }
    if (this.ackTimer === null && this.sinceAck > 0)
      this.ackTimer = this.clock.setTimeout(() => { this.ackTimer = null; this.ack(); }, SEQUENCING.ackEveryMs);
  }

  /** The deadline counts from the first replay request, not from when the gap was seen: until the
   * client has asked, the page has had no chance to fill it. A timer that fires `stallMs` or more
   * after it was due shows this thread stalled (a busy JS thread, a debugger, a dev reload); the
   * deadline then starts again, once per gap, so a stall alone never breaks the instance (review of
   * the reader-view module, finding (c), cause (i)). */
  private onGap(): void {
    this.gapTimer = null;
    if (!this.buffer.size || this.state !== "live") return;
    const now = this.clock.now();
    if (now - this.gap.due >= SEQUENCING.stallMs && !this.gap.stallForgiven) {
      this.gap.stallForgiven = true;
      this.gap.firstReplay = null;
    }
    if (this.gap.firstReplay !== null && now - this.gap.firstReplay >= SEQUENCING.gapBreakMs) {
      this.breakInstance(`gap at seq ${this.nextSeq} not repaired in ${SEQUENCING.gapBreakMs} ms `
        + `(${this.gap.replays} replay requests${this.gap.stallForgiven ? "; a stall of the client's thread was forgiven" : ""})`);
      return;
    }
    this.gap.firstReplay ??= now;
    this.gap.replays += 1;
    this.stats.replays += 1;
    this.post({ kind: "command", type: "replay", payload: { fromSeq: this.nextSeq } });
    this.gap.due = now + SEQUENCING.gapReplayMs;
    this.gapTimer = this.clock.setTimeout(() => this.onGap(), SEQUENCING.gapReplayMs);
  }

  private ack(): void {
    this.sinceAck = 0;
    if (this.ackTimer !== null) {
      this.clock.clearTimeout(this.ackTimer);
      this.ackTimer = null;
    }
    if (this.state === "live") this.post({ kind: "command", type: "ackThrough", payload: { seq: this.nextSeq - 1 } });
  }

  private dispatch(m: PageMessage | InvalidMessage): void {
    if (m.kind === "invalid") return this.dispatchInvalid(m);
    if (m.kind === "reply") {
      const pending = this.pending.get(m.id);
      if (!pending) return; // answered after its timeout: nothing waits for it any more
      this.pending.delete(m.id);
      this.clock.clearTimeout(pending.timer);
      if (!m.ok) {
        pending.reject(m.error.code === ERROR_CODES.pageUnavailable ? new PageUnavailable(m.error.message) : Object.assign(new Error(m.error.message), { code: m.error.code }));
        return;
      }
      try {
        const payload = replyPayload(pending.type)(m.payload, "$.payload");
        pending.resolve({ watermark: m.watermark, seq: m.seq, payload });
      } catch (error) {
        // Its seq is processed (no gap); the command fails with the path, as an invalid message
        // with a sound envelope does (`dispatchInvalid`).
        const reason = (error as Error).message;
        this.reject(`reply to ${pending.type}: ${reason}`);
        this.stats.invalid += 1;
        this.options.onInvalid?.({ seq: m.seq, kind: "reply", type: null, reason });
        pending.reject(Object.assign(new Error(`the page's reply to ${pending.type} was invalid: ${reason}`), { code: ERROR_CODES.invalidMessage }));
      }
      return;
    }
    if (m.kind === "request") {
      const id = m.id;
      const handler = this.options.onReadBytes;
      const answer = handler
        ? handler(m.payload as PageRequest["payload"]).then((value) => REQUEST_REPLIES.readBytes(value, "$"))
        : Promise.reject(new Error("readBytes is not served here"));
      answer.then(
        (payload) => this.post({ kind: "reply", id, ok: true, payload }),
        (error) => this.post({ kind: "reply", id, ok: false, error: { code: ERROR_CODES.failed, message: String((error as Error)?.message ?? error).slice(0, 400) } }),
      );
      return;
    }
    if (m.type === "resend") this.resend((m.payload as EventPayload<"resend">).fromCseq);
    this.emitEvent(m.type, m.payload, m.seq);
  }

  private emitEvent(type: EventType, payload: unknown, seq: number): void {
    this.options.onEvent?.(type, payload as never, seq);
    for (const listener of [...this.listeners]) listener(type, payload as never, seq);
  }

  /** Every answered command has a deadline. At the first, the command (and every later one) is
   * sent again and given the same time; at the second, the page is taken to be wedged or gone: the
   * command rejects and the instance breaks, so the host remounts the page and restores the book
   * (review S1; rule 6's "timeout without breaking" left a lost command wedging every later one). */
  private send(type: CommandType, payload: unknown, timeoutMs: number, retry = true): Promise<{ watermark: number; seq: number; payload: unknown }> {
    if (COMMAND_REPLY[type] === "none") return Promise.reject(new Error(`${type} is not answered: use notify.`));
    if (this.state !== "live") return Promise.reject(new PageUnavailable(this.brokenWhy ?? "no page"));
    const cseq = this.cseq + 1;
    const id = `n${cseq}`;
    return new Promise((resolve, reject) => {
      const expire = (again: boolean) => () => {
        const entry = this.pending.get(id);
        if (!entry) return;
        if (again && this.state === "live") {
          this.resend(cseq);
          entry.timer = this.clock.setTimeout(expire(false), timeoutMs);
          return;
        }
        this.pending.delete(id);
        reject(new PageUnavailable(`${type} unanswered after ${retry ? `${timeoutMs} ms, twice` : `${timeoutMs} ms`}`));
        if (retry && this.state === "live") this.breakInstance(`${type} (command ${cseq}) unanswered after it was sent again`);
      };
      const timer = this.clock.setTimeout(expire(retry), timeoutMs);
      this.pending.set(id, { type, resolve, reject, timer });
      this.post({ kind: "command", id, type, payload });
    });
  }

  private post(body: Record<string, unknown>): void {
    if (!this.instance || !this.nativeKey) return;
    this.cseq += 1;
    const json = JSON.stringify({ v: PROTOCOL_V, instance: this.instance, cseq: this.cseq, key: this.nativeKey, ...body });
    this.sent.set(this.cseq, json);
    this.sent.delete(this.cseq - SENT_KEPT);
    this.options.transport.send(json);
  }

  private clearTimers(): void {
    if (this.gapTimer !== null) this.clock.clearTimeout(this.gapTimer);
    if (this.ackTimer !== null) this.clock.clearTimeout(this.ackTimer);
    this.gapTimer = null;
    this.ackTimer = null;
  }

  /** Process death or an unrepairable gap: everything pending rejects, buffered messages after the
   * gap are discarded, and the next instance's hello is accepted (5.10). */
  private breakInstance(why: string, notify = true): void {
    if (this.state === "broken") return;
    this.state = "broken";
    this.brokenWhy = why;
    this.clearTimers();
    this.buffer.clear();
    const pending = [...this.pending.values()];
    this.pending.clear();
    for (const entry of pending) {
      this.clock.clearTimeout(entry.timer);
      entry.reject(new PageUnavailable(why));
    }
    const waiters = this.drainWaiters;
    this.drainWaiters = [];
    for (const waiter of waiters) waiter.reject(new PageUnavailable(why));
    if (notify) this.options.onBroken?.(why);
  }
}

export { PageUnavailable };
