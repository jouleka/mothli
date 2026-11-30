/** The book page across the bridge, as the reading session drives it (reader-webview.md 3.2-3.6):
 * `ReaderPagePort` (`core/pagePort.ts`) over the protocol client. With it, the mobile app runs the
 * web's `ReaderSession` (`core/session.ts`) unchanged: the same reporters, the same order of
 * requests, the same barrier, fed by the page's events in `seq` order.
 *
 * - The session's reading state is mirrored to the page: writes to `epoch`, `finished`, `mapped`
 *   and `paused` send `setReadingState`; writes to `marks` send `setHighlights`; the guard reset of
 *   Start over (the session writes the guard, then asks for the first page) is `resetPass` (3.2).
 * - `relocate` events run `applyRelocation` (`core/applyRelocation.ts`), the very function the web
 *   runs in the engine's handler, with the page's anchors as an `AnchorSource` that answers through
 *   `anchors` and resolves once every earlier page message is processed (3.5 steps 3, 3a).
 * - The read-map probe wait happens in the session before the page opens anything: `open` here only
 *   records the open, and `place` sends the protocol's `open`, which unpacks, lays out and places
 *   the book on the page (3.2, 3.4).
 *
 * Host-side half: no DOM; bundles with any bundler (`host/bundle.test.ts`). */
import type { GraphNode, HighlightMark, ReaderMark } from "../../api";
import type { ReaderPreferences } from "../readerPreferenceState";
import { applyRelocation, type RelocationEffects } from "../core/applyRelocation";
import type { FoliateModules, PageReporting } from "../core/engine";
import type { OpenedPage, ReaderPagePort } from "../core/pagePort";
import type { ResumeTarget } from "../core/placing";
import type { AnchorSource, KeyValueStore, OpeningStage, ReaderUi } from "../core/ports";
import { ReaderSession, type ReadingState as SessionState, type SessionPorts } from "../core/session";
import type { ReaderHostClient } from "./client";
import type { BookSource, EventPayload, EventType, HighlightSpec, NamesSpec, ReadingState } from "./protocol";

const BOOK_SOURCE = Symbol.for("mothli.reader.bookSource");

/** The book as the mobile download port returns it: a `Blob`-typed handle naming the scheme
 * handler's URL for the open book (2.3). The session never reads its bytes; it hands it to the
 * screen (`keepSourceFile`, for the scene preview) and to this page. */
export function hostedBookFile(source: Omit<BookSource, "type"> & { type?: "application/epub+zip" }): Blob {
  const book: BookSource = { ...source, type: "application/epub+zip" };
  return Object.freeze({ size: book.size, name: book.name, type: book.type, [BOOK_SOURCE]: book }) as unknown as Blob;
}
export function bookSourceOf(file: unknown): BookSource | null {
  return (file as { [BOOK_SOURCE]?: BookSource } | null)?.[BOOK_SOURCE] ?? null;
}

type Current = {
  opened: BridgedOpened;
  file: Blob;
  reporting: PageReporting;
  preferences: ReaderPreferences;
  onStage: (stage: OpeningStage) => void;
  effects: RelocationEffects;
  /** The protocol's `open` was sent. */
  sent: boolean;
  closed: boolean;
};

class BridgedOpened implements OpenedPage {
  sectionIds: string[] = [];
  sectionAtom: number[] = [];
  constructor(private readonly page: BridgedPage) {}
  release(): void { this.page.closeOpen(this); }
  updateHistory(): void { this.page.publishHistory(); }
}

/** Page events the session's screen shows as the web's engine shows them (`engine.ts`). */
type PageUi = Pick<ReaderUi, "setToc" | "setHistoryState" | "setSelection" | "setPendingJump" | "setNameCard"
  | "setFinishCandidate" | "setCurrentAtom" | "setCurrentAnchor" | "setMinutesLeft">;

export class BridgedPage implements ReaderPagePort {
  private current: Current | null = null;
  private history = { back: false, forward: false };
  private people: GraphNode[] = [];
  private namesOn = false;
  /** The session wrote the guard (Start over): its next `goTo(0)` is `resetPass`. */
  private guardWritten = false;
  private readonly stop: () => void;
  /** The page's anchors, for the session's barrier and the scene lookup. */
  readonly anchors: AnchorSource;

