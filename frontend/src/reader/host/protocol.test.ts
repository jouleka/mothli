// @vitest-environment node
/** The protocol's validators (reader-webview.md 1.8 layer 5): every message type with a good
 * payload passes; wrong types, unknown keys, oversized strings, out-of-range numbers and malformed
 * envelopes are refused. And, at compile time, every wire shape restated in `protocol.ts` is the
 * web's own type, so the two cannot drift apart. */
import { describe, expect, test } from "vitest";
import type * as Api from "../../api";
import type { PageAt } from "../pagesRead";
import type { TapRect } from "../nameTaps";
import type { ReaderSearchResult, ReaderTocItem } from "../readerNavigation";
import type { ReaderPreferences } from "../readerPreferenceState";
import type { TTSState } from "../tts";
import {
  COMMAND_PAYLOADS, COMMAND_REPLY, EVENT_PAYLOADS, LIMITS, PROTOCOL_V, READER_PROTOCOL, REPLY_PAYLOADS,
  base64url, parseNativeMessage, parsePageMessage, readAnchor, sameKey,
  type CommandType, type EventType,
} from "./protocol";
import type * as P from "./protocol";

// ---------------------------------------------------------------------------------------------
// Compile-time: the restated shapes are the web's types.
type Equal<A, B> = (<T>() => T extends A ? 1 : 2) extends (<T>() => T extends B ? 1 : 2) ? true : false;
const same: [
  Equal<P.ReadAnchor, Api.ReadAnchor>, Equal<P.ReaderMarkAnchor, Api.ReaderMarkAnchor>, Equal<P.Atom, Api.Atom>,
  Equal<P.CharacterScene, Api.CharacterScene>, Equal<P.ReaderTocItem, ReaderTocItem>, Equal<P.ReaderSearchResult, ReaderSearchResult>,
  Equal<P.PageAt, PageAt>, Equal<P.TTSState, TTSState>, Equal<P.TapRect, TapRect>, Equal<P.ReaderPreferences, ReaderPreferences>,
  Equal<P.HighlightColor, Api.HighlightMark["color"]>, Equal<P.EntityId, Api.EntityId>,
  Equal<P.NamesSpec["people"][number], Pick<Api.GraphNode, "entity_id" | "canonical_name" | "aliases" | "type">>,
] = [true, true, true, true, true, true, true, true, true, true, true, true, true];

const KEY = base64url(new Uint8Array(32).fill(7));
const OTHER_KEY = base64url(new Uint8Array(32).fill(9));
const INSTANCE = base64url(new Uint8Array(16).fill(3));
const anchor = { atom: 2, quote: "It was on a dreary night", prefix: "It was ", cfi: "epubcfi(/6/8!/4/2/1:0)", position_epoch: 0 };
const prefs = { font_size: "book", line_height: "comfortable", measure: "balanced", theme: "paper", margins: "balanced", typeface: "publisher", preference_version: 1 };
const scene = { atom: 1, quote: "q", prefix: "", name: "n", href: "c1.xhtml", files: ["c1.xhtml"], full_page: false, before: "", after: "" };
const relocation = {
  cfi: "epubcfi(/6/8!/4/2/1:0)", section: 3, geometry: { section: 3, page: 1, pages: 9 }, blank: false,
  admitted: {
    atom: 1, currentAnchor: { cfi: "epubcfi(/6/8!/4/2/1:0)", atom: 2 },
    report: { cfi: "epubcfi(/6/8!/4/2/1:0)", offset: 1200, completedChapter: 1 }, finishCandidate: null,
    page: { start: anchor, end: { ...anchor, quote: "the end of the page" , prefix: "" }, words: 280 },
    minutesLeft: 4.5, lastPassageText: "It was on a dreary night of November.",
  },
};

