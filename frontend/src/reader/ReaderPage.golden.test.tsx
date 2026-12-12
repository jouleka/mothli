/** The reader's golden web-equivalence run (reader-webview.md 4.3, consistency review R10 gate).
 *
 * Drives the real `ReaderPage` through scripted reading sessions and records everything a reader,
 * the server or the device could observe, in order, against a fake clock:
 *   - every request with its method, URL, body and keepalive flag (the real `api.ts` and
 *     `pwa/offline.ts` run; only `fetch` is a scripted fake server),
 *   - every `localStorage` write and removal,
 *   - every call the reader makes on the book engine (`<foliate-view>`): opening, placing, page
 *     turns, highlights, search, styles and layout attributes,
 *   - console errors and warnings,
 *   - at checkpoints, a hash of the whole rendered page plus a readable summary, and the props the
 *     reader passes to its panels (contents, marks, settings, Mothli's chat).
 * Timers are fake, so every debounce, retry and backoff shows as the fake time of its effect.
 *
 * The book engine is a scripted double: jsdom lays nothing out, so foliate's paginator cannot run
 * here (the reader tests have always used a double for the same reason). Everything around it is
 * real, including the section documents and the ranges the reader builds its page anchors from.
 * Real foliate in real browsers is the golden runner of reader-webview.md section 7 (R11).
 *
 * The recorded log is compared with `__golden__/ReaderPage.golden.json`, which was recorded from
 * the reader before it was split into `reader/core/`. Re-record only for an intended behaviour
 * change: `UPDATE_GOLDEN=1 npx vitest run src/reader/ReaderPage.golden.test.tsx`. */
import { act, fireEvent, render, screen, type RenderResult } from "@testing-library/react";
import { createElement } from "react";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, test, vi } from "vitest";

/* eslint-disable @typescript-eslint/no-explicit-any */
const H = vi.hoisted(() => ({
  log: [] as string[],
  t0: 0,
  props: {} as Record<string, any>,
  makeBook: null as null | ((file: unknown) => Promise<unknown>),
}));

vi.mock("../vendor/foliate-js/view.js", () => ({ makeBook: (file: unknown) => H.makeBook!(file) }));
vi.mock("./BookNavigation", async (importOriginal) => {
  const real = await importOriginal<typeof import("./BookNavigation")>();
  return { ...real, ReaderNavigation: (props: any) => { H.props.nav = props; return createElement(real.ReaderNavigation, props); } };
});
vi.mock("./ReaderMarksPanel", async (importOriginal) => {
  const real = await importOriginal<typeof import("./ReaderMarksPanel")>();
  return { ...real, ReaderMarks: (props: any) => { H.props.marks = props; return createElement(real.ReaderMarks, props); } };
});
vi.mock("./ReaderControls", async (importOriginal) => {
  const real = await importOriginal<typeof import("./ReaderControls")>();
  return { ...real, ReaderControls: (props: any) => { H.props.controls = props; return createElement(real.ReaderControls, props); } };
});
vi.mock("./AskTheBook", async (importOriginal) => {
  const real = await importOriginal<typeof import("./AskTheBook")>();
  return { ...real, AskTheBook: (props: any) => { H.props.ask = props; return createElement(real.AskTheBook, props); } };
});

import { ReaderPage } from "./ReaderPage";
import { forgetMissingRoutes } from "../api";
import { flushOfflineMutations } from "../pwa/offline";
import { setMothliStanding } from "../ui/mothliStanding";

const GOLDEN = join(__dirname, "__golden__", "ReaderPage.golden.json");
const UPDATE = process.env.UPDATE_GOLDEN === "1";

// ---------------------------------------------------------------------------------------------
// Recording

const short = (text: string) => createHash("sha1").update(text).digest("hex").slice(0, 10);
const now = () => Date.now() - H.t0;
function record(entry: string) {
  H.log.push(`${String(now()).padStart(6)} ${entry}`);
}
function show(value: unknown): string {
  if (typeof value === "function") return "fn";
  if (value === undefined) return "undefined";
  try {
    return JSON.stringify(value, (_key, item) => (typeof item === "function" ? "fn" : item));
  } catch {
    return String(value);
  }
}

// ---------------------------------------------------------------------------------------------
// The book: section documents in iframes, one paragraph per page.

type SectionSpec = { id: string; paragraphs: string[] };
type BookSpec = { sections: SectionSpec[]; atoms: { href: string; title: string; char_len: number }[]; mode?: string };

const sentence = (chapter: string, page: number) =>
  `${chapter}, page ${page + 1}. The lantern burned low while Oren read the harbour letters aloud to the sleeping house.`;
function chapterSection(id: string, title: string, pages = 3): SectionSpec {
  return { id, paragraphs: Array.from({ length: pages }, (_, page) => sentence(title, page)) };
}
const BASE_BOOK: BookSpec = {
  sections: [
    { id: "cover.xhtml", paragraphs: ["Cover of the golden book, with a moth and a lantern drawn on it."] },
    chapterSection("c1.xhtml", "Chapter One"),
    chapterSection("c2.xhtml", "Chapter Two"),
    chapterSection("c3.xhtml", "Chapter Three"),
    chapterSection("c4.xhtml", "Chapter Four"),
  ],
  atoms: [
    { href: "c1.xhtml", title: "The Harbour", char_len: 1000 },
    { href: "c2.xhtml", title: "The Letters", char_len: 1000 },
    { href: "c3.xhtml", title: "The Lantern", char_len: 1000 },
    { href: "c4.xhtml", title: "The Morning", char_len: 1000 },
  ],
};
let book: BookSpec = BASE_BOOK;

const cfiOf = (section: number, page: number, offset = 0) =>
  `epubcfi(/6/${2 * (section + 1)}!/4/${2 * (page + 1)}/1:${offset})`;
