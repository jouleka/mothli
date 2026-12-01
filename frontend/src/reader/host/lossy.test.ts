// @vitest-environment node
/** Review S1 and S2 (reader-host-review.md): a transport that loses, duplicates and reorders
 * messages both ways, 200 fixed seeds, and pages that reload without native being told. The review
 * found 102 of 200 seeded runs wedged for good by one lost native-to-page command, with the client
 * still "live". Here nothing may wedge: a lost command is sent again (the page asks for it, or its
 * deadline does), and a page that cannot be repaired breaks the instance so the host remounts it,
 * as the app does, and goes on. Fake timers; the seeds are fixed, so every run is the same. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import type { Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(randomBytes(n));

/** mulberry32: a small seeded generator, so a failing seed can be replayed. */
function seeded(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A page that answers like the host page: turns after a moment, everything else at once. */
const handler = (page: () => PageChannel): CommandHandler => (type, _payload, reply) => {
  if (type === "turn") {
    setTimeout(() => {
      page().event("relocate", { cfi: "epubcfi(/6/4!/4/2/1:0)", section: 1, geometry: null, blank: false, admitted: null });
      reply.ok({});
    }, 2);
    return;
  }
  if (type === "anchors") return reply.okNow({ anchor: null, relocationSeq: null });
  reply.ok({});
};

type Faults = { loss: number; duplicate: number; maxDelay: number };
type Outcome = { wedged: boolean; ok: number; failed: number; breaks: number; reboots: number; resent: number; mounts: number };

async function run(seed: number, faults: Faults, { reloadsUnannounced = 0 } = {}): Promise<Outcome> {
  const rnd = seeded(seed);
  let faulty = true;
  let page!: PageChannel;
  let mounts = 0;
  let breaks = 0;
  /** Deliver with the faults: lost, duplicated, delayed (so reordered). */
  const carry = (deliver: (json: string) => void) => (json: string) => {
    if (faulty && rnd() < faults.loss) return;
    const copies = faulty && rnd() < faults.duplicate ? 2 : 1;
    for (let i = 0; i < copies; i += 1) setTimeout(() => deliver(json), faulty ? Math.floor(rnd() * faults.maxDelay) : 0);
  };
  let client!: ReaderHostClient;
  const mount = () => {
    mounts += 1;
    const self = { alive: true };
    const current = new PageChannel({
      post: carry((json) => { if (self.alive) client.receive(json); }),
      randomBytes: random, stringify: JSON.stringify, commit: "test", features: FEATURES,
    });
    page = current;
    current.start(handler(() => current));
    return self;
  };
  let live = { alive: true };
  client = new ReaderHostClient({
    transport: { send: carry((json) => { if (live.alive) page.deliver(json); }) },
    init: { platform: "android", reducedMotion: false, mode: "reader" },
    randomBytes: random,
    // What the app does when the instance breaks: remount the page (and restore the book).
    onBroken: () => { breaks += 1; setTimeout(() => { live.alive = false; live = mount(); }, 20); },
  });
  live = mount();
  await vi.advanceTimersByTimeAsync(200);
  let ok = 0;
  let failed = 0;
  const settle = async <T>(promise: Promise<T>) => {
    let done = false;
    promise.then(() => { done = true; }, () => { done = true; });
    for (let t = 0; t < 60_000 && !done; t += 10) await vi.advanceTimersByTimeAsync(10);
  };
  for (let i = 0; i < 60; i += 1) {
    if (reloadsUnannounced && i > 0 && i % Math.floor(60 / (reloadsUnannounced + 1)) === 0) {
      // The page reloads; native is not told (no pageGone): the old document is gone.
      live.alive = false;
      live = mount();
    }
    const pick = rnd();
    const command: Promise<unknown> = pick < 0.5 ? client.command("turn", { direction: "next" })
      : pick < 0.85 ? client.request("anchors", { edge: "end" })
        : (client.notify("speechEvent", { utterance: "u1", event: "boundary", charIndex: 1 }), Promise.resolve());
    let succeeded = false;
    command.then(() => { succeeded = true; }, () => {});
    await settle(command);
    if (succeeded) ok += 1;
    else failed += 1;
    await vi.advanceTimersByTimeAsync(Math.floor(rnd() * 30));
  }
  // The faults stop; a reader that is not wedged answers again within a minute.
  faulty = false;
  let answered = false;
  for (let attempt = 0; attempt < 6 && !answered; attempt += 1) {
    const ping = client.request("ping", {}, 1000);
    ping.then(() => { answered = true; }, () => {});
    await settle(ping);
    await vi.advanceTimersByTimeAsync(2000);
  }
  return { wedged: !answered, ok, failed, breaks, reboots: client.stats.reboots, resent: client.stats.resent, mounts };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const total = (outcomes: Outcome[], key: keyof Outcome) => outcomes.reduce((sum, o) => sum + Number(o[key]), 0);

describe("a lossy transport, 200 fixed seeds (review S1)", () => {
  test("2% lost, 2% duplicated, reordered within 30 ms, both ways: no run wedges", async () => {
    const outcomes: Outcome[] = [];
    for (let seed = 1; seed <= 200; seed += 1) outcomes.push(await run(seed, { loss: 0.02, duplicate: 0.02, maxDelay: 30 }));
    const wedged = outcomes.filter((o) => o.wedged).length;
    // Recorded for the report: how the losses were repaired.
    console.info(`lossy 2%: ${wedged} wedged of 200; ${total(outcomes, "ok")} commands answered, ${total(outcomes, "failed")} failed; `
      + `${total(outcomes, "resent")} commands sent again; ${total(outcomes, "breaks")} instances broken and remounted`);
    expect(wedged).toBe(0);
    expect(total(outcomes, "resent")).toBeGreaterThan(0);
  }, 120_000);

  test("a page that reloads twice without native being told is found and adopted every time", async () => {
    const outcomes: Outcome[] = [];
    for (let seed = 1; seed <= 50; seed += 1) outcomes.push(await run(seed, { loss: 0, duplicate: 0, maxDelay: 5 }, { reloadsUnannounced: 2 }));
    expect(outcomes.filter((o) => o.wedged)).toEqual([]);
    expect(outcomes.every((o) => o.reboots >= 1)).toBe(true);
  }, 120_000);

  test("a lost init is sent again at its deadline, and the page initialises", async () => {
    let first = true;
    const pages: PageChannel[] = [];
    const client: ReaderHostClient = new ReaderHostClient({
      transport: { send: (json) => { if (first) { first = false; return; } setTimeout(() => pages[0].deliver(json), 1); } },
      init: { platform: "ios", reducedMotion: false, mode: "reader" }, randomBytes: random,
    });
    const page = new PageChannel({ post: (json) => setTimeout(() => client.receive(json), 1), randomBytes: random, stringify: JSON.stringify, commit: "t", features: FEATURES });
    pages.push(page);
    page.start(handler(() => page));
    await vi.advanceTimersByTimeAsync(5100); // the init's deadline: it is sent again
    expect(page.initialised).toBe(true);
    const ping = client.request("ping", {});
    await vi.advanceTimersByTimeAsync(10);
    await expect(ping).resolves.toBeTruthy();
    expect(client.state).toBe("live");
  });
});
