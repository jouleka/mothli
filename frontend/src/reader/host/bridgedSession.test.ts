// @vitest-environment node
/** The web's `ReaderSession` driving a page across the bridge (`BridgedPage` + `ReaderHostClient`
 * + the page's `PageChannel`), against the same session driving a page in process, as the web does.
 * Same script, same requests in the same order: the bridge changes nothing (reader-webview.md 7.1
 * point 2). And the barrier's failure rule: a page that dies before the anchor is known means no
 * question is sent (3.5, W0 B3 kill variant). Plain Node: this is the half the mobile app runs. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Manifest, PutPosition, ReadAnchor, ReaderMark } from "../../api";
import { DEFAULT_READER_PREFERENCES } from "../readerPreferenceState";
import { applyRelocation, type PageAnchors } from "../core/applyRelocation";
import type { PageReporting } from "../core/engine";
import type { ReaderPagePort } from "../core/pagePort";
import type { ApiFailure, KeyValueStore, ReaderApi, ReaderUi } from "../core/ports";
import { ReaderSession, type ReadingState, type SessionPorts } from "../core/session";
import { createBridgedReaderSession, hostedBookFile } from "./bridgedPage";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import { PageUnavailable, type CommandPayload, type Relocation } from "./protocol";

// ---------------------------------------------------------------------------------------------
// A book of three chapters, four pages each. Page `n` (0-based through the book) is in chapter
// floor(n / 4); the page computes the relocation as the engine would.

const PAGES_PER_CHAPTER = 4;
const cfiOf = (page: number) => `epubcfi(/6/${2 * Math.floor(page / PAGES_PER_CHAPTER) + 4}!/4/${2 * (page % PAGES_PER_CHAPTER) + 2}/1:0)`;
const manifest = {
  book_id: "b", atom_set_version: "v", mode: "file-driven",
  atoms: [1, 2, 3].map((ordinal) => ({ ordinal, href: `c${ordinal}.xhtml`, title: `Chapter ${ordinal}`, part_label: "", char_len: 4000 })),
} as Manifest;

/** What the page knows: the guard's and anchors' inputs. */
type PageState = { epoch: number; paused: boolean };
function relocationOf(page: number, state: PageState): { relocation: Relocation; anchors: PageAnchors } {
  const atom = Math.floor(page / PAGES_PER_CHAPTER);
  const anchors: PageAnchors = (edge) => state.paused ? null
    : { atom: atom + 1, quote: `${edge} of page ${page}`, prefix: "", cfi: cfiOf(page), position_epoch: state.epoch };
  const inChapter = page % PAGES_PER_CHAPTER;
  return {
    anchors,
    relocation: {
      cfi: cfiOf(page), section: atom + 1, geometry: { section: atom + 1, page: inChapter + 1, pages: PAGES_PER_CHAPTER + 2 }, blank: false,
      admitted: {
        atom, currentAnchor: { cfi: cfiOf(page), atom: atom + 1 },
        report: { cfi: cfiOf(page), offset: atom * 4000 + inChapter * 1000, completedChapter: atom },
        finishCandidate: null,
        page: { start: anchors("start"), end: anchors("end"), words: 30 },
        minutesLeft: 3, lastPassageText: `The text of page ${page}, long enough to be where the reader stopped.`,
      },
    },
  };
}

// ---------------------------------------------------------------------------------------------
// The server, recording.

type Deferred = { promise: Promise<void>; resolve: () => void };
const deferred = (): Deferred => { let resolve!: () => void; const promise = new Promise<void>((done) => { resolve = done; }); return { promise, resolve }; };
let log: string[];
let holds: Map<string, Deferred>;
let server: { bookmark: number; epoch: number; version: number };
/** Set to refuse the next position PUT with a 409 from a pass another device started. */
let anotherPassNext = false;
class Conflict extends Error { readonly status = 409; }

