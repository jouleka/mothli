# ADR 0062 — The free catalogue's passage index, built ahead and kept

**Status:** Proposed (2026-12-15). Accepted when merged, with the owner's answers to the questions
at the end. Amends ADR 0060 sections 10 (who builds a set) and 12 (when a set is erased) for the
sets this record's command keeps, and nothing else of it: the safety rule, the door and the shelf,
the roles and grants, the "no text, no words" rule and the whole-or-absent chapters stay exactly as
ADR 0060 decided them. Local mode does not change.

File references are to the branch `feat/prebuilt-free-book-indexes`, on top of `main` at
53360363. The production figures were read on the live server and handed to this record; they
were not measured again for it.

## In plain words

**What is wrong.** The passage index (ADR 0060) lets Mothli find, by meaning, the parts of a book a
reader has already read. Today it is built as readers read: two chapters past the furthest chapter
anyone holding that file has reached. A reader who adds a free book and asks about it at once, or
jumps to chapter 30, gets today's word search until the worker has caught up; and each new reader
of a popular book starts that wait over if the set was erased after its last holder left.

**What this record decides.** The owner decided to build the **complete** index (every chapter of
the book proper) of the free catalogue's **560 most-read books** ahead of any reader, most popular
first, and to **keep** those indexes for good. A reader who adds one of those books is served it
from their first question, for whatever they have read, wherever they are in the book. It costs no
model fees: the embedding model runs on our own server's processor.

It is a command the operator runs by hand, a night at a time, in a one-off container. For each book
it downloads that one EPUB from Project Gutenberg (its mirror first, a pause of 10 seconds between
downloads, one at a time, a User-Agent that says what it is), works out the file's fingerprints
exactly as a reader's import does, builds the index with exactly the code a reader's run uses, and
then **drops the file**: nothing of the book's bytes or text is kept, only positions and numbers,
as for every index.

**What does not change.** A reader is still offered only passages they have read in full, through
the same two database functions. A kept index holds no text and no words. A reader's own index run
for such a book finds it complete and does nothing. Uploads and every other book are indexed and
erased exactly as before.

**What the owner decides** (end of this record): the privacy and terms pages' sentence, which today
promises that an index "is deleted 30 days after nobody has the file any more"; that is no longer
true for these books. A replacement sentence is proposed; this record does not change the pages.

## Context

- **A catalogue add is a fetch of one fixed file.** `add_entry` (`backend/app/hosted/tenant/classics.py`)
  fetches one entry's EPUB with `_download`: `fetch_classic` (`backend/app/classics.py`) on
  `_DOWNLOAD_URLS` (the mirror `gutenberg.pglaf.org`, then `www.gutenberg.org`), HTTPS to
  `_ALLOWED_HOSTS` only, redirects followed within them, the upload limit
  (`EPUB_MAX_UPLOAD_BYTES`, 128 MB) read as it streams, an 80-second deadline of which the mirror
  gets 40. The file goes to `store_epub` (`backend/app/hosted/tenant/api.py`), which segments it and
  computes `file_hash` (SHA-256 of the bytes) and `split_hash` (`split_hash_of`, which leaves the
  book id out, so two imports of one file agree).
- **Verified on the live system** (handed to this record): three readers added the same catalogue
  book between 25 November and 14 December 2026 and all got the byte-identical file, one
  `file_hash`. So a set built from a fresh fetch matches what the next reader receives, as long as
  Project Gutenberg has not regenerated that file in between.
- **The live index** took about 7 minutes of one core for 81 chapters. The server has 2 vCPUs and
  7.9 GB of memory shared with other projects; the worker container is limited to 1 CPU and 1 GiB,
  and loading the model takes about 400 MB, so a second model inside the worker container could run
  it out of memory.
- **The catalogue's order.** `rows_on_offer` gives the rows on offer under
  `CLASSICS_MIN_YEARS_SINCE_DEATH`, most downloaded first; the front page's first shelf, "Most read
  right now", takes those with a genre (`_front_rows`: "reference works top the download counts").
  There is no language setting: every language in the catalogue is on offer.

## Decision

### 1. Which books, in which order

