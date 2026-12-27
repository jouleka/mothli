# ADR 0069 — A guided first session

Proposed for review, 22 December 2026. Builds on [ADR 0066](0066-a-free-taste-in-one-book.md) (the free
taste) and [ADR 0067](0067-look-up-a-word-or-a-name.md) (looking up a word or a name).

## Why

A new reader met an empty shelf and had to find out alone what Mothli does. There is no tour: each thing is
said once, in the place where it can be done, and nothing covers the page being read.

## What a new reader sees

1. **A first book.** The empty shelf shows three free books: Pride and Prejudice, Frankenstein, Sherlock Holmes.
   One press adds the book as the free library does and opens it at its beginning, without "Already partway
   through?". Shown only where the server has the free library. The shortest first chapter comes first, because the
   free taste begins once it is finished (27 December 2026: about 4,600, 6,800 and 46,400 characters). *Pride and
   Prejudice* was left out while the copy on the server's first source was 25 MB; it is 0.6 MB now. Dracula made
   way: its first piece is a six-line note. Any book nobody has begun opens on the first of its own chapters, as
   the server numbers them, with its cover, notices and contents a page turn back (`firstChapter`,
   `reader/core/placing.ts`); where they share that chapter's file, it starts a page of its own.
2. **A word.** In the reader's footer, where the progress line is: "Double-click any word to see what it means.",
   or "Hold any word…" where there is no mouse. Only in a book that says it is in English, when the
   dictionary answers (`canLookUp`), and on a page where a word can be picked: not on a cover, nor on front matter
   that is in none of the book's pieces. It goes for good when a meaning or a "Who is…?" has been shown, or the
   first chapter ends.
3. **Who's who.** At the end of chapters 1 to 3, while the free taste may be had in this book, Mothli's usual
   note asks "Shall I show you who’s who so far?" instead. The server is asked (`GET /taste`) once for each
   finished chapter until it says yes; the note shows once in a book. A reader who has never answered the notice
   about AI companies gets no answer from it (403), and notes are not made for them, so they are offered it without
   one, once; the Cast asks them that first. After a yes the note may show once more, when there is something to
   see. A reader who said no is not offered it (`mayOfferTaste`, `tasteNote`). It opens the Cast; the reader chooses the
   book there, never by the note. Any other answer, or none within two seconds, leaves the usual note; an
   answer that comes after another chapter was finished leaves none.
4. **Names on the page.** At the top of the first cast with someone in it, once, for every reader.
5. **Things to try.** Under the book on Home: look up a word, see who's who, press a name, save a line, bring
   in a Goodreads list. Only the rows this reader can do now are shown. Done rows are ticked, the others lead
   to where they are done. Pressing a name shows only on the plan or once a book is chosen for the free taste:
   before that no name is marked; nor do the cast's rows show while a hosted server has not said where the
   reader stands. The card is not shown while none of its rows is left to do; only "Hide" ends it for good.

## Rules

- **New** means this device saw the reader's shelf empty. Parts 2 and 5 are only for them; readers from before
  this change see neither.
- **Never two cards.** The first book's invitation is unchanged where the free taste is off, and Things to try
  waits until it is gone. With the taste on offer or running, the invitation is neither shown nor noted as seen:
  it says "with the plan" about what is then free.
- **With `HOSTED_FREE_TASTE` off**, part 3 and the cast's rows do not show and `GET /taste` is not asked.
- **Kept on the device**, for each reader, in one entry of the browser's storage (`mothli.firstSession:`). No
  server change, no analytics, no AI call. Another device may show these things once more.

## Where

The words are in `companion/lines.ts` and the rules, the books and the memory in `companion/firstSession.ts`,
which the apps import. In the page itself (`reader/core`, `reader/host`) only where a new book opens changed.

## Known and left

Turning back from the first chapter into front matter that is in none of the book's pieces, the word hint stays:
the page keeps the last place it knew, and telling the two apart needs a change in `reader/core`.