async function answer<T>(call: string, value: () => T): Promise<T> {
  log.push(call);
  const key = call.split(" {")[0];
  const hold = holds.get(key);
  if (hold) { holds.delete(key); await hold.promise; }
  return value();
}
const frontier = (atom = 1) => ({ id: "f", atom, offset: 1, position_epoch: server.epoch, available_chapter: server.bookmark + 1 });
function fakeApi(): ReaderApi {
  return {
    manifest: () => answer("GET manifest", () => manifest),
    books: () => answer("GET books", () => [{ book_id: "b", title: "B", author: null }]),
    position: () => answer("GET position", () => ({ bookmark: server.bookmark, cfi: cfiOf(1), position_epoch: server.epoch, position_version: server.version }) as never),
    readerPreferences: () => answer("GET preferences", () => ({})),
    putReaderPreferences: (_id, body) => answer("PUT preferences", () => ({ ...body, preference_version: 1 })),
    readerMarks: () => answer("GET marks", () => ({ as_of_chapter: 1, marks: [] as ReaderMark[] })),
    createHighlight: (_id, value) => answer("POST highlight", () => ({ id: "h1", kind: "highlight", anchor: value.anchor, color: value.color, selected_text: value.selected_text, body: null, label: null, version: 1, created_at: "", updated_at: "" })),
    createAnnotation: () => { throw new Error("not used"); },
    createBookmark: () => { throw new Error("not used"); },
    deleteReaderMark: () => { throw new Error("not used"); },
    putPosition: (_id, cfi, offset, completed, epoch, base) =>
      answer(`PUT position ${JSON.stringify({ cfi, offset, completed, epoch, base })}`, () => {
        if (anotherPassNext) {
          anotherPassNext = false;
          server.epoch += 1; server.version += 1; server.bookmark = 0;
          throw new Conflict("the reading pass changed");
        }
        server.version += 1;
        server.bookmark = Math.max(server.bookmark, completed);
        return { bookmark: server.bookmark, position_epoch: server.epoch, position_version: server.version } as PutPosition;
      }),
    resetPosition: (_id, epoch) => answer(`POST reset ${JSON.stringify({ epoch })}`, () => {
      server.epoch += 1; server.version += 1; server.bookmark = 0;
      return { bookmark: 0, cfi: null, position_epoch: server.epoch, position_version: server.version } as never;
    }),
    readFrontier: (_id, sent?: ReadAnchor) => sent
      ? answer(`PUT read-frontier ${JSON.stringify({ quote: sent.quote, epoch: sent.position_epoch })}`, () => frontier(sent.atom))
      : answer("GET read-frontier", () => frontier()),
    readMap: () => answer("GET read-map", () => ({ chapters: [1, 2, 3].map((atom) => ({ atom, read: 0 })) })),
    readPage: (_id, start, end, skimmed) => answer(`PUT read-page ${JSON.stringify({ start: start.quote, end: end.quote, skimmed })}`, () => ({ ...frontier(), skipped: null })),
    readChapters: () => answer("PUT read-chapters", () => frontier()),
    readOffer: () => answer("GET read-offer", () => ({ offer: null })),
  };
}
const store = (): KeyValueStore => { const kept = new Map<string, string>(); return { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => { kept.set(k, v); }, removeItem: (k) => { kept.delete(k); } }; };
const quietUi = () => new Proxy({} as ReaderUi, { get: () => () => {} });
function ports(over: Partial<SessionPorts> = {}): SessionPorts {
  return {
    api: fakeApi(), isApiFailure: (_reason): _reason is never => false, store: store(),
    outbox: { owner: () => "local", queuePosition: () => {}, flush: async () => {} },
    lifecycle: { onPageHide: () => () => {}, onOnline: () => () => {}, onOfflineSync: () => () => {}, onUncaughtError: () => () => {} },
    timers: { setTimeout: (callback, ms) => setTimeout(callback, ms), clearTimeout: (handle) => clearTimeout(handle as never) },
    download: async () => hostedBookFile({ url: "https://reader.mothli.invalid/book/AAAAAAAAAAAAAAAAAAAAAA", size: 1000, name: "book.epub" }),
    ui: quietUi(),
    ...over,
  };
}

// ---------------------------------------------------------------------------------------------
// Two ways to run the same session: the page in process (the web), and across the bridge.

type Driver = { session: ReaderSession; turn(): Promise<void>; kill(): void; commands: string[] };

/** The web: the engine runs the relocation's effects in its own handler (`engine.ts`). */
function inProcess(): Driver {
  const session = new ReaderSession(ports(), "b", { ...DEFAULT_READER_PREFERENCES });
  let page = 0;
  let reporting: PageReporting;
  const displayed = { cfi: null as string | null };
  const show = () => {
    const { relocation, anchors } = relocationOf(page, session.state);
    applyRelocation(relocation, anchors, { reporting, ui: session.ports.ui, store: session.ports.store, paused: () => session.state.paused, epoch: () => session.state.epoch, displayed });
  };
  const engine: ReaderPagePort = {
    begin: () => ({ sectionIds: [], sectionAtom: [], release: () => {}, updateHistory: () => {} }),
    loadFoliate: async () => [{ makeBook: async () => ({}) }, { Overlayer: { highlight: null } }],
    open: async (_opened, _file, _modules, context) => { reporting = context; return true; },
    place: async () => { page = 1; show(); },
    ready: () => {}, close: () => {}, deselect: () => {}, applyPreferences: () => {},
    goTo: async (target) => { page = Number(target); show(); },
    resetPass: async () => { page = 0; show(); },
    addHighlight: async () => {}, deleteHighlight: async () => {},
  };
  session.engine = engine;
  return {
    session, commands: [],
    turn: async () => { await Promise.resolve(); page += 1; show(); },
    kill: () => { throw new Error("the web's page cannot die apart from its session"); },
  };
}