`catalogue_order(min_years_since_death, limit)` in
`backend/app/hosted/companion/passage_prebuild.py`: the rows of `rows_on_offer` under the server's
own `CLASSICS_MIN_YEARS_SINCE_DEATH`, in that order, **keeping those with at least one genre**,
exactly as the "Most read right now" shelf is drawn, each as `find_classic` returns it (the entry a
reader's add fetches). The first `--limit` (560 by default). The front page's first 14 books are
therefore the first 14 built. A book the public-domain rule keeps from readers is never taken;
with `CLASSICS_ENABLED` off the command refuses to run. A file larger than the upload limit is
refused as it streams, as a reader's add refuses it; a file a reader's import would refuse (DRM, no
chapters of the book, unreadable) is skipped; and so is a file whose segmentation trips one of the
gates under which a reader's copy is never served (`HostedBookSource`, "coverage gap", "anchor
resolution"), since its index could never be used. Each of these is remembered (section 4), so the
next run does not download the file again to find the same thing.

### 2. How it fetches

Through the reader's add's own `_download`, unchanged but for the User-Agent, which is a new
keyword argument: `Mothli-index (catalogue passage index, one download at a time)` instead of
`Mothli-reader (reader-initiated single download)`. It names no person and gives no contact. One
download at a time, the next starting `--pause-seconds` (10 by default) after the last one ended.
Same hosts, mirror first, same size limit, same deadlines, no proxy from the environment. The
pause follows a failed download as well as a good one. Unless `--recheck` is given (section 5),
**no book is fetched again** whose kept sets are all complete, whose kept set another run is
building or failed on a window within the day, or that the command could not build lately
(section 4, "Books not built"); so a run with nothing new to build downloads nothing.

### 3. The same key and the same rows as a reader's copy

- **The key.** The segmentation is worked out by `segment_epub` and both fingerprints by
  `epub_fingerprints`, factored out of `store_epub`; `store_epub` now calls them, and so does the
  command. `store_epub` answers every file exactly as before (the same status, message and
  exception chain for DRM, no body chapters and an unreadable file; the hashing is outside the
  `try`, as it was, so it can raise nothing new into those answers, and now runs in a thread, off
  the event loop, which changes no answer). A test builds a set by a
  reader's runs and by the command from the same file and finds the same key and the same rows,
  numbers included.
- **The rows.** The worker's build loop (windows of each chapter's text with spaces collapsed,
  `embedding_text(title, window)` one window at a time, batches of `RENEW_EVERY` each stored in one
  transaction that checks and renews the hold, the chapter's row with its last batch) is factored
  out as `store_chapters` in `passage_index.py`; the reader's run calls it with its 60-second limit
  and the command with its own deadline. The set is found or made, held (`building_token`) and
  released with the worker repository's own methods, under the notes account; the set is found by
  the file's two fingerprints (`passage_set_for_file`) instead of a reader's book, and no reader's
  day guard counts it. The model is loaded as the worker loads it (`embedder_for(settings, "index")`:
  `PASSAGE_MODEL`, `PASSAGE_INDEX_THREADS`, the image's checked model files, `ORT_DISABLE_TELEMETRY`
  set before the runtime is imported) and must be the configured one.
- **Nothing of the book is kept.** The file is dropped as soon as it is segmented; the chapters'
  text lives in the process only while its windows are embedded. Nothing is written to disk or to
  object storage, and no `books` or `book_search_documents` row is made. The progress lines carry
  the catalogue number and counts only, no title and no text.

### 4. Kept, permanently

Migration `0061_passage_sets_kept.sql` adds two columns to `passage_sets`: `kept_for`, the
catalogue book the set was built for in the form a shelved copy already uses (`books.source_kind`,
`gutenberg:<number>`, checked by pattern), and `kept_since`, when it was first kept (both or
neither). The command marks the set kept when it takes the hold, before building, so a run cut
short does not leave its work to be erased.

The daily purge (`backend/app/hosted/purge.py`) **never marks and never erases a kept set**, of
this model or any other, at 30 days or later; one condition, `kept_since IS NULL`, is added to its
marking and erasing statements. Everything else it does is unchanged: other sets are marked,
cleared and erased exactly as before, and its printed line is the same. Keeping a set also clears
a "no holder since" mark it may have had, so a kept set is never counted as waiting.

**Books not built.** The same migration adds `passage_prebuild_skips`: one row per catalogue book
the command could not build, its catalogue number (same pattern), a reason from a fixed list
(`too_large`, `unavailable`, `drm`, `no_body`, `unreadable`, `gated`, `no_content`, `busy`,
`failed_window`, `other_number`, `internal`) and when. No text, no reader, no owner: a service
table like `identity_sweep`, row-level security forced with no policy. `run` does not fetch such a
book again for a while, by reason (`SKIP_FOR`: a day for `busy` and `failed_window`, a week for
`unavailable` and `internal`, 30 days for the rest, which are properties of the file), or until
`--recheck`; `status` lists them; a book later built is taken off the list. Chosen over a `--skip`
flag and a printed list because the operator should not have to carry a list from night to night,
and a 503 from the mirror one night should not cost every later night a download.

**Grants.** The command runs as the worker role, which already holds `UPDATE` on `passage_sets`
(ADR 0060 gave it the hold, `ready_at` and `failed_at`), so it writes the two columns with no new
privilege. The purge role reads them with the `SELECT` it holds and may update neither: its column
grant stays `no_holder_since` alone, and a test shows it refused. The worker role is given
`SELECT, INSERT, UPDATE, DELETE` on `passage_prebuild_skips` (`WORKER_TABLE_PRIVILEGES`, so the
deploy's role script grants it and the worker's startup check expects it); no other role holds
anything on it, and a test shows the tenant and purge roles refused. The tenant role still holds
nothing on any index table.

**The door is untouched.** `passage_door` and `passage_shelf` do not read the new columns. A kept
set is served exactly as any set: only to a reader whose own live book has that file and split,
and by the door only for windows wholly inside that reader's read map. A kept set nobody holds is
served to nobody.

**Why permanently.** These are the books readers are most likely to add, so the set will almost
always be wanted again; rebuilding a whole book costs minutes of the server's one spare core, while
keeping it costs well under a megabyte of numbers; and the index holds no text and no words, built
from a public-domain file Project Gutenberg itself publishes, not from any reader's upload.

### 5. When Project Gutenberg changes a file

Project Gutenberg sometimes regenerates a book's EPUB. Then the next reader's copy has another
`file_hash`, and the kept set no longer matches it: that reader gets today's behaviour (built as
they read), nothing worse. `run --recheck` fetches every book again, including those already kept,
and compares: an unchanged file is left alone; a changed one gets its new set built and kept, and
once it is complete every other set kept for that book loses its mark
(`settle_kept_passage_sets`). From then on the old set is an ordinary set: held as long as any
reader holds the old file, then erased 30 days after the last one lets it go (at once if it is of
another model or window version). Two kept sets exist for one book while the new one is being
built (a run finds the unfinished one and goes on with it), and after a run stopped in the moment
between marking the new set ready and taking the mark off the old one: the next run finds two
complete kept sets, keeps the newer, hands the older to the purge's ordinary rules, and fetches
nothing.

