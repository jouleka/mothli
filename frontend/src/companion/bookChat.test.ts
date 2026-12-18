// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { describe, expect, test } from "vitest";
import {
  type AskExchange,
  type AskSession,
  type BookAsk,
  cancelReply,
  clearConversation,
  createAskSession,
  draftKey,
  dropStoredConversations,
  loadHistory,
  mergeWithServer,
  retainSession,
  sendKeptQuestion,
  sendQuestion,
  storedExchanges,
} from "./bookChat";
import { recordingBookPorts } from "./fixtures/fakePorts";
import { POINT } from "./fixtures/replyChecks";
import { KNOWN_BUGS } from "./fixtures/knownBugs";
import { SEQUENCES } from "./fixtures/sequences";
import { DRAFT_KEY_ROWS, FIRST_PLACE, MERGE_ROWS, SESSION_ROWS } from "./fixtures/sessionRules";
import { CLEAR_FAILED, NO_REPLY_KEPT } from "./lines";
import type { AskAnswer } from "./wire";

const settle = async () => {
  for (let i = 0; i < 10; i++) await Promise.resolve();
};

function askFor(session: AskSession, extra: Partial<BookAsk> = {}): BookAsk {
  return { session, isCurrent: () => true, bookId: session.bookId, bookmark: session.bookmark, hosted: true, ...extra };
}

describe("session identity", () => {
  test.each(SESSION_ROWS)("$name", async ({ next, newSession }) => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ hang: true }] });
    const holder = { current: null as AskSession | null };
    const first = retainSession(holder, FIRST_PLACE, fake.ports);
    void sendQuestion(fake.ports, askFor(first, { prepareReadContext: fake.prepareReadContext }), "In flight?");
    await settle();
    const after = retainSession(holder, next, fake.ports);
    expect(after === first).toBe(!newSession);
    expect(after.bookmark).toBe(next.bookmark);
    // A new session stops the reply in flight, so the server does not store it.
    expect(fake.aborted).toEqual(newSession ? ["In flight?"] : []);
  });

  test.each(DRAFT_KEY_ROWS)("draft key for $owner $bookId $pass", ({ owner, bookId, pass, key }) => {
    expect(draftKey(bookId, owner, pass)).toBe(key);
  });

  test("the draft is the only thing kept, and only for the reader signed in", () => {
    const fake = recordingBookPorts({});
    fake.store.setItem("litlet.pip.conversation:local:b:0", JSON.stringify({ question: "Old draft", exchanges: [1] }));
    fake.store.setItem("litlet.pip.conversation:local:c:1", JSON.stringify({ exchanges: [1] }));
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    // Earlier copies of whole conversations are dropped, any draft kept.
    expect(Object.fromEntries(fake.store.data)).toEqual({ "litlet.pip.conversation:local:b:0": JSON.stringify({ question: "Old draft" }) });
    expect(session.getSnapshot().question).toBe("Old draft");
    session.update({ question: "" });
    expect(fake.store.data.size).toBe(0);
    session.update({ question: "Typed" });
    expect(fake.store.data.get("litlet.pip.conversation:local:b:0")).toBe(JSON.stringify({ question: "Typed" }));
    fake.setOwner("someone-else");
    session.update({ question: "Not theirs" });
    expect(fake.store.data.get("litlet.pip.conversation:local:b:0")).toBe(JSON.stringify({ question: "Typed" }));
  });

  test("a host without the legacy cleanup: the draft is read, nothing else is touched", () => {
    const fake = recordingBookPorts({}, { recordStore: true });
    fake.store.setItem("litlet.pip.conversation:local:c:1", JSON.stringify({ exchanges: [1] }));
    fake.calls.length = 0;
    const { dropLegacyConversations: _, ...mobile } = fake.ports;
    createAskSession(mobile, "b", 2, "local", "0");
    expect(fake.trace()).toEqual(['store.getItem("litlet.pip.conversation:local:b:0")']);
    expect(fake.store.data.size).toBe(1);
  });

  test("storage that throws: the session still works", () => {
    const fake = recordingBookPorts({});
    const fail = () => { throw new Error("x"); };
    const store = { getItem: fail, setItem: fail, removeItem: fail };
    const broken = { ...fake.ports, store, dropLegacyConversations: () => dropStoredConversations(store, fail) };
    const session = createAskSession(broken, "b", 2, "local", "0");
    session.update({ question: "Still typed" });
    expect(session.getSnapshot().question).toBe("Still typed");
  });

  test("hide: everything off the screen, the reply in flight dropped, the next load ignored", async () => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ hang: true }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    session.update({ exchanges: [{ id: "x", question: "Q", answer: { as_of_chapter: 1, insufficient_evidence: false, claims: [], citations: [], cost: null }, at: 1, stored: true }], history: "ready" });
    void sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), "In flight?");
    await settle();
    const token = session.loadToken;
    session.hide();
    expect(fake.aborted).toEqual(["In flight?"]);
    expect(session.loadToken).toBe(token + 1);
    expect(session.getSnapshot()).toMatchObject({ exchanges: [], busy: false, pendingQuestion: null, streaming: "", error: "", history: "unknown" });
  });

  test("cancel: the request stops and the typed words go back in the box", async () => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ hang: true }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    session.update({ question: "Typed question?" });
    void sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }));
    await settle();
    expect(session.getSnapshot()).toMatchObject({ busy: true, question: "", pendingQuestion: "Typed question?" });
    cancelReply(session);
    await settle();
    expect(fake.aborted).toEqual(["Typed question?"]);
    expect(session.getSnapshot()).toMatchObject({ busy: false, question: "Typed question?", error: "" });
  });
});

