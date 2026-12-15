"""The catalogue's pre-built passage index (ADR 0062), on real PostgreSQL: built by the command as
the worker role the deployment grants, fetched through the reader's own guarded fetch from an
in-memory source (the network is never reached), with a stand-in model.

Proven here: a set built ahead has exactly the rows a reader's runs build for the same file; a
reader who adds that catalogue book gets that set (the same key) and is served only what they
have read, and their own index run does nothing and costs nothing; the purge never marks or
erases a kept set, at 30 days or a year, of this model or another, while every other set is
treated as before, and the undo hands a kept set back to it; a changed file gets a new kept set
and the old one the ordinary 30 days once nobody holds it; and a run stopped by SIGTERM in the
middle of a book serves whole chapters only, lets go of the set, and the next run goes on to
the same rows.
"""

from __future__ import annotations

import os
import signal
from types import SimpleNamespace

import httpx
import psycopg
import pytest

from app.classics import find_classic
from app.hosted.companion import passage_index
from app.hosted.companion import passage_prebuild as prebuild
from app.hosted.companion.passage_prebuild import Prebuild, run
from app.hosted.jobs import PostgresWorkerRepository
from app.hosted.purge import PassageSetPurgeResult, PostgresAccountPurge, purge_passage_sets
from app.hosted.tenant import classics as hosted_classics
from app.retrieval_passages import PASSAGE_INDEX_VERSION, normalize_source, passage_windows
from tests.hosted import test_passage_index_jobs_postgres as jobs
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    Reader,
    restore_caps,
)
from tests.hosted.test_free_library_postgres import Source

pytestmark = pytest.mark.postgres

admin_dsn = jobs.admin_dsn
database = jobs.database
tenant_dsn = jobs.tenant_dsn
readers = jobs.readers
worker_dsn = jobs.worker_dsn
purge_dsn = jobs.purge_dsn
index_app = jobs.index_app

ARCTIC, E5, ARCTIC_NOW = jobs.ARCTIC, jobs.E5, jobs.ARCTIC_NOW
PRIDE = find_classic("1342")
TAG = "gutenberg:1342"
rows, sets, built, door, shelf = jobs.rows, jobs.sets, jobs.built, jobs.door, jobs.shelf


@pytest.fixture(autouse=True)
def source(monkeypatch) -> Source:
    """Project Gutenberg, in memory: 1342 is the eight-chapter test book."""
    served = Source(monkeypatch)
    served.files[1342] = jobs.book()
    return served


def ahead(worker_dsn, embedder=None, **options) -> Prebuild:
    """The command's run, as the worker role, through the reader's own guarded fetch."""
    repository = PostgresWorkerRepository(worker_dsn)
    repository.check_runtime_role()

    def fetch(entry):
        return hosted_classics._download(entry, 10_000_000, user_agent=prebuild.USER_AGENT)

    return Prebuild(repository, fetch, embedder or jobs.StandIn(), ARCTIC, pause_seconds=0,
                    **options)


def quiet(line) -> None:
    pass


def add(index_app, readers, label: str) -> tuple[Reader, str]:
    client, tokens, _app = index_app
    who = Reader(client, tokens, label, readers[label])
    response = who.call("POST", "/api/classics/1342")
    assert response.status_code == 201, response.text
    return who, response.json()["id"]


def test_a_set_built_ahead_has_exactly_the_rows_a_readers_runs_build(
        database, worker_dsn, readers, index_app, source, capsys) -> None:
    """The break it catches: windows, offsets, numbers or the set's key that differ from what a
    reader's own runs would have built for the same file, so a set built ahead would answer
    otherwise than one built by reading, or be found by nobody."""
    a, book_a = jobs.reader(index_app, readers, "a", jobs.book())
    a.mark(book_a, list(range(1, jobs.CHAPTERS + 1)))
    jobs.drain(jobs.worker(index_app[2], worker_dsn, jobs.StandIn()))
    [by_reading] = sets(database)
    assert by_reading["ready_at"] is not None
    expected = jobs.windows_of(database, by_reading["id"])
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM passage_sets")
        conn.execute("DELETE FROM jobs WHERE kind='passage_index'")
    summary = run(ahead(worker_dsn), [PRIDE], out=quiet)
    assert summary.counts == {"built": 1}
    [by_command] = sets(database)
    assert (by_command["file_hash"], by_command["split_hash"]) == (
        by_reading["file_hash"], by_reading["split_hash"])
    assert (by_command["windows"], by_command["model"], by_command["dimensions"]) == (
        by_reading["windows"], by_reading["model"], by_reading["dimensions"])
    assert jobs.windows_of(database, by_command["id"]) == expected
    assert built(database) == list(range(1, jobs.CHAPTERS + 1))
    assert by_command["ready_at"] is not None and by_command["building_token"] is None
    assert by_command["kept_for"] == TAG and by_command["kept_since"] is not None
    assert by_command["owner_id"] == by_reading["owner_id"]       # the notes account
    # The fetch was the reader's guarded one, from the mirror, saying who asked.
    assert source.seen == ["https://gutenberg.pglaf.org/cache/epub/1342/pg1342-images-3.epub"]
    # What the operator's status shows: numbers and catalogue numbers only.
    prebuild._status(PostgresWorkerRepository(worker_dsn), SimpleNamespace(
        passage_model="Snowflake/snowflake-arctic-embed-m-v2.0",
        classics_min_years_since_death=0), 600)
    shown = capsys.readouterr().out.splitlines()
    assert shown[0].startswith(f"{TAG}: ready, {jobs.CHAPTERS} chapters, {len(expected)} windows")
    assert shown[1].startswith("kept sets 1; not built 0; of the first ")
    assert shown[1].endswith(" 1 have a complete kept set for this model")