function parseCfi(cfi: string): { section: number; page: number } | null {
  const match = /^epubcfi\(\/6\/(\d+)!\/4\/(\d+)/.exec(cfi);
  return match ? { section: Number(match[1]) / 2 - 1, page: Number(match[2]) / 2 - 1 } : null;
}

class GoldenFoliateView extends HTMLElement {
  docs = new Map<number, Document>();
  at: { section: number; page: number } | null = null;
  book: any = null;
  renderer: HTMLElement & { page?: number; pages?: number; setStyles?: (styles: string) => void };
  history: EventTarget & { canGoBack: boolean; canGoForward: boolean; back: () => void; forward: () => void };
  constructor() {
    super();
    const renderer = document.createElement("div") as any;
    const setAttribute = renderer.setAttribute.bind(renderer);
    const removeAttribute = renderer.removeAttribute.bind(renderer);
    renderer.setAttribute = (name: string, value: string) => { record(`view.renderer.setAttribute ${name}=${value}`); setAttribute(name, value); };
    renderer.removeAttribute = (name: string) => { record(`view.renderer.removeAttribute ${name}`); removeAttribute(name); };
    renderer.setStyles = (styles: string) => record(`view.renderer.setStyles ${short(styles)}`);
    this.renderer = renderer;
    this.history = Object.assign(new EventTarget(), {
      canGoBack: false, canGoForward: false,
      back: () => record("view.history.back"), forward: () => record("view.history.forward"),
    });
  }
  remove() { record("view.remove"); super.remove(); }
  close() { record("view.close"); }
  async open(opened: any) { record(`view.open sections=${opened.sections.length}`); this.book = opened; }
  async init(options: { lastLocation?: string }) {
    record(`view.init ${show(options)}`);
    await Promise.resolve();
    const spot = options.lastLocation ? parseCfi(options.lastLocation) : null;
    this.display(spot ?? { section: 0, page: 0 });
  }
  async goTo(target: number | string) {
    record(`view.goTo ${show(target)}`);
    await Promise.resolve();
    this.display(this.resolve(target));
  }
  async select(target: string) { record(`view.select ${target}`); await Promise.resolve(); this.display(this.resolve(target)); }
  async next() {
    record("view.next");
    await Promise.resolve();
    if (!this.at) return;
    const { section, page } = this.at;
    if (page < book.sections[section].paragraphs.length - 1) this.display({ section, page: page + 1 });
    else if (section < book.sections.length - 1) this.display({ section: section + 1, page: 0 });
  }
  async prev() {
    record("view.prev");
    await Promise.resolve();
    if (!this.at) return;
    const { section, page } = this.at;
    if (page > 0) this.display({ section, page: page - 1 });
    else if (section > 0) this.display({ section: section - 1, page: book.sections[section - 1].paragraphs.length - 1 });
  }
  deselect() { record("view.deselect"); }
  async addAnnotation(annotation: { value: string; color: string }) { record(`view.addAnnotation ${annotation.value} ${annotation.color}`); }
  async deleteAnnotation(annotation: { value: string; color: string }) { record(`view.deleteAnnotation ${annotation.value} ${annotation.color}`); }
  getCFI(index: number, range: Range) {
    const doc = this.docs.get(index);
    const paragraph = (range.startContainer.nodeType === 3 ? range.startContainer.parentElement : range.startContainer) as Element | null;
    const page = doc ? [...doc.querySelectorAll("p")].indexOf(paragraph as HTMLParagraphElement) : 0;
    return cfiOf(index, Math.max(page, 0), range.startOffset);
  }
  async *search({ query, index }: { query: string; index?: number }) {
    record(`view.search ${show({ query, index })}`);
    const section = book.sections[index ?? 0];
    for (const [page, text] of section.paragraphs.entries()) {
      await Promise.resolve();
      const at = text.indexOf(query);
      if (at >= 0) yield { cfi: cfiOf(index ?? 0, page, at), excerpt: { pre: text.slice(Math.max(0, at - 10), at), match: query, post: text.slice(at + query.length, at + query.length + 10) } };
      else yield { progress: (page + 1) / section.paragraphs.length };
    }
    yield "done";
  }
  clearSearch() { record("view.clearSearch"); }
  async getTOCItemOf(cfi: string) {
    const spot = parseCfi(cfi);
    return spot ? { href: book.sections[spot.section].id } : undefined;
  }
  resolveNavigation(cfi: string) {
    const spot = parseCfi(cfi);
    return spot ? { index: spot.section } : undefined;
  }
  resolve(target: number | string): { section: number; page: number } {
    if (typeof target === "number") return { section: target, page: 0 };
    const spot = parseCfi(target);
    if (spot) return spot;
    const index = book.sections.findIndex((section) => section.id === target.split("#")[0]);
    return { section: Math.max(index, 0), page: 0 };
  }
  documentFor(section: number): Document {
    let doc = this.docs.get(section);
    if (!doc) {
      const frame = document.createElement("iframe");
      this.append(frame);
      doc = frame.contentDocument!;
      doc.body.innerHTML = book.sections[section].paragraphs.map((text) => `<p>${text}</p>`).join("");
      this.docs.set(section, doc);
      this.dispatchEvent(new CustomEvent("load", { detail: { doc, index: section } }));
    }
    return doc;
  }
  rangeFor(spot: { section: number; page: number }): Range {
    const doc = this.documentFor(spot.section);
    const text = doc.querySelectorAll("p")[spot.page].firstChild!;
    const range = doc.createRange();
    range.setStart(text, 0);
    range.setEnd(text, text.textContent!.length);
    return range;
  }
  /** Lay out a page and announce it, as foliate's paginator does. */
  display(spot: { section: number; page: number }, extra: Record<string, unknown> = {}) {
    const range = this.rangeFor(spot);
    this.at = spot;
    const pages = book.sections[spot.section].paragraphs.length;
    (this.renderer as any).page = spot.page + 1;
    (this.renderer as any).pages = pages + 2;
    this.dispatchEvent(new CustomEvent("relocate", { detail: {
      cfi: cfiOf(spot.section, spot.page), range, section: { current: spot.section, total: book.sections.length },
      time: { section: (pages - spot.page) * 2.5 }, ...extra,
    } }));
  }
  /** A link inside the book was followed; returns whether the reader let it through. */
  followLink(href: string): boolean {
    const event = new CustomEvent("link", { detail: { href }, cancelable: true });
    const allowed = this.dispatchEvent(event);
    record(`link ${href} ${allowed ? "followed" : "held"}`);
    if (allowed) this.display(this.resolve(href));
    return allowed;
  }
}
customElements.define("foliate-view", GoldenFoliateView);

// ---------------------------------------------------------------------------------------------
// The fake server

type Reply = { status: number; body?: unknown; text?: string; stream?: string[]; blob?: boolean; url?: string };
type Handler = (method: string, path: string, body: any) => Reply | Promise<Reply> | undefined | TypeError;

class FakeResponse {
  readonly ok: boolean;
  readonly headers = new Headers({ "content-type": "application/json" });
  readonly body: { getReader: () => { read: () => Promise<{ done: boolean; value?: Uint8Array }> } } | null;
  constructor(readonly status: number, private readonly content: string, readonly url: string, stream?: string[]) {
    this.ok = status >= 200 && status < 300;
    const chunks = [...(stream ?? [])];
    this.body = stream ? { getReader: () => ({ read: async () => {
      const next = chunks.shift();
      return next === undefined ? { done: true } : { done: false, value: new TextEncoder().encode(next) };
    } }) } : null;
  }
  async json() { return JSON.parse(this.content); }
  async text() { return this.content; }
  async blob() { return new Blob([this.content]); }
  clone() { return new FakeResponse(this.status, this.content, this.url); }
}

type ServerState = {
  bookmark: number; cfi: string | null; epoch: number; version: number;
  prefs: Record<string, unknown> | null; marks: any[]; markCount: number;
  map: number[] | null; frontierCount: number; frontier: any;
  online: boolean; overrides: Handler[]; gates: Map<string, Promise<void>>;
};
let server: ServerState;
function freshServer(): ServerState {
  return {
    bookmark: 1, cfi: cfiOf(2, 1), epoch: 0, version: 3,
    prefs: { font_size: "book", line_height: "comfortable", measure: "balanced", theme: "paper",
      margins: "balanced", typeface: "publisher", preference_version: 2 },
    marks: [], markCount: 0, map: null, frontierCount: 0, frontier: null,
    online: true, overrides: [], gates: new Map(),
  };
}
const json = (body: unknown, status = 200): Reply => ({ status, body });
const missing = (detail = "Not Found"): Reply => ({ status: 404, body: { detail } });
const positionBody = () => ({
  bookmark: server.bookmark, current_chapter: server.bookmark + 1, chapter_progress: 0, cfi: server.cfi,
  position_epoch: server.epoch, position_version: server.version, ingest_progress: 1, atoms: book.atoms.length,
});
function frontierFor(atom: number) {
  server.frontierCount += 1;
  server.frontier = { id: `f${server.frontierCount}`, atom, offset: server.frontierCount, position_epoch: server.epoch,
    available_chapter: server.bookmark + 1 };
  return server.frontier;
}
function route(method: string, path: string, body: any): Reply {
  const bookMatch = /^\/api\/books\/([^/]+)(\/.*)?$/.exec(path);
  if (method === "GET" && path === "/api/books")
    return json([{ book_id: "b", title: "The Golden Book", author: "A. Writer" }, { book_id: "b2", title: "Another Book", author: null }]);
  if (!bookMatch) return missing();
  const rest = bookMatch[2] ?? "";
  if (method === "GET" && rest === "/manifest")
    return json({ book_id: bookMatch[1], atom_set_version: "v1", mode: book.mode ?? "file-driven", book_profile: { book_type: "novel" },
      atoms: book.atoms.map((atom, index) => ({ ordinal: index + 1, part_label: "", ...atom })) });
  if (method === "GET" && rest === "/epub") return { status: 200, text: "epub-bytes", blob: true };
  if (method === "GET" && rest === "/position") return json(positionBody());
  if (method === "PUT" && rest === "/position") {
    if (body.position_epoch !== server.epoch || body.base_version > server.version)
      return json({ detail: "reading position version is ahead of the server; reload before continuing" }, 409);
    const stale = body.base_version < server.version;
    server.version += 1;
    server.bookmark = Math.max(server.bookmark, body.completed_chapter);
    server.cfi = body.cfi;
    return json({ ...positionBody(), applied: !stale || undefined });
  }
  if (method === "POST" && rest === "/position/reset") {
    server.epoch += 1; server.version += 1; server.bookmark = 0; server.cfi = null; server.frontier = null;
    if (body.fresh && server.map) server.map = server.map.map(() => 0);
    return json(positionBody());
  }
  if (method === "GET" && rest === "/preferences") return server.prefs ? json(server.prefs) : missing();
  if (method === "PUT" && rest === "/preferences") {
    server.prefs = { ...body, preference_version: Number(server.prefs?.preference_version ?? 0) + 1 };
    return json(server.prefs);
  }
  if (method === "GET" && rest === "/marks") return json({ marks: server.marks });
  const create = /^\/(highlights|annotations|bookmarks)$/.exec(rest);
  if (method === "POST" && create) {
    server.markCount += 1;
    const kind = create[1].slice(0, -1);
    const mark = { id: `m${server.markCount}`, kind, anchor: body.anchor, version: 1,
      created_at: "2026-11-30T09:00:00Z", updated_at: "2026-11-30T09:00:00Z",
      color: body.color ?? null, selected_text: body.selected_text ?? null, body: body.body ?? null, label: body.label ?? null };
    server.marks = [...server.marks, mark];
    return json(mark);
  }
  const remove = /^\/(highlight|annotation|bookmark)s\/(.+)$/.exec(rest);
  if (method === "DELETE" && remove) {
    server.marks = server.marks.filter((mark) => mark.id !== remove[2]);
    return { status: 204, text: "" };
  }
  if (rest === "/read-frontier") {
    if (!server.map) return missing("the read map is off");
    if (method === "GET") return server.frontier ? json(server.frontier) : missing("nothing read yet");
    return json(frontierFor(body.atom));
  }
  if (method === "GET" && rest === "/read-map") {
    if (!server.map) return missing("the read map is off");
    return json({ chapters: server.map.map((read, index) => ({ atom: index + 1, read })) });
  }
  if (method === "PUT" && rest === "/read-page") {
    if (!server.map) return missing("the read map is off");
    for (const atom of new Set([body.start.atom, body.end.atom]))
      if (!body.skimmed && server.map[atom - 1] === 0) server.map[atom - 1] = 0.25;
    return json({ ...frontierFor(body.end.atom), skipped: null });
  }
  if (method === "PUT" && rest === "/read-chapters") {
    if (!server.map) return missing("the read map is off");
    for (const atom of body.atoms) server.map[atom - 1] = body.read ? 1 : 0;
    if (body.read) server.bookmark = Math.max(server.bookmark, Math.max(...body.atoms));
    return json(frontierFor(Math.max(...body.atoms)));
  }
  if (method === "POST" && rest === "/ask/stream") {
    const answer = { as_of_chapter: Math.min(body.bookmark, server.bookmark + 1), insufficient_evidence: false,
      claims: [{ text: "Oren keeps the lantern lit for the letters.", citation_ids: [] }], citations: [], cost: null,
      read_frontier: body.read_frontier };
    return { status: 200, stream: [`data: ${JSON.stringify({ type: "sentence", text: "Oren keeps the lantern lit for the letters." })}\n\n`,
      `data: ${JSON.stringify({ type: "done", answer })}\n\n`] };
  }
  if (method === "GET" && rest === "/conversation") return json({ turns: [] });
  return missing();
}
async function fakeFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<FakeResponse> {
  const method = init.method ?? "GET";
  const url = String(input);
  let body: any;
  if (typeof init.body === "string") {
    try { body = JSON.parse(init.body); } catch { body = init.body; }
  }
  const headers = init.headers ? Object.keys(init.headers as Record<string, string>).sort().join(",") : "";
  record(`fetch ${method} ${url}${body !== undefined ? ` ${show(body)}` : ""}${init.keepalive ? " keepalive" : ""}${headers ? ` [${headers}]` : ""}`);
  const gate = server.gates.get(`${method} ${url}`);
  if (gate) { server.gates.delete(`${method} ${url}`); await gate; }
  if (!server.online) throw new TypeError("Failed to fetch");
  let reply: Reply | undefined;
  for (const override of server.overrides) {
    const answer = await override(method, url, body);
    if (answer instanceof TypeError) throw answer;
    if (answer) { reply = answer; break; }
  }
  reply ??= route(method, url, body);
  const content = reply.text ?? (reply.body === undefined ? "" : JSON.stringify(reply.body));
  return new FakeResponse(reply.status, content, url, reply.stream);
}
/** Hold the next request with this method and URL until the returned function is called. */
function gate(key: string): () => void {
  let open!: () => void;
  server.gates.set(key, new Promise<void>((resolve) => { open = resolve; }));
  return () => open();
}

// ---------------------------------------------------------------------------------------------
// The driver

let page: RenderResult | null = null;
let uuidCount = 0;
let randomSeed = 1;

async function step(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}
async function settle(rounds = 25) {
  for (let round = 0; round < rounds; round += 1) await step(0);
}
async function wait(ms: number) {
  await step(ms);
  await settle();
}
const view = () => document.querySelector("foliate-view") as GoldenFoliateView;

function summary(): string {
  const text = (selector: string) => document.querySelector(selector)?.textContent?.replace(/\s+/g, " ").trim() ?? "-";
  const dialogs = [...document.querySelectorAll("[role=dialog],[role=alertdialog]")]
    .map((dialog) => (dialog.getAttribute("aria-label") ?? dialog.textContent ?? "").replace(/\s+/g, " ").trim().slice(0, 60));
  const alerts = [...document.querySelectorAll("[role=alert]")].map((alert) => alert.textContent?.replace(/\s+/g, " ").trim().slice(0, 80));
  return show({
    title: text(".mr-title"), sync: text(".sync-state"), footer: text(".mr-progress"),
    finish: !!document.querySelector(".mr-finish"), loading: text(".mr-loading"), dialogs, alerts,
    corner: text(".moth-corner"), streak: text(".mr-streak"),
  });
}
function checkpoint(label: string) {
  record(`render ${label} ${short(document.body.innerHTML)} ${summary()}`);
  const nav = H.props.nav;
  if (nav) record(`  nav ${show({ toc: nav.toc, currentAtom: nav.currentAtom, back: nav.canGoBack, forward: nav.canGoForward,
    searchable: nav.searchableChapters, readShare: nav.readShare, markRead: !!nav.onMarkRead })}`);
  const marks = H.props.marks;
  if (marks) record(`  marks ${show({ marks: marks.marks, selection: marks.selection, current: marks.currentAnchor, status: marks.status,
    exportUrl: short(String(marks.exportUrl)), bookFile: marks.bookFile, saved: marks.savedReplies, keptBack: marks.keptBackReplies })}`);
  const controls = H.props.controls;
  if (controls) record(`  controls ${show({ preferences: controls.preferences, status: controls.status, nameTaps: controls.nameTaps })}`);
  const ask = H.props.ask;
  if (ask && document.querySelector(".mothli-panel, [aria-label*='Mothli']"))
    record(`  ask ${show({ bookId: ask.bookId, hosted: ask.hosted, bookmark: ask.bookmark, finished: ask.finishedChapters,
      through: ask.throughCurrentPage, pass: ask.readingPass, readVersion: ask.readVersion, memoryRefresh: ask.memoryRefresh,
      label: ask.chapterLabel, title: ask.bookTitle, place: ask.place, seed: ask.seed, initialAction: ask.initialAction,
      selection: ask.selection, scene: !!ask.sceneLookup })}`);
}

async function open(props: { bookId?: string; hosted?: boolean; chat?: boolean } = {}) {
  const element = <ReaderPage bookId={props.bookId ?? "b"} onBack={() => record("onBack")} hosted={props.hosted} chat={props.chat} />;
  if (page) page.rerender(element);
  else page = render(element);
  await settle();
  await step(5000); // the read-map probe's longest wait
  await settle();
  checkpoint("opened");
}
async function turn(direction: "next" | "prev", times = 1, gapMs = 0) {
  for (let index = 0; index < times; index += 1) {
    fireEvent.click(screen.getByRole("button", { name: direction === "next" ? "Next page" : "Previous page" }));
    await settle(3);
    if (gapMs) await step(gapMs);
  }
}
async function ask(question: string) {
  if (!screen.queryByLabelText("Message Mothli"))
    fireEvent.click(screen.getByRole("button", { name: "Talk to Mothli" }));
  await settle();
  fireEvent.change(screen.getByLabelText("Message Mothli"), { target: { value: question } });
  fireEvent.submit(screen.getByLabelText("Message Mothli").closest("form")!);
}
function select(section: number, pageIndex: number, from: number, to: number) {
  const doc = view().documentFor(section);
  const text = doc.querySelectorAll("p")[pageIndex].firstChild!;
  const selection = doc.getSelection()!;
  const range = doc.createRange();
  range.setStart(text, from);
  range.setEnd(text, to);
  selection.removeAllRanges();
  selection.addRange(range);
  fireEvent.pointerUp(doc.body);
}

// ---------------------------------------------------------------------------------------------
// Scenarios

type Scenario = { name: string; run: () => Promise<void> };
/** "Start over" on another device: what the server's reset does (ADR 0031). */
function anotherDeviceStartsOver() {
  server.epoch += 1; server.version += 1; server.bookmark = 0; server.cfi = null; server.frontier = null;
}
const scenarios: Scenario[] = [
  {
    name: "open at a saved position, read on and leave",
    run: async () => {
      await open();
      await turn("next");
      await wait(1000);
      checkpoint("after one page");
      page!.unmount(); page = null;
      await settle();
    },
  },
  {
    name: "open with no saved position (a new book)",
    run: async () => {
      server.bookmark = 0; server.cfi = null; server.version = 0;
      await open();
      await turn("next", 2, 200);
      await wait(1000);
      checkpoint("read into chapter one");
    },
  },
  {
    name: "open an older import with a chapter bookmark and no CFI",
    run: async () => {
      server.bookmark = 2; server.cfi = null;
      await open();
      await wait(1000);
      checkpoint("placed at the bookmark's chapter");
    },
  },
  {
    name: "page turns forward and back, rapid turns coalesce, a chapter boundary",
    run: async () => {
      await open();
      await turn("next", 4, 50);   // through the end of chapter two into chapter three
      checkpoint("mid rapid turns");
      await wait(800);
      checkpoint("debounced report saved");
      await turn("prev", 2, 100);
      await wait(800);
      checkpoint("back across the boundary");
      await turn("next", 3, 2000); // slow reading: each page delivered
      await wait(1500);
      checkpoint("slow reading");
    },
  },
  {
    name: "a jump beyond the guard: held, then stayed; held, then followed",
    run: async () => {
      await open();
      view().followLink("c4.xhtml");
      await settle();
      checkpoint("jump held");
      fireEvent.click(screen.getByRole("button", { name: "stay" }));
      await wait(1000);
      checkpoint("stayed");
      view().followLink("c4.xhtml#start");
      await settle();
      fireEvent.click(screen.getByRole("button", { name: "follow" }));
      await wait(1000);
      checkpoint("followed");
      view().followLink("c2.xhtml");   // returning to read ground is never a jump
      await wait(1000);
      checkpoint("back to read ground");
    },
  },
  {
    name: "contents navigation, near and far, and history",
    run: async () => {
      await open();
      const toc = H.props.nav.toc;
      await act(async () => { H.props.nav.onNavigate(toc[4]); });
      await settle();
      checkpoint("far entry held");
      fireEvent.click(screen.getByRole("button", { name: "follow" }));
      await wait(1000);
      checkpoint("far entry followed");
      await act(async () => { H.props.nav.onNavigate(toc[1]); });
      await wait(1000);
      checkpoint("near entry followed");
      await act(async () => { H.props.nav.onNavigate(toc[0]); });
      await wait(1000);
      checkpoint("front matter entry followed");
      await act(async () => { H.props.nav.onBack(); H.props.nav.onForward(); });
      await act(async () => { view().history.canGoBack = true; view().history.dispatchEvent(new Event("index-change")); });
      await settle();
      checkpoint("history changed");
    },
  },
  {
    name: "search over completed chapters only",
    run: async () => {
      server.bookmark = 2;
      await open();
      let results: unknown;
      await act(async () => {
        const searching = H.props.nav.onSearch("lantern");
        await vi.advanceTimersByTimeAsync(0);
        results = await searching;
      });
      record(`search results ${show(results)}`);
      let superseded: unknown;
      let latest: unknown;
      await act(async () => {
        const first = H.props.nav.onSearch("harbour");
        const second = H.props.nav.onSearch("Oren");
        await vi.advanceTimersByTimeAsync(0);
        superseded = await first;
        latest = await second;
      });
      record(`search superseded ${show(superseded)} latest ${show(latest)}`);
      await act(async () => { H.props.nav.onSearchNavigate((latest as any[])[0]); });
      await wait(1000);
      checkpoint("search result opened");
    },
  },
  {
    name: "highlight, note and bookmark: create, show, delete",
    run: async () => {
      server.marks = [{ id: "m0", kind: "highlight", anchor: { cfi: cfiOf(1, 0, 4), atom: 1, quote: { exact: "Chapter", prefix: "", suffix: "" } },
        version: 1, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", color: "green", selected_text: "Chapter",
        body: null, label: null }];
      await open();
      select(2, 1, 4, 30);
      await settle();
      checkpoint("text selected");
      await act(async () => { H.props.marks.onHighlight("pink"); });
      await settle();
      checkpoint("highlight saved");
      select(2, 1, 40, 70);
      await settle();
      await act(async () => { H.props.marks.onAnnotate("Remember the harbour letters."); });
      await settle();
      checkpoint("note saved");
      await act(async () => { H.props.marks.onBookmark("Where Oren reads"); });
      await settle();
      checkpoint("bookmark saved");
      const made = [...H.props.marks.marks];
      for (const mark of made) {
        await act(async () => { H.props.marks.onDelete(mark); });
        await settle();
      }
      checkpoint("all deleted");
      await act(async () => { H.props.marks.onNavigate(made[0]); });
      await wait(1000);
      checkpoint("navigated to a mark");
    },
  },
  {
    name: "local marks where the server has no marks route",
    run: async () => {
      server.overrides.push((_method, path) => (path.endsWith("/marks") || /\/(highlights|annotations|bookmarks)/.test(path) ? missing() : undefined));
      localStorage.setItem("rc:reader-marks:b", JSON.stringify([{ id: "local-1", kind: "bookmark", anchor: { cfi: cfiOf(1, 1), atom: 1 },
        version: 1, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", label: "kept here", color: null,
        selected_text: null, body: null }, { id: "local-2", kind: "bookmark", anchor: { cfi: cfiOf(4, 1), atom: 4 },
        version: 1, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", label: "later", color: null,
        selected_text: null, body: null }]));
      await open();
      select(2, 1, 4, 30);
      await settle();
      await act(async () => { H.props.marks.onHighlight("yellow"); });
      await settle();
      await act(async () => { H.props.marks.onBookmark(""); });
      await settle();
      checkpoint("local marks saved");
      await act(async () => { H.props.marks.onDelete(H.props.marks.marks[0]); });
      await settle();
      checkpoint("local mark deleted");
      await turn("next", 2, 2000);
      await wait(1000);
      checkpoint("chapter finished: local marks refreshed");
    },
  },
  {
    name: "changing appearance",
    run: async () => {
      await open();
      const preferences = H.props.controls.preferences;
      await act(async () => { H.props.controls.onChange({ ...preferences, font_size: "large" }); });
      await step(100);
      await act(async () => { H.props.controls.onChange({ ...H.props.controls.preferences, margins: "generous" }); });
      await settle();
      checkpoint("pending");
      await wait(400);
      checkpoint("saved");
      fireEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
      await wait(400);
      checkpoint("dark");
      await act(async () => { H.props.controls.onNameTapsChange?.(false); });
      await settle();
      checkpoint("names off");
    },
  },
  {
    name: "the pre-question sequence, with a page turn while the position is saved",
    run: async () => {
      server.map = [1, 0.5, 0, 0];
      await open();
      await wait(2000);
      const release = gate(`PUT /api/books/b/position`);
      await turn("next");
      await ask("Who is Oren?");
      await settle();
      checkpoint("waiting on the position");
      await turn("next");            // a page turn during step 2
      await settle();
      release();
      await settle();
      await wait(1000);
      checkpoint("answered");
      await ask("And the letters?");
      await wait(1000);
      checkpoint("answered again");
    },
  },
  {
    name: "the pre-question sequence without the read map",
    run: async () => {
      await open();
      await turn("next");
      await ask("Who is Oren?");
      await wait(1000);
      checkpoint("answered");
    },
  },
  {
    name: "start over, then read it fresh with the read map",
    run: async () => {
      server.map = [1, 1, 0, 0];
      server.bookmark = 2;
      await open();
      await turn("next");
      fireEvent.click(screen.getByLabelText("reading appearance"));
      fireEvent.click(screen.getByRole("button", { name: "Start over" }));
      await settle();
      checkpoint("asked");
      await turn("next");   // held: the pass is being decided
      await wait(1000);
      fireEvent.click(screen.getByRole("button", { name: "keep my place" }));
      await settle();
      checkpoint("kept place");
      fireEvent.click(screen.getByRole("button", { name: "Start over" }));
      await settle();
      fireEvent.click(screen.getByRole("button", { name: "read it fresh" }));
      await wait(1000);
      checkpoint("fresh pass");
      await turn("next", 2, 2000);
      await wait(1000);
      checkpoint("reading the new pass");
    },
  },
  {
    name: "start over without the read map",
    run: async () => {
      await open();
      fireEvent.click(screen.getByLabelText("reading appearance"));
      fireEvent.click(screen.getByRole("button", { name: "Start over" }));
      await settle();
      fireEvent.click(screen.getByRole("button", { name: "start again" }));
      await wait(1000);
      checkpoint("new pass");
    },
  },
  {
    name: "finish book",
    run: async () => {
      server.bookmark = 3; server.cfi = cfiOf(4, 1);
      await open();
      await turn("next");
      await wait(1000);
      checkpoint("final page offered");
      fireEvent.click(screen.getByRole("button", { name: "Finish book" }));
      await wait(1000);
      checkpoint("finished");
    },
  },
  {
    name: "hosted, paying: the book-end note after Finish book",
    run: async () => {
      setMothliStanding({ state: "paying", why: null });
      server.map = [1, 1, 1, 0.5];
      server.bookmark = 3; server.cfi = cfiOf(4, 1);
      await open({ hosted: true });
      await turn("next");
      await wait(2000);
      fireEvent.click(screen.getByRole("button", { name: "Finish book" }));
      await wait(1000);
      checkpoint("book-end note");
    },
  },
  {
    name: "offline, then back online: the queue flushes",
    run: async () => {
      await open();
      server.online = false;
      setOnline(false);
      await turn("next");
      await wait(1000);
      checkpoint("queued offline");
      select(2, 2, 0, 20);
      await settle();
      await act(async () => { H.props.marks.onHighlight("blue"); });
      await settle();
      checkpoint("mark queued offline");
      await turn("next");
      await wait(1000);
      server.online = true;
      setOnline(true);
      await act(async () => { window.dispatchEvent(new Event("online")); });
      await wait(1000);
      checkpoint("back online");
    },
  },
  {
    name: "a 409 on position save: same pass resends once; a new pass reopens",
    run: async () => {
      await open();
      server.version += 2; // another device moved on; this page's version is behind... then ahead
      let refused = 0;
      server.overrides.push((method, path) => {
        if (method === "PUT" && path.endsWith("/position") && refused < 1) { refused += 1; return json({ detail: "reading position version is ahead of the server; reload before continuing" }, 409); }
        return undefined;
      });
      await turn("next");
      await wait(1000);
      checkpoint("resent on the server's version");
      server.epoch += 1; // "start over" on another device
      await turn("next");
      await wait(1000);
      await wait(6000);
      checkpoint("reopened in the new pass");
    },
  },
  {
    name: "a 429 on position save backs off and retries",
    run: async () => {
      await open();
      let refused = 0;
      server.overrides.push((method, path) => {
        if (method === "PUT" && path.endsWith("/position") && refused < 3) { refused += 1; return json({ detail: "slow down" }, 429); }
        return undefined;
      });
      await turn("next");
      await step(700);
      await settle();
      checkpoint("first refusal");
      await wait(1000);
      await wait(2000);
      checkpoint("second and third refusals");
      await wait(4000);
      checkpoint("delivered");
      server.overrides.push((method, path) => (method === "PUT" && path.endsWith("/position") ? json({ detail: "bad" }, 400) : undefined));
      await turn("next");
      await wait(1000);
      checkpoint("a refusal that is not retried");
    },
  },
  {
    name: "leaving the page (pagehide) with a report pending",
    run: async () => {
      await open();
      await turn("next");
      await act(async () => { window.dispatchEvent(new Event("pagehide")); });
      await settle();
      checkpoint("flushed on pagehide");
      const preferences = H.props.controls.preferences;
      await act(async () => { H.props.controls.onChange({ ...preferences, line_height: "relaxed" }); });
      await turn("next");
      server.online = false;
      setOnline(false);
      await act(async () => { window.dispatchEvent(new Event("pagehide")); });
      await wait(1000);
      checkpoint("retained offline on pagehide");
    },
  },
  {
    name: "switching book",
    run: async () => {
      await open();
      await turn("next");
      await open({ bookId: "b2" });
      await wait(1000);
      checkpoint("second book");
      await turn("next");
      await wait(1000);
      checkpoint("second book read");
    },
  },
  {
    name: "the read map: pages read, skimmed, marked by hand, and the first-open question",
    run: async () => {
      server.map = [0, 0, 0, 0];
      server.bookmark = 0; server.cfi = null; server.version = 0;
      await open();
      checkpoint("first-open question");
      fireEvent.click(screen.getByRole("button", { name: /I’m just starting|just starting/i }));
      await settle();
      await turn("next", 3, 300);   // skimmed
      await wait(3000);            // settles on a page
      await turn("next");
      await wait(1000);
      checkpoint("read and skimmed");
      await act(async () => { H.props.nav.onMarkRead(0, false); });
      await wait(1000);
      checkpoint("marked not read");
      await act(async () => { H.props.nav.onMarkRead(0, true); });
      await wait(1000);
      checkpoint("marked read");
    },
  },
  {
    name: "names in the text and the name card",
    run: async () => {
      server.overrides.push((method, path) => (method === "GET" && /\/graph/.test(path)
        ? json({ as_of_chapter: 2, characters: [{ entity_id: 7, canonical_name: "Oren", aliases: [], revealed_at: 1 }], relationships: [] })
        : undefined));
      await open();
      await wait(1000);
      const doc = view().documentFor(2);
      const text = doc.querySelectorAll("p")[1].firstChild!;
      const at = text.textContent!.indexOf("Oren");
      Object.assign(doc, { caretPositionFromPoint: () => ({ offsetNode: text, offset: at + 1 }) });
      const box = { left: 0, right: 40, top: 0, bottom: 20 };
      Object.assign(Object.getPrototypeOf(doc.createRange()), { getClientRects: () => [box], getBoundingClientRect: () => box });
      fireEvent.click(doc.body, { clientX: 10, clientY: 10 });
      await settle();
      checkpoint("name card");
      await turn("next");
      await settle();
      checkpoint("closed by a page turn");
    },
  },
  {
    name: "a book that is not on the shelf",
    run: async () => {
      server.overrides.push((_method, path) => (path === "/api/books/gone/manifest" ? missing("unknown book") : undefined));
      await open({ bookId: "gone" });
      checkpoint("gone");
    },
  },
  {
    name: "a book that never finds its page, then trying again",
    run: async () => {
      let stall: (() => void) | null = null;
      const original = GoldenFoliateView.prototype.init;
      GoldenFoliateView.prototype.init = async function (this: GoldenFoliateView, options) {
        record(`view.init ${show(options)} (stalls)`);
        await new Promise<void>((resolve) => { stall = resolve; });
      };
      try {
        await open();
        await wait(20_000);
        checkpoint("stuck");
        GoldenFoliateView.prototype.init = original;
        fireEvent.click(screen.getByRole("button", { name: "Try again" }));
        await settle();
        await wait(5000);
        checkpoint("opened from the chapter start");
      } finally {
        GoldenFoliateView.prototype.init = original;
        (stall as (() => void) | null)?.();
      }
    },
  },
  {
    name: "a server without Mothli's chat",
    run: async () => {
      await open({ chat: false });
      await turn("next", 2, 2000);
      await wait(1000);
      checkpoint("reading without chat");
    },
  },
  {
    // Bug 1 at 1624976 (core review S5): the old view, still mounted until React commits the
    // reopen, turned a page that was then reported under the new pass, and kept on pagehide.
    name: "a 409 from a new pass, and the old view turns and the page goes away before the reopen",
    run: async () => {
      await open();
      anotherDeviceStartsOver();
      await act(async () => {
        void view().next();
        for (let round = 0; round < 10; round += 1) await vi.advanceTimersByTimeAsync(100);
        record("the pass changed; the old view is still mounted");
        await view().next();
        window.dispatchEvent(new Event("pagehide"));
        await vi.advanceTimersByTimeAsync(2000);
      });
      await wait(1000);
      await wait(6000);
      checkpoint("reopened in the new pass");
    },
  },
  {
    // Bug 1's neighbour: the outbox keeps an offline page of pass 0; another device starts over;
    // back online, the outbox replays it (stamped with its own pass, so the server refuses it) and
    // the reader learns of the new pass from that sync, while the old view turns once more.
    name: "offline, another device starts over, and the outbox replays the old pass's page",
    run: async () => {
      await open();
      server.online = false;
      setOnline(false);
      await turn("next");
      await wait(1000);
      anotherDeviceStartsOver();
      server.online = true;
      setOnline(true);
      await act(async () => {
        window.dispatchEvent(new Event("online"));
        for (let round = 0; round < 20; round += 1) await vi.advanceTimersByTimeAsync(0);
        record("synced; the old view is still mounted");
        await view().next();
        window.dispatchEvent(new Event("pagehide"));
        await vi.advanceTimersByTimeAsync(2000);
      });
      await wait(1000);
      await wait(6000);
      checkpoint("reopened in the new pass");
    },
  },
  {
    // Bug 2 at 1624976 (core review S5): Start over set the unsent page aside before the reset, and
    // a reset the server refused lost it.
    name: "start over whose reset the server refuses keeps the last page",
    run: async () => {
      await open();
      await turn("next");
      server.overrides.push((method, path) => (method === "POST" && path.endsWith("/position/reset")
        ? json({ detail: "the server is busy" }, 503) : undefined));
      fireEvent.click(screen.getByLabelText("reading appearance"));
      fireEvent.click(screen.getByRole("button", { name: "Start over" }));
      await settle();
      fireEvent.click(screen.getByRole("button", { name: "start again" }));
      await settle();
      checkpoint("refused");
      await wait(1000);
      checkpoint("the page is saved all the same");
      fireEvent.click(screen.getByRole("button", { name: "keep my place" }));
      await turn("next");
      await wait(1000);
      checkpoint("reading on in the same pass");
    },
  },
];

// ---------------------------------------------------------------------------------------------

function setOnline(online: boolean) {
  Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => online });
}

