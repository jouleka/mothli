/** Recording fakes of the core's ports, for the core's own tests and a mobile suite's. Every call
 * that leaves the core is written to `calls`, in order, so a test asserts the exact sequence.
 * No DOM, no timers, no test framework: plain TypeScript. */
import { ReplyRejected } from "../checks";
import { createCompanionErrors } from "../errors";
import { createKeptQuestions } from "../keptQuestion";
import { type BookChatPorts, dropStoredConversations } from "../bookChat";
import type { HomeChatPorts } from "../homeChat";
import type { ApiFailure, KeyValueStore, PrepareReadContext } from "../ports";
import { createStandingStore } from "../standing";
import type { AskAnswer, BookTurn, ReadFrontier } from "../wire";
import type { ErrorFixture } from "./errorLines";

/** A server failure, as the web's `ApiError` carries it. */
export class FakeApiFailure extends Error {
  constructor(message: string, readonly status: number, readonly code: string | null = null) {
    super(message);
  }
}
export const isFakeApiFailure = (reason: unknown): reason is ApiFailure => reason instanceof FakeApiFailure;
export function errorOf(fixture: ErrorFixture): Error {
  return "api" in fixture
    ? new FakeApiFailure(fixture.api.message, fixture.api.status, fixture.api.code ?? null)
    : "rejected" in fixture
      ? new ReplyRejected(fixture.rejected)
      : new TypeError(fixture.other);
}

export type Call = { port: string; args: unknown[] };

/** An in-memory store. `failing` makes every call throw, as a blocked `localStorage` does. */
export function memoryStore(calls: Call[] | null = null, failing = false): KeyValueStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  const note = (port: string, args: unknown[]) => {
    calls?.push({ port, args });
    if (failing) throw new Error("storage unavailable");
  };
  return {
    data,
    getItem: (key) => (note("store.getItem", [key]), data.get(key) ?? null),
    setItem: (key, value) => (note("store.setItem", [key, value]), void data.set(key, value)),
    removeItem: (key) => (note("store.removeItem", [key]), void data.delete(key)),
  };
}

/** What a scripted reply does: answer (sentences first), fail, or never finish. */
export type ScriptedReply =
  | { sentences?: string[]; answer: AskAnswer | null }
  | { error: ErrorFixture }
  | { hang: true };

export type BookScript = {
  prepare?: ReadFrontier | null | { error: ErrorFixture };
  stream?: ScriptedReply[];
  conversation?: ({ read_frontier?: ReadFrontier; turns: BookTurn[] } | { error: ErrorFixture })[];
  clear?: ({ ok: true } | { error: ErrorFixture })[];
};

/** Book chat ports whose every outside call is recorded in `calls`. Store calls are left out of
 * `calls` unless `recordStore` (the draft is read and written often). */
export function recordingBookPorts(script: BookScript, options: { owner?: string; closed?: boolean; recordStore?: boolean } = {}) {
  const calls: Call[] = [];
  const record = (port: string, ...args: unknown[]) => calls.push({ port, args });
  const store = memoryStore(options.recordStore ? calls : null);
  let now = 1_000_000;
  let ids = 0;
  let owner = options.owner ?? "local";
  const standing = createStandingStore();
  if (options.closed) standing.set({ state: "new" });
  const kept = createKeptQuestions({ store, owner: () => owner });
  const aborted: string[] = [];
  const streams = [...(script.stream ?? [])];
  const conversations = [...(script.conversation ?? [])];
  const clears = [...(script.clear ?? [])];
  const prepareReadContext: PrepareReadContext = async () => {
    record("prepareReadContext");
    const prepared = script.prepare === undefined ? null : script.prepare;
    if (prepared && "error" in prepared) throw errorOf(prepared.error);
    return prepared;
  };
  const ports: BookChatPorts = {
    api: {
      askBookStream: async (id, question, bookmark, readFrontier, onSentence, signal) => {
        record("api.askBookStream", id, question, bookmark, readFrontier);
        const next = streams.shift() ?? { answer: null };
        if ("hang" in next)
          return new Promise((_, reject) => signal?.addEventListener("abort", () => {
            aborted.push(question);
            reject(new FakeApiFailure("The reply was stopped.", 499, "ask_stopped"));
          }));
        if ("error" in next) throw errorOf(next.error);
        for (const sentence of next.sentences ?? []) onSentence(sentence);
        return next.answer;
      },
      askBook: async (id, question, bookmark, history, readFrontier) => {
        record("api.askBook", id, question, bookmark, history ?? null, readFrontier ?? null);
        const next = streams.shift() ?? { answer: null };
        if ("error" in next) throw errorOf(next.error);
        if ("hang" in next || !next.answer) throw new Error("no scripted reply");
        return next.answer;
      },
      selectionAction: async (id, value) => {
        record("api.selectionAction", id, value);
        throw new Error("not scripted");
      },
      bookConversation: async (id) => {
        record("api.bookConversation", id);
        const next = conversations.shift() ?? { turns: [] };
        if ("error" in next) throw errorOf(next.error);
        return next;
      },
      clearConversation: async (id) => {
        record("api.clearConversation", id);
        const next = clears.shift() ?? { ok: true };
        if ("error" in next) throw errorOf(next.error);
      },
    },
    store,
    clock: { now: () => now },
    ids: { uuid: () => `id-${++ids}` },
    owner: () => owner,
    closed: standing.closed,
    kept,
    errors: createCompanionErrors(isFakeApiFailure),
    // As the web does (a host that never kept whole conversations leaves this out).
    dropLegacyConversations: () => dropStoredConversations(store, () => [...store.data.keys()]),
  };
  return {
    ports, calls, store, standing, kept, aborted, prepareReadContext,
    advance: (ms: number) => { now += ms; },
    setOwner: (next: string) => { owner = next; },
    /** The outside calls only, as `port(args…)` lines. */
    trace: () => calls.map(({ port, args }) => `${port}(${args.map((arg) => JSON.stringify(arg)).join(", ")})`),
  };
}

/** Home chat ports with a scripted `askHome`. */
export function recordingHomePorts(replies: ScriptedReply[], options: { closed?: boolean } = {}) {
  const calls: Call[] = [];
  const store = memoryStore();
  const kept = createKeptQuestions({ store, owner: () => "local" });
  const queue = [...replies];
  const ports: HomeChatPorts = {
    api: {
      askHome: async (question, onSentence) => {
        calls.push({ port: "api.askHome", args: [question] });
        const next = queue.shift() ?? { answer: null };
        if ("error" in next) throw errorOf(next.error);
        if ("hang" in next || !next.answer) throw new Error("no scripted reply");
        for (const sentence of next.sentences ?? []) onSentence(sentence);
        return next.answer;
      },
    },
    kept,
    errors: createCompanionErrors(isFakeApiFailure),
  };
  return { ports, calls, kept, closed: !!options.closed };
}