describe("merging the server's copy", () => {
  const toExchange = ({ id, question, reply, at, stored, arrived }: (typeof MERGE_ROWS)[number]["server"][number]): AskExchange => ({
    id, question, at, ...(stored ? { stored } : {}), ...(arrived !== undefined ? { arrived } : {}),
    answer: reply === null
      ? { as_of_chapter: 1, insufficient_evidence: true, claims: [], citations: [], cost: null }
      : { as_of_chapter: 1, insufficient_evidence: false, claims: [{ text: reply, citation_ids: [] }], citations: [], cost: null },
  });
  test.each(MERGE_ROWS)("$name", ({ server, shown, loadStarted, ids, arrived }) => {
    const merged = mergeWithServer(server.map(toExchange), shown.map(toExchange), loadStarted);
    expect(merged.map((exchange) => exchange.id)).toEqual(ids);
    expect(merged.filter((exchange) => exchange.arrived !== undefined).map((exchange) => exchange.id)).toEqual(arrived);
  });

  test("the server's turns become exchanges, clamped to the frontier's chapter", () => {
    let n = 0;
    const exchanges = storedExchanges([
      { role: "assistant", content: "Orphan.", atom: 5, created_at: "2024-01-01T00:00:00Z" },
      { role: "user", content: "Q1", atom: 3, created_at: "2024-01-01T00:01:00Z" },
      { role: "assistant", content: "A1", atom: 3 },
      { role: "user", content: "Q2", atom: 1.5 },
    ], 2, { uuid: () => `id${++n}` });
    expect(exchanges.map(({ id, question, at, stored, answer }) => ({ id, question, at, stored, asOf: answer.as_of_chapter, insufficient: answer.insufficient_evidence, message: answer.message, claims: answer.claims.map((claim) => claim.text) }))).toEqual([
      { id: "id1", question: "", at: Date.parse("2024-01-01T00:00:00Z"), stored: true, asOf: 2, insufficient: false, message: undefined, claims: ["Orphan."] },
      { id: "id2", question: "Q1", at: Date.parse("2024-01-01T00:01:00Z"), stored: true, asOf: 2, insufficient: false, message: undefined, claims: ["A1"] },
      { id: "id3", question: "Q2", at: 0, stored: true, asOf: 0, insufficient: true, message: NO_REPLY_KEPT, claims: [] },
    ]);
  });
});

