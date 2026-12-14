"""Building and erasing the passage index (ADR 0060 section 10, step 4), on real PostgreSQL.

A reading event asks for one waiting ``passage_index`` job through the tenant role; the worker
claims it with its own role and the companion dispatcher builds the set of the reader's file, as
far as the reader has read plus two chapters, one chapter per transaction, in the notes account's
rows. Proven here: the requests follow the switch; the frontier; two readers of one file share one
set and the one further along extends it; a whole book marked read is built over successive short
runs and becomes ready; a stopped run is resumed; a held set waits; a run with nothing to do asks
for nothing; a copy that is not the set's file fails before any write; a model failure marks the
set and it is left alone a day; the day guard; a model change makes a new set; the purge keeps
a set nobody holds 30 days (served to nobody meanwhile, used as it is by a holder who comes
back) then erases it, erases other-model sets at once and keeps held ones; and the backfill. A
stand-in model: nothing is downloaded or run.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.hosted.companion import passage_index as module
from app.hosted.companion.jobs import CompanionJobs
from app.hosted.companion.passage_index import PassageIndexQueue, backfill
from app.hosted.jobs import PostgresWorkerRepository
from app.hosted.passage_sets import PassageSet, halfvec
from app.hosted import purge as purge_module
from app.hosted.purge import (
    PassageSetPurgeResult,
    PostgresAccountPurge,
    owner_tables,
    purge_passage_sets,
)
from app.hosted.tenant.grants import purge_column_grants, purge_grants
from app.hosted.tenant.models import OwnerId
from app.hosted.worker import DurableWorker
from app.main import create_app
from app.passage_models import MODELS
from app.retrieval_passages import PASSAGE_INDEX_VERSION
from tests.api._epub import epub_ncx
from tests.hosted.test_account_deletion_postgres import _role
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    CHAT,
    Reader,
    restore_caps,
)
from tests.hosted.test_tenant_postgres import UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.readers
worker_dsn = jobs_gate.worker_dsn
upload = read_map_gate.upload

ARCTIC = MODELS["Snowflake/snowflake-arctic-embed-m-v2.0"]
E5 = MODELS["intfloat/multilingual-e5-small"]
INDEX = {**CHAT, "hosted_passage_index": True, "passage_model_dir": "/unused/models"}
CHAPTERS = 8


def book(title: str = "The Long Lamp Book") -> bytes:
    """Eight chapters of about 2,600 characters each (two or three windows apiece)."""
    def text(n):
        return " ".join(f"In part {n} the keeper trimmed wick {i} and watched the harbour."
                        for i in range(1, 41))
    return epub_ncx([(f"c{n}.xhtml", f"Part {n}", f"Part {n}", text(n))
                     for n in range(1, CHAPTERS + 1)], title=title, author="Ada Writer")


class StandIn:
    """The model's interface, with the registry entry's identity and size; numbers from a hash
    of the text. ``fail`` makes every window raise."""

    def __init__(self, model=ARCTIC, fail=False):
        self.identity, self.dimensions, self.fail = model.identity, model.dimensions, fail
        self.windows = 0

    def embed_passage(self, title, passage):
        if self.fail:
            raise RuntimeError("the model could not run")
        self.windows += 1
        digest = hashlib.sha256(f"{title}|{passage}".encode()).digest()
        vector = [(digest[i % 32] - 127.5) / 128 for i in range(self.dimensions)]
        norm = sum(v * v for v in vector) ** 0.5
        return tuple(v / norm for v in vector)


def app_for(tenant_dsn, readers, tmp_path, **settings):
    tokens, sessions = read_map_gate.signed_in(readers)
    app = create_app(read_map_gate.hosted_settings(tenant_dsn, tmp_path / "objects", **settings),
                     auth_repository=sessions, oidc_client=UnusedOIDCClient(),
                     auth_clock=lambda: datetime(2026, 7, 16, 12, tzinfo=UTC))
    return TestClient(app, base_url="https://reader.example"), tokens, app


@pytest.fixture()
def index_app(tenant_dsn, readers, tmp_path):
    client, tokens, app = app_for(tenant_dsn, readers, tmp_path, **INDEX)
    with client:
        yield client, tokens, app


def worker(app, dsn, embedder, *, settings=None) -> DurableWorker:
    handler = CompanionJobs(tenant_dsn=app.state.companion_dsn,
                            settings=settings or app.state.settings,
                            client=app.state.platform_client, storage=app.state.object_storage,
                            sources=app.state.companion_sources,
                            kinds=frozenset({"passage_index"}), passage_embedder=embedder)
    return DurableWorker(PostgresWorkerRepository(dsn), handler, "passage-worker",
                         lease_for=timedelta(seconds=60), retry_after=timedelta(0))


def drain(work: DurableWorker, most: int = 30) -> int:
    ran = 0
    while ran < most and work.run_once():
        ran += 1
    return ran


def rows(dsn, query, *params) -> list[dict]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


def sets(dsn) -> list[dict]:
    return rows(dsn, "SELECT * FROM passage_sets ORDER BY created_at, id")


def built(dsn, set_id=None) -> list[int]:
    if set_id is None:
        set_id = sets(dsn)[0]["id"]
    return [row["atom"] for row in rows(
        dsn, "SELECT atom FROM passage_chapters WHERE set_id=%s ORDER BY atom", set_id)]


def jobs(dsn, owner) -> list[dict]:
    return rows(dsn, "SELECT * FROM jobs WHERE owner_id=%s AND kind='passage_index'"
                     " ORDER BY created_at, id", owner)


def waiting(dsn, owner) -> list[dict]:
    return [job for job in jobs(dsn, owner) if job["state"] == "pending"]


def reader(index_app, readers, label="a", blob=None) -> tuple[Reader, str]:
    client, tokens, _app = index_app
    who = Reader(client, tokens, label, readers[label])
    return who, upload(client, tokens, label, blob or book())


def test_reading_asks_for_the_index_only_with_its_switch_on(
        database, tenant_dsn, readers, tmp_path) -> None:
    """The break it catches: an index job asked for (and so a model loaded in the worker) on a
    server that never turned the index on, or never asked for on one that did."""
    client, tokens, _app = app_for(tenant_dsn, readers, tmp_path / "off", **CHAT)
    with client:
        book_id = upload(client, tokens, "a", book())
        Reader(client, tokens, "a", readers["a"]).mark(book_id, [1])
    assert jobs(database, readers["a"]) == []
    client, tokens, _app = app_for(tenant_dsn, readers, tmp_path / "on", **INDEX)
    with client:
        book_id = upload(client, tokens, "b", book("Another Lamp Book"))
        Reader(client, tokens, "b", readers["b"]).mark(book_id, [1])
        Reader(client, tokens, "b", readers["b"]).mark(book_id, [2])
    assert [(job["state"], str(job["book_id"]), job["priority"])
            for job in jobs(database, readers["b"])] == [("pending", book_id, 5)]


def test_a_part_read_book_is_built_to_its_frontier_and_a_second_reader_extends_it(
        database, tenant_dsn, worker_dsn, readers, index_app) -> None:
    """The break it catches (the lead's decision 8): a whole book built for a reader at its
    start; two sets for one file; a run that finds nothing to do asking for another; or the
    reader further along not carrying the same set on."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1, 2])                         # furthest read: chapter 2
    model = StandIn()
    work = worker(index_app[2], worker_dsn, model)
    assert drain(work) == 1
    [index_set] = sets(database)
    assert built(database) == [1, 2, 3, 4]         # two chapters past the furthest read
    assert index_set["ready_at"] is None and index_set["building_token"] is None
    assert index_set["owner_id"] == rows(database, "SELECT account_id FROM notes_account")[0][
        "account_id"]
    assert waiting(database, readers["a"]) == []
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    windows = model.windows
    assert drain(work) == 1 and model.windows == windows    # nothing to do: nothing embedded
    assert waiting(database, readers["a"]) == []            # and no next run asked for
    b, book_b = reader(index_app, readers, "b")              # the same file
    b.mark(book_b, [5])
    assert drain(work) == 1
    assert len(sets(database)) == 1 and built(database) == [1, 2, 3, 4, 5, 6, 7]
    count = rows(database, "SELECT count(*) AS n FROM passages")[0]["n"]
    assert count == model.windows and count >= 14


def test_a_whole_book_marked_read_is_built_over_short_runs_and_becomes_ready(
        database, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: one book holding the worker for all its chapters (no turns), a
    set never marked ready, or ready before every chapter is in. With no time per run, each run
    builds one chapter and asks for the next."""
    monkeypatch.setattr(module, "RUN_SECONDS", 0.0)
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, list(range(1, CHAPTERS + 1)))
    work = worker(index_app[2], worker_dsn, StandIn())
    assert drain(work, most=1) == 1 and built(database) == [1]
    assert sets(database)[0]["ready_at"] is None and len(waiting(database, readers["a"])) == 1
    assert drain(work) == CHAPTERS - 1
    assert built(database) == list(range(1, CHAPTERS + 1))
    assert sets(database)[0]["ready_at"] is not None
    assert waiting(database, readers["a"]) == []


def test_a_stopped_run_is_resumed_and_a_live_hold_waits(
        database, tenant_dsn, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: a dead run's hold blocking the set for ever, a resumed run
    rebuilding chapters already in, or two runs building the same set at once."""
    monkeypatch.setattr(module, "RUN_SECONDS", 0.0)
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1, 2, 3])
    work = worker(index_app[2], worker_dsn, StandIn())
    assert drain(work, most=1) == 1 and built(database) == [1]
    set_id = sets(database)[0]["id"]
    first = rows(database, "SELECT count(*) AS n FROM passages WHERE atom=1")[0]["n"]
    with psycopg.connect(database) as conn:              # a live run of another reader holds it
        conn.execute("UPDATE passage_sets SET building_token=%s,"
                     " building_until=now()+interval '5 minutes' WHERE id=%s",
                     (uuid.uuid4(), set_id))
    assert drain(work) == 1 and built(database) == [1]
    [later] = waiting(database, readers["a"])
    assert later["run_after"] > datetime.now(UTC) + timedelta(minutes=1)
    with psycopg.connect(database) as conn:              # that run died: its hold ran out
        conn.execute("UPDATE passage_sets SET building_until=now()-interval '1 minute'"
                     " WHERE id=%s", (set_id,))
        conn.execute("UPDATE jobs SET run_after=now() WHERE id=%s", (later["id"],))
    assert drain(work) >= 1
    assert built(database) == [1, 2, 3, 4, 5]
    assert rows(database, "SELECT count(*) AS n FROM passages WHERE atom=1")[0]["n"] == first


