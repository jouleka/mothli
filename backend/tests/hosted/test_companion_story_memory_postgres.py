"""The story memory screens in hosted mode (ADR 0042 part 4), against real PostgreSQL.

The cast (``/graph``), a person's card (``/character/{id}``), the story so far (``/notes``) and
progress (``/ingest``), served from the edition of the reader's file through the door (ADR 0044:
a reader owns no story memory row; until ADR 0044 step 5 these tests seeded a reader's own rows,
which the web process no longer reads). The rows are seeded here the way the parity suite seeds
them, into the edition. Two readers of one file through the hosted HTTP app on the RLS-enforced
tenant role, and again through a superuser connection where only the code's own predicates keep
them apart; the reader's place decided by the read map even when a device has pushed the chapter
counter ahead; and the "running", "waiting" and empty answers the panels show.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.hosted.auth.api import CSRF_HEADER
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.tenant.models import OwnerId
from app.hosted.tenant.repository import PostgresTenantRepository
from app.main import create_app
from tests._alice_shaped import alice_shaped_epub
from tests.hosted import test_tenant_postgres as tenant_gate
from tests.hosted.test_companion_read_map_postgres import (
    give_the_plan,
    hosted_settings,
    signed_in,
    upload,
)
from tests.hosted.test_tenant_postgres import UnusedOIDCClient, _become

pytestmark = pytest.mark.postgres

admin_dsn = tenant_gate.admin_dsn
database = tenant_gate.database
tenant_dsn = tenant_gate.tenant_dsn

ROUTES = ("/graph", "/character/{person}", "/notes", "/ingest")

# The memory extraction would publish for the Lamp Tales book (``tests/_alice_shaped.py``):
# chapter 1 is its cover and 2 Project Gutenberg's own page, so only 3 to 5 are the book proper.
# Each kind of row the screens read, at a chapter before, at and after the places walked.
TITLES = {1: "Cover", 2: "Gutenberg's page", 3: "Down the Lamp-Hole", 4: "The Pool of Oil",
          5: "A Wick-Race"}
SUMMARIES = {2: "Gutenberg's page lists the chapters.", 3: "Mara falls into the lamp-hole.",
             4: "Corvus finds a pool of oil.", 5: "Vex wins the wick-race."}
# (key, name, type, revealed_at, invalid_at, retracted)
PEOPLE = [
    ("reader", "Gutenberg Reader", "character", 2, None, False),   # on a page that is no chapter
    ("mara", "Mara", "character", 3, None, False),
    ("hole", "The Lamp-Hole", "place", 3, None, False),
    ("wick", "Old Wick", "character", 3, 4, False),               # gone from chapter 4 on
    ("corvus", "Corvus", "character", 4, None, False),
    ("father", "Father Corvus", "character", 4, None, False),     # the same man, split
    ("ghost", "Ghost", "character", 4, None, True),               # withdrawn
    ("vex", "Vex", "character", 5, None, False),                  # met last
]
# (person, surface, revealed_at, retracted)
ALIASES = [("mara", "Mar", 3, False), ("father", "the Father", 4, False),
           ("mara", "Lampy", 4, True), ("corvus", "Cor", 5, False),
           ("vex", "the Lamplighter", 5, False)]
# (key, src, dst, type, label, revealed_at, invalid_at)
TIES = [
    ("reads", "reader", "mara", "other", "reads about", 2, None),
    ("lives", "mara", "hole", "other", "lives in", 3, None),
    ("dreams", "mara", "vex", "love", "dreams of", 3, None),       # of someone not met yet
    ("walks", "mara", "corvus", "friend", "walks with", 4, 5),     # ends in chapter 5
    ("blesses", "father", "mara", "family", "blesses", 4, None),
    ("argues", "mara", "corvus", "rival", "argues with", 5, None),
]
# (summary, revealed_at, order_idx, kind, invalid_at)
EVENTS = [("A cover is printed.", 2, 1, "beat", None),
          ("Mara falls down the lamp-hole.", 3, 1, "beat", None),
          ("A rumour of oil spreads.", 3, 2, "rumor", 4),
          ("Corvus finds the pool.", 4, 1, "beat", None),
          ("Vex wins the wick-race.", 5, 1, "beat", None)]
# (person, status, revealed_at, invalid_at)
STATES = [("mara", {"mood": "curious"}, 3, 5), ("corvus", {"place": "the pool"}, 4, None),
          ("mara", {"mood": "brave"}, 5, None)]


def _digest(ordinal: int) -> str:
    return hashlib.sha256(f"chapter {ordinal}".encode()).hexdigest()


def book_keys(app, owner: uuid.UUID, book: str) -> dict[int, str]:
    """The book's own chapter keys (``<book id>:<file>``), which memory chapters must carry."""
    catalog = HostedCompanionCatalog(app.state.companion_dsn, OwnerId(owner))
    source = HostedBookSource(app.state.object_storage, catalog, app.state.companion_sources)
    manifest, _chapters = source.verified_source(book, catalog.get_book(book))
    return {atom["ordinal"]: atom["key"] for atom in manifest["atoms"]}


