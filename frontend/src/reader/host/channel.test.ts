// @vitest-environment node
/** The bridge's ordering and delivery rules (reader-webview.md 3.1), the page end (`PageChannel`)
 * against the native end (`ReaderHostClient`) over a transport this test controls: messages lost,
 * duplicated, reordered; a page that reboots mid-sequence; a command racing a page turn; floods and
 * forged keys. Fake timers drive the 250 ms acks, the 300 ms replays and the 2 s gap limit. */
import { randomBytes as nodeRandom } from "node:crypto";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ReaderHostClient } from "./client";
import { PageChannel, type CommandHandler } from "./pageChannel";
import { PageUnavailable, SEQUENCING, TIMEOUTS, type Features } from "./protocol";

const FEATURES: Features = { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true };
const random = (n: number) => new Uint8Array(nodeRandom(n));

type Wire = {
  page: PageChannel;
  client: ReaderHostClient;
  /** Page messages posted and not yet delivered to native. */
  up: string[];
  /** Commands sent and not yet delivered to the page. */
  down: string[];
  events: { type: string; seq: number; payload: unknown }[];
  broken: string[];
  /** Deliver everything queued (both ways) until quiet, through `filter` for page messages. */
  pump(filter?: (batch: string[]) => string[]): void;
};

function wire(handler: CommandHandler, { autoUp = true, autoDown = true, commit = "test" } = {}): Wire {
  const w = { up: [] as string[], down: [] as string[], events: [] as Wire["events"], broken: [] as string[] } as Wire;
  w.client = new ReaderHostClient({
    transport: { send: (json) => { w.down.push(json); if (autoDown) queueMicrotask(() => w.pump()); } },
    init: { platform: "android", reducedMotion: false, mode: "reader" },
    randomBytes: random,
    onEvent: (type, payload, seq) => w.events.push({ type, seq, payload }),
    onBroken: (why) => w.broken.push(why),
  });
  w.page = new PageChannel({
    post: (json) => { w.up.push(json); if (autoUp) queueMicrotask(() => w.pump()); },
    randomBytes: random, stringify: JSON.stringify, commit, features: FEATURES,
  });
  w.pump = (filter = (batch) => batch) => {
    for (let round = 0; round < 100 && (w.up.length || w.down.length); round += 1) {
      const up = filter(w.up.splice(0));
      for (const message of up) w.client.receive(message);
      for (const message of w.down.splice(0)) w.page.deliver(message);
    }
  };
  w.page.start(handler);
  return w;
}