  constructor(
    private readonly client: ReaderHostClient,
    private readonly state: SessionState,
    private readonly ui: PageUi,
    private readonly store: KeyValueStore,
    /** Every page event, for the native screen (selection menus, taps, read aloud…). */
    private readonly onPageEvent?: <T extends EventType>(type: T, payload: EventPayload<T>, seq: number) => void,
  ) {
    this.anchors = (edge) => client.anchors(edge);
    this.mirror();
    this.stop = client.on((type, payload, seq) => this.handle(type, payload, seq));
  }

  /** Stop listening to the page (the session is done with it). */
  dispose(): void {
    this.stop();
  }

  // ------------------------------------------------------------------------------- the port

  begin(): OpenedPage {
    return new BridgedOpened(this);
  }

  /** foliate lives on the page; nothing loads here. */
  loadFoliate(): Promise<FoliateModules> {
    return Promise.resolve([
      { makeBook: () => Promise.reject(new Error("The book opens on the page.")) },
      { Overlayer: { highlight: null } },
    ]);
  }

  open(
    opened: OpenedPage, file: Blob, _modules: FoliateModules, reporting: PageReporting,
    preferences: ReaderPreferences, onStage: (stage: OpeningStage) => void,
  ): Promise<boolean> {
    this.current = {
      opened: opened as BridgedOpened, file, reporting, preferences, onStage, sent: false, closed: false,
      effects: { reporting, ui: this.ui, store: this.store, paused: () => this.state.paused, displayed: { cfi: null } },
    };
    return Promise.resolve(!reporting.isDead());
  }

  /** The protocol's `open`: the page unpacks, lays out and places the book itself, from the saved
   * place (`placing.ts` runs there, with the page's spine). The target the session computed without
   * the spine names the same place: an exact CFI when it is one, the chapter's start otherwise. */
  async place(opened: OpenedPage, target: ResumeTarget): Promise<void> {
    const current = this.current;
    if (!current || current.opened !== opened || current.closed) throw new Error("This open was closed.");
    const book = bookSourceOf(current.file);
    if (!book) throw new Error("The book file is not one the page can read.");
    const { manifest } = current.reporting;
    current.sent = true;
    this.guardWritten = false;
    const reply = await this.client.command("open", {
      book,
      manifest: { mode: manifest.mode, atoms: manifest.atoms },
      saved: { bookmark: this.state.lastAtom, cfi: "exact" in target ? target.exact : null },
      fromChapterStart: !("exact" in target),
      state: this.readingState(),
      preferences: current.preferences,
      highlights: highlightSpecs(this.state.marks),
      names: this.names(),
    });
    if (current.closed) throw new Error("This open was closed.");
    void reply;
  }

  ready(): void {}

  close(opened: OpenedPage): void {
    this.closeOpen(opened as BridgedOpened);
  }