def test_a_copy_that_is_not_the_files_split_fails_before_any_write(
        database, worker_dsn, readers, index_app) -> None:
    """The break it catches: a copy whose chapters are numbered another way written into the
    set keyed by the row's fingerprints, so offsets would point at other text."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE books SET split_hash=%s WHERE id=%s", ("c" * 64, book_a))
    drain(worker(index_app[2], worker_dsn, StandIn()))
    [job] = jobs(database, readers["a"])
    assert job["state"] == "failed" and job["sanitized_error"]["code"] == "source_integrity"
    assert sets(database) == []


def test_a_model_that_cannot_run_marks_the_set_and_it_is_left_alone_a_day(
        database, tenant_dsn, worker_dsn, readers, index_app) -> None:
    """The break it catches: a broken model retried on every page turn of every reader, a
    half-built chapter left behind, or a failed set served."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    drain(worker(index_app[2], worker_dsn, StandIn(fail=True)))
    [job] = jobs(database, readers["a"])
    assert job["state"] == "failed" and job["sanitized_error"] == {
        "code": "internal_error", "retryable": False}
    [index_set] = sets(database)
    assert index_set["failed_at"] is not None and index_set["building_token"] is None
    assert built(database) == []
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    model = StandIn()
    drain(worker(index_app[2], worker_dsn, model))
    assert model.windows == 0 and built(database) == []
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET failed_at=now()-interval '25 hours'")
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    drain(worker(index_app[2], worker_dsn, model))
    assert built(database) == [1, 2, 3] and sets(database)[0]["failed_at"] is None


