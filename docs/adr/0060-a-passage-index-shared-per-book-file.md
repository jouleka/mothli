# ADR 0060 — A passage index, built once per book file

**Status:** Proposed (2026-12-14), amended the same day with the lead's decisions (below). Accepted
when merged, with the owner's answers to the questions at the end. Amends ADR 0042 section 8
("hosted publishes no passages and no vectors"). Leaves ADR 0044 (story memory, the door)
unchanged and copies its pattern. Local mode does not change.

File and line references are to `main` at bfefeae8 (PR #235) unless a line says otherwise; the
amendment was made on `main` at 7afb086d (PR #237), which moved `config.py`, `app.env.example`,
`purge.py`, `export.py` and `grants.py` by a few lines. The production numbers are the ones read on
14 December 2026 and handed to this record. The model measurements are in the separate bench report
(`personal-work/mothli-fixes-report/search/bench/REPORT.md`, with its reviewer's check in section 8).

## The lead's decisions (14 December 2026)

These override anything below that was written before them; the sections have been brought in line.

1. **The model.** `Snowflake/snowflake-arctic-embed-m-v2.0`, the publisher's `onnx/model_int8.onnx`
   (Apache-2.0), is the default. `intfloat/multilingual-e5-small`,
   `onnx/model_qint8_avx512_vnni.onnx` (MIT), is a supported alternative on the same code path. Each
   is one entry of a small registry chosen by `PASSAGE_MODEL` (section 8).
2. **How it is run** (bench report sections 4 and 5; this is what makes it fit a 1 GiB container):
   SentencePiece for the words, not `tokenizer.json`; the weights saved in ONNX's "external data"
   form so the runtime maps the file instead of copying it; one window at a time; a configurable
   number of threads (1 for building, 2 for a question); for arctic-m2 only the first 256 of its 768
   numbers are kept, scaled back to length one; e5-small keeps its 384.
3. **No text and no word lists in the shared index.** The index holds positions and numbers only.
   The door ranks by meaning alone, among the windows wholly inside the reader's read map. Fusing
   with a word rank halved the gain on reworded questions in the bench (section 4, item 6 there);
   today's Python word search already finds exact wording.
4. **The order of hits in a book's reply** (step 5; revised the same day after measuring it): the
   index's three closest windows first, then the four recent-reading windows, then the index's
   other hits (at most six index hits in all). The number of meaning hits `retrieve_ask_sources`
   reads becomes a parameter whose default stays 6; hosted passes 10. The first version put all
   four recent windows first; measured through the product's own code it left recall at 6 for
   answers in earlier chapters at 0.11 (section 7, "Is that enough?").
5. **The owner's questions 1 and 2** are answered with the recommendations, marked "assumed, owner
   to confirm before the first deploy" (end of this record). Question 2 was then decided by the
   owner the other way (item 9).
6. **Production facts confirmed** (they replace three items of "What this record could not
   verify"): every live reader book has its stored text and both fingerprints; the worker is
   running; the newest migration on the server is 56. PostgreSQL 16 with pgvector 0.8.5.
7. **A set still building serves the chapters it has finished** (added later the same day). With
   many new files queued at once, a set can take hours to finish, and readers mostly have its early
   chapters read, which are built first. So the door and the shelf use every set not marked failed,
   ready or not, but only its chapters that have their `passage_chapters` row; a chapter's row is
   written in the same transaction as the last of its windows, so a half-written chapter is never
   seen. The safety rule does not change. Runs stay short (60 seconds) and ask for their next run, so many
   books take turns.
8. **Built only as far as readers have read** (added later the same day). The door can only ever
   return wholly read windows, so windows of chapters nobody has reached are wasted work, and most
   books are never finished. Like story memory, the index runs a little ahead of the reader: a run
   builds content chapters in order up to the furthest chapter the asking reader has anything read
   in, plus two (`FRONTIER_AHEAD`), and stops there. A new book costs seconds to a minute, not
   minutes (section 10).
9. **A file nobody holds keeps its index 30 days** (the owner's decision on question 2, 14
   December 2026). The daily purge marks a set when it first finds nobody holding the file, as it
   marks an edition, clears the mark when a holder is back, and erases the set when the mark is
   30 days old. A reader who removes a book and adds it back the next week is served what was
   built at once, and nothing is built again; 30 days is what the privacy page already promises
   for story notes. Sets of another model or window version still go at the next run (section
   12).

## In plain words

**What is wrong.** When a reader asks Mothli something, Mothli has to find the right pages in what
they have read. Today it only matches **words**. If the question uses other words than the book
("why is she so cold to him?" when the book says "haughty" and "disdain"), Mothli finds nothing useful
and answers from whatever was read last. Measured on 236 questions: today's search puts the right
passage in its first ten for 55% of questions, and for 14% of reworded ones. On the home screen it
is worse. For each reply Mothli opens **every** book file on the shelf (download, decrypt, cut into
chapters). Then it takes text from only six books, and those six are the **oldest-added**, not the
ones the question is about.

**What this record proposes.** For each book file, the server cuts the book into the same
1,500-character passages it already uses and works out, once, the **meaning** of each passage: a
short list of numbers (a "vector") made by a small open-source model that runs on our own server's
processor. No AI company is called and nothing is paid per use. The index keeps no text of the book
and no list of its words: only where each passage starts and ends, and its numbers.

As with story memory, this is done **once per identical book file** and shared by everyone who has
that file. When a reader asks something, **one database query** finds the passages closest in
meaning to the question, **among the passages this reader has read in full, and no others**. The
database itself enforces that limit, through a guarded function like story memory's "door". The
passage's text then comes from the reader's own copy of the book, never from the shared index, and
it is checked once more against what they have read before any model sees it. Measured on the same
questions with today's search kept as it is and the index's hits added: 72–73% in the first ten,
and 50% of the reworded ones.

Used in two places:

1. **The chat inside a book**: the best-matching read passages join what today's word match finds.
2. **The home-screen chat**: the books that best match the question supply the text, instead of
   the six oldest. Mothli also stops opening every file on the shelf.

**What does not change.** What a reader is shown, the sentence checks, story memory, the
names-first ordering of passages, and local mode. With the new switches off, or for a book whose
index has no finished chapter yet, every reply is built exactly as today.

**What the owner decides** (end of this record): the wording for the privacy page and the deploys;
and to confirm the answer assumed here (no text of the book in the shared index). The owner has
decided the other question: the index of a file nobody holds is kept 30 days, as its notes are.

## Words used here

- **Window**: one passage of the book, about 1,500 characters, overlapping the next by about 250
  (`backend/app/retrieval_passages.py:14-15,24-39`). Offsets count characters of the chapter's text
  with its spaces collapsed (`normalize_source`, `:20-21`). The read map uses the same count
  (`backend/app/read_map.py:65-75`, `backend/app/read_frontier.py:38-44`).
- **Read map**: for each chapter, the stretches of characters this reader has read
  (`read_ranges`, migration `backend/app/hosted/schema/0018_companion_read_map.sql:2-19`). Skimmed
  pages are kept elsewhere and are never in it (`:21-37`).
- **Set**: the index of one book file: one row per window, built once for each (file fingerprint,
  split fingerprint, window version, model identity).
- **The passage door**: the database function that hands a reader matching windows, inside their
  read map only (section 3).

## Context

### What the code does today

1. **Word match only, in Python.** `retrieve_ask_sources` (`backend/app/ask.py:366-785`) scores every
   window of the read text by the names, then the words, it shares with the question
   (`ask.py:459-460`). Words are compared with accents folded (`ask.py:395-397`). It also accepts
   `semantic_hits` (`ask.py:372`). It keeps at most six of them (`ask.py:489-491`), and only if the
   chapter number is within the reader's reach (`ask.py:492`). Each one is used only if its exact text
   is found in that chapter's read text (`ask.py:522-528`). Hits are kept apart from the word heap so
   paraphrases are not crowded out (`ask.py:486-488`). Then they are fused by rank
   (`ask.py:597-607`) and put right after the recent word matches in the pool (`ask.py:645-647`).
2. **In a book, the meaning slot holds the last four windows of recent reading.**
   `stream_read_prefix` builds `hits` from the four windows ending where the reader is
   (`backend/app/stream_conversation.py:683-685`). For "who is X?" it replaces them with the windows
   where the name first appears (`:686-726`). Then it calls retrieval (`:730-733`), keeps the first six
   as the core and up to `MAX_PASSAGES` (10) in all (`:738-742`, `:53`), and times the step as
   `retrieval` (`:743`). Its log record `conversation-stream` carries `elapsed_ms`,
   `first_sentence_ms` and `stages_ms` (`:882-891`).
3. **Hosted mode has no meaning match.** Story memory's extraction client uses the stub embedder
   `lexical-stub-256` on purpose (`backend/app/llm/factory.py:42-55`). ADR 0042 section 8 decided
   that hosted mode publishes no passages and no vectors
   (`docs/adr/0042-story-memory-in-hosted-mode.md:584-599`). The chat's client embeds nothing.
4. **Local mode has a meaning index; it is per book and per reader, and it calls a provider.**
   `app/memory/source_index.py` stores the same windows (`PASSAGE_INDEX_VERSION = "full-source-v1"`,
   `retrieval_passages.py:17`) with their text and vectors in the reader's SQLite file (`:138-178`).
   sqlite-vec does exact search filtered by chapter number (`app/memory/vectors.py:1-9`,
   `app/memory/dal.py:394-425,1164-1184`). The vectors come from the configured embedding provider
   (`app/ingest/extraction/pipeline.py:102`). The question is embedded the same way and its hits go
   into `semantic_hits` (`app/api/views.py:640-669`). **What this design reuses from it:** the window
   cutter and its version string, `embedding_text` for the passage input (`retrieval_passages.py:101-105`),
   exact search with the filter applied first, and the `semantic_hits` slot with its check. **What it
   does not reuse:** per-reader storage, stored text, the chapter-number filter (a reader with the read
   map can have read part of a chapter), and the paid provider.
5. **Hosted mode already has two unused tables for this.** `chunks` and `chunk_embeddings`, with a
   filtered exact-search function, have existed since migration 0002/0004
   (`0002_library_memory_and_vectors.sql:375-425`, `0004_prefilter_and_rls.sql:10-61`). Nothing writes
   to them (`app/hosted/tenant/grants.py:62-66`). They are per reader, store text, filter by chapter
   number and hang from story memory's receipts. They are not reused. A later clean-up can drop them.
6. **The home reply opens every file.** `shelf_books` calls `read_snapshot` for every book
   (`backend/app/home_conversation.py:139-154`). Each call verifies and parses the reader's EPUB
   (`backend/app/read_frontier.py:47-57`). On a miss in the per-process cache of 8 parses
   (`backend/app/hosted/companion/source.py:29-55,85-89`, `config.py:146`), that means: read the
   encrypted file, decrypt it, check its hash, cut it into chapters (`source.py:103-123`). Then
   `read = [...][:MAX_BOOKS]` keeps the first six books with anything read
   (`home_conversation.py:311`, `MAX_BOOKS = 6` at `:48`). `list_books` is oldest first
   (`backend/app/hosted/companion/store.py:53-60`). Each of those six books gets word-match passages
   with `semantic_hits=[]` (`home_conversation.py:193-204`). The home conversation's GET route does the
   same full walk just to work out which past turns may be shown (`companion/routes.py:586-593`).
   Shelves hold up to 100 books (`0011_owner_limits.sql:6`).
7. **The text of every hosted book is already in the database, per reader.** Each import writes every
   chapter's full text into the reader's own `book_search_documents` rows
   (`backend/app/hosted/tenant/api.py:606-621,655`, `tenant/repository.py:1093-1110`, table
   `0016_owner_scoped_book_search.sql:2-28`, with a `simple` full-text index). Those rows serve
   in-book search (`repository.py:355-395`), are protected by row-level security, are erased with the
   book (`repository.py:42-56`) and are left out of the reader's copy of their data as "the books'
   own text, indexed for search, not yours" (`tenant/export.py:90`).

### How the book file is kept, and what Mothli has promised

- **The file**: production stores EPUBs on the server's disk (`deploy/compose.yaml:91-92`) with
  AES-256-GCM under **one server-wide key** (`backend/app/hosted/storage.py:120-133,179,246`), set as
  `HOSTED_STORAGE_FILESYSTEM_KEY` in `app.env` (`deploy/app.env.example:9-16`). The web, the worker
  and the purge all read `app.env` and the book volume (`compose.yaml:80-98,136-157,190-209`), so all
  three can decrypt any reader's file. Each file sits under its reader's own folder
  (`storage.py:140-149`). The nightly backup holds the database dump and the book files as they are
  on disk. It is encrypted with the backup key, and the newest 14 are kept
  (`backend/app/hosted/backups.py:1-20,39`).
- **The privacy page** (`frontend/src/public/legal.tsx`) says, about books:
  - "Your copy of a book is kept private to your account, and we never give your files to other
    readers" (`:167-168`), followed by the shared-notes sentence (`:35-36`), which says notes are made
    once per file, shown to each reader only up to where they have read, and deleted 30 days after
    nobody has the file;
  - what is kept: "The files you upload, stored encrypted" (`:340-341`). The database copy of each
    book's text (item 7 above) is not named there;
  - "Our server ... holds the database and your book files", and backups are encrypted
    (`:445-448`).
- **What story memory stores from book text**: chapter titles, content hashes, model-written summaries,
  cast cards, events and the words of names (`0002:85-160`, `name_words`). It stores no verbatim
  passage. ADR 0044 section 2 refused to keep a copy of a file for an edition ("a library of other
  people's uploads that outlives them", `0044:168-174`).

### Production, 14 December 2026

2 vCPU (AVX-512 with VNNI); 7.9 GB RAM, about 4.9 GB free, shared with two other projects. PostgreSQL
16.14 with pgvector 0.8.5, `shared_buffers` 128 MB, container limit 1 GiB (`compose.yaml:44-46`).
Web: 2 CPUs, 1.5 GiB limit, about 220 MB used (`:119-121`). Worker: 1 CPU, 1 GiB
(`:163-165`), and running. Database 36 MB. 18 live books, 10 distinct files, 6 readers, **largest
shelf 6 books**. So no current reader is affected by the "six oldest" rule yet. The home part of
this record is for the shelves to come. Every live reader book has its `book_search_documents`
rows and both fingerprints. The newest migration applied is 56. `main` has since gained 0057 and
0058 (Polar, PRs #236 and #237) and 0059 (reader marks), so this record's migration is **0060**.

## Decision

### 1. The safety rule, in one sentence, and where it is enforced

**No model ever sees a character outside the reader's read map. The index can propose only windows
whose every character is inside it, and nothing outside it affects which windows are proposed.**

| # | Where | What it checks | Fails how |
|---|---|---|---|
| E1 | `passage_door` (migration 0060, section 3) | The reader is the transaction's owner setting, not an argument. The book is their own live book with both fingerprints. Every window returned lies wholly inside one stretch of their merged read map. Windows outside the map are removed **before** any ranking, so they cannot change the order. | Returns fewer rows |
| E2 | Grants and row-level security (section 2) | The reader's database login has no privilege on any index table, only `EXECUTE` on the two functions. Index rows belong to the notes account, with row-level security forced. | Permission error |
| E3 | `read_window` (new, `backend/app/read_map.py`, step 5) | Cuts the window's text from the reader's **own** verified copy, and only if `[start, end)` lies inside a stretch of the read map as `read_snapshot` merged it. Else returns nothing. | Hit dropped, counted in the log |
| E4 | `retrieve_ask_sources` (unchanged, `ask.py:489-528`) | Chapter number within reach. Exact text found in that chapter's read text (stretches joined by `GAP`, `read_map.py:19,75`). | Hit dropped |
| E5 | The writer/checker rule (unchanged, `stream_conversation.py:772-792`) | The writer gets exactly the passages its checker gets. | — |

E1 and E3 are new and independent: E1 runs in the database, E3 in the web process, and each is
enough alone. E4 is today's check and stays as it is.

**A window the reader has read only part of** is never proposed: E1 refuses it, and so would E3.
Its read part still reaches retrieval the way it does today. Today's word scan cuts windows from the
read text itself, so they stop at the read boundary (`ask.py:549-550`), and the four recent-reading
windows cover the stretch just read (`stream_conversation.py:683-685`). Nothing is clipped or
stitched. Because an unread half never takes part in ranking, the meaning of unread text can never
decide which read text is shown. That matters most in the chapter the reader is in, whose last
window before their place is usually only partly read.

**Merging the stretches the way the read map does.** The read map treats two stretches that touch
or are one character apart as one (`backend/app/catalog/catalog.py:351-359`, used for every source at
`backend/app/hosted/companion/store_read_map.py:15-19,51-58`). In SQL each stored stretch
`[a, b)` becomes `int8range(a, b + 1)`. Then `range_agg` joins those that touch, and a window
`[s, e)` is inside if `int8range(s, e + 1) <@` that union. This gives the same answer as the Python
merge, including the one-character case. A property test compares the two on random maps (step 3).
The ranges are of `bigint` so that `b + 1` cannot overflow for a stretch ending at the largest
offset an `INTEGER` column holds (with `int4range` that raised an error and the reply fell back);
a test covers it.

Windows of chapters that are not the book proper (cover, Gutenberg's page; `content_scope.py:27-33`)
are not indexed. `read_snapshot` leaves those chapters out of the read text
(`read_map.py:61-64`), so E3 and E4 would refuse them anyway.

### 2. Where the index lives and who owns it

Migration `0060_passage_index.sql` (0057 to 0059 are on `main`). Every table has
`owner_id` pointing to `notes_account` (`0032_notes_account.sql:9-27`, `0033_one_build_per_chapter.sql:9`),
the one reserved account that never signs in. Row-level security is enabled and forced as on every
table.

```sql
CREATE TABLE passage_sets (            -- one per file × split × window version × model
  owner_id    UUID NOT NULL REFERENCES notes_account (account_id),
  id          UUID NOT NULL DEFAULT gen_random_uuid(),
  file_hash   TEXT NOT NULL CHECK (file_hash ~ '^[0-9a-f]{64}$'),
  split_hash  TEXT NOT NULL CHECK (split_hash ~ '^[0-9a-f]{64}$'),
  windows     TEXT NOT NULL CHECK (windows ~ '^[a-z0-9.-]{1,40}$'),  -- PASSAGE_INDEX_VERSION
  model       TEXT NOT NULL CHECK (model ~ '^[a-z0-9.-]{1,60}:[0-9a-f]{16}$'),  -- identity
  dimensions  INTEGER NOT NULL CHECK (dimensions BETWEEN 1 AND 4000),
  building_token UUID,                 -- a build's hold on the set (section 10)
  building_until TIMESTAMPTZ,
  ready_at    TIMESTAMPTZ,             -- every content chapter is in (the door does not need it)
  failed_at   TIMESTAMPTZ,
  no_holder_since TIMESTAMPTZ,         -- the purge's mark: nobody held the file since (section 12)
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id, id),
  UNIQUE (owner_id, file_hash, split_hash, windows, model)
);
CREATE TABLE passage_chapters (         -- one per indexed chapter; written with its last windows
  owner_id UUID NOT NULL, set_id UUID NOT NULL,
  atom     INTEGER NOT NULL CHECK (atom > 0),
  length   INTEGER NOT NULL CHECK (length >= 0),   -- characters, spaces collapsed
  PRIMARY KEY (owner_id, set_id, atom),
  FOREIGN KEY (owner_id, set_id) REFERENCES passage_sets ON DELETE CASCADE
);
CREATE TABLE passages (
  owner_id UUID NOT NULL, set_id UUID NOT NULL, atom INTEGER NOT NULL,
  start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
  end_offset   INTEGER NOT NULL CHECK (end_offset > start_offset),
  meaning  HALFVEC NOT NULL,          -- size: passage_sets.dimensions
  PRIMARY KEY (owner_id, set_id, atom, start_offset),
  FOREIGN KEY (owner_id, set_id) REFERENCES passage_sets ON DELETE CASCADE
);  -- from the set, not the chapter: a long chapter's first batches precede its row
-- No vector index (section 6); a migration test asserts none exists.
```

- **Keyed like story memory editions.** The set is found from the reader's own `books.file_hash` and
  `books.split_hash` (`0002:10`, `0031_book_split_hash.sql`), as the story door finds an edition
  (`0032:57-75`). There is no link row and nothing names a reader: the build's hold is a random
  token, not a job id. It is a separate table, not hung from the edition's `books` row: an edition
  exists only once story memory has built a chapter (`0044:186-190`), and the index does not need
  one. Like an edition, a set is kept 30 days after its last holder (section 12), with a mark of
  its own.
- **Grants** (`backend/app/hosted/tenant/grants.py`, with this ADR named in a comment): worker
  `SELECT, INSERT, UPDATE` on `passage_sets`, `SELECT, INSERT` on `passage_chapters`, `INSERT` on
  `passages` (it builds), and `SELECT` on `passages`' key columns only (`owner_id, set_id, atom,
  start_offset`, in `WORKER_COLUMN_PRIVILEGES`: where a part-built chapter's windows start, never
  their numbers); the purge gets `SELECT, DELETE` on all three by its existing rule (every
  table with an `owner_id`), and deletes sets only (the cascade removes the rest), and `UPDATE` of
  one column, `passage_sets.no_holder_since` (`PURGE_COLUMN_UPDATES`; its startup check refuses an
  `UPDATE` on any other column of the table); tenant **nothing
  on the tables** and `EXECUTE` on `passage_door(...)` and `passage_shelf(...)`, as for
  `story_memory_door(uuid)`. `EXECUTE` is revoked from `PUBLIC` in the migration. The tenant's
  startup check already refuses any privilege it holds on a table outside its list; a test keeps the
  three tables out of that list (`PASSAGE_INDEX_TABLES`).
- **The reader's copy of their data**: the three tables have `owner_id`, so they are listed in
  `LEFT_OUT` with the reason "numbers computed from a book's own text, kept once for each book
  file, not yours" (`tenant/export.py`, enforced by `tests/hosted/test_account_export_postgres.py`).
- **Why a door and not something else.** (a) A row-level-security policy on the shared rows that
  joins the reader's read map would put a costly join in every row check. It would also give the
  reader's login a direct `SELECT` on shared rows, so a mistake in one policy would expose every
  book. (b) Letting the web process send the allowed stretches as parameters would make the limit
  depend on Python alone: one bug could read any book's windows. (c) A copy of the index for each
  reader would mean building and storing it once per reader, which is what this record exists to
  avoid. The door takes no place argument, reads the read map itself, and can be tested on its own,
  as ADR 0044's door is.

### 3. The two functions

Both are `LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp`, with
no procedural block. Like the story door, they find the reader from `app_current_owner_id()` and
refuse the notes account and books without both fingerprints (`0032:57-67`).

**`passage_shelf(books UUID[], windows TEXT, model TEXT)`** returns `(book_id, atom, length)` for
each finished chapter of each of the reader's live books whose set is not marked failed (`books`
NULL means the whole shelf). A set still building is included, with only the chapters it has
finished (the lead's decision 7). It serves two purposes. A book that is absent has no finished
chapter, so replies fall back. The lengths let the home reply say where the reader is without
opening files (section 9), once every chapter is in.

**`passage_door(books UUID[], windows TEXT, model TEXT, meaning HALFVEC, want INTEGER)`** returns
`(book_id, atom, start_offset, end_offset, distance)`, with no text. In outline:

```sql
WITH reader AS (...live books of app_current_owner_id(), both fingerprints, in books or all...),
shelf AS MATERIALIZED (                -- the set of each, not failed, of the question's size
  SELECT ... FROM reader JOIN passage_sets s ON (s.file_hash, s.split_hash, s.windows, s.model)
                       = (r.file_hash, r.split_hash, windows, model)    -- ready or still building
  WHERE s.failed_at IS NULL AND s.dimensions = vector_dims(meaning)),
read AS MATERIALIZED (                 -- the read map, merged as catalog.py:351-359 merges
  SELECT shelf.book_id, shelf.set_id, rr.atom,
         range_agg(int8range(rr.start_offset, rr.end_offset + 1)) AS stretches
  FROM shelf JOIN read_ranges rr ON (rr.owner_id, rr.book_id, rr.book_incarnation)
                                  = (app_current_owner_id(), shelf.book_id, shelf.incarnation)
  GROUP BY ...),
eligible AS MATERIALIZED (             -- E1: wholly read windows only, BEFORE any ranking
  SELECT ... FROM read
  JOIN passage_chapters c ON (c.set_id, c.atom) = (read.set_id, read.atom)  -- finished only
  JOIN passages p ON (p.set_id, p.atom) = (c.set_id, c.atom)
  WHERE int8range(p.start_offset, p.end_offset + 1) <@ read.stretches)
SELECT book_id, atom, start_offset, end_offset, meaning <=> $meaning AS distance
FROM eligible ORDER BY distance, book_id, atom, start_offset
LIMIT least(greatest(want, 0), 60);
```

`skimmed_ranges` is never read. Every read-map source counts (`read`, `told`, `import`), as in
`get_read_map` (`store_read_map.py:51-58`). The window and model strings only choose which index to
search; they cannot widen what is read. Asking for another model's index, or with a question of
another size, just finds nothing.

**What one reader can learn about another.** Nothing a reader is shown changes. As with notes
(`0044:334-342`), only timing could hint: a rare file's index may already be ready for its second
reader. That reader sees nothing about it, only possibly a better passage on their first question.
The lookup's own time is the clearest such hint ("no index for this file" answers in under a
millisecond, an index embeds the question first), so it is kept in the server's
`conversation-stream` record only and never sent to the reader: the reply's `timing.stages_ms`
has no `passage_index`. Only the reply's overall times remain, where the lookup's tens of
milliseconds run beside the reply's own work and are lost among the model calls.

### 4. Text and words in the shared index: none (decided)

The index never needs the text to *find* passages, and under this design no reply needs it to *show*
them. In a book, the file is parsed for every reply anyway (`stream_conversation.py:584-587`). On the
home screen, the chosen books are parsed for their sentence checks anyway (section 9). So the text
always comes from the reader's own copy, through E3.

| | A. Store each window's text | B. Offsets, word lists and vectors | **C. Offsets and vectors only (decided)** |
|---|---|---|---|
| What the shared rows hold | The whole book, cut into passages | Positions; each window's words with no order; the meaning numbers | Positions; the meaning numbers |
| Privacy | A second, shared copy of each book's text that belongs to no reader. It lasts as long as anyone holds the file, and is in 14 nights of backups. It reverses ADR 0044 section 2's reasoning and ADR 0042 section 8. The privacy page would have to say so. | No text and no word order, but a window's vocabulary can be read. | No text and no words. A meaning vector can sometimes be turned back into rough text, so it counts as derived from the book, like notes. |
| Finding passages | Same as C | The bench's word-and-meaning fusion halved the gain on reworded questions | Meaning only; today's Python word search, unchanged, supplies exact wording |
| Home reply | Same as C | Picks books by names and meaning | Picks books by meaning only (section 9). Questions about names ("what did Mr. Collins say?") may pick worse, because small embedding models handle rare names less well; the evaluation measures it |
| Storage per book (about 400 windows) | about 1–1.5 MB | about 1–2 MB | **about 0.25–0.4 MB** |

Sizes are estimates: a `halfvec` takes 2 bytes per number, so 0.5 KB at arctic-m2's 256 or 0.75 KB at
e5-small's 384, plus about 40 bytes of row; text is about 1.5 KB. Plan for 3–5 MB in all today (10
files) and 0.3–0.5 GB at 1,000 distinct files.

**Decided: C** (the lead, 14 December; owner to confirm, question 1). It keeps "Mothli keeps no copy
of a book nobody holds" true, holds nothing a reader could read back as words, and costs no speed.

**A separate finding the owner should hear.** The text of every hosted reader's books is already in
the database, per reader, in `book_search_documents` (Context, item 7), for in-book search. The
privacy page names "the files you upload, stored encrypted" but not that copy. That is not caused
by this record, and this record changes nothing about it. A sentence is proposed in section 12.

### 5. Word matching stays in Python; the index ranks by meaning only

**In a book, word matching stays exactly as today, in Python.** The file is parsed for every reply
anyway, and `retrieve_ask_sources` already scans all the read text under its limits
(`ask.py:179-180,500-512`). It is the authority that puts names first (`ask.py:459-460`). The index's
hits arrive only through the meaning slot.

**Across the shelf, there is no word rank in the database.** The home reply chooses books by the
meaning of their best read windows (section 9). Once chosen, each book's passages come from the same
Python word search as today plus that book's index hits. If the evaluation shows name questions
choosing the wrong book, the next step is a name-only rule over story memory's own name words
(`name_words`, already kept per edition), not word lists in this index. PostgreSQL's full-text
search, `pg_trgm` and BM25 extensions were considered and are not used: they would rank words
differently from the Python that makes the final choice, and the bench measured the fusion as a loss.

### 6. Vector storage and search: exact, filtered first, no vector index

- **Column**: `halfvec` with the size recorded on the set (one set has one model). Half precision
  halves storage. For normalized vectors and cosine distance, the difference in ranking is very
  small. arctic-m2 sets have 256 numbers; e5-small sets 384.
- **Search**: exact, over the windows E1 has already kept. With no vector index on the column, the
  planner cannot skip the filter, so the result is always the true best *k* among what the reader has
  read. That is the "filtered search stays correct" requirement, and it is how local mode works
  (`vectors.py:7-8`). Hosted's own first schema made the same choice
  (`0002_library_memory_and_vectors.sql:418-419`).
- **Scale**: one book means scoring up to about 400 windows, which takes milliseconds. A 100-book
  shelf means up to 40,000 windows, but only those **read**. Estimated tens of milliseconds, to be
  measured (section 11). At 1,000 books per reader the vectors alone are 100–200 MB, more than
  `shared_buffers` (128 MB), so the first query reads from disk. If the measurement crosses the
  budget, the next steps in order are: raise `shared_buffers` (the container has 1 GiB), use fewer
  dimensions or 1-bit vectors with exact re-ranking, and only then an HNSW index. An HNSW index with
  a per-reader filter this selective (one reader's read windows among every file's) can return fewer
  than *k* even with pgvector 0.8's iterative scans, capped by `hnsw.max_scan_tuples`. So it would need
  its own correctness test before use.

### 7. How the hits enter today's ranking

**In a book** (the lowest-risk path, using the existing slot):

1. `read_snapshot` as today. If `HOSTED_PASSAGE_SEARCH` is off, or `passage_shelf([book])` shows
   no finished chapter (`passage_hits` answers "no index" rather than "no hits"), nothing below
   happens and the call to `retrieve_ask_sources` is **identical to
   today's**.
2. Embed `query` (`stream_conversation.py:616`) in the web process (section 8). Call
   `passage_door([book], ..., want=6)` in one short transaction, before any model runs (as
   `test_companion_stream_postgres.py:870` requires).
3. For each row, `read_window` (E3) cuts the text from the reader's copy; the chapter key comes from
   the read chapter with that number. The hit is `(score, text, atom, key)`, the shape the slot takes
   (`ask.py:489`).
4. **The order (the lead's decision 4):** `hits = the index's first three hits, then the four
   recent-reading windows (as today), then the index's other hits`: at most six index hits, in the
   door's order, leaving out (not moving) any that is the same window as a recent one
   (`INDEX_LEAD = 3`, `INDEX_HITS = 6` in `stream_conversation.py`). **One change to `ask.py`**:
   the cap of six (`ask.py:490`) becomes a parameter, `semantic_limit=6` by default (local
   unchanged); hosted passes 10. Names first is untouched, because the word heap and its order
   (`ask.py:459,588`) do not change. Every hit still goes through E4. In the bench, with all the
   index hits first, this scored 0.72–0.73 at 10 against today's 0.55, and keeping the cap at 6 lost
   the chapter-number questions (bench report, section 4, item 5). Why three lead: next paragraph.
5. The "who is X?" branch keeps today's behaviour: its first-mention windows replace the hits
   (`stream_conversation.py:725-726`). Index hits are not added there.

**Is that enough?** For safety and for names first, yes. For quality, the core is the pool's first
six (`stream_conversation.py:738`), and with the recent windows first those were the recent windows:
index hits arrived among the up to four extra passages (`:742`). Measured through the product's own
search (`scripts/passage_eval.py`, the bench's 6 books and 236 answerable questions, arctic-m2 at
256 numbers), recall at 6, overall / answer in the chapter being read / answer in an earlier chapter:

| order | recall at 6 | current chapter | earlier chapter |
|---|---|---|---|
| today | 0.424 | 0.69 | 0.01 |
| recent windows first (the first version) | 0.479 | 0.72 | 0.11 |
| index hits first | 0.627 | 0.69 | 0.53 |
| alternating, an index hit first | 0.619 | 0.74 | 0.42 |
| three index hits, the recent windows, the rest (chosen) | 0.636 | 0.72 | 0.50 |

Recall at 10 is 0.71–0.72 for every order with the index (today 0.55), so the order decides what
reaches the core, not whether it is found. Three leading keeps nearly all the gain for earlier
chapters while the reader's current chapter does as well as with the recent windows first. Its cost
is the questions that name a chapter by number: recall at 6 0.55 against today's 0.61 (all index
hits first: 0.45). Those are left to a later step that recognises a chapter number in the question
and reads that chapter's windows (see "Later steps"); it is not part of this record. Reworded
questions reach 0.36 at 6 (today 0.04). Giving index hits their own slots in the core, as
`ask.py:668-670` does for semantic seeds, would be a ranking change with its own record.

**On the home screen**: each chosen book's index hits go to its `read_passages` call through the
same slot (`home_conversation.py:201`) instead of `[]`, cut and checked the same way.

### 8. The model, where it runs, and the time it may take

- **A small registry, `backend/app/passage_models.py`**, chosen by `PASSAGE_MODEL`. Each entry holds
  the publisher's repository, a pinned revision, the file names and their SHA-256, the query and
  passage prefixes, the pooling, the native and stored dimensions and the token limit:

  | | arctic-m2 (default) | e5-small (alternative) |
  |---|---|---|
  | `PASSAGE_MODEL` | `Snowflake/snowflake-arctic-embed-m-v2.0` | `intfloat/multilingual-e5-small` |
  | Weights | `onnx/model_int8.onnx` at `95c27414…` (Apache-2.0) | `onnx/model_qint8_avx512_vnni.onnx` at `614241f6…` (MIT) |
  | Words | `sentencepiece.bpe.model` of `intfloat/multilingual-e5-small` at `614241f6…` (the same XLM-R vocabulary; Snowflake's repository ships only `tokenizer.json`) | its own `sentencepiece.bpe.model` |
  | Question / passage prefix | `query: ` / none | `query: ` / `passage: ` |
  | Pooling | the graph's own `sentence_embedding` output, which is the first token's vector scaled to length one (the card's CLS pooling) | the mean of `last_hidden_state` over the words |
  | Numbers kept | first 256 of 768, scaled back to length one | all 384 |
  | Token limit | 512 (as measured) | 512 |

  The prefixes and pooling are the bench's (`scripts/embed.py`), which is what was measured; they
  agree with each model's own card and sentence-transformers configuration. The passage input is
  `embedding_text(title, window)`. The **identity** of a model (the `model` column) is a short name
  and the first 16 hex of the SHA-256 of its registry entry, so changing anything that changes the
  numbers (file, prefix, pooling, kept dimensions, token limit) is a new identity and a new set.
- **How it is run** (bench report sections 4 and 5): words with `sentencepiece` and the
  `sentencepiece.bpe.model` file, ids shifted by one as fairseq does (`<s>`=0, `</s>`=2, `<unk>`=3),
  not `tokenizer.json` (390 MB in memory against 70 MB); weights saved as ONNX external data so the
  runtime maps the file instead of copying it (a 297 MB file became a 696 MB session; as external
  data, 125 MB); one window at a time (arctic-m2's int8 numbers change with what else is in a
  batch); `PASSAGE_INDEX_THREADS` (1) for building, since the server's 2 cores are shared with live
  replies, and `PASSAGE_QUESTION_THREADS` (2) for a question.
- **The files are shipped in the image.** The image's build fetches each model's files from the
  publisher's own Hugging Face repository at the pinned revision, checks each against its SHA-256,
  and saves the weights as external data (`backend/scripts/passage_model_files.py`, run in a build
  stage of `deploy/Dockerfile` with the `onnx` package from a build-only dependency group; `onnx` is
  not in the running image). It writes a small manifest of the files it made, with their SHA-256; the
  embedder checks every file against it, and the manifest against the registry, when it loads.
  Nothing is downloaded at run time. By default only the default model is shipped; the build
  argument `PASSAGE_MODELS` adds e5-small. Runtime dependencies are `onnxruntime`, `sentencepiece`
  and `numpy`, in the `passage-index` extra: the image and CI install it, a local install does
  without it, and nothing imports them until a switch needs the model. No PyTorch, no
  `transformers`, no `tokenizers`, no pickle files, no remote code.
- **The runtime's telemetry is off.** Microsoft's `onnxruntime` builds (1.32, Linux and macOS)
  upload a device id and a description of the machine (operating system, processor, container or
  virtual machine) to Microsoft's collector (`mobile.events.data.microsoft.com`) from the moment
  the library is loaded, unless `ORT_DISABLE_TELEMETRY` is in the environment at that moment.
  Measured in the built image with the collector's name pointed at the container itself: 4
  connections in 45 s by default, 4 with only `disable_telemetry_events()` called after the import,
  0 with `ORT_DISABLE_TELEMETRY=1`. The embedder sets it before it imports the library
  (`passage_embedder._runtime`), the image sets it for every process, and a test fails if either
  goes. What the uploads held was not read; nothing in the library's own names suggests the text
  of an input. Runs on the Mac before this was found (the bench, the tests) did upload.
- **Loaded lazily, once per process**, and only when a passage switch is on: the worker on its
  first `passage_index` run, the web process on its first question (step 5). A load that fails
  (files missing or altered, or a `PASSAGE_MODEL` the image was not built with) is logged once and
  not tried again in that process for five minutes (`LOAD_RETRY_SECONDS`): checking the files reads
  about 311 MB, which every question would otherwise do again. Replies fall back meanwhile.
- **Web** (2 CPUs, 1.5 GiB, about 220 MB used). Only the question is embedded at reply time.
  Measured on the Mac: model and words resident about 195 MB, a question 10.6 ms median and 18.9 ms
  at p95 with 2 threads; expect 1.5–3 times slower on the server. Budget: **embedding plus door plus
  cutting adds at most 100 ms at the median and 250 ms at p95** to `first_sentence_ms`, for a book.
  For a 100-book shelf, the door stays under 150 ms. Web stays under 1 GiB in total. If the
  server's question p95 for arctic-m2 is above 50 ms, switch to e5-small (3 ms on the Mac).
- **Worker** (1 CPU, 1 GiB). It builds sets (section 10) with the same model, one window at a
  time. Measured on the Mac: 423 MB at the peak, Pride and Prejudice (563 windows) in 102 s with 2
  threads. Allow 500–600 MB on Linux until measured there, and 5–9 minutes for a 900-window novel on
  one server thread.

### 9. The home reply

With `HOSTED_PASSAGE_SHELF` on and **every** shelf book with anything read having a ready set
(every chapter in; a set still building serves the in-book reply only):

1. **The shelf from the database, without opening files.** One query, through the reader's own
   adapter, gets for every live book: its row; its chapters' numbers, titles and raw lengths from
   `book_search_documents` (as `source_record` already reads them, `store.py:163-170`), which give
   the chapter numbering through `is_content` and `content_numbers` (`reader_place.py:222-226`); the
   merged read map (as `get_read_map`); `read_position`; the chapters with skimmed pages. Add the
   lengths from `passage_shelf`. That is everything `place_line`, `skipped_before`, `offers_for`,
   `note_asked` and `suggestions` read (`reader_place.py:97-111,191-219,242-284`,
   `home_suggestions.py:147-149,163-196`), and everything `read_maps` needs for which past turns may
   be shown (`home_conversation.py:157-164`). **What has to be stored for this:** only each chapter's
   length with spaces collapsed. "Read in full" compares the read stretches with it
   (`read_map.py:66-67`), and the set's `passage_chapters` holds it.

   One rule cannot be worked out exactly without text: whether a partly read chapter's read text
   reaches 50 characters (`reader_place.py:257`, `retrieval_passages.py:44-48`), because collapsing
   spaces where stretches are joined can shorten it by a few characters. From the stretches alone it
   is exact except in a band of a few characters above 50 per stretch, and in that band the chapter
   is said to be only turned to. That errs on the side of saying less. A parity test (step 6) checks
   that the lines equal today's on the fixture shelves.
2. **Embed** the message once. Call `passage_door(NULL, ...)` across the shelf (`want` up to 60).
   A book's score is the sum of its two best rows' closeness (one minus the distance).
3. **Choose the books.** When at most `MAX_BOOKS` books have anything read (every reader today), the
   books and their order are **exactly today's**. Only each book's passages can improve, through
   section 7. Above that: the five best-scoring books by meaning, then the book read most recently
   (`read_position.updated_at`) if it is not already among them, then more by score up to six.
   Books with no row at all are not chosen by score.
4. `read_snapshot` (the file) **only for the chosen books**: at most six opens instead of one per
   book. Their lines come from these full snapshots; every other book's line comes from step 1.
5. **What stays as today**: `MAX_BOOKS = 6`, each book's passage share (`home_conversation.py:313-315`),
   reading notes, what the reader told Mothli and the moments it brings (over the chosen books), the
   suggestions, every sentence check (one per chosen book, `:385-398`), the prompt, and how turns are
   stored.

If any book with anything read has no ready set, if the switch is off, or if any step above fails,
the whole reply runs today's path unchanged. The home conversation's GET route (`routes.py:586-593`)
uses step 1 for the turns it may show, under the same switch.

One difference to state plainly: today a book whose file fails its check drops out of the home reply
entirely (`home_conversation.py:149-150`). Under step 1, such a book still gets its line, taken from
the rows written at import. If it is chosen, step 4 still verifies it and drops it as today.

### 10. Building the index

- **Who asks.** A new job kind `passage_index`, one per reader and book, like `story_memory`
  (`companion/jobs.py`; the kind check and the "one waiting" index widened in migration 0060, as
  `0025_story_memory_jobs.sql:4-18` did). It is asked for at the points where story memory is asked
  for: the first page read, a finished chapter, a chapter marked read, and a question
  (`companion/routes.py`), only while `HOSTED_PASSAGE_INDEX` is on and only when `_going` says
  background work is asked for at all (as story memory is). Those requests are cheap, and nothing
  waits for them. **Not at import**: most added books are never opened, and the index serves only
  the chat. The job carries the book id and nothing else.
- **Taking turns.** Waiting runs are claimed highest priority first, then by their next-run time
  (`jobs.py`, `ORDER BY job.priority DESC, job.run_after, job.created_at, job.id`), so within the
  index's priority the run that has waited longest goes next. With the 60-second limit, a hundred
  new books take turns chapter by chapter rather than one book holding the worker for minutes, and
  each book's first chapters, which readers have mostly read, are usable within the first turns.
- **Who may have it built**: the readers Mothli does background work for. The claim's hold for
  companion kinds applies, as it does for story memory: no work after AI consent is refused, after a
  plan has ended, or for a new reader past the warm-up (`background_held`). It is not held by the
  reader's dollar guard, since it spends nothing. As a guard against abuse, one reader's runs may be
  first to make at most `HOSTED_PASSAGE_NEW_FILES_PER_DAY` (10) sets a UTC day, counted from their
  own jobs. Past that, the run spends nothing and asks for its next run at the start of the next UTC
  day, as story memory's guard does.
- **Where.** The worker, at a priority below story memory and notes (5, against `COMPANION_PRIORITY`
  10, claimed highest first), so it fills gaps. **A run stores no new batch of windows after 60
  seconds** (`RUN_SECONDS`), inside a chapter or between two; it asks for its next run and ends, so
  a chapter of story memory never waits behind a whole book, nor behind one long chapter (a book
  with no chapter breaks is one chapter). A batch is 20 windows (`RENEW_EVERY`): the job's lease is
  renewed before each, and the set's hold in the transaction that stores it. A run always stores
  one batch, so a run takes at most 60 seconds plus one batch's embedding.
- **What a run does.** It reads the reader's file through `HostedBookSource` (verified against its
  hash and manifest) and computes the split fingerprint again from that copy, as story memory does.
  If the copy does not match the book's two fingerprints, it fails with `source_integrity` before any
  work. It finds or creates the set (`INSERT ... ON CONFLICT DO NOTHING`) and takes its hold: a random
  token and a time (`building_token`, `building_until`), renewed as it goes. If another run holds the
  set, it spends nothing and asks for its next run two minutes later; a hold already seen when the
  set is first looked up is found before the reader's book is even read. Then for each content
  chapter not yet in `passage_chapters`, in order, **up to the run's frontier**, it embeds the
  windows of `embedding_text(title, window)` a batch at a time outside any transaction, and stores
  each batch in one transaction that first checks the hold is still its own and renews it; the
  chapter's row goes in with its last batch. A chapter left part-stored by a run that stopped (its
  time, or a lost hold) is served to nobody, and the next run reads which of its windows are stored
  (their start offsets only: the worker may read those columns of `passages` and no other) and
  embeds the rest. A run whose hold was taken over, or whose set the purge erased, writes nothing
  more and asks for its next run.
- **How far a run builds (the lead's decision 8).** The frontier is the furthest content chapter in
  which the asking reader has anything in their read map, plus the next two content chapters
  (`FRONTIER_AHEAD = 2`). A reader with nothing read gives no frontier, and the run builds nothing.
  At the frontier the run stops, lets go of the set and leaves it not ready; its finished chapters
  are served at once (decision 7). The places that ask for a run are reading events (the first page
  read, a finished chapter, a chapter marked read, a question), so the frontier moves as readers
  move. A later run for any reader of the same file goes on from the first missing chapter up to
  that reader's frontier. `ready_at` is set only when every content chapter is in; nothing else
  depends on it. A run that finds nothing missing below its frontier spends nothing and asks for no
  next run. A run that reaches its 60 seconds before its frontier asks for its next run, and the next
  goes on where it stopped, in the middle of a chapter if need be, to the same rows.
- **Same result every time.** One file, one window version and one model give the same rows. A
  stopped run resumes at the first missing window. A new model or window version is a new set
  (`UNIQUE (owner_id, file_hash, split_hash, windows, model)`). Changing `PASSAGE_MODEL` or
  `PASSAGE_INDEX_VERSION` therefore rebuilds everything, and until each set has a finished chapter
  that book's replies are as today; after that, its finished chapters are used.
- **Failures.** A source that cannot be read gives `source_missing`; a copy that does not match its
  fingerprints, `source_integrity`; neither marks the set, since the set is the file's and another
  reader's copy may be fine. A model that cannot be loaded on the worker, or is not the configured
  one, is checked before any set is made or held, and neither makes nor marks one (the set is the
  file's, not the model's): it gives `internal_error`, retried by the queue (a few attempts, a short
  wait apart), and the next reading event asks again after that. Only a window the model fails on
  gives `internal_error`, not retried, and marks the set `failed_at`: requests skip it for 24 hours,
  then the next run clears the mark and tries again. A database error is retried by the job's
  attempts as any is. Every failure leaves the reply on today's path. **Known limit**: a window the
  model fails on every time keeps that file's index out of service for good (marked, then tried a
  day later, and marked again), and its readers' replies stay on today's search; the worker's log
  shows the failed runs, and the set's `failed_at` which file.
- **Existing books**: `python -m app.hosted.companion.passage_index backfill`, run in the worker's
  container (it reads `HOSTED_WORKER_DSN` and `HOSTED_TENANT_DSN`), asks for one job per live book
  with a page read, for readers `background_held` does not hold. Each job builds by the rule above,
  for its own reader: only what that reader has read, plus two chapters. Today that is 10 files. It is run once by the operator at the deploy that turns `HOSTED_PASSAGE_INDEX` on.

### 11. How it is measured before it ships

1. **Finding the right passages** (no model calls, so no cost): `backend/scripts/passage_eval.py`
   runs retrieval exactly as the reply calls it (same arguments, same `fit_passages` cut), with the
   index off and on, at each case's reading position, on the fixed questions in
   `scripts/companion_eval_cases.json` (karamazov 13 cases, pride 12). It adds **at least 30
   reworded questions** that share few words with their answer passage (pride, karamazov, verne-fr in
   French), and the `cross_book` cases for the home choice. A case's score is the share of its fact
   groups (the file's own regexes) found in the passages that reach the writer. **Ship when** the
   reworded set gains clearly (the target is 20 points more cases with every fact found), no case
   that passes today fails, and the home cases choose the book with the answer at least 9 times in
   10. It first runs in memory, with no database, so the method is proved before any schema is
   built (step 2). If it shows no gain, the work stops there. The bench (on 236 questions, six books)
   already shows the gain; step 2 repeats it on the product's own cases.
2. **Time**: on the local hosted stack with stand-in models, 20 runs each, switch off and on. Medians
   and p95s of `first_sentence_ms`, `elapsed_ms` and `stages_ms.retrieval`, plus two new stages,
   `embed` and `passage_door`, in the `conversation-stream` record (`stream_conversation.py:883-890`).
   The record also gains `index`: `off|missing|used|error` and the counts of hits returned and dropped.
   The home reply's `conversation-home` record (`home_conversation.py:465-468`) gains the same
   fields and `stages_ms`. The door is timed alone on synthetic shelves of 6, 100 and 1,000 books.
   After each deploy, a week of production records before and after is compared.
3. **No unread text reaches a model** (each test fails if broken):
   - the door: windows partly read, one character outside a stretch, two stretches one character
     apart (counts as read, as the read map says), skimmed pages, another reader's book, a removed
     book, the same file with another split, another model or window version, a question of another
     size, a failed set (nothing), a set still building (hits only from finished chapters, never
     from a chapter whose row is missing), an empty read map, the notes account, no owner setting,
     and "I haven't read this" shrinking the answer;
   - a property test: on random maps, the door's rows equal the windows the Python merge says are
     inside, and **the rows and their order are the same when every window not fully read is deleted
     from the set** (unread text cannot move the ranking), and an unread window made the closest
     match of all is never returned;
   - a canary (step 5): a word that appears only in unread text of the current chapter, asked about,
     never appears in any prompt or check passage. The prompt is captured as
     `test_a_skimmed_page_never_reaches_a_model` does (`test_companion_stream_postgres.py:488`);
   - `read_window` refuses anything not wholly inside; a forged door row (wrong offsets, a future
     chapter, another book's chapter key) is dropped by E3 and by E4 (as
     `test_ask_boundaries.py:225` does for a future chapter);
   - fallback: with the switch on and no set, the prompt is **byte-identical** to the switch off; the
     same when the door raises or the model fails to load;
   - home: every passage is under its book's name and read (as `test_home_conversation.py:63`).
4. Optionally, after step 5, the existing paid `scripts/companion_eval.py` with real models, if the
   owner approves the spend (it records real costs and is bounded by `--max-usd`).

### 12. Switches, order of work, rollback, deletion

**Settings** (`backend/app/config.py`, beside `hosted_story_memory`; the three switches off; hosted
only, refused in local mode as `HOSTED_STORY_MEMORY` is, and off with the chat when the server has
no AI keys):

| Setting | Default | Off, or what it means |
|---|---|---|
| `HOSTED_PASSAGE_INDEX` | off | nothing is asked for or built; the model is never loaded in the worker. Needs the chat (`READER_CONVERSATION_JEV`) |
| `HOSTED_PASSAGE_SEARCH` (needs the one above) | off | the in-book reply is as today; the model is not loaded in the web process |
| `HOSTED_PASSAGE_SHELF` (needs the one above) | off | the home reply and its stored turns are as today |
| `PASSAGE_MODEL` | `Snowflake/snowflake-arctic-embed-m-v2.0` | which registry entry; any other name is refused |
| `PASSAGE_MODEL_DIR` | empty; the image sets `/opt/mothli/passage-models` | where the shipped files are; required when a switch is on |
| `PASSAGE_INDEX_THREADS` | 1 | threads for building |
| `PASSAGE_QUESTION_THREADS` | 2 | threads for a question |
| `HOSTED_PASSAGE_NEW_FILES_PER_DAY` | 10 | sets one reader's runs may be first to make in a UTC day |

Local mode is unaffected: every new parameter has a default that keeps today's call
(`semantic_limit=6`, `passages=None`, `shelf=None`). Local mode could later use the same embedder
instead of a paid one; that is not part of this record.

**Deleting.** No reader owns a row of the index, so removing a book or deleting an account removes
nothing in it. It does remove the reader as a holder (the fingerprint is cleared,
`repository.py:1290-1296` and ADR 0044 section 6). Their `passage_index` jobs are cancelled with
their other jobs. **When nobody holds a file**, its sets are kept 30 days, as its edition is
(question 2, decided by the owner), with the same holder test and the same interval
(`backend/app/hosted/purge.py`, `_HELD`, `_UNHELD_FOR`). Each daily run first marks, in one
transaction, every set nobody holds and has no mark yet (`no_holder_since`, now) and clears the
mark of every set held again; then it deletes every set whose mark is 30 days old and whose file
nobody holds even then, deciding again in the same statement. While a set waits it is served to
nobody: the door and the shelf find a set only through the caller's own live book of its file
(section 3). A reader who brings the file back inside the 30 days, or another reader with the same
file, is served its finished chapters at once, and their run finds the set and builds only what is
missing; the mark goes at the next run. A set erased under a running build ends that run cleanly
(section 10). The purge also deletes, at once, sets whose model or window version is no longer the
configured one, while `HOSTED_PASSAGE_INDEX` is on in its own settings. Its printed line gives the
sets erased and the sets still inside their 30 days (`passage sets erased N, waiting N`). A file
brought back after the 30 days costs only CPU to rebuild. Deleted rows remain in the nightly
backups for up to 14 nights, as everything else does (`backups.py:39`).

**Rollback.** Turn the switches off: every reply is today's again, with no migration needed.
The web and the worker both restart with the new settings (the web asks for index runs, the
worker runs them). A worker with `HOSTED_PASSAGE_INDEX` off never claims a `passage_index` job,
so the daily purge, while the switch is off in its settings, deletes the ones left waiting. The
migration has a rollback script (`backend/scripts/rollback_0060_passage_index.sql`), as every
migration since 0045 has. An image without the model works with the switches off. Merging deploys
nothing; each deploy is the owner's to approve.

**Words for the privacy page** (owner to approve; after `SHARED_NOTES`, `legal.tsx:35-36`):
"To find the right pages when you ask Mothli something, Mothli also works out, once for each exact
book file, a summary of each passage's meaning in numbers. It is used for everyone who has that
file, and each reader is offered only passages they have read. It holds no text of the book and no
list of its words, and it is deleted 30 days after nobody has the file any more." And, for the separate
finding in section 4, under "Your books" (`legal.tsx:340-341`): "...stored encrypted, and their
text, kept in our database so you can search your books."

## Steps

Small pull requests, each green on its own (`ruff check .`, the test suite, the hosted Postgres
suite), stand-in models in tests, tests written with the code they test.

1. **The embedder.** `backend/app/passage_models.py` (new: the registry, standard library only, so
   the image's build and the purge can read it without the runtime); `backend/app/passage_embedder.py`
   (new: SentencePiece words, the ONNX session, pooling, kept dimensions, the file checks, the
   once-per-process load); `backend/scripts/passage_model_files.py` (new: fetch, check, convert);
   `backend/pyproject.toml`, `backend/uv.lock` (`onnxruntime`, `sentencepiece`, `numpy` in the
   `passage-index` extra; `onnx` in a build-only one); `deploy/Dockerfile` (a build stage for the model files);
   `backend/app/config.py` (the settings above and their checks); `deploy/app.env.example`; tests
   with a stand-in session and words (no network, no model files), and one test with the real files
   that runs only when `PASSAGE_MODEL_TEST_DIR` names them. Nothing calls it yet.
2. **The evaluation, and the go/no-go.** `backend/scripts/passage_eval.py` (new),
   `backend/scripts/companion_eval_cases.json` (reworded and French cases). Baseline and in-memory
   results go into this record's "Built on" note. **Stop here if there is no gain.**
3. **The index and its door.** `backend/app/hosted/schema/0060_passage_index.sql`,
   `backend/scripts/rollback_0060_passage_index.sql`, `backend/app/hosted/tenant/grants.py`,
   `backend/app/hosted/tenant/export.py`, `backend/app/hosted/companion/passage_search.py` (new: the
   door's adapter and `passage_hits`, the seam step 5 calls); tests
   `backend/tests/hosted/test_passage_door_postgres.py` (new; every door case of section 11.3 on
   seeded rows, and the property test), `test_passage_index_migration_postgres.py` (new: tables,
   grants, rollback), `test_migrations.py` (the definer list, no vector index),
   `test_account_export_postgres.py` (through its catalogue check). Nothing writes the tables yet.
4. **Building, and erasing.** `backend/app/hosted/companion/passage_index.py` (new: the queue, the
   build, the backfill command), `backend/app/hosted/companion/jobs.py` (the kind, the dispatcher),
   `backend/app/hosted/jobs.py` (`COMPANION_KINDS`, the claim), `backend/app/hosted/companion/routes.py`
   (the requests, behind `HOSTED_PASSAGE_INDEX`), `backend/app/hosted/purge.py`,
   `docs/runbooks/hosted-deployment.md` (switch, backfill, worker memory check). Tests: two readers of
   one file give one set; a part-read book is built only to its reader's frontier; a second reader
   further along extends the same set; a reader who marks the whole book read gets the whole book
   over successive runs, and the set becomes ready; a stopped run resumes; a run with nothing to do
   asks for no next run; a wrong copy fails before any write; a model change
   gives a new set; the time limit; the guard; a held set; a model failure marks the set; the purge
   marks an unheld set and deletes it at 30 days, not 29, serves it to nobody meanwhile, lets a
   holder back inside the 30 days use it as it is, deletes other-model sets at once and keeps held
   ones. **First deploy (owner):
   `HOSTED_PASSAGE_INDEX` on, backfill, worker memory watched.**
5. **The chat inside a book.** `backend/app/ask.py` (`semantic_limit`), `backend/app/read_map.py`
   (`read_window`), `backend/app/stream_conversation.py` (optional `passages` hook, the hit order of
   section 7, log fields), `backend/app/hosted/companion/passage_search.py` (readiness, cut),
   `backend/app/hosted/companion/routes.py` (passes it when `HOSTED_PASSAGE_SEARCH` is on). Tests:
   section 11.3 end to end, the byte-identical fallback, the timing fields. Then the measurements of
   section 11.2. **Second deploy (owner): `HOSTED_PASSAGE_SEARCH` on.**
6. **The home reply.** `backend/app/hosted/companion/store.py` (the shelf query),
   `backend/app/home_conversation.py` (optional `shelf` hook: light shelf items, the choice, file
   opens only for the chosen books, log fields), `backend/app/reader_place.py` (`place_line` takes a
   precomputed "is a passage" flag when given), `backend/app/hosted/companion/routes.py` (`ask_home`,
   the GET route). Tests: lines and stored-turn maps equal today's on fixture shelves; shelves of at
   most six books choose exactly today's books in today's order; a 20-book shelf chooses by match;
   any missing set means today's path. **Third deploy (owner): `HOSTED_PASSAGE_SHELF` on.** It
   changes nothing a current reader sees until a shelf has more than six books read.
7. **Words.** `frontend/src/public/legal.tsx` (approved sentences, and `UPDATED`), ADR 0042 section 8
   marked as amended, this record's notes. The page must name the passage index and say it is
   deleted 30 days after nobody has the file, the same 30 days as for story notes.

Steps 1 and 3 can be built side by side. Step 2 needs 1. Step 4 needs 3 (and, by the plan, 2's
go). Steps 5 and 6 need 4.

## Consequences

- Hosted replies can find a passage worded unlike the question, in any language the model reads,
  at no cost per question and with no AI provider involved.
- The home reply opens at most six files instead of one per book, and those six are the books the
  question is about.
- One more shared, derived structure per book file, built and erased with no reader involved, behind
  one more guarded function. The spoiler rule there is enforced twice, in the database and in Python,
  before today's check. It holds no text and no words of the book.
- A file nobody holds keeps its index 30 days, served to nobody, so a book removed and added back
  inside them is not indexed again; the price is the index's rows for those 30 days (and 14 nights
  of backups after them), and one more column the purge may update.
- The image grows by the model (about 315 MB for arctic-m2, 125 MB more with e5-small) and three
  libraries. Web and worker each hold the model in memory once a switch needs it.
- Story memory, the sentence checks and local mode are untouched.

## Questions for the owner

1. **May the shared index hold the passages' text, or their words?** **Assumed, owner to confirm
   before the first deploy: no to both** (option C, section 4). Mothli keeps no copy of a book's
   text beyond each reader's own, and the bench showed no loss from leaving the words out.
2. **When nobody has a file any more, when is its index erased?** **Decided by the owner, 14
   December 2026: kept 30 days, as story notes are.** The recommendation was the next daily
   clean-up, because rebuilding costs only processor time; a reader who removes a book and adds it
   back the next week should not wait for it to be indexed again, and 30 days matches the privacy
   page's promise for notes (section 12).
3. **The privacy page wording** (section 12): the sentence on the index, and the separate sentence
   naming the text of a reader's books that is already kept in the database for search. Recommended:
   both.
4. **Deploys**: three, in order (steps 4, 5, 6), each with its switch, and the one-off backfill at the
   first. Optionally, a bounded spend on the paid evaluation after step 5.

## Later steps, not part of this record

Changing the sentence checker; a name-based spoiler rule; changing story memory; taking the read text
from `book_search_documents` instead of the file (so even chosen books open no file); local mode using
the same embedder; dropping the unused `chunks`, `chunk_embeddings` and `search_chunks_prefiltered`;
for very large shelves, `shared_buffers`, smaller vectors or an index with its own correctness test;
a name rule for choosing books on the home screen, if the evaluation points there; a chapter-number
step for the in-book reply (a question naming "chapter 12" reads that chapter's windows, if read),
which the order of section 7 leaves at recall at 6 of 0.55 against today's 0.61.

## What this record could not verify

1. The model's time per window and per question, and its memory, **on the server**: the bench and
   this record's own check ran on a Mac (Apple Silicon). Linux resident memory, how the container's
   memory limit counts mapped weight pages, and the speed of the server's processor are not
   measured. The budgets in section 8 are targets.
2. How long today's home reply takes on a large shelf, and the parse cache's hit rate: estimated
   from the code only.
3. The door's time at 40,000 and 400,000 windows: estimates, to be measured in step 5.
4. How far a meaning vector from the chosen model can be turned back into text. Published work shows
   it is partly possible for some models; it is not measured for this one.
5. Whether the order of section 7 gets index hits into the prompt often enough: the evaluation
   decides.

## Built on

(Each step adds its note here when merged.)
