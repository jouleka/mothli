/** The page end of the reader bridge (reader-webview.md 3.1, 1.8 layer 4), without the DOM: the
 * boot instance id and `pageKey`, `seq` on every message, the replay ring, commands applied in
 * `cseq` order, the one `init` that announces `nativeKey`, and the watermark of every reply.
 * `bridge.ts` installs it in the page with the browser's functions captured at boot; tests run it
 * directly against the native client.
 *
 * The keys live in private fields of this object, which only the host module's closure holds: a
 * book frame can reach the page's globals but never this object, so it cannot learn a key, read
 * the ring, or forge a message either way.
 *
 * A same-origin frame can also replace what the page's own code calls (`Object.keys`,
 * `RegExp.prototype.test`, `String.prototype.charCodeAt`, `Map.prototype.set`, a getter for
 * `toJSON` on `Object.prototype`…). So every step that touches a key uses only intrinsics captured
 * when this module loads, before any book frame exists: the native key is compared and stripped
 * before a command is validated; outgoing envelopes have no prototype and are serialized by the
 * captured `stringify`; the ring is a prototype-less object. (Revision 3's text, "a book frame can
 * reach the parent's globals but not a closure", is not enough on its own: see `host/README.md`.) */
import {
  COMMAND_REPLY, ERROR_CODES, INSTANCE_BYTES, KEY_BYTES, LIMITS, PROTOCOL_V, READER_PROTOCOL, REQUEST_REPLIES, SEQUENCING,
  base64url, checkNativeMessage, parsePageMessage, replyPayload,
  type CommandPayload, type CommandType, type EventPayload, type EventType, type Features, type NativeMessage,
  type PageRequest, type PageRequestReply, type WireError,
} from "./protocol";

// Intrinsics, captured at module load (boot, before any book frame).
const apply = Reflect.apply;
const parseJson = JSON.parse;
const isArray = Array.isArray;
const charCodeAt = String.prototype.charCodeAt;
const setPrototypeOf = Object.setPrototypeOf;
const createObject = Object.create;
const codeAt = (text: string, index: number): number => apply(charCodeAt, text, [index]) as number;

