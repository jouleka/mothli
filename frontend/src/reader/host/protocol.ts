/** The reader bridge protocol (reader-webview.md revision 3, section 3): every message between the
 * book page (the host page in a WebView) and the native app, as types and as the runtime validators
 * both sides run on what they receive (1.8 layer 5).
 *
 * This is the ONLY file both sides must agree on. It is plain TypeScript with no DOM types, no
 * imports and no assets, so the mobile app imports this very file through the web repo submodule
 * (Metro / Hermes) and the page imports it through Vite. The wire shapes of the web's own types
 * (`api.ts`, `readerNavigation.ts`, `pagesRead.ts`, `tts.ts`, `nameTaps.ts`,
 * `readerPreferenceState.ts`) are restated here structurally; `protocol.test.ts` checks at compile
 * time that each one is the same as the web's, so they cannot drift apart.
 *
 * Transport contract (review S6): native delivers each command by evaluating the page's frozen
 * `__mothliDeliver` with the message as a string, and receives through the platform's own message
 * handler, with no page-side JavaScript shim either way: the page keeps its keys away from code a
 * book frame can replace (`pageChannel.ts`), and a shim would hand them back.
 *
 * Choices where revision 3 is silent (each the fail-closed one; listed in `host/README.md`):
 * - `Relocation.cfi` and `.section` may be null: foliate can announce a relocation without them,
 *   and the web still runs part of its pipeline for it (`ReaderPage.tsx:1130-1134`).
 * - `open.payload.book.transport`: `"fetch"` (the scheme handler, the default) or `"bridge"` (the
 *   iOS fallback, reading through `readBytes`). The spec names both transports but not the switch.
 * - Commands from native may be up to 2 MiB (a `readBytes` reply carries a 1 MiB piece as base64);
 *   page messages stay at 256 KiB as the spec says.
 * - `HighlightSpec.color` is the mark's colour name, not a CSS colour: the page maps it.
 * - `goTo` without `confirmed` to an `href` or `section` past the next chapter is held by the page's
 *   guard (a `jumpBlocked` event and an ack with `{ held: true }`), as the web holds contents jumps
 *   (`engine.ts` `navigateToToc`); a `cfi` target is followed as the web follows marks, citations
 *   and search results, and the guard still judges the relocation it produces. */

// ---------------------------------------------------------------------------------------------
// Version, limits

/** 2.1 (review S1): `resend`, the page asking native for commands it never received.
 * 2.2 (review of the reader-view module, S4): the `MessageTooLarge` reply error, and an `error`
 * event in place of an event over `LIMITS.pageMessageChars`; `replay` and `ackThrough` act on
 * arrival. A 2.1 client reads all of it (an unknown error code is an error like any other). */
export const READER_PROTOCOL = { major: 2, minor: 2 } as const;
/** The envelope's `v`: the protocol major. */
export const PROTOCOL_V = 2 as const;

export const LIMITS = {
  /** A page message, as a string (1.8 layer 5). */
  pageMessageChars: 256 * 1024,
  /** A native message, as a string: a `readBytes` reply carries 1 MiB as base64. */
  nativeMessageChars: 2 * 1024 * 1024,
  /** The server's `ReadAnchor` model (`backend/app/read_frontier.py:12-18`). */
  quote: 384,
  prefix: 192,
  cfi: 4096,
  /** `captureSelection` keeps at most 2000 characters (`engine.ts`). */
  selection: 2000,
  /** A page's text for "where you stopped"; native trims it to 420 (`lastPassage.ts`). */
  passage: 64 * 1024,
  text: 4096,
  href: 4096,
  id: 64,
  atoms: 20_000,
  sections: 20_000,
  toc: 20_000,
  tocDepth: 32,
  highlights: 20_000,
  people: 5_000,
  searchResults: 100,
  /** `readBytes` reads at most 1 MiB at a time (the spike's piece size). */
  readBytes: 1024 * 1024,
  /** A `converted` chunk: 180 KiB of EPUB, 240 KiB as base64, so the message stays under 256 KiB.
   * (Revision 3, 1.7, says 1 MiB chunks, which 1.8's 256 KiB message cap does not allow.) */
  convertedChunk: 180 * 1024,
  /** Rate limits in native (1.8 layer 5). */
  messagesPerSecond: 500,
  rejectedPerMinute: 20,
} as const;

/** Ring and timer constants of 3.1. */
export const SEQUENCING = {
  /** The page keeps its last 512 messages for replay. */
  ring: 512,
  /** Native acknowledges every 250 ms or 32 messages. */
  ackEveryMs: 250,
  ackEveryMessages: 32,
  /** A gap open this long asks for a replay; one the ring cannot fill within 2 s of the first replay
   * request breaks the instance. */
  gapReplayMs: 300,
  gapBreakMs: 2000,
  /** A gap timer firing this much later than it was due shows the client's own thread stalled: the
   * time is not counted against the page, once per gap. */
  stallMs: 1000,
  /** The page sends a message again once native has left it unacknowledged this long: four
   * acknowledgement intervals, so a message merely waiting for the next `ackThrough` is never
   * sent twice (reader-view device run: re-sending at 500 ms whatever was unacknowledged added about
   * 50% duplicate traffic). The page checks every `ackEveryMs`. */
  tailResendMs: 1000,
  /** The page answers `anchors` once it is not navigating, waiting at most this long. */
  anchorsNavigationWaitMs: 1000,
} as const;

