/** The page's side of the native channel (reader-webview.md 1.3, 1.8 layer 4, 3.1): runs once, at
 * boot, before any book frame exists. It captures, into this module's closure,
 * - the native post function: WKWebView's `webkit.messageHandlers.mothli` (iOS) or the object
 *   `addWebMessageListener` injects as `mothli` (Android), with the method itself and
 *   `Reflect.apply`, so replacing `postMessage` or `Function.prototype.call` later changes nothing;
 * - `JSON.stringify` and `crypto.getRandomValues`, so a replaced global cannot see a key;
 * and defines `__mothliDeliver` on `window` as a non-writable, non-configurable property, the one
 * way native reaches the page. A book frame can reach the parent's globals but not this closure,
 * and, once the handler is hidden (`hideNativeHandler`), not the handler either. */
import { PageChannel, type CommandHandler } from "./pageChannel";
import type { Features } from "./protocol";

type Poster = { postMessage: (message: string) => void };

/** Find and capture the native post function. Null when the page runs without a native host. */
export function captureNativePost(scope: typeof globalThis = globalThis): ((json: string) => void) | null {
  const apply = scope.Reflect.apply;
  const win = scope as unknown as { webkit?: { messageHandlers?: Record<string, Poster> }; mothli?: Poster };
  const handler = win.webkit?.messageHandlers?.mothli ?? win.mothli ?? null;
  const method = handler?.postMessage;
  if (!handler || typeof method !== "function") return null;
  return (json: string) => { apply(method, handler, [json]); };
}

/** What became of a native handler's name on the page's window (`hideNativeHandler`). */
export type HandlerHiding = "absent" | "deleted" | "shadowed" | "shadowed, prototype getter remains" | "kept";

/** After the post function is captured, take the handler off the page's window (reader-view module
 * review, F1): a book frame that calls `parent.mothli.postMessage` or
 * `parent.webkit.messageHandlers.mothli.postMessage` is attributed to the main frame on both
 * platforms, so the module's main-frame check does not stop it. Each name is deleted, or if that
 * does not take, pinned to `undefined` on the window itself. What each platform permits is learned
 * on the device: the result goes to native in a `log` event at boot. The captured function keeps
 * its handler, so the page still posts. A frame's own `mothli` (Android injects one per frame) is
 * not the main frame's: native refuses its posts (`notMainFrame`). */
export function hideNativeHandler(scope: typeof globalThis = globalThis): Record<"mothli" | "webkit", HandlerHiding> {
  const win = scope as unknown as Record<string, unknown>;
  const hide = (name: "mothli" | "webkit"): HandlerHiding => {
    if (!(name in win)) return "absent";
    try { delete win[name]; } catch { /* not configurable */ }
    if (!(name in win)) return "deleted";
    try {
      scope.Object.defineProperty(win, name, { value: undefined, writable: false, configurable: false, enumerable: false });
    } catch { /* not configurable, not writable */ }
    if (win[name] !== undefined) return "kept";
    let proto = scope.Object.getPrototypeOf(win) as object | null;
    for (; proto; proto = scope.Object.getPrototypeOf(proto) as object | null)
      if (scope.Object.getOwnPropertyDescriptor(proto, name)) return "shadowed, prototype getter remains";
    return "shadowed";
  };
  return { mothli: hide("mothli"), webkit: hide("webkit") };
}

/** What the page can do, for `hello` (3.1 rule 9, 5.13). */
export function probeFeatures(scope: typeof globalThis = globalThis): Features {
  let privateFields = false;
  try {
    privateFields = new (class { #x = 1; has(o: object) { return #x in o; } })().has({}) === false;
  } catch {
    privateFields = false;
  }
  const css = (rule: string) => {
    try {
      return typeof CSS !== "undefined" && CSS.supports(rule);
    } catch {
      return false;
    }
  };
  const doc = (scope as { document?: Document }).document as (Document & { caretPositionFromPoint?: unknown; caretRangeFromPoint?: unknown }) | undefined;
  return {
    groupBy: typeof (Object as { groupBy?: unknown }).groupBy === "function" && typeof (Map as { groupBy?: unknown }).groupBy === "function",
    segmenter: typeof (Intl as { Segmenter?: unknown }).Segmenter === "function",
    privateFields,
    containerQueries: css("container-type: size"),
    highlightApi: typeof CSS !== "undefined" && "highlights" in CSS && typeof (scope as { Highlight?: unknown }).Highlight === "function",
    caretFromPoint: typeof doc?.caretPositionFromPoint === "function" || typeof doc?.caretRangeFromPoint === "function",
  };
}

/** Install the channel: capture what it needs, freeze the delivery function, say hello. */
export function installBridge(commit: string, handler: CommandHandler, scope: typeof globalThis = globalThis, { checkOutgoing = false } = {}): PageChannel | null {
  const post = captureNativePost(scope);
  if (!post) return null;
  const hidden = hideNativeHandler(scope);
  const json = scope.JSON;
  const stringify = json.stringify;
  const crypto = scope.crypto;
  const getRandomValues = crypto.getRandomValues;
  const apply = scope.Reflect.apply;
  const channel = new PageChannel({
    post,
    stringify: (value) => apply(stringify, json, [value]) as string,
    randomBytes: (length) => apply(getRandomValues, crypto, [new Uint8Array(length)]) as Uint8Array,
    commit,
    features: probeFeatures(scope),
    checkOutgoing,
  });
  const deliver = (json: unknown) => channel.deliver(json);
  Object.defineProperty(scope, "__mothliDeliver", { value: Object.freeze(deliver), writable: false, configurable: false, enumerable: false });
  channel.start(handler);
  channel.event("log", { level: "info", message: `native handler on the page's window: mothli ${hidden.mothli}, webkit ${hidden.webkit}` });
  return channel;
}
