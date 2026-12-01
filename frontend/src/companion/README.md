# Companion client core

The rules the app applies around Mothli's answers, in plain TypeScript, so the web and the mobile
apps apply exactly the same ones (consistency review G1 / R12, workstream W2). Mothli itself lives
on the server; this code only decides what is sent before a question, what of a reply may be
shown, how a conversation is kept, and what the reader is told when something fails.

Nothing here imports React, the DOM, `window`, `localStorage`, `fetch`, `crypto` or reads the
clock. The only globals used are standard ES2022 (including `Date.parse`, see below) and the host's
`AbortController`, described structurally in `ports.ts` so no browser types are needed. Everything
else comes in through ports (`ports.ts`). `web.ts` is the browser's side of those ports and is the
only file here that is web-only. `purity.test.ts` (in `npm test`) enforces this: the folder
type-checks with `tsconfig.companion.json` (ES2022 only, no DOM or Node types), and no file but
`web.ts` may import React or code outside the folder, or touch `window`, `document`,
`localStorage`, `sessionStorage`, `navigator` or `fetch`.

## Ports

| Port | What it is | Web |
|---|---|---|
| `KeyValueStore` | `getItem`, `setItem`, `removeItem`; synchronous; any may throw | `localStorage` (`web.ts`) |
| `dropLegacyConversations` (optional, on `BookChatPorts`) | run as each new book session is created, before its draft is read | drops whole conversations older web versions kept in `localStorage`; a host that never had them leaves it out |
| `Clock` | `now()` in ms | `Date.now()` |
| `Ids` | `uuid()` for an exchange on screen | `randomUuid()` (`reader/uuid.ts`: `crypto.randomUUID()` where there is one) |
| `Owner` | who is signed in on this device, asked each time | `activeOfflineOwner()` |
| `IsApiFailure` | tells a server failure (`status`, `code`, `message`) from any other error | `instanceof ApiError` (`ui/companionPause.ts`) |
| `PrepareReadContext` | the reader's pre-question barrier: resolves the read frontier, `null` when the read map is off, or throws | `ReaderPage`'s `prepareReadContext`; mobile `readerSession.prepareReadContext` (reader-webview.md 3.5) |
| `BookChatApi` | `askBookStream?`, `askBook`, `selectionAction`, `bookConversation?`, `clearConversation?` | `api` |
| `HomeChatApi` | `askHome` | `api` |
| `BookEndNoteApi` | `askBookStream?`, `bookConversation?` | `api` |

The web's ports look up their browser objects (`localStorage`, `Date`, `crypto`, `api`'s methods)
when called, so a test mock or spy on those is reached; the port objects themselves are made once
per app.

### What a host must guarantee

- **Synchronous where the type says so.** `KeyValueStore`, `Clock`, `Ids`, `Owner`, `IsApiFailure`
  and the standing and kept-question stores answer at once: a session reads its draft while it is
  created, and the panels read the stores while they draw. A write must be visible to the next
  read. Only the API calls and `PrepareReadContext` return promises.
- **Storage may throw** (full, blocked); the core catches where the web always did, and the kept
  question falls back to this visit's copy. `Owner` may throw only when storage is blocked.
- **API calls**: `onSentence` is called in order, before the call resolves; the call rejects with an
  `ApiFailure` (`Error` with `status`, `code`) for a server answer, anything else for the rest; it
  stops the request when its signal aborts (the server then does not store the reply). A missing
  optional route (`askBookStream`, `bookConversation`, `clearConversation`) means "not offered".
- **`PrepareReadContext`** resolves only after every pending position, page anchor and page read is
  delivered, in the web's order (reader-webview.md 3.5).
- A global `AbortController` (browsers, Node and React Native have one).

## What it guarantees

- **The pre-question sequence** (`bookChat.ts` `sendQuestion`): the barrier first, then
  `askBookStream(book, question, max(bookmark, frontier.available_chapter), frontier)`. No earlier
  conversation is sent. Hosted mode with no frontier or no streamed reply is a failed reply.
