// @vitest-environment node
/** The reading session through its ports, with recording fakes and no DOM at all (this file runs
 * in Node: a session that touched `window`, `document`, `localStorage` or `fetch` would throw).
 * The engine is a fake that hands the test the per-open reporting context, so relocations are
 * driven exactly as the real engine drives them. Above all: the order of the pre-question barrier
 * (reader-webview.md 3.5, consistency review 2.1). */
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Manifest, PutPosition, ReadAnchor, ReaderMark } from "../../api";
import { DEFAULT_READER_PREFERENCES } from "../readerPreferenceState";
import type { OpenedBook, PageReporting, ReaderEngine } from "./engine";
import type { ApiFailure, KeyValueStore, ReaderApi, ReaderUi } from "./ports";
import { ReaderSession, type SessionPorts } from "./session";

class Failure extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}
const isApiFailure = (reason: unknown): reason is ApiFailure => reason instanceof Failure;

const manifest: Manifest = {
  book_id: "b", atom_set_version: "v", mode: "file-driven",
  atoms: [1, 2, 3].map((ordinal) => ({ ordinal, href: `c${ordinal}.xhtml`, title: `Chapter ${ordinal}`, part_label: "", char_len: 1000 })),
} as Manifest;
const anchor = (atom: number, quote = `page in chapter ${atom}`, epoch = 0): ReadAnchor =>
  ({ atom, quote, prefix: "", cfi: `epubcfi(/6/${2 * atom + 2}!/4/2/1:0)`, position_epoch: epoch });

type Deferred<T> = { promise: Promise<T>; resolve: (value: T) => void; reject: (error: unknown) => void };
function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

let log: string[];
let server: { bookmark: number; epoch: number; version: number; frontier: boolean; map: number[]; skipped: { atoms: number[]; chapters: string } | null;
  frontierEpoch?: number };
let owner: string;
let lifecycle: { pageHide?: () => void; offlineSync?: (detail: { bookId?: string; failed?: boolean } | undefined) => void };
let uiCalls: Record<string, unknown[]>;
let holds: Map<string, Deferred<void>>;
let failures: Map<string, unknown>;
let stored: Map<string, string>;
let reporting: PageReporting;
let session: ReaderSession;
let close: () => void;

async function answer<T>(call: string, value: () => T): Promise<T> {
  log.push(call);
  const hold = holds.get(call.split(" {")[0]);
  if (hold) { holds.delete(call.split(" {")[0]); await hold.promise; }
  const failure = failures.get(call.split(" {")[0]);
  if (failure) { failures.delete(call.split(" {")[0]); throw failure; }
  return value();
}
const frontier = () => ({ id: "f", atom: 2, offset: 1, position_epoch: server.frontierEpoch ?? server.epoch, available_chapter: server.bookmark + 1 });
function fakeApi(): ReaderApi {
  return {
    manifest: () => answer("GET manifest", () => manifest),
    books: () => answer("GET books", () => [{ book_id: "b", title: "B", author: null }]),
    position: () => answer("GET position", () => ({ bookmark: server.bookmark, cfi: "epubcfi(/6/4!/4/2/1:0)",
      position_epoch: server.epoch, position_version: server.version }) as never),
    readerPreferences: () => answer("GET preferences", () => ({})),
    putReaderPreferences: (_id, body) => answer(`PUT preferences ${JSON.stringify(body)}`, () => ({ ...body, preference_version: 1 })),
    readerMarks: () => answer("GET marks", () => ({ as_of_chapter: 1, marks: [] as ReaderMark[] })),
    createHighlight: () => { throw new Error("not used"); },
    createAnnotation: () => { throw new Error("not used"); },
    createBookmark: () => { throw new Error("not used"); },
    deleteReaderMark: () => { throw new Error("not used"); },
    putPosition: (_id, cfi, offset, completed, epoch, base) =>
      answer(`PUT position ${JSON.stringify({ cfi, offset, completed, epoch, base })}`, () => {
        server.version += 1;
        server.bookmark = Math.max(server.bookmark, completed);
        return { bookmark: server.bookmark, position_epoch: server.epoch, position_version: server.version } as PutPosition;
      }),
    resetPosition: (_id, epoch, fresh) => answer(`POST reset ${JSON.stringify({ epoch, fresh })}`, () => {
      server.epoch += 1; server.version += 1; server.bookmark = 0;
      return { bookmark: 0, position_epoch: server.epoch, position_version: server.version } as never;
    }),
    readFrontier: (_id, sent) => sent
      ? answer(`PUT read-frontier ${JSON.stringify({ atom: sent.atom, quote: sent.quote })}`, () => frontier())
      : answer("GET read-frontier", () => {
        if (!server.frontier) throw new Failure("the read map is off", 404);
        return frontier();
      }),
    readMap: () => answer("GET read-map", () => ({ chapters: server.map.map((read, index) => ({ atom: index + 1, read })) })),
    readPage: (_id, start, end, skimmed) =>
      answer(`PUT read-page ${JSON.stringify({ start: start.quote, end: end.quote, skimmed })}`, () => ({ ...frontier(), skipped: server.skipped })),
    readChapters: (_id, atoms, read) => answer(`PUT read-chapters ${JSON.stringify({ atoms, read })}`, () => frontier()),
    readOffer: () => answer("GET read-offer", () => ({ offer: null })),
  };
}
function recordingStore(): KeyValueStore {
  return {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => { log.push(`store.set ${key}`); stored.set(key, value); },
    removeItem: (key) => { log.push(`store.remove ${key}`); stored.delete(key); },
  };
}
function recordingUi(): ReaderUi {
  const quiet = new Set(["setMarks", "setToc", "setCurrentAtom", "setCurrentAnchor", "setMinutesLeft", "setPreferenceStatus",
    "setReadFrontier", "setReadShare", "setReadOffer", "setAskStart", "setMapped", "setStuck", "setFatal", "setFinishCandidate",
    "setPreferences", "setManifest", "setTitle", "keepSourceFile", "setReaderReady", "setHistoryState", "setPos", "readingDay"]);
  return new Proxy({} as ReaderUi, {
    get: (_target, name: string) => (...args: unknown[]) => {
      (uiCalls[name] ??= []).push(args[0]);
      if (!quiet.has(name)) log.push(`ui.${name}${args.length && typeof args[0] !== "function" ? ` ${JSON.stringify(args[0])}` : ""}`);
    },
  });
}
/** The engine, faked: it opens at once and hands the test the per-open reporting context. */
function fakeEngine(): ReaderEngine {
  const view = {};
  return {
    view: null,
    begin: () => ({ view: null, sectionAtom: [0, 1, 2], sectionIds: ["c1.xhtml", "c2.xhtml", "c3.xhtml"], release: () => log.push("engine.release"), updateHistory: () => {} }) as unknown as OpenedBook,
    loadFoliate: async () => [{ makeBook: async () => ({}) }, { Overlayer: { highlight: null } }],
    open: async (opened: OpenedBook, _file: Blob, _modules: unknown, context: PageReporting) => {
      reporting = context;
      (opened as { view: unknown }).view = view;
      log.push("engine.open");
      return true;
    },
    place: async (_opened: OpenedBook, target: unknown) => { log.push(`engine.place ${JSON.stringify(target)}`); },
    ready(this: { view: unknown }) { this.view = view; },
    close: () => log.push("engine.close"),
    applyPreferences: () => log.push("engine.applyPreferences"),
    goTo: async (target: unknown) => { log.push(`engine.goTo ${JSON.stringify(target)}`); },
    resetPass: async (epoch: number) => { log.push(`engine.resetPass ${epoch}`); },
    deselect: () => {},
    addHighlight: async () => {},
    deleteHighlight: async () => {},
  } as unknown as ReaderEngine;
}

