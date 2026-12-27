/** The book page of the mobile apps (reader-webview.md 3, 4.3): the web's `ReaderEngine` driven by
 * protocol commands, reporting everything it decides as protocol events. It is the page-side half of
 * the reader core in a WebView; the session (reporters, network, storage, the barrier) runs in
 * native code (`bridgedPage.ts` + `core/session.ts`).
 *
 * It holds no credentials, makes no API call and reaches the network only for the one book URL
 * the scheme handler serves (CSP `connect-src`, 1.5). Every section passes the script neutraliser
 * (`core/sanitize.ts`) before it becomes a `blob:` URL.
 *
 * What it adds to the engine, as the spec lists:
 * - its own mirror of the reading state (`open`, `setReadingState`, `resetPass`), since the guard
 *   lives beside the view (3.2);
 * - `navigating`, and `anchors` answered once the page is not navigating (at most 1 s), from the
 *   last admitted page (3.5 step 3);
 * - the selection's screen rectangle, taps, external links, page presses and shortcuts as events;
 * - read aloud through the speech shim (5.4). */
import type { GraphNode, HighlightMark, ReaderMark } from "../../api";
import { jumpsAhead } from "../guard";
import { rectInTopWindow } from "../nameTaps";
import { normalizeHref } from "../offset";
import { listenForReaderPress } from "../readerPagePress";
import { READER_THEME_COLORS, normalizeReaderPreferences, type ReaderPreferences } from "../readerPreferences";
import { BrowserTTSController, type TTSView } from "../tts";
import { sceneCFI } from "../characterScene";
import { horizontalTurns, pageDirection } from "./pageInput";
import { ReaderEngine, selectionOf, type EngineState, type FoliateModules, type FoliateView, type OpenedBook, type PageSink } from "../core/engine";
import type { PageAnchors } from "../core/applyRelocation";
import type { KeyValueStore, ReaderUi } from "../core/ports";
import { furthestAtOpening, resumeTarget } from "../core/placing";
import { neutraliseBook } from "../core/sanitize";
import { FRAME_GUARD } from "./frameGuard";
import type { Replier } from "./pageChannel";
import {
  ERROR_CODES, SEQUENCING,
  type CommandPayload, type CommandType, type ErrorScope, type EventPayload, type EventType, type HighlightSpec,
  type NamesSpec, type PageRequest, type PageRequestReply, type ReaderTocItem,
} from "./protocol";
import { bookUrlAllowed, bridgeSource, fetchSource, rangeFile } from "./rangeFile";
import { SpeechShim } from "./speech";

/** What the page needs of the channel. */
export type PageEmitter = {
  readonly seq: number;
  event<T extends EventType>(type: T, payload: EventPayload<T>): number;
  request<T extends PageRequest["type"]>(type: T, payload: Extract<PageRequest, { type: T }>["payload"]): Promise<PageRequestReply[T]>;
};

export type HostPageDeps = {
  holder: HTMLElement;
  /** This page's origin (the scheme handler's): the only place the book may come from. */
  origin: string;
  loadFoliate?: () => Promise<FoliateModules>;
  fetch?: typeof fetch;
};

/** The page keeps nothing: an engine that asks for a store gets this. */
const noStore: KeyValueStore = { getItem: () => null, setItem: () => {}, removeItem: () => {} };

const highlightMark = (spec: HighlightSpec): HighlightMark => ({
  id: spec.id, kind: "highlight", color: spec.color, anchor: { cfi: spec.cfi, atom: 0 },
  version: 0, created_at: "", updated_at: "", selected_text: "", body: null, label: null,
});
const cast = (names: NamesSpec): GraphNode[] =>
  names.people.map((person) => ({ ...person, revealed_at: 0 }));

type OpenRun = { token: number; opened: OpenedBook; initializing: boolean; closed: boolean };

