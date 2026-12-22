// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { describe, expect, test } from "vitest";
import { BOOK_END_LINE, bookEndNoteLeft, leaveBookEndNote } from "./bookEndNote";
import { memoryStore, type Call } from "./fixtures/fakePorts";
import { KNOWN_BUGS } from "./fixtures/knownBugs";
import { POINT } from "./fixtures/replyChecks";
import { createKeptQuestions, keptQuestionKey } from "./keptQuestion";
import type { BookEndNoteApi } from "./ports";
import { createStandingStore, standingOf, tasteIn } from "./standing";
import type { AskAnswer } from "./wire";

describe("Mothli standing", () => {
  test.each([
    [null, null],
    [3, null],
    [{}, null],
    [{ state: "gone" }, null],
    [{ state: "new", why: "plan" }, { state: "new", why: null }],
    [{ state: "ended", why: "plan" }, { state: "ended", why: "plan" }],
    [{ state: "ended", why: "other" }, { state: "ended", why: null }],
    [{ state: "paying" }, { state: "paying", why: null }],
    // The free taste (ADR 0066) is a new reader's only.
    [{ state: "new", taste: { book_id: "b", through: 3 } }, { state: "new", why: null, taste: { book_id: "b", through: 3 } }],
    [{ state: "new", taste: { book_id: null, through: null } }, { state: "new", why: null, taste: { book_id: null, through: null } }],
    [{ state: "ended", why: "plan", taste: { book_id: "b", through: 3 } }, { state: "ended", why: "plan" }],
  ])("standingOf(%j)", (value, expected) => {
    expect(standingOf(value)).toEqual(expected);
  });

  test("the server's word changes it; listeners hear each change once", () => {
    const store = createStandingStore();
    let told = 0;
    store.subscribe(() => told++);
    expect(store.closed()).toBe(false);
    store.set({ state: "paying" });
    expect([store.get(), store.closed()]).toEqual([{ state: "paying", why: null }, false]);
    store.notePlan("plan");
    expect([store.get(), store.closed()]).toEqual([{ state: "ended", why: "plan" }, true]);
    store.notePlan("plan"); // the same word again: nothing to tell
    store.notePlan(null);
    expect(store.get()).toEqual({ state: "new", why: null });
    store.noteJoined();
    expect([store.get(), store.closed()]).toEqual([{ state: "paying", why: null }, false]);
    store.set(null);
    expect(store.get()).toBeNull();
    expect(told).toBe(5);
    // Another book's refusal leaves the free taste; its own book's ends it.
    store.set({ state: "new", taste: { book_id: "b", through: 3 } });
    store.notePlan(null, "other");
    expect(tasteIn(store.get(), "b")).toBe(3);
    store.notePlan(null, "b");
    expect(tasteIn(store.get(), "b")).toBeNull();
  });
});

describe("kept question", () => {
  test("keys", () => {
    expect(keptQuestionKey("local", "home")).toBe("mothli.keptQuestion:local:home");
    expect(keptQuestionKey("u:1", { book: "a/b c" })).toBe("mothli.keptQuestion:u%3A1:book:a%2Fb%20c");
  });

  test("one per place, trimmed and capped, handed out once", () => {
    const store = memoryStore();
    const kept = createKeptQuestions({ store, owner: () => "local" });
    kept.keep("home", "  x ");
    expect(kept.get("home")).toBeNull();
    kept.keep("home", `  ${"q".repeat(600)}  `);
    expect(kept.get("home")).toHaveLength(500);
    kept.keep({ book: "b" }, " Who is Harriet? ");
    expect(store.data.get("mothli.keptQuestion:local:book:b")).toBe(JSON.stringify({ question: "Who is Harriet?" }));
    expect(kept.take({ book: "b" })).toBe("Who is Harriet?");
    expect(kept.take({ book: "b" })).toBeNull();
    kept.drop("home");
    expect(store.data.size).toBe(0);
  });

  test(`[${KNOWN_BUGS.B2.title}] storage full: this visit's copy, until storage takes a write again`, () => {
    const store = memoryStore();
    store.data.set("mothli.keptQuestion:local:home", JSON.stringify({ question: "Older one?" }));
    const setItem = store.setItem;
    store.setItem = () => { throw new Error("QuotaExceededError"); };
    const kept = createKeptQuestions({ store, owner: () => "local" });
    kept.keep("home", "Kept?");
    expect(kept.get("home")).toBe("Kept?");
    expect(kept.take("home")).toBe("Kept?");
    expect(kept.get("home")).toBeNull(); // removed from storage too
    store.setItem = setItem;
    kept.keep("home", "Saved now?");
    expect(store.data.get("mothli.keptQuestion:local:home")).toBe(JSON.stringify({ question: "Saved now?" }));
    expect(kept.get("home")).toBe("Saved now?");
  });

  test(`[${KNOWN_BUGS.B2.title}] storage blocked, the reader unreadable: kept for this visit`, () => {
    const kept = createKeptQuestions({ store: memoryStore(null, true), owner: () => { throw new Error("SecurityError"); } });
    kept.keep({ book: "b" }, "Kept?");
    expect(kept.get({ book: "b" })).toBe("Kept?");
    expect(kept.take({ book: "b" })).toBe("Kept?");
    expect(kept.take({ book: "b" })).toBeNull();
  });

  test("storage that works is read each time (another tab's change is seen)", () => {
    const store = memoryStore();
    const kept = createKeptQuestions({ store, owner: () => "local" });
    kept.keep("home", "Mine?");
    store.data.set("mothli.keptQuestion:local:home", JSON.stringify({ question: "From another tab?" }));
    expect(kept.get("home")).toBe("From another tab?");
  });

  test("unreadable entries are nothing; without storage, this visit's copy", () => {
    const store = memoryStore();
    const kept = createKeptQuestions({ store, owner: () => "local" });
    store.data.set("mothli.keptQuestion:local:home", JSON.stringify({ question: 5 }));
    expect(kept.get("home")).toBeNull();
    const calls: Call[] = [];
    const broken = createKeptQuestions({ store: memoryStore(calls, true), owner: () => "local" });
    broken.keep("home", "Memory only?");
    expect(broken.get("home")).toBe("Memory only?");
    expect(broken.take("home")).toBe("Memory only?");
    expect(broken.get("home")).toBeNull();
  });
});