def test_a_reader_who_adds_the_book_is_served_only_what_they_have_read_and_builds_nothing(
        database, tenant_dsn, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: a set built ahead served past the reader's read map (a kept set is
    a set like any other at the door), not found for a reader's copy of the same file, or a
    reader's own index run reading the file, loading the model or building again."""
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"built": 1}
    [kept] = sets(database)
    a, book_a = add(index_app, readers, "a")
    [mine] = rows(database, "SELECT file_hash, split_hash FROM books WHERE id=%s", book_a)
    assert (mine["file_hash"], mine["split_hash"]) == (kept["file_hash"], kept["split_hash"])
    # Every finished chapter is listed (the shelf says nothing about reading) ...
    assert shelf(tenant_dsn, readers["a"], [book_a]) == [
        (book_a, n) for n in range(1, jobs.CHAPTERS + 1)]
    # ... but the door hands out nothing unread.
    assert door(tenant_dsn, readers["a"], [book_a]) == []
    a.mark(book_a, [2])
    found = door(tenant_dsn, readers["a"], [book_a])
    stored = jobs.windows_of(database, kept["id"])
    chapter_two = [(atom, start, end) for atom, start, end, _meaning in stored if atom == 2]
    assert sorted((atom, start, end) for _book, atom, start, end in found) == chapter_two
    # Another reader without the book is served nothing of it.
    assert door(tenant_dsn, readers["b"], [book_a]) == []
    # The reader's own index run (asked for by marking the chapter) finds the set complete and
    # ends: no file read, no model, nothing embedded, no next run.
    read = []
    real = passage_index.HostedBookSource.verified_source
    monkeypatch.setattr(passage_index.HostedBookSource, "verified_source",
                        lambda self, *args: read.append(1) or real(self, *args))
    model = jobs.StandIn()
    assert len(jobs.waiting(database, readers["a"])) == 1
    assert jobs.drain(jobs.worker(index_app[2], worker_dsn, model)) == 1
    assert read == [] and model.windows == 0
    assert jobs.waiting(database, readers["a"]) == []
    assert [row["id"] for row in sets(database)] == [kept["id"]]
    assert jobs.windows_of(database, kept["id"]) == stored
    assert PostgresWorkerRepository(worker_dsn).new_passage_sets_today(readers["a"]) == 0


