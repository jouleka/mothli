// @vitest-environment node
/** Steady traffic over a transport that loses nothing (the reader-view device run's B1: 1,000
 * continuous turns). Nothing is lost, so nothing should be sent twice: on Android the page sent
 * about 2,150 messages again in 1,000 turns, because it re-sent everything native had not yet
 * acknowledged every 500 ms while native acknowledges every 250 ms, and the client dropped each one
 * as a duplicate. Fake timers; latencies fixed. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import type { Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(randomBytes(n));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

/** A page that answers a turn as the host page does: the turn's relocation, then the ack, after the
 * page animation. */
const handler = (page: () => PageChannel, turnMs: number): CommandHandler => (type, _payload, reply) => {
  if (type === "turn") {
    setTimeout(() => {
      page().event("relocate", { cfi: "epubcfi(/6/4!/4/2/1:0)", section: 1, geometry: null, blank: false, admitted: null });
      reply.ok({});
    }, turnMs);
    return;
  }
  reply.ok({});
};

async function steadyTurns({ turns, latencyMs, turnMs }: { turns: number; latencyMs: number; turnMs: number }) {
  let client!: ReaderHostClient;
  let page!: PageChannel;
  let pageToNative = 0;
  page = new PageChannel({
    post: (json) => { pageToNative += 1; setTimeout(() => client.receive(json), latencyMs); },
    randomBytes: random, stringify: JSON.stringify, commit: "t", features: FEATURES,
  });
  client = new ReaderHostClient({
    transport: { send: (json) => setTimeout(() => page.deliver(json), latencyMs) },
    init: { platform: "android", reducedMotion: false, mode: "reader" }, randomBytes: random,
  });
  page.start(handler(() => page, turnMs));
  await vi.advanceTimersByTimeAsync(100);
  for (let i = 0; i < turns; i += 1) {
    const turn = client.command("turn", { direction: "next" });
    let done = false;
    turn.then(() => { done = true; }, () => { done = true; });
    while (!done) await vi.advanceTimersByTimeAsync(1);
  }
  await vi.advanceTimersByTimeAsync(3000);
  return { state: client.state, duplicates: client.stats.duplicates, pageToNative, processed: client.stats.processed };
}

test("1,000 continuous turns, nothing lost: the page sends nothing twice", async () => {
  const outcome = await steadyTurns({ turns: 1000, latencyMs: 4, turnMs: 30 });
  console.info(`steady 1,000 turns: ${outcome.duplicates} duplicates dropped by the client; `
    + `${outcome.pageToNative} page messages posted for ${outcome.processed} processed`);
  expect(outcome.state).toBe("live");
  expect(outcome.duplicates).toBe(0);
}, 60_000);
