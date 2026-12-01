// @vitest-environment node
/** Taking the native handler off the page's window after boot (reader-view module review, F1), for
 * each shape a platform may give it. What WKWebView and Android WebView actually give is learned on
 * the device, from the `log` event the page sends at boot. */
import { expect, test } from "vitest";
import { captureNativePost, hideNativeHandler } from "./bridge";

const scopeWith = (define: (win: Record<string, unknown>) => void, proto: object = {}) => {
  const win = Object.create(proto) as Record<string, unknown>;
  win.Object = Object;
  win.Reflect = Reflect;
  define(win);
  return win as unknown as typeof globalThis;
};
const poster = (sink: string[]) => ({ postMessage(message: string) { sink.push(message); } });

test("an own, configurable handler (Android's injected object, as far as is known) is deleted; the page still posts", () => {
  const sink: string[] = [];
  const scope = scopeWith((win) => { win.mothli = poster(sink); });
  const post = captureNativePost(scope)!;
  expect(hideNativeHandler(scope)).toEqual({ mothli: "deleted", webkit: "absent" });
  expect((scope as unknown as Record<string, unknown>).mothli).toBeUndefined();
  post("still reaches native");
  expect(sink).toEqual(["still reaches native"]);
});

test("WKWebView's webkit object, own and configurable: deleted, and the captured handler still posts", () => {
  const sink: string[] = [];
  const scope = scopeWith((win) => { win.webkit = { messageHandlers: { mothli: poster(sink) } }; });
  const post = captureNativePost(scope)!;
  expect(hideNativeHandler(scope)).toEqual({ mothli: "absent", webkit: "deleted" });
  post("x");
  expect(sink).toEqual(["x"]);
});

test("a handler on the window's prototype is shadowed, and the result says the prototype's getter remains", () => {
  const sink: string[] = [];
  const handler = poster(sink);
  const proto = {};
  Object.defineProperty(proto, "webkit", { get: () => ({ messageHandlers: { mothli: handler } }), configurable: true });
  const scope = scopeWith(() => {}, proto);
  captureNativePost(scope);
  expect(hideNativeHandler(scope)).toEqual({ mothli: "absent", webkit: "shadowed, prototype getter remains" });
  expect((scope as unknown as Record<string, unknown>).webkit).toBeUndefined();
});

test("an own handler that is neither configurable nor writable is kept, and the result says so", () => {
  const scope = scopeWith((win) => {
    Object.defineProperty(win, "mothli", { value: poster([]), configurable: false, writable: false });
  });
  expect(hideNativeHandler(scope)).toEqual({ mothli: "kept", webkit: "absent" });
});