def seed_story_memory(dsn: str, owner: uuid.UUID, book: str, keys: dict[int, str], *,
                      receipts=(1, 2, 3, 4), people=PEOPLE, aliases=ALIASES, ties=TIES,
                      events=EVENTS, states=STATES, participants=()) -> dict[str, str]:
    """Write the memory rows past row-level security, as the parity suite does; ``{key: id}``.

    Every row hangs from chapter 3's receipt (the schema wants a receipt behind each). Rows are
    recorded a millisecond apart in the order given, as extraction publishes them.
    ``participants``: (event summary, person, revealed_at)."""
    ids: dict[str, str] = {}
    clock = iter(datetime(2026, 1, 1, tzinfo=UTC) + timedelta(milliseconds=n)
                 for n in range(10_000))
    with psycopg.connect(dsn) as conn, conn.transaction():
        incarnation = conn.execute("SELECT incarnation FROM books WHERE owner_id=%s AND id=%s",
                                   (owner, book)).fetchone()[0]
        scope = (owner, uuid.UUID(book), incarnation)
        chapters = {}
        for ordinal, key in keys.items():
            chapters[ordinal] = uuid.uuid4()
            conn.execute("INSERT INTO chapters (owner_id,book_id,book_incarnation,id,chapter_key,"
                         "revealed_at,title,content_hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, chapters[ordinal], key, ordinal, TITLES.get(ordinal),
                          _digest(ordinal)))
            conn.execute("INSERT INTO ingested_chapters (owner_id,book_id,book_incarnation,"
                         "chapter_id,content_hash,completed_at) VALUES (%s,%s,%s,%s,%s,now())",
                         (*scope, chapters[ordinal], _digest(ordinal)))
            if ordinal not in receipts:   # written, then withdrawn: this chapter is not complete
                conn.execute("UPDATE ingested_chapters SET retracted_at=now() WHERE owner_id=%s "
                             "AND book_id=%s AND chapter_id=%s", (owner, scope[1],
                                                                  chapters[ordinal]))
        anchor = chapters[3]
        for ordinal, summary in SUMMARIES.items():
            if ordinal in chapters:
                for kind in ("chapter", "rolling-recap"):
                    conn.execute("INSERT INTO chapter_summaries (owner_id,book_id,book_incarnation,"
                                 "id,source_chapter_id,kind,summary,revealed_at) "
                                 "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                                 (*scope, uuid.uuid4(), chapters[ordinal], kind, summary, ordinal))
        for key, name, kind, revealed_at, invalid_at, retracted in people:
            ids[key] = str(uuid.uuid4())
            conn.execute("INSERT INTO entities (owner_id,book_id,book_incarnation,id,"
                         "source_chapter_id,canonical_name,entity_type,revealed_at,invalid_at,"
                         "recorded_at,retracted_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, ids[key], anchor, name, kind, revealed_at, invalid_at,
                          next(clock), datetime(2026, 2, 1, tzinfo=UTC) if retracted else None))
        for person, surface, revealed_at, retracted in aliases:
            conn.execute("INSERT INTO aliases (owner_id,book_id,book_incarnation,id,entity_id,"
                         "source_chapter_id,surface_form,revealed_at,recorded_at,retracted_at) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, uuid.uuid4(), ids[person], anchor, surface, revealed_at,
                          next(clock), datetime(2026, 2, 1, tzinfo=UTC) if retracted else None))
        for key, src, dst, kind, label, revealed_at, invalid_at in ties:
            ids[key] = str(uuid.uuid4())
            conn.execute("INSERT INTO edges (owner_id,book_id,book_incarnation,id,"
                         "source_chapter_id,src_entity_id,dst_entity_id,relationship_type,label,"
                         "revealed_at,invalid_at,recorded_at) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, ids[key], anchor, ids[src], ids[dst], kind, label, revealed_at,
                          invalid_at, next(clock)))
        happened = {}
        for summary, revealed_at, order_idx, kind, invalid_at in events:
            happened[summary] = uuid.uuid4()
            conn.execute("INSERT INTO events (owner_id,book_id,book_incarnation,id,"
                         "source_chapter_id,order_idx,summary,kind,revealed_at,invalid_at,"
                         "recorded_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, happened[summary], anchor, order_idx, summary, kind,
                          revealed_at, invalid_at, next(clock)))
        for summary, person, revealed_at in participants:
            conn.execute("INSERT INTO event_participants (owner_id,book_id,book_incarnation,"
                         "event_id,entity_id,source_chapter_id,revealed_at,recorded_at)"
                         " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, happened[summary], ids[person], anchor, revealed_at,
                          next(clock)))
        for person, status, revealed_at, invalid_at in states:
            conn.execute("INSERT INTO entity_state (owner_id,book_id,book_incarnation,id,"
                         "entity_id,source_chapter_id,status,revealed_at,invalid_at,recorded_at) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (*scope, uuid.uuid4(), ids[person], anchor, Jsonb(status), revealed_at,
                          invalid_at, next(clock)))
    return ids


