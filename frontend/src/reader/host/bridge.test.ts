/** A hostile book frame against the page's bridge (reader-webview.md 1.8 layer 4). The book renders
 * in a same-origin iframe, so its script (should CSP and the neutraliser both fail) can reach every
 * global of the page. It must still not be able to forge a command, forge an event native would
 * accept, learn either key, or replace the delivery function. jsdom, with a real same-origin
 * iframe whose window does what a book script could do through `parent`. */
import { afterEach, beforeAll, beforeEach, describe, expect, test } from "vitest";
import { installBridge } from "./bridge";
import { ReaderHostClient } from "./client";
import type { CommandHandler } from "./pageChannel";

type Hostile = Window & typeof globalThis & { __mothliDeliver: (json: string) => void; mothli: { postMessage: (m: string) => void } };

let frame: HTMLIFrameElement;
let book: Window; // the book's own window
let parentOf: Hostile; // what `parent` is to the book
let client: ReaderHostClient;
let handled: string[];
let posted: string[];
/** The handler object as it was before boot: what a frame would hold on a platform where the page
 * cannot take it off its window (`hideNativeHandler` reports "kept"). The keys must hold then too. */
let reachable: { postMessage: (m: string) => void };
let hiding: string[] = [];
let channel: ReturnType<typeof installBridge>;
/** While set, what the page posts waits here instead of reaching native (a separate runtime). */
let nativeQueue: string[] | null = null;

// __mothliDeliver is non-configurable once defined: the page boots once for the whole file.
beforeAll(async () => {
  handled = [];
  posted = [];
  // What the native module injects before the page runs: the Android `mothli` object (or iOS's
  // `webkit.messageHandlers.mothli`), whose `postMessage` reaches native.
  // The page's own window object, as a frame's `parent` sees it (jsdom keeps it apart from the
  // test runner's global).
  const probe = document.createElement("iframe");
  document.body.append(probe);
  const scope = probe.contentWindow!.parent as Hostile;
  probe.remove();
  scope.mothli = { postMessage: (message: string) => {
    posted.push(message);
    if (nativeQueue) nativeQueue.push(message);
    else client.receive(message);
  } };
  client = new ReaderHostClient({
    transport: { send: (json) => queueMicrotask(() => scope.__mothliDeliver(json)) },
    init: { platform: "android", reducedMotion: false, mode: "reader" },
  });
  const handler: CommandHandler = (type, _payload, reply) => { handled.push(type); reply.ok({}); };
  reachable = scope.mothli;
  client.on((type, payload) => { if (type === "log") hiding.push((payload as { message: string }).message); });
  channel = installBridge("test", handler, scope);
  await new Promise((resolve) => setTimeout(resolve, 0));
});

beforeEach(() => {
  frame = document.createElement("iframe");
  document.body.append(frame);
  book = frame.contentWindow!;
  parentOf = book.parent as Hostile;
});

afterEach(() => {
  frame.remove();
});