/** Rule 6: request timeouts. A command unanswered at its deadline is sent again once (with every
 * later one) and given the same time again; unanswered then, the instance is broken (review S1).
 * `rebootProbe`: how long a live page has to answer before a new page's hello replaces it (S2). */
export const TIMEOUTS = { anchors: 3000, sceneCfi: 10_000, default: 5000, rebootProbe: 1500 } as const;

// ---------------------------------------------------------------------------------------------
// Shared wire shapes (each equal to the web type named; checked in protocol.test.ts)

/** `api.ts` `ReadAnchor`. */
export type ReadAnchor = { atom: number; quote: string; prefix: string; cfi: string; position_epoch: number };
/** `api.ts` `ReaderMarkAnchor`. */
export type ReaderMarkAnchor = { cfi: string; atom: number; quote?: { exact: string; prefix: string; suffix: string } };
/** `api.ts` `Atom`. */
export type Atom = {
  ordinal: number; href: string; title: string; part_label: string; char_len: number;
  chapter_number?: number | null; content_role?: string | null; content_number?: number | null;
};
/** `api.ts` `CharacterScene`. */
export type CharacterScene = {
  atom: number; quote: string; prefix: string; name: string; href: string; files: string[];
  full_page: boolean; before: string; after: string;
};
/** `readerNavigation.ts` `ReaderTocItem`. */
export type ReaderTocItem = { id: string; href: string | null; atom: number | null; children: ReaderTocItem[] };
/** `readerNavigation.ts` `ReaderSearchResult`. */
export type ReaderSearchResult = { cfi: string; excerpt: { pre: string; match: string; post: string }; atom: number };
/** `pagesRead.ts` `PageAt`. */
export type PageAt = { section: number; page: number; pages: number };
/** `tts.ts` `TTSState`. */
export type TTSState = { mode: "idle" | "playing" | "paused" | "ended" | "error"; message: string };
/** `nameTaps.ts` `TapRect`. */
export type TapRect = { left: number; top: number; right: number; bottom: number };
/** `readerPreferenceState.ts` `ReaderPreferences`. */
export type ReaderPreferences = {
  font_size: "small" | "book" | "large" | "x-large";
  line_height: "compact" | "comfortable" | "relaxed";
  measure: "narrow" | "balanced" | "wide";
  theme: "paper" | "sepia" | "night" | "system";
  margins: "compact" | "balanced" | "generous";
  typeface: "publisher" | "serif" | "sans";
  preference_version: number;
};
export type HighlightColor = "yellow" | "green" | "blue" | "pink";
/** `api.ts` `EntityId`. */
export type EntityId = number | string;

// ---------------------------------------------------------------------------------------------
// 3.2 Commands, native to page

/** The inputs of the page's guard and anchors that native owns (3.2). */
export type ReadingState = {
  /** `positionEpochRef`: the reading pass the page stamps on its anchors. */
  epoch: number;
  /** `finishedRef`: the chapter counter, for the shared-page rule. */
  finished: number;
  /** `mappedRef`: the server keeps a read map (the guard lets a mapped reader land anywhere read). */
  mapped: boolean;
  /** A reading-pass change is being decided: the page gives no anchors. */
  reportingPaused: boolean;
};
export type HighlightSpec = { id: string; cfi: string; color: HighlightColor };
export type NamesSpec = {
  enabled: boolean;
  people: { entity_id: EntityId; canonical_name: string; aliases?: string[]; type: string }[];
};
export type GoToTarget = { cfi: string } | { href: string } | { section: number };
export type BookSource = {
  url: string; size: number; name: string; type: "application/epub+zip";
  /** How the page reads the bytes: `fetch` with `Range` from the scheme handler (2.3, default), or
   * the iOS fallback through `readBytes` requests. */
  transport?: "fetch" | "bridge";
};
export type AnchorsReply = { anchor: ReadAnchor | null; relocationSeq: number | null };

export type Command =
  | { type: "init"; payload: { platform: "ios" | "android"; reducedMotion: boolean; mode: "reader" | "preview" | "import" } }
  | { type: "open"; payload: {
      book: BookSource;
      manifest: { mode: string; atoms: Atom[] };
      saved: { bookmark: number; cfi: string | null };
      fromChapterStart: boolean;
      state: ReadingState;
      preferences: ReaderPreferences;
      highlights: HighlightSpec[];
      names: NamesSpec;
    } }
  | { type: "close"; payload: Record<string, never> }
  | { type: "setReadingState"; payload: ReadingState }
  | { type: "resetPass"; payload: { epoch: number } }
  | { type: "goTo"; payload: { target: GoToTarget; confirmed?: boolean } }
  | { type: "select"; payload: { cfi: string } }
  | { type: "turn"; payload: { direction: "next" | "prev" } }
  | { type: "history"; payload: { direction: "back" | "forward" } }
  | { type: "setPreferences"; payload: { preferences: ReaderPreferences } }
  | { type: "setHighlights"; payload: { highlights: HighlightSpec[] } }
  | { type: "clearSelection"; payload: Record<string, never> }
  | { type: "setNames"; payload: NamesSpec }
  | { type: "setInteractive"; payload: { interactive: boolean } }
  | { type: "search"; payload: { query: string; generation: number; completed: number; toc: ReaderTocItem[] } }
  | { type: "anchors"; payload: { edge: "start" | "end" } }
  | { type: "sceneCfi"; payload: { scene: CharacterScene } }
  | { type: "showScene"; payload: { cfi: string; scene: CharacterScene } }
  | { type: "convert"; payload: { url: string; size: number; name: string; type: string } }
  | { type: "tts"; payload: { action: "play" | "pause" | "stop" | "next" | "prev"; rate?: number; voice?: string } }
  | { type: "speechEvent"; payload: { utterance: string; event: "start" | "boundary" | "end" | "error" | "pause" | "resume"; charIndex?: number } }
  | { type: "ackThrough"; payload: { seq: number } }
  | { type: "replay"; payload: { fromSeq: number } }
  | { type: "cancelSearch"; payload: { generation: number } }
  | { type: "ping"; payload: Record<string, never> };