describe("book-end note", () => {
  const good: AskAnswer = { as_of_chapter: 2, insufficient_evidence: false, claims: [], citations: [], cost: null, read_frontier: POINT };
  function setup(answer: AskAnswer | null, turns: { role: "user" | "assistant"; content: string; atom: number }[] = [], sentences = ["What an ending."]) {
    const calls: string[] = [];
    const store = memoryStore();
    const api: BookEndNoteApi = {
      bookConversation: async (id) => { calls.push(`bookConversation(${id})`); return { turns }; },
      askBookStream: async (id, question, bookmark, frontier, onSentence) => {
        calls.push(`askBookStream(${id}, ${question}, ${bookmark}, ${frontier.id === POINT.id})`);
        sentences.forEach(onSentence);
        return answer;
      },
    };
    return { calls, store, ports: { api, store, owner: () => "local" } };
  }
  const prepare = (calls: string[], point = POINT) => async () => { calls.push("prepareReadContext"); return point; };

  test("asked once: the conversation first, then the barrier, then the line", async () => {
    const { calls, store, ports } = setup(good);
    expect(await leaveBookEndNote(ports, "b", prepare(calls), () => true)).toBe("What an ending.");
    expect(calls).toEqual(["bookConversation(b)", "prepareReadContext", `askBookStream(b, ${BOOK_END_LINE}, 2, true)`]);
    expect(store.data.get("mothli.bookEndNote:local:b")).toBe("yes");
    expect(bookEndNoteLeft(ports, "b")).toBe(true);
    expect(await leaveBookEndNote(ports, "b", prepare(calls), () => true)).toBeNull();
    expect(calls).toHaveLength(3);
  });

  test.each([
    ["insufficient evidence", { ...good, insufficient_evidence: true }],
    ["speaks from past the book's end", { ...good, as_of_chapter: 3 }],
    ["cites past it", { ...good, citations: [{ id: 1, ordinal: 3, chapter_key: "", href: "", title: "", excerpt: "" }] }],
    ["another frontier", { ...good, read_frontier: { ...POINT, id: "0" } }],
    ["no frontier in the answer", { ...good, read_frontier: undefined }],
    ["no streamed replies", null],
  ] as const)("nothing shown: %s", async (_, answer) => {
    const { calls, ports } = setup(answer as AskAnswer | null);
    expect(await leaveBookEndNote(ports, "b", prepare(calls), () => true)).toBeNull();
  });

  test("already asked on another device, or no words: nothing shown", async () => {
    const asked = setup(good, [{ role: "user", content: ` ${BOOK_END_LINE} `, atom: 2 }]);
    expect(await leaveBookEndNote(asked.ports, "b", prepare(asked.calls), () => true)).toBeNull();
    expect(asked.calls).toEqual(["bookConversation(b)"]);
    const silent = setup(good, [], []);
    expect(await leaveBookEndNote(silent.ports, "b", prepare(silent.calls), () => true)).toBeNull();
  });

  test("the reader left the book: nothing asked", async () => {
    const { calls, ports } = setup(good);
    expect(await leaveBookEndNote(ports, "b", prepare(calls), () => false)).toBeNull();
    expect(calls).toEqual(["bookConversation(b)", "prepareReadContext"]);
  });
});
