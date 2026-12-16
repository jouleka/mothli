// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { describe, expect, test } from "vitest";
import { HOME_ERROR_ROWS } from "./fixtures/errorLines";
import { recordingHomePorts } from "./fixtures/fakePorts";
import { type HomeSendView, sendHomeQuestion, takeHomeKeptQuestion } from "./homeChat";
import { NOTHING_SHOWN } from "./lines";
import type { AbortControllerLike } from "./ports";
import type { AskAnswer } from "./wire";

function recordingView() {
  const steps: unknown[] = [];
  const view: HomeSendView = {
    keptInstead: (fromBox) => steps.push(["keptInstead", fromBox]),
    started: (question, fromBox) => steps.push(["started", question, fromBox]),
    sentence: (text) => steps.push(["sentence", text]),
    answered: (reply) => steps.push(["answered", reply]),
    failed: (outcome, question) => steps.push(["failed", outcome, question]),
    settled: () => steps.push(["settled"]),
  };
  return { steps, view };
}

const reply = (texts: string[], extra: Partial<AskAnswer> = {}): AskAnswer => ({
  as_of_chapter: 0, insufficient_evidence: false, claims: texts.map((text) => ({ text, citation_ids: [] })), citations: [], cost: null, ...extra,
});

describe("home chat send", () => {
  test("a reply: started, each sentence, the exchange with what was not yet said, settled", async () => {
    const fake = recordingHomePorts([{
      sentences: ["You left off in chapter 3."],
      answer: reply(["You left off in chapter 3.", "Then Emma."], {
        offers: [1, 2, 3, 4].map((n) => ({ book_id: `b${n}`, title: "T", atoms: [n], chapters: `chapter ${n}` })),
        suggested: [{ classic_id: "c1", title: "Persuasion", author: "Austen" }],
      }),
    }]);
    const request = { current: null as AbortControllerLike | null };
    const { steps, view } = recordingView();
    await sendHomeQuestion(fake.ports, { busy: false, closed: false, request }, "Where did I leave off?", true, view);
    expect(fake.calls).toEqual([{ port: "api.askHome", args: ["Where did I leave off?"] }]);
    expect(steps).toEqual([
      ["started", "Where did I leave off?", true],
      ["sentence", "You left off in chapter 3."],
      ["answered", {
        turns: [{ role: "user", content: "Where did I leave off?" }, { role: "assistant", content: "You left off in chapter 3. Then Emma." }],
        unsaid: ["Then Emma."],
        offers: [1, 2, 3].map((n) => ({ book_id: `b${n}`, title: "T", atoms: [n], chapters: `chapter ${n}` })),
        suggested: [{ classic_id: "c1", title: "Persuasion", author: "Austen" }],
      }],
      ["settled"],
    ]);
    expect(request.current).toBeNull();
  });

  test("nothing shown: the fixed line, said", async () => {
    const fake = recordingHomePorts([{ answer: reply([], { insufficient_evidence: true }) }]);
    const { steps, view } = recordingView();
    await sendHomeQuestion(fake.ports, { busy: false, closed: false, request: { current: null } }, "Who dies?", false, view);
    expect(steps[1]).toEqual(["answered", {
      turns: [{ role: "user", content: "Who dies?" }, { role: "assistant", content: NOTHING_SHOWN }],
      unsaid: [NOTHING_SHOWN], offers: null, suggested: null,
    }]);
  });

  test.each(HOME_ERROR_ROWS)("failure: $name", async ({ error, outcome }) => {
    const fake = recordingHomePorts([{ error }]);
    const { steps, view } = recordingView();
    await sendHomeQuestion(fake.ports, { busy: false, closed: false, request: { current: null } }, "What next?", true, view);
    expect(steps).toEqual([["started", "What next?", true], ["failed", outcome, "What next?"], ["settled"]]);
    expect(fake.kept.get("home")).toBe("plan" in outcome ? "What next?" : null);
  });

  test("closed to the reader: kept, nothing asked", async () => {
    const fake = recordingHomePorts([]);
    const { steps, view } = recordingView();
    await sendHomeQuestion(fake.ports, { busy: false, closed: true, request: { current: null } }, "Kept?", true, view);
    expect(fake.calls).toEqual([]);
    expect(steps).toEqual([["keptInstead", true]]);
    expect(fake.kept.get("home")).toBe("Kept?");
  });

  test("too short, or busy: nothing happens", async () => {
    const fake = recordingHomePorts([]);
    const { steps, view } = recordingView();
    await sendHomeQuestion(fake.ports, { busy: false, closed: false, request: { current: null } }, "x", true, view);
    await sendHomeQuestion(fake.ports, { busy: true, closed: false, request: { current: null } }, "Fine?", true, view);
    expect(fake.calls).toEqual([]);
    expect(steps).toEqual([]);
  });

  test("the kept question waits for the plan, the conversation and an idle panel, then is taken once", () => {
    const fake = recordingHomePorts([]);
    fake.kept.keep("home", "Kept for later?");
    const ready = { paying: true, closed: false, loaded: 1, conversationShown: true, busy: false };
    for (const waiting of [{ paying: false }, { closed: true }, { loaded: 0 }, { conversationShown: false }, { busy: true }])
      expect(takeHomeKeptQuestion(fake.kept, { ...ready, ...waiting })).toBeNull();
    expect(takeHomeKeptQuestion(fake.kept, ready)).toBe("Kept for later?");
    expect(takeHomeKeptQuestion(fake.kept, ready)).toBeNull();
  });
});

test("an invalidated Home request ignores late sentences, answers and failures", async () => {
  for (const fails of [true, false]) {
    const { ports } = recordingHomePorts([]);
    const request = { current: null as AbortControllerLike | null };
    const { steps, view } = recordingView();
    ports.api.askHome = async (_, say) => {
      request.current!.abort();
      say("Late sentence");
      if (fails) throw new Error("aborted");
      return reply(["Late answer"]);
    };
    await sendHomeQuestion(ports, { busy: false, closed: false, request }, "Where?", true, view);
    expect(steps).toEqual([["started", "Where?", true], ["settled"]]);
    expect(request.current).toBeNull();
  }
});