export type CommandType = Command["type"];
export type CommandPayload<T extends CommandType> = Extract<Command, { type: T }>["payload"];

/** How each command is answered (3.1 rule 5, 3.2): `ack` commands reply with a watermark once
 * applied; `request` commands reply with a value; `none` are never answered. */
export const COMMAND_REPLY = {
  init: "ack", open: "ack", close: "ack", setReadingState: "ack", resetPass: "ack", goTo: "ack",
  select: "ack", turn: "ack", history: "ack", setPreferences: "ack", setHighlights: "ack",
  clearSelection: "ack", setNames: "ack", setInteractive: "ack",
  search: "request", anchors: "request", sceneCfi: "request", convert: "request", ping: "request",
  showScene: "ack", tts: "ack",
  speechEvent: "none", ackThrough: "none", replay: "none", cancelSearch: "none",
} as const satisfies Record<CommandType, "ack" | "request" | "none">;

/** What a reply carries, per command (validated by native, `REPLY_VALIDATORS`). */
export type ReplyPayload = {
  init: Record<string, never>;
  open: { sections: number };
  goTo: { held: boolean };
  search: { generation: number; count: number };
  anchors: AnchorsReply;
  sceneCfi: { cfi: string | null };
  convert: { name: string; bytes: number; chunks: number };
  ping: Record<string, never>;
};

// ---------------------------------------------------------------------------------------------
// 3.3 Events and requests, page to native

/** One relocation (3.3), the plain data of `ReaderPage.tsx:1128-1211`: what the page saw and what
 * its guard admitted. The host-side session runs every effect of it (`core/applyRelocation.ts`). */
export type Relocation = {
  cfi: string | null;
  section: number | null;
  geometry: PageAt | null;
  /** foliate's blank padding page (the first or last page of a section's layout), shown only while
   * the next section loads: never a place. Nothing is reported, anchored or counted for it, and the
   * barrier before a question waits for the real page (`core/engine.ts`, `core/session.ts`). */
  blank: boolean;
  admitted: null | {
    /** After the shared-page rule (`relocation.ts` `sharedPageAtom`). */
    atom: number;
    currentAnchor: { cfi: string; atom: number };
    report: { cfi: string; offset: number; completedChapter: number } | null;
    finishCandidate: { cfi: string; offset: number } | null;
    page: { start: ReadAnchor | null; end: ReadAnchor | null; words: number } | null;
    minutesLeft: number | null;
    /** For "where you stopped"; native trims it (`lastPassage.ts` `trimPassage`). */
    lastPassageText: string | null;
  };
};

export type Features = {
  groupBy: boolean; segmenter: boolean; privateFields: boolean; containerQueries: boolean;
  highlightApi: boolean; caretFromPoint: boolean;
};
/** The first four are required: without them the page sends a fatal error (3.1 rule 9, 5.13). */
export const REQUIRED_FEATURES = ["groupBy", "segmenter", "privateFields", "containerQueries"] as const;

export type ErrorScope = "open" | "place" | "annotation" | "search" | "tts" | "bridge" | "convert";

export type ReaderEvent =
  | { type: "hello"; payload: { protocol: { major: number; minor: number }; commit: string; features: Features } }
  | { type: "opening"; payload: { stage: "unpacking" | "opening" | "marks" | "placing" } }
  | { type: "opened"; payload: { sections: number; sectionAtom: number[]; toc: ReaderTocItem[] } }
  | { type: "ready"; payload: { history: { back: boolean; forward: boolean } } }
  | { type: "navigating"; payload: { navigating: boolean } }
  | { type: "relocate"; payload: Relocation }
  | { type: "selection"; payload: { selection: { anchor: ReaderMarkAnchor; text: string } | null; rect: TapRect | null } }
  | { type: "nameTap"; payload: { entityId: EntityId; calledAs: string; before: ReadAnchor | null; rect: TapRect } }
  | { type: "jumpBlocked"; payload: { href: string; chapter: number } }
  | { type: "externalLink"; payload: { href: string } }
  | { type: "pagePress"; payload: Record<string, never> }
  | { type: "tap"; payload: { x: number; y: number; width: number; height: number } }
  | { type: "shortcut"; payload: { key: "/" | "n" } }
  | { type: "history"; payload: { back: boolean; forward: boolean } }
  | { type: "searchResults"; payload: { generation: number; results: ReaderSearchResult[] } }
  | { type: "ttsState"; payload: TTSState }
  | { type: "speak"; payload: { utterance: string; text: string; lang: string | null; rate: number; voice: string | null } }
  | { type: "speechControl"; payload: { action: "cancel" | "pause" | "resume" } }
  | { type: "converted"; payload: { id: string; index: number; last: boolean; base64: string; name?: string } }
  | { type: "error"; payload: { scope: ErrorScope; message: string; fatal: boolean } }
  | { type: "log"; payload: { level: "debug" | "info" | "warn" | "error"; message: string } }
  /** Commands from `fromCseq` on never arrived (a gap held 300 ms): native sends them again, the
   * same strings (2.1; review S1: spec 3.1 had no repair from native to page). */
  | { type: "resend"; payload: { fromCseq: number } };