def edition_for(dsn: str, owner: uuid.UUID, book: str) -> tuple[uuid.UUID, str]:
    """(notes account, edition id) of the live edition of a reader's book's file, made as a
    reader's first run makes it (``PostgresWorkerRepository.edition_of``) if there is none yet:
    a bare book of the notes account with the same two fingerprints, marked as the edition."""
    with psycopg.connect(dsn) as conn, conn.transaction():
        mine = conn.execute("SELECT file_hash,split_hash,content_language,book_type FROM books"
                            " WHERE owner_id=%s AND id=%s", (owner, book)).fetchone()
        [(account,)] = conn.execute("SELECT account_id FROM notes_account").fetchall()
        found = conn.execute("SELECT id FROM books WHERE owner_id=%s AND file_hash=%s"
                             " AND split_hash=%s AND edition_of IS NOT NULL"
                             " AND deleted_at IS NULL", (account, mine[0], mine[1])).fetchone()
        if found is None:
            found = conn.execute(
                "INSERT INTO books (owner_id,title,schema_version,file_hash,split_hash,"
                "content_language,book_type,edition_of) VALUES (%s,%s,1,%s,%s,%s,%s,%s)"
                " RETURNING id", (account, f"edition {mine[0][:12]}", *mine, account)).fetchone()
    return account, str(found[0])


def seed_edition(dsn: str, owner: uuid.UUID, book: str, keys: dict[int, str],
                 **rows) -> dict[str, str]:
    """``seed_story_memory`` into the edition of the reader's book's file (ADR 0044: a reader
    owns no story memory row; the door hands them the edition's, up to their place), keyed as a
    run publishes them (``<edition id>:<file part>``, which the door hands back as the reader's
    own chapter keys). ``{key: id}``."""
    account, edition = edition_for(dsn, owner, book)
    return seed_story_memory(dsn, account, edition,
                             {ordinal: f"{edition}:{key.split(':', 1)[1]}"
                              for ordinal, key in keys.items()}, **rows)


def complete_chapter(dsn: str, owner: uuid.UUID, book: str, ordinal: int) -> None:
    """Chapter ``ordinal``'s memory becomes complete: its receipt is live again. ``owner`` and
    ``book`` are where the rows are: an edition's (``edition_for``)."""
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "UPDATE ingested_chapters AS receipt SET retracted_at=NULL FROM chapters AS chapter "
            "WHERE (chapter.owner_id,chapter.book_id,chapter.id)"
            "=(receipt.owner_id,receipt.book_id,receipt.chapter_id) "
            "AND chapter.owner_id=%s AND chapter.book_id=%s AND chapter.revealed_at=%s",
            (owner, book, ordinal))


class Shelf:
    """The hosted app for readers A and B, on the given database role."""

    def __init__(self, dsn: str, readers: dict, tmp_path, *, superuser: bool) -> None:
        self.tokens, sessions = signed_in(readers)
        extra = {"tenant_repository": _SuperuserRepository(dsn)} if superuser else {}
        self.app = create_app(hosted_settings(dsn, tmp_path / "objects"),
                              auth_repository=sessions, oidc_client=UnusedOIDCClient(),
                              auth_clock=lambda: datetime(2026, 7, 16, 12, tzinfo=UTC), **extra)
        self.client = TestClient(self.app, base_url="https://reader.example")

    def __enter__(self):
        self.client.__enter__()
        return self

    def __exit__(self, *exc):
        self.client.__exit__(*exc)

    def as_reader(self, label: str) -> str:
        return _become(self.client, self.tokens, label)

    def get(self, label: str, book: str, route: str, person: str = "", **query):
        csrf = self.as_reader(label)
        return self.client.get(f"/api/books/{book}" + route.format(person=person), params=query,
                               headers={CSRF_HEADER: csrf})

    def read(self, label: str, book: str, atoms, read=True) -> None:
        csrf = self.as_reader(label)
        answer = self.client.put(f"/api/books/{book}/read-chapters",
                                 json={"atoms": list(atoms), "read": read},
                                 headers={CSRF_HEADER: csrf})
        assert answer.status_code == 200, answer.text


class _SuperuserRepository(PostgresTenantRepository):
    """The real repository on a superuser connection (row-level security does not apply)."""

    async def check_runtime_role(self) -> None:
        return None


def _cast(answer) -> list[str]:
    return [person["canonical_name"] for person in answer.json()["characters"]]


