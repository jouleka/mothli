# ADR 0063 — Places, groups and things; a name search over the pages read; the encounter history

**Status:** Proposed (2026-12-15). Accepted when merged. Adds three routes and two fields on the
card; changes no existing route's shape. Hosted mode gains migration 0062.

## In plain words

**What is wrong.** Story memory already keeps places, groups (factions) and things (objects),
and who takes part in each event, but the reader is shown people only. A name with no card can
not be looked for at all. "Where did I last see them?" gives one scene and nothing before it.

**What this record decides.**

1. **The roster** (`entity_roster`, `backend/app/memory_views.py`): the people exactly as the
   Cast shows them (`graph_payload`), then the places, groups and things as of the reader's
   chapter, with duplicates folded at view time (same kind, same name once accents, case, a
   leading "the", or "a"/"an" before an ordinary word, and punctuation are set aside; the earliest
   stays, the others' names become its aliases, their ids answer with it, and its note is the one
   noted last). Stored rows are not changed. A non-person is
   **listed** (browsed) when it has a proper name, a visible tie, or two visible events; the
   others stay in the roster only so that a name is credited to the right owner.
2. **`GET /api/books/{id}/entities?bookmark=`**: the listed entries with their first chapter and,
   for non-people, the last state note as of the chapter.
3. **`/character/{id}`** gains `note` and `related` (for a non-person: the people in the events it
   takes part in, most shared first, at most 8; empty for people). Nothing else on it changes.
4. **`POST /api/books/{id}/character/{entity_id}/encounters`**: the chapters whose read text names
   the entry, latest first, 12 at a time, each with a count, one or two scenes (the shapes
   `/last-scene` returns) and up to three of story memory's events there; and the first mention.
   With `together`, the places where a name of each is found within 240 characters of the other
   in one read stretch (a co-mention, never called a meeting).
5. **`POST /api/books/{id}/mentions`**: for a name with no card. The query's words are matched
   against the words of the read text only: exactly, else, for a query word of four letters or
   more, a proper word one or two edits away or sounding the same (`phonetic_key`,
   `backend/app/story_index.py`). The words found are looked for in a row, whatever punctuation
   the book puts between them, else the longest query word's alone; when the longest query word
   has none, nothing is shown.
6. **Whose name a word is** (`name_finder`, `backend/app/last_scene.py`, for the history, the
   pairs and `/last-scene` alike): the canonical name and the name-like aliases, in the book's
   spelling (a straight apostrophe in story memory is the book's curly one), when one entry
   alone has them. Story memory often lists no bare form ("Jonathan Harker" with no "Jonathan",
   "Mr. Bingley" with no "Bingley"; seen in production memory), so a person's own name words
   count too: each word of three letters or more after the title, when all of them are
   capitalised, that is no title, is in no name of any other entry, and that the pages read do
   not also write in lowercase. Nothing is stored and no book is processed again.
7. **`/character/{id}/last-scene`** answers for a place, group or thing as for a person: it reads
   the whole roster, as the history does, so the two agree.

No model is called and no job, setting or dependency is added. Both modes run the same code
(`backend/app/story_index.py`, `backend/app/last_scene.py`, `backend/app/memory_views.py`).

## Spoiler bounds

- Story memory is read only through `clamp(...)` and `mem.view(eff)`, as the Cast and the card
  are: no entry, alias, note, event, participation or related person revealed after the chapter.
- The book's text is read only in the reader's read stretches, in chapters of the book proper,
  up to the page anchor (validated as `/last-scene` validates it: a changed reading pass is a
  409). Each stretch is searched on its own, so text the reader has not read never decides
  whether a word is whole, never joins two names, never enters the vocabulary of the name search
  and never changes a count, an order, `next`, `first` or `matched`.
- Only names owned by that one entry count ("Castle Dracula" is not "Dracula"; a name two entries
  share is credited to neither).
- Hosted: GET through the Cast's gate, the two POSTs through the writer's gate (consent, then plan,
  before anything is read), like `/last-scene`. A book that is not the reader's is a 404.

Measured on a synthetic 117-chapter, 2.6 M-character book with 557 names and one name 2,348
times: an encounter history in about 35 ms, a name search in 100 to 250 ms.

## What does not change

`/graph` and `/character/{id}` (but the two new fields) answer exactly as before.
`/character/{id}/last-scene` keeps its shape and its bounds; which name it finds differs in three
ways, each the same in every read. A name is matched inside one read stretch alone: a name cut by
the edge of what was read is not looked at across that edge, and a word or a longer name that
runs on past the edge does not hide the read part of it ("Castle" unread before "Dracula" read).
It reads the whole roster, so a place's or a thing's longer name is no longer a mention of the
person in it. And a person's own name words count (point 6), so it finds the latest plain
"Elizabeth" where it found only the latest "Lizzy".

## Migration and how to turn it back

Migration 0062 (`backend/app/hosted/schema/0062_door_hands_event_participants.sql`) replaces
`story_memory_door` with 0033's definition plus one field: each event's `participants`, only those
whose own row and whose entity are revealed by the reader's place and not withdrawn, each with
the chapter it was recorded at, so a view as of an earlier chapter leaves later ones out. It is
`CREATE OR REPLACE`: owner and privileges stay. The code reads a door without the field as
having no participants.

To go back: `backend/scripts/rollback_0062_door_hands_event_participants.sql` puts 0033's door
back and removes the migration's record; nothing is lost. The newer code still works on it
(non-people then show no related people and the history no notes).