describe("sending a question: the pre-question sequence and what is left", () => {
  test.each(SEQUENCES.map((row) => ({ ...row, label: row.knownBug ? `[${KNOWN_BUGS[row.knownBug].title}] ${row.name}` : row.name })))("$label", async ({ ask, send, script, trace, after }) => {
    const fake = recordingBookPorts(script, { closed: ask.closed });
    const session = createAskSession(fake.ports, "b", ask.bookmark, "local", "0");
    let offersShown: number | null = null;
    const bookAsk = askFor(session, {
      bookmark: ask.bookmark,
      hosted: ask.hosted,
      prepareReadContext: ask.barrier ? fake.prepareReadContext : undefined,
      onOffers: (_, offers) => { offersShown = offers?.length ?? 0; },
    });
    if ("typed" in send) {
      session.update({ question: send.typed });
      await sendQuestion(fake.ports, bookAsk);
    } else {
      await sendQuestion(fake.ports, bookAsk, send.shortcut);
    }
    expect(fake.trace()).toEqual(trace);
    const snapshot = session.getSnapshot();
    expect({
      error: snapshot.error,
      box: snapshot.question,
      exchanges: snapshot.exchanges.map((exchange) => ({ question: exchange.question, stored: !!exchange.stored })),
      streaming: snapshot.streaming,
      busy: snapshot.busy,
      kept: fake.kept.get({ book: "b" }),
      offersShown,
    }).toEqual(after);
    expect(session.request).toBeNull();
  });

  test("sentences stream into the bubble while the reply is on its way", async () => {
    const fake = recordingBookPorts({ prepare: POINT });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    const seen: string[] = [];
    session.subscribe(() => seen.push(session.getSnapshot().streaming));
    fake.ports.api.askBookStream = async (_id, _q, _b, _f, onSentence) => {
      onSentence("One.");
      onSentence("Two.");
      return { as_of_chapter: 2, insufficient_evidence: false, claims: [{ text: "One.", citation_ids: [] }, { text: "Two.", citation_ids: [] }], citations: [], cost: null, read_frontier: POINT };
    };
    await sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), "Go on");
    expect(seen).toContain("One.");
    expect(seen).toContain("One. Two.");
  });

  test("a page of an earlier volume is shown with the reply; one of another book in `passages` refuses it", async () => {
    const ref = (book_id: string, atom: number) => ({ id: `${atom}`, book_id, book_title: "T", atom, chapter_label: "Chapter 1", claim: "One.", kind: "direct" as const });
    const answer = { as_of_chapter: 2, insufficient_evidence: false, claims: [{ text: "One.", citation_ids: [] }], citations: [], cost: null, read_frontier: POINT };
    const shown = async (more: Partial<AskAnswer>) => {
      const fake = recordingBookPorts({ prepare: POINT, stream: [{ answer: { ...answer, ...more } }] });
      const session = createAskSession(fake.ports, "b", 2, "local", "0");
      await sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), "And before?");
      return session.getSnapshot().exchanges.map((exchange) => exchange.answer);
    };
    const [kept] = await shown({ passages: [ref("b", 2)], earlier_passages: [ref("a", 9)] });
    expect(kept.passages?.map((passage) => passage.book_id)).toEqual(["b", "a"]);
    expect(kept.earlier_passages).toBeUndefined();
    expect(await shown({ passages: [ref("a", 2)] })).toEqual([]);
  });

  test("a reply for a session no longer on screen is dropped", async () => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ answer: { as_of_chapter: 2, insufficient_evidence: false, claims: [], citations: [], cost: null, read_frontier: POINT } }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    let current = true;
    const prepare = async () => {
      current = false;
      return fake.prepareReadContext();
    };
    await sendQuestion(fake.ports, askFor(session, { isCurrent: () => current, prepareReadContext: prepare }), "Gone?");
    expect(fake.trace()).toEqual(["prepareReadContext()"]);
    expect(session.getSnapshot().exchanges).toEqual([]);
  });

  test("busy: a second question waits", async () => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ hang: true }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    void sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), "First?");
    await settle();
    await sendQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), "Second?");
    expect(fake.trace().filter((line) => line.startsWith("api."))).toHaveLength(1);
  });

  test("the kept question is sent once the reader is on the plan, as a shortcut", async () => {
    const fake = recordingBookPorts({ prepare: POINT, stream: [{ answer: { as_of_chapter: 2, insufficient_evidence: false, claims: [], citations: [], cost: null, read_frontier: POINT } as AskAnswer }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    fake.kept.keep({ book: "b" }, "Kept for later?");
    sendKeptQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), false);
    expect(fake.kept.get({ book: "b" })).toBe("Kept for later?");
    sendKeptQuestion(fake.ports, askFor(session, { prepareReadContext: fake.prepareReadContext }), true);
    expect(fake.kept.get({ book: "b" })).toBeNull();
    await settle();
    expect(fake.trace()).toEqual(["prepareReadContext()", `api.askBookStream("b", "Kept for later?", 2, ${JSON.stringify(POINT)})`]);
  });
});