/** What the real engine does on an admitted relocation (engine.ts), with a page's anchors (or,
 * `anchors: false`, a relocation without a range: only the position is reported). */
function relocate(atom: number, { offset = atom * 1000, words = 400, anchors: withAnchors = true } = {}) {
  // Both pages drop a relocation once the open is dead (engine.ts; host/bridgedPage.ts).
  if (reporting.isDead()) return;
  reporting.pagesRead.leave();
  if (!withAnchors) {
    reporting.report(`epubcfi(/6/${2 * atom + 4}!/4/2/1:0)`, offset, atom);
    return;
  }
  // As the engine's: the pass is read when the anchor is asked for (engine.ts, the relocate handler).
  const anchors = (edge: "start" | "end") => session.state.paused ? null
    : anchor(atom + 1, `${edge} of a page in chapter ${atom + 1}`, session.state.epoch);
  reporting.setAnchors(anchors);
  const start = anchors("start");
  if (start) reporting.readReporter.schedule(start);
  reporting.pagesRead.show(start, anchors("end"), words);
  reporting.report(`epubcfi(/6/${2 * atom + 4}!/4/2/1:0)`, offset, atom);
}

async function openSession(ports: Partial<SessionPorts> = {}, { hosted = false, bookId = "b" } = {}) {
  session = new ReaderSession({
    api: fakeApi(), isApiFailure, store: recordingStore(),
    outbox: { owner: () => owner, queuePosition: (_book, url, body) => log.push(`outbox.queue ${url} ${JSON.stringify(body)}`), flush: async () => { log.push("outbox.flush"); } },
    lifecycle: {
      onPageHide: (listener) => { lifecycle.pageHide = listener; return () => {}; },
      onOnline: () => () => {},
      onOfflineSync: (listener) => { lifecycle.offlineSync = listener; return () => {}; },
      onUncaughtError: () => () => {},
    },
    timers: { setTimeout: (callback, ms) => setTimeout(callback, ms), clearTimeout: (handle) => clearTimeout(handle as never) },
    download: async () => { log.push("download"); return new Blob(["epub"]); },
    ui: recordingUi(),
    ...ports,
  }, bookId, { ...DEFAULT_READER_PREFERENCES });
  session.engine = fakeEngine();
  close = session.open(hosted);
  await vi.advanceTimersByTimeAsync(5000);
  await vi.advanceTimersByTimeAsync(1000); // the opening page's reports are delivered
  log.length = 0;
}