def test_the_day_guard_holds_new_files_to_the_next_day(
        database, worker_dsn, readers, index_app) -> None:
    """The break it catches: one reader making the server index file after file all day."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    settings = index_app[2].state.settings.model_copy(
        update={"hosted_passage_new_files_per_day": 0})
    drain(worker(index_app[2], worker_dsn, StandIn(), settings=settings))
    assert sets(database) == []
    [later] = waiting(database, readers["a"])
    assert later["run_after"].astimezone(UTC).date() > datetime.now(UTC).date()


def test_another_model_makes_another_set(database, worker_dsn, readers, index_app) -> None:
    """The break it catches: e5-small's numbers written into an arctic-m2 set (or the
    reverse), mixing two models' meanings in one ranking."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    settings = index_app[2].state.settings.model_copy(
        update={"passage_model": "intfloat/multilingual-e5-small"})
    PassageIndexQueue(index_app[2].state.companion_dsn, OwnerId(readers["a"])).ensure(book_a)
    drain(worker(index_app[2], worker_dsn, StandIn(E5), settings=settings))
    assert [(row["model"], row["dimensions"]) for row in sets(database)] == [
        (ARCTIC.identity, 256), (E5.identity, 384)]
    assert [built(database, row["id"]) for row in sets(database)] == [[1, 2, 3], [1, 2, 3]]
    wrong = StandIn(ARCTIC)                                    # a model not the configured one
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM passage_sets WHERE model=%s", (E5.identity,))
    PassageIndexQueue(index_app[2].state.companion_dsn, OwnerId(readers["a"])).ensure(book_a)
    drain(worker(index_app[2], worker_dsn, wrong, settings=settings))
    # Nothing embedded with it, and no e5 set made for it (nor any marked): the run is retried.
    assert wrong.windows == 0
    assert [(row["model"], row["failed_at"]) for row in sets(database)] == [(ARCTIC.identity, None)]
    assert jobs(database, readers["a"])[-1]["sanitized_error"] == {
        "code": "internal_error", "retryable": True}


class Hooked(StandIn):
    """The stand-in model, calling ``hook(n)`` before its n-th window (from 1), and moving the
    fake clock on ``tick`` seconds per window."""

    def __init__(self, hook=None, tick=0.0, **kwargs):
        super().__init__(**kwargs)
        self.hook, self.tick, self.calls, self.now = hook, tick, 0, 0.0

    def embed_passage(self, title, passage):
        self.calls += 1
        if self.hook is not None:
            self.hook(self.calls)
        self.now += self.tick
        return super().embed_passage(title, passage)


def long_book() -> bytes:
    """Chapter 1 about 20,000 characters (some sixteen windows), then two short ones."""
    def text(n, lines):
        return " ".join(f"In part {n} the keeper trimmed wick {i} and watched the harbour."
                        for i in range(1, lines + 1))
    return epub_ncx([("c1.xhtml", "Part 1", "Part 1", text(1, 320)),
                     ("c2.xhtml", "Part 2", "Part 2", text(2, 40)),
                     ("c3.xhtml", "Part 3", "Part 3", text(3, 40))],
                    title="The Long First Part", author="Ada Writer")


def windows_of(dsn, set_id=None) -> list[tuple]:
    if set_id is None:
        set_id = sets(dsn)[0]["id"]
    return [tuple(row.values()) for row in rows(
        dsn, "SELECT atom, start_offset, end_offset, meaning::text AS meaning FROM passages"
             " WHERE set_id=%s ORDER BY atom, start_offset", set_id)]


