// @vitest-environment node
/** An unrepaired gap this early: the reader-view device run's first Android B1 broke after 4 s with
 * "gap at seq 14 not repaired in 2000 ms", with Metro disrupted and the iOS run going in parallel.
 * Two ways to that error that are not the page failing to repair:
 * - the client's JavaScript thread stalls: the deadline was wall-clock time from when the gap was
 *   seen, so a stall longer than it broke the instance before any replay had been asked for;
 * - a message lost each way at once: the page holds native's `replay` behind the lost command
 *   (`cseq` order), the client holds the page's `resend` behind the lost message (`seq` order), and
 *   only the page's tail resend, a second later, untangles them. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import type { Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(randomBytes(n));

beforeEach(() => vi.useFakeTimers({ now: new Date("2026-12-01T09:00:00Z") }));
afterEach(() => vi.useRealTimers());

const handler: CommandHandler = (_type, _payload, reply) => reply.ok({});

/** A client and page over a 2 ms transport that loses the messages `lose` picks. */
async function pair(lose: { toNative?: (json: string) => boolean; toPage?: (json: string) => boolean } = {}) {
  let client!: ReaderHostClient;
  const seen: { type: string; at: number }[] = [];
  const page = new PageChannel({
    post: (json) => { if (!lose.toNative?.(json)) setTimeout(() => client.receive(json), 2); },
    randomBytes: random, stringify: JSON.stringify, commit: "t", features: FEATURES,
  });
  const breaks: string[] = [];
  client = new ReaderHostClient({
    transport: { send: (json) => { if (!lose.toPage?.(json)) setTimeout(() => page.deliver(json), 2); } },
    init: { platform: "android", reducedMotion: false, mode: "reader" }, randomBytes: random,
    onEvent: (type) => seen.push({ type, at: Date.now() }),
    onBroken: (why) => breaks.push(why),
  });
  page.start(handler);
  await vi.advanceTimersByTimeAsync(600); // hello, init, and their acknowledgements
  return { client, page, seen, breaks };
}

test("a stalled thread is not a gap the page failed to repair: replay is asked for, and the gap closes", async () => {
  let dropNext = false;
  const { client, page, breaks } = await pair({ toNative: (json) => {
    if (dropNext && json.includes('"log"')) { dropNext = false; return true; }
    return false;
  } });
  dropNext = true;
  page.event("log", { level: "info", message: "lost on the way" });
  page.event("log", { level: "info", message: "after it: the gap shows" });
  await vi.advanceTimersByTimeAsync(10);
  expect(client.stats.replays).toBe(0);
  // The client's thread stalls for 2.5 s: its gap timer (due in 300 ms) fires 2.2 s late.
  vi.setSystemTime(Date.now() + 2500);
  await vi.advanceTimersByTimeAsync(400);
  expect(breaks).toEqual([]);
  expect(client.stats.replays).toBeGreaterThan(0);
  await vi.advanceTimersByTimeAsync(400);
  expect(client.state).toBe("live");
  expect(client.processedThrough).toBe(page.seq);
});

test("a gap the page truly cannot fill still breaks, 2 s after the first replay request", async () => {
  const { client, page, breaks } = await pair({ toNative: (json) => json.includes('"never arrives"') });
  page.event("log", { level: "info", message: "never arrives" });
  page.event("log", { level: "info", message: "after it" });
  await vi.advanceTimersByTimeAsync(299);
  expect(breaks).toEqual([]);
  await vi.advanceTimersByTimeAsync(2400);
  expect(breaks).toEqual([expect.stringMatching(/^gap at seq \d+ not repaired in 2000 ms/)]);
  expect(client.state).toBe("broken");
});

test("one message lost each way at once: the replay is not held behind the lost command", async () => {
  let losingCommand = false;
  let losingEvent = false;
  const { client, page, seen } = await pair({
    toPage: (json) => { if (losingCommand && json.includes('"ping"')) { losingCommand = false; return true; } return false; },
    toNative: (json) => { if (losingEvent && json.includes('"lost event"')) { losingEvent = false; return true; } return false; },
  });
  losingCommand = true;
  losingEvent = true;
  const ping = client.request("ping", {});
  ping.catch(() => {});
  page.event("log", { level: "info", message: "lost event" });
  const start = Date.now();
  page.event("log", { level: "info", message: "after the lost event" });
  for (let t = 0; t < 3000 && client.processedThrough < page.seq - 1; t += 10) await vi.advanceTimersByTimeAsync(10);
  const repairedIn = Date.now() - start;
  // Before: about 1 s (only the page's tail resend, at tailResendMs, untangled it). Now: the page
  // applies native's replay on arrival, so the gap closes at the client's first replay (300 ms).
  expect(repairedIn).toBeLessThan(700);
  await vi.advanceTimersByTimeAsync(1000);
  await expect(ping).resolves.toBeTruthy();
  expect(client.state).toBe("live");
  expect(seen.filter((event) => event.type === "log")).toHaveLength(2);
});