export type EventType = ReaderEvent["type"];
export type EventPayload<T extends EventType> = Extract<ReaderEvent, { type: T }>["payload"];

/** Page requests: only the iOS bridge fallback transport (2.3) uses one. */
export type PageRequest = { type: "readBytes"; payload: { offset: number; length: number } };
export type PageRequestReply = { readBytes: { base64: string } };

// ---------------------------------------------------------------------------------------------
// 3.1 Envelopes

export type WireError = { code: string; message: string };
export type PageMessage =
  | { v: 2; instance: string; seq: number; key: string; kind: "event"; type: EventType; payload: unknown }
  | { v: 2; instance: string; seq: number; key: string; kind: "request"; id: string; type: PageRequest["type"]; payload: unknown }
  | { v: 2; instance: string; seq: number; key: string; kind: "reply"; id: string; watermark: number; ok: true; payload: unknown }
  | { v: 2; instance: string; seq: number; key: string; kind: "reply"; id: string; watermark: number; ok: false; error: WireError };
export type NativeMessage =
  | { v: 2; instance: string; cseq: number; key: string; kind: "command"; id?: string; type: CommandType; payload: unknown }
  | { v: 2; instance: string; cseq: number; key: string; kind: "reply"; id: string; ok: boolean; payload?: unknown; error?: WireError };

/** Error codes on the wire. */
export const ERROR_CODES = {
  pageUnavailable: "PageUnavailable",
  invalid: "InvalidCommand",
  failed: "Failed",
  unsupported: "Unsupported",
  notOpen: "NotOpen",
  /** A reply the page could not send: over `LIMITS.pageMessageChars` (review of the reader-view
   * module, S4). */
  tooLarge: "MessageTooLarge",
  /** A page message with a sound envelope whose content failed the schema (`PageEnvelope`). */
  invalidMessage: "InvalidPageMessage",
} as const;

/** Native's notice that it refused something the page posted before the client saw it (the
 * module's own checks, 1.8 layer 5). Not a wire message: the module calls
 * `ReaderHostClient.nativeRefused(notice)`. The module checks in this order and stops at the first:
 * - `notMainFrame`: posted from a frame other than the main frame (any length);
 * - `notString`: the body is not a string (`chars` 0);
 * - `tooLong`: longer than `LIMITS.pageMessageChars`, counted in UTF-16 code units, the unit of a
 *   JavaScript string's `length` (Kotlin `String.length`, Swift `(body as NSString).length` or
 *   `body.utf16.count`; not UTF-8 bytes, not Swift `String.count`).
 * None of these comes from the page's own code: it posts only strings, only from the main frame,
 * and never one over the limit (`pageChannel.ts`). A script in a book frame can post through the
 * main frame's handler, though, which native attributes to the main frame (reader-view module
 * review, F1). So the client records `notMainFrame` without counting it, and counts `notString`
 * and `tooLong` as rejected messages toward its per-minute limit; none breaks the instance at once. */
export type NativeRefusal = { reason: "notMainFrame" | "notString" | "tooLong"; chars: number };

// ---------------------------------------------------------------------------------------------
// Validators: plain functions that throw `ProtocolError` with the path of the first problem.

export class ProtocolError extends Error {
  constructor(readonly path: string, problem: string) {
    super(`${path}: ${problem}`);
    this.name = "ProtocolError";
  }
}
export type Check<T> = (value: unknown, path: string) => T;

const fail = (path: string, problem: string): never => { throw new ProtocolError(path, problem); };
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
/** An own property: `in` also finds what `Object.prototype` has (`constructor`, `toString`,
 * `__proto__`), so an object with such a key passed the unexpected-key check. Captured at load,
 * before any book frame could replace `hasOwnProperty`. */
const hasOwnProperty = Object.prototype.hasOwnProperty;
const applyFunction = Reflect.apply;
const own = (object: object, key: string): boolean => applyFunction(hasOwnProperty, object, [key]) as boolean;

export const str = (max: number, min = 0): Check<string> => (value, path) =>
  typeof value !== "string" ? fail(path, "not a string")
    : value.length < min || value.length > max ? fail(path, `length ${value.length} outside ${min}..${max}`)
      : value;
export const int = (min = 0, max = Number.MAX_SAFE_INTEGER): Check<number> => (value, path) =>
  typeof value !== "number" || !Number.isSafeInteger(value) ? fail(path, "not an integer")
    : value < min || value > max ? fail(path, `${value} outside ${min}..${max}`) : value;