The same rule covers a new `PASSAGE_MODEL` or window version: the old model's kept sets stay kept
(the purge never erases a kept set, even as "another model's") until a run with the new model has
built and kept each book's new set, which takes the mark off the old one; the purge then erases it.

**When Mothli changes how books are split.** A kept set records the chapters as the code that
built it split the book. A deploy that changes how books are split into chapters, or which
chapters count as the book proper (`is_content`), can leave a kept set short of a chapter or
holding one no longer counted, and a complete set is no longer extended by a reader's run
(section 7). `status` cannot tell whether a kept set still matches the current code without
fetching and splitting each file again, so it does not try. Instead: **after any such deploy, run
`run --recheck`**, which fetches every book, rebuilds what no longer matches (a changed split is a
new `split_hash`, so a new set, kept in place of the old) and also retries the books remembered as
not built, whose reasons may no longer hold. After a model or window-version change a plain `run`
builds every book again (no kept set of the new model exists yet); `--recheck` does no harm then.

### 6. The command, and its footprint

```
python -m app.hosted.companion.passage_prebuild run [--limit 560] [--pause-seconds 10]
                                                    [--max-books N] [--max-minutes N] [--recheck]
python -m app.hosted.companion.passage_prebuild status [--limit 560]
python -m app.hosted.companion.passage_prebuild unkeep (--all | --book NUMBER)
```