/** A key's shape (43 base64url characters), checked without `RegExp` or string methods. */
function keyShaped(value: unknown): value is string {
  if (typeof value !== "string" || value.length !== 43) return false;
  for (let i = 0; i < 43; i += 1) {
    const c = codeAt(value, i);
    const ok = (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || c === 45 || c === 95;
    if (!ok) return false;
  }
  return true;
}
/** Equal keys, in time independent of where they differ, with captured intrinsics only. */
function sameKeySafe(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= codeAt(a, i) ^ codeAt(b, i);
  return diff === 0;
}

export type ChannelDeps = {
  /** The native post function, captured at boot. */
  post: (json: string) => void;
  randomBytes: (length: number) => Uint8Array;
  /** `JSON.stringify`, captured at boot (a book frame could replace the page's global one). */
  stringify: (value: unknown) => string;
  commit: string;
  features: Features;
  /** Development and test builds only: check every outgoing message against the protocol's own
   * validators (native's checks), and send a named `error` (or a failed reply) in its place when it
   * fails, so the goldens and tests catch a message native would refuse before a device does. */
  checkOutgoing?: boolean;
};

/** How a command is answered: `ok` with the reply payload, or `fail`; the watermark is the `seq`
 * of the last message emitted before the command was applied (3.1 rule 5). */
export type Replier = {
  readonly watermark: number;
  /** The command's id (answered commands only). */
  readonly id: string | undefined;
  ok(payload?: unknown): void;
  /** Reply with the watermark of now: for a request answered later than it was applied (`anchors`
   * waits while the page navigates), so the watermark covers what was emitted meanwhile. */
  okNow(payload?: unknown): void;
  fail(code: string, message: string): void;
};
export type CommandHandler = <T extends CommandType>(type: T, payload: CommandPayload<T>, reply: Replier) => void;

export class PageChannel {
  readonly instance: string;
  /** What `hello` announced the page can do (not secret). */
  readonly features: Features;
  /** Rejected native messages (bad shape, wrong key, wrong instance, a second init). */
  rejected = 0;
  duplicates = 0;
  /** Messages over `LIMITS.pageMessageChars`, sent as a short error instead. */
  oversized = 0;
  /** With `checkOutgoing`: messages native would refuse, sent as a named error instead. */
  invalidOutgoing = 0;
  readonly #pageKey: string;
  #nativeKey: string | null = null;
  #seq = 0;
  /** seq -> message, in a prototype-less object (no setter on a prototype ever sees a message). */
  readonly #ring: Record<number, string> = createObject(null) as Record<number, string>;
  #ringOldest = 1;
  #nextCseq = 1;
  readonly #waiting = new Map<number, NativeMessage>();
  /** Control commands applied on arrival ahead of their turn, skipped when their turn comes. */
  readonly #early = new Set<number>();
  readonly #requests = new Map<string, { resolve: (value: unknown) => void; reject: (error: Error) => void }>();
  #requestCount = 0;
  #handler: CommandHandler | null = null;
  #gapTimer: ReturnType<typeof setTimeout> | null = null;
  /** The last message native acknowledged, and the timer that sends an unacknowledged tail again. */
  #acked = 0;
  #tailTimer: ReturnType<typeof setTimeout> | null = null;
  /** The tail timer's ticks (every `ackEveryMs`), and the tick each kept message was last posted at:
   * a count, not a clock, so nothing a book frame can reach (`Date.now`) decides what is sent. */
  #tick = 0;
  readonly #postedAt: Record<number, number> = createObject(null) as Record<number, number>;
  readonly #deps: ChannelDeps;

  constructor(deps: ChannelDeps) {
    this.#deps = deps;
    this.features = deps.features;
    this.instance = base64url(deps.randomBytes(INSTANCE_BYTES));
    this.#pageKey = base64url(deps.randomBytes(KEY_BYTES));
  }

  /** Say hello (seq 1, carrying the new `pageKey`) and start applying commands. */
  start(handler: CommandHandler): void {
    this.#handler = handler;
    this.event("hello", { protocol: { ...READER_PROTOCOL }, commit: this.#deps.commit, features: this.features });
  }

  get seq(): number {
    return this.#seq;
  }

  /** Whether native has said `init` (only then do other commands arrive). */
  get initialised(): boolean {
    return this.#nativeKey !== null;
  }

  event<T extends EventType>(type: T, payload: EventPayload<T>): number {
    return this.#emit({ kind: "event", type, payload });
  }

  /** A page request (`readBytes`, the iOS bridge fallback). */
  request<T extends PageRequest["type"]>(type: T, payload: Extract<PageRequest, { type: T }>["payload"]): Promise<PageRequestReply[T]> {
    const id = `p${++this.#requestCount}`;
    return new Promise((resolve, reject) => {
      this.#requests.set(id, { resolve: resolve as (value: unknown) => void, reject });
      this.#emit({ kind: "request", id, type, payload });
    });
  }

  /** The body of `__mothliDeliver`: one message from native. Authenticated first, with captured
   * intrinsics; validated after, without its key. */
  deliver(raw: unknown): void {
    if (typeof raw !== "string" || raw.length > LIMITS.nativeMessageChars) return this.#reject();
    let parsed: unknown;
    try {
      parsed = parseJson(raw);
    } catch {
      return this.#reject();
    }
    if (typeof parsed !== "object" || parsed === null || isArray(parsed)) return this.#reject();
    const { key, ...rest } = parsed as Record<string, unknown>;
    if (!keyShaped(key)) return this.#reject();
    if (this.#nativeKey === null) {
      // Before init only init, carrying the native key it announces, as the first command.
      if (rest.kind !== "command" || rest.type !== "init" || rest.cseq !== 1) return this.#reject();
    } else if (!sameKeySafe(key, this.#nativeKey) || (rest.kind === "command" && rest.type === "init")) {
      return this.#reject(); // a second init is refused: native accepts one hello, the page one init
    }
    const checked = checkNativeMessage(rest, false);
    if (!checked.ok) return this.#reject();
    const m = checked.message;
    if (m.instance !== this.instance) return this.#reject();
    if (this.#nativeKey === null) this.#nativeKey = key;
    if (m.cseq < this.#nextCseq || this.#waiting.has(m.cseq)) {
      this.duplicates += 1;
      return;
    }
    if (this.#waiting.size >= SEQUENCING.ring) return this.#reject();
    // `replay` and `ackThrough` act on arrival, even behind a missing command: held in `cseq` order,
    // a replay native asks for while a command of its own is lost waits for that command, whose
    // `resend` waits behind the very page message native is asking for (each direction holds the
    // other's repair). Both are idempotent; they keep their place in the order, applied once.
    const control = m.kind === "command" && (m.type === "replay" || m.type === "ackThrough");
    if (control && m.cseq !== this.#nextCseq) {
      this.#control(m);
      this.#early.add(m.cseq);
    }
    this.#waiting.set(m.cseq, m);
    while (this.#waiting.has(this.#nextCseq)) {
      const next = this.#waiting.get(this.#nextCseq)!;
      this.#waiting.delete(this.#nextCseq);
      this.#nextCseq += 1;
      if (!this.#early.delete(next.cseq)) this.#apply(next);
    }
    this.#watchGap();
  }

  /** A lost last message has no later one to show native the gap (review S1): while native has not
   * acknowledged everything sent, send again each message it has left unacknowledged for
   * `tailResendMs` (and again after as long), checking every `ackEveryMs`. Native drops what it
   * already has, and acknowledges. A message only waiting for the next acknowledgement is not sent
   * again. */
  #watchTail(): void {
    if (this.#tailTimer !== null) return;
    this.#tailTimer = setTimeout(() => {
      this.#tailTimer = null;
      if (this.#acked >= this.#seq) return;
      this.#tick += 1;
      const suspect = this.#tick - SEQUENCING.tailResendMs / SEQUENCING.ackEveryMs;
      for (let seq = Math.max(this.#acked + 1, this.#ringOldest); seq <= this.#seq; seq += 1) {
        const kept = this.#ring[seq];
        if (kept === undefined || this.#postedAt[seq] > suspect) continue;
        this.#postedAt[seq] = this.#tick;
        this.#deps.post(kept);
      }
      this.#watchTail();
    }, SEQUENCING.ackEveryMs);
  }

  /** A command that never arrived holds every later one (review S1): once a gap has stood 300 ms,
   * ask native to send again from it, and again every 300 ms while it stands. */
  #watchGap(): void {
    if (!this.#waiting.size) {
      if (this.#gapTimer !== null) clearTimeout(this.#gapTimer);
      this.#gapTimer = null;
      return;
    }
    if (this.#gapTimer !== null) return;
    this.#gapTimer = setTimeout(() => {
      this.#gapTimer = null;
      if (!this.#waiting.size) return;
      this.event("resend", { fromCseq: this.#nextCseq });
      this.#watchGap();
    }, SEQUENCING.gapReplayMs);
  }

  #reject(): void {
    this.rejected += 1;
  }

  #apply(m: NativeMessage): void {
    if (m.kind === "reply") {
      const waiting = this.#requests.get(m.id);
      if (!waiting) return;
      this.#requests.delete(m.id);
      if (!m.ok) {
        waiting.reject(new Error(m.error?.message ?? "native error"));
        return;
      }
      try {
        waiting.resolve(REQUEST_REPLIES.readBytes(m.payload, "$.payload"));
      } catch (error) {
        waiting.reject(error as Error);
      }
      return;
    }
    const type = m.type;
    if (type === "ackThrough" || type === "replay") return this.#control(m);
    const answered = COMMAND_REPLY[type] !== "none";
    const id = m.id;
    let done = false;
    const watermark = this.#seq;
    const reply: Replier = {
      watermark,
      id,
      ok: (payload: unknown = {}) => {
        if (done || !answered || !id) return;
        done = true;
        this.#emit({ kind: "reply", id, watermark, ok: true, payload }, type);
      },
      okNow: (payload: unknown = {}) => {
        if (done || !answered || !id) return;
        done = true;
        this.#emit({ kind: "reply", id, watermark: this.#seq, ok: true, payload }, type);
      },
      fail: (code: string, message: string) => {
        if (done || !answered || !id) return;
        done = true;
        const error: WireError = { code: code.slice(0, 64), message: message.slice(0, 4000) };
        this.#emit({ kind: "reply", id, watermark, ok: false, error });
      },
    };
    try {
      this.#handler?.(type, m.payload as never, reply);
    } catch (error) {
      reply.fail(ERROR_CODES.failed, String((error as Error)?.message ?? error));
    }
  }

  #envelope(seq: number, body: Record<string, unknown>): string {
    // `body` is built here, never from a payload. `key` is the page key on every message, including
    // hello, which announces it.
    // A prototype-less envelope: no `toJSON` getter on `Object.prototype` is consulted for it.
    return this.#deps.stringify(setPrototypeOf({ v: PROTOCOL_V, instance: this.instance, seq, key: this.#pageKey, ...body }, null));
  }

  /** What is sent in place of a message over the limit: a failed reply (`MessageTooLarge`) for a
   * reply, and otherwise an `error` event naming the message (fatal for `opened`: native has no
   * contents or section map without it); a page request that was too long also fails here. */
  #tooLarge(body: Record<string, unknown>, chars: number): Record<string, unknown> {
    const what = body.kind === "reply" ? `the reply to ${String(body.id)}` : `the ${String(body.type)} ${body.kind}`;
    const message = `${what} is ${chars} characters, over the page message limit of ${LIMITS.pageMessageChars}, and was not sent`;
    return this.#standIn(body, message, ERROR_CODES.tooLarge, body.type === "opened");
  }

  /** What is sent under a message's seq in its place: a failed reply for a reply, otherwise an
   * `error` event (scope `bridge`) saying why; a page request fails here too. */
  #standIn(body: Record<string, unknown>, message: string, code: string, fatal: boolean): Record<string, unknown> {
    if (body.kind === "reply") {
      const error: WireError = { code, message };
      return { kind: "reply", id: body.id, watermark: body.watermark, ok: false, error };
    }
    if (body.kind === "request") {
      const waiting = this.#requests.get(String(body.id));
      this.#requests.delete(String(body.id));
      waiting?.reject(new Error(message));
    }
    return { kind: "event", type: "error", payload: { scope: "bridge", message: message.slice(0, LIMITS.text), fatal } };
  }

  /** Why native would refuse this message (`checkOutgoing`), or null. A reply's payload is checked
   * against the command it answers, as the client checks it. */
  #outgoingProblem(text: string, body: Record<string, unknown>, replyTo: CommandType | undefined): string | null {
    const parsed = parsePageMessage(text);
    if (!parsed.ok) return parsed.reason;
    if (body.kind === "reply" && body.ok === true && replyTo) {
      try {
        replyPayload(replyTo)(parseJson(this.#deps.stringify(body.payload ?? {})), "$.payload");
      } catch (error) {
        return (error as Error).message;
      }
    }
    return null;
  }

  /** `ackThrough` (forget what native has) and `replay` (post again from a seq). */
  #control(m: NativeMessage): void {
    if (m.kind !== "command") return;
    if (m.type === "ackThrough") {
      const through = Math.min((m.payload as CommandPayload<"ackThrough">).seq, this.#seq);
      this.#acked = Math.max(this.#acked, through);
      for (; this.#ringOldest <= through; this.#ringOldest += 1) this.#forget(this.#ringOldest);
      return;
    }
    if (m.type === "replay") {
      const from = (m.payload as CommandPayload<"replay">).fromSeq;
      for (let seq = Math.max(from, this.#ringOldest); seq <= this.#seq; seq += 1) {
        const kept = this.#ring[seq];
        if (kept === undefined) continue;
        this.#postedAt[seq] = this.#tick;
        this.#deps.post(kept);
      }
    }
  }

  #emit(body: Record<string, unknown>, replyTo?: CommandType): number {
    const seq = ++this.#seq;
    let text = this.#envelope(seq, body);
    if (text.length > LIMITS.pageMessageChars) {
      // Native drops a message this long, and a numbered one would leave a gap no replay can fill
      // (review of the reader-view module, S4). The same seq carries a short message saying so.
      this.oversized += 1;
      text = this.#envelope(seq, this.#tooLarge(body, text.length));
    } else if (this.#deps.checkOutgoing) {
      const problem = this.#outgoingProblem(text, body, replyTo);
      if (problem !== null) {
        this.invalidOutgoing += 1;
        const what = body.kind === "reply" ? `reply to ${String(replyTo ?? body.id)}` : `${String(body.type)} ${String(body.kind)}`;
        text = this.#envelope(seq, this.#standIn(body, `invalid outgoing ${what}: ${problem}`, ERROR_CODES.invalidMessage, false));
      }
    }
    this.#ring[seq] = text;
    this.#postedAt[seq] = this.#tick;
    for (; this.#ringOldest <= seq - SEQUENCING.ring; this.#ringOldest += 1) this.#forget(this.#ringOldest);
    this.#deps.post(text);
    this.#watchTail();
    return seq;
  }

  #forget(seq: number): void {
    delete this.#ring[seq];
    delete this.#postedAt[seq];
  }
}
