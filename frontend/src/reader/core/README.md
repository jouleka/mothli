# Reader core

The reader's page logic without React (`reader-webview.md` 4.3, consistency review R10). It decides
what the reader's place is and what Mothli may know of it. `ReaderPage.tsx` is the web's shell over
it. The mobile apps' WebView host page (R11) will be a second shell.

It was moved out of `ReaderPage.tsx` at `1624976` without changing behaviour. Three tests hold it
to that:

* `ReaderPage.golden.test.tsx`: a byte-identical log of 26 scripted sessions against the original;
* `core/*.test.ts`: the rules through the ports, with recording fakes;
* `core/purity.test.ts`: the import and global rules below.

## Files

| File | Half | What it is |
|---|---|---|
| `ports.ts` | both | Every type the core needs from its host (below). Types only. |
| `session.ts` | host | `ReaderSession`: the reading state, the four reporters, opening (data first, then the engine), the pre-question barrier `prepareReadContext`, Start over, Finish book, the read map, marks. No DOM calls. |
| `relocation.ts` | host | Pure decisions on a relocation: the shared-page rule, the jump guard, the offsets. |
| `placing.ts` | host | Pure: where a book opens (`resumeTarget`). |
| `engine.ts` | page | `ReaderEngine`: everything on foliate's `<foliate-view>` and the book's documents. It opens and lays out the book, turns relocations into anchors, guards links and contents, draws highlights, applies preferences, searches and marks names. |
| `selectionWatch.ts` | page | When a section's selection is reported: at a mouse's `pointerup`, and when any selection, a touch one too, settles (`selectionchange`). |
| `touchCancel.ts` | page | What a touch does to foliate's page: a swipe the system takes over (`touchcancel`) snaps back to the page it began on; a touch that did not move the page does not snap (a tap re-announced the page); no snap runs while a turn is under way (it undid the turn). Through the paginator's public `snap`, `next` and `prev`. |
| `applyRelocation.ts` | host | A relocation's effects, from the plain `Relocation` the page computed (R11). |
| `pagePort.ts` | both | `ReaderPagePort`: the page as the session drives it. Types only (R11). |
| `sanitize.ts` | page | Script neutralisation on foliate's loader hook (spec 1.8 layer 2, R11). |
| `web.ts` | page | The browser's ports: the `api` client, `localStorage`, `pwa/offline`, `window` events and timers, the EPUB download. Only the web imports it. |
| `index.ts` | both | `createReaderCore(ports, bookId, preferences, host)` and re-exports. |

## Lifecycle: one session per book

1. **Create** a session and its engine for one book: `createReaderCore(ports, bookId, …)`.
   * The book id is fixed for the session's life, and no call takes another one.
   * Its reading state (pass, version, the jump guard, the chapter counter) must never reach
     another book's permanent bookmark (pass-2 F4, review S4).
2. **Open** with `session.open(hosted)`, which returns the function that closes it.
   * Only one open at a time: opening an open session throws.
   * After closing, the same session may open its book again. The web does this for "Try again"
     and for a 409 from another reading pass.
3. **The next book gets a new session and engine.**
   * The web does this in two places: `main.tsx` keys `ReaderPage` by book, and `ReaderPage`
     makes a new core whenever its `bookId` differs from the core's.
   * Nothing else needs disposing: closing stops every timer and listener and releases the view.

## Ports (`ports.ts`)

| Port | Synchronous? | Web (`web.ts`) |
|---|---|---|
| `ReaderApi`: the routes the reader calls; optional ones may be absent | promises | the `api` object itself |
| `IsApiFailure`: tells a server answer (`status`) from any other error | yes | `instanceof ApiError` |
| `KeyValueStore`: `getItem`, `setItem`, `removeItem`; may throw | yes | `browserStore` (`localStorage`) |
| `ListableStore`: adds `length` and `key(i)`; only the Notebook's kept replies need it | yes | `browserStore` |
| `PositionOutbox`: `owner()`, `queuePosition`, `flush` | `flush` is a promise | `pwa/offline.ts` |
| `ReaderLifecycle`: page hide, back online, outbox synced, uncaught errors while opening | yes | `window` events |
| `Timers`: the session's own two waits (opening patience 20 s, read-map probe 5 s) | yes | `window.setTimeout` |
| `BookDownload`: the EPUB as a `Blob` | promise | `fetch(api.epubUrl(id))` |
| `ReaderUi`: every change of what the screen shows | yes | `ReaderPage`'s state setters |
| `AnchorSource`: the page anchor at an edge of the page on screen | see below | the engine's synchronous function |

Details:

* **The reporters use the host's global `setTimeout` directly**, not `Timers`:
  * `PositionReporter`, `reporter.ts:60`;
  * `ReadFrontierReporter`, `readFrontier.ts:97`;
  * `ReaderPreferenceSaver`, `readerPreferenceState.ts:135`.

  A host must have the global. Tests drive all of them with fake timers.