def _readers_shelf(shelf: Shelf, database: str, readers: dict, **rows):
    """A's book, read through chapter 4; B's own copy of the same file, read through chapter 3;
    the edition of that file, seeded."""
    book_a = upload(shelf.client, shelf.tokens, "a", alice_shaped_epub())
    ids = seed_edition(database, readers["a"], book_a,
                       book_keys(shelf.app, readers["a"], book_a), **rows)
    shelf.read("a", book_a, [3, 4])
    book_b = upload(shelf.client, shelf.tokens, "b", alice_shaped_epub())
    shelf.read("b", book_b, [3])
    return book_a, book_b, ids


@pytest.mark.parametrize("role", ["tenant", "superuser"])
def test_second_reader_gets_first_readers_story_memory_as_missing_on_every_route(
    role, tenant_dsn: str, database: str, tmp_path
) -> None:
    """The break it catches: any of the four routes that tells reader B that A's book exists (a
    status or body other than a random id's) or shows B anything through A's book; or B's own
    copy of the same file handed the shared notes past B's own place (A's place, or the
    edition's end): a person, tie, note or progress of chapter 4 that only A has finished. Run
    on the RLS-enforced tenant role and on a superuser connection, where only the routes' own
    predicates and the door stand between them. (Until ADR 0044 step 5 B's copy held B's own
    rows; a reader owns none now, and the edition is shared, each reader to their place.)"""
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, owner in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)",
                          (owner, f"Reader {label.upper()}"))
    give_the_plan(database, *readers.values())
    dsn = tenant_dsn if role == "tenant" else database
    with Shelf(dsn, readers, tmp_path, superuser=role == "superuser") as shelf:
        book_a, book_b, ids = _readers_shelf(shelf, database, readers)
        seen_by_a = [shelf.get("a", book_a, route, ids["mara"]).json() for route in ROUTES]
        assert _cast(shelf.get("a", book_a, "/graph")) == ["Mara", "Corvus"]
        missing = str(uuid.uuid4())
        for route in ROUTES:
            for person in (ids["mara"], ids["corvus"], missing):
                hidden = shelf.get("b", book_a, route, person)
                absent = shelf.get("b", missing, route, person)
                assert (hidden.status_code, hidden.json()) == (absent.status_code, absent.json())
                assert (hidden.status_code, hidden.json()) == (404, {"detail": "unknown book"})
                assert hidden.headers["cache-control"] == "private, no-store"
        # B's own copy of the same file: the edition up to B's place (chapter 3), not A's.
        assert _cast(shelf.get("b", book_b, "/graph", bookmark=99)) == ["Mara", "Old Wick"]
        notes = shelf.get("b", book_b, "/notes", bookmark=99).json()
        assert [person["name"] for person in notes["cast"]] == ["Mara", "Mar", "Old Wick"]
        assert [chapter["revealed_at"] for chapter in notes["chapters"]] == [3]
        assert shelf.get("b", book_b, "/ingest").json()["ingest_progress"] == 3
        assert shelf.get("b", book_b, "/character/{person}", ids["mara"]).status_code == 200
        for person in (ids["corvus"], ids["father"], ids["vex"], missing):
            card = shelf.get("b", book_b, "/character/{person}", person)
            assert (card.status_code, card.json()) == (404, {"detail": "unknown character"})
        shown_to_b = "".join(shelf.get("b", book_b, route, ids["mara"], bookmark=99).text
                             for route in ROUTES)
        for later in ("Corvus", "Pool of Oil", "pool", "walks with", "Vex", "Lamplighter"):
            assert later not in shown_to_b, later
        # And B's reading changed nothing A is shown.
        assert [shelf.get("a", book_a, route, ids["mara"]).json() for route in ROUTES] \
            == seen_by_a


def test_the_place_is_the_read_map_even_when_a_device_pushes_the_counter_ahead(
    tenant_dsn: str, database: str, tmp_path
) -> None:
    """The break it catches: views clamped to the chapter counter alone, which a stale device's
    position report raises past what the read map says was read (open items, ADR 0041 part 1):
    the reader would see people of chapters they have not finished."""
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for owner in readers.values():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,'Reader')", (owner,))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book = upload(shelf.client, shelf.tokens, "a", alice_shaped_epub())
        ids = seed_edition(database, readers["a"], book, book_keys(shelf.app, readers["a"], book),
                           receipts=(1, 2, 3, 4, 5))
        shelf.read("a", book, [3])
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE reading_state SET bookmark=5 WHERE owner_id=%s AND book_id=%s",
                         (readers["a"], book))
        graph = shelf.get("a", book, "/graph", bookmark=5)
        assert graph.json()["as_of_chapter"] == 3
        assert _cast(graph) == ["Mara", "Old Wick"]
        assert shelf.get("a", book, "/notes").json()["as_of_chapter"] == 3
        assert shelf.get("a", book, "/character/{person}", ids["corvus"]).status_code == 404
        # The read map moves the place, both ways.
        shelf.read("a", book, [4, 5])
        assert "Vex" in _cast(shelf.get("a", book, "/graph"))
        shelf.read("a", book, [4], read=False)
        assert _cast(shelf.get("a", book, "/graph")) == ["Mara", "Old Wick"]