/** Mobile: the page is a `PageChannel` (the host page's bridge) with a scripted engine; native is
 * the client, `BridgedPage` and the same session. Messages cross asynchronously, as in a WebView. */
function bridged(over: Partial<SessionPorts> = {}): Driver {
  const commands: string[] = [];
  let page = 0;
  const pageState: PageState & { finished: number; mapped: boolean } = { epoch: 0, paused: false, finished: 0, mapped: false };
  let anchors: PageAnchors | null = null;
  let anchorSeq: number | null = null;
  let dead = false;
  let channel: PageChannel;
  const relocate = () => {
    const { relocation, anchors: pageAnchors } = relocationOf(page, pageState);
    const seq = channel.event("relocate", relocation);
    anchors = pageAnchors;
    anchorSeq = seq;
  };
  const handler: CommandHandler = (type, payload, reply) => {
    commands.push(type === "setReadingState" ? `setReadingState ${JSON.stringify(payload)}` : type);
    const later = (work: () => void) => setTimeout(() => { if (!dead) work(); }, 1);
    switch (type) {
      case "init": return reply.ok({});
      case "open": {
        const open = payload as CommandPayload<"open">;
        Object.assign(pageState, { epoch: open.state.epoch, paused: open.state.reportingPaused, finished: open.state.finished, mapped: open.state.mapped });
        return later(() => {
          channel.event("opening", { stage: "unpacking" });
          channel.event("opened", { sections: 5, sectionAtom: [-1, 0, 1, 2, -1], toc: [] });
          page = open.saved.cfi === cfiOf(1) ? 1 : 0;
          relocate();
          channel.event("ready", { history: { back: false, forward: false } });
          reply.ok({ sections: 5 });
        });
      }
      case "setReadingState": {
        const next = payload as CommandPayload<"setReadingState">;
        Object.assign(pageState, { epoch: next.epoch, paused: next.reportingPaused, finished: next.finished, mapped: next.mapped });
        return reply.ok({});
      }
      case "resetPass":
        pageState.epoch = (payload as CommandPayload<"resetPass">).epoch;
        return later(() => { page = 0; relocate(); reply.ok({}); });
      case "turn": return later(() => { page += 1; relocate(); reply.ok({}); });
      case "anchors": return later(() => reply.okNow({ anchor: anchors?.((payload as CommandPayload<"anchors">).edge) ?? null, relocationSeq: anchorSeq }));
      default: return reply.ok({});
    }
  };
  const client = new ReaderHostClient({
    transport: { send: (json) => setTimeout(() => { if (!dead) channel.deliver(json); }, 0) },
    init: { platform: "ios", reducedMotion: false, mode: "reader" },
    randomBytes: (n) => new Uint8Array(randomBytes(n)),
  });
  channel = new PageChannel({
    post: (json) => setTimeout(() => { if (!dead) client.receive(json); }, 0),
    randomBytes: (n) => new Uint8Array(randomBytes(n)), stringify: JSON.stringify, commit: "test",
    features: { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true },
  });
  channel.start(handler);
  const { session } = createBridgedReaderSession(ports(over), "b", { ...DEFAULT_READER_PREFERENCES }, client);
  return {
    session, commands,
    turn: () => client.command("turn", { direction: "next" }).then(() => undefined),
    kill: () => { dead = true; client.pageGone("page process gone"); },
  };
}

let close: (() => void) | null = null;
beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-11-30T09:00:00Z") });
  log = [];
  holds = new Map();
  server = { bookmark: 0, epoch: 0, version: 1 };
  anotherPassNext = false;
});
afterEach(() => {
  close?.();
  close = null;
  vi.useRealTimers();
});

async function open(driver: Driver) {
  await vi.advanceTimersByTimeAsync(10); // hello, init
  close = driver.session.open(false);
  await vi.advanceTimersByTimeAsync(6000); // the data, the map probe, the page placed, the first report
}