beforeEach(() => {
  vi.useFakeTimers();
  log = [];
  server = { bookmark: 1, epoch: 0, version: 3, frontier: true, map: [1, 0, 0], skipped: null };
  owner = "local";
  lifecycle = {};
  uiCalls = {};
  holds = new Map();
  failures = new Map();
  stored = new Map();
});
afterEach(() => {
  close?.();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("opening", () => {
  test("asks for everything at once, in the web's order, then opens and places the book", async () => {
    session = new ReaderSession({
      api: fakeApi(), isApiFailure, store: recordingStore(),
      outbox: { owner: () => "local", queuePosition: () => {}, flush: async () => {} },
      lifecycle: { onPageHide: () => () => {}, onOnline: () => () => {}, onOfflineSync: () => () => {}, onUncaughtError: () => () => {} },
      timers: { setTimeout: (callback, ms) => setTimeout(callback, ms), clearTimeout: (handle) => clearTimeout(handle as never) },
      download: async () => { log.push("download"); return new Blob(["epub"]); },
      ui: recordingUi(),
    }, "b", { ...DEFAULT_READER_PREFERENCES });
    session.engine = fakeEngine();
    close = session.open(false);
    await vi.advanceTimersByTimeAsync(0);
    expect(log).toEqual([
      "GET read-map", "store.set litlet.position.client-id", "GET manifest", "GET books", "GET position",
      "GET preferences", "GET marks", "download", "GET read-offer", "store.set litlet.reader-preferences:b", "GET read-frontier",
      "engine.open", "engine.place {\"exact\":\"epubcfi(/6/4!/4/2/1:0)\"}",
    ]);
    expect(session.state).toMatchObject({ epoch: 0, version: 3, lastAtom: 1, maxAtom: 1, finished: 1, mapped: true });
  });
});

describe("the pre-question barrier (reader-webview.md 3.5)", () => {
  test("position, then the page's end anchor, then the page read, then the frontier", async () => {
    await openSession();
    relocate(1, { offset: 1400 });
    const asked = session.prepareReadContext();
    await vi.advanceTimersByTimeAsync(0);
    await expect(asked).resolves.toMatchObject({ id: "f" });
    expect(log.filter((entry) => !entry.startsWith("store.") && !entry.startsWith("ui."))).toEqual([
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1400,\"completed\":1,\"epoch\":0,\"base\":3}",
      "PUT read-frontier {\"atom\":2,\"quote\":\"end of a page in chapter 2\"}",
      "PUT read-page {\"start\":\"start of a page in chapter 2\",\"end\":\"end of a page in chapter 2\",\"skimmed\":false}",
      "GET read-frontier",
    ]);
  });

  test("a page turned while the position is being saved is saved too, before the frontier moves", async () => {
    await openSession();
    const hold = deferred<void>();
    holds.set("PUT position", hold);
    relocate(1, { offset: 1400 });
    await vi.advanceTimersByTimeAsync(700); // the debounced report is on its way, held
    const asked = session.prepareReadContext();
    relocate(2, { offset: 2000 }); // the reader turns the page during step 2
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET"))).toEqual([
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1400,\"completed\":1,\"epoch\":0,\"base\":3}",
    ]);
    hold.resolve();
    await vi.advanceTimersByTimeAsync(0);
    await asked;
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET"))).toEqual([
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1400,\"completed\":1,\"epoch\":0,\"base\":3}",
      "PUT position {\"cfi\":\"epubcfi(/6/8!/4/2/1:0)\",\"offset\":2000,\"completed\":2,\"epoch\":0,\"base\":4}",
      // A chapter was completed: its next label and marks are asked for before anything else.
      "GET manifest",
      "GET marks",
      // The first page's anchor waited on the held position; then the page asked about.
      "PUT read-frontier {\"atom\":2,\"quote\":\"start of a page in chapter 2\"}",
      "PUT read-frontier {\"atom\":3,\"quote\":\"end of a page in chapter 3\"}",
      "PUT read-page {\"start\":\"start of a page in chapter 3\",\"end\":\"end of a page in chapter 3\",\"skimmed\":false}",
      "GET read-frontier",
    ]);
  });

  test("refused while a reading-pass change is decided, with nothing sent", async () => {
    await openSession();
    relocate(1);
    session.state.paused = true;
    await expect(session.prepareReadContext()).rejects.toThrow("Finish changing the reading pass first.");
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET"))).toEqual([]);
  });

  test("a position the server refused stops the question before the frontier is asked", async () => {
    await openSession();
    relocate(1);
    failures.set("PUT position", new Failure("bad", 400));
    const asked = session.prepareReadContext();
    const failed = expect(asked).rejects.toThrow("bad");
    await vi.advanceTimersByTimeAsync(0);
    await failed;
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET")).map((entry) => entry.split(" {")[0]))
      .toEqual(["PUT position"]);
  });

  test("without the read map the frontier is null; another reading pass on the server fails the question", async () => {
    await openSession();
    server.frontier = false;
    await expect(session.prepareReadContext()).resolves.toBeNull();
    server.frontier = true;
    server.epoch = 1;
    await expect(session.prepareReadContext()).rejects.toThrow("Your reading pass changed. Reload before continuing.");
  });

  test("an anchor source that answers later (mobile) is waited for, and its earlier events drained, first", async () => {
    await openSession();
    relocate(1, { offset: 1400 });
    await vi.advanceTimersByTimeAsync(700); // the page's position and start anchor are delivered
    log.length = 0;
    const reply = deferred<{ anchor: ReadAnchor | null; drained: Promise<void> }>();
    const drained = deferred<void>();
    session.anchors = () => reply.promise;
    const asked = session.prepareReadContext();
    await vi.advanceTimersByTimeAsync(0);
    reply.resolve({ anchor: anchor(2, "the anchor the page sent"), drained: drained.promise });
    await vi.advanceTimersByTimeAsync(0);
    expect(log.some((entry) => entry.startsWith("PUT read-frontier"))).toBe(false);
    log.push("page events drained");
    drained.resolve();
    await asked;
    expect(log.filter((entry) => !entry.startsWith("store.") && !entry.startsWith("ui."))).toEqual([
      "page events drained",
      "PUT read-frontier {\"atom\":2,\"quote\":\"the anchor the page sent\"}",
      "PUT read-page {\"start\":\"start of a page in chapter 2\",\"end\":\"end of a page in chapter 2\",\"skimmed\":false}",
      "GET read-frontier",
    ]);
  });
});