export class ReaderHostPage {
  private emitter: PageEmitter | null = null;
  private engine: ReaderEngine | null = null;
  private state: EngineState | null = null;
  private run: OpenRun | null = null;
  private runs = 0;
  private mode = "file-driven";
  private atoms: CommandPayload<"open">["manifest"]["atoms"] = [];
  private toc: ReaderTocItem[] = [];
  private anchors: PageAnchors | null = null;
  private relocationSeq: number | null = null;
  private navigating = false;
  private navigationTimer: ReturnType<typeof setTimeout> | null = null;
  private relocateWaiters: (() => void)[] = [];
  private interactive = true;
  private reducedMotion = false;
  private mainMode: CommandPayload<"init">["mode"] | null = null;
  private history = { back: false, forward: false };
  private readonly cancelledSearches = new Set<number>();
  private readonly speech: SpeechShim;
  private tts: BrowserTTSController | null = null;
  private readonly holder: HTMLElement;

  private wheelTurn = horizontalTurns();

  private acceptsInput(event: Event): boolean {
    return !!this.run && !this.run.closed && this.interactive && !event.defaultPrevented
      && !(event.target as Element | null)?.closest?.("a,button,input,textarea,select,[contenteditable=true],[role=button]");
  }

  private pageStep(direction: number): void {
    this.emit("tap", {
      x: direction > 0 ? window.innerWidth : 0, y: window.innerHeight / 2,
      width: window.innerWidth, height: window.innerHeight,
    });
  }

  private key(event: KeyboardEvent): void {
    if (!this.acceptsInput(event) || this.selectionRect()) return;
    const direction = pageDirection(event);
    if (direction) {
      event.preventDefault();
      this.pageStep(direction);
    } else if (!event.ctrlKey && !event.metaKey && !event.altKey && (event.key === "/" || event.key === "n")) {
      this.emit("shortcut", { key: event.key });
    }
  }

  private wheel(event: WheelEvent): void {
    if (!this.acceptsInput(event)) return;
    const direction = this.wheelTurn(event);
    if (direction && !this.selectionRect()) this.pageStep(direction);
  }

  constructor(private readonly deps: HostPageDeps) {
    this.holder = deps.holder;
    // The host lives for the WebView's lifetime. Events inside the book iframe
    // never bubble here. Its surrounding margins still belong to the page.
    this.holder.addEventListener("click", (click) => {
      if (!this.acceptsInput(click) || this.selectionRect()) return;
      this.emit("tap", {
        x: click.clientX, y: click.clientY, width: window.innerWidth, height: window.innerHeight,
      });
    });
    window.addEventListener("keydown", (event) => this.key(event));
    window.addEventListener("wheel", (event) => this.wheel(event), { passive: false });
    this.speech = new SpeechShim({
      speak: (payload) => this.emit("speak", payload),
      control: (payload) => this.emit("speechControl", payload),
    });
    listenForReaderPress((event) => {
      // Only presses inside the book (foliate's own event); taps on the shell have their own path.
      if (event.type !== "pointerdown") this.emit("pagePress", {});
    });
  }

  attach(emitter: PageEmitter): void {
    this.emitter = emitter;
  }

  emit<T extends EventType>(type: T, payload: EventPayload<T>): number {
    return this.emitter?.event(type, payload) ?? 0;
  }

  error(scope: ErrorScope, message: string, fatal = false): void {
    this.emit("error", { scope, message: message.slice(0, 4000), fatal });
  }