  goTo(target: number | string): Promise<void> {
    if (this.guardWritten && target === 0) {
      // Start over: the session has reset the guard and asks for the first page (session.ts
      // startNewPass); the page resets its guard and acknowledges once that page settles.
      this.guardWritten = false;
      return this.client.command("resetPass", { epoch: this.state.epoch }).then(() => undefined);
    }
    const goal = typeof target === "number" ? { section: target }
      : /^epubcfi\(/.test(target) ? { cfi: target } : { href: target };
    return this.client.command("goTo", { target: goal, confirmed: false }).then(() => undefined);
  }

  deselect(): void {
    if (this.live()) this.client.command("clearSelection", {}).catch(() => {});
  }

  addHighlight(): Promise<unknown> {
    return this.sendHighlights();
  }

  deleteHighlight(): Promise<unknown> {
    return this.sendHighlights();
  }

  applyPreferences(preferences: ReaderPreferences): void {
    if (this.live()) this.client.command("setPreferences", { preferences }).catch(() => {});
  }

  /** The cast Mothli may name, and whether names are tappable (the web's `engine.setNames`). */
  setNames(cast: GraphNode[], on: boolean): void {
    this.people = cast;
    this.namesOn = on;
    if (this.live()) this.client.command("setNames", this.names()).catch(() => {});
  }

  // ------------------------------------------------------------------------------- internals

  closeOpen(opened: BridgedOpened): void {
    const current = this.current;
    if (!current || current.opened !== opened || current.closed) return;
    current.closed = true;
    if (current.sent) this.client.command("close", {}).catch(() => {});
  }

  publishHistory(): void {
    this.ui.setHistoryState(this.history);
  }

  private live(): boolean {
    return !!this.current?.sent && !this.current.closed;
  }

  private readingState(): ReadingState {
    return { epoch: this.state.epoch, finished: this.state.finished, mapped: this.state.mapped, reportingPaused: this.state.paused };
  }

  private names(): NamesSpec {
    return {
      enabled: this.namesOn,
      people: this.people.map(({ entity_id, canonical_name, aliases, type }) =>
        ({ entity_id, canonical_name, type, ...(aliases ? { aliases } : {}) })),
    };
  }

  private sendHighlights(): Promise<unknown> {
    if (!this.live()) return Promise.resolve();
    return this.client.command("setHighlights", { highlights: highlightSpecs(this.state.marks) });
  }

  /** The session writes its state as it always did; the page gets every change, in order. */
  private mirror(): void {
    const state = this.state as unknown as Record<string, unknown>;
    const watch = (key: string, onChange: () => void, always = false) => {
      let value = state[key];
      Object.defineProperty(state, key, {
        configurable: true, enumerable: true,
        get: () => value,
        set: (next: unknown) => {
          if (!always && Object.is(next, value)) return;
          value = next;
          onChange();
        },
      });
    };
    const sendState = () => {
      if (this.live()) this.client.command("setReadingState", this.readingState()).catch(() => {});
    };
    for (const key of ["epoch", "finished", "mapped", "paused"]) watch(key, sendState);
    watch("marks", () => { void this.sendHighlights().catch(() => {}); });
    // Any write of the guard by the session counts, even of the value it already has.
    for (const key of ["lastAtom", "maxAtom", "allowJump"]) watch(key, () => { this.guardWritten = true; }, true);
  }

  private handle<T extends EventType>(type: T, payload: EventPayload<T>, seq: number): void {
    const current = this.current;
    const open = current && !current.closed && current.sent && !current.reporting.isDead() ? current : null;
    switch (type) {
      case "relocate":
        if (open) applyRelocation(payload as EventPayload<"relocate">, this.anchors, open.effects);
        break;
      case "opening":
        if (open) open.onStage((payload as EventPayload<"opening">).stage);
        break;
      case "opened": {
        const opened = payload as EventPayload<"opened">;
        if (open) {
          open.opened.sectionAtom = opened.sectionAtom;
          this.ui.setToc(opened.toc);
        }
        break;
      }
      case "ready":
        this.history = (payload as EventPayload<"ready">).history;
        break;
      case "history":
        this.history = payload as EventPayload<"history">;
        if (open) this.ui.setHistoryState(this.history);
        break;
      case "selection":
        if (open) this.ui.setSelection((payload as EventPayload<"selection">).selection);
        break;
      case "jumpBlocked":
        if (open) this.ui.setPendingJump(payload as EventPayload<"jumpBlocked">);
        break;
      case "nameTap": {
        const tap = payload as EventPayload<"nameTap">;
        const person = this.people.find((item) => item.entity_id === tap.entityId);
        if (open && person) this.ui.setNameCard({ person, before: tap.before, anchor: tap.rect, calledAs: tap.calledAs });
        break;
      }
      default:
        break;
    }
    this.onPageEvent?.(type, payload, seq);
  }
}

const highlightSpecs = (marks: ReaderMark[]): HighlightSpec[] =>
  marks.filter((mark): mark is HighlightMark => mark.kind === "highlight")
    .map((mark) => ({ id: mark.id, cfi: mark.anchor.cfi, color: mark.color }));

/** A reading session for one book whose page is across the bridge (one per book, as on the web:
 * `core/README.md`, "Lifecycle"). The mobile app supplies the ports (its `api`, storage, outbox,
 * lifecycle, screen) and the client for the page in its WebView. */
export function createBridgedReaderSession(
  ports: SessionPorts,
  bookId: string,
  preferences: ReaderPreferences,
  client: ReaderHostClient,
  onPageEvent?: <T extends EventType>(type: T, payload: EventPayload<T>, seq: number) => void,
): { session: ReaderSession; page: BridgedPage } {
  const session = new ReaderSession(ports, bookId, preferences);
  const page = new BridgedPage(client, session.state, ports.ui, ports.store, onPageEvent);
  session.engine = page;
  return { session, page };
}