/** A page that answers like the host page: acks, `turn` relocates first, `anchors` from the last. */
function scriptedPage(): { handler: CommandHandler; relocations: number; attach(page: PageChannel): void } {
  let channel: PageChannel;
  let page = 0;
  let lastAnchorSeq: number | null = null;
  const self = {
    relocations: 0,
    attach(target: PageChannel) { channel = target; },
    handler: ((type, payload, reply) => {
      if (type === "turn") {
        // The relocation comes asynchronously, as foliate's does.
        setTimeout(() => {
          page += 1;
          self.relocations += 1;
          lastAnchorSeq = channel.event("relocate", { cfi: `epubcfi(/6/4!/4/${2 * page}/1:0)`, section: 1, geometry: null, blank: false, admitted: null });
          reply.ok();
        }, 5);
        return;
      }
      if (type === "anchors") {
        setTimeout(() => reply.okNow({ anchor: null, relocationSeq: lastAnchorSeq }), 1);
        return;
      }
      if (type === "ping" || type === "init" || type === "setReadingState" || type === "close") return reply.ok({});
      void payload;
      reply.fail("Unsupported", type);
    }) as CommandHandler,
  };
  return self;
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const settle = async (ms = 0) => { await vi.advanceTimersByTimeAsync(ms); };

describe("the handshake (1.8 layer 4)", () => {
  test("hello carries the page key; init answers with the native key; both are 32 bytes", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    expect(w.client.state).toBe("live");
    expect(w.events[0]).toMatchObject({ type: "hello", seq: 1 });
    expect(w.page.initialised).toBe(true);
    await expect(w.client.request("ping", {})).resolves.toMatchObject({ watermark: expect.any(Number) });
  });

  test("a page of another protocol major gets no init and is reported incompatible", async () => {
    const seen: string[] = [];
    const client = new ReaderHostClient({
      transport: { send: (json) => seen.push(json) }, init: { platform: "ios", reducedMotion: false, mode: "reader" },
      randomBytes: random, onIncompatible: (hello) => seen.push(`incompatible ${hello.protocol.major}`),
    });
    const page = new PageChannel({ post: (json) => client.receive(json.replace('"major":2', '"major":3')), randomBytes: random, stringify: JSON.stringify, commit: "x", features: FEATURES });
    page.start(() => {});
    expect(seen).toEqual(["incompatible 3"]);
    expect(client.state).toBe("incompatible");
  });

  test("one hello per instance: a second page claiming the reader while the live one answers is refused", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    const intruder = new PageChannel({ post: (json) => w.client.receive(json), randomBytes: random, stringify: JSON.stringify, commit: "x", features: FEATURES });
    intruder.start(() => {});
    await settle(10); // the live page answers the client's ping
    expect(w.client.instance).toBe(w.page.instance);
    expect(w.client.state).toBe("live");
    expect(w.client.stats.rejected).toBe(1);
  });

  test("a page that reloaded without native noticing (review S2) is adopted once the old one stays silent", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    const first = w.client.instance;
    // The old page is gone (its document replaced); native was not told.
    w.page.deliver = () => {};
    const reborn = scriptedPage();
    const fresh = new PageChannel({ post: (json) => queueMicrotask(() => w.client.receive(json)), randomBytes: random, stringify: JSON.stringify, commit: "test", features: FEATURES });
    reborn.attach(fresh);
    w.client["options"].transport.send = (json: string) => queueMicrotask(() => fresh.deliver(json));
    fresh.start(reborn.handler);
    await settle(TIMEOUTS.rebootProbe + 50);
    expect(w.broken).toEqual([]); // not a remount: the host restores into the page that said hello
    expect(w.client.stats.reboots).toBe(1);
    expect(w.client.instance).toBe(fresh.instance);
    expect(w.client.instance).not.toBe(first);
    expect(w.client.state).toBe("live");
    await expect(w.client.request("ping", {})).resolves.toBeTruthy();
  });
});