def test_a_hold_taken_over_mid_build_stops_the_first_run_before_it_writes(
        database, tenant_dsn, worker_dsn, readers, index_app) -> None:
    """The break it catches (the write's hold check, ``store_passage_windows``): a run whose
    hold went to another run still writing its chapter, so two runs write one set; mutating the
    write's ``building_token=%s`` to ``(building_token=%s OR true)`` fails here. The first run
    writes nothing more, asks for its next run, and the set is left whole for the other."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    other = uuid.uuid4()

    def take_over(n):
        if n == 3:      # chapter 1 is in; chapter 2 is being embedded: another run takes the set
            with psycopg.connect(database) as conn:
                conn.execute("UPDATE passage_sets SET building_token=%s,"
                             " building_until=now()+interval '5 minutes'", (other,))

    model = Hooked(take_over)
    assert drain(worker(index_app[2], worker_dsn, model), most=1) == 1
    [index_set] = sets(database)
    assert built(database) == [1] and {row[0] for row in windows_of(database)} == {1}
    assert index_set["building_token"] == other                # the other run's hold stands
    [job, later] = jobs(database, readers["a"])
    assert job["state"] == "succeeded" and later["state"] == "pending"
    assert later["run_after"] > datetime.now(UTC) + timedelta(minutes=1)
    # The other run finishes: the set is exactly what one run alone makes.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET building_token=NULL, building_until=NULL")
        conn.execute("UPDATE jobs SET run_after=now() WHERE id=%s", (later["id"],))
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert built(database) == [1, 2, 3]
    whole = windows_of(database)
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM passage_sets")
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert windows_of(database) == whole


def test_each_batch_renews_the_hold_so_another_run_stays_out_mid_chapter(
        database, tenant_dsn, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: a batch written without renewing the hold, so a long chapter's
    hold runs out while it is built and a second run takes the set and builds the same windows;
    or a second run let in while the first still holds it."""
    monkeypatch.setattr(module, "RENEW_EVERY", 4)
    a, book_a = reader(index_app, readers, "a", long_book())
    a.mark(book_a, [1])
    repository = PostgresWorkerRepository(worker_dsn)
    seen = []

    def compete(n):
        if n == 1:          # this run's hold has all but run out: nobody has taken it yet
            with psycopg.connect(database) as conn:
                conn.execute("UPDATE passage_sets SET building_until=now()-interval '1 second'")
        elif n in (5, 9):   # after each stored batch: another run tries to take the set
            [row] = sets(database)
            index_set = PassageSet(row["owner_id"], row["id"], row["file_hash"],
                                   row["split_hash"], row["dimensions"], None, None, False)
            seen.append(repository.hold_passage_set(index_set, uuid.uuid4()))

    drain(worker(index_app[2], worker_dsn, Hooked(compete)))
    assert seen == [False, False]
    assert built(database) == [1, 2, 3] and sets(database)[0]["building_token"] is None


def test_the_daily_erase_under_a_running_build_leaves_nothing_half_written(
        database, tenant_dsn, worker_dsn, readers, index_app, purge_dsn, monkeypatch) -> None:
    """The break it catches: a build that goes on writing windows into a set the purge erased
    (rows of no set, or a chapter half there), or one that fails instead of ending cleanly and
    asking for its next run, which starts the set again."""
    monkeypatch.setattr(module, "RENEW_EVERY", 4)
    a, book_a = reader(index_app, readers, "a", long_book())
    a.mark(book_a, [1])
    purge = PostgresAccountPurge(purge_dsn)

    def erase(n):
        if n == 6:          # the first batch of chapter 1 is stored; the second is being made
            assert rows(database, "SELECT count(*) AS n FROM passages")[0]["n"] == 4
            assert purge.erase_passage_sets(windows=PASSAGE_INDEX_VERSION,
                                            model=E5.identity) == 1

    assert drain(worker(index_app[2], worker_dsn, Hooked(erase)), most=1) == 1
    assert sets(database) == [] and index_rows(database) == {}
    [job, later] = jobs(database, readers["a"])
    assert job["state"] == "succeeded" and later["state"] == "pending"
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE jobs SET run_after=now() WHERE id=%s", (later["id"],))
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert built(database) == [1, 2, 3]


def test_new_sets_today_count_by_when_each_set_was_made(database, worker_dsn, readers) -> None:
    """The break it catches (the day guard): a set made yesterday counted today because its
    job ended or was retried today (its ``updated_at``), or one made today not counted; another
    reader's, or another kind's, counted."""
    owner, other = readers["a"], readers["b"]
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with psycopg.connect(database) as conn:
        def job(who, kind, made):
            book_id = conn.execute(
                "INSERT INTO books (owner_id, id, incarnation, title, schema_version)"
                " VALUES (%s, gen_random_uuid(), gen_random_uuid(), 'A book', 1)"
                " RETURNING id", (who,)).fetchone()[0]
            conn.execute(
                "INSERT INTO jobs (owner_id, book_id, book_incarnation, kind, idempotency_key,"
                " priority, state, completed_at, updated_at, payload_metadata)"
                " SELECT owner_id, id, incarnation, %s, %s, 5, 'succeeded', now(), now(),"
                " CASE WHEN %s::timestamptz IS NULL THEN '{}'::jsonb"
                " ELSE jsonb_build_object('new_set_at', %s::timestamptz) END"
                " FROM books WHERE id=%s",
                (kind, f"k:{uuid.uuid4().hex}", made, made, book_id))

        job(owner, "passage_index", midnight + timedelta(seconds=1))      # today
        job(owner, "passage_index", datetime.now(UTC))                    # today
        job(owner, "passage_index", midnight - timedelta(seconds=1))      # yesterday, ended now
        job(owner, "passage_index", None)                                 # made no set
        job(other, "passage_index", datetime.now(UTC))                    # another reader's
        job(owner, "story_memory", datetime.now(UTC))                     # another kind
    repository = PostgresWorkerRepository(worker_dsn)
    assert repository.new_passage_sets_today(owner) == 2
    assert repository.new_passage_sets_today(other) == 1


