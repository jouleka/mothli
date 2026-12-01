// @vitest-environment jsdom
/** The reader-view device re-run (Android, after a page kill and the page's reload): the client
 * rejected a relocate with "$.payload.geometry.page: not an integer", the seq stayed a gap no replay
 * could fill, and the instance broke. foliate's paginator had no size yet: its `page` and `pages`
 * (paginator.js:810-815) were NaN or Infinity, which the engine passed on as geometry, JSON made
 * `null`, and the schema refused. Here the real engine, with a paginator of no size, through the
 * page channel to the client, as the host page does. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Manifest } from "../../api";
import { DEFAULT_READER_PREFERENCES } from "../readerPreferenceState";
import { isBlankPage, ReaderEngine, shownGeometry, type EngineState, type FoliateModules, type PageSink } from "../core/engine";
import type { ReaderUi } from "../core/ports";
import { ReaderHostClient } from "./client";
import { PageChannel } from "./pageChannel";
import type { Features, Relocation } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const SECTIONS = ["cover.xhtml", "c1.xhtml", "c2.xhtml"];

class SizelessView extends HTMLElement {
  renderer = Object.assign(document.createElement("div"), { page: 1, pages: 5, setStyles: () => {} });
  history = Object.assign(new EventTarget(), { canGoBack: false, canGoForward: false });
  async open() {}
  async addAnnotation() {}
  getCFI() { return "epubcfi(/6/4!/4/2/1:0)"; }
}
customElements.define("foliate-view", SizelessView);

function pageRange() {
  const doc = document.implementation.createHTMLDocument("section");
  doc.body.innerHTML = "<p>It was on a dreary night of November that I beheld the accomplishment of my toils.</p>";
  const range = doc.createRange();
  range.selectNodeContents(doc.querySelector("p")!);
  return range;
}

let view: SizelessView;
let relocations: Relocation[];
async function openEngine() {
  const state: EngineState = { lastAtom: 0, maxAtom: 0, allowJump: false, mapped: false, finished: 0, epoch: 0, paused: false, marks: [], sectionAtom: [] };
  const engine = new ReaderEngine(state, new Proxy({} as ReaderUi, { get: () => () => {} }), { getItem: () => null, setItem: () => {}, removeItem: () => {} }, () => null);
  const sink: PageSink = {
    manifest: { book_id: "b", mode: "file-driven", atoms: ["c1.xhtml", "c2.xhtml"].map((href, i) => ({ ordinal: i + 1, href, title: `Chapter ${i + 1}`, part_label: "", char_len: 1000 })) } as unknown as Manifest,
    isDead: () => false,
    relocate: (relocation) => relocations.push(JSON.parse(JSON.stringify(relocation)) as Relocation),
  };
  const modules = [
    { makeBook: async () => ({ sections: SECTIONS.map((id) => ({ id })), toc: [] }) },
    { Overlayer: { highlight: null } },
  ] as unknown as FoliateModules;
  const opened = engine.begin();
  await engine.open(opened, new Blob(), modules, sink, { ...DEFAULT_READER_PREFERENCES }, () => {});
  engine.ready(opened);
  view = opened.view as unknown as SizelessView;
}
/** A relocation while foliate's paginator has the given (sizeless) page numbers. */
function relocate(page: number, pages: number) {
  Object.assign(view.renderer, { page, pages });
  view.dispatchEvent(new CustomEvent("relocate", { detail: { cfi: "epubcfi(/6/4!/4/2/1:0)", range: pageRange(), section: { current: 1 } } }));
}

beforeEach(() => { relocations = []; });

// What foliate's getters give with no size: 0/0, a positive start over 0, and so on.
const SIZELESS: [string, number, number][] = [
  ["start 0, size 0: NaN and NaN", NaN, NaN],
  ["a scroll position, size 0: Infinity and Infinity", Infinity, Infinity],
  ["a scroll position, view of no size: Infinity and NaN", Infinity, NaN],
];

describe("a relocation while foliate's paginator has no size", () => {
  test.each(SIZELESS)("%s: no geometry, not a blank page, the chapter's start as the offset", async (_name, page, pages) => {
    await openEngine();
    relocate(page, pages);
    const [relocation] = relocations;
    expect(relocation.geometry).toBeNull();
    expect(relocation.blank).toBe(false);
    expect(relocation.admitted?.report).toEqual({ cfi: "epubcfi(/6/4!/4/2/1:0)", offset: 0, completedChapter: 0 });
    expect(shownGeometry({ page, pages })).toBeNull();
    expect(isBlankPage({ page, pages })).toBe(false);
  });

  test("a laid-out page is unchanged: whole numbers pass, the blank pages are still blank", () => {
    expect(shownGeometry({ page: 2, pages: 5 })).toEqual({ page: 2, pages: 5 });
    expect(isBlankPage({ page: 4, pages: 5 })).toBe(true);
    expect(isBlankPage({ page: 2.5, pages: 5 })).toBe(false);
  });
});

describe("through the bridge, as on the device", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  test.each(SIZELESS)("%s: the client takes the relocation and the reader goes on", async (_name, page, pages) => {
    await openEngine();
    let client!: ReaderHostClient;
    const channel = new PageChannel({
      post: (json) => setTimeout(() => client.receive(json), 2),
      randomBytes: (n) => new Uint8Array(randomBytes(n)), stringify: JSON.stringify, commit: "t", features: FEATURES,
    });
    const breaks: string[] = [];
    const seen: string[] = [];
    client = new ReaderHostClient({
      transport: { send: (json) => setTimeout(() => channel.deliver(json), 2) },
      init: { platform: "android", reducedMotion: false, mode: "reader" }, randomBytes: (n) => new Uint8Array(randomBytes(n)),
      onEvent: (type) => seen.push(type), onBroken: (why) => breaks.push(why), onRejected: (why) => seen.push(`rejected ${why}`),
    });
    channel.start((_type, _payload, reply) => reply.ok({}));
    await vi.advanceTimersByTimeAsync(300);
    relocate(page, pages);
    channel.event("relocate", relocations[0]);
    relocate(2, 5); // laid out now
    channel.event("relocate", relocations[1]);
    await vi.advanceTimersByTimeAsync(3000);
    expect(seen.filter((type) => type !== "hello")).toEqual(["relocate", "relocate"]);
    expect(breaks).toEqual([]);
    expect(client.state).toBe("live");
  });
});