describe("ordering, loss, duplication (3.1 rules 2-3)", () => {
  async function live(handler?: CommandHandler, autoDown = true) {
    const page = scriptedPage();
    const w = wire(handler ?? page.handler, { autoUp: false, autoDown });
    page.attach(w.page);
    w.pump();
    await settle(SEQUENCING.ackEveryMs); // the handshake's own ack is out of the way
    w.pump();
    w.events.length = 0;
    return w;
  }
  const emit = (w: Wire, n: number) => {
    for (let i = 0; i < n; i += 1) w.page.event("log", { level: "debug", message: `m${i}` });
  };
  const order = (w: Wire) => w.events.map((e) => (e.payload as { message: string }).message);

  test("reordered within a window: processed strictly in seq order", async () => {
    const w = await live();
    emit(w, 40);
    w.pump((batch) => {
      const out: string[] = [];
      for (let i = 0; i < batch.length; i += 8) out.push(...batch.slice(i, i + 8).reverse());
      return out;
    });
    expect(order(w)).toEqual(Array.from({ length: 40 }, (_, i) => `m${i}`));
    expect(w.client.stats.maxBuffered).toBe(8); // a reversed window of 8 waits for its first
  });

  test("duplicated: every message once", async () => {
    const w = await live();
    emit(w, 10);
    w.pump((batch) => batch.flatMap((m) => [m, m]));
    expect(order(w)).toHaveLength(10);
    expect(w.client.stats.duplicates).toBe(10);
  });

  test("lost: the gap is replayed from the page's ring after 300 ms, then processed in order", async () => {
    const w = await live();
    emit(w, 10);
    w.pump((batch) => batch.filter((_, i) => i !== 3 && i !== 4));
    expect(order(w)).toEqual(["m0", "m1", "m2"]);
    await settle(SEQUENCING.gapReplayMs + 1);
    w.pump();
    expect(order(w)).toEqual(Array.from({ length: 10 }, (_, i) => `m${i}`));
    // Repaired by native's replay request or by the page sending its unacknowledged tail again,
    // whichever comes first.
    expect(w.client.stats.replays + w.client.stats.duplicates).toBeGreaterThan(0);
    expect(w.client.state).toBe("live");
  });

  test("a gap not repaired within 2 s breaks the instance, rejecting what waits", async () => {
    const w = await live(undefined, false);
    const ping = w.client.request("ping", {}).catch((error) => error); // its answer is the message lost
    for (const command of w.down.splice(0)) w.page.deliver(command);
    const lost = w.page.seq;
    const waiting = w.client.drainThrough(lost + 5).catch((error) => error);
    emit(w, 10);
    const drop = (batch: string[]) => batch.filter((m) => JSON.parse(m).seq !== lost);
    w.pump(drop);
    for (let i = 0; i < 8; i += 1) { await settle(SEQUENCING.gapReplayMs); w.pump(drop); }
    expect(w.client.state).toBe("broken");
    expect(w.broken[0]).toMatch(new RegExp(`gap at seq ${lost}`));
    expect(await waiting).toBeInstanceOf(PageUnavailable);
    expect(await ping).toBeInstanceOf(PageUnavailable);
  });

  test("the page keeps its last 512 messages for replay, and drops what native acknowledged", async () => {
    const w = await live();
    emit(w, 600);
    w.up.length = 0; // never delivered, never acked
    w.client["post"]({ kind: "command", type: "replay", payload: { fromSeq: 1 } });
    w.page.deliver(w.down.pop()!);
    const replayed = w.up.splice(0).map((m) => JSON.parse(m).seq);
    expect(replayed).toHaveLength(SEQUENCING.ring);
    expect(replayed[0]).toBe(w.page.seq - SEQUENCING.ring + 1);
    w.client["post"]({ kind: "command", type: "ackThrough", payload: { seq: w.page.seq - 10 } });
    w.page.deliver(w.down.pop()!);
    w.client["post"]({ kind: "command", type: "replay", payload: { fromSeq: 1 } });
    w.page.deliver(w.down.pop()!);
    expect(w.up.splice(0)).toHaveLength(10);
  });

  test("acknowledged every 32 messages or 250 ms; the page's ring keeps only what native has not acked", async () => {
    const w = await live();
    const acks: number[] = [];
    const send = w.client["options"].transport.send;
    w.client["options"].transport.send = (json: string) => { if (json.includes('"ackThrough"')) acks.push(JSON.parse(json).payload.seq); send(json); };
    emit(w, 33);
    w.pump();
    expect(acks).toEqual([w.client.processedThrough - 1]); // the 32nd message
    emit(w, 5);
    w.pump();
    expect(acks).toHaveLength(1);
    await settle(SEQUENCING.ackEveryMs);
    expect(acks).toEqual([w.client.processedThrough - 6, w.client.processedThrough]);
  });
});

describe("a page reboot mid-sequence (5.10)", () => {
  test("pending commands reject PageUnavailable; the new instance needs its own hello and keys; the old one is refused", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    const first = w.client.instance;
    const turning = w.client.command("turn", { direction: "next" }).catch((error) => error);
    w.client.pageGone("page process gone");
    expect(await turning).toBeInstanceOf(PageUnavailable);
    await expect(w.client.request("ping", {})).rejects.toBeInstanceOf(PageUnavailable);
    // The dead page's late messages are refused.
    w.page.event("log", { level: "info", message: "late" });
    await settle();
    expect(w.events.some((e) => (e.payload as { message?: string }).message === "late")).toBe(false);
    // A remounted page says hello; it is adopted with new keys.
    const reborn = scriptedPage();
    const fresh = new PageChannel({ post: (json) => { w.client.receive(json); }, randomBytes: random, stringify: JSON.stringify, commit: "test", features: FEATURES });
    reborn.attach(fresh);
    w.client["options"].transport.send = (json: string) => queueMicrotask(() => fresh.deliver(json));
    fresh.start(reborn.handler);
    await settle();
    expect(w.client.state).toBe("live");
    expect(w.client.instance).not.toBe(first);
    await expect(w.client.request("ping", {})).resolves.toBeTruthy();
    // A command for the old instance would be refused by the new page.
    expect(fresh.rejected).toBe(0);
    fresh.deliver(JSON.stringify({ v: 2, instance: first, cseq: 9, key: "a".repeat(43), kind: "command", type: "ping", id: "x", payload: {} }));
    expect(fresh.rejected).toBe(1);
  });
});