/** One good payload per command and per event. */
const COMMANDS: Record<CommandType, unknown> = {
  init: { platform: "ios", reducedMotion: false, mode: "reader" },
  open: {
    book: { url: "mothli-reader://reader/book/abcdefabcdefabcdef", size: 685756, name: "book.epub", type: "application/epub+zip" },
    manifest: { mode: "file-driven", atoms: [{ ordinal: 1, href: "c1.xhtml", title: "I", part_label: "", char_len: 9000, content_number: 1 }] },
    saved: { bookmark: 0, cfi: null }, fromChapterStart: false,
    state: { epoch: 0, finished: 0, mapped: true, reportingPaused: false }, preferences: prefs,
    highlights: [{ id: "m1", cfi: "epubcfi(/6/8!/4/2/1:0)", color: "yellow" }],
    names: { enabled: true, people: [{ entity_id: 4, canonical_name: "Victor", type: "person", aliases: ["Frankenstein"] }] },
  },
  close: {},
  setReadingState: { epoch: 1, finished: 3, mapped: true, reportingPaused: true },
  resetPass: { epoch: 2 },
  goTo: { target: { href: "c2.xhtml" }, confirmed: true },
  select: { cfi: "epubcfi(/6/8!/4/2/1:0)" },
  turn: { direction: "next" },
  history: { direction: "back" },
  setPreferences: { preferences: prefs },
  setHighlights: { highlights: [] },
  clearSelection: {},
  setNames: { enabled: false, people: [] },
  setInteractive: { interactive: false },
  search: { query: "lantern", generation: 3, completed: 2, toc: [{ id: "t1", href: "c1.xhtml", atom: 0, children: [] }] },
  anchors: { edge: "end" },
  sceneCfi: { scene },
  showScene: { cfi: "epubcfi(/6/8!/4/2/1:0)", scene },
  convert: { url: "mothli-reader://reader/book/abcdefabcdefabcdef", size: 10, name: "a.fb2", type: "application/x-fictionbook+xml" },
  tts: { action: "play", rate: 1.25, voice: "Samantha" },
  speechEvent: { utterance: "u1", event: "boundary", charIndex: 12 },
  ackThrough: { seq: 32 },
  replay: { fromSeq: 4 },
  cancelSearch: { generation: 3 },
  ping: {},
};
const EVENTS: Record<EventType, unknown> = {
  hello: { protocol: { ...READER_PROTOCOL }, commit: "abc123", features: { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true } },
  opening: { stage: "unpacking" },
  opened: { sections: 3, sectionAtom: [-1, 0, 1], toc: [] },
  ready: { history: { back: false, forward: false } },
  navigating: { navigating: true },
  relocate: relocation,
  selection: { selection: { anchor: { cfi: "epubcfi(/6/8!/4/2/1:0)", atom: 2, quote: { exact: "night", prefix: "", suffix: "" } }, text: "night" }, rect: { left: 1, top: 2, right: 3, bottom: 4 } },
  nameTap: { entityId: "e1", calledAs: "Victor", before: anchor, rect: { left: 1, top: 2, right: 3, bottom: 4 } },
  jumpBlocked: { href: "c9.xhtml", chapter: 9 },
  externalLink: { href: "https://www.gutenberg.org/" },
  pagePress: {},
  tap: { x: 10, y: 20, width: 390, height: 844 },
  shortcut: { key: "/" },
  history: { back: true, forward: false },
  searchResults: { generation: 3, results: [{ cfi: "epubcfi(/6/8!/4/2/1:0)", excerpt: { pre: "a", match: "lantern", post: "b" }, atom: 0 }] },
  ttsState: { mode: "playing", message: "Reading aloud." },
  speak: { utterance: "u1", text: "It was on a dreary night.", lang: "en", rate: 1, voice: null },
  speechControl: { action: "cancel" },
  converted: { id: "c1", index: 0, last: true, base64: "UEsDBA==" },
  error: { scope: "open", message: "no", fatal: false },
  log: { level: "warn", message: "Invalid XHTML" },
  resend: { fromCseq: 7 },
};

