"""``HostedBookStore``: a hosted reader's per-book story memory, read-only, for the checks and
the story memory screens.

ADR 0041 section 4 (part 4) and ADR 0042 part 4. The companion modules use ``store.book(book_id)``
for ``completion_frontier``, the name groups (``known_names.same_person_names``) and the fixed check
``score_recap`` that removes a sentence naming someone the reader has not met. Locally that is a
``MemoryDB``; here it is an immutable snapshot of what the door hands this reader of the edition of
their book's file (ADR 0044 section 4: only up to their own place; a reader owns no memory rows),
offering exactly the calls those modules make, with the local semantics:

- ``completion_frontier(atoms)``: the atoms, in order, whose chapter has a live completion
  receipt for its current content at that ordinal (``MemoryDB.completion_frontier``).
- ``view(bm)``: ``characters``, ``entities_of_type``, ``aliases_of``, ``chapter_summaries``,
  ``timeline``, ``chapters``, bounded by the predicates of the parity suite
  (``tests/parity/_adapters.py``): ``revealed_at <= bm``, not retracted, valid at ``bm``, aliases
  only of an entity visible at ``bm``, summaries only of a live chapter at or before ``bm``.
- ``_audit_all("entities" | "aliases" | "themes")``: every row handed, retracted ones included,
  as locally; the door hands none past the reader's place.
- ``later_name_check(bm, question)``: ``score_recap``'s question about later names, asked of the
  database (``story_memory_later_names``, migration 0035, ADR 0044 step 10), which holds every
  name of the edition and answers with the sentence's own words only. So a sentence naming
  someone the reader has not met is still caught, and no later name reaches this process.
- ``content_language()``, as locally.
- for the screens (``app.memory_views``, through ``ContentSnapshot``, which leaves out the
  chapters that are not part of the book proper as the local ``ContentMemory`` does):
  ``view(bm).relationships``, ``current_state`` and ``bio``, with the parity suite's predicates
  for edges and entity state; an end (``invalid_at``) is never handed out; and, from migration
  0062 (ADR 0063), ``participants_of`` and ``events_for`` with the local semantics.

Loading is one call of the door in one short transaction, so every table is read at one moment (a
receipt can never be seen without the rows published before it). One store is built per request;
it loads each book once and every later ``book()`` of that request, from any thread, gets the same
snapshot. Nothing outlives the store, so nothing is cached across requests. A snapshot that
cannot be loaded raises ``StoryMemoryUnavailable``: an empty snapshot would let every name through.
"""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from types import MappingProxyType

import psycopg

from app.hosted.companion import CompanionDatabaseBusy, OwnerBoundAdapter, as_uuid
from app.content_scope import excluded_ordinals
from app.hosted.tenant.models import OwnerId
from app.language import normalize_content_language

_ENTITY_TYPES = frozenset({"character", "place", "faction", "object"})

# The door (ADR 0042 section 3, ADR 0044 section 4, migration 0032), the only way a reader's
# story memory is read: for any live book of the reader whose file matches an edition on both
# fingerprints, the edition's rows up to the reader's own place, worked out in the database from
# the reader's rows: the book's content language and one JSON list per table. For a live book of
# theirs with no edition, one row with every list empty: the same answer as an edition read at
# place 0. It takes the book and nothing else; the reader is the transaction's owner setting.
DOOR = "SELECT * FROM public.story_memory_door(%(book)s)"

# The later-name check (ADR 0044 step 10, migration 0035): the reader's book, a ceiling on their
# place (it can only lower it), the sentence's words and the reader's own read words; the answer
# holds words of the sentence only, and ``complete`` false when a name of the edition has no
# words made from its present text (the reply then stops).
LATER_NAMES = """
SELECT * FROM public.story_memory_later_names(
  %(book)s, %(at_most)s, %(words)s::text[], %(folded)s::text[], %(read_any)s::text[],
  %(read_proper)s::text[], %(read_also)s::text[], %(read_not)s::text[])
"""


class StoryMemoryUnavailable(Exception):
    """A book's story memory could not be read. The reply stops; nothing is let through unchecked.

    The message names no book, person or row.
    """


def _ordinal(value, *, positive=True):
    if not isinstance(value, int) or isinstance(value, bool) or (positive and value < 1):
        raise ValueError("a story memory ordinal is malformed")
    return value