describe("position reporting", () => {
  test("debounced 700 ms, versioned, sequenced through the injected store", async () => {
    await openSession();
    relocate(1, { offset: 1100, anchors: false });
    await vi.advanceTimersByTimeAsync(300);
    relocate(1, { offset: 1200, anchors: false });
    await vi.advanceTimersByTimeAsync(699);
    expect(log.some((entry) => entry.startsWith("PUT position"))).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(log.filter((entry) => entry.startsWith("PUT position") || entry.startsWith("store.set litlet.position"))).toEqual([
      "store.set litlet.position.client-sequence",
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1200,\"completed\":1,\"epoch\":0,\"base\":3}",
    ]);
  });

  test("a 409 in the same pass takes the server's version and sends the page again, once", async () => {
    await openSession();
    failures.set("PUT position", new Failure("version is ahead", 409));
    server.version = 9;
    relocate(1, { offset: 1300, anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET position") || entry === "ui.reopen")).toEqual([
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1300,\"completed\":1,\"epoch\":0,\"base\":3}",
      "GET position",
      "PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1300,\"completed\":1,\"epoch\":0,\"base\":9}",
    ]);
  });

  test("a 409 from a new reading pass cancels what is queued and reopens the book", async () => {
    await openSession();
    failures.set("PUT position", new Failure("old pass", 409));
    server.epoch = 1;
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log.filter((entry) => entry.startsWith("PUT") || entry.startsWith("GET position") || entry === "ui.reopen").map((entry) => entry.split(" {")[0]))
      .toEqual(["PUT position", "GET position", "ui.reopen"]);
    expect(session.state.epoch).toBe(1);
  });

  test("a 429 backs off 1 s, then 2 s", async () => {
    await openSession();
    failures.set("PUT position", new Failure("slow down", 429));
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    failures.set("PUT position", new Failure("slow down", 429));
    await vi.advanceTimersByTimeAsync(999);
    expect(log.filter((entry) => entry.startsWith("PUT position")).length).toBe(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(log.filter((entry) => entry.startsWith("PUT position")).length).toBe(2);
    await vi.advanceTimersByTimeAsync(1999);
    expect(log.filter((entry) => entry.startsWith("PUT position")).length).toBe(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(log.filter((entry) => entry.startsWith("PUT position")).length).toBe(3);
  });

  test("closing the book keeps the pending report in the outbox, then flushes it", async () => {
    await openSession();
    relocate(1, { offset: 1500 });
    close();
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("outbox") || entry.startsWith("PUT position")).map((entry) => entry.split(" {")[0]))
      .toEqual(["outbox.queue /api/books/b/position", "PUT position", "outbox.flush"]);
    // Kept on this pass's version, so the server can merge it (ADR 0031).
    expect(JSON.parse(log.find((entry) => entry.startsWith("outbox.queue"))!.split(" ").slice(2).join(" ")))
      .toMatchObject({ offset: 1500, completed_chapter: 1, position_epoch: 0, base_version: 3 });
  });
});

describe("start over and finish", () => {
  test("a new pass: reset, then the screen's hooks, the device's memory, and the new pass's data", async () => {
    await openSession();
    session.state.paused = true;
    await session.startNewPass(true, {
      onReset: () => log.push("hook.onReset"),
      forgetWelcomeBack: () => log.push("hook.forgetWelcomeBack"),
      onStarted: () => log.push("hook.onStarted"),
    });
    expect(log.filter((entry) => !entry.startsWith("ui.set") || entry.startsWith("ui.setSyncState"))).toEqual([
      "ui.setSyncState \"idle\"",
      "POST reset {\"epoch\":0,\"fresh\":true}",
      "hook.onReset",
      "GET read-map",
      "hook.forgetWelcomeBack",
      "store.remove mothli.lastPassage:local:b",
      "GET manifest",
      "GET marks",
      "engine.resetPass 1",
      "ui.setSyncState \"saved\"",
      "hook.onStarted",
    ]);
    expect(session.state).toMatchObject({ epoch: 1, paused: false, lastAtom: 0, maxAtom: 0, allowJump: false, toldThrough: -1 });
  });

  test("Finish book is an explicit completion, refused while the pass is being decided", async () => {
    await openSession();
    session.state.paused = true;
    session.finishBook({ cfi: "epubcfi(/6/8!/4/2/1:0)", offset: 3000 }, 3);
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.some((entry) => entry.startsWith("PUT position"))).toBe(false);
    session.state.paused = false;
    session.finishBook({ cfi: "epubcfi(/6/8!/4/2/1:0)", offset: 3000 }, 3);
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toEqual([
      "PUT position {\"cfi\":\"epubcfi(/6/8!/4/2/1:0)\",\"offset\":3000,\"completed\":3,\"epoch\":0,\"base\":3}",
    ]);
  });
});

describe("preferences", () => {
  test("cached in the injected store at once, saved to the server after 350 ms", async () => {
    await openSession();
    session.changePreferences({ ...DEFAULT_READER_PREFERENCES, font_size: "large" });
    expect(log).toEqual(["store.set litlet.reader-preferences:b", "engine.applyPreferences"]);
    await vi.advanceTimersByTimeAsync(350);
    expect(log.filter((entry) => entry.startsWith("PUT preferences")).length).toBe(1);
  });
});