- **The reply checks** (`checks.ts`), true means nothing is shown:
  1. `as_of_chapter` past the chapter asked up to;
  2. any citation's `ordinal` past it;
  3. asked with a frontier and `read_frontier.id` is not that frontier's.
  The book-end note makes the same three, up to the frontier's chapter, and also shows nothing for
  insufficient evidence or no words. Local mode adds: a passage reply must cite the picked passage
  (chapter and CFI); a chapter closeout must stay within the chapter counter; "Who was that?"
  drops a cast past the counter and names not from the frontier asked with. Finally
  `exchangeShown`: the server's turns and passage replies always, anything kept only on the
  device while it is within the counter. Stored turns are clamped to the frontier's chapter.
- **The session** (`bookChat.ts`): one per book, reader, reading pass; a new one when any of those
  change or the chapter counter falls, which aborts the reply in flight so the server does not
  store it. Only the unsent draft is stored (`litlet.pip.conversation:<owner>:<book>:<pass>`,
  and only for the reader signed in). The server's copy wins on each load, except a reply that
  arrived less than 5 s before the load began; at most 40 exchanges. `hide` empties the screen
  and ignores the load in progress; Cancel and a new question stop the reply in flight and put
  the typed words back in the box.
- **Error to line** (`errors.ts`, strings in `lines.ts`): the plan (402 `mothli_plan`) shows the
  invitation and keeps the question, never a line; the allowance and busy pauses; 413; 429 cost
  ceiling and other; 502 "cleared against…"; 409; timeout; a reply refused by its checks (its own
  line); everything else. "Retry" is not
  offered at the allowance, the book's usage limit, 413 or a failed clear. The home chat says its
  pauses in the shelf's words, and has its own 503 and generic lines.
- **Stores**: Mothli standing (`standing.ts`), the kept question (`keptQuestion.ts`, one per book
  and one for home, handed out once), and the book-end note's once-per-book mark.

An app makes one standing store, one kept-question store and one `createCompanionErrors` set and
shares them between its panels (the web's are in `ui/mothliStanding.ts`, `ui/keptQuestion.ts`,
`ui/companionPause.ts`).

## Not moved

Only the checks moved for the chapter closeout Mothli opens with, the recap seed and "Who was
that?": their orchestration (`untilNotesReady`, the request-currency guards, the frontier
fallback in `openPeople`) stays in `reader/AskTheBook.tsx` and must be ported by hand.
`AskSession.scrollTop` is the panel's scroll position, kept on the session so reopening the panel
keeps it; a host may ignore it.

## Dates

The only date handling in the core is `Date.parse(turn.created_at ?? "")` in `storedExchanges`
(`bookChat.ts`); a failed parse places the turn at 0. Both servers send Python `isoformat()` in
UTC: `2024-05-01T12:00:00.123456+00:00`, or without the fraction when it is zero. The 6-digit
fraction is outside ECMAScript's date-time format (3 digits), so parsing it relies on the
engine's implementation-defined fallback; V8 accepts it, Hermes is not yet verified.

## Bugs found at 1624976

`fixtures/knownBugs.ts` records them. While one is open, the rows and tests that carry `knownBug`
or its title reproduce it on purpose and are **not the specification**; once fixed, the rows
describe the correct behaviour and the entry names the commit that fixed it.

- **B1, fixed**: a reply that fails a check used to throw a plain `Error` whose line was never
  shown ("I couldn’t get a reply. Try again?" instead). It now throws `ReplyRejected`, and the
  reader sees its line: `UNCHECKED_REPLY`, or `UNCHECKED_PASSAGE` for a passage reply.
- **B2, fixed**: the kept question's in-memory copy was unreachable: storage that refused writes
  lost the question, and an `Owner` that threw made keeping it throw. Now a place whose write was
  refused is read from this visit's copy, and an unreadable `Owner` keeps it under "local".

## Tests and fixtures

The `*.test.ts` files here run in Node with no DOM (`@vitest-environment node`). Their cases are
data in `fixtures/` (plain TypeScript, no test framework), so a mobile suite can replay the same
rows: `replyChecks.ts`, `errorLines.ts`, `sessionRules.ts`, `sequences.ts` (scripted questions and
the exact order of outside calls), `knownBugs.ts`, and `fakePorts.ts` (recording fakes of every
port).