def test_the_purge_never_marks_or_erases_a_kept_set_and_the_undo_hands_it_back(
        database, worker_dsn, readers, index_app, purge_dsn) -> None:
    """The break it catches: a kept set marked, or erased at 30 days, a year, or as another
    model's; another set no longer marked and erased as before; the purge role able to take the
    keep off; or the undo leaving a set the purge can never erase."""
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"built": 1}
    [kept] = sets(database)
    b, book_b = jobs.reader(index_app, readers, "b", jobs.book("A Different Lamp Book"))
    b.mark(book_b, [1])
    jobs.drain(jobs.worker(index_app[2], worker_dsn, jobs.StandIn()))
    ordinary = jobs.set_of(database, book_b)
    jobs.remove(b, book_b)
    before = jobs.index_rows(database)
    purge = PostgresAccountPurge(purge_dsn)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(erased=0, waiting=1)
    assert jobs.marks(database) == {kept["id"]: None, ordinary: jobs.marks(database)[ordinary]}
    assert jobs.marks(database)[ordinary] is not None
    jobs.mark_age(database, 30)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(1, 0)
    assert [row["id"] for row in sets(database)] == [kept["id"]]
    # Even a kept set carrying a mark a year old (as if marked before it was kept) is never
    # erased: not as unheld, not by a run with the index off, not as another model's.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET no_holder_since=now()-interval '365 days'")
    for options in (ARCTIC_NOW, {"windows": None, "model": None},
                    {"windows": PASSAGE_INDEX_VERSION, "model": E5.identity},
                    {"windows": "another-version", "model": ARCTIC.identity}):
        assert purge.erase_passage_sets(**options) == 0
    assert jobs.index_rows(database) == {kept["id"]: before[kept["id"]]}
    # The purge role reads the keep and cannot change it.
    with psycopg.connect(purge_dsn) as conn:
        assert conn.execute("SELECT kept_for FROM passage_sets").fetchone()[0] == TAG
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE passage_sets SET kept_for=NULL, kept_since=NULL")
    # The undo: from then on a set like any other, marked, then erased at 30 days.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET no_holder_since=NULL")
    assert PostgresWorkerRepository(worker_dsn).unkeep_passage_sets() == 1
    assert sets(database)[0]["kept_for"] is None and sets(database)[0]["kept_since"] is None
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    jobs.mark_age(database, 29)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    jobs.mark_age(database, 30)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(1, 0)
    assert sets(database) == [] and jobs.index_rows(database) == {}


def test_a_changed_file_gets_a_new_kept_set_and_the_old_one_the_ordinary_30_days(
        database, tenant_dsn, worker_dsn, readers, index_app, purge_dsn, source) -> None:
    """The break it catches: a book whose file Project Gutenberg regenerated keeping only its
    old set (which the next reader's copy no longer matches), the old set kept for ever, erased
    under a reader who still holds the old file, or a run re-fetching every kept book."""
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"built": 1}
    [old] = sets(database)
    a, book_a = add(index_app, readers, "a")                   # holds the old file
    source.files[1342] = jobs.book("The Long Lamp Book, Regenerated")
    seen = len(source.seen)
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"there": 1}
    assert len(source.seen) == seen                            # no fetch without --recheck
    assert run(ahead(worker_dsn, recheck=True), [PRIDE], out=quiet).counts == {"built": 1}
    new = next(row for row in sets(database) if row["id"] != old["id"])
    states = {row["id"]: (row["kept_for"], row["ready_at"] is not None)
              for row in sets(database)}
    assert states == {old["id"]: (None, True), new["id"]: (TAG, True)}
    assert new["file_hash"] != old["file_hash"]
    # A reader adding the book now gets the new file, and its set.
    b, book_b = add(index_app, readers, "b")
    assert len(shelf(tenant_dsn, readers["b"], [book_b])) == jobs.CHAPTERS
    assert jobs.set_of(database, book_b) == new["id"]
    # The old set: held by reader a, so not marked; once a lets it go, the ordinary 30 days.
    purge = PostgresAccountPurge(purge_dsn)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 0)
    jobs.remove(a, book_a)
    jobs.remove(b, book_b)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(0, 1)
    assert jobs.marks(database)[new["id"]] is None
    jobs.mark_age(database, 30)
    assert purge_passage_sets(purge, **ARCTIC_NOW) == PassageSetPurgeResult(1, 0)
    assert [row["id"] for row in sets(database)] == [new["id"]]


class SignalledStandIn(jobs.StandIn):
    """Sends this process SIGTERM as it embeds window ``at`` (counting from one)."""

    def __init__(self, at: int):
        super().__init__()
        self.at, self.calls = at, 0

    def embed_passage(self, title, passage):
        self.calls += 1
        if self.calls == self.at:
            os.kill(os.getpid(), signal.SIGTERM)
        return super().embed_passage(title, passage)


