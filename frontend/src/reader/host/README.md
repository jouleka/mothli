# Reader host (R11)

The mobile apps' book page in a WebView, and the native half that drives it, built from the same
reader code as the web (`reader-webview.md` revision 3, sections 1-3, 7). The core's two halves
(`../core/README.md`) talk here only through the protocol.

| File | Side | What it is |
|---|---|---|
| `protocol.ts` | both | Every message as types and runtime validators, `READER_PROTOCOL` 2.1 (2.1 added `Relocation.blank` and `resend`). No imports, no DOM types: Metro imports this very file. |
| `client.ts` | native | `ReaderHostClient`: handshake and keys, validation, `seq` reorder buffer, acks, replay requests, broken instances, command timeouts, `drainThrough`, the `anchors` source of the barrier. The app supplies a `ReaderTransport`. |
| `bridgedPage.ts` | native | `BridgedPage`: the session's `ReaderPagePort` over the client; `createBridgedReaderSession`; `hostedBookFile`. |
| `pageChannel.ts` | page | `PageChannel`: instance id, `pageKey`, `seq`, the 512-message ring, `cseq` order, the one `init`, watermarks. |
| `bridge.ts` | page | Captures the native post function and intrinsics at boot; defines the frozen `__mothliDeliver`; the `hello` feature probe. |
| `page.ts` | page | `ReaderHostPage`: `ReaderEngine` driven by commands; `navigating`; `anchors`; selection rects, taps, links; read aloud. |
| `rangeFile.ts` | page | The book as a Blob-shaped file read with `fetch` + `Range` (or `readBytes`, iOS's fallback). |
| `speech.ts` | page | The `speechSynthesis` stand-in that turns utterances into `speak` events. |
| `reader.ts` | page | The entry `scripts/build-reader-host.mjs` builds into one HTML file. |

Native code imports `protocol.ts`, `client.ts` and `bridgedPage.ts` (with `core/session.ts`);
`bundle.test.ts` bundles them with esbuild for a neutral platform with no loaders.

## Loss and reload in both directions (review S1, S2; protocol 2.1, 2.2)

Spec 3.1 repairs only page-to-native loss. Here:

* **A lost command** stops every later one at the page (it applies them in `cseq` order). The page
  asks for it again (`resend`, once a gap has stood 300 ms); the client keeps its last 512 commands
  and sends them again, the same strings, which the page applies once. A command still unanswered
  at its deadline is sent again with every later one and given the same time; unanswered then, the
  client rejects it and breaks the instance (`onBroken`: remount the page and restore the book).
* **A lost last page message** has no later message to reveal it: the page sends a message again
  once native has left it unacknowledged for 1 s (`SEQUENCING.tailResendMs`, four acknowledgement
  intervals), and again after each further second, until native acknowledges it. A message only
  waiting for the next `ackThrough` is not sent twice. Re-sending the whole unacknowledged tail every
  500 ms, as at first, made about 50% more page traffic on the Android emulator (reader-view device
  run, 1,000 turns), all dropped by the client as duplicates. `traffic.test.ts`: 584 duplicates in
  1,000 lossless turns before, 0 after.
* **A page that reloaded without native noticing** says hello as a new instance while the old one
  is live. The client pings the old one: if it answers, the newcomer is refused (it could be
  forged); if it is silent for 1.5 s, the old one is gone and the newcomer is adopted
  (`onInstance`; the host restores the book into it). Native should still call `pageGone()` on
  every process loss it sees; this covers the reloads it does not see.

* **A gap at the client** breaks the instance only 2 s after the client's first `replay` request,
  not 2 s after the gap was seen. A gap timer firing a second or more late shows the client's own
  thread stalled; the deadline then starts again, once per gap. Until then, a stall alone broke the
  instance before any replay had been asked for. The break message gives the number of replay
  requests, and whether a stall was forgiven.
* **A message lost each way at once** no longer waits for the tail resend. The page applies
  `replay` and `ackThrough` when they arrive, even behind a missing command, because both are
  idempotent. Held in `cseq` order, native's replay waited for native's lost command, whose `resend`
  waited behind the very page message native was asking for. `gap.test.ts` covers this and the stall.

* **A page message over 256 Ki characters** (`LIMITS.pageMessageChars`, counted as a JavaScript
  string's `length`) is never posted (protocol 2.2; reader-view module review S4). Native drops one
  that long, silently, so the page used to leave a hole in its numbering that no replay could fill.
  The same seq now carries a short message instead. A reply becomes a failed reply with
  `MessageTooLarge`; an event becomes an `error` event (scope `bridge`) naming it, fatal for
  `opened`. Of the real messages, only `opened` can reach that length: its contents table runs to
  about 87 characters an entry, so a book with about 3,000 contents entries or more (a Bible with
  verse-level contents, an encyclopedia) cannot be opened on the phones until `opened` is split
  (open). A `relocate` is at most about 80 Ki characters, `speak` 64 Ki, and search results are
  near 20 Ki in practice; `converted` chunks are sized to fit. Native reports its own refusals
  with `client.nativeRefused({ reason, chars })` (`NativeRefusal` in `protocol.ts`).
  * None of them comes from the page's own code. The page posts only strings, only from the main
    frame, and never a message over the limit.
  * A script in a book frame, however, can post through the main frame's handler, which native
    counts as the main frame (reader-view module review, F1).
  * So no refusal breaks the instance at once. `notMainFrame` is only recorded
    (`stats.refused`), because a frame posting through its own handler reaches nothing.
    `notString` and `tooLong` count as rejected messages toward the per-minute limit, like any junk
    posted through the main frame's handler.
  * `oversize.test.ts` covers each of these.
* **A page message with the right key and a sound envelope but invalid content** (the reader-view
  device re-run: a `relocate` whose `geometry.page` was `null`) no longer leaves a gap. The client
  used to drop it like any rejected message, every replay brought the same bytes again, and the
  instance broke 2 s later with no cause.
  * Now its seq counts as received, and the message is dropped with its validation path
    (`onInvalid`, `stats.invalid`; it still counts as a rejected message).
  * A reply fails its command with `InvalidPageMessage`, and a page request is refused.
  * An event the session cannot go on without (`opened`, `ready`, `converted`, `resend`) breaks
    the instance at once, with that cause. Any other is dropped: a later one supersedes it, or it
    only informs.
  * The envelope is the version, the instance, `seq`, the key, and the kind with its type or id.
    A message without the live page's key, from another instance, or without a sound envelope is
    still simply dropped and counted, and takes no seq. `invalid.test.ts` covers this, including
    forged copies that arrive first.
  * The cause on the device was foliate's paginator with no size yet. Its `page` and `pages` were
    `NaN` or `Infinity` (`floor` and `round` give whole numbers otherwise, never a fraction). The
    engine now treats them as not known (`shownGeometry`, `zeroSize.test.ts`).
* **The page checks its own messages in test builds.** `build-reader-host.mjs --check-outgoing`
  makes the page validate each message it sends with native's validators, and each reply against
  its command. One that fails is sent as a named `error` (or a failed reply) under its seq. The
  golden runner builds the page this way, into `build/golden-reader-host`, and fails on any such
  message. Shipped builds (`build/reader-host`, no flag) do not check; a test build's manifest
  says it is one (`testBuild`).

`lossy.test.ts` runs 200 fixed seeds with 2% loss, 2% duplication and reordering both ways, and
pages that reload unannounced: none wedges.

## Choices where revision 3 is silent (each the fail-closed one)

* `Relocation.cfi` and `.section` may be null (foliate can relocate without them).
* `open.book.transport`: `"fetch"` (default) or `"bridge"`; the spec names both transports, not the switch.
* Native messages may be up to 2 MiB (a 1 MiB `readBytes` piece in base64); page messages stay 256 KiB.
* `HighlightSpec.color` is the mark's colour name; the page maps it to the CSS colour.
* An unconfirmed `goTo` to an `href` or `section` past the next chapter is held by the page's guard
  (`jumpBlocked`, ack `{ held: true }`); a `cfi` target is followed, as the web follows marks,
  citations and search hits, and the guard judges the relocation.
* The `anchors` reply's watermark is the `seq` at reply time (it waits while navigating); other
  acks carry the `seq` before the command was applied (3.1 rule 5).
* `showScene` and `convert` answer `Unsupported` on the reader page (preview and import pages are
  not built here). `init` with a mode other than `reader` is refused.
* `open` places the book on the page from `saved` and `fromChapterStart` (`placing.ts` runs there,
  with the page's spine). The session waits for the read-map probe before the page is asked to
  open (3.4), so the probe's 5 s budget starts after the data arrives, not after unpacking as on the
  web; a slower probe ends as the web's does, with `mapped` false.
* A book whose loader cannot be hooked by the neutraliser is refused (`core/sanitize.ts`). The
  neutraliser is meant to hold without the CSP: the golden runner's hostile book (scripts, handlers,
  `javascript:` URLs, a declarative shadow root in a `text/html` section, escaped and `image-set`
  CSS loads, stylesheet instructions, `data:` frames) runs nothing and loads nothing from outside
  the book with the policy removed, in Chromium and WebKit. CSP inheritance into `blob:` frames on
  WKWebView and Android WebView is for the device runs.
* The meta-tag CSP leaves out `frame-ancestors` (browsers ignore it there); the header has it.
* `converted` chunks are 180 KiB of EPUB (240 KiB base64), not 1 MiB, so they fit the 256 KiB page
  message cap (see below).

## A script in the book that does run (reader-view module review S5, S6, F1, F2)

The neutraliser lets none of a book's script run, and the CSP would stop what it missed. The rest
of this section is for a script that gets past both. **The goal is precise: such a script can send
no data out of the device, can reach no native function, and can silently corrupt nothing the
reader stores** (a forged message still needs the page key, which no frame can reach). **It is not
"cannot break the reader".** A running script can always make the reader unusable in ways no
bridge rule prevents: an endless loop, a frame over the page, exhausted memory, or junk posted
until the client's rejection or flood limit remounts the page. That is a denial of service to
the one reader who opened that book, and it ends when the book is closed.

* **The native handler** is taken off the page's window as soon as the post function is captured
  (`bridge.ts` `hideNativeHandler`). A book frame calling `parent.mothli.postMessage` (Android) or
  `parent.webkit.messageHandlers.mothli.postMessage` (iOS) is attributed to the main frame on both
  platforms, so the module's main-frame check did not stop it (review F1).
  * Each name is deleted. If deleting does not take, it is pinned to `undefined` on the window.
  * The page sends native what happened in a `log` event at boot:
    `native handler on the page's window: mothli deleted, webkit absent` (in jsdom and Playwright).
  * What WKWebView and Android WebView actually allow is for the device run. If either defines the
    name on a prototype, the result says "prototype getter remains": a frame could still call that
    getter on its parent. If either makes it non-configurable and non-writable, it says "kept".
  * The keys hold either way (`bridge.test.ts` posts through a handler kept from before boot).
* **Outside reach without a request native sees.** Neither platform's network blocking governs
  `RTCPeerConnection` (a STUN request can name any host). On Android it does not govern
  `WebSocket` either: the module's probe opened a public `wss` connection under the test page's
  relaxed CSP, while iOS's content rules did block it. Defence in depth, `frameGuard.ts`:
  * `RTCPeerConnection`, `webkitRTCPeerConnection`, `RTCDataChannel`, `WebSocket`,
    `WebSocketStream`, `WebTransport`, `EventSource`, `Worker` and `SharedWorker` are deleted and
    pinned to `undefined` (non-writable, non-configurable).
  * `navigator.sendBeacon` and `navigator.serviceWorker` are deleted from `Navigator.prototype` and
    pinned on `navigator`.
  * A beacon or an event stream is a request native's interception should see. The custom scheme
    has no service workers, and the policy says `worker-src 'none'`. But the reader uses none of
    these: books are read with `fetch` from the reader's origin, and zip.js runs on the main thread.
  * On the host page's window, at boot (`reader.ts`, `import.ts`).
  * In every (X)HTML section, before any of its content runs. The neutraliser puts a tiny script
    first in the section's `<head>`. It runs as the parser reaches it and then removes itself, so
    the DOM after parsing is the book's and no CFI moves. The reader page's policy allows it by
    its hash (`frameGuardHash` in the manifest). Pinning the names on the iframe's initial
    `about:blank` window does not carry over: both engines give the section a new window.
  * The golden runner's hostile book checks it in Chromium and WebKit, with and without the CSP,
    in the `text/html` opening and an XHTML chapter. Every name is `undefined` in the page and in
    every section frame, assignment cannot restore them, the guard is gone from the DOM, and
    `parent.mothli` is `undefined` from the section.
  * **Residual (for the design doc's table):** this removes only the obvious path.
    - A script that runs in a section can make a new frame (`about:blank` needs no `frame-src`) and
      take a working `RTCPeerConnection` or `WebSocket` from it. The hostile book's own `<iframe>`,
      left `about:blank` once its `data:` source is removed, shows this.
    - A section without a `<head>` gets no guard, because adding one would move the body's CFIs.
    - The barriers remain the neutraliser (nothing runs) and the CSP.
* **File inputs.** `<input type="file">` opens the system picker: photos, camera and files. On iOS
  nothing native can stop it, and choosing the camera would end the app, which has no camera usage
  description. The neutraliser now disables every file input and removes `capture`. Attributes
  only: the control is drawn as before, so neither layout nor CFIs move, and the web, which does not
  run the neutraliser, still pages the same. A `<label>` pointing at it opens nothing either.
  * Other form controls are left alone. Text fields, `textarea`, `select`, and the date and colour
    pickers open only the keyboard or a system picker that reveals nothing. Under foliate's
    sandbox (`allow-same-origin allow-scripts`, no `allow-forms`) no form can submit.
  * `contenteditable` is the one worth a follow-up. A reader could type into the book's text, and
    every position after the edit would then be off until the section reloads.

## The five places revision 3 is wrong, and what was done instead

The independent review (`mothli-mobile` `docs/reviews/reader-host-review.md`, section 8) agreed
with all five, with the caveats noted.

1. **1.5: `frame-ancestors 'none'` keeps every book from opening in WebKit.** WebKit applies the
   page's `frame-ancestors` to foliate's own `blob:` section frames; with `'none'` the page cannot
   reach them and `open` fails (Playwright WebKit 27.2, header delivered). The web learned this
   already (`vite.config.ts:10-12`, which 1.1 cites). *Instead:* each platform's header names its
   own origin. On iOS that is `frame-ancestors mothli-reader://reader`. The `'self'` this item first
   chose failed in WKWebView: on the iOS 26.5 simulator, under `mothli-reader://reader`, no book
   opened (foliate could not reach its section frame; `open` went unanswered and the instance broke).
   The reader-view module's device run (`mothli-moth-captures/reader-view/ios/a1-frame-ancestors.*`,
   1 December 2026) tried four forms. `'self'` opened nothing. The origin, the scheme alone
   (`mothli-reader:`) and no directive at all each opened the book. The origin is the narrowest of
   the three: it admits only the reader's own origin, where the scheme admits any host under it and
   no directive admits anyone. `'none'` is ruled out above, so nothing narrower can work. Android's
   header keeps `'self'`, which matches its `https://reader.mothli.invalid` origin and opened as
   built on the API 35 emulator (System WebView 124) in the same run.
2. **1.7 against 1.8: `converted` in 1 MiB base64 chunks cannot fit the 256 KiB page message
   cap.** *Instead:* 180 KiB chunks (240 KiB base64), the cap kept (fail closed). A 3-chunk book
   reassembles to the web converter's bytes in both engines.
3. **1.8 layer 4: "a book frame can reach the parent's globals but not a closure" does not keep
   the keys safe.** A same-origin frame can replace shared prototypes and builtins
   (`Object.keys`, `RegExp.prototype.test`, `String.prototype.charCodeAt`, a `toJSON` getter on
   `Object.prototype`, `Map.prototype.set`) that the page calls while it handles key-bearing
   messages, and read the key from their arguments. *Instead:* `pageChannel.ts` compares and
   strips the native key with intrinsics captured at load, before any validation; envelopes have
   no prototype and go through the captured `JSON.stringify`; the ring is a prototype-less object.
   `bridge.test.ts` patches 14 builtins in both realms and finds no key; the review's real-browser
   tampering found none from the page's code. *Caveat:* the native side must not undo this (below,
   "The transport").
4. **7.4 suite 2 (identical request lists for every script) against 3.5 step 3 (anchors wait while
   the page navigates).** For a turn that races the barrier the two paths cannot send the same
   list: the web's step 3 is synchronous, so its end anchor replaces a start anchor still queued
   in the read-frontier reporter (one PUT); the host's step 3 is a round trip, during which the
   reporter sends that start anchor (two PUTs). *Instead:* the runner gates the race on protocol
   events and compares a racing script by every request but the read-frontier PUTs, byte for byte
   and in order (so every position and every page counted as read is the web's), by the furthest
   read anchor each path sends (the server's frontier is that maximum), by every host read anchor
   naming a page the web reported, and by the barrier property. *Caveat (review S4):* that rule
   applies to racing scripts only; every other script is compared byte for byte.
5. **3.2: Start over has no session-side counterpart of `resetPass`.** The web session (moved
   unchanged, 4.3) wrote the guard and asked its page for `goTo(0)`. *Instead (review S5):*
   `ReaderPagePort.resetPass(epoch)`, called by `startNewPass`; the web's engine implements it as
   `goTo(0)`, `BridgedPage` as the protocol's `resetPass`.

For section 1.8's table of what a hostile book could still do (review N1): a page that holds its
key is trusted, so a compromised page could send any well-formed `relocate`, any
`completedChapter` included, and the session would report it. The server's own checks
(`read_frontier.py`, `read_map.py`) bound what that can claim.

Also open: the 5 s `open` timeout (3.1 rule 6) covers unpacking and placing (W0: 0.4-2.1 s on
simulators); the spec's number is used. And foliate's backward section crossing: it places a
previous section's last page from a provisional layout and re-anchors, announcing intermediate
relocations whose number varies run to run; the read-frontier reporter keeps the furthest anchor
among them (always inside the page shown). Harmless, but timing-dependent on both paths.

## The transport (review S6)

The keys are safe from a book frame only while nothing on the page side touches them through
replaceable JavaScript. The review's real-browser tampering found every captured key in the test
runner's own plumbing (`page.evaluate`, and a JavaScript wrapper standing in for
`webkit.messageHandlers`), none in the page's code. So the native module must:

* deliver to `__mothliDeliver` by evaluating it directly, with the message as a string literal in
  the evaluated source (or as a native argument), and no page-side JavaScript shim in between;
* expose the page-to-native function as the platform's own message handler object
  (`WKScriptMessageHandler` `mothli`, or Android's `addWebMessageListener` object), never a
  JavaScript wrapper around one (react-native-webview's iOS `postMessage` wrapper, for one, calls
  `String()` on the message);
* accept page messages from the main frame only (1.3), and call `pageGone()` on every process loss
  it sees.

## The racing-turn flake, and the blank page it exposed

The golden runner used to drive the reader by wall-clock time. foliate drops a turn asked for while
the previous one is still animating or loading the next section (`#turnPage` returns at once while
`#locked`, `vendor/foliate-js/paginator.js:1077-1088`), so two paths that load sections at different
speeds made different sessions of the same script. The runner now awaits every turn (the host's
`turn` ack, the web's `view.next()`) and gates the race on events: the server holds the turn's
`PUT position`, armed before that turn, until the runner has turned and, on the host, the turn's
relocation has been processed. `--ungated` and `--section-delay` reproduce the old behaviour.

The same experiments showed foliate's blank page between two sections reaching the server as the
reader's place. That was a defect of the reader, not of the runner (review M1): it is fixed in the
core (`core/engine.ts` `isBlankPage`, `Relocation.blank`, `core/applyRelocation.ts`, and the barrier's
wait in `core/session.ts`), and the runner no longer forgives it. The `slow-section-close` script
slows every read of the book on both paths (the host's Range reads, the web's reads of its book in
memory) and closes the book while the blank page is shown; it requires byte equality, no request
naming a blank page (judged from the page geometry, not the engine's flag) and the last real page
as the last position saved. Before the fix it failed on both paths in Chromium, each saving the
chapter's root CFI as the place; after it, it passes.

Open: in WebKit, about 1 run in 10 of `slow-section-close` (5 of 60 at `45f2bb7`: Frankenstein
27/30, Pride and Prejudice 28/30; Chromium 60/60) is not byte-equal, always at the same request:
the opening `PUT read-frontier`. The web path then lays the opening section out once at `pages: 2`
before its real 13- and 12-page layouts, about 20 ms apart. `ReadFrontierReporter`
(`../readFrontier.ts`) keeps the furthest anchor offered within its 350 ms debounce, and that
provisional range ends further on (`…/4/6/1:848`) than the real first page (`…/4/6/1:148`), so the
web sends it. The host page never showed the provisional layout. Atom, quote and prefix are equal, and
those are all the server's `anchor_offset` reads (`read_frontier.py:38-44`), so the frontier stored
is the same; the host's goldens matched in all 60 runs, and no blank page was a place on either path.
Once, in a full run at `ab19c6e` under heavy machine load, it showed in another request: the web's
read-page for the opening page lacked `"skimmed": true`. Its range was the host's; what the web
judged was how long a page of how many words had been on screen, and the provisional layout gives
other words. This is likely the same cause, but its relocations were not captured. The next 10
runs all passed. It is a property of the web reader in WebKit, not of the host. Fixing it would change what the web
reports, so it is left for the web, where a fix belongs; inlining the fonts in the harness, as the
host page does, did not remove it.