def test_the_run_that_makes_a_set_stamps_when_and_counts_it(
        database, worker_dsn, readers, index_app) -> None:
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    [job] = jobs(database, readers["a"])
    made = datetime.fromisoformat(job["payload_metadata"]["new_set_at"])
    assert abs(made - sets(database)[0]["created_at"]) < timedelta(seconds=5)
    assert PostgresWorkerRepository(worker_dsn).new_passage_sets_today(readers["a"]) == 1


def test_a_model_that_cannot_load_makes_no_set_marks_none_and_is_retried(
        database, tenant_dsn, worker_dsn, readers, index_app, tmp_path, monkeypatch) -> None:
    """The break it catches: model files missing on the worker (or a PASSAGE_MODEL the image
    was not built with) marking a good set failed, so its finished chapters are served to nobody
    for a day; making an empty failed set for each book touched, using up the reader's new files
    for the day; or the job retried at once, over and over."""
    from app import passage_embedder

    a, book_a = reader(index_app, readers, "a")
    b, book_b = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    [good] = sets(database)
    assert built(database) == [1, 2, 3]
    a.mark(book_a, [2, 3])                          # more to build for A
    b.mark(book_b, [1])                             # and a new file for B
    monkeypatch.setattr(passage_embedder, "_loaded", {})
    monkeypatch.setattr(passage_embedder, "_failed", {})
    settings = index_app[2].state.settings.model_copy(
        update={"passage_model_dir": str(tmp_path / "no-models")})
    broken = worker(index_app[2], worker_dsn, None, settings=settings)
    broken.retry_after = timedelta(seconds=30)
    assert drain(broken) == 2                       # one attempt each; then they wait
    for owner in (readers["a"], readers["b"]):
        [job] = [job for job in jobs(database, owner) if job["state"] == "pending"]
        assert job["attempt_count"] == 1 and job["run_after"] > datetime.now(UTC)
        assert job["sanitized_error"] == {"code": "internal_error", "retryable": True}
    [index_set] = sets(database)                    # no set made for B's file
    assert index_set["id"] == good["id"] and index_set["failed_at"] is None
    assert index_set["building_token"] is None and built(database) == [1, 2, 3]
    assert PostgresWorkerRepository(worker_dsn).new_passage_sets_today(readers["b"]) == 0
    with psycopg.connect(database) as conn:          # the queue's later tries: then it stops
        conn.execute("UPDATE jobs SET run_after=now() WHERE state='pending'")
    broken.retry_after = timedelta(0)
    assert drain(broken) == 4
    assert [(jobs(database, owner)[-1]["state"], jobs(database, owner)[-1]["attempt_count"])
            for owner in (readers["a"], readers["b"])] == [("failed", 3), ("failed", 3)]
    assert all(waiting(database, owner) == [] for owner in (readers["a"], readers["b"]))
    assert sets(database)[0]["failed_at"] is None
    # The model back: the next reading event builds on the same set.
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert built(database) == [1, 2, 3, 4, 5]


def test_a_long_chapter_is_built_over_runs_and_resumes_to_the_same_rows(
        database, tenant_dsn, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches (one huge chapter holding the 1-CPU worker): a run that cannot stop
    inside a chapter, a resumed chapter embedded again from its start or missing a window, a
    chapter served before its last window is in, or the frontier moved by the batching."""
    monkeypatch.setattr(module, "RUN_SECONDS", 0.0)
    monkeypatch.setattr(module, "RENEW_EVERY", 3)
    a, book_a = reader(index_app, readers, "a", long_book())
    a.mark(book_a, [1])
    model = StandIn()
    work = worker(index_app[2], worker_dsn, model)
    counts, runs = [], 0
    while drain(work, most=1):
        runs += 1
        counts.append(len(windows_of(database)))
        if built(database) == []:                   # chapter 1 part stored: served to nobody
            assert 0 < counts[-1] and rows(database, "SELECT * FROM passage_chapters") == []
    assert built(database) == [1, 2, 3]             # the frontier: chapter 1, plus two
    per_run = [after - before for before, after in zip([0, *counts], counts, strict=False)]
    assert all(0 < n <= 3 for n in per_run) and runs > 5
    assert model.windows == counts[-1]              # no window embedded twice
    stepwise = windows_of(database)
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM passage_sets")
    monkeypatch.setattr(module, "RUN_SECONDS", 60.0)
    monkeypatch.setattr(module, "RENEW_EVERY", 20)
    PassageIndexQueue(tenant_dsn, OwnerId(readers["a"])).ensure(book_a)
    assert drain(work) == 1
    assert windows_of(database) == stepwise


def test_the_time_limit_is_kept_inside_a_chapter(
        database, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: the time checked only between chapters, so a book with no chapter
    breaks holds the worker for many minutes with paid jobs waiting behind it."""
    monkeypatch.setattr(module, "RENEW_EVERY", 4)
    model = Hooked(tick=7.0)                         # each window takes 7 s of the run's time
    real = module.build_passage_index
    monkeypatch.setattr(module, "build_passage_index",
                        lambda *args, **kwargs: real(*args, **kwargs, clock=lambda: model.now))
    a, book_a = reader(index_app, readers, "a", long_book())
    a.mark(book_a, [1])
    assert drain(worker(index_app[2], worker_dsn, model), most=1) == 1
    # Batches of 4 windows, 28 s each: the third starts at 56 s, the fourth would at 84 s.
    assert len(windows_of(database)) == 12 and built(database) == []
    assert len(waiting(database, readers["a"])) == 1


def test_a_held_set_is_waited_for_before_the_book_is_read(
        database, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: every reader's run of a file someone else is building decrypting
    and parsing the whole book only to find the set taken."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    a.mark(book_a, [2, 3])
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET building_token=%s,"
                     " building_until=now()+interval '5 minutes'", (uuid.uuid4(),))
    parsed = []
    real = module.HostedBookSource.verified_source
    monkeypatch.setattr(module.HostedBookSource, "verified_source",
                        lambda self, *args: parsed.append(1) or real(self, *args))
    model = StandIn()
    assert drain(worker(index_app[2], worker_dsn, model), most=1) == 1
    assert parsed == [] and model.windows == 0 and built(database) == [1, 2, 3]
    [later] = waiting(database, readers["a"])
    assert later["run_after"] > datetime.now(UTC) + timedelta(minutes=1)


@pytest.fixture()
def purge_dsn(admin_dsn, database):
    """A login role holding exactly what the deployment grants the purge, checked."""
    with psycopg.connect(database) as conn:
        tables = purge_grants(owner_tables(conn))
    with _role(admin_dsn, database, bypass=True, tables=tables,
               column_updates=purge_column_grants()) as dsn:
        PostgresAccountPurge(dsn).check_runtime_role()
        yield dsn


def index_rows(dsn) -> dict:
    """How many chapters and windows each set has (the cascade's two tables)."""
    counted = {}
    for table in ("passage_chapters", "passages"):
        for row in rows(dsn, f"SELECT set_id, count(*) AS n FROM {table} GROUP BY set_id"):
            counted.setdefault(row["set_id"], {})[table] = row["n"]
    return counted


ARCTIC_NOW = {"windows": PASSAGE_INDEX_VERSION, "model": ARCTIC.identity}


def marks(dsn) -> dict:
    """Each set's "no holder since" mark, by its id."""
    return {row["id"]: row["no_holder_since"] for row in sets(dsn)}


def mark_age(dsn, days: int) -> None:
    """Move every mark there is to ``days`` days ago, as if the purge had first found the file
    unheld then (no test sleeps)."""
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE passage_sets SET no_holder_since=now()-make_interval(days=>%s)"
                     " WHERE no_holder_since IS NOT NULL", (days,))