describe("a book frame against the bridge", () => {
  test("cannot reach the native handler through its parent: the page took it off its window at boot (review F1)", () => {
    expect(parentOf.mothli).toBeUndefined();
    expect("mothli" in parentOf).toBe(false);
    expect(hiding).toContain("native handler on the page's window: mothli deleted, webkit absent");
    // The page still posts (the captured function keeps its handler): its hello, init's reply and
    // this log all reached the client.
    expect(posted.length).toBeGreaterThanOrEqual(3);
  });

  test("the channel is up, and the frame sees the parent's globals", async () => {
    expect(channel).not.toBeNull();
    expect(client.state).toBe("live");
    expect(handled).toEqual(["init"]);
    expect(parentOf.document).toBe(document);
    expect(typeof parentOf.__mothliDeliver).toBe("function");
  });

  test("it cannot replace or redefine __mothliDeliver", () => {
    const original = parentOf.__mothliDeliver;
    expect(() => { "use strict"; (parentOf as unknown as Record<string, unknown>).__mothliDeliver = () => {}; }).toThrow(TypeError);
    expect(() => Object.defineProperty(parentOf, "__mothliDeliver", { value: () => {} })).toThrow(TypeError);
    expect(delete (parentOf as unknown as Record<string, unknown>).__mothliDeliver).toBe(false);
    expect(parentOf.__mothliDeliver).toBe(original);
    expect(Object.isFrozen(original)).toBe(true);
  });

  test("commands it forges are refused: no key, a guessed key, a second init announcing its own key", async () => {
    const before = channel!.rejected;
    const instance = channel!.instance; // the instance id is not secret; the keys are
    const forged = (fields: Record<string, unknown>) => JSON.stringify({ v: 2, instance, cseq: 2, kind: "command", type: "turn", id: "x", payload: { direction: "next" }, ...fields });
    parentOf.__mothliDeliver(forged({}));
    parentOf.__mothliDeliver(forged({ key: "A".repeat(43) }));
    parentOf.__mothliDeliver(forged({ key: "B".repeat(43), type: "init", payload: { platform: "ios", reducedMotion: false, mode: "reader" } }));
    parentOf.__mothliDeliver(forged({ key: "B".repeat(43), cseq: 1, type: "init", payload: { platform: "ios", reducedMotion: false, mode: "reader" } }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(channel!.rejected - before).toBe(4);
    expect(handled).toEqual(["init"]);
    // The real native side still works.
    await expect(client.command("turn", { direction: "next" })).resolves.toBeTruthy();
    expect(handled).toEqual(["init", "turn"]);
    expect(client.state).toBe("live");
  });

  test("events it posts straight to native are refused for want of the page key", async () => {
    const rejected = client.stats.rejected;
    const forged = JSON.stringify({ v: 2, instance: channel!.instance, seq: 99, key: "C".repeat(43), kind: "event", type: "relocate",
      payload: { cfi: "epubcfi(/6/40!/4/2/1:0)", section: 19, geometry: null, admitted: null } });
    reachable.postMessage(forged);
    // A hello for a new instance while the real one is live is refused too.
    reachable.postMessage(JSON.stringify({ v: 2, instance: "D".repeat(22), seq: 1, key: "D".repeat(43), kind: "event", type: "hello",
      payload: { protocol: { major: 2, minor: 0 }, commit: "x", features: { groupBy: true, segmenter: true, privateFields: true, containerQueries: true, highlightApi: true, caretFromPoint: true } } }));
    await new Promise((resolve) => setTimeout(resolve, 20)); // the live page answers the client's ping
    expect(client.stats.rejected - rejected).toBe(2);
    expect(client.instance).toBe(channel!.instance);
    expect(client.state).toBe("live");
  });

  test("replacing the parent's JSON, postMessage or Reflect after boot diverts nothing", async () => {
    const seen: unknown[] = [];
    const stringify = parentOf.JSON.stringify;
    const reflect = parentOf.Reflect.apply;
    const post = reachable.postMessage;
    parentOf.JSON.stringify = ((value: unknown) => { seen.push(value); return stringify(value); }) as typeof JSON.stringify;
    parentOf.Reflect.apply = ((...args: Parameters<typeof Reflect.apply>) => { seen.push(args); return reflect(...args); }) as typeof Reflect.apply;
    reachable.postMessage = (message: string) => { seen.push(message); };
    try {
      const sent = posted.length;
      channel!.event("pagePress", {});
      expect(posted.length).toBe(sent + 1); // reached native through the function captured at boot
      expect(seen).toEqual([]);
    } finally {
      parentOf.JSON.stringify = stringify;
      parentOf.Reflect.apply = reflect;
      reachable.postMessage = post;
    }
  });

  test("patched prototypes and builtins never see a key while the page handles a command and answers it", async () => {
    const pageKey = (client as unknown as { pageKey: string }).pageKey;
    const nativeKey = (client as unknown as { nativeKey: string }).nativeKey;
    // A real command from native, captured as a string before anything is patched.
    const outbox: string[] = [];
    const transport = (client as unknown as { options: { transport: { send: (json: string) => void } } }).options.transport;
    const send = transport.send;
    transport.send = (json) => outbox.push(json);
    const answered = client.request("ping", {});
    transport.send = send;
    expect(outbox).toHaveLength(1);
    let holding = true;
    const leaks: string[] = [];
    const has = (value: unknown, depth = 0): boolean => {
      if (typeof value === "string") return value.indexOf(pageKey) >= 0 || value.indexOf(nativeKey) >= 0;
      if (depth > 2 || value === null || typeof value !== "object") return false;
      try { return Object.values(value as object).some((item) => has(item, depth + 1)); } catch { return false; }
    };
    const restore: (() => void)[] = [];
    const hook = (owner: object, name: string) => {
      const original = (owner as Record<string, unknown>)[name] as (...args: unknown[]) => unknown;
      const descriptor = Object.getOwnPropertyDescriptor(owner, name);
      Object.defineProperty(owner, name, {
        configurable: true, writable: true,
        value: function (this: unknown, ...args: unknown[]) {
          if (holding && (has(this) || args.some((arg) => has(arg)))) leaks.push(name);
          return Reflect.apply(original, this, args);
        },
      });
      restore.push(() => Object.defineProperty(owner, name, descriptor!));
    };
    // Both realms: the one the module was loaded in, and the window the book frame calls parent.
    for (const realm of [globalThis, parentOf] as (typeof globalThis)[]) {
      hook(realm.String.prototype, "charCodeAt");
      hook(realm.String.prototype, "slice");
      hook(realm.String.prototype, "startsWith");
      hook(realm.RegExp.prototype, "test");
      hook(realm.RegExp.prototype, "exec");
      hook(realm.Object, "keys");
      hook(realm.Object, "entries");
      hook(realm.Array, "isArray");
      hook(realm.Array.prototype, "includes");
      hook(realm.Array.prototype, "map");
      hook(realm.Map.prototype, "set");
      hook(realm.JSON, "parse");
      hook(realm.JSON, "stringify");
      Object.defineProperty(realm.Object.prototype, "toJSON", {
        configurable: true,
        get(this: unknown) { if (holding && has(this)) leaks.push("toJSON"); return undefined; },
      });
      restore.push(() => { delete (realm.Object.prototype as { toJSON?: unknown }).toJSON; });
    }
    // Native (a separate runtime) reads what the page posts only after the patches are gone.
    const queue: string[] = [];
    nativeQueue = queue;
    try {
      parentOf.__mothliDeliver(outbox[0]);
    } finally {
      holding = false;
      for (const undo of restore.reverse()) undo();
      nativeQueue = null;
    }
    expect(leaks).toEqual([]);
    expect(queue).toHaveLength(1); // the answer, through the post function captured at boot
    client.receive(queue[0]);
    await expect(answered).resolves.toBeTruthy();
  });

  test("no key is anywhere the frame can read: not a global, not in the DOM", () => {
    const pageKey = (client as unknown as { pageKey: string }).pageKey;
    const nativeKey = (client as unknown as { nativeKey: string }).nativeKey;
    expect(pageKey).toMatch(/^[\w-]{43}$/);
    const globals = Object.getOwnPropertyNames(parentOf).map((name) => {
      try { return String((parentOf as unknown as Record<string, unknown>)[name]); } catch { return ""; }
    }).join("\n");
    for (const key of [pageKey, nativeKey]) {
      expect(globals).not.toContain(key);
      expect(document.documentElement.outerHTML).not.toContain(key);
      expect(JSON.stringify(channel)).not.toContain(key); // private fields do not serialize
    }
  });
});