def _memory_job(database: str, owner: uuid.UUID, book: str, *, state: str, run_after: str):
    with psycopg.connect(database) as conn:
        incarnation = conn.execute("SELECT incarnation FROM books WHERE id=%s",
                                   (book,)).fetchone()[0]
        conn.execute("DELETE FROM jobs WHERE owner_id=%s AND kind='story_memory'", (owner,))
        conn.execute(
            "INSERT INTO jobs (owner_id,book_id,book_incarnation,kind,state,idempotency_key,"
            f"run_after) VALUES (%s,%s,%s,'story_memory',%s,%s,{run_after})",
            (owner, book, incarnation, state, f"story-memory:{uuid.uuid4()}"))


def test_progress_says_running_waiting_or_nothing_and_a_book_with_no_memory_is_empty(
    tenant_dsn: str, database: str, tmp_path
) -> None:
    """The break it catches: a book with no story memory answered otherwise than with the empty
    cast every book shows before its notes reach the reader (ADR 0044 step 5: until then it was a
    404 "no story memory for this book", which a book with an edition never answered); notes the
    reader is owed that wait for the next day reported as running (the app would poll all night)
    or as idle (the panels could not say Mothli will catch up tomorrow); and another reader's job
    seen in B's progress. (``test_story_memory_same_screens_postgres.py`` proves that nothing of a
    job is told while the reader is owed nothing.)"""
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for owner in readers.values():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,'Reader')", (owner,))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book = upload(shelf.client, shelf.tokens, "a", alice_shaped_epub())
        shelf.read("a", book, [3])
        with psycopg.connect(database) as conn:
            conn.execute("DELETE FROM jobs WHERE owner_id=%s", (readers["a"],))
        empty = {"/graph": (200, {"as_of_chapter": 0, "characters": [], "relationships": []}),
                 "/character/{person}": (404, {"detail": "unknown character"}),
                 "/notes": (200, {"as_of_chapter": 0, "cast": [], "chapters": []}),
                 "/ingest": (200, {"ingest_progress": 0, "status": "idle", "flags": [],
                                   "error": None})}
        for route in ROUTES:
            answer = shelf.get("a", book, route, str(uuid.uuid4()))
            assert (answer.status_code, answer.json()) == empty[route], route
        # Being built, nothing published yet: an empty cast, and progress the app polls.
        _memory_job(database, readers["a"], book, state="running", run_after="now()")
        assert shelf.get("a", book, "/graph").json() == {
            "as_of_chapter": 0, "characters": [], "relationships": []}
        assert shelf.get("a", book, "/ingest").json() == {
            "ingest_progress": 0, "status": "running", "flags": [], "error": None}
        _memory_job(database, readers["a"], book, state="pending",
                    run_after="now() + interval '15 seconds'")
        assert shelf.get("a", book, "/ingest").json()["status"] == "running"
        # Held for the next UTC midnight (a chapter guard or the notes ceiling), with chapter 3
        # still to come.
        _memory_job(database, readers["a"], book, state="pending",
                    run_after="(date_trunc('day', now() AT TIME ZONE 'UTC') + interval '1 day') "
                              "AT TIME ZONE 'UTC'")
        seed_edition(database, readers["a"], book, book_keys(shelf.app, readers["a"], book),
                     receipts=(1, 2))
        assert shelf.get("a", book, "/ingest").json() == {
            "ingest_progress": 2, "status": "waiting", "flags": [], "error": None}
        # B's own book of the same file: nothing read, the empty answers, none of A's job.
        book_b = upload(shelf.client, shelf.tokens, "b", alice_shaped_epub())
        for route in ROUTES:
            answer = shelf.get("b", book_b, route, str(uuid.uuid4()))
            assert (answer.status_code, answer.json()) == empty[route], route
        # A finished job is no job: what is built is simply there.
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE jobs SET state='succeeded',completed_at=now() WHERE owner_id=%s",
                         (readers["a"],))
        assert shelf.get("a", book, "/ingest").json()["status"] == "idle"


def test_the_story_memory_screens_refuse_a_memory_built_from_another_split_of_the_book(
    tenant_dsn: str, database: str, tmp_path
) -> None:
    """The break it catches: memory rows whose chapters are not the book's own chapters at the
    same places (another split of the file) served anyway, as if their stamps meant this book's
    chapters (the local ``assert_matches_store`` check, which hosted sources lacked)."""
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for owner in readers.values():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,'Reader')", (owner,))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book = upload(shelf.client, shelf.tokens, "a", alice_shaped_epub())
        keys = book_keys(shelf.app, readers["a"], book)
        seed_edition(database, readers["a"], book, {**keys, 4: keys[5], 5: keys[4]})
        shelf.read("a", book, [3, 4])
        for route in ROUTES:
            answer = shelf.get("a", book, route, str(uuid.uuid4()))
            assert (answer.status_code, answer.json()) == (
                409, {"detail": "atom-set mismatch (re-import the book)"}), route


