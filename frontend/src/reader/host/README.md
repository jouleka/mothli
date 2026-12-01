# Reader host (R11)

The mobile apps' book page in a WebView, and the native half that drives it, built from the same
reader code as the web (`reader-webview.md` revision 3, sections 1-3, 7). The core's two halves
(`../core/README.md`) talk here only through the protocol.

| File | Side | What it is |
|---|---|---|
| `protocol.ts` | both | Every message as types and runtime validators, `READER_PROTOCOL` 2.0. No imports, no DOM types: Metro imports this very file. |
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

## Loss and reload in both directions (review S1, S2; protocol 2.1)

Spec 3.1 repairs only page-to-native loss. Here:

* **A lost command** stops every later one at the page (it applies them in `cseq` order). The page
  asks for it again (`resend`, once a gap has stood 300 ms); the client keeps its last 512 commands
  and sends them again, the same strings, which the page applies once. A command still unanswered
  at its deadline is sent again with every later one and given the same time; unanswered then, the
  client rejects it and breaks the instance (`onBroken`: remount the page and restore the book).
* **A lost last page message** has no later message to reveal it: the page sends its
  unacknowledged tail again every 500 ms until native acknowledges it.
* **A page that reloaded without native noticing** says hello as a new instance while the old one
  is live. The client pings the old one: if it answers, the newcomer is refused (it could be
  forged); if it is silent for 1.5 s, the old one is gone and the newcomer is adopted
  (`onInstance`; the host restores the book into it). Native should still call `pageGone()` on
  every process loss it sees; this covers the reloads it does not see.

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
* A book whose loader cannot be hooked by the neutraliser is refused (`core/sanitize.ts`).
* The meta-tag CSP leaves out `frame-ancestors` (browsers ignore it there); the header has it.
* `converted` chunks are 180 KiB of EPUB (240 KiB base64), not 1 MiB, so they fit the 256 KiB page
  message cap (see below).

## The five places revision 3 is wrong, and what was done instead

1. **1.5: `frame-ancestors 'none'` keeps every book from opening in WebKit.** WebKit applies the
   page's `frame-ancestors` to foliate's own `blob:` section frames; with `'none'` the page cannot
   reach them and `open` fails (Playwright WebKit 27.2, header delivered). The web learned this
   already (`vite.config.ts:10-12`, which 1.1 cites). *Instead:* the header says `'self'`.
2. **1.7 against 1.8: `converted` in 1 MiB base64 chunks cannot fit the 256 KiB page message
   cap.** *Instead:* 180 KiB chunks (240 KiB base64), the cap kept (fail closed).
3. **1.8 layer 4: "a book frame can reach the parent's globals but not a closure" does not keep
   the keys safe.** A same-origin frame can replace shared prototypes and builtins
   (`Object.keys`, `RegExp.prototype.test`, `String.prototype.charCodeAt`, a `toJSON` getter on
   `Object.prototype`, `Map.prototype.set`) that the page calls while it handles key-bearing
   messages, and read the key from their arguments. *Instead:* `pageChannel.ts` compares and
   strips the native key with intrinsics captured at load, before any validation; envelopes have
   no prototype and go through the captured `JSON.stringify`; the ring is a prototype-less object.
   `bridge.test.ts` patches 14 builtins in both realms and finds no key. Any new code on the key
   path must keep to captured intrinsics.
4. **7.4 suite 2 (identical request lists for every script) against 3.5 step 3 (anchors wait while
   the page navigates).** For a turn that races the barrier the two paths cannot send the same
   list: the web's step 3 is synchronous, so its end anchor replaces a start anchor still queued
   in the read-frontier reporter (one PUT); the host's step 3 is a round trip, during which the
   reporter sends that start anchor (two PUTs). Same pages, same positions, same anchor at the
   question. *Instead:* the runner gates the race on protocol events (below) and compares a racing
   script by every request but the read-frontier PUTs, byte for byte and in order (so every
   position and every page counted as read is the web's), by the furthest read anchor each path
   sends (the server's frontier is that maximum), by every host read anchor naming a page the web
   reported, and by the barrier property. Every other script is compared byte for byte.
5. **3.2: Start over has no session-side counterpart of `resetPass`.** The web session (moved
   unchanged, 4.3) writes the guard and asks its page for `goTo(0)`. *Instead:* `BridgedPage`
   turns a guard write followed by `goTo(0)` into `resetPass`.

Also open: the 5 s `open` timeout (3.1 rule 6) covers unpacking and placing (W0: 0.4-2.1 s on
simulators); the spec's number is used.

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