* **`AnchorSource` answers in one of two ways:**
  * At once (the web). `prepareReadContext` then takes the anchor with no `await`, so nothing can
    come between the position flush and the anchor.
  * With a promise of `{ anchor, drained }` (mobile, `reader-webview.md` 3.5). The session waits
    for `drained`, meaning the page's earlier relocations have been processed, before the anchor
    is sent (`session.ts:594`).
* **No `Clock` port yet.** `PagesRead` defaults to `Date.now()` (`pagesRead.ts:42`), and local-mode
  marks use `new Date()` and `crypto.randomUUID()` (`readerMarks.ts:37-39`).

## The two halves

**Host-side**, with no DOM calls:

* the core's own files: `session.ts`, `relocation.ts`, `placing.ts`, `ports.ts`;
* the reused modules they run: `reporter.ts`, `readFrontier.ts` (only `ReadFrontierReporter`),
  `pagesRead.ts`, `positionClient.ts`, `readerPreferenceState.ts`, `readerMarks.ts`,
  `lastPassage.ts`, `offset.ts`, `guard.ts`, and foliate's `epubcfi.js` (string parsing only).

`purity.test.ts` bundles this half with esbuild for a neutral platform with no asset loaders, as a
native bundler would see it. It then checks that nothing in the bundle touches `window`,
`localStorage`, `document`, `navigator` or `fetch`, with two exceptions:

* `browserStore.ts`, the web's default store, which the core never uses because it always passes
  its own store;
* one `typeof window`-guarded `matchMedia` in `withAppTheme`.

`session.test.ts` runs the session in plain Node.

**Page-side**, which needs the DOM:

* `engine.ts`;
* the modules it uses:
  * `readerPreferences.ts` (fonts as `?url` imports, book styles, motion);
  * `nameTaps.ts`;
  * `readerPagePress.ts`;
  * `readFrontier.ts`'s `atomAtRange` and `pageAnchor`;
  * `characterScene.ts` (used by the shell's scene lookup);
* foliate.

The page half is built by Vite.

## Already separable

* **Every decision on a relocation is pure data.** Given the chapter at each edge of the page,
  `relocation.ts` decides what is admitted and what is reported. `placing.ts` decides where a book
  opens.
* **The session reaches the outside only through the ports above.** It never imports the engine
  at run time, only its types. It works with any engine that has the `ReaderEngine` methods it
  calls (the tests use a fake).
* **`prepareReadContext` already accepts an anchor source that answers later** (see `AnchorSource`
  above).
* **The pure preference logic is its own module.** `readerPreferenceState.ts` has no asset imports;
  `readerPreferences.ts` re-exports it for the web.

## The split (R11, done)

The two halves now meet only at protocol-shaped seams (`../host/README.md`):

* **Relocations are plain data.** The engine's relocate handler builds a `Relocation`
  (`host/protocol.ts`) and hands it on; its effects (`pagesRead`, the read reporter, the anchors,
  the position, "where you stopped") run in `applyRelocation.ts`, host-side. On the web the engine
  calls it in the same turn, with the same arguments in the same order as before (the golden test
  is unchanged); on mobile `host/bridgedPage.ts` calls it from `relocate` events in `seq` order.
* **The session drives a `ReaderPagePort`** (`pagePort.ts`): `ReaderEngine` in process (the web,
  `createReaderCore`, which still shares one `ReadingState` object, the thin in-process adapter), or
  `BridgedPage` over the protocol (mobile), which mirrors the state writes as `setReadingState`,
  `setHighlights` and `resetPass`.
* **foliate's blank page is not a place** (review M1). A section is laid out with a blank page at
  each end, and foliate shows one while the next section loads. The engine flags that relocation
  (`isBlankPage`, `Relocation.blank`); `applyRelocation` reports, anchors and counts nothing for it,
  and `prepareReadContext` waits for the real page (`BLANK_PAGE_PATIENCE_MS`) or sends nothing.
  The web loads sections from memory and rarely shows it for long; the phones read them through
  the scheme handler, where a close or a question during a slow load saved or answered for the
  start of the chapter just finished.
* **Anchors** answer at once on the web and through the `anchors` request on mobile, waiting while
  the page navigates (`host/page.ts`).
* **`sanitize.ts`** neutralises scripts in the section loader, without moving a node. The mobile
  page always applies it; the web engine does not yet (an owner's one-line choice: wrap `makeBook`
  as `host/page.ts` does).

The list below is the coupling as it was before the split, kept for the record.

## What was coupled before R11, and why

The web runs both halves in one process, so these were direct calls. R11 turned them into the
bridge protocol of `reader-webview.md` section 3.

1. **The engine calls the reporters itself.** `session.open` hands `engine.open` a `PageReporting`
   (`engine.ts:142`, passed at `session.ts:518`). It holds the live `PagesRead` and
   `ReadFrontierReporter` of that open. The relocate handler (`engine.ts:329-387`) then calls:
   * `pagesRead.leave` and `pagesRead.show` (`:331`, `:375`);
   * `readReporter.schedule` (`:373`);
   * `reporting.setAnchors` (`:371`);
   * `reporting.report` (`:386`).

   For R11, the engine should emit a `relocate` event of plain data instead: CFI, section, the
   admitted atom, the start and end anchors, the word count, the page geometry, and the offsets
   from `pageReport`. The session would then make these calls in `seq` order (spec 3.6). That
   moves about 25 lines from `engine.ts` to `session.ts`. The web's order of effects must stay
   the same; the golden test checks it.
2. **Engine and session share one state object.** `createReaderCore` passes `session.state` to
   the engine (`index.ts:20`).
   * The engine reads and writes the guard: `lastAtom`, `maxAtom`, `allowJump` (`relocation.ts`
     `admitInto`, `engine.ts` `followJump` and `goToChapter`).
   * It reads `finished`, `epoch`, `paused`, `marks` and `sectionAtom` (`EngineState`,
     `engine.ts:94`).

   Across a bridge, the session keeps the guard, and the page gets a mirrored `ReadingState`
   through the acknowledged `setReadingState` and `resetPass` commands (spec 3.2 and review 2.1).
3. **The session drives the page directly:**
   * `engine.begin`, `loadFoliate`, `open`, `place`, `ready` and `close` in `open`
     (`session.ts:258`, `:461`, `:518`, `:536`, `:538`, `:576`);
   * `goTo(0)` in Start over (`:778`);
   * `deselect`, `addHighlight` and `deleteHighlight` for marks (`:802`, `:820`, `:886`);
   * `applyPreferences` (`:638`).

   These become commands. The `Promise.all` in `open` starts the foliate modules and the download
   alongside the data (`:461-462`). The web needs that order. On mobile the file comes from the
   page's `RangeFile` (spec 2.3).
4. **`ReaderUi` is shaped like React state** (`ports.ts:131`):
   * Several updates are functions of the previous value (`Update<T>`, `ports.ts:114`): the read
     frontier `:166`, the read map `:198`, `:699`, `:746`, the skipped-chapters offer `:214`, and
     the position merge `:304`, `:667` in `session.ts`.
   * `pageKey` takes a DOM `KeyboardEvent` (`ports.ts:174`).

   A native UI can apply the functions to its own state. Alternatively the session could keep
   those values and send plain ones; that changes no request.
5. **Anchors do not wait while the page is navigating** (spec 3.5 step 3). That belongs to the
   page's side of `anchors` in R11.
6. **Not here:** `sanitize.ts` (spec revision 3, section 1.8) and a `Clock` port.

**Known limits:**

* `guard.ts`'s `arrowPagingBlocked` uses the DOM's `Element` (`guard.ts:20`). The host never calls
  it.
* The core's type-only imports of `api.ts` bring React's types into its type-check through
  `ui/mothliStanding.ts` (review N1). The fix is to move the reader's wire types next to the
  companion's (`companion/wire.ts`) once both branches land. Until then, `api.ts`'s wire types are
  frozen for the companion branch.
* `KeyValueStore` is declared here and in `companion/ports.ts` with the same shape (review N3).
  Keep one after both branches land.

## Bugs found at `1624976`, now fixed

Pinned in `session.test.ts` (now "bugs found at 1624976, now fixed") until the owner decided to fix
them; each test there now asserts the fixed behaviour.

1. **Fixed: a 409 from a new reading pass set the new pass before the old view was torn down.** The
   old view's next page was then reported under the new pass (the reviewer reproduced
   `completed_chapter: 1, position_epoch: 1` reaching the server). Now the session retires the open
   first (`retire` in `session.ts`): its relocations are dropped, its reporters stop and its anchors
   are forgotten before the new pass is taken, on the 409 path and on the offline-sync path alike.
   Host-side, so the mobile session has it too. Tests: "a pass changed under the open view" in
   `session.test.ts`, and two golden scenarios that drive the interleaving through `ReaderPage`.
2. **Fixed: Start over cancelled the pending position before the reset, so a refused reset lost
   that page.** The position is still set aside first (nothing of the old pass may race the reset),
   but `PositionReporter.cancel` now returns what it set aside and `restore` hands it back when the
   server refuses: the Finish book affirmation, the newest page, and a write that was in flight if
   it failed (decided when it settles). Host-side (`reporter.ts`, `session.ts`). Tests: "a reset
   the server refuses" in `session.test.ts`, and a golden scenario.
3. **Fixed: local-mode marks called `crypto.randomUUID` with no fallback**, so saving failed in an
   insecure context (and would in Hermes). `readerMarks.ts` now uses `uuid.ts`, the fallback
   `positionClient.ts` always had, moved there unchanged. Host-side. Still open, the same flaw
   outside the core: `api.ts`'s offline optimistic marks (`optimisticBase`).