describe("loading and clearing the server's copy", () => {
  const turns = [
    { role: "user" as const, content: "Q", atom: 2, created_at: "2024-01-01T00:00:00Z" },
    { role: "assistant" as const, content: "A.", atom: 2, created_at: "2024-01-01T00:00:01Z" },
  ];

  test("loaded: the server's exchanges", async () => {
    const fake = recordingBookPorts({ conversation: [{ read_frontier: POINT, turns }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    expect(await loadHistory(fake.ports, askFor(session))).toBe(true);
    expect(session.getSnapshot().history).toBe("ready");
    expect(session.getSnapshot().exchanges.map((exchange) => exchange.question)).toEqual(["Q"]);
  });

  test.each([
    { name: "unreachable: none of the stored exchanges shown", error: { other: "Failed to fetch" }, loaded: false, history: "failed" },
    { name: "404 (no conversation kept here): an empty one", error: { api: { status: 404, message: "Not Found" } }, loaded: true, history: "ready" },
    { name: "the plan: the invitation instead, nothing changes", error: { api: { status: 402, message: "plan", code: "mothli_plan" } }, loaded: false, history: "unknown" },
  ] as const)("$name", async ({ error, loaded, history }) => {
    const fake = recordingBookPorts({ conversation: [{ error }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    session.update({ exchanges: [
      { id: "stored", question: "S", at: 1, stored: true, answer: { as_of_chapter: 1, insufficient_evidence: false, claims: [], citations: [], cost: null } },
      { id: "here", question: "H", at: 2, answer: { as_of_chapter: 1, insufficient_evidence: false, claims: [], citations: [], cost: null } },
    ] });
    expect(await loadHistory(fake.ports, askFor(session))).toBe(loaded);
    expect(session.getSnapshot().history).toBe(history);
    expect(session.getSnapshot().exchanges.map((exchange) => exchange.id)).toEqual(history === "unknown" ? ["stored", "here"] : ["here"]);
  });

  test("closed to the reader: nothing is asked for", async () => {
    const fake = recordingBookPorts({}, { closed: true });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    expect(await loadHistory(fake.ports, askFor(session))).toBe(false);
    expect(fake.trace()).toEqual([]);
  });

  test("a late answer to an earlier load is ignored", async () => {
    const fake = recordingBookPorts({ conversation: [{ read_frontier: POINT, turns }, { turns: [] }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    const first = loadHistory(fake.ports, askFor(session));
    const second = loadHistory(fake.ports, askFor(session));
    expect(await first).toBe(false);
    expect(await second).toBe(true);
    expect(session.getSnapshot().exchanges).toEqual([]);
  });

  test.each([
    { name: "cleared", clear: { ok: true } as const, left: [], error: "" },
    { name: "the clear did not get through", clear: { error: { api: { status: 500, message: "no" } } } as const, left: turns, error: CLEAR_FAILED },
  ])("clear: $name", async ({ clear, left, error }) => {
    const fake = recordingBookPorts({ clear: [clear], conversation: [{ read_frontier: POINT, turns: left }] });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    session.update({ question: "Draft", error: "Old line" });
    const done = clearConversation(fake.ports, askFor(session));
    // Emptied at once, before the server answers.
    expect(session.getSnapshot()).toMatchObject({ question: "", exchanges: [], error: "", history: "ready" });
    await done;
    expect(fake.trace()).toEqual(['api.clearConversation("b")', 'api.bookConversation("b")']);
    expect(session.getSnapshot().error).toBe(error);
  });

  test("clear: the clear and the reload both fail: no clear line, the conversation unreachable", async () => {
    const fake = recordingBookPorts({
      clear: [{ error: { api: { status: 500, message: "no" } } }],
      conversation: [{ error: { other: "Failed to fetch" } }],
    });
    const session = createAskSession(fake.ports, "b", 2, "local", "0");
    await clearConversation(fake.ports, askFor(session));
    expect(fake.trace()).toEqual(['api.clearConversation("b")', 'api.bookConversation("b")']);
    expect(session.getSnapshot()).toMatchObject({ error: "", history: "failed" });
  });
});