  /** One command, in `cseq` order (`pageChannel.ts`). */
  handle<T extends CommandType>(type: T, payload: CommandPayload<T>, reply: Replier): void {
    const p = payload as never;
    // Applied now, in `cseq` order (a state change or the start of a navigation is in effect before
    // the next command is applied); answered when its work settles.
    const run = (work: () => Promise<unknown> | unknown, scope: ErrorScope = "bridge") => {
      const failed = (error: unknown) => {
        const message = error instanceof Error ? error.message : String(error);
        if (scope !== "bridge") this.error(scope, message);
        reply.fail((error as { code?: string })?.code ?? ERROR_CODES.failed, message);
      };
      let result: unknown;
      try {
        result = work();
      } catch (error) {
        return failed(error);
      }
      Promise.resolve(result).then((value) => reply.ok(value ?? {}), failed);
    };
    if (this.mainMode === null && type !== "init") return reply.fail(ERROR_CODES.notOpen, "init first");
    switch (type) {
      case "init": return run(() => this.init(p));
      case "open": return run(() => this.open(p), "open");
      case "close": return run(() => this.close());
      case "setReadingState": return run(() => this.setReadingState(p));
      case "resetPass": return run(() => this.resetPass(p), "place");
      case "goTo": return run(() => this.goTo(p), "place");
      case "select": return run(() => this.navigate(() => this.need().select((p as CommandPayload<"select">).cfi)), "place");
      case "turn": return run(() => this.navigate(() => (p as CommandPayload<"turn">).direction === "next" ? this.need().next() : this.need().prev()), "place");
      case "history": return run(() => this.navigate(() => {
        const history = this.need().view!.history;
        if ((p as CommandPayload<"history">).direction === "back") history.back();
        else history.forward();
      }), "place");
      case "setPreferences": return run(() => this.setPreferences((p as CommandPayload<"setPreferences">).preferences));
      case "setHighlights": return run(() => this.setHighlights((p as CommandPayload<"setHighlights">).highlights), "annotation");
      case "clearSelection": return run(() => this.engine?.deselect());
      case "setNames": return run(() => this.setNames(p));
      case "setInteractive": return run(() => this.setInteractive((p as CommandPayload<"setInteractive">).interactive));
      case "search": return run(() => this.search(p), "search");
      case "cancelSearch": this.cancelledSearches.add((p as CommandPayload<"cancelSearch">).generation); return;
      case "anchors": {
        const { edge } = p as CommandPayload<"anchors">;
        void this.untilSettled().then(() => reply.okNow({ anchor: this.anchors?.(edge) ?? null, relocationSeq: this.relocationSeq }));
        return;
      }
      case "sceneCfi": return run(() => this.sceneCfi(p));
      case "tts": return run(() => this.speak(p), "tts");
      case "speechEvent": this.speech.event(p); return;
      case "ping": return reply.ok({});
      case "showScene": case "convert":
        return reply.fail(ERROR_CODES.unsupported, `${type} is not served by the reader page`);
      default: return reply.fail(ERROR_CODES.invalid, `unknown command ${String(type)}`);
    }
  }

  // ---------------------------------------------------------------------------------- commands

  private init({ mode, reducedMotion }: CommandPayload<"init">): void {
    if (this.mainMode !== null) throw new Error("init twice");
    if (mode !== "reader") throw Object.assign(new Error(`this page is the reader, not ${mode}`), { code: ERROR_CODES.unsupported });
    this.mainMode = mode;
    this.reducedMotion = reducedMotion;
  }

  private need(): ReaderEngine {
    if (!this.engine?.view) throw Object.assign(new Error("no book is open"), { code: ERROR_CODES.notOpen });
    return this.engine;
  }