const recorded: Record<string, string[]> = {};
const golden: Record<string, string[]> = existsSync(GOLDEN) ? JSON.parse(readFileSync(GOLDEN, "utf8")) : {};
const realConsole = { error: console.error, warn: console.warn };
// What main.tsx installs at boot (`initializeOfflineSupport`): the outbox is sent when the browser
// is back online. Installed before the reader, as in the app.
const flushWhenOnline = () => { void flushOfflineMutations(); };

// The reader loads foliate's modules with a dynamic import when a book opens. Loaded cold (the
// first scenario, on a busy machine) that can take longer than the scripted settling, which would
// make the first log depend on the machine. Load them once before any scenario; nothing is logged.
beforeAll(async () => {
  await Promise.all([import("../vendor/foliate-js/view.js"), import("../vendor/foliate-js/overlayer.js")]);
});

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-11-30T09:00:00Z") });
  H.t0 = Date.now();
  H.log = [];
  H.props = {};
  book = BASE_BOOK;
  server = freshServer();
  uuidCount = 0;
  randomSeed = 1;
  localStorage.clear();
  forgetMissingRoutes();
  setOnline(true);
  window.addEventListener("online", flushWhenOnline);
  vi.stubGlobal("fetch", vi.fn(fakeFetch));
  vi.spyOn(crypto, "randomUUID").mockImplementation(() => {
    uuidCount += 1;
    return `00000000-0000-4000-8000-${String(uuidCount).padStart(12, "0")}` as `${string}-${string}-${string}-${string}-${string}`;
  });
  vi.spyOn(Math, "random").mockImplementation(() => {
    randomSeed = (randomSeed * 16807) % 2147483647;
    return randomSeed / 2147483647;
  });
  const setItem = Storage.prototype.setItem;
  const removeItem = Storage.prototype.removeItem;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
    record(`storage.set ${key} ${value}`);
    return setItem.call(this, key, value);
  });
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(function (this: Storage, key: string) {
    record(`storage.remove ${key}`);
    return removeItem.call(this, key);
  });
  vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
    const text = args.map((arg) => (arg instanceof Error ? `${arg.name}: ${arg.message}` : String(arg))).join(" ");
    if (/not wrapped in act/.test(text)) return;
    record(`console.error ${text.slice(0, 200)}`);
  });
  vi.spyOn(console, "warn").mockImplementation((...args: unknown[]) => record(`console.warn ${args.map(String).join(" ").slice(0, 200)}`));
  H.makeBook = async (file: any) => {
    record(`makeBook ${file?.name} ${file?.type} ${file?.size}`);
    return {
      sections: book.sections.map((section, index) => ({ id: section.id, createDocument: async () => view().documentFor(index) })),
      toc: book.sections.map((section) => ({ href: section.id, label: `raw label of ${section.id}` })),
      destroy: () => record("book.destroy"),
    };
  };
});