// Review S3: spoiler- and position-relevant guards that no suite pinned, and their neighbours.
// Each test names the rule; the mutation that removes it fails here.
describe("what is reported, and when", () => {
  test("no position is reported while a reading-pass change is decided (Start over open)", async () => {
    await openSession();
    session.state.paused = true;
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toEqual([]);
    session.state.paused = false;
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toHaveLength(1);
  });

  test("Start over forgets the old pass's page: no anchor of it reaches the new pass", async () => {
    await openSession();
    relocate(1);
    await vi.advanceTimersByTimeAsync(1000);
    await session.startNewPass(false, { onReset: () => {}, forgetWelcomeBack: () => {}, onStarted: () => {} });
    expect(session.anchors).toBeNull();
    log.length = 0;
    await session.prepareReadContext();
    expect(log.filter((entry) => entry.startsWith("PUT read-frontier") || entry.startsWith("PUT read-page"))).toEqual([]);
  });

  test("an anchor from an earlier pass is dropped, before and after the position it waits on", async () => {
    await openSession();
    relocate(1);
    session.state.epoch = 1; // the pass changed before the anchor's delivery
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.filter((entry) => entry.startsWith("PUT read-frontier"))).toEqual([]);
    session.state.epoch = 0;
    server.epoch = 0;
    const hold = deferred<void>();
    holds.set("PUT position", hold);
    relocate(1, { offset: 1500 });
    await vi.advanceTimersByTimeAsync(700); // the anchor's delivery waits on the held position
    session.state.epoch = 1;                // and the pass changes meanwhile
    hold.resolve();
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("PUT read-frontier"))).toEqual([]);
  });

  test("once the server has no read map, no page anchor is sent again", async () => {
    await openSession();
    failures.set("PUT read-frontier", new Failure("the read map is off", 404));
    relocate(1);
    await vi.advanceTimersByTimeAsync(1000);
    relocate(2);
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.filter((entry) => entry.startsWith("PUT read-frontier"))).toHaveLength(1);
  });

  test("a page shown in an earlier pass is never counted as read in this one", async () => {
    await openSession();
    relocate(1);
    await vi.advanceTimersByTimeAsync(1000); // its position and anchor are delivered; it stays on screen
    session.state.epoch = 1;
    server.epoch = 1;
    log.length = 0;
    await session.prepareReadContext();
    expect(log.filter((entry) => entry.startsWith("PUT read-page"))).toEqual([]);
  });

  test("closing keeps only this pass's pending position on the device", async () => {
    await openSession();
    relocate(1, { anchors: false });
    session.state.epoch = 1;
    close();
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("outbox.queue"))).toEqual([]);
  });

  test("nothing is sent or kept for a reader who is no longer the one signed in", async () => {
    await openSession();
    owner = "someone-else";
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toEqual([]);
    relocate(2, { anchors: false });
    close(); // with that page still pending
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("PUT position") || entry.startsWith("outbox"))).toEqual([]);
  });

  test("a network error cannot unlock whole chapters using only the progress counter", async () => {
    failures.set("GET read-map", new Failure("unavailable", 503));
    await openSession();
    expect(session.searchMapKnown).toBe(false);
    await session.refreshSearchMap();
    expect(session.searchMapKnown).toBe(true);
    expect(session.state.mapped).toBe(true);
  });

  test("legacy servers without read maps keep chapter search", async () => {
    failures.set("GET read-map", new Failure("disabled", 404));
    await openSession();
    expect(session.state.mapped).toBe(false);
    expect(session.searchMapKnown).toBe(true);
  });

  test("a late search refresh cannot restore a chapter the reader just revoked", async () => {
    await openSession();
    const hold = deferred<void>();
    holds.set("GET read-map", hold);
    const refresh = session.refreshSearchMap();
    holds.delete("GET read-map");
    server.map[0] = 0;
    await session.markRead(0, false);
    expect(uiCalls.setReadShare.at(-1)).toMatchObject({0: 0});
    const count = uiCalls.setReadShare.length;
    hold.resolve();
    await refresh;
    expect(uiCalls.setReadShare).toHaveLength(count);
    server.map[0] = 1;
    await session.refreshSearchMap();
    expect(uiCalls.setReadShare.at(-1)).toMatchObject({0: 1});
  });

  test("the counter the reader's word moved is never left waiting, whether the word or the refresh fails", async () => {
    await openSession();
    session.state.lastSeenBookmark = 2;
    failures.set("PUT read-chapters", new Failure("no", 500));
    await expect(session.tellRead([1, 2])).rejects.toThrow();
    expect(session.state.toldThrough).toBe(2);
    await session.tellRead([1, 2]);
    expect(session.state.toldThrough).toBe(Infinity);
    failures.set("GET position", new Failure("no", 500));
    await session.refreshReadShare();
    expect(session.state.toldThrough).toBe(2);
  });
});

