# ADR 0066 — A free taste in one book

**Status:** Proposed for review, 22 December 2026. Amends [ADR 0046](0046-no-free-weeks.md): while
`HOSTED_FREE_TASTE` is on, part of what it puts behind the plan opens for a `new` reader in one book.
Off (the default), ADR 0046 stands whole.

## Decision

A reader who has never had a plan or a gift may see Mothli's cast (search and cards included) and the
story so far, in one book of their choosing, for its first three chapters and never past what they
have read. `ended` readers get nothing and `paying` readers see no change. The chats, Connections, Last
Scene and everything else stay behind the plan, and so does asking for a missing recap. Catch-up
("Catch me up", `POST …/reminder`) opens with the story so far, to the same chapter; its "Last scene"
tab shows the reader's own last-read passage and is not the cast's Last Scene, which stays closed.

- **The book is the reader's word, once.** Only the button "Yes, this book"
  (`POST /api/books/{id}/taste`) chooses it; opening a panel never does. The row in `reader_tastes`
  can be added by the tenant role and never changed or removed, so the first device to ask wins, and
  removing the book gives no second taste. It leaves with the account, and is in the reader's export.
- **A book with nothing to show cannot be chosen.** `GET …/taste` says `open`, `read` (no chapter
  finished), `waiting` (notes being made) or `unavailable` (none, and none coming), and the choice is
  taken only when it is `open`.
- **It promises three chapters, so it must be able to show them.** While notes can still be made for the
  reader, one chapter with notes is enough. Once they cannot (the warm-up's days, chapters or money are
  used up, story memory is off, or the book's work has failed for good; one that failed and can be
  retried starts again when the reader finishes another chapter, so its notes can still be made), it is
  `open` only when the notes reach the taste's last chapter, else `unavailable`. That is known only
  once the reader has finished that chapter: that notes exist past their place, made for another
  reader of the file, is never told (ADR 0044).
- **The third chapter** is counted as the reader's footer counts, without a preface or a family tree;
  a shorter book ends at its last. It is stored as an ordinal, `through`. The server caps both the
  reader's place and the story memory there, on every route the taste opens. Past it the panels go on
  showing those chapters, with the invitation under them.
- **It pays for nothing.** What it shows is already stored, by the warm-up of ADR 0044 and 0046 or by
  another reader of the same file. No route it opens calls a model, reserves money or adds a job, so it
  has no cost ceiling of its own. A book whose notes were never made has no taste to give.
- **AI consent comes first**, as on every Mothli route: before it, nothing is offered or chosen.

The session tells a `new` reader's app `mothli.taste` (`book_id` and `through`, null until chosen)
only while the setting is on. Released apps ignore the key and keep showing the invitation; what they
ask for in the chosen book is answered as on the web.

## Not done

The public pages still say that Mothli needs the plan; they should change if the taste stays on. The
apps offer nothing until a release of their own.