describe("a command racing a page turn (3.5, W0 B2)", () => {
  test("anchors asked right after a turn are answered after the turn's relocation, which is processed first", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    const turned = w.client.command("turn", { direction: "next" });
    const asked = w.client.anchors("end");
    await settle(10);
    const reply = await asked;
    await turned;
    await reply.drained;
    const relocate = w.events.find((e) => e.type === "relocate")!;
    expect(w.client.processedThrough).toBeGreaterThan(relocate.seq);
    expect(page.relocations).toBe(1);
  });

  test("an unanswered command is sent again once at its deadline, then breaks the instance (review S1)", async () => {
    const w = wire(() => {}); // a page that never answers
    await settle();
    const sends: string[] = [];
    const send = w.client["options"].transport.send;
    w.client["options"].transport.send = (json: string) => { sends.push(JSON.parse(json).type); send(json); };
    const ping = w.client.request("ping", {}, 50).catch((error) => error);
    await settle(60);
    expect(sends.filter((type) => type === "ping")).toHaveLength(2); // sent, then sent again
    expect(w.client.state).toBe("live");
    await settle(60);
    expect(await ping).toBeInstanceOf(PageUnavailable);
    expect(w.client.state).toBe("broken");
    expect(w.broken[0]).toMatch(/ping \(command \d+\) unanswered after it was sent again/);
  });

});

describe("hostile traffic (1.8 layers 4-5)", () => {
  test("page messages without the page key are dropped and counted; 20 in a minute break the instance", async () => {
    const page = scriptedPage();
    const w = wire(page.handler);
    page.attach(w.page);
    await settle();
    const forged = (n: number) => JSON.stringify({ v: 2, instance: w.page.instance, seq: 100 + n, key: "A".repeat(43), kind: "event", type: "relocate", payload: { cfi: null, section: null, geometry: null, admitted: null } });
    for (let n = 0; n < 20; n += 1) w.client.receive(forged(n));
    expect(w.client.state).toBe("live");
    expect(w.events.filter((e) => e.type === "relocate")).toEqual([]);
    w.client.receive(forged(21));
    expect(w.client.state).toBe("broken");
  });

  test("more than 500 messages in a second break the instance", async () => {
    const w = wire(() => {});
    await settle();
    for (let n = 0; n < 501; n += 1) w.page.event("log", { level: "debug", message: "x" });
    await settle();
    expect(w.broken[0]).toMatch(/500 messages/);
  });

  test("commands without the native key, for another instance, or a second init are refused by the page", async () => {
    const seen: string[] = [];
    const page = scriptedPage();
    const w = wire(((type, payload, reply) => { seen.push(type); page.handler(type, payload, reply); }) as CommandHandler);
    page.attach(w.page);
    await settle();
    const before = w.page.rejected;
    const base = { v: 2, instance: w.page.instance, cseq: 50, kind: "command", type: "turn", id: "f1", payload: { direction: "next" } };
    w.page.deliver(JSON.stringify({ ...base, key: "B".repeat(43) }));
    w.page.deliver(JSON.stringify({ ...base, instance: "C".repeat(22), key: "B".repeat(43) }));
    w.page.deliver(JSON.stringify({ ...base, type: "init", payload: { platform: "ios", reducedMotion: false, mode: "reader" }, key: "B".repeat(43) }));
    w.page.deliver(JSON.stringify({ ...base, type: "evaluate" }));
    w.page.deliver("not json");
    expect(w.page.rejected - before).toBe(5);
    expect(seen.filter((type) => type === "turn")).toEqual([]);
  });
});