const command = (type: string, payload: unknown, extra: Record<string, unknown> = {}) =>
  JSON.stringify({ v: PROTOCOL_V, instance: INSTANCE, cseq: 1, key: KEY, kind: "command", type, ...(COMMAND_REPLY[type as CommandType] === "none" ? {} : { id: "n1" }), payload, ...extra });
const event = (type: string, payload: unknown, extra: Record<string, unknown> = {}) =>
  JSON.stringify({ v: PROTOCOL_V, instance: INSTANCE, seq: 1, key: KEY, kind: "event", type, payload, ...extra });

describe("protocol", () => {
  test("version 2.2, and the shapes restated here are the web's", () => {
    expect(READER_PROTOCOL).toEqual({ major: 2, minor: 2 });
    expect(same.every(Boolean)).toBe(true);
    expect(Object.keys(COMMAND_PAYLOADS)).toHaveLength(25);
    expect(Object.keys(EVENT_PAYLOADS)).toHaveLength(22);
  });

  test.each(Object.entries(COMMANDS))("command %s with a good payload passes", (type, payload) => {
    const parsed = parseNativeMessage(command(type, payload));
    expect(parsed.ok ? "ok" : parsed.reason).toBe("ok");
  });
  test.each(Object.entries(EVENTS))("event %s with a good payload passes", (type, payload) => {
    const parsed = parsePageMessage(event(type, payload));
    expect(parsed.ok ? "ok" : parsed.reason).toBe("ok");
  });

  test.each([
    ["an unknown key in a payload", command("turn", { direction: "next", also: 1 }), /unexpected key/],
    ["a wrong enum", command("turn", { direction: "up" }), /not one of/],
    ["a missing key", command("anchors", {}), /missing/],
    ["an ack command without an id", JSON.stringify({ v: 2, instance: INSTANCE, cseq: 1, key: KEY, kind: "command", type: "anchors", payload: { edge: "end" } }), /\$\.id/],
    ["an unknown command", command("evaluate", { code: "x" }), /not a command/],
    ["another protocol major", command("ping", {}, { v: 1 }), /\$\.v/],
    ["a key of the wrong shape", command("ping", {}, { key: "short" }), /not a key/],
    ["a cseq of 0", command("ping", {}, { cseq: 0 }), /cseq/],
    ["a fractional number", command("resetPass", { epoch: 1.5 }), /not an integer/],
    ["a book URL that is not a string", command("open", { ...(COMMANDS.open as object), book: { url: 5, size: 1, name: "", type: "application/epub+zip" } }), /url/],
    ["a highlight of an unknown colour", command("setHighlights", { highlights: [{ id: "m", cfi: "epubcfi(/6/2!/4)", color: "red" }] }), /color/],
    ["a CFI with markup", command("select", { cfi: "epubcfi(/6/2!<script>)" }), /epubcfi/],
    ["a speech rate out of range", command("tts", { action: "play", rate: 9 }), /rate/],
    ["not JSON", "{", /not JSON/],
    ["not a string", 42, /not a string/],
    ["an array", "[]", /not an object/],
    ["over 2 MiB", command("ping", {}, { pad: "x".repeat(LIMITS.nativeMessageChars) }), /longer than/],
  ])("the page refuses %s", (_name, raw, reason) => {
    const parsed = parseNativeMessage(raw);
    expect(parsed.ok).toBe(false);
    if (!parsed.ok) expect(parsed.reason).toMatch(reason);
  });

  test.each([
    ["a quote over 384 characters", event("relocate", { ...relocation, admitted: { ...relocation.admitted, page: { ...relocation.admitted.page, start: { ...anchor, quote: "q".repeat(385) } } } }), /quote/],
    ["an empty quote", event("nameTap", { ...(EVENTS.nameTap as object), before: { ...anchor, quote: "" } }), /quote/],
    ["a prefix over 192 characters", event("nameTap", { ...(EVENTS.nameTap as object), before: { ...anchor, prefix: "p".repeat(193) } }), /prefix/],
    ["a CFI over 4096 characters", event("relocate", { ...relocation, cfi: `epubcfi(/6/${"2".repeat(4100)})` }), /cfi/],
    ["an anchor atom of 0", event("nameTap", { ...(EVENTS.nameTap as object), before: { ...anchor, atom: 0 } }), /atom/],
    ["a negative epoch", event("nameTap", { ...(EVENTS.nameTap as object), before: { ...anchor, position_epoch: -1 } }), /position_epoch/],
    ["an unknown event", event("evaluate", {}), /\$\.type/],
    ["an unknown key in the envelope", event("pagePress", {}, { extra: true }), /unexpected key/],
    ["a message over 256 KiB", event("log", { level: "info", message: "x".repeat(LIMITS.pageMessageChars) }), /longer than/],
    ["a selection over 2000 characters", event("selection", { selection: { anchor: { cfi: "epubcfi(/6/2!/4)", atom: 1 }, text: "x".repeat(2001) }, rect: null }), /text/],
    ["a NaN coordinate", event("tap", { x: "NaN", y: 0, width: 1, height: 1 }), /finite/],
    ["contents nested too deep", event("opened", { sections: 1, sectionAtom: [0], toc: [Array.from({ length: 40 }).reduce((child) => ({ id: "t", href: null, atom: null, children: [child] }), { id: "t", href: null, atom: null, children: [] })] }), /too deep/],
    ["a reply without a watermark", JSON.stringify({ v: 2, instance: INSTANCE, seq: 2, key: KEY, kind: "reply", id: "n1", ok: true, payload: {} }), /watermark/],
    ["an error reply without an error", JSON.stringify({ v: 2, instance: INSTANCE, seq: 2, key: KEY, kind: "reply", id: "n1", watermark: 1, ok: false }), /error/],
  ])("native refuses %s", (_name, raw, reason) => {
    const parsed = parsePageMessage(raw);
    expect(parsed.ok).toBe(false);
    if (!parsed.ok) expect(parsed.reason).toMatch(reason);
  });

  // A key Object.prototype has passed the unexpected-key check while it was `key in schema`.
  test.each(["constructor", "toString", "__proto__", "hasOwnProperty"])("an unexpected %s key is refused, in a payload and in the envelope", (name) => {
    const inPayload = command("turn", { direction: "next" }).replace('"direction":"next"', `"direction":"next","${name}":{"polluted":true}`);
    const inEnvelope = event("pagePress", {}).replace('"kind":"event"', `"kind":"event","${name}":{"polluted":true}`);
    for (const parsed of [parseNativeMessage(inPayload), parsePageMessage(inEnvelope)]) {
      expect(parsed.ok).toBe(false);
      if (!parsed.ok) expect(parsed.reason).toMatch(new RegExp(`\\.${name}: unexpected key`));
    }
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  });

  test("replies are checked against the command they answer", () => {
    expect(() => REPLY_PAYLOADS.anchors!({ anchor, relocationSeq: 4 }, "$")).not.toThrow();
    expect(() => REPLY_PAYLOADS.anchors!({ anchor: { ...anchor, cfi: "javascript:x" }, relocationSeq: 4 }, "$")).toThrow(/epubcfi/);
    expect(() => readAnchor({ ...anchor, extra: 1 }, "$")).toThrow(/unexpected/);
  });

  test("keys: 32 random bytes in base64url, compared in constant time", () => {
    expect(KEY).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(base64url(new Uint8Array([0xfb, 0xff]))).toBe("-_8");
    expect(sameKey(KEY, KEY)).toBe(true);
    expect(sameKey(KEY, OTHER_KEY)).toBe(false);
    expect(sameKey(KEY, KEY.slice(1))).toBe(false);
  });
});