export const num = (min = -Number.MAX_VALUE, max = Number.MAX_VALUE): Check<number> => (value, path) =>
  typeof value !== "number" || !Number.isFinite(value) ? fail(path, "not a finite number")
    : value < min || value > max ? fail(path, `${value} outside ${min}..${max}`) : value;
export const bool: Check<boolean> = (value, path) => (typeof value === "boolean" ? value : fail(path, "not a boolean"));
export const oneOf = <const T extends readonly (string | number)[]>(...values: T): Check<T[number]> => (value, path) =>
  (values as readonly unknown[]).includes(value) ? (value as T[number]) : fail(path, `not one of ${values.join(", ")}`);
export const nullable = <T>(check: Check<T>): Check<T | null> => (value, path) => (value === null ? null : check(value, path));
export const arr = <T>(item: Check<T>, max: number): Check<T[]> => (value, path) => {
  if (!Array.isArray(value)) return fail(path, "not an array");
  if (value.length > max) return fail(path, `more than ${max} items`);
  return value.map((entry, index) => item(entry, `${path}[${index}]`));
};
/** An object with exactly these keys (the optional ones may be absent); anything else is refused. */
export function obj<R extends Record<string, Check<unknown>>, O extends Record<string, Check<unknown>> = Record<never, never>>(
  required: R, optional?: O,
): Check<{ [K in keyof R]: ReturnType<R[K]> } & { [K in keyof O]?: ReturnType<O[K]> }> {
  return (value, path) => {
    if (!isRecord(value)) return fail(path, "not an object");
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(value)) {
      if (!own(required, key) && !(optional && own(optional, key))) fail(`${path}.${key}`, "unexpected key");
    }
    for (const [key, check] of Object.entries(required)) {
      if (!own(value, key)) fail(`${path}.${key}`, "missing");
      out[key] = check(value[key], `${path}.${key}`);
    }
    for (const [key, check] of Object.entries(optional ?? {})) {
      if (own(value, key) && value[key] !== undefined) out[key] = check(value[key], `${path}.${key}`);
    }
    return out as never;
  };
}
const empty = obj({});
const passThrough: Check<unknown> = (value) => value;

const cfi = str(LIMITS.cfi, 1);
/** foliate's CFIs: `epubcfi(` … `)`, no control characters, no markup. */
const cfiShape: Check<string> = (value, path) => {
  const text = cfi(value, path);
  // eslint-disable-next-line no-control-regex
  return /^epubcfi\([^\u0000-\u001f\u007f<>]*\)$/.test(text) ? text : fail(path, "not an epubcfi(...)");
};
const atomIndex = int(-1, LIMITS.atoms);

export const readAnchor: Check<ReadAnchor> = obj({
  atom: int(1, LIMITS.atoms), quote: str(LIMITS.quote, 1), prefix: str(LIMITS.prefix), cfi: cfiShape,
  position_epoch: int(0),
});
export const markAnchor: Check<ReaderMarkAnchor> = obj(
  { cfi: cfiShape, atom: int(0, LIMITS.atoms) },
  { quote: obj({ exact: str(LIMITS.selection), prefix: str(LIMITS.selection), suffix: str(LIMITS.selection) }) },
);
const atom: Check<Atom> = obj(
  { ordinal: int(0), href: str(LIMITS.href), title: str(LIMITS.text), part_label: str(LIMITS.text), char_len: int(0) },
  { chapter_number: nullable(int(0)), content_role: nullable(str(LIMITS.text)), content_number: nullable(int(0)) },
);
export const tocItem = (depth = 0): Check<ReaderTocItem> => (value, path) => {
  if (depth > LIMITS.tocDepth) return fail(path, "contents nested too deep");
  return obj({
    id: str(LIMITS.id * 4), href: nullable(str(LIMITS.href)), atom: nullable(atomIndex),
    children: arr(tocItem(depth + 1), LIMITS.toc),
  })(value, path);
};
const toc = arr(tocItem(), LIMITS.toc);
const pageAt: Check<PageAt> = obj({ section: int(0, LIMITS.sections), page: int(0), pages: int(0) });
const tapRect: Check<TapRect> = obj({ left: num(), top: num(), right: num(), bottom: num() });
export const preferences: Check<ReaderPreferences> = obj({
  font_size: oneOf("small", "book", "large", "x-large"),
  line_height: oneOf("compact", "comfortable", "relaxed"),
  measure: oneOf("narrow", "balanced", "wide"),
  theme: oneOf("paper", "sepia", "night", "system"),
  margins: oneOf("compact", "balanced", "generous"),
  typeface: oneOf("publisher", "serif", "sans"),
  preference_version: int(0),
});
const readingState: Check<ReadingState> = obj({
  epoch: int(0), finished: int(0, LIMITS.atoms), mapped: bool, reportingPaused: bool,
});
const highlight: Check<HighlightSpec> = obj({ id: str(LIMITS.id * 2, 1), cfi: cfiShape, color: oneOf("yellow", "green", "blue", "pink") });
const entityId: Check<EntityId> = (value, path) =>
  typeof value === "number" ? int(0)(value, path) : str(LIMITS.id * 2, 1)(value, path);