def test_a_run_stopped_mid_book_serves_whole_chapters_only_and_the_next_goes_on(
        database, tenant_dsn, worker_dsn, readers, index_app, monkeypatch) -> None:
    """The break it catches: a SIGTERM that leaves a chapter half-served, the set held for
    minutes, a resumed run embedding again what was stored, or rows other than an unbroken
    run's."""
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"built": 1}
    [whole] = sets(database)
    expected = jobs.windows_of(database, whole["id"])
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM passage_sets")
    monkeypatch.setattr(passage_index, "RENEW_EVERY", 1)
    chapters = prebuild._segment(jobs.book())[2]
    first = len(list(passage_windows(normalize_source(chapters[0]["text"]))))
    stopping = SignalledStandIn(at=first + 2)       # inside chapter 2, after one of its batches
    previous = signal.signal(signal.SIGTERM, prebuild._on_sigterm)
    lines = []
    try:
        summary = run(ahead(worker_dsn, stopping), [PRIDE], out=lines.append)
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert summary.stopped == "asked to stop"
    assert lines[-2] == "1/1 gutenberg:1342: stopped; the next run goes on"
    [cut] = sets(database)
    assert cut["building_token"] is None and cut["building_until"] is None
    assert cut["ready_at"] is None and cut["kept_for"] == TAG
    assert built(database) == [1]
    stored = jobs.windows_of(database, cut["id"])
    assert [row for row in stored if row[0] == 1] == [row for row in expected if row[0] == 1]
    assert [row[0] for row in stored].count(2) == 1  # one batch of chapter 2, not served
    # A reader who has read chapters 1 and 2 is served chapter 1 only: 2 is not whole.
    a, book_a = add(index_app, readers, "a")
    a.mark(book_a, [1, 2])
    assert {row[1] for row in door(tenant_dsn, readers["a"], [book_a])} == {1}
    # Run again: the kept set is not complete, so the book is fetched again and finished.
    model = jobs.StandIn()
    assert run(ahead(worker_dsn, model), [PRIDE], out=quiet).counts == {"built": 1}
    assert jobs.windows_of(database, cut["id"]) == expected
    assert model.windows == len(expected) - len(stored)
    assert sets(database)[0]["ready_at"] is not None
    assert {row[1] for row in door(tenant_dsn, readers["a"], [book_a])} == {1, 2}


def test_a_complete_set_also_marked_failed_is_carried_on_by_a_readers_run(
        database, tenant_dsn, worker_dsn, readers, index_app) -> None:
    """ADR 0062 section 7: a reader's run leaves a set alone only when it is complete and not
    marked failed. The one difference from before: a complete set missing a chapter (as after a
    change to which chapters count as content) is not filled in by a reader's run; one also
    marked failed (more than a day ago) still is, as before."""
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"built": 1}
    [kept] = sets(database)
    expected = jobs.windows_of(database, kept["id"])
    with psycopg.connect(database) as conn:          # chapter 8 gone, the set still complete
        conn.execute("DELETE FROM passages WHERE atom=8")
        conn.execute("DELETE FROM passage_chapters WHERE atom=8")
    a, book_a = add(index_app, readers, "a")
    a.mark(book_a, list(range(1, jobs.CHAPTERS + 1)))
    model = jobs.StandIn()
    jobs.drain(jobs.worker(index_app[2], worker_dsn, model))
    assert model.windows == 0 and 8 not in built(database)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET failed_at=now()-interval '25 hours'")
    jobs.PassageIndexQueue(tenant_dsn, jobs.OwnerId(readers["a"])).ensure(book_a)
    jobs.drain(jobs.worker(index_app[2], worker_dsn, model))
    assert model.windows > 0 and built(database) == list(range(1, jobs.CHAPTERS + 1))
    assert jobs.windows_of(database, kept["id"]) == expected


def test_one_run_at_a_time_and_the_books_not_built_are_the_worker_roles_alone(
        database, tenant_dsn, worker_dsn, purge_dsn, source, capsys) -> None:
    """The break it catches: two runs at once (each fetching every book, racing for holds), or
    the remembered skips readable or writable by any role but the worker."""
    first, second = PostgresWorkerRepository(worker_dsn), PostgresWorkerRepository(worker_dsn)
    with first.prebuild_lock() as mine:
        assert mine
        with second.prebuild_lock() as theirs:
            assert not theirs
    with second.prebuild_lock() as theirs:
        assert theirs                                  # let go when the first run ends
    # A book that could not be fetched is remembered; the next run downloads nothing.
    source.files[1342] = lambda request: httpx.Response(503)
    summary = run(ahead(worker_dsn), [PRIDE], out=quiet)
    assert summary.counts == {"failed": 1}
    seen = len(source.seen)
    assert run(ahead(worker_dsn), [PRIDE], out=quiet).counts == {"skipped": 1}
    assert len(source.seen) == seen
    [row] = first.prebuild_skips()
    assert (row["kept_for"], row["reason"]) == (TAG, "unavailable")
    prebuild._status(first, SimpleNamespace(
        passage_model="Snowflake/snowflake-arctic-embed-m-v2.0",
        classics_min_years_since_death=0), 5)
    assert capsys.readouterr().out.startswith(f"{TAG}: not built (unavailable), last tried ")
    # --recheck fetches it; built, it is forgotten.
    source.files[1342] = jobs.book()
    assert run(ahead(worker_dsn, recheck=True), [PRIDE], out=quiet).counts == {"built": 1}
    assert first.prebuild_skips() == []
    for dsn in (tenant_dsn, purge_dsn):
        with psycopg.connect(dsn) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM passage_prebuild_skips")