  /** `ReaderPage`'s opening effect, the page's part (`ReaderPage.tsx:1012-1297`): unpack, lay out,
   * draw the marks, place, and tell native it is ready. Native has waited for the read-map probe
   * before sending it (3.4). */
  private async open(payload: CommandPayload<"open">): Promise<{ sections: number }> {
    if (this.run && !this.run.closed) throw new Error("a book is already open; close it first");
    const { book } = payload;
    const transport = book.transport ?? "fetch";
    if (transport === "fetch" && !bookUrlAllowed(book.url, this.deps.origin))
      throw new Error("the book must come from this page's /book/ path");
    const source = transport === "fetch"
      ? fetchSource(book, this.deps.fetch)
      : bridgeSource(book, (offset, length) => this.emitter!.request("readBytes", { offset, length }));
    const state: EngineState = {
      lastAtom: payload.saved.bookmark, allowJump: false,
      maxAtom: furthestAtOpening(payload.saved, payload.fromChapterStart, payload.manifest.atoms),
      mapped: payload.state.mapped, finished: payload.state.finished, epoch: payload.state.epoch,
      paused: payload.state.reportingPaused, marks: payload.highlights.map(highlightMark), sectionAtom: [],
    };
    this.state = state;
    this.mode = payload.manifest.mode;
    this.atoms = payload.manifest.atoms;
    this.anchors = null;
    this.relocationSeq = null;
    this.toc = [];
    const engine = new ReaderEngine(state, this.ui(), noStore, () => this.holder);
    this.engine = engine;
    engine.setNames(cast(payload.names), payload.names.enabled);
    const opened = engine.begin();
    const run: OpenRun = { token: ++this.runs, opened, initializing: true, closed: false };
    this.run = run;
    const dead = () => run.closed || this.run !== run;
    const sink: PageSink = {
      manifest: { book_id: "", atom_set_version: "", mode: this.mode, content_language: "", book_profile: {} as never, atoms: this.atoms },
      isDead: dead,
      relocate: (relocation, anchors) => {
        if (dead()) return;
        const seq = this.emit("relocate", relocation);
        if (relocation.admitted?.page) {
          this.anchors = anchors;
          this.relocationSeq = seq;
        }
        // A blank page while the next section loads: still on the way there.
        this.setNavigating(relocation.blank);
      },
    };
    try {
      const [{ makeBook }, overlayer] = await (this.deps.loadFoliate ?? (() => engine.loadFoliate()))();
      const modules: FoliateModules = [{
        makeBook: async (file) => {
          const opened = await makeBook(file);
          // 1.8 layer 2: every section through the neutraliser; a book whose loader cannot be
          // hooked is not opened (fail closed).
          // Every (X)HTML section starts with the WebRTC guard (frameGuard.ts, review S5).
          if (!neutraliseBook(opened, { prelude: FRAME_GUARD })) {
            (opened as { destroy?: () => void } | null)?.destroy?.();
            throw new Error("This book cannot be opened safely.");
          }
          return opened;
        },
      }, overlayer];
      this.emit("opening", { stage: "unpacking" });
      const live = await engine.open(opened, rangeFile(source) as unknown as Blob, modules, sink,
        normalizeReaderPreferences(payload.preferences), (stage) => {
          if (!dead() && (stage === "opening" || stage === "marks")) this.emit("opening", { stage });
        });
      if (!live || dead()) throw new Error("closed while opening");
      this.wire(opened.view!, dead);
      this.applyTheme(normalizeReaderPreferences(payload.preferences));
      this.emit("opened", { sections: opened.sectionIds.length, sectionAtom: opened.sectionAtom, toc: this.toc });
      this.emit("opening", { stage: "placing" });
      const target = resumeTarget(payload.saved, payload.fromChapterStart, this.atoms, this.mode, opened.sectionAtom, opened.sectionIds);
      this.setNavigating(true);
      await engine.place(opened, target);
      if (dead()) throw new Error("closed while opening");
      engine.ready(opened);
      if (this.reducedMotion) opened.view?.renderer.removeAttribute("animated");
      const view = opened.view!;
      this.history = { back: view.history.canGoBack, forward: view.history.canGoForward };
      this.emit("ready", { history: this.history });
      return { sections: opened.sectionIds.length };
    } catch (error) {
      run.closed = true; // released below
      throw error;
    } finally {
      run.initializing = false;
      if (run.closed) opened.release();
    }
  }

  private close(): void {
    const run = this.run;
    this.tts?.stop();
    this.anchors = null;
    this.relocationSeq = null;
    if (!run || run.closed) return;
    run.closed = true;
    this.engine?.close(run.opened, run.initializing);
    this.setNavigating(false);
  }

  private setReadingState(next: CommandPayload<"setReadingState">): void {
    const state = this.state;
    if (!state) return; // nothing open: the next open carries its own state
    state.epoch = next.epoch;
    state.finished = next.finished;
    state.mapped = next.mapped;
    state.paused = next.reportingPaused;
  }

  /** Start over (`session.ts` `startNewPass`, the page's part): the new pass, the guard back at the
   * start, and the book's first page; acknowledged once that page settles (3.2). */
  private async resetPass({ epoch }: CommandPayload<"resetPass">): Promise<void> {
    const state = this.state;
    if (!state) throw Object.assign(new Error("no book is open"), { code: ERROR_CODES.notOpen });
    state.epoch = epoch;
    state.lastAtom = 0;
    state.maxAtom = 0;
    state.allowJump = false;
    this.anchors = null;
    this.relocationSeq = null;
    await this.navigate(() => this.need().goTo(0));
  }