def set_of(dsn, book_id) -> uuid.UUID:
    """The id of the set of this book's file."""
    [row] = rows(dsn, "SELECT index_set.id FROM passage_sets AS index_set JOIN books AS book"
                      " ON (book.file_hash, book.split_hash)"
                      " = (index_set.file_hash, index_set.split_hash) WHERE book.id=%s", book_id)
    return row["id"]


def remove(someone, book_id) -> None:
    assert someone.call("DELETE", f"/api/books/{book_id}").status_code == 204


QUESTION = halfvec(StandIn().embed_passage("A question", "Who trimmed the wick?"))


def door(dsn, owner, books) -> list[tuple]:
    """What the door hands this reader, as the tenant role, for the server's model."""
    with psycopg.connect(dsn) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return [tuple(row) for row in conn.execute(
            "SELECT book_id::text, atom, start_offset, end_offset FROM passage_door(%s::uuid[],"
            " %s, %s, %s::halfvec, 60)",
            (books, PASSAGE_INDEX_VERSION, ARCTIC.identity, QUESTION)).fetchall()]


def shelf(dsn, owner, books) -> list[tuple]:
    """The finished chapters the shelf lists for this reader, as the tenant role."""
    with psycopg.connect(dsn) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return [tuple(row) for row in conn.execute(
            "SELECT book_id::text, atom FROM passage_shelf(%s::uuid[], %s, %s)",
            (books, PASSAGE_INDEX_VERSION, ARCTIC.identity)).fetchall()]


def test_the_purge_keeps_an_unheld_set_30_days_and_erases_other_model_sets_at_once(
        database, worker_dsn, readers, index_app, purge_dsn) -> None:
    """The break it catches (the owner's decision on question 2, 14 December 2026): a set of a
    file nobody holds erased before its 30 days (a reader who adds the book back next week waits
    for it to be indexed again), or kept after them; the 30 days counted again at each run; a
    held file's set marked or erased; or an old model's sets kept for ever. Run as the purge role
    the deployment grants, a set erased with its chapters or windows left behind (the cascade),
    or the role refused the mark or the erasure. Mutating the erase back to "nobody holds it"
    alone (no 30 days) fails here."""
    a, book_a = reader(index_app, readers, "a")
    b, book_b = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1])
    b.mark(book_b, [1])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    held, unheld = set_of(database, book_a), set_of(database, book_b)
    before = index_rows(database)
    assert len(before) == 2 and all(n["passage_chapters"] == 3 and n["passages"] >= 6
                                    for n in before.values())
    remove(b, book_b)
    purge = PostgresAccountPurge(purge_dsn)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(erased=0, waiting=1)
    first = marks(database)
    assert first[held] is None and first[unheld] is not None
    assert index_rows(database) == before                       # marked, every row kept
    # A mark already there is kept: the 30 days count from when the last holder was first gone.
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    assert marks(database) == first
    mark_age(database, 29)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    assert purge_passage_sets(purge, windows=None, model=None) == PassageSetPurgeResult(0, 1)
    assert index_rows(database) == before                       # still there at 29 days
    mark_age(database, 30)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(1, 0)
    assert [row["id"] for row in sets(database)] == [held]      # gone at 30, with its rows
    assert built(database, held) == [1, 2, 3]
    assert index_rows(database) == {held: before[held]}
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 0)
    assert purge_passage_sets(purge, windows=None, model=None) == PassageSetPurgeResult(0, 0)
    # A held set of a model other than the server's goes at once, with no mark and no 30 days.
    assert purge_passage_sets(purge, windows=PASSAGE_INDEX_VERSION, model=E5.identity) == \
        PassageSetPurgeResult(1, 0)
    assert sets(database) == [] and index_rows(database) == {}
    with pytest.raises(ValueError):
        purge.erase_passage_sets(windows=PASSAGE_INDEX_VERSION, model=None)


