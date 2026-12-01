// @vitest-environment node
/** A page message with the right key and a sound envelope whose content fails the schema (the
 * reader-view device re-run: a relocate whose geometry.page was null). The client used to drop it,
 * like any rejected message, so its seq stayed a gap that every replay refilled with the same
 * invalid message, and the instance broke 2 s later with no cause. Now its seq counts as received,
 * the message is dropped with its validation path, and only an event the session cannot do without
 * breaks the instance, at once and with that cause. A message without the live page's key, from
 * another instance, or with no sound envelope is still simply dropped and counted, and takes no seq. */
import { randomBytes } from "node:crypto";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ReaderHostClient, type InvalidNotice } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import type { Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(randomBytes(n));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

/** What the device's page sent: a relocation whose page number JSON made null. */
const BAD_RELOCATE = { cfi: "epubcfi(/6/4!/4/2/1:0)", section: 1, geometry: { section: 1, page: NaN, pages: Infinity }, blank: false, admitted: null };
const GOOD_RELOCATE = { cfi: "epubcfi(/6/4!/4/2/1:0)", section: 1, geometry: { section: 1, page: 2, pages: 5 }, blank: false, admitted: null };

async function pair(handler: CommandHandler = (_t, _p, reply) => reply.ok({}), { checkOutgoing = false } = {}) {
  let client!: ReaderHostClient;
  const posted: string[] = [];
  let intercept: ((json: string) => string | null) | null = null;
  const page = new PageChannel({
    post: (json) => {
      posted.push(json);
      const out = intercept ? intercept(json) : json;
      if (out !== null) setTimeout(() => client.receive(out), 2);
    },
    randomBytes: random, stringify: JSON.stringify, commit: "t", features: FEATURES, checkOutgoing,
  });
  const events: string[] = [];
  const invalid: InvalidNotice[] = [];
  const breaks: string[] = [];
  const rejected: string[] = [];
  const errors: string[] = [];
  client = new ReaderHostClient({
    transport: { send: (json) => setTimeout(() => page.deliver(json), 2) },
    init: { platform: "android", reducedMotion: false, mode: "reader" }, randomBytes: random,
    onEvent: (type, payload) => { events.push(type); if (type === "error") errors.push((payload as { message: string }).message); },
    onInvalid: (notice) => invalid.push(notice),
    onBroken: (why) => breaks.push(why), onRejected: (why) => rejected.push(why),
  });
  page.start(handler);
  await vi.advanceTimersByTimeAsync(300);
  return { client, page, events, errors, invalid, breaks, rejected, posted, setIntercept: (f: typeof intercept) => { intercept = f; } };
}

test("an invalid relocate takes its seq, is dropped with its path, and the reader goes on: no gap, no replay", async () => {
  const { client, page, events, invalid, breaks } = await pair();
  const seq = page.event("relocate", BAD_RELOCATE as never);
  page.event("relocate", GOOD_RELOCATE as never);
  await vi.advanceTimersByTimeAsync(3000);
  expect(invalid).toEqual([{ seq, kind: "event", type: "relocate", reason: "$.payload.geometry.page: not an integer" }]);
  expect(events.filter((type) => type === "relocate")).toHaveLength(1);
  expect(client.processedThrough).toBe(page.seq);
  expect(client.stats.replays).toBe(0);
  expect(breaks).toEqual([]);
  expect(client.state).toBe("live");
});

test("an invalid event the session cannot go on without breaks the instance at once, with its cause", async () => {
  const { client, page, breaks } = await pair();
  const seq = page.event("opened", { sections: 2, sectionAtom: [0, NaN], toc: [] } as never);
  await vi.advanceTimersByTimeAsync(50);
  expect(breaks).toEqual([`the page sent an invalid opened (seq ${seq}): $.payload.sectionAtom[1]: not an integer`]);
  expect(client.state).toBe("broken");
});

test("an invalid reply fails its command with InvalidPageMessage, and the reader goes on", async () => {
  const { client, breaks } = await pair((type, _payload, reply) => {
    if (type === "search") reply.ok({ generation: 1, count: -1 });
    else reply.ok({});
  });
  const search = client.request("search", { query: "Margaret", generation: 1, completed: 0, toc: [] })
    .then(() => "answered", (error: Error & { code?: string }) => `${error.code}: ${error.message}`);
  await vi.advanceTimersByTimeAsync(100);
  expect(await search).toMatch(/^InvalidPageMessage: the page's reply to search was invalid: \$\.payload\.count: -1 outside/);
  const ping = client.request("ping", {});
  await vi.advanceTimersByTimeAsync(100);
  await expect(ping).resolves.toBeTruthy();
  expect(breaks).toEqual([]);
});

test("without the live page's key, from another instance, or with no sound envelope: dropped, counted, no seq taken", async () => {
  const { client, page, events, invalid, rejected, setIntercept } = await pair();
  const forgeries: ((m: Record<string, unknown>) => Record<string, unknown>)[] = [
    (m) => ({ ...m, key: "A".repeat(43) }), // another key
    (m) => ({ ...m, instance: "B".repeat(22) }), // another instance (and not hello)
    (m) => ({ ...m, seq: "x" }), // no sound envelope
    (m) => ({ ...m, type: "nonsense" }), // an unknown type: no sound envelope either
  ];
  for (const forge of forgeries) {
    // The forged copy arrives in place of the page's message; the page's own comes after.
    let forged = false;
    setIntercept((json) => {
      if (forged) return json;
      forged = true;
      setTimeout(() => client.receive(json), 50);
      return JSON.stringify(forge(JSON.parse(json) as Record<string, unknown>));
    });
    page.event("relocate", BAD_RELOCATE as never);
    await vi.advanceTimersByTimeAsync(100);
  }
  setIntercept(null);
  // Each forged copy was refused without taking the seq; the page's own then took it.
  expect(invalid).toHaveLength(4);
  expect(rejected.filter((why) => why.startsWith("invalid relocate")).length).toBe(4);
  expect(rejected.length).toBeGreaterThanOrEqual(8);
  expect(client.processedThrough).toBe(page.seq);
  expect(events.filter((type) => type === "relocate")).toEqual([]);
  expect(client.state).toBe("live");
});

test("a test build's page names what it would have sent invalid, under the same seq (checkOutgoing)", async () => {
  const { client, page, events, errors, invalid, breaks } = await pair((type, _payload, reply) => {
    if (type === "search") reply.ok({ generation: 1, count: -1 });
    else reply.ok({});
  }, { checkOutgoing: true });
  page.event("relocate", BAD_RELOCATE as never);
  page.event("relocate", GOOD_RELOCATE as never);
  const search = client.request("search", { query: "Margaret", generation: 1, completed: 0, toc: [] })
    .then(() => "answered", (error: Error & { code?: string }) => `${error.code}: ${error.message}`);
  await vi.advanceTimersByTimeAsync(200);
  expect(errors).toEqual(["invalid outgoing relocate event: $.payload.geometry.page: not an integer"]);
  expect(events.filter((type) => type === "relocate")).toHaveLength(1); // the valid one, unchanged
  expect(await search).toMatch(/^InvalidPageMessage: invalid outgoing reply to search: \$\.payload\.count: -1 outside/);
  expect(page.invalidOutgoing).toBe(2);
  expect(invalid).toEqual([]); // nothing reached native invalid
  expect(breaks).toEqual([]);
  expect(client.state).toBe("live");
});