const names: Check<NamesSpec> = obj({
  enabled: bool,
  people: arr(obj(
    { entity_id: entityId, canonical_name: str(LIMITS.text, 1), type: str(LIMITS.id) },
    { aliases: arr(str(LIMITS.text), 64) },
  ), LIMITS.people),
});
const scene: Check<CharacterScene> = obj({
  atom: int(0, LIMITS.atoms), quote: str(LIMITS.text), prefix: str(LIMITS.text), name: str(LIMITS.text),
  href: str(LIMITS.href), files: arr(str(LIMITS.href), 256), full_page: bool, before: str(LIMITS.text), after: str(LIMITS.text),
});
const goToTarget: Check<GoToTarget> = (value, path) => {
  if (!isRecord(value)) return fail(path, "not an object");
  if ("cfi" in value) return obj({ cfi: cfiShape })(value, path);
  if ("href" in value) return obj({ href: str(LIMITS.href, 1) })(value, path);
  return obj({ section: int(0, LIMITS.sections) })(value, path);
};
const bookSource: Check<BookSource> = obj(
  { url: str(LIMITS.href, 1), size: int(1), name: str(LIMITS.text), type: oneOf("application/epub+zip") },
  { transport: oneOf("fetch", "bridge") },
);

export const COMMAND_PAYLOADS: { [K in CommandType]: Check<CommandPayload<K>> } = {
  init: obj({ platform: oneOf("ios", "android"), reducedMotion: bool, mode: oneOf("reader", "preview", "import") }),
  open: obj({
    book: bookSource,
    manifest: obj({ mode: str(LIMITS.id), atoms: arr(atom, LIMITS.atoms) }),
    saved: obj({ bookmark: int(0, LIMITS.atoms), cfi: nullable(cfiShape) }),
    fromChapterStart: bool,
    state: readingState,
    preferences,
    highlights: arr(highlight, LIMITS.highlights),
    names,
  }),
  close: empty,
  setReadingState: readingState,
  resetPass: obj({ epoch: int(0) }),
  goTo: obj({ target: goToTarget }, { confirmed: bool }),
  select: obj({ cfi: cfiShape }),
  turn: obj({ direction: oneOf("next", "prev") }),
  history: obj({ direction: oneOf("back", "forward") }),
  setPreferences: obj({ preferences }),
  setHighlights: obj({ highlights: arr(highlight, LIMITS.highlights) }),
  clearSelection: empty,
  setNames: names,
  setInteractive: obj({ interactive: bool }),
  search: obj({ query: str(LIMITS.text, 1), generation: int(0), completed: int(0, LIMITS.atoms), toc }),
  anchors: obj({ edge: oneOf("start", "end") }),
  sceneCfi: obj({ scene }),
  showScene: obj({ cfi: cfiShape, scene }),
  convert: obj({ url: str(LIMITS.href, 1), size: int(1), name: str(LIMITS.text), type: str(LIMITS.id * 2) }),
  tts: obj({ action: oneOf("play", "pause", "stop", "next", "prev") }, { rate: num(0.5, 2), voice: str(LIMITS.text) }),
  speechEvent: obj(
    { utterance: str(LIMITS.id, 1), event: oneOf("start", "boundary", "end", "error", "pause", "resume") },
    { charIndex: int(0) },
  ),
  ackThrough: obj({ seq: int(0) }),
  replay: obj({ fromSeq: int(1) }),
  cancelSearch: obj({ generation: int(0) }),
  ping: empty,
} as never;

const relocation: Check<Relocation> = obj({
  cfi: nullable(cfiShape),
  section: nullable(int(0, LIMITS.sections)),
  geometry: nullable(pageAt),
  blank: bool,
  admitted: nullable(obj({
    atom: int(0, LIMITS.atoms),
    currentAnchor: obj({ cfi: cfiShape, atom: int(1, LIMITS.atoms) }),
    report: nullable(obj({ cfi: cfiShape, offset: int(0), completedChapter: int(0, LIMITS.atoms) })),
    finishCandidate: nullable(obj({ cfi: cfiShape, offset: int(0) })),
    page: nullable(obj({ start: nullable(readAnchor), end: nullable(readAnchor), words: int(0) })),
    minutesLeft: nullable(num(0)),
    lastPassageText: nullable(str(LIMITS.passage)),
  })),
});
const features: Check<Features> = obj({
  groupBy: bool, segmenter: bool, privateFields: bool, containerQueries: bool, highlightApi: bool, caretFromPoint: bool,
});