def test_a_holder_back_inside_the_30_days_gets_the_set_as_it_is(
        database, tenant_dsn, worker_dsn, readers, index_app, purge_dsn) -> None:
    """The break it catches: a reader who removes a book and adds it back inside the 30 days
    waiting for it to be indexed again (a new set made, or chapters already stored embedded
    again), its finished chapters not served until the next purge, the mark left on a held set
    (so it is erased under its reader 30 days after the first removal), or a row lost."""
    a, book_a = reader(index_app, readers, "a")
    a.mark(book_a, [1, 2])
    model = StandIn()
    work = worker(index_app[2], worker_dsn, model)
    drain(work)
    [index_set] = sets(database)
    assert built(database) == [1, 2, 3, 4]
    stored = windows_of(database)
    remove(a, book_a)
    purge = PostgresAccountPurge(purge_dsn)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    mark_age(database, 29)
    # The same reader adds the book back, before the purge runs again: the set is theirs at once.
    _a, again = reader(index_app, readers, "a")
    assert again != book_a
    assert shelf(tenant_dsn, readers["a"], [again]) == [(again, n) for n in (1, 2, 3, 4)]
    a.mark(again, [1, 2, 3])
    found = door(tenant_dsn, readers["a"], [again])
    assert found and {row[1] for row in found} == {1, 2, 3}
    embedded = model.windows
    drain(work)
    # The same set, used as it is: only chapter 5 (the new frontier) is embedded.
    assert [row["id"] for row in sets(database)] == [index_set["id"]]
    assert built(database) == [1, 2, 3, 4, 5]
    assert [row for row in windows_of(database) if row[0] != 5] == stored
    assert model.windows - embedded == len([row for row in windows_of(database) if row[0] == 5])
    assert PostgresWorkerRepository(worker_dsn).new_passage_sets_today(readers["a"]) == 1
    # The next run clears the mark and erases nothing; the set is held as any other.
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 0)
    assert marks(database) == {index_set["id"]: None}
    assert built(database) == [1, 2, 3, 4, 5]
    assert [row for row in windows_of(database) if row[0] != 5] == stored


def test_a_set_nobody_holds_is_served_to_nobody_while_it_waits(
        database, tenant_dsn, worker_dsn, readers, index_app, purge_dsn) -> None:
    """The break it catches: a set kept for its 30 days handed out meanwhile, to the reader who
    removed the book (by its old id, or by asking about every book) or to anyone else. The door
    and the shelf (migration 0060) find a set only through the caller's own live book of its
    file, so a set nobody holds is reached by nobody; another reader with the same file holds it
    again and is served their own read windows of it, as any holder is."""
    a, book_a = reader(index_app, readers, "a")
    b, book_b = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1, 2])
    b.mark(book_b, [1, 2])
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert {row[0] for row in door(tenant_dsn, readers["a"], None)} == {book_a}
    assert shelf(tenant_dsn, readers["a"], None) == [(book_a, n) for n in (1, 2, 3, 4)]
    remove(a, book_a)
    purge = PostgresAccountPurge(purge_dsn)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    for owner in (readers["a"], readers["b"]):
        for books in (None, [book_a], [book_a, book_b]):
            assert {row[0] for row in door(tenant_dsn, owner, books)} <= {book_b}
            assert {row[0] for row in shelf(tenant_dsn, owner, books)} <= {book_b}
    assert door(tenant_dsn, readers["a"], None) == []
    assert shelf(tenant_dsn, readers["a"], None) == []
    assert {row[0] for row in door(tenant_dsn, readers["b"], None)} == {book_b}
    # Another reader with the very same file holds it again: their own read windows, at once.
    _b, theirs = reader(index_app, readers, "b")
    assert door(tenant_dsn, readers["b"], [theirs]) == []      # nothing of it read yet
    b.mark(theirs, [1])
    assert {row[1] for row in door(tenant_dsn, readers["b"], [theirs])} == {1}
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 0)


