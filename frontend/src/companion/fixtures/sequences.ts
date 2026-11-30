/** Shared fixtures: scripted questions in the book, with the exact sequence of outside calls the
 * core makes (the pre-question sequence) and what the reader is left with. Replayed against the
 * recording fake (`fakePorts.ts`); a mobile suite replays the same rows. Plain data. */
import type { AskAnswer } from "../wire";
import type { BookScript } from "./fakePorts";
import type { KnownBugId } from "./knownBugs";
import { POINT } from "./replyChecks";

const answer = (extra: Partial<AskAnswer> = {}): AskAnswer => ({
  as_of_chapter: 2, insufficient_evidence: false, style: "prose",
  claims: [{ text: "Berenice met Aldric.", citation_ids: [1] }],
  citations: [{ id: 1, ordinal: 2, chapter_key: "c2", href: "c2.xhtml", title: "The forge", excerpt: "…" }],
  cost: null, read_frontier: POINT, ...extra,
});

export type Sequence = {
  name: string;
  /** This row pins a known bug (`knownBugs.ts`): today's behaviour, not the specification. */
  knownBug?: KnownBugId;
  /** How the panel asks: bookmark, hosted, and whether the reader gives a barrier. */
  ask: { bookmark: number; hosted: boolean; barrier: boolean; closed?: boolean };
  /** Typed in the box and sent (`typed`), or a shortcut sent as is. */
  send: { typed: string } | { shortcut: string };
  script: BookScript;
  /** The outside calls, in order (`port(JSON args…)`). */
  trace: string[];
  /** What is left on screen and kept. */
  after: {
    error: string;
    box: string;
    exchanges: { question: string; stored: boolean }[];
    streaming: string;
    busy: boolean;
    kept: string | null;
    offersShown: number | null;
  };
};

/** A reply that failed its checks says so (known bug B1, fixed). */
const UNCHECKED = "I couldn’t check that reply against your read pages. Try again?";
const F = JSON.stringify(POINT);
const Q = "Who met at the forge?";

export const SEQUENCES: Sequence[] = [
  {
    name: "hosted: barrier, then the streamed reply, accepted",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ sentences: ["Berenice met Aldric."], answer: answer() }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: "", box: "", exchanges: [{ question: Q, stored: true }], streaming: "", busy: false, kept: null, offersShown: 0 },
  },
  {
    name: "the frontier is further than the bookmark: asked up to the frontier",
    ask: { bookmark: 1, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ answer: answer() }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: "", box: "", exchanges: [{ question: Q, stored: true }], streaming: "", busy: false, kept: null, offersShown: 0 },
  },
  {
    name: "a reply with an offer to count skipped chapters",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { shortcut: "Catch me up" },
    script: { prepare: POINT, stream: [{ answer: answer({ offers: [{ book_id: "b", title: "T", atoms: [1], chapters: "chapter 1" }] }) }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "Catch me up", 2, ${F})`],
    after: { error: "", box: "", exchanges: [{ question: "Catch me up", stored: true }], streaming: "", busy: false, kept: null, offersShown: 1 },
  },
  {
    name: "rejected: speaks from a later chapter; the words go back in the box",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ answer: answer({ as_of_chapter: 3 }) }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: UNCHECKED, box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "rejected: cites a later chapter",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ answer: answer({ citations: [{ id: 1, ordinal: 3, chapter_key: "c3", href: "c3.xhtml", title: "", excerpt: "" }] }) }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: UNCHECKED, box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "rejected: answers from another read frontier",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ answer: answer({ read_frontier: { ...POINT, id: "0".repeat(64) } }) }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: UNCHECKED, box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "hosted, the read map is off (no frontier): nothing is asked, a failed reply",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: null },
    trace: ["prepareReadContext()"],
    after: { error: "I couldn’t get a reply. Try again?", box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "hosted, no streamed replies on this server: a failed reply",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ answer: null }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: "I couldn’t get a reply. Try again?", box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "the barrier fails (position changed): its line",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: { error: { api: { status: 409, message: "pass changed" } } } },
    trace: ["prepareReadContext()"],
    after: { error: "Your reading position changed. Please try again from this page.", box: Q, exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "the reply is refused for the plan: the question is kept, no line",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { typed: Q },
    script: { prepare: POINT, stream: [{ error: { api: { status: 402, message: "plan", code: "mothli_plan" } } }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "${Q}", 2, ${F})`],
    after: { error: "", box: "", exchanges: [], streaming: "", busy: false, kept: Q, offersShown: null },
  },
  {
    name: "Mothli is closed to the reader: nothing is asked, the question is kept",
    ask: { bookmark: 2, hosted: true, barrier: true, closed: true },
    send: { typed: Q },
    script: { prepare: POINT },
    trace: [],
    after: { error: "", box: "", exchanges: [], streaming: "", busy: false, kept: Q, offersShown: null },
  },
  {
    name: "a shortcut that fails leaves the box alone",
    ask: { bookmark: 2, hosted: true, barrier: true },
    send: { shortcut: "Catch me up" },
    script: { prepare: POINT, stream: [{ error: { api: { status: 429, message: "slow down" } } }] },
    trace: ["prepareReadContext()", `api.askBookStream("b", "Catch me up", 2, ${F})`],
    after: { error: "Mothli needs a short break. Try again shortly.", box: "", exchanges: [], streaming: "", busy: false, kept: null, offersShown: null },
  },
  {
    name: "local mode without a barrier: the non-streamed route, with what is on the panel",
    ask: { bookmark: 2, hosted: false, barrier: false },
    send: { typed: Q },
    script: { stream: [{ answer: answer({ read_frontier: undefined }) }] },
    trace: [`api.askBook("b", "${Q}", 2, [], null)`],
    after: { error: "", box: "", exchanges: [{ question: Q, stored: false }], streaming: "", busy: false, kept: null, offersShown: 0 },
  },
];