/** "Read three pages, turn, ask while turning again" (W0 B3), the web's barrier. */
/** A page turn, with time for the page's answer to cross the bridge. */
async function turn(driver: Driver, settle = 20) {
  const turned = driver.turn();
  await vi.advanceTimersByTimeAsync(settle);
  await turned;
}

async function readAndAsk(driver: Driver, { turnDuringFlush = false } = {}) {
  await open(driver);
  for (let i = 0; i < 3; i += 1) {
    await turn(driver);
    await vi.advanceTimersByTimeAsync(2000);
  }
  await turn(driver);
  await vi.advanceTimersByTimeAsync(300); // inside the 700 ms position debounce
  const hold = deferred();
  if (turnDuringFlush) holds.set("PUT position", hold);
  const asked = driver.session.prepareReadContext().then(() => log.push("ASK"), (error) => log.push(`NO ASK ${error.message}`));
  if (turnDuringFlush) {
    await vi.advanceTimersByTimeAsync(800); // the flush has sent the held PUT
    await turn(driver);
    hold.resolve();
  }
  await vi.advanceTimersByTimeAsync(3000);
  await asked;
  return log.slice();
}

describe("the session across the bridge sends what the web sends", () => {
  test("opening, reading on, and the barrier before a question: the same requests in the same order", async () => {
    const web = await readAndAsk(inProcess());
    close?.(); close = null;
    log = []; server = { bookmark: 0, epoch: 0, version: 1 };
    const mobile = await readAndAsk(bridged());
    expect(mobile).toEqual(web);
    // The barrier as the spec traces it (3.5): positions, then the frontier, the page, the check.
    const lastPosition = web.map((entry) => entry.startsWith("PUT position")).lastIndexOf(true);
    const barrier = web.slice(lastPosition);
    expect(barrier.map((entry) => entry.split(" {")[0])).toEqual(["PUT position", "PUT read-frontier", "PUT read-page", "GET read-frontier", "ASK"]);
    expect(web.filter((entry) => entry.startsWith("PUT read-page"))).toEqual([
      'PUT read-page {"start":"start of page 1","end":"end of page 1","skimmed":false}',
      'PUT read-page {"start":"start of page 2","end":"end of page 2","skimmed":false}',
      'PUT read-page {"start":"start of page 3","end":"end of page 3","skimmed":false}',
      'PUT read-page {"start":"start of page 4","end":"end of page 4","skimmed":false}',
      'PUT read-page {"start":"start of page 5","end":"end of page 5","skimmed":false}', // confirmed by the barrier
    ]);
  });

  test("a turn during the position flush (step 2): the new page's anchor is the one sent, as on the web", async () => {
    const web = await readAndAsk(inProcess(), { turnDuringFlush: true });
    close?.(); close = null;
    log = []; server = { bookmark: 0, epoch: 0, version: 1 };
    const mobile = await readAndAsk(bridged(), { turnDuringFlush: true });
    // The spec's comparison for a race (3.5, 7.4): how many read-frontier PUTs go out depends on
    // timing (the bridge's round trip lets the reporter's own debounce fire once more), so they are
    // compared collapsed; every other request, and the anchor the barrier sends last, are equal.
    const others = (list: string[]) => list.filter((entry) => !entry.startsWith("PUT read-frontier"));
    const collapsed = (list: string[]) => list.map((entry) => entry.split(" {")[0]).filter((kind, i, all) => kind !== all[i - 1]);
    expect(others(mobile)).toEqual(others(web));
    expect(collapsed(mobile)).toEqual(collapsed(web));
    const lastFrontier = (list: string[]) => list.filter((entry) => entry.startsWith("PUT read-frontier")).at(-1);
    expect(lastFrontier(mobile)).toEqual(lastFrontier(web));
    expect(web.at(-1)).toBe("ASK");
    const sent = web.filter((entry) => entry.startsWith("PUT read-frontier")).at(-1);
    expect(sent).toContain("end of page 6"); // the page turned to during step 2
  });
});

describe("the barrier when the page dies (3.5, W0 B3 kill variant)", () => {
  test("killed during the position flush: the barrier rejects PageUnavailable and no question is sent", async () => {
    const driver = bridged();
    await open(driver);
    await turn(driver);
    await vi.advanceTimersByTimeAsync(300);
    const hold = deferred();
    holds.set("PUT position", hold);
    const from = log.length;
    const asked = driver.session.prepareReadContext().then(() => "asked", (error) => error);
    await vi.advanceTimersByTimeAsync(800);
    expect(log.at(-1)).toMatch(/^PUT position/); // step 2 is waiting on the server
    driver.kill();
    hold.resolve();
    await vi.advanceTimersByTimeAsync(5000);
    const outcome = await asked;
    expect(outcome).toBeInstanceOf(PageUnavailable);
    expect((outcome as Error).message).toBe("PageUnavailable: page process gone");
    // Step 6 (the frontier fetched for the question) never ran: no question.
    expect(log.slice(from)).not.toContain("GET read-frontier");
  });
});