  /** `goTo`: a confirmed far jump spends one token (`engine.ts` `followJump`); an unconfirmed jump to
   * an href or section past the next chapter is held as the web holds contents jumps. */
  private async goTo({ target, confirmed }: CommandPayload<"goTo">): Promise<{ held: boolean }> {
    const engine = this.need();
    const state = this.state!;
    const value: string | number = "cfi" in target ? target.cfi : "href" in target ? target.href : target.section;
    if (!confirmed && !("cfi" in target)) {
      const atom = "href" in target ? this.atomOfHref(target.href) : state.sectionAtom[target.section] ?? -1;
      if (jumpsAhead(atom, state.lastAtom, state.maxAtom)) {
        const href = "href" in target ? target.href : engine.view?.book.sections[target.section]?.id ?? String(target.section);
        this.emit("jumpBlocked", { href, chapter: atom + 1 });
        return { held: true };
      }
    }
    if (!confirmed) {
      await this.navigate(() => engine.goTo(value));
      return { held: false };
    }
    state.allowJump = true;
    try {
      await this.navigate(() => engine.goTo(value));
    } finally {
      // the landing relocate is dispatched inside the goTo promise chain; anything still unspent
      // here is a leak (engine.ts followJump)
      state.allowJump = false;
    }
    return { held: false };
  }

  private atomOfHref(href: string): number {
    const exact = this.atoms.findIndex((candidate) => candidate.href === href);
    if (exact >= 0) return exact;
    const sections = this.run?.opened.sectionIds ?? [];
    const clean = normalizeHref(href);
    const section = sections.findIndex((id) => normalizeHref(id) === clean);
    return this.state?.sectionAtom[section] ?? -1;
  }

  private setPreferences(preferences: ReaderPreferences): void {
    const normalized = normalizeReaderPreferences(preferences);
    this.engine?.applyPreferences(normalized);
    this.applyTheme(normalized);
  }

  private async setHighlights(next: HighlightSpec[]): Promise<void> {
    const state = this.state;
    if (!state) return;
    const before = new Map(state.marks.filter((mark) => mark.kind === "highlight").map((mark) => [mark.id, mark as HighlightMark]));
    const after = new Map(next.map((spec) => [spec.id, highlightMark(spec)]));
    state.marks = [...after.values()] as ReaderMark[];
    const engine = this.engine;
    if (!engine?.view) return; // drawn when the book opens
    for (const [id, mark] of before) {
      const kept = after.get(id);
      if (!kept || kept.anchor.cfi !== mark.anchor.cfi || kept.color !== mark.color) await engine.deleteHighlight(mark);
    }
    for (const [id, mark] of after) {
      const was = before.get(id);
      if (!was || was.anchor.cfi !== mark.anchor.cfi || was.color !== mark.color) await engine.addHighlight(mark);
    }
  }

  private setNames(names: NamesSpec): void {
    this.engine?.setNames(cast(names), names.enabled);
  }

  private setInteractive(interactive: boolean): void {
    this.interactive = interactive;
    this.holder.inert = !interactive;
    this.holder.style.pointerEvents = interactive ? "" : "none";
  }

  private async search({ query, generation, completed, toc }: CommandPayload<"search">): Promise<{ generation: number; count: number }> {
    const engine = this.need();
    const results = await engine.search(query, completed, toc, this.mode);
    const shown = this.cancelledSearches.has(generation) ? [] : results.slice(0, 100);
    this.cancelledSearches.delete(generation);
    this.emit("searchResults", { generation, results: shown });
    return { generation, count: shown.length };
  }

  private async sceneCfi({ scene }: CommandPayload<"sceneCfi">): Promise<{ cfi: string | null }> {
    const view = this.need().view!;
    const controller = new AbortController();
    const cfi = await sceneCFI(view as unknown as Parameters<typeof sceneCFI>[0], this.atoms, scene, controller.signal);
    return { cfi: typeof cfi === "string" ? cfi : null };
  }

  private async speak({ action, rate, voice }: CommandPayload<"tts">): Promise<void> {
    const tts = this.ttsController();
    if (rate !== undefined) tts.setRate(rate);
    if (voice !== undefined) this.speech.voice = voice;
    if (action === "play") await tts.play();
    else if (action === "pause") tts.pause();
    else if (action === "stop") tts.stop();
    else if (action === "next") await tts.nextBlock();
    else await tts.previousBlock();
  }

  private ttsController(): BrowserTTSController {
    this.tts ??= new BrowserTTSController(
      this.speech.engine as never,
      this.speech.createUtterance as never,
      () => (this.engine?.view as unknown as TTSView | null) ?? null,
      (state) => this.emit("ttsState", state),
      () => this.engine?.visibleRange ?? null,
    );
    return this.tts;
  }

  // ---------------------------------------------------------------------------------- the page

