/** WebRTC out of the reader's windows (review of the reader-view module, S5). Neither platform's
 * network blocking nor the page's CSP governs `RTCPeerConnection`: a script in a book that got past
 * the neutraliser and the CSP could open a peer connection (a STUN request names any host) or a
 * data channel. As defence in depth, the names are removed and pinned to `undefined`:
 * - on the host page's window at boot (`reader.ts`, `import.ts`), by `removeWebRtc`;
 * - in every section frame, before any of the book's content runs, by `FRAME_GUARD`: the first
 *   child of the section's `<head>`, added after neutralising (`sanitize.ts`). It runs as the parser
 *   reaches it, then removes itself, so the section's DOM after parsing is the book's own and no CFI
 *   moves. The page's policy allows it by its hash (`build-reader-host.mjs`).
 *
 * What it does not do: a script that runs in a frame can still make a new frame (an `about:blank`
 * iframe needs no `frame-src`) and take `RTCPeerConnection` from that fresh window; a section
 * without a `<head>` gets no guard (adding one would move the body's CFIs). It only removes the
 * obvious path. The barriers are the neutraliser and the CSP. */

export const WEBRTC_NAMES = ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel"] as const;

/** Remove the WebRTC constructors from a window and pin them to `undefined`. */
export function removeWebRtc(target: Window): void {
  for (const name of WEBRTC_NAMES) {
    try { delete (target as unknown as Record<string, unknown>)[name]; } catch { /* not configurable */ }
    try { Object.defineProperty(target, name, { value: undefined, writable: false, configurable: false }); } catch { /* already pinned */ }
  }
}

/** The same, as an inline script for a section's `<head>`. It has no `<`, `>` or `&`: it reaches
 * the frame through XMLSerializer, whose escaping of those would not be undone inside a text/html
 * `<script>`, and the CSP hash is over these exact characters. */
export const FRAME_GUARD = "(function(){var w=window,n=[\"RTCPeerConnection\",\"webkitRTCPeerConnection\",\"RTCDataChannel\"],i;"
  + "for(i=0;i!==3;i+=1){try{delete w[n[i]]}catch(e){}"
  + "try{Object.defineProperty(w,n[i],{value:void 0,writable:false,configurable:false})}catch(e){}}"
  + "var s=document.currentScript;if(s){s.remove()}})()";