export const EVENT_PAYLOADS: { [K in EventType]: Check<EventPayload<K>> } = {
  hello: obj({ protocol: obj({ major: int(0), minor: int(0) }), commit: str(64), features }),
  opening: obj({ stage: oneOf("unpacking", "opening", "marks", "placing") }),
  opened: obj({ sections: int(0, LIMITS.sections), sectionAtom: arr(atomIndex, LIMITS.sections), toc }),
  ready: obj({ history: obj({ back: bool, forward: bool }) }),
  navigating: obj({ navigating: bool }),
  relocate: relocation,
  selection: obj({ selection: nullable(obj({ anchor: markAnchor, text: str(LIMITS.selection, 1) })), rect: nullable(tapRect) }),
  nameTap: obj({ entityId, calledAs: str(LIMITS.text), before: nullable(readAnchor), rect: tapRect }),
  jumpBlocked: obj({ href: str(LIMITS.href, 1), chapter: int(0, LIMITS.atoms + 1) }),
  externalLink: obj({ href: str(LIMITS.href, 1) }),
  pagePress: empty,
  tap: obj({ x: num(), y: num(), width: num(0), height: num(0) }),
  shortcut: obj({ key: oneOf("/", "n") }),
  history: obj({ back: bool, forward: bool }),
  searchResults: obj({
    generation: int(0),
    results: arr(obj({ cfi: cfiShape, excerpt: obj({ pre: str(LIMITS.text), match: str(LIMITS.text), post: str(LIMITS.text) }), atom: int(0, LIMITS.atoms) }), LIMITS.searchResults),
  }),
  ttsState: obj({ mode: oneOf("idle", "playing", "paused", "ended", "error"), message: str(LIMITS.text) }),
  speak: obj({ utterance: str(LIMITS.id, 1), text: str(LIMITS.passage), lang: nullable(str(LIMITS.id)), rate: num(0.5, 2), voice: nullable(str(LIMITS.text)) }),
  speechControl: obj({ action: oneOf("cancel", "pause", "resume") }),
  converted: obj({ id: str(LIMITS.id, 1), index: int(0), last: bool, base64: str(LIMITS.pageMessageChars - 1024) }, { name: str(LIMITS.text) }),
  error: obj({ scope: oneOf("open", "place", "annotation", "search", "tts", "bridge", "convert"), message: str(LIMITS.text), fatal: bool }),
  log: obj({ level: oneOf("debug", "info", "warn", "error"), message: str(LIMITS.text) }),
  resend: obj({ fromCseq: int(1) }),
} as never;

export const REQUEST_PAYLOADS: { [K in PageRequest["type"]]: Check<Extract<PageRequest, { type: K }>["payload"]> } = {
  readBytes: obj({ offset: int(0), length: int(1, LIMITS.readBytes) }),
};
export const REQUEST_REPLIES: { [K in keyof PageRequestReply]: Check<PageRequestReply[K]> } = {
  readBytes: obj({ base64: str(Math.ceil(LIMITS.readBytes / 3) * 4 + 4) }),
};

/** The reply each answered command must carry (an `ack` with no listed shape replies `{}`). */
export const REPLY_PAYLOADS: Partial<Record<CommandType, Check<unknown>>> = {
  open: obj({ sections: int(0, LIMITS.sections) }),
  goTo: obj({ held: bool }),
  search: obj({ generation: int(0), count: int(0, LIMITS.searchResults) }),
  anchors: obj({ anchor: nullable(readAnchor), relocationSeq: nullable(int(1)) }),
  sceneCfi: obj({ cfi: nullable(cfiShape) }),
  convert: obj({ name: str(LIMITS.text, 1), bytes: int(1), chunks: int(1) }),
};
export const replyPayload = (type: CommandType): Check<unknown> => REPLY_PAYLOADS[type] ?? empty;

// ---------------------------------------------------------------------------------------------
// Envelope validation

/** 32 random bytes in base64url: the per-boot keys (1.8 layer 4). */
const KEY = /^[A-Za-z0-9_-]{43}$/;
/** 16 random bytes in base64url: the boot instance id. */
const INSTANCE = /^[A-Za-z0-9_-]{22}$/;
const key: Check<string> = (value, path) => (typeof value === "string" && KEY.test(value) ? value : fail(path, "not a key"));
const instance: Check<string> = (value, path) =>
  (typeof value === "string" && INSTANCE.test(value) ? value : fail(path, "not an instance id"));
const wireError: Check<WireError> = obj({ code: str(LIMITS.id, 1), message: str(LIMITS.text) });
const has = (table: object, type: unknown): type is string =>
  typeof type === "string" && Object.prototype.hasOwnProperty.call(table, type);

export type Parsed<T> = { ok: true; message: T } | { ok: false; reason: string };

/** A page message whose envelope is sound (version, instance, seq, key, kind, and its type or id)
 * while the rest is not. Native can still tell which numbered message of which page it was, so its
 * seq is taken as received and the message is dropped with a named cause, rather than left as a gap
 * no replay can fill: the page would only send the same invalid message again (`client.ts`). */
export type PageEnvelope = { instance: string; seq: number; key: string; kind: "event" | "request" | "reply"; type: string | null; id: string | null };
export type ParsedPage = Parsed<PageMessage> | { ok: false; reason: string; envelope: PageEnvelope };

function parseJson(raw: unknown, maxChars: number): Record<string, unknown> {
  if (typeof raw !== "string") return fail("$", "not a string");
  if (raw.length > maxChars) return fail("$", `longer than ${maxChars} characters`);
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return fail("$", "not JSON");
  }
  if (!isRecord(value)) return fail("$", "not an object");
  return value;
}

/** Native's check of everything the page sends (1.8 layer 5). The payload of a `reply` is checked
 * against the command it answers by the client, which knows that command (`replyPayload`). */