describe("what is shown", () => {
  const mark = (id: string, atom: number) => ({ id, kind: "bookmark", anchor: { cfi: `epubcfi(/6/${2 * atom + 2}!/4/2/1:0)`, atom },
    version: 1, created_at: "", updated_at: "", label: null, color: null, selected_text: null, body: null });

  test("local marks are shown only up to the chapter after the bookmark, and from the start after Start over", async () => {
    failures.set("GET marks", new Failure("no marks route", 404));
    stored.set("rc:reader-marks:b", JSON.stringify([mark("one", 1), mark("two", 2), mark("four", 3)]));
    await openSession();
    expect(session.state.marks.map((item) => item.id)).toEqual(["one", "two"]);
    await session.startNewPass(false, { onReset: () => {}, forgetWelcomeBack: () => {}, onStarted: () => {} });
    expect(session.state.marks.map((item) => item.id)).toEqual(["one"]);
  });

  test("local marks of a newly finished chapter appear with it, not before", async () => {
    failures.set("GET marks", new Failure("no marks route", 404));
    stored.set("rc:reader-marks:b", JSON.stringify([mark("one", 1), mark("two", 2), mark("three", 3), mark("four", 4)]));
    await openSession();
    expect(session.state.marks.map((item) => item.id)).toEqual(["one", "two"]);
    relocate(2, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(session.state.marks.map((item) => item.id)).toEqual(["one", "two", "three"]);
  });

  test("chapters gone past are offered once, unless the reader already said they skipped them", async () => {
    server.skipped = { atoms: [1], chapters: "Chapter 1" };
    stored.set("rc:skipped-declined:b", "[1]");
    await openSession();
    relocate(1);
    await session.prepareReadContext();
    expect((uiCalls.setReadOffer ?? []).filter((offer) => typeof offer === "function")).toEqual([]);
    stored.delete("rc:skipped-declined:b");
    await session.prepareReadContext();
    const offered = (uiCalls.setReadOffer ?? []).filter((offer) => typeof offer === "function") as ((current: null) => unknown)[];
    expect(offered.map((update) => update(null))).toMatchObject([{ kind: "skipped", atoms: [1] }]);
  });

  test("hosted mode never asks for the offer of chapters read elsewhere; local mode asks", async () => {
    await openSession({}, { hosted: true });
    expect(log).not.toContain("GET read-offer");
    close();
    log.length = 0;
    await openSession();
    expect(uiCalls.setAskStart).toBeDefined();
  });

  test("the first-open question is asked only of a book with nothing read and not asked before", async () => {
    server.map = [0, 0, 0];
    await openSession();
    expect(uiCalls.setAskStart).toEqual([false, true]);
    close();
    uiCalls = {};
    stored.set("rc:starting-place-asked:b", "yes");
    await openSession();
    expect(uiCalls.setAskStart).toEqual([false]);
  });

  test("the frontier the server has for another pass is not shown when the book opens", async () => {
    server.frontierEpoch = 1;
    await openSession();
    const updates = (uiCalls.setReadFrontier ?? []).filter((update) => typeof update === "function");
    expect(updates).toEqual([]);
  });

  test("a frontier from another pass, or behind the one shown, never replaces it", async () => {
    await openSession();
    const publish = (uiCalls.setReadFrontier ?? []).filter((update) => typeof update === "function").at(-1) as
      ((previous: unknown) => unknown) | undefined;
    const shown = { id: "a", atom: 2, offset: 5, position_epoch: 0, available_chapter: 2 };
    expect(publish?.(shown)).toBe(shown); // the latest frontier (f, atom 2, offset 1) is behind it
    relocate(1);
    session.state.epoch = 1;
    uiCalls.setReadFrontier = [];
    await vi.advanceTimersByTimeAsync(1000);
    expect(uiCalls.setReadFrontier.filter((update) => typeof update === "function")).toEqual([]);
  });
});

// Review S4: one session reads one book. The web makes a new one per book (ReaderPage); a host
// cannot reuse one for another book, nor open one twice.
describe("one session per book", () => {
  test("a session is made for one book and cannot be made without one", () => {
    expect(() => new ReaderSession({} as SessionPorts, "", { ...DEFAULT_READER_PREFERENCES })).toThrow();
    expect(new ReaderSession({} as SessionPorts, "b", { ...DEFAULT_READER_PREFERENCES }).bookId).toBe("b");
  });

  test("it opens once at a time; closed, it may open the same book again (a retry)", async () => {
    await openSession();
    expect(() => session.open(false)).toThrow("already open");
    close();
    close = session.open(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(log.filter((entry) => entry === "engine.open")).toHaveLength(1);
  });

  test("the next book's session carries nothing of the last one's pass, version or place", async () => {
    await openSession();
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    await session.startNewPass(false, { onReset: () => {}, forgetWelcomeBack: () => {}, onStarted: () => {} });
    const first = session;
    expect(first.state).toMatchObject({ epoch: 1, version: 5 });
    close();
    server = { ...server, bookmark: 0, epoch: 0, version: 0 };
    const queued: string[] = [];
    await openSession({ outbox: { owner: () => owner, queuePosition: (_book, url) => queued.push(url), flush: async () => {} } }, { bookId: "b2" });
    expect(session).not.toBe(first);
    expect(session.state).toMatchObject({ epoch: 0, version: 0, lastAtom: 0, maxAtom: 0, toldThrough: -1, lastSeenBookmark: null });
    relocate(0, { anchors: false });
    close();
    close = () => {};
    expect(queued).toEqual(["/api/books/b2/position"]);
  });
});

// Bugs found at 1624976 and reproduced in the reader core review (S5), pinned here as known bugs
// until the owner decided to fix them; each test now asserts the fixed behaviour.
describe("bugs found at 1624976, now fixed", () => {
  // FIXED (bug 1): after "read it fresh" on another device, the old view's page could claim a
  // chapter complete in the new pass (the reviewer reproduced `completed_chapter: 1,
  // position_epoch: 1` reaching the server). The session now retires the open before it takes the
  // new pass; "a pass changed under the open view" below covers every interleaving.
  test("BUG 1 (fixed): after a 409 from a new pass, the old view's next page is not reported", async () => {
    await openSession();
    failures.set("PUT position", new Failure("old pass", 409));
    server.epoch = 1;
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log).toContain("ui.reopen");
    // The old view is still live until the reopen is committed; a relocation there reports nothing.
    log.length = 0;
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toEqual([]);
  });

  // FIXED (bug 2): the pending position is still set aside before the reset (nothing of the old
  // pass may race it), but a reset the server refuses hands it back. "a reset the server refuses"
  // below covers the rest.
  test("BUG 2 (fixed): Start over whose reset fails keeps the last unsent page", async () => {
    await openSession();
    relocate(1, { anchors: false });
    failures.set("POST reset", new Failure("server error", 500));
    await expect(session.startNewPass(false, { onReset: () => {}, forgetWelcomeBack: () => {}, onStarted: () => {} }))
      .rejects.toThrow("server error");
    await vi.advanceTimersByTimeAsync(5000);
    expect(log.filter((entry) => entry.startsWith("PUT position")))
      .toEqual(["PUT position {\"cfi\":\"epubcfi(/6/6!/4/2/1:0)\",\"offset\":1000,\"completed\":1,\"epoch\":0,\"base\":3}"]);
  });

  // FIXED (bug 3): readerMarks.ts now uses the fallback positionClient.ts always had (uuid.ts).
  test("BUG 3 (fixed): local-mode marks are saved where crypto.randomUUID is missing (an insecure context)", async () => {
    failures.set("GET marks", new Failure("no marks route", 404));
    await openSession();
    vi.stubGlobal("crypto", {});
    await session.saveBookmark({ cfi: "epubcfi(/6/4!/4/2/1:0)", atom: 1 }, "");
    expect(uiCalls.setMarksStatus?.at(-1)).toBe("bookmark saved");
    const kept = JSON.parse(stored.get("rc:reader-marks:b") ?? "[]");
    expect(kept.map((mark: { id: string }) => mark.id)).toEqual([expect.stringMatching(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)]);
  });
});

describe("opening and closing", () => {
  test("a retry after a stall while placing opens at the chapter's start, once", async () => {
    await openSession();
    close();
    log.length = 0;
    session.state.fromChapterStart = true;
    close = session.open(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(log).toContain("engine.place {\"goTo\":\"c2.xhtml\"}");
    expect(session.state.fromChapterStart).toBe(false);
  });

  test("closing the book counts the page on screen when it was read", async () => {
    await openSession();
    relocate(1, { words: 20 });
    await vi.advanceTimersByTimeAsync(2000);
    log.length = 0;
    close();
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(log.filter((entry) => entry.startsWith("PUT read-page"))).toHaveLength(1);
  });

  test("an anchor of an earlier pass never hurries this pass's position", async () => {
    await openSession();
    relocate(1);              // its anchor belongs to pass 0
    session.state.epoch = 1;  // the pass changed; this pass's page is pending
    server.epoch = 1;
    session.report("epubcfi(/6/6!/4/2/1:0)", 1300, 1);
    await vi.advanceTimersByTimeAsync(400); // the anchor's delivery is due
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toEqual([]);
    await vi.advanceTimersByTimeAsync(300);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toHaveLength(1);
  });
});

// Bug 1, every way the old view could still reach the server once the pass changed under it: the
// 409 path and the offline-sync path (another device started over), the turn that races the
// handling, writes already queued, the barrier, Finish book and the page going away. Whatever the
// view does before the reopen tears it down, nothing of it is sent or kept.
describe("a pass changed under the open view", () => {
  /** Everything of the old view that could reach the server or the device's outbox. */
  const sent = () => log.filter((entry) => /^(PUT (position|read-frontier|read-page)|outbox\.queue)/.test(entry));
  async function passChangesBy409() {
    failures.set("PUT position", new Failure("old pass", 409));
    server.epoch = 1;
    relocate(1, { anchors: false, offset: 1100 });
    await vi.advanceTimersByTimeAsync(700);
    expect(log).toContain("ui.reopen");
    expect(session.state.epoch).toBe(1);
    log.length = 0;
  }

  test("a page turned, read and asked about before the reopen sends nothing", async () => {
    await openSession();
    await passChangesBy409();
    relocate(2, { words: 20 });               // a turn in the gap, with anchors
    await vi.advanceTimersByTimeAsync(2000);  // its debounces, and long enough to have been read
    session.finishBook({ cfi: "epubcfi(/6/8!/4/2/1:0)", offset: 3000 }, 3);
    await expect(session.prepareReadContext()).resolves.toMatchObject({ position_epoch: 1 });
    await vi.advanceTimersByTimeAsync(2000);
    close();                                  // the reopen tears the view down
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(sent()).toEqual([]);
  });

  test("nothing a page hands the session directly is sent either", async () => {
    await openSession();
    await passChangesBy409();
    expect(reporting.isDead()).toBe(true);
    const page = anchor(3, "a page of the old view", 1);
    reporting.report("epubcfi(/6/8!/4/2/1:0)", 2000, 2);
    reporting.readReporter.schedule(page);
    reporting.pagesRead.show(page, page, 20);
    reporting.setAnchors(() => page);
    await vi.advanceTimersByTimeAsync(2000);
    reporting.pagesRead.leave();
    await vi.advanceTimersByTimeAsync(0);
    expect(sent()).toEqual([]);
  });

  test("a turn while the 409 is being handled is not sent under the new pass", async () => {
    await openSession();
    failures.set("PUT position", new Failure("old pass", 409));
    server.epoch = 1;
    const canonical = deferred<void>();
    holds.set("GET position", canonical);
    relocate(1, { anchors: false, offset: 1100 });
    await vi.advanceTimersByTimeAsync(700);    // the PUT is refused; the canonical position is held
    relocate(2, { offset: 2000 });              // the reader turns meanwhile
    await vi.advanceTimersByTimeAsync(100);
    canonical.resolve();
    await vi.advanceTimersByTimeAsync(3000);
    close();
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(sent().filter((entry) => entry.includes("\"epoch\":1") || !entry.startsWith("PUT position"))).toEqual([]);
    expect(log.filter((entry) => entry.startsWith("PUT position")).map((entry) => JSON.parse(entry.slice(13)).epoch))
      .toEqual([0]);
  });

  test("another device's Start over, heard from the outbox, retires the view and its queued writes", async () => {
    await openSession();
    relocate(1, { offset: 1100 });             // its anchor and position are queued
    server.epoch = 1;
    lifecycle.offlineSync?.({ bookId: "b", failed: true });
    await vi.advanceTimersByTimeAsync(0);
    expect(log).toContain("ui.reopen");
    expect(session.state.epoch).toBe(1);
    log.length = 0;
    await vi.advanceTimersByTimeAsync(2000);   // the queued anchor and position come due
    relocate(2);
    await session.prepareReadContext();
    lifecycle.pageHide?.();
    close();
    close = () => {};
    await vi.advanceTimersByTimeAsync(0);
    expect(sent()).toEqual([]);
  });

  test("the page going away before the reopen keeps nothing of the old view (pagehide)", async () => {
    await openSession();
    await passChangesBy409();
    relocate(2, { anchors: false });
    lifecycle.pageHide?.();
    await vi.advanceTimersByTimeAsync(2000);
    expect(sent()).toEqual([]);
  });

  test("a 409 in the same pass still resends the page, once, and keeps the view", async () => {
    await openSession();
    failures.set("PUT position", new Failure("version is ahead", 409));
    server.version = 9;
    relocate(1, { anchors: false, offset: 1300 });
    await vi.advanceTimersByTimeAsync(700);
    expect(log).not.toContain("ui.reopen");
    expect(reporting.isDead()).toBe(false);
    relocate(2, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    expect(log.filter((entry) => entry.startsWith("PUT position"))).toHaveLength(3);
  });
});

// Bug 2: a reset the server refuses leaves the reader exactly where they were, nothing lost; a
// reset it accepts discards the old pass's unsent work, as it always did.
describe("a reset the server refuses", () => {
  const hooks = () => ({ onReset: () => log.push("hook.onReset"), forgetWelcomeBack: () => log.push("hook.forget"), onStarted: () => log.push("hook.started") });
  const positions = () => log.filter((entry) => entry.startsWith("PUT position")).map((entry) => JSON.parse(entry.slice(13)));

  test("changes nothing: same pass, same guard, the page still sent, no screen reset", async () => {
    await openSession();
    relocate(1, { anchors: false });
    session.state.paused = true; // the Start over note is open
    const before = { ...session.state };
    log.length = 0;
    failures.set("POST reset", new Failure("server error", 500));
    await expect(session.startNewPass(true, hooks())).rejects.toThrow("server error");
    expect(log.filter((entry) => entry.startsWith("hook."))).toEqual([]);
    expect(session.state).toMatchObject({ epoch: before.epoch, version: before.version, lastAtom: before.lastAtom, maxAtom: before.maxAtom, paused: true });
    expect(log.filter((entry) => entry.startsWith("ui.setSyncState"))).toEqual(["ui.setSyncState \"idle\"", "ui.setSyncState \"pending\""]);
    await vi.advanceTimersByTimeAsync(700);
    expect(positions()).toMatchObject([{ offset: 1000, completed: 1, epoch: 0 }]);
  });

  test("keeps a Finish book affirmation set aside, and sends it before the newer page", async () => {
    await openSession();
    const held = deferred<void>();
    holds.set("PUT position", held);           // the affirmation is in flight
    session.finishBook({ cfi: "epubcfi(/6/8!/4/2/1:0)", offset: 3000 }, 3);
    await vi.advanceTimersByTimeAsync(0);
    relocate(2, { anchors: false });
    failures.set("POST reset", new Failure("server error", 500));
    await expect(session.startNewPass(false, hooks())).rejects.toThrow("server error");
    failures.set("PUT position", new Failure("network", 503));
    held.resolve();                             // and fails, set aside
    await vi.advanceTimersByTimeAsync(1000);
    expect(positions().map((sent) => sent.completed)).toEqual([3, 3, 2]); // held, resent, then the page
  });

  test("resends a write that failed while it was set aside, and not one the server answered", async () => {
    await openSession();
    const held = deferred<void>();
    holds.set("PUT position", held);
    relocate(1, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);    // in flight
    failures.set("POST reset", new Failure("server error", 500));
    const refused = expect(session.startNewPass(false, hooks())).rejects.toThrow("server error");
    failures.set("PUT position", new Failure("network", 503));
    held.resolve();                             // the write in flight fails meanwhile
    await refused;
    await vi.advanceTimersByTimeAsync(1000);
    expect(positions().map((sent) => sent.offset)).toEqual([1000, 1000]);

    log.length = 0;
    const answered = deferred<void>();
    holds.set("PUT position", answered);
    relocate(2, { anchors: false });
    await vi.advanceTimersByTimeAsync(700);
    failures.set("POST reset", new Failure("server error", 500));
    const refusedAgain = expect(session.startNewPass(false, hooks())).rejects.toThrow("server error");
    answered.resolve();                         // this time the server answers it
    await refusedAgain;
    await vi.advanceTimersByTimeAsync(1000);
    expect(positions().map((sent) => sent.offset)).toEqual([2000]);
  });

  test("a reset the server accepts still discards the old pass's unsent page", async () => {
    await openSession();
    relocate(1, { anchors: false });
    await session.startNewPass(false, hooks());
    await vi.advanceTimersByTimeAsync(2000);
    expect(positions()).toEqual([]);
    expect(log).toContain("hook.started");
  });
});

test("a bookmark on a skipped-ahead page waits for its position, never counting a page read", async () => {
  const api = fakeApi();
  api.createBookmark = async (_id, { anchor }, epoch) => {
    log.push(`POST bookmark ${epoch}`);
    return { id: "one", kind: "bookmark", anchor } as never;
  };
  await openSession({ api });
  const hold = deferred<void>();
  holds.set("PUT position", hold);
  relocate(2, { anchors: false });
  const save = session.saveBookmark({ atom: 3, cfi: "epubcfi(/6/8)" }, "");
  await vi.advanceTimersByTimeAsync(0);
  expect(log.some((item) => item.startsWith("PUT position"))).toBe(true);
  expect(log).not.toContain("POST bookmark 0");
  hold.resolve();
  await save;
  expect(log).toContain("POST bookmark 0");
  expect(log.some((item) => item.startsWith("PUT read-page"))).toBe(false);
});

test("opening a synced spot on a wider screen does not move it back to the new page start", async () => {
  const api = fakeApi();
  const position = api.position;
  api.position = async id => ({ ...await position(id), current_offset: 1450 });
  await openSession({ api }, { hosted: true });
  reporting.report("initial", 1150, 1, { section: 0, page: 2, pages: 8 });
  reporting.report("fonts", 1100, 1, { section: 0, page: 3, pages: 10 });
  reporting.report("image", 1080, 1, { section: 0, page: 3, pages: 10 });
  await vi.advanceTimersByTimeAsync(1200);
  expect(log.filter(s => s.startsWith("PUT position"))).toEqual([]);
  reporting.report("turn", 1800, 1, { section: 0, page: 4, pages: 10 });
  await vi.advanceTimersByTimeAsync(1200);
  expect(log.filter(s => s.startsWith("PUT position"))).toEqual([expect.stringContaining('"offset":1800')]);
});

test("a cached spot still sends its landing against the kept version to reconcile another device", async () => {
  const api = fakeApi();
  const position = api.position;
  api.position = async id => ({ ...await position(id), current_offset: 1450 });
  api.needsPositionConfirmation = () => true;
  await openSession({ api }, { hosted: true });
  relocate(1, { offset: 1200 });
  await vi.advanceTimersByTimeAsync(1200);
  expect(log.filter(s => s.startsWith("PUT position"))).toEqual([expect.stringContaining('"base":3')]);
});