A module of the `app` package, so the image needs no change. Every subcommand needs hosted mode
and `HOSTED_WORKER_DSN` to be the worker role (its startup check); `run` alone also needs
`HOSTED_PASSAGE_INDEX` and `CLASSICS_ENABLED` on, so that `status` and `unkeep` still work after
the index is turned off (that is when `unkeep` is wanted). One run at a time: `run` takes a
PostgreSQL session advisory lock (`pg_try_advisory_lock`, a fixed key of its own, on a connection
it holds for the whole run; any role may take one, so no grant), and a second `run` started
meanwhile prints that one is under way and exits 1 without loading the model. It is
run in a one-off container of the worker service (`docker compose run --no-deps worker ...`), which
has the worker's settings, its database role, the outbound network and the worker's limits (1 CPU,
1 GiB), and never inside the running worker. It adds 10 to its own niceness so the web and the
worker come first for the processor, and builds with `PASSAGE_INDEX_THREADS` (1).

- **Skips and resumes.** A book whose kept sets for this model and window version are all complete
  is skipped without a fetch; so is one whose kept set is held by another run or failed within the
  day, and one remembered as not built (section 4). A set made by readers' runs (partly or wholly)
  is used as it is: the command builds only the missing chapters, and keeps it. A set held by a
  reader's run at that moment is skipped for this run (and remembered for a day).
- **Failures.** A book that fails in a way not foreseen (any exception) is counted as
  `failed (internal (ClassName))`, the exception's class only and never its message, remembered,
  and the run goes on with the next book. A database that cannot be reached (connection refused or
  lost, the server shutting down) ends the run at once with its summary, since every later book
  would fail the same way; other database errors (a lock timeout) fail that book only. Exit code
  0 when nothing failed, 1 when a book failed or the database could not be reached, 143 when
  stopped by SIGTERM or Ctrl-C.
- **Stops cleanly.** `--max-minutes` ends the run between two batches of windows; `--max-books`
  after that many downloads. SIGTERM (or Ctrl-C) stops it where it is: the set it was building is
  let go at once, and the summary printed. Whatever stops it, a chapter is whole or absent to
  every reader, because a chapter's row is written in the same transaction as its last windows
  (ADR 0060 section 10); even a hard kill leaves at most the set's hold, which runs out after 5
  minutes. Run again, it fetches that book again and builds only what is missing.
- **Says what it did.** One line per book, `12/560 gutenberg:1342: built (61 chapters, 512 windows
  embedded) in 371 s`, and a summary: built, already there, partly built, skipped and failed, each
  with its reasons, the downloads made and the minutes taken. No title and no text.
- **No new settings.** Its options are command-line flags; nothing is added to `config.py`,
  `.env.example` or `deploy/app.env.example`.

### 7. A reader's own run, for a book built ahead

Before this record, a reader's `passage_index` run for a book whose set was complete read and
verified the reader's file (download, decrypt, parse) and only then found nothing missing. It now
ends as soon as it sees the set is complete (`ready_at` set and `failed_at` not): no file read, no
model loaded, nothing written, no next run asked for. A set also marked failed goes on as before.
One real difference: before, a complete set was extended by a reader's run if the rule for which
chapters are the book proper later counted a chapter it lacks; now it is not. `run --recheck`
after such a change rebuilds the kept sets (section 5); a set built by readers alone keeps its
chapters, as a set built before the change.

## Resource cost (estimates from the figures above, not measured for this record)

- **Processor.** At the live rate (7 minutes of one core for 81 chapters, about 5 seconds a
  chapter), a 40-chapter novel takes about 3.5 minutes and a long one (300 chapters) about 25. Over
  560 books, **roughly 30 to 65 hours of one core**, about 4 to 8 nights of 8 hours. The server
  keeps its other core for the web and the database meanwhile.
- **Memory.** The one-off container holds the model (about 400 MB on Linux, ADR 0060 section 8), one
  book's file (at most 128 MB; most are a few MB) while it is segmented, and that book's text while
  it is embedded: inside the 1 GiB it is given. It adds that to the server's use while it runs
  (about 4.9 GB is free).
- **Network.** One request per book (two when the mirror does not have it), 560 files: of the order
  of a gigabyte in all, spread over the nights by the 10-second pause (560 pauses are about 1.6
  hours). A run with nothing new to build downloads nothing.
- **Database.** ADR 0060 section 4 puts a 400-window book at 0.25–0.4 MB of rows; 560 books, many
  longer, **about 150–400 MB**, against 36 MB today. The nightly backup grows by about as much
  (kept 14 nights). The door reads only the sets of the asking reader's own books, so these rows
  are not read for anyone who does not hold the file.

## Consequences

- A reader who adds one of the 560 books is served the index from their first question, for
  whatever they have read, in any chapter.