def test_the_purge_erases_other_models_sets_only_with_the_index_on_in_its_own_settings(
        database, worker_dsn, readers, index_app, purge_dsn, tmp_path, monkeypatch,
        capsys) -> None:
    """The break it catches: a clean-up run without the index's settings (so with the default
    PASSAGE_MODEL, or another) erasing every set the worker built as "another model's". With
    ``HOSTED_PASSAGE_INDEX`` off in its settings it still marks the sets nobody holds and erases
    them after 30 days, and nothing else; on, the sets of a model other than its own go too, at
    once. The printed line shows the sets waiting out their 30 days."""
    a, book_a = reader(index_app, readers, "a")
    b, book_b = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1])
    b.mark(book_b, [1])
    e5 = index_app[2].state.settings.model_copy(
        update={"passage_model": "intfloat/multilingual-e5-small"})
    drain(worker(index_app[2], worker_dsn, StandIn(E5), settings=e5))     # the worker's model
    assert [row["model"] for row in sets(database)] == [E5.identity, E5.identity]
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE books SET deleted_at=now() WHERE id=%s", (book_b,))
    monkeypatch.setenv("HOSTED_PURGE_DSN", purge_dsn)

    def run(**settings) -> str:
        made = read_map_gate.hosted_settings("postgresql://unused.invalid/x",
                                             tmp_path / "objects",
                                             **{**CHAT, "passage_model_dir": "/unused/models",
                                                **settings})
        assert made.hosted_passage_index == settings.get("hosted_passage_index", False)
        monkeypatch.setattr("app.config.Settings", lambda *args, **kwargs: made)
        assert purge_module.main([]) == 0
        return capsys.readouterr().out

    # Off (the purge's default), and its PASSAGE_MODEL not the worker's: B's unheld set is
    # marked and kept its 30 days, then erased; nothing else goes.
    assert "passage sets erased 0, waiting 1, waiting runs dropped 0" in run()
    assert len(sets(database)) == 2
    mark_age(database, 30)
    assert "passage sets erased 1, waiting 0, waiting runs dropped 0" in run()
    [kept] = sets(database)
    assert kept["model"] == E5.identity and built(database, kept["id"]) == [1, 2, 3]
    assert "passage sets erased 0, waiting 0" in run(hosted_passage_index=False)
    # On, with the worker's model: nothing else goes.
    assert "passage sets erased 0, waiting 0" in run(
        hosted_passage_index=True, passage_model="intfloat/multilingual-e5-small")
    # On, with another model (the runbook's warning): the worker's set is erased as another's,
    # at once, though a reader holds its file.
    assert "passage sets erased 1, waiting 0" in run(hosted_passage_index=True)
    assert sets(database) == [] and index_rows(database) == {}


def test_with_the_index_off_the_purge_drops_its_waiting_runs(
        database, tenant_dsn, worker_dsn, readers, index_app, purge_dsn, tmp_path, monkeypatch,
        capsys) -> None:
    """Turning the index off (the runbook, section 4o): no worker claims a ``passage_index``
    job then, and a web not yet restarted still adds them. The break it catches: such jobs left
    waiting for ever, the purge dropping them while the index is on (a pending run would be
    lost), dropping a run under way or one of another kind, or leaving an earlier attempt of a
    dropped run behind."""
    a, book_a = reader(index_app, readers, "a")
    b, book_b = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1])
    b.mark(book_b, [1])
    with psycopg.connect(database) as conn:           # B's run was tried once and waits again
        [job_b] = conn.execute("UPDATE jobs SET attempt_count=1 WHERE owner_id=%s"
                               " AND kind='passage_index' RETURNING id",
                               (readers["b"],)).fetchone()
        conn.execute("INSERT INTO job_attempts (owner_id, job_id, attempt_no, worker_id,"
                     " lease_token_digest, leased_at, lease_expires_at, heartbeat_at,"
                     " finished_at, outcome) VALUES (%s, %s, 1, 'w', %s, now(),"
                     " now() + interval '1 minute', now(), now(), 'failed')",
                     (readers["b"], job_b, b"\0" * 32))
        notes = conn.execute("SELECT count(*) FROM jobs WHERE kind<>'passage_index'"
                             ).fetchone()[0]
    monkeypatch.setenv("HOSTED_PURGE_DSN", purge_dsn)

    def run(**settings) -> str:
        made = read_map_gate.hosted_settings("postgresql://unused.invalid/x",
                                             tmp_path / "objects",
                                             **{**CHAT, "passage_model_dir": "/unused/models",
                                                **settings})
        monkeypatch.setattr("app.config.Settings", lambda *args, **kwargs: made)
        assert purge_module.main([]) == 0
        return capsys.readouterr().out

    assert "passage sets erased 0, waiting 0, waiting runs dropped 0" in run(
        hosted_passage_index=True)
    assert len(waiting(database, readers["a"]) + waiting(database, readers["b"])) == 2
    with psycopg.connect(database) as conn:           # A's is under way: it is not touched
        conn.execute("UPDATE jobs SET state='running' WHERE owner_id=%s"
                     " AND kind='passage_index'", (readers["a"],))
    assert "waiting runs dropped 1" in run()
    assert jobs(database, readers["b"]) == []
    assert rows(database, "SELECT * FROM job_attempts WHERE job_id=%s", job_b) == []
    assert [job["state"] for job in jobs(database, readers["a"])] == ["running"]
    assert rows(database, "SELECT count(*) AS n FROM jobs WHERE kind<>'passage_index'"
                )[0]["n"] == notes
    assert "waiting runs dropped 0" in run()


def test_the_backfill_asks_once_per_read_book_of_readers_mothli_works_for(
        database, tenant_dsn, worker_dsn, readers, index_app) -> None:
    """The break it catches: books never opened indexed by the backfill, a second waiting run
    added, or the backfill building more than each reader has read."""
    a, book_a = reader(index_app, readers, "a")
    _b, _unread = reader(index_app, readers, "b", book("A Different Lamp Book"))
    a.mark(book_a, [1])
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM jobs WHERE kind='passage_index'")
    assert backfill(worker_dsn, tenant_dsn) == {"books": 1, "asked": 1, "held": 0}
    assert backfill(worker_dsn, tenant_dsn) == {"books": 1, "asked": 0, "held": 0}
    drain(worker(index_app[2], worker_dsn, StandIn()))
    assert built(database) == [1, 2, 3]