  /** The engine's screen, as events (everything else it would draw is native's). */
  private ui(): ReaderUi {
    const quiet = () => {};
    const ui: Partial<ReaderUi> = {
      setToc: (toc) => { this.toc = toc; },
      setSelection: (selection) => this.emit("selection", { selection, rect: selection ? this.selectionRect() : null }),
      setNameCard: (card) => {
        if (card) this.emit("nameTap", { entityId: card.person.entity_id, calledAs: card.calledAs, before: card.before, rect: card.anchor });
      },
      setPendingJump: (jump) => { if (jump) this.emit("jumpBlocked", jump); },
      setHistoryState: (history) => {
        this.history = history;
        if (this.engine?.view) this.emit("history", history);
      },
      pageKey: (event) => this.key(event),
    };
    return new Proxy(ui as ReaderUi, { get: (target, name: string) => (target as unknown as Record<string, unknown>)[name] ?? quiet });
  }

  private selectionRect() {
    const contents = (this.engine?.view?.renderer as unknown as { getContents?: () => { doc: Document }[] } | undefined)?.getContents?.() ?? [];
    for (const { doc } of contents) {
      const selection = selectionOf(doc);
      if (selection && selection.rangeCount && !selection.isCollapsed) return rectInTopWindow(selection.getRangeAt(0));
    }
    return null;
  }

  /** Listeners the engine does not add: taps, drags, followed links, external links. */
  private wire(view: FoliateView, dead: () => boolean): void {
    view.addEventListener("load", (event) => {
      const { doc } = (event as CustomEvent<{ doc: Document }>).detail;
      doc.addEventListener("touchmove", () => { if (this.interactive && !dead() && !this.navigating) this.setNavigating(true); }, { passive: true });
      doc.addEventListener("wheel", (event) => { if (!dead()) this.wheel(event); }, { passive: false });
      doc.addEventListener("click", (click) => {
        if (dead() || !this.acceptsInput(click)) return;
        const selected = selectionOf(doc);
        if (selected && !selected.isCollapsed) return;
        const frame = doc.defaultView?.frameElement?.getBoundingClientRect();
        this.emit("tap", {
          x: click.clientX + (frame?.left ?? 0), y: click.clientY + (frame?.top ?? 0),
          width: window.innerWidth, height: window.innerHeight,
        });
      });
    });
    view.addEventListener("link", (event) => {
      // The engine's listener ran first: a held jump is already cancelled.
      if (!dead() && !event.defaultPrevented) this.setNavigating(true);
    });
    view.addEventListener("external-link", (event) => {
      event.preventDefault(); // never navigate the reader away; native asks the reader first
      const href = String((event as CustomEvent<{ href: string }>).detail?.href ?? "");
      if (!dead() && href) this.emit("externalLink", { href: href.slice(0, 4096) });
    });
  }

  private applyTheme(preferences: ReaderPreferences): void {
    const theme = preferences.theme === "system"
      ? (typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "night" : "paper")
      : preferences.theme;
    const background = READER_THEME_COLORS[theme].background;
    document.documentElement.style.background = background;
    document.body.style.background = background;
  }

  private navigate(move: () => Promise<unknown> | unknown): Promise<unknown> {
    this.setNavigating(true);
    return Promise.resolve().then(move);
  }

  private setNavigating(on: boolean): void {
    if (this.navigationTimer !== null) clearTimeout(this.navigationTimer);
    this.navigationTimer = null;
    if (on) {
      // Cleared by the next relocation, or by the navigation settling without one.
      this.navigationTimer = setTimeout(() => this.setNavigating(false), SEQUENCING.anchorsNavigationWaitMs);
    }
    if (on !== this.navigating) {
      this.navigating = on;
      this.emit("navigating", { navigating: on });
    }
    if (!on) {
      const waiters = this.relocateWaiters;
      this.relocateWaiters = [];
      for (const wake of waiters) wake();
    }
  }

  /** Resolves once the page is not navigating, or after 1 s (3.5 step 3). */
  private untilSettled(): Promise<void> {
    if (!this.navigating) return Promise.resolve();
    return new Promise((resolve) => {
      const timer = setTimeout(resolve, SEQUENCING.anchorsNavigationWaitMs);
      this.relocateWaiters.push(() => { clearTimeout(timer); resolve(); });
    });
  }
}
