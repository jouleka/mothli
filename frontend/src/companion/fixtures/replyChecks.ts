/** Shared fixtures: the reply checks, accepting and rejecting cases. Plain data (no imports at
 * run time), so the web suite and a mobile suite (Hermes) replay exactly the same rows. */
import type { AskCitation, ReadFrontier } from "../wire";

export const POINT: ReadFrontier = { id: "f".repeat(64), atom: 2, offset: 120, position_epoch: 0, available_chapter: 2 };
const OTHER_POINT: ReadFrontier = { ...POINT, id: "e".repeat(64) };
const cite = (ordinal: number, extra: Partial<AskCitation> = {}): AskCitation => ({
  id: ordinal, ordinal, chapter_key: `c${ordinal}`, href: `c${ordinal}.xhtml`, title: `Chapter ${ordinal}`, excerpt: "…", ...extra,
});

/** `requestBookmarkOf(bookmark, readPoint)`. */
export const REQUEST_BOOKMARK_ROWS: { name: string; bookmark: number; readPoint: ReadFrontier | null; expected: number }[] = [
  { name: "no frontier: the bookmark", bookmark: 3, readPoint: null, expected: 3 },
  { name: "frontier behind: the bookmark", bookmark: 3, readPoint: POINT, expected: 3 },
  { name: "frontier ahead: the frontier", bookmark: 1, readPoint: POINT, expected: 2 },
  { name: "both zero", bookmark: 0, readPoint: null, expected: 0 },
];

/** `replyOutOfBounds(reply, requestBookmark, readPoint)`: true = rejected, nothing shown. */
export const REPLY_CHECK_ROWS: {
  name: string;
  check: "as_of_chapter" | "citations" | "read_frontier" | "none";
  reply: { as_of_chapter: number; citations: AskCitation[]; read_frontier?: ReadFrontier };
  requestBookmark: number;
  readPoint: ReadFrontier | null;
  reject: boolean;
}[] = [
  { name: "all within", check: "none", reply: { as_of_chapter: 2, citations: [cite(1), cite(2)], read_frontier: POINT }, requestBookmark: 2, readPoint: POINT, reject: false },
  { name: "earlier chapter", check: "none", reply: { as_of_chapter: 0, citations: [], read_frontier: POINT }, requestBookmark: 2, readPoint: POINT, reject: false },
  { name: "speaks from a later chapter", check: "as_of_chapter", reply: { as_of_chapter: 3, citations: [cite(1)], read_frontier: POINT }, requestBookmark: 2, readPoint: POINT, reject: true },
  { name: "cites a later chapter", check: "citations", reply: { as_of_chapter: 2, citations: [cite(1), cite(3)], read_frontier: POINT }, requestBookmark: 2, readPoint: POINT, reject: true },
  { name: "cites only the chapter asked up to", check: "citations", reply: { as_of_chapter: 2, citations: [cite(2)], read_frontier: POINT }, requestBookmark: 2, readPoint: POINT, reject: false },
  { name: "answers from another frontier", check: "read_frontier", reply: { as_of_chapter: 2, citations: [], read_frontier: OTHER_POINT }, requestBookmark: 2, readPoint: POINT, reject: true },
  { name: "answers from no frontier", check: "read_frontier", reply: { as_of_chapter: 2, citations: [] }, requestBookmark: 2, readPoint: POINT, reject: true },
  { name: "same frontier id, other fields differ", check: "read_frontier", reply: { as_of_chapter: 2, citations: [], read_frontier: { ...POINT, offset: 999 } }, requestBookmark: 2, readPoint: POINT, reject: false },
  { name: "asked without a frontier: not checked", check: "read_frontier", reply: { as_of_chapter: 2, citations: [] }, requestBookmark: 2, readPoint: null, reject: false },
  { name: "asked without a frontier, still bounded", check: "as_of_chapter", reply: { as_of_chapter: 3, citations: [] }, requestBookmark: 2, readPoint: null, reject: true },
  { name: "frontier further than the bookmark", check: "none", reply: { as_of_chapter: 4, citations: [cite(4)], read_frontier: POINT }, requestBookmark: 4, readPoint: POINT, reject: false },
];

/** `passageReplyOutOfBounds(citation, anchor)` (local mode). */
export const PASSAGE_CHECK_ROWS: {
  name: string; citation: (AskCitation & { cfi?: string }) | null; anchor: { atom: number; cfi: string }; reject: boolean;
}[] = [
  { name: "no citation", citation: null, anchor: { atom: 2, cfi: "epubcfi(/6/4)" }, reject: false },
  { name: "cites the passage", citation: cite(2, { cfi: "epubcfi(/6/4)" }), anchor: { atom: 2, cfi: "epubcfi(/6/4)" }, reject: false },
  { name: "another chapter", citation: cite(3, { cfi: "epubcfi(/6/4)" }), anchor: { atom: 2, cfi: "epubcfi(/6/4)" }, reject: true },
  { name: "another place", citation: cite(2, { cfi: "epubcfi(/6/8)" }), anchor: { atom: 2, cfi: "epubcfi(/6/4)" }, reject: true },
];

/** `closeoutOutOfBounds(result, bookmark)` (local mode). */
export const CLOSEOUT_CHECK_ROWS: { name: string; result: { as_of_chapter: number; citations: AskCitation[] }; bookmark: number; reject: boolean }[] = [
  { name: "within", result: { as_of_chapter: 2, citations: [cite(2)] }, bookmark: 2, reject: false },
  { name: "later chapter", result: { as_of_chapter: 3, citations: [] }, bookmark: 2, reject: true },
  { name: "cites later", result: { as_of_chapter: 2, citations: [cite(3)] }, bookmark: 2, reject: true },
];

/** `exchangeShown(exchange, bookmark)`: what the conversation shows. */
export const SHOWN_ROWS: { name: string; exchange: { stored?: boolean; passage?: boolean; answer: { as_of_chapter: number } }; bookmark: number; shown: boolean }[] = [
  { name: "the server's, from later", exchange: { stored: true, answer: { as_of_chapter: 5 } }, bookmark: 2, shown: true },
  { name: "a passage reply, from later", exchange: { passage: true, answer: { as_of_chapter: 5 } }, bookmark: 2, shown: true },
  { name: "kept here, within", exchange: { answer: { as_of_chapter: 2 } }, bookmark: 2, shown: true },
  { name: "kept here, from later", exchange: { answer: { as_of_chapter: 3 } }, bookmark: 2, shown: false },
];