def test_last_scene_requires_paid_access_and_rejects_another_readers_book(tenant_dsn, database, tmp_path):
    from tests.hosted.test_plans_postgres import gift

    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, reader in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)", (reader, label))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book_a, book_b, ids = _readers_shelf(shelf, database, readers)
        anchor = {"atom": 4, "quote": "Corvus moved lamp 1 in part 2.", "prefix": "",
                  "position_epoch": 0, "cfi": "test-place"}

        def scene(owner, book, person):
            csrf = shelf.as_reader(owner)
            return shelf.client.post(f"/api/books/{book}/character/{person}/last-scene",
                                     json=anchor, headers={CSRF_HEADER: csrf})

        answer = scene("a", book_a, ids["mara"])
        assert answer.status_code == 200, answer.text
        assert answer.json()["scene"]["atom"] == 3
        assert "lamp 60" in answer.json()["scene"]["quote"]
        assert scene("b", book_a, ids["mara"]).status_code == 404
        assert scene("b", book_b, ids["corvus"]).status_code == 404
        anchor["position_epoch"] = 77
        assert scene("a", book_a, ids["mara"]).status_code == 409
        gift(database, readers["b"], None)
        assert scene("b", book_b, ids["mara"]).status_code == 402


# Who takes part in what (ADR 0063, handed by the door from migration 0062): the lamp-hole is
# known to be in chapter 3's event only from chapter 4 on, Mara in chapter 4's from 4 on; Vex
# and the lamp-hole's chapter 5 event is past every place here.
PARTICIPANTS = [("Mara falls down the lamp-hole.", "mara", 3),
                ("Mara falls down the lamp-hole.", "hole", 4),
                ("Corvus finds the pool.", "corvus", 4), ("Corvus finds the pool.", "mara", 4),
                ("Vex wins the wick-race.", "vex", 5), ("Vex wins the wick-race.", "hole", 5)]


def test_the_story_atlas_is_bounded_by_each_readers_place_and_book(
        tenant_dsn, database, tmp_path):
    """ADR 0063 hosted. The break it catches: the listing, a card's related people, the encounter
    history or the name search showing anything past a reader's place (a person, a
    participation, a chapter's text) or telling reader B anything of A's book; or the two POSTs
    answering a reader with no plan, or a changed reading pass, with anything but the gate's
    402 and a 409."""
    from tests.hosted.test_plans_postgres import gift
    from tests.hosted.test_story_memory_door_postgres import door

    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, reader in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)", (reader, label))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book_a, book_b, ids = _readers_shelf(shelf, database, readers,
                                             participants=PARTICIPANTS)
        anchor = {"atom": 4, "quote": "Corvus moved lamp 3 in part 2.", "prefix": "",
                  "position_epoch": 0, "cfi": "test-place"}

        def post(owner, book, route, body):
            csrf = shelf.as_reader(owner)
            return shelf.client.post(f"/api/books/{book}{route}", json=body,
                                     headers={CSRF_HEADER: csrf})

        def history(owner, book, person, **body):
            return post(owner, book, f"/character/{person}/encounters",
                        {"anchor": anchor, **body})

        def search(owner, book, query):
            return post(owner, book, "/mentions", {"anchor": anchor, "query": query})

        listed = shelf.get("a", book_a, "/entities", bookmark=99).json()
        assert listed["as_of_chapter"] == 4
        assert [row["name"] for row in listed["entities"]] == [   # Father Corvus is Corvus
            "Mara", "The Lamp-Hole", "Corvus"]
        assert [row["name"] for row in shelf.get(
            "b", book_b, "/entities", bookmark=99).json()["entities"]] == [
            "Mara", "Old Wick", "The Lamp-Hole"]
        hole = shelf.get("a", book_a, "/character/{person}", ids["hole"]).json()
        assert (hole["type"], hole["note"], hole["related"]) == (
            "place", None, [{"entity_id": ids["mara"], "name": "Mara"}])
        assert shelf.get("b", book_b, "/character/{person}", ids["hole"]).json()["related"] == []
        # The door itself hands B (at chapter 3) no participation recorded from chapter 4 on.
        handed = {reader: {event["summary"]: [taking["id"] for taking in event["participants"]]
                           for event in door(database, readers[reader], book)["events"]}
                  for reader, book in (("a", book_a), ("b", book_b))}
        assert handed["a"]["Mara falls down the lamp-hole."] == [ids["mara"], ids["hole"]]
        assert handed["a"]["Corvus finds the pool."] == [ids["corvus"], ids["mara"]]
        assert handed["b"]["Mara falls down the lamp-hole."] == [ids["mara"]]
        assert "Corvus finds the pool." not in handed["b"]

        # The last scene answers for a place as it does for a person (no card of its own: 404).
        assert post("a", book_a, f"/character/{ids['hole']}/last-scene", anchor).json() == {
            "scene": None}
        assert post("a", book_a, f"/character/{uuid.uuid4()}/last-scene",
                    anchor).status_code == 404
        found = history("a", book_a, ids["mara"])
        assert found.status_code == 200, found.text
        assert [(row["atom"], row["mentions"], row["events"])
                for row in found.json()["chapters"]] == [
            (3, 60, ["Mara falls down the lamp-hole."])]
        first = found.json()["first"]["scene"]
        assert (first["name"], first["after"][:18]) == ("Mara", " moved lamp 1 in p")
        assert history("a", book_a, ids["mara"], together=ids["corvus"]).json() == {
            "chapters": [], "next": None, "first": None}
        assert [row["mentions"] for row in history(
            "a", book_a, ids["corvus"]).json()["chapters"]] == [2]
        searched = search("a", book_a, "Corvos").json()
        assert (searched["matched"], [row["mentions"] for row in searched["chapters"]]) == (
            ["Corvus"], [2])
        assert search("a", book_a, "Vex").json() == {"chapters": [], "next": None,
                                                     "matched": []}
        # B's own copy, read through chapter 3: Corvus is not met yet, his chapter not read.
        b_anchor = {**anchor, "atom": 3, "quote": "Mara moved lamp 9 in part 1."}
        answer = post("b", book_b, f"/character/{ids['corvus']}/encounters",
                      {"anchor": b_anchor})
        assert (answer.status_code, answer.json()) == (404, {"detail": "unknown character"})
        assert post("b", book_b, "/mentions", {"anchor": b_anchor, "query": "Corvus"}).json()[
            "matched"] == []
        # A's book is nobody's to B: the same answer as a random id.
        missing = str(uuid.uuid4())
        for book in (book_a, missing):
            assert (history("b", book, ids["mara"]).status_code,
                    search("b", book, "Mara").status_code,
                    shelf.get("b", book, "/entities").status_code) == (404, 404, 404)
        anchor["position_epoch"] = 77
        assert (history("a", book_a, ids["mara"]).status_code,
                search("a", book_a, "Mara").status_code) == (409, 409)
        gift(database, readers["b"], None)
        b_anchor["position_epoch"] = 0
        assert post("b", book_b, "/mentions",
                    {"anchor": b_anchor, "query": "Mara"}).status_code == 402