export function parsePageMessage(raw: unknown): ParsedPage {
  let envelope: PageEnvelope | null = null;
  try {
    const m = parseJson(raw, LIMITS.pageMessageChars);
    const head = { v: oneOf(PROTOCOL_V), instance, seq: int(1), key };
    envelope = pageEnvelope(m, head);
    if (m.kind === "event") {
      const message = obj({ ...head, kind: oneOf("event"), type: oneOf(...(Object.keys(EVENT_PAYLOADS) as EventType[])), payload: passThrough })(m, "$");
      return { ok: true, message: { ...message, payload: EVENT_PAYLOADS[message.type](m.payload, "$.payload") } as PageMessage };
    }
    if (m.kind === "request") {
      const message = obj({ ...head, kind: oneOf("request"), id: str(LIMITS.id, 1), type: oneOf("readBytes"), payload: passThrough })(m, "$");
      return { ok: true, message: { ...message, payload: REQUEST_PAYLOADS.readBytes(m.payload, "$.payload") } as PageMessage };
    }
    if (m.kind === "reply") {
      const message = m.ok === true
        ? obj({ ...head, kind: oneOf("reply"), id: str(LIMITS.id, 1), watermark: int(0), ok: (v, p) => (v === true ? true : fail(p, "not a boolean")), payload: passThrough })(m, "$")
        : obj({ ...head, kind: oneOf("reply"), id: str(LIMITS.id, 1), watermark: int(0), ok: (v, p) => (v === false ? false : fail(p, "not a boolean")), error: wireError })(m, "$");
      return { ok: true, message: message as PageMessage };
    }
    return fail("$.kind", "not event, request or reply");
  } catch (error) {
    const reason = error instanceof ProtocolError ? error.message : String(error);
    return envelope ? { ok: false, reason, envelope } : { ok: false, reason };
  }
}

/** The envelope alone, or null when even that is not sound (then the message is simply dropped). */
function pageEnvelope(m: Record<string, unknown>, head: Record<string, Check<unknown>>): PageEnvelope | null {
  try {
    const kind = oneOf("event", "request", "reply")(m.kind, "$.kind");
    const picked = { v: m.v, instance: m.instance, seq: m.seq, key: m.key, kind };
    const checked = obj({ ...head, kind: passThrough })(picked, "$") as unknown as { instance: string; seq: number; key: string };
    const type = kind === "event" ? oneOf(...(Object.keys(EVENT_PAYLOADS) as EventType[]))(m.type, "$.type")
      : kind === "request" ? oneOf("readBytes")(m.type, "$.type") : null;
    const id = kind === "event" ? null : str(LIMITS.id, 1)(m.id, "$.id");
    return { instance: checked.instance, seq: checked.seq, key: checked.key, kind, type, id };
  } catch {
    return null;
  }
}

/** The page's check of everything native sends. */
export function parseNativeMessage(raw: unknown): Parsed<NativeMessage> {
  try {
    return checkNativeMessage(parseJson(raw, LIMITS.nativeMessageChars), true);
  } catch (error) {
    return { ok: false, reason: error instanceof ProtocolError ? error.message : String(error) };
  }
}

/** The same check of an already parsed message. The page authenticates a command before it
 * validates it and passes it here without its key (`withKey: false`), so no validator ever sees
 * the native key (`pageChannel.ts`). */
export function checkNativeMessage(m: Record<string, unknown>, withKey: boolean): Parsed<NativeMessage> {
  try {
    const head: Record<string, Check<unknown>> = withKey
      ? { v: oneOf(PROTOCOL_V), instance, cseq: int(1), key }
      : { v: oneOf(PROTOCOL_V), instance, cseq: int(1) };
    if (m.kind === "command") {
      if (!has(COMMAND_PAYLOADS, m.type)) return fail("$.type", "not a command");
      const type = m.type as CommandType;
      const answered = COMMAND_REPLY[type] !== "none";
      const message = obj(
        { ...head, kind: oneOf("command"), type: oneOf(type), payload: passThrough },
        answered ? { id: str(LIMITS.id, 1) } : {},
      )(m, "$");
      if (COMMAND_REPLY[type] === "request" && !("id" in message)) fail("$.id", "missing");
      return { ok: true, message: { ...message, payload: COMMAND_PAYLOADS[type](m.payload, "$.payload") } as NativeMessage };
    }
    if (m.kind === "reply") {
      const message = obj(
        { ...head, kind: oneOf("reply"), id: str(LIMITS.id, 1), ok: bool },
        { payload: passThrough, error: wireError },
      )(m, "$");
      return { ok: true, message: message as NativeMessage };
    }
    return fail("$.kind", "not command or reply");
  } catch (error) {
    return { ok: false, reason: error instanceof ProtocolError ? error.message : String(error) };
  }
}

// ---------------------------------------------------------------------------------------------
// Small helpers both sides use

const B64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
/** base64url without padding (keys and instance ids). */
export function base64url(bytes: Uint8Array): string {
  let out = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const n = (bytes[i] << 16) | ((bytes[i + 1] ?? 0) << 8) | (bytes[i + 2] ?? 0);
    out += B64URL[(n >> 18) & 63] + B64URL[(n >> 12) & 63];
    if (i + 1 < bytes.length) out += B64URL[(n >> 6) & 63];
    if (i + 2 < bytes.length) out += B64URL[n & 63];
  }
  return out;
}
export const KEY_BYTES = 32;
export const INSTANCE_BYTES = 16;

/** Compares two keys in time independent of where they differ. */
export function sameKey(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

/** Whether a page message may be shown as `PageUnavailable` to the barrier: the error class both
 * sides use for a page that is gone, timed out or broken (3.1 rules 3 and 6, 3.5). */
export class PageUnavailable extends Error {
  readonly code = ERROR_CODES.pageUnavailable;
  constructor(why: string) {
    super(`PageUnavailable: ${why}`);
    this.name = "PageUnavailable";
  }
}
