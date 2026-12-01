// @vitest-environment node
/** A page message over `LIMITS.pageMessageChars` (review of the reader-view module, S4). Native
 * drops such a message silently. The page used to number it, keep it for replay, and send it again
 * on replay, where it was dropped again: the client broke with "gap at seq N not repaired" and no
 * cause. Now the page sends a short message under the same seq saying what was too long, and the
 * client is told by native when it refuses one. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import { ERROR_CODES, LIMITS, type Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(randomBytes(n));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

/** Over a transport that drops what native drops: anything longer than the limit. */
async function pair(handler: CommandHandler = (_t, _p, reply) => reply.ok({})) {
  let client!: ReaderHostClient;
  const events: { type: string; payload: any; seq: number }[] = [];
  const breaks: string[] = [];
  let droppedByNative = 0;
  const page = new PageChannel({
    post: (json) => {
      if (json.length > LIMITS.pageMessageChars) { droppedByNative += 1; return; }
      setTimeout(() => client.receive(json), 2);
    },
    randomBytes: random, stringify: JSON.stringify, commit: "t", features: FEATURES,
  });
  client = new ReaderHostClient({
    transport: { send: (json) => setTimeout(() => page.deliver(json), 2) },
    init: { platform: "ios", reducedMotion: false, mode: "reader" }, randomBytes: random,
    onEvent: (type, payload, seq) => events.push({ type, payload, seq }),
    onBroken: (why) => breaks.push(why),
  });
  page.start(handler);
  await vi.advanceTimersByTimeAsync(600);
  return { client, page, events, breaks, dropped: () => droppedByNative };
}

/** A contents table of `n` entries shaped like a real EPUB's (one per chapter or verse). */
const tocOf = (n: number) => Array.from({ length: n }, (_, i) => ({
  id: `toc-${i}`, href: `OEBPS/Text/part${String(Math.floor(i / 50)).padStart(3, "0")}.xhtml#v${i}`, atom: Math.min(i, 19_999), children: [],
}));

test("an event over the limit arrives as a named error under its own seq: no gap, the reader goes on", async () => {
  const { client, page, events, breaks, dropped } = await pair();
  page.event("opened", { sections: 4000, sectionAtom: Array.from({ length: 4000 }, (_, i) => i), toc: tocOf(4000) });
  page.event("log", { level: "info", message: "the next message" });
  await vi.advanceTimersByTimeAsync(3000);
  expect(dropped()).toBe(0);
  expect(page.oversized).toBe(1);
  const error = events.find((event) => event.type === "error");
  expect(error?.payload).toEqual({ scope: "bridge", fatal: true, message: expect.stringMatching(/^the opened event is \d+ characters, over the page message limit of 262144, and was not sent$/) });
  expect(events.at(-1)?.payload.message).toBe("the next message");
  expect(breaks).toEqual([]);
  expect(client.state).toBe("live");
  expect(client.processedThrough).toBe(page.seq);
});

test("a contents table of about 3,000 entries (87 characters each) is already too long for one opened message", async () => {
  const size = (n: number) => JSON.stringify({ sections: n, sectionAtom: Array.from({ length: n }, (_, i) => i), toc: tocOf(n) }).length;
  expect(size(2900)).toBeLessThan(LIMITS.pageMessageChars);
  expect(size(3100)).toBeGreaterThan(LIMITS.pageMessageChars);
});

test("a reply over the limit fails its command with MessageTooLarge, and the reader goes on", async () => {
  const { client, breaks } = await pair((type, _payload, reply) => {
    if (type === "search") reply.ok({ generation: 1, count: 1, pad: "x".repeat(LIMITS.pageMessageChars) });
    else reply.ok({});
  });
  const search = client.request("search", { query: "Margaret", generation: 1, completed: 0, toc: [] });
  const outcome = search.then(() => "answered", (error: Error & { code?: string }) => `${error.code}: ${error.message}`);
  await vi.advanceTimersByTimeAsync(1000);
  expect(await outcome).toMatch(/^MessageTooLarge: the reply to n\d+ is \d+ characters, over the page message limit/);
  expect(ERROR_CODES.tooLarge).toBe("MessageTooLarge");
  const ping = client.request("ping", {});
  await vi.advanceTimersByTimeAsync(100);
  await expect(ping).resolves.toBeTruthy();
  expect(breaks).toEqual([]);
});

test("native's refusals are recorded; none breaks the instance, and only main-frame ones count toward the limit (review F1)", async () => {
  const { client, breaks } = await pair();
  const rejected = client.stats.rejected;
  client.nativeRefused({ reason: "notMainFrame", chars: 10 });
  client.nativeRefused({ reason: "notMainFrame", chars: 10 });
  client.nativeRefused({ reason: "notString", chars: 0 });
  client.nativeRefused({ reason: "tooLong", chars: 300_000 });
  expect(client.stats.refused).toEqual({ notMainFrame: 2, notString: 1, tooLong: 1 });
  expect(client.stats.rejected - rejected).toBe(2);
  expect(client.state).toBe("live");
  expect(breaks).toEqual([]);
  // Any number of posts through a frame's own handler never break the reader.
  for (let i = 0; i < 100; i += 1) client.nativeRefused({ reason: "notMainFrame", chars: 1 });
  expect(client.state).toBe("live");
});
