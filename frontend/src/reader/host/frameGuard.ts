/** What could reach outside the reader without a request native sees, taken out of the reader's
 * windows (review of the reader-view module, S5 and F2).
 *
 * Neither platform's network blocking governs these: `RTCPeerConnection` (a STUN request names any
 * host) and, on Android, `WebSocket` (the reader-view module's probe opened a public `wss`
 * connection under the test page's relaxed CSP; iOS's content rules did block it). Only the CSP
 * stands in their way. As defence in depth for a script that got past the neutraliser and the CSP:
 * - the constructors `WINDOW_NAMES` are deleted and pinned to `undefined` on the window;
 * - `navigator.sendBeacon` and `navigator.serviceWorker` are deleted from `Navigator.prototype` and
 *   pinned to `undefined` on `navigator` (a beacon is a request native's interception should see,
 *   and the custom scheme has no service workers, but the reader needs neither);
 * on the host page's window at boot (`reader.ts`, `import.ts`, `removeOutsideReach`), and in every
 * section frame before any of the book's content runs (`FRAME_GUARD`): the first child of the
 * section's `<head>`, added after neutralising (`sanitize.ts`). It runs as the parser reaches it,
 * then removes itself, so the section's DOM after parsing is the book's and no CFI moves. The
 * page's policy allows it by its hash (`build-reader-host.mjs`). The page uses none of these:
 * books are read with `fetch` from the reader's origin, and zip.js runs on the main thread
 * (`vendor/foliate-js/view.js:33`).
 *
 * What it does not do: a script that runs in a frame can still make a new frame (an `about:blank`
 * iframe needs no `frame-src`) and take any of these from that fresh window; a section without a
 * `<head>` gets no guard (adding one would move the body's CFIs). It only removes the obvious
 * path. The barriers are the neutraliser (nothing of the book runs) and the CSP. */

export const WINDOW_NAMES = [
  "RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel",
  "WebSocket", "WebSocketStream", "WebTransport", "EventSource", "Worker", "SharedWorker",
] as const;
export const NAVIGATOR_NAMES = ["sendBeacon", "serviceWorker"] as const;

const pin = (target: object, name: string) => {
  try { delete (target as Record<string, unknown>)[name]; } catch { /* not configurable */ }
  try { Object.defineProperty(target, name, { value: undefined, writable: false, configurable: false }); } catch { /* already pinned */ }
};

/** Remove them from a window and pin them to `undefined`. */
export function removeOutsideReach(target: Window): void {
  for (const name of WINDOW_NAMES) pin(target, name);
  const proto = (target as unknown as { Navigator?: { prototype: object } }).Navigator?.prototype;
  for (const name of NAVIGATOR_NAMES) {
    if (proto) try { delete (proto as Record<string, unknown>)[name]; } catch { /* not configurable */ }
    if (target.navigator) pin(target.navigator, name);
  }
}

/** The same, as an inline script for a section's `<head>`. It has no `<`, `>` or `&`: it reaches
 * the frame through XMLSerializer, whose escaping of those would not be undone inside a text/html
 * `<script>`, and the CSP hash is over these exact characters. */
export const FRAME_GUARD = "(function(){var w=window,o=Object,i,p,"
  + `n=${JSON.stringify(WINDOW_NAMES)},v=${JSON.stringify(NAVIGATOR_NAMES)};`
  + "function f(t,k){try{delete t[k]}catch(e){}try{o.defineProperty(t,k,{value:void 0,writable:false,configurable:false})}catch(e){}}"
  + "for(i=0;i!==n.length;i+=1){f(w,n[i])}"
  + "p=w.Navigator?w.Navigator.prototype:null;"
  + "for(i=0;i!==v.length;i+=1){if(p){try{delete p[v[i]]}catch(e){}}if(w.navigator){f(w.navigator,v[i])}}"
  + "var s=document.currentScript;if(s){s.remove()}})()";