def _optional_ordinal(value):
    return None if value is None else _ordinal(value)


def _text(value, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise ValueError("a story memory text is malformed")
    return value


def _flag(value):
    if not isinstance(value, bool):
        raise ValueError("a story memory flag is malformed")
    return value


def _status(value):
    """How a person stands, as the local ``status_json`` decodes: a JSON object (the schema's own
    check). Copied, so a caller's change never reaches the snapshot."""
    if not isinstance(value, dict):
        raise ValueError("a story memory state is malformed")
    return json.loads(json.dumps(value))


def _rows(value):
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ValueError("a story memory table is malformed")
    return value


def _frozen(rows):
    return tuple(MappingProxyType(row) for row in rows)


class StoryMemorySnapshot:
    """One book's story memory as of one moment, immutable, safe to share between threads."""

    __slots__ = ("_language", "_chapters", "_completed", "_entities", "_aliases", "_themes",
                 "_events", "_summaries", "_edges", "_states", "_later")

    def __init__(self, payload, later=None) -> None:
        """``later(bm, question)`` asks the database about later names (``HostedBookStore``);
        a snapshot without it refuses that question rather than answer it from the handed rows,
        which hold no later name."""
        values = {"_language": payload["content_language"], "_later": later}
        values["_chapters"] = _frozen(
            {"chapter_key": _text(row["key"]), "revealed_at": _ordinal(row["ordinal"]),
             "title": _text(row["title"], optional=True),
             "part_label": _text(row["part_label"], optional=True),
             # A payload without a chapter's kind (one built by hand) holds an ordinary chapter.
             "kind": _text(row.get("kind", "body")), "live": _flag(row["live"])}
            for row in _rows(payload["chapters"]))
        # A chapter key is unique within a book incarnation (``chapters`` constraint).
        values["_completed"] = MappingProxyType(
            {_text(row["key"]): _ordinal(row["ordinal"]) for row in _rows(payload["completed"])})
        entities = []
        for row in _rows(payload["entities"]):
            kind = _text(row["type"])
            if kind not in _ENTITY_TYPES:
                raise ValueError("a story memory entity type is malformed")
            entities.append({
                "entity_id": _text(row["id"]), "canonical_name": _text(row["name"]), "type": kind,
                "revealed_at": _ordinal(row["revealed_at"]),
                "invalid_at": _optional_ordinal(row["invalid_at"]),
                "recorded_at": _text(row["recorded_at"]),
                "retracted_at": _text(row["retracted_at"], optional=True)})
        values["_entities"] = _frozen(entities)
        values["_aliases"] = _frozen(
            {"alias_id": _text(row["id"]), "entity_id": _text(row["entity_id"]),
             "surface_form": _text(row["surface_form"]),
             "revealed_at": _ordinal(row["revealed_at"]),
             "recorded_at": _text(row["recorded_at"]),
             "retracted_at": _text(row["retracted_at"], optional=True)}
            for row in _rows(payload["aliases"]))
        values["_themes"] = _frozen(
            {"theme_id": _text(row["id"]), "name": _text(row["name"]),
             "description": _text(row["description"], optional=True),
             "revealed_at": _ordinal(row["revealed_at"]),
             "invalid_at": _optional_ordinal(row["invalid_at"]),
             "recorded_at": _text(row["recorded_at"]),
             "retracted_at": _text(row["retracted_at"], optional=True)}
            for row in _rows(payload["themes"]))
        values["_events"] = _frozen(
            {"event_id": _text(row["id"]), "revealed_at": _ordinal(row["revealed_at"]),
             "invalid_at": _optional_ordinal(row["invalid_at"]),
             "order_idx": _ordinal(row["order_idx"], positive=False),
             "summary": _text(row["summary"]), "kind": _text(row["kind"], optional=True),
             "live": _flag(row["live"]),
             # Migration 0062 (ADR 0063); a door from before it hands none.
             "participants": tuple(
                 (_text(taking["id"]), _ordinal(taking["revealed_at"]))
                 for taking in _rows(row.get("participants", [])))}
            for row in _rows(payload["events"]))
        values["_summaries"] = _frozen(
            {"kind": _text(row["kind"]), "summary": _text(row["summary"]),
             "revealed_at": _ordinal(row["revealed_at"]),
             "invalid_at": _optional_ordinal(row["invalid_at"]), "live": _flag(row["live"]),
             "chapter_key": _text(row["chapter_key"]),
             "chapter_ordinal": _ordinal(row["chapter_ordinal"]),
             "chapter_live": _flag(row["chapter_live"])}
            for row in _rows(payload["summaries"]))
        values["_edges"] = _frozen(
            {"edge_id": _text(row["id"]), "src_entity": _text(row["src"]),
             "dst_entity": _text(row["dst"]), "rel_type": _text(row["type"]),
             "label": _text(row["label"], optional=True),
             "revealed_at": _ordinal(row["revealed_at"]),
             "invalid_at": _optional_ordinal(row["invalid_at"]), "live": _flag(row["live"])}
            for row in _rows(payload["edges"]))
        values["_states"] = _frozen(
            {"state_id": _text(row["id"]), "entity_id": _text(row["entity_id"]),
             "status": _status(row["status"]), "revealed_at": _ordinal(row["revealed_at"]),
             "invalid_at": _optional_ordinal(row["invalid_at"]), "live": _flag(row["live"])}
            for row in _rows(payload["states"]))
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError("a story memory snapshot cannot be changed")

    def __delattr__(self, name):
        raise AttributeError("a story memory snapshot cannot be changed")

    def __repr__(self) -> str:
        return "StoryMemorySnapshot(<one book>)"

    def completion_frontier(self, atoms):
        """The last ordinal of the leading atoms whose chapter memory is complete (0 if none)."""
        frontier = 0
        for atom in atoms:
            if self._completed.get(atom["key"]) != atom["ordinal"]:
                break
            frontier = atom["ordinal"]
        return frontier

    def content_language(self):
        language = normalize_content_language(self._language)
        if language != self._language:
            raise RuntimeError("content language metadata is malformed")
        return language

    def view(self, bookmark):
        return SnapshotView(self, bookmark)

    def has_rows(self):
        """Whether the door hands this reader any chapter of an edition. Before their first
        finished chapter it hands none, whether or not an edition exists (ADR 0044 section 4)."""
        return bool(self._chapters)

    def later_name_check(self, bookmark, question):
        """``score_recap``'s later names, from the database (``later_name_question`` is the
        question): which of the sentence's words name something revealed after ``bookmark``, or
        after the reader's place if that is lower. Only words of the sentence come back.
        Raises ``StoryMemoryUnavailable`` when it cannot be answered: a sentence is never let
        through unchecked."""
        if not isinstance(bookmark, int) or isinstance(bookmark, bool):
            raise ValueError(f"bookmark must be an int chapter ordinal, got {bookmark!r}")
        if self._later is None:
            raise StoryMemoryUnavailable("the later names cannot be checked")
        return self._later(bookmark, question)

    def _audit_all(self, table):
        """Every row handed of one of the three tables (none past the reader's place: the door
        hands none). As locally, only for the checks; never shown. ``score_recap`` asks the
        database about later names instead (``later_name_check``)."""
        rows = {"entities": self._entities, "aliases": self._aliases,
                "themes": self._themes}.get(table)
        if rows is None:
            raise ValueError("this table is not part of the hosted story memory")
        return [dict(row) for row in rows]


def _valid(row, bookmark):
    return row["invalid_at"] is None or row["invalid_at"] > bookmark


def _ordered(rows, *keys):
    """Rows sorted on ``keys``; equal keys keep the load order (insertion), as local ids do."""
    return sorted(rows, key=lambda row: tuple(row[key] for key in keys))


class SnapshotView:
    """The snapshot as of a chapter ordinal: the reads of a local ``BookmarkView`` the modules use.

    ``excluded_ordinals`` is the local ``BookmarkView``'s presentation scope (``ContentMemory``):
    rows stamped at a chapter that is not part of the book proper (a contents page, Project
    Gutenberg's own pages) are left out of every read, and so are the entities and chapters the
    reads close over. The checks pass none, as locally.
    """

    __slots__ = ("_memory", "bookmark", "_excluded")

    def __init__(self, memory: StoryMemorySnapshot, bookmark, *, excluded_ordinals=()) -> None:
        # As locally: an int ordinal only, or a malformed counter would show the whole book.
        if not isinstance(bookmark, int) or isinstance(bookmark, bool):
            raise ValueError(f"bookmark must be an int chapter ordinal, got {bookmark!r}")
        object.__setattr__(self, "_memory", memory)
        object.__setattr__(self, "bookmark", bookmark)
        object.__setattr__(self, "_excluded", frozenset(excluded_ordinals))

    def __setattr__(self, name, value):
        raise AttributeError("a story memory view cannot be changed")

    def _shown(self, row):
        """The funnel every read passes: revealed by the bookmark and not an excluded chapter."""
        return row["revealed_at"] <= self.bookmark and row["revealed_at"] not in self._excluded

    def _visible_entities(self):
        bookmark = self.bookmark
        return [row for row in self._memory._entities
                if self._shown(row) and row["retracted_at"] is None and _valid(row, bookmark)]

    def chapters(self):
        rows = [row for row in self._memory._chapters if self._shown(row) and row["live"]]
        return [{key: row[key] for key in ("chapter_key", "revealed_at", "title", "part_label")}
                for row in _ordered(rows, "revealed_at", "chapter_key")]

    def unremembered(self):
        """The ordinals of the live chapters shown here that Mothli could not make notes on
        (``chapters.kind``, ADR 0042 section 2). Hosted only: local mode never keeps one."""
        return sorted(row["revealed_at"] for row in self._memory._chapters
                      if self._shown(row) and row["live"] and row["kind"] == "unremembered")

    def entities_of_type(self, entity_type):
        rows = [row for row in self._visible_entities() if row["type"] == entity_type]
        return [{key: row[key] for key in ("entity_id", "canonical_name", "type", "revealed_at")}
                for row in _ordered(rows, "revealed_at")]

    def characters(self):
        return self.entities_of_type("character")

    def aliases_of(self, entity_id):
        if entity_id not in {row["entity_id"] for row in self._visible_entities()}:
            return []
        rows = [row for row in self._memory._aliases
                if row["entity_id"] == entity_id and self._shown(row)
                and row["retracted_at"] is None]
        return [{"surface_form": row["surface_form"], "revealed_at": row["revealed_at"]}
                for row in _ordered(rows, "revealed_at")]

    def alias_index(self):
        visible = {row["entity_id"] for row in self._visible_entities()}
        return self._aliases_for(visible)

    def _aliases_for(self, visible):
        aliases = {}
        for row in _ordered(self._memory._aliases, "revealed_at"):
            entity = row["entity_id"]
            if entity in visible and self._shown(row) and row["retracted_at"] is None:
                aliases.setdefault(entity, []).append(row["surface_form"])
        return aliases

    def _participants(self, event):
        # A visible event can still have a participant known only from an
        # excluded chapter, such as a family tree.
        return (entity for entity, chapter in event["participants"]
                if chapter <= self.bookmark and chapter not in self._excluded)

    def roster_index(self):
        """Batch the visible names, participations and current states for the whole map."""
        visible = {row["entity_id"] for row in self._visible_entities()}
        aliases, events, states = self._aliases_for(visible), {}, {}
        for event in self._live_events():
            for entity in self._participants(event):
                if entity in visible:
                    events.setdefault(entity, set()).add(event["event_id"])
        for row in _ordered(self._memory._states, "revealed_at"):
            entity = row["entity_id"]
            if entity in visible and self._shown(row) and row["live"] and _valid(row, self.bookmark):
                states[entity] = row["revealed_at"], _status(row["status"])
        return aliases, events, states

    def relationship_history(self):
        """Bound a second time: the door clipped at the reader's place, not the scrubber."""
        visible = {row["entity_id"] for row in self._visible_entities()}
        return [{**row, "invalid_at": None if _valid(row, self.bookmark) else row["invalid_at"]}
                for row in _ordered(self._memory._edges, "revealed_at")
                if self._shown(row) and row["live"]
                and row["src_entity"] in visible and row["dst_entity"] in visible]

    def relationships(self):
        """Edges valid at the bookmark between two visible entities. As locally, an edge's
        ``invalid_at`` is never handed out: when a tie ends is news about that later chapter."""
        bookmark = self.bookmark
        visible = {row["entity_id"] for row in self._visible_entities()}
        rows = [row for row in self._memory._edges
                if self._shown(row) and row["live"] and _valid(row, bookmark)
                and row["src_entity"] in visible and row["dst_entity"] in visible]
        return [{**{key: row[key] for key in ("edge_id", "src_entity", "dst_entity", "rel_type",
                                              "label", "revealed_at")}, "invalid_at": None}
                for row in _ordered(rows, "revealed_at")]

    def current_state(self, entity_id):
        """How a visible entity stands at the bookmark: its latest state still valid there (the
        last recorded among those revealed at the same chapter, as the local highest id), with no
        word of when it ends."""
        if entity_id not in {row["entity_id"] for row in self._visible_entities()}:
            return None
        bookmark = self.bookmark
        latest = None
        for row in self._memory._states:
            if (row["entity_id"] == entity_id and self._shown(row) and row["live"]
                    and _valid(row, bookmark)
                    and (latest is None or row["revealed_at"] >= latest["revealed_at"])):
                latest = row
        if latest is None:
            return None
        return {"state_id": latest["state_id"], "revealed_at": latest["revealed_at"],
                "status": json.loads(json.dumps(latest["status"]))}

    def bio(self, entity_id):
        """A visible entity's identity at the bookmark, or None: the fields of the local ``bio``
        that a person's card reads (not ``appears_in_events``, which nothing hosted asks for)."""
        entity = next((row for row in self._visible_entities() if row["entity_id"] == entity_id),
                      None)
        if entity is None:
            return None
        state = self.current_state(entity_id)
        return {"name": entity["canonical_name"], "type": entity["type"],
                "first_seen": entity["revealed_at"],
                "aliases": [row["surface_form"] for row in self.aliases_of(entity_id)],
                "state": state["status"] if state else None}

    def chapter_summaries(self):
        bookmark = self.bookmark
        rows = [row for row in self._memory._summaries
                if row["kind"] == "chapter" and self._shown(row) and row["live"]
                and _valid(row, bookmark) and row["chapter_live"]
                and row["chapter_ordinal"] <= bookmark
                and row["chapter_ordinal"] not in self._excluded]
        return [{key: row[key] for key in ("chapter_key", "revealed_at", "summary")}
                for row in _ordered(rows, "revealed_at")]

    def _live_events(self):
        bookmark = self.bookmark
        return [row for row in self._memory._events
                if self._shown(row) and row["live"] and _valid(row, bookmark)]

    def timeline(self):
        return [{key: row[key] for key in ("event_id", "revealed_at", "order_idx", "summary",
                                            "kind")}
                for row in _ordered(self._live_events(), "revealed_at", "order_idx")]

    def participants_of(self, event_id):
        """The visible entities taking part in a visible event, as locally: each participation
        revealed by the bookmark."""
        event = next((row for row in self._live_events() if row["event_id"] == event_id), None)
        taking = set(self._participants(event)) if event else set()
        rows = [row for row in self._visible_entities() if row["entity_id"] in taking]
        return [{key: row[key] for key in ("entity_id", "canonical_name", "type")}
                for row in _ordered(rows, "revealed_at")]

    def events_for(self, entity_id):
        """The visible events a visible entity takes part in, as locally: each participation
        revealed by the bookmark."""
        if entity_id not in {row["entity_id"] for row in self._visible_entities()}:
            return []
        rows = [row for row in self._live_events() if entity_id in self._participants(row)]
        return [{key: row[key] for key in ("event_id", "revealed_at", "summary")}
                for row in _ordered(rows, "revealed_at")]


class ContentSnapshot:
    """The hosted ``ContentMemory`` (``app/content_scope.py``): what the story memory screens
    read, with the chapters that are not part of the book proper left out, as locally."""

    __slots__ = ("_memory", "_excluded")

    def __init__(self, memory: StoryMemorySnapshot, manifest) -> None:
        self._memory = memory
        self._excluded = excluded_ordinals(manifest)

    def view(self, bookmark):
        return SnapshotView(self._memory, bookmark, excluded_ordinals=self._excluded)


# A ``story_memory`` job of this book still to run (ADR 0042 section 6). A run past a chapter
# guard or the notes ceiling asks for its next run at the next UTC midnight (ADR 0044 section 5,
# ``app/hosted/companion/jobs.py``): that one is waiting for tomorrow; any other is under way or
# about to be. The latest failure matters only while notes are owed, and only its category
# (never the chapter, source, provider or error) reaches the reader.
_MEMORY_JOBS = """
SELECT job.state, job.attempt_count, job.sanitized_error,
       job.completed_at > now() - interval '5 minutes' AS cooling,
       job.run_after >= (date_trunc('day', now() AT TIME ZONE 'UTC') + interval '1 day')
                        AT TIME ZONE 'UTC' AS tomorrow
FROM public.jobs AS job
JOIN public.books AS book
  ON (book.owner_id, book.id, book.incarnation)
   = (job.owner_id, job.book_id, job.book_incarnation)
WHERE job.owner_id=%s AND job.book_id=%s AND job.kind='story_memory'
  AND book.deleted_at IS NULL
ORDER BY (job.state IN ('pending', 'leased', 'running')) DESC,
         (job.state IN ('leased', 'running')) DESC, job.updated_at DESC,
         (job.state='failed') DESC, job.created_at DESC
LIMIT 1
"""


class HostedBookStore(OwnerBoundAdapter):
    """The companion's ``store`` for one hosted reader. Build one per request (or per job):
    ``HostedBookStore(dsn, owner_id)``; ``with store.book(book_id) as mem:`` as locally."""

    __slots__ = ("_snapshots", "_loading")

    def __init__(self, dsn: str, owner_id: OwnerId) -> None:
        super().__init__(dsn, owner_id)
        object.__setattr__(self, "_snapshots", {})
        object.__setattr__(self, "_loading", threading.Lock())

    @contextmanager
    def book(self, book_id):
        """Yield this reader's story memory of one of their live books.

        Raises ``LookupError`` for a book that is not theirs or not live, and
        ``StoryMemoryUnavailable`` when it cannot be read; never an empty stand-in.
        """
        yield self._snapshot(book_id)

    def memory_job(self, book_id, *, details=False):
        """How building this book's story memory stands: ``"running"`` while a job is under way
        or about to be, ``"waiting"`` when the only one waits for the reader's next day, None
        when there is none. A book that is not this reader's has none."""
        try:
            book = as_uuid(book_id)
        except LookupError:
            return None
        with self._transaction() as conn:
            job = conn.execute(_MEMORY_JOBS, (self._owner.value, book)).fetchone()
        if job is None:
            return None
        if job["state"] in ("leased", "running"):
            return "running"
        if job["state"] == "pending":
            if details and job["attempt_count"]:
                return "retrying"
            if job["tomorrow"]:
                return "waiting"
            return "queued" if details else "running"
        if details and job["state"] == "failed":
            error = job["sanitized_error"] or {}
            if error.get("code") in ("source_integrity", "source_missing", "too_many_unremembered") or (
                    error.get("code") == "internal_error" and not error.get("retryable")):
                return "unavailable"
            if job["cooling"]:
                return "paused"
        return None

    def _snapshot(self, book_id) -> StoryMemorySnapshot:
        book = as_uuid(book_id)
        with self._loading:
            snapshot = self._snapshots.get(book)
            if snapshot is None:
                snapshot = self._snapshots[book] = self._load(book)
            return snapshot

    def _load(self, book) -> StoryMemorySnapshot:
        """The door's answer, and nothing else (ADR 0044 section 4): the edition of the reader's
        file up to their place, or, for a book of theirs with no edition, the same empty answer
        as an edition read at place 0. A reader's own memory rows, if any, are never read."""
        try:
            with self._transaction() as conn:
                payload = conn.execute(DOOR, {"book": book}).fetchone()
        except (CompanionDatabaseBusy, psycopg.Error) as exc:
            raise StoryMemoryUnavailable("the story memory could not be read") from exc
        if payload is None:
            raise LookupError("unknown book")
        try:
            return StoryMemorySnapshot(
                payload, later=lambda bookmark, question: self._later_names(book, bookmark,
                                                                            question))
        except (KeyError, TypeError, ValueError) as exc:
            raise StoryMemoryUnavailable("the story memory is malformed") from exc

    def _later_names(self, book, bookmark, question) -> dict:
        """One call of the later-name check for this reader's book (``LATER_NAMES``)."""
        try:
            with self._transaction() as conn:
                row = conn.execute(LATER_NAMES, {"book": book, "at_most": bookmark,
                                                 **question}).fetchone()
        except (CompanionDatabaseBusy, psycopg.Error) as exc:
            raise StoryMemoryUnavailable("the later names could not be checked") from exc
        if row is None or row["complete"] is not True:
            raise StoryMemoryUnavailable("the later names could not be checked")
        return row