@pytest.mark.parametrize("role", ["tenant", "superuser"])
def test_private_atlas_is_bounded_isolated_and_versioned(role, tenant_dsn, database, tmp_path):
    """Two copies of a shared edition. Verify owner predicates even with RLS bypassed."""
    from tests.hosted.test_plans_postgres import gift

    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, owner in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)", (owner, label))
    give_the_plan(database, *readers.values())
    dsn = tenant_dsn if role == "tenant" else database
    with Shelf(dsn, readers, tmp_path, superuser=role == "superuser") as shelf:
        a, b, ids = _readers_shelf(shelf, database, readers, participants=PARTICIPANTS,
                                    receipts=(1, 2, 3, 4, 5))
        at = {"atom": 4, "quote": "Corvus moved lamp 3 in part 2.", "prefix": "",
              "position_epoch": 0, "cfi": "place"}
        later = {**at, "atom": 5, "quote": "Vex moved lamp 2 in part 3."}

        def post(reader="a", book=a, path="/atlas", anchor=at, **body):
            csrf = shelf.as_reader(reader)
            return shelf.client.post(f"/api/books/{book}{path}", json={"anchor": anchor, **body},
                                     headers={CSRF_HEADER: csrf})

        # A has read all of 4 in the past, but here we are on the third line.
        early = post()
        assert early.status_code == 200, early.text
        assert early.headers["cache-control"] == "private, no-store"
        assert early.json()["max_chapter"] == 3
        assert [tie["label"] for tie in early.json()["relationships"]] == ["lives in"]
        assert not any(word in early.text for word in ("Corvus", "Vex", "dreams", "Lampy"))
        full = post(anchor=later).json()
        assert full["max_chapter"] == 4
        assert [(r["label"], r["invalid_at"]) for r in full["relationships"]] == [
            ("lives in", None), ("walks with", None), ("blesses", None)]
        assert full["relationships"][-1]["src_entity"] == ids["corvus"]
        assert post(path=f"/character/{ids['corvus']}/encounters", atlas=True).status_code == 404
        assert post(anchor=later, path=f"/character/{ids['corvus']}/encounters",
                    atlas=True, bookmark=3).status_code == 404
        # New notes do not alter the story or anybody else's view, even of the same ids.
        edit = {"path": "/atlas/personal", "entity_id": ids["mara"], "revision": 0,
                "nickname": "Corvus", "note": "my guess"}
        assert post(**{**edit, "entity_id": ids["vex"]}).status_code == 404
        assert post(**{**edit, "entity_id": str(uuid.uuid4())}).status_code == 404
        written = post(**edit)
        assert written.status_code == 200, written.text
        mine = written.json()["personal"]
        assert mine[0]["note"] == "my guess" and mine[0]["revision"] > 0
        assert post(**edit).json()["personal"] == mine
        assert post(**{**edit, "note": "other device"}).status_code == 409
        assert post().json() == {**early.json(), "personal": mine}
        assert post(anchor={**at, "quote": "Corvus moved lamp 1 in part 2."}).json() == early.json()
        assert post(anchor=later, bookmark=3).json()["personal"] == []
        # A second version on this very page cannot overwrite one hidden by
        # missing coverage, even if the gap is later closed and reopened.
        shelf.read("a", a, [4], read=False)
        assert post().json()["personal"] == []
        gap = post(**{**edit, "note": "another guess"}).json()["personal"]
        assert gap[0]["note"] == "another guess"
        shelf.read("a", a, [4])
        assert post().json()["personal"] == mine
        shelf.read("a", a, [4], read=False)
        assert post().json()["personal"] == gap
        cleared = post(path="/atlas/personal", entity_id=ids["mara"], revision=gap[0]["revision"])
        assert cleared.status_code == 200
        shelf.read("a", a, [4])
        assert post().json()["personal"] == mine
        assert post("b", b).json() == early.json()
        assert post("b", a).status_code == post("b", str(uuid.uuid4())).status_code == 404
        assert post("b", a, **edit).status_code == 404
        assert post(anchor={**at, "position_epoch": 1}).status_code == 409
        pair = {"path": "/atlas/personal", "entity_id": ids["hole"], "together": ids["mara"],
                "hidden": True, "revision": 0, "description": "My own idea"}
        saved = post(**pair).json()["personal"]
        rev = next(item["revision"] for item in saved if item["together"])
        restore = {**pair, "entity_id": ids["mara"], "together": ids["hole"],
                   "hidden": False, "revision": rev, "description": ""}
        assert "My own idea" not in post(**restore).text
        assert post(**pair).status_code == 409
        # Historical time travel must not move the place or disturb later results.
        assert post(anchor=later).json()["relationships"] == full["relationships"]
        assert "my guess" not in shelf.get("a", a, "/graph").text
        gift(database, readers["a"], None)
        assert post().status_code == post(**edit).status_code == 402