describe("the reading state is mirrored to the page (3.2)", () => {
  test("pause, the chapter counter and Start over reach the page in order, Start over as resetPass", async () => {
    const driver = bridged();
    await open(driver);
    const { session } = driver;
    const state = session.state as ReadingState;
    driver.commands.length = 0;
    state.paused = true;
    state.finished = 1;
    await vi.advanceTimersByTimeAsync(10);
    expect(driver.commands).toEqual([
      'setReadingState {"epoch":0,"finished":0,"mapped":true,"reportingPaused":true}',
      'setReadingState {"epoch":0,"finished":1,"mapped":true,"reportingPaused":true}',
    ]);
    driver.commands.length = 0;
    const started = session.startNewPass(false, { onReset: () => {}, forgetWelcomeBack: () => {}, onStarted: () => log.push("started") });
    await vi.advanceTimersByTimeAsync(1000);
    await started;
    expect(driver.commands).toContain("resetPass");
    expect(driver.commands.filter((entry) => entry.startsWith("setReadingState")).at(-1)).toContain('"epoch":1');
    expect(log).toContain("started");
    // The next page reports under the new pass.
    await turn(driver);
    await vi.advanceTimersByTimeAsync(2000);
    expect(log.filter((entry) => entry.startsWith("PUT position")).at(-1)).toContain('"epoch":1');
  });
});

// Bug 1 at 1624976, fixed host-side (core/session.ts, `retire`): the page learns the new pass at
// once (`setReadingState`) and goes on stamping its anchors with it, so only the session can keep
// the old view's pages from being reported under the new pass.
describe("a pass changed under the open page, across the bridge", () => {
  test("after a 409 from a new pass, nothing the old page still sends is reported or read", async () => {
    const driver = bridged({ isApiFailure: (reason: unknown): reason is ApiFailure => reason instanceof Conflict });
    await open(driver);
    await turn(driver);
    await vi.advanceTimersByTimeAsync(2000);
    anotherPassNext = true;
    await turn(driver);
    await vi.advanceTimersByTimeAsync(800); // its position is refused; the session learns pass 1
    expect(driver.session.state.epoch).toBe(1);
    expect(driver.commands.some((entry) => entry.startsWith("setReadingState") && entry.includes('"epoch":1'))).toBe(true);
    const from = log.length;
    for (let i = 0; i < 2; i += 1) {   // the page, not yet torn down, turns on, under its new stamp
      await turn(driver);
      await vi.advanceTimersByTimeAsync(2000);
    }
    const asked = driver.session.prepareReadContext();
    await vi.advanceTimersByTimeAsync(3000); // the barrier's round trips across the bridge
    await asked;
    close?.(); close = null;
    await vi.advanceTimersByTimeAsync(1000);
    expect(log.slice(from).filter((entry) => /^PUT (position|read-frontier|read-page)/.test(entry))).toEqual([]);
  });
});

describe("a restore into a new page, across the bridge", () => {
  // The app restores a page whose process was killed by opening the book in a new page
  // (`BridgedPage.place`). That page's first relocation is its own report of the place, never a
  // repeat of the old page's last one: it is applied as 76eb6de applied it. A repeat on the same
  // page with nothing changed is still dropped.
  test("the new page's first relocation, on the same page, reports the place again", async () => {
    server.bookmark = 0;
    const driver = bridged();
    await open(driver); // the book opens on page 1 (cfiOf(1))
    await vi.advanceTimersByTimeAsync(3000);
    const engine = driver.session.engine as unknown as { place(opened: unknown, target: unknown): Promise<void>; current: { opened: unknown } };
    const positions = () => log.filter((entry) => entry.startsWith("PUT position"));
    const before = positions().length;
    const placed = engine.place(engine.current.opened, { exact: cfiOf(1) }); // the restore's open
    await vi.advanceTimersByTimeAsync(3000);
    await placed;
    expect(positions().slice(before).map((entry) => JSON.parse(entry.slice(entry.indexOf("{"))).cfi)).toEqual([cfiOf(1)]);
  });
});
