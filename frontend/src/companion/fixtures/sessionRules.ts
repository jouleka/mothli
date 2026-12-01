/** Shared fixtures: when the book's conversation starts a new session, and how the server's copy
 * is merged with what is on screen. Plain data. */

export type Place = { bookId: string; bookmark: number; owner: string; readingPass: string };
export const FIRST_PLACE: Place = { bookId: "b", bookmark: 2, owner: "local", readingPass: "0" };

/** `retainSession`: from FIRST_PLACE to `next`. A new session drops the reply in flight. */
export const SESSION_ROWS: { name: string; next: Place; newSession: boolean }[] = [
  { name: "same place", next: FIRST_PLACE, newSession: false },
  { name: "the bookmark advances", next: { ...FIRST_PLACE, bookmark: 3 }, newSession: false },
  { name: "the bookmark falls (rewind)", next: { ...FIRST_PLACE, bookmark: 1 }, newSession: true },
  { name: "a new reading pass", next: { ...FIRST_PLACE, readingPass: "1" }, newSession: true },
  { name: "another book", next: { ...FIRST_PLACE, bookId: "c" }, newSession: true },
  { name: "another reader signed in", next: { ...FIRST_PLACE, owner: "11111111-1111-4111-8111-111111111111" }, newSession: true },
];

/** Draft storage keys: `litlet.pip.conversation:<owner>:<book>:<pass>`, each part URI-encoded. */
export const DRAFT_KEY_ROWS: { owner: string; bookId: string; pass: string; key: string }[] = [
  { owner: "local", bookId: "b", pass: "0", key: "litlet.pip.conversation:local:b:0" },
  { owner: "u:1", bookId: "a/b c", pass: "2", key: "litlet.pip.conversation:u%3A1:a%2Fb%20c:2" },
];

type Ex = { id: string; question: string; reply: string | null; at: number; stored?: boolean; arrived?: number };
/** `mergeWithServer(server, shown, loadStarted)`: the ids shown afterwards, in order, and which
 * still carry `arrived`. A reply is `null` when the server kept none (insufficient evidence). */
export const MERGE_ROWS: { name: string; server: Ex[]; shown: Ex[]; loadStarted: number; ids: string[]; arrived: string[] }[] = [
  {
    name: "the server has the streamed reply: it keeps its place and identity, and stops waiting",
    server: [{ id: "s1", question: "Who  met?", reply: "Berenice met Aldric.", at: 50, stored: true }],
    shown: [{ id: "m1", question: "Who met?", reply: "Berenice  met Aldric.", at: 100, stored: true, arrived: 100 }],
    loadStarted: 200, ids: ["m1"], arrived: [],
  },
  {
    name: "not on the server yet, arrived within the grace: kept",
    server: [],
    shown: [{ id: "m1", question: "Who met?", reply: "Berenice met Aldric.", at: 100, stored: true, arrived: 100 }],
    loadStarted: 5100, ids: ["m1"], arrived: ["m1"],
  },
  {
    name: "not on the server, arrived before the grace: the server's word stands",
    server: [],
    shown: [{ id: "m1", question: "Who met?", reply: "Berenice met Aldric.", at: 100, stored: true, arrived: 100 }],
    loadStarted: 5101, ids: [], arrived: [],
  },
  {
    name: "stored but never arrived here and gone from the server: dropped",
    server: [],
    shown: [{ id: "m1", question: "Old?", reply: "Old.", at: 100, stored: true }],
    loadStarted: 200, ids: [], arrived: [],
  },
  {
    name: "kept only here (a recap, a passage reply): stays, sorted by time",
    server: [{ id: "s1", question: "Q", reply: "A.", at: 300, stored: true }],
    shown: [{ id: "r1", question: "Welcome back", reply: "Recap.", at: 100 }],
    loadStarted: 400, ids: ["r1", "s1"], arrived: [],
  },
  {
    name: "different words: the server's copy, not the one on screen",
    server: [{ id: "s1", question: "Who met?", reply: "Someone else.", at: 100, stored: true }],
    shown: [{ id: "m1", question: "Who met?", reply: "Berenice met Aldric.", at: 100, stored: true }],
    loadStarted: 200, ids: ["s1"], arrived: [],
  },
  {
    name: "two identical exchanges each match once",
    server: [
      { id: "s1", question: "Again?", reply: "Yes.", at: 100, stored: true },
      { id: "s2", question: "Again?", reply: "Yes.", at: 200, stored: true },
    ],
    shown: [{ id: "m1", question: "Again?", reply: "Yes.", at: 100, stored: true }],
    loadStarted: 300, ids: ["m1", "s2"], arrived: [],
  },
  {
    name: "a reply the server kept nothing of matches one with no reply",
    server: [{ id: "s1", question: "Held back?", reply: null, at: 100, stored: true }],
    shown: [{ id: "m1", question: "Held back?", reply: null, at: 100, stored: true }],
    loadStarted: 200, ids: ["m1"], arrived: [],
  },
  {
    name: "at most forty, the latest",
    server: Array.from({ length: 45 }, (_, index) => ({ id: `s${index}`, question: `Q${index}`, reply: `A${index}.`, at: index, stored: true })),
    shown: [],
    loadStarted: 100, ids: Array.from({ length: 40 }, (_, index) => `s${index + 5}`), arrived: [],
  },
];