afterEach(async () => {
  if (page) { page.unmount(); page = null; }
  await settle();
  setMothliStanding(null);
  window.removeEventListener("online", flushWhenOnline);
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  console.error = realConsole.error;
  console.warn = realConsole.warn;
  document.body.innerHTML = "";
});

afterAll(() => {
  if (!UPDATE) return;
  mkdirSync(join(__dirname, "__golden__"), { recursive: true });
  writeFileSync(GOLDEN, `${JSON.stringify(recorded, null, 1)}\n`);
});

describe("ReaderPage golden web-equivalence run", () => {
  test.each(scenarios.map((scenario) => [scenario.name, scenario] as const))("%s", async (name, scenario) => {
    try {
      await scenario.run();
    } catch (error) {
      if (process.env.GOLDEN_DUMP) {
        mkdirSync(process.env.GOLDEN_DUMP, { recursive: true });
        const buttons = [...document.querySelectorAll("button")].map((button) => button.getAttribute("aria-label") ?? button.textContent);
        writeFileSync(join(process.env.GOLDEN_DUMP, `${short(name)}.failed.log`), `${name}\n${H.log.join("\n")}\nbuttons ${show(buttons)}\n`);
      }
      throw error;
    }
    if (page) { page.unmount(); page = null; }
    await settle();
    record("end");
    recorded[name] = H.log;
    if (UPDATE) return;
    if (process.env.GOLDEN_DUMP) {
      mkdirSync(process.env.GOLDEN_DUMP, { recursive: true });
      writeFileSync(join(process.env.GOLDEN_DUMP, `${short(name)}.log`), `${name}\n${H.log.join("\n")}\n`);
    }
    expect(golden[name], "no golden recorded for this scenario").toBeDefined();
    expect(H.log).toEqual(golden[name]);
  });
});