- The index of those books is kept for good, held by the notes account, served to nobody who does
  not hold the file. The privacy page's sentence about the index is no longer true for them (see
  the questions).
- One more operator command, run by hand. No new job kind, no scheduler, no new role, no change to
  the image or to the door; one small table the worker role alone holds (section 4).
- A regenerated file at Project Gutenberg makes its kept set stop matching until the next
  `--recheck`; the reader then gets today's behaviour.
- Project Gutenberg receives up to 560 downloads per full run, one at a time, 10 seconds apart,
  from a User-Agent that says what it is.

## What this record could not verify

1. Anything on the server: the build's speed and memory there, the database's growth, and whether
   `docker compose run` applies the worker service's `deploy.resources.limits` to the one-off
   container on the server's Compose version. It was checked locally on Docker Compose v5.5.0 with
   a service of the same `deploy.resources.limits` and `restart: unless-stopped`: the container
   `run -d --no-deps` made had 1 CPU and 1 GiB and no restart policy. The runbook checks with
   `docker stats` and gives the `docker update` command if the server's version differs.
2. How often Project Gutenberg regenerates the EPUBs of popular books, so how quickly kept sets go
   stale without `--recheck`.
3. The size of the 560 files and the number of chapters in them: the catalogue records the size of
   the plain text only (`kb`), not of the EPUB, and not its chapters.
4. No real fetch was made: every test uses an in-memory source, as the free library's tests do.
   So it is not known whether the mirror and the main site ever serve different bytes for one
   book. If they do, a set built from the mirror's file would not match a reader whose add fell
   back to the main site (another `file_hash`): that reader gets today's behaviour, built as they
   read, nothing worse.
5. The Postgres tests ran on a local pgvector/pg16 container, not on the server's PostgreSQL 16.14
   with pgvector 0.8.5.

## Questions for the owner

1. **The privacy and terms pages** (`frontend/src/public/legal.tsx`, `SHARED_INDEX`, shown on both)
   say the index "is deleted 30 days after nobody has the file any more". For the catalogue's kept
   books that is no longer true once the command has run. Proposed replacement for the last
   sentence of `SHARED_INDEX`, to approve before the first run:
   "It holds no text of the book and no list of its words. It is deleted 30 days after nobody has
   the file any more, except for the most-read books of Mothli's free library, whose index Mothli
   builds ahead from Project Gutenberg's own files and keeps." (and `UPDATED` moved). **Recommended:
   approve, and deploy it before or with the first run.**
2. **How politely.** 10 seconds between downloads, one at a time, the User-Agent above with no
   contact. **Recommended: as is.** Project Gutenberg asks automated tools to use a mirror and not
   to crawl; this is 560 files named by number, mirror first.
3. **How often to `--recheck`.** **Recommended: once a month**, a night's run; it fetches all 560
   again (about a gigabyte), builds only changed files.
4. **The order.** The front page's "Most read right now" order (most downloaded, with a genre),
   which leaves out reference works and dictionaries. **Recommended: as is.**
5. **Books that leave the catalogue's offer** (a stricter `CLASSICS_MIN_YEARS_SINCE_DEATH`, a
   catalogue update) keep their kept sets until `unkeep --book N`. **Recommended: as is**; the
   runbook says how to undo.

## Steps

One pull request: `backend/app/hosted/companion/passage_prebuild.py` (new: the command),
`backend/app/hosted/companion/passage_index.py` (`store_chapters` shared; a complete set ends a
reader's run at once), `backend/app/hosted/passage_sets.py` (`passage_set_for_file`, the kept-set
methods), `backend/app/hosted/tenant/api.py` (`segment_epub`), `backend/app/hosted/tenant/classics.py`
(the User-Agent argument), `backend/app/hosted/companion/source.py` (`gated`),
`backend/app/hosted/purge.py` (never a kept set), `backend/app/hosted/tenant/grants.py` (comments),
`backend/app/hosted/schema/0061_passage_sets_kept.sql`,
`backend/scripts/rollback_0061_passage_sets_kept.sql`, runbook section 4q, and tests
(`test_passage_prebuild.py`, `test_passage_prebuild_postgres.py`,
`test_passage_prebuild_migration_postgres.py`). **Deploy (owner):** the code with migration 0061,
`HOSTED_PASSAGE_INDEX` already on; then the legal sentence; then the first night's run.

## Built on

(Added when merged.)