def test_reminder_is_bounded_and_private(tenant_dsn, database, tmp_path):
    """Shared edition, two reading positions. Rewinding removes later people and source."""
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, reader in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)", (reader, label))
    give_the_plan(database, *readers.values())
    with Shelf(tenant_dsn, readers, tmp_path, superuser=False) as shelf:
        book_a, book_b, _ids = _readers_shelf(shelf, database, readers, participants=PARTICIPANTS)

        def remind(owner, book, **where):
            csrf = shelf.as_reader(owner)
            return shelf.client.post(f"/api/books/{book}/reminder",
                                     json={"position_epoch": 0, **(where or {"bookmark": 99})},
                                     headers={CSRF_HEADER: csrf})

        assert remind("b", book_a).status_code == 404
        assert remind("a", book_b).status_code == 404
        later = remind("a", book_a)
        assert later.status_code == 200, later.text
        assert later.headers["cache-control"] == "private, no-store"
        assert [c["chapter"] for c in later.json()["chapters"]] == [1, 2]
        assert later.json()["people"][0]["name"] == "Corvus"
        assert "Vex" not in later.text
        earlier = remind("b", book_b)
        assert "Corvus" not in earlier.text and earlier.json()["as_of_chapter"] == 3
        position = {"atom": 4, "quote": "Corvus moved lamp 1 in part 2.",
                    "prefix": "", "cfi": "reading"}
        rewound = remind("a", book_a, **position)
        assert rewound.json()["as_of_chapter"] == 3
        assert rewound.json()["boundary"] != later.json()["boundary"]
        assert "Corvus" not in rewound.text and "lamp 60" in rewound.text
        assert remind("a", book_a, **position, position_epoch=3).status_code == 409
        assert shelf.get("a", book_a, "/position").json()["read_gap_seconds"] is None
        end = {**position, "position_epoch": 0, "prefix": position["quote"]}
        csrf = shelf.as_reader("a")
        assert shelf.client.put(f"/api/books/{book_a}/read-page", headers={CSRF_HEADER: csrf},
                                json={"start": {**end, "prefix": ""}, "end": end}).status_code == 200
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE read_ranges SET updated_at=now() - interval '7 days' "
                         "WHERE book_id=%s AND source='read'", (book_a,))
        for _ in range(2):
            gap = shelf.get("a", book_a, "/position").json()["read_gap_seconds"]
            assert 604800 <= gap < 604860
        assert shelf.get("b", book_b, "/position").json()["read_gap_seconds"] is None
        shelf.read("a", book_a, [3], read=False)
        assert remind("a", book_a).json()["chapters"] == []
        assert "Mara" not in remind("a", book_a).text
