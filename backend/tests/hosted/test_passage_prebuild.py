"""The catalogue's pre-built passage index (ADR 0062), without a database: which books it takes and
in what order, how it fetches, and what one run does with each book. The network is never
reached (every fetch goes to an in-memory transport or a fake), the model is a stand-in, and the
repository is an in-memory one with the worker repository's methods.

The breaks it catches: a book built that a reader could not add (or in another order than the
catalogue's most-read shelf); a fetch that says it was a reader's, goes to another host first or
comes too fast after the last; a file re-fetched every run although its set is complete and
kept; a run that ignores its limits, or that leaves its hold on the set when it is stopped; and a
progress line that prints anything of the book's text.
"""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app import classics
from app.classics import ClassicTooLarge, ClassicUnavailable, find_classic, rows_on_offer
from app.hosted.companion import passage_index
from app.hosted.companion import passage_prebuild as prebuild
from app.hosted.companion.passage_prebuild import Outcome, Prebuild, Stopped, catalogue_order, run
from app.hosted.passage_sets import HoldLost, PassageSet
from app.hosted.tenant import classics as hosted_classics
from app.hosted.tenant.api import NoBodyChapters, segment_epub
from app.passage_models import MODELS
from app.retrieval_passages import normalize_source, passage_windows
from tests.api._epub import epub_ncx

ARCTIC = MODELS["Snowflake/snowflake-arctic-embed-m-v2.0"]
CANARY = "PREBUILDCANARY"


def book(title: str = "The Long Lamp Book", chapters: int = 4) -> bytes:
    def text(n):
        return " ".join(f"{CANARY} part {n}, the keeper trimmed wick {i} by the harbour."
                        for i in range(1, 41))
    return epub_ncx([(f"c{n}.xhtml", f"Part {n}", f"Part {n}", text(n))
                     for n in range(1, chapters + 1)], title=title, author="Ada Writer")


class StandIn:
    """The model's interface with the registry's identity and size; numbers from a hash."""

    def __init__(self, model=ARCTIC, fail_after=None, stop_after=None):
        self.identity, self.dimensions = model.identity, model.dimensions
        self.windows, self.fail_after, self.stop_after = 0, fail_after, stop_after

    def embed_passage(self, title, passage):
        if self.stop_after is not None and self.windows >= self.stop_after:
            raise Stopped
        if self.fail_after is not None and self.windows >= self.fail_after:
            raise RuntimeError("the model could not run")
        self.windows += 1
        digest = hashlib.sha256(f"{title}|{passage}".encode()).digest()
        return tuple((digest[i % 32] - 127.5) / 128 for i in range(self.dimensions))


class Memory:
    """The worker repository's passage-set methods, in memory."""

    def __init__(self):
        self.sets: dict[tuple, dict] = {}
        self.calls: list[str] = []

    def _view(self, row) -> PassageSet:
        return PassageSet(None, row["id"], row["file"], row["split"], ARCTIC.dimensions,
                          row["ready"], row["failed"], row["failed"] is not None,
                          row["token"] is not None, row["kept_for"])

    def _row(self, index_set):
        return next(row for row in self.sets.values() if row["id"] == index_set.id)

    def kept_passage_sets(self, tag, *, windows, model):
        return [self._view(row) for key, row in self.sets.items()
                if row["kept_for"] == tag and key[2:] == (windows, model)]

    def passage_set_for_file(self, file_hash, split_hash, *, windows, model, dimensions,
                             create=False):
        key = (file_hash, split_hash, windows, model)
        made = key not in self.sets and create
        if made:
            self.sets[key] = {"id": uuid.uuid4(), "file": file_hash, "split": split_hash,
                              "ready": None, "failed": None, "token": None, "kept_for": None,
                              "chapters": {}, "windows": {}}
        return (self._view(self.sets[key]) if key in self.sets else None), made

    def keep_passage_set(self, index_set, tag):
        row = self._row(index_set)
        if row["kept_for"] not in (None, tag):
            return False
        row["kept_for"] = tag
        return True

    def settle_kept_passage_sets(self, index_set, tag):
        for row in self.sets.values():
            if row["kept_for"] == tag and row["id"] != index_set.id:
                row["kept_for"] = None

    def hold_passage_set(self, index_set, token):
        row = self._row(index_set)
        if row["token"] not in (None, token):
            return False
        row["token"] = token
        self.calls.append("hold")
        return True

    def release_passage_set(self, index_set, token, *, ready):
        row = self._row(index_set)
        if row["token"] == token:
            row["token"] = None
            row["ready"] = row["ready"] or ("now" if ready else None)
            self.calls.append("release")

    def fail_passage_set(self, index_set, token):
        row = self._row(index_set)
        if row["token"] == token:
            row["token"], row["failed"] = None, "now"

    def finished_passage_chapters(self, index_set):
        return frozenset(self._row(index_set)["chapters"])

    def stored_passage_starts(self, index_set, atom):
        return frozenset(start for (chapter, start) in self._row(index_set)["windows"]
                         if chapter == atom)

    def store_passage_windows(self, index_set, token, *, atom, windows, length=None):
        row = self._row(index_set)
        if row["token"] != token:
            raise HoldLost("held by another run")
        for start, end, vector in windows:
            row["windows"][(atom, start)] = (end, vector)
        if length is not None:
            row["chapters"][atom] = length


class Clock:
    def __init__(self):
        self.now, self.slept = 1000.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.now += seconds


ENTRY = find_classic("1342")


def entry(pg: int) -> dict:
    return {**ENTRY, "id": str(pg), "pg": pg}


def make(files=None, *, repository=None, embedder=None, clock=None, **options):
    """A run over fake files: ``files[pg]`` is the EPUB bytes or an exception to raise."""
    files = files or {}
    fetched: list[int] = []
    clock = clock or Clock()

    def fetch(found):
        fetched.append(found["pg"])
        clock.now += 1                  # a download takes a second
        served = files.get(found["pg"], book())
        if isinstance(served, Exception):
            raise served
        return served

    built = Prebuild(repository or Memory(), fetch, embedder or StandIn(), ARCTIC,
                     clock=clock, sleep=clock.sleep, **options)
    return built, fetched, clock


def test_the_order_is_the_catalogues_most_read_shelf_under_the_readers_own_rule() -> None:
    """Most-read first, those with a genre (as the front page's first shelf), each exactly the
    entry a reader's add would fetch, never one the public-domain rule keeps from readers."""
    taken = catalogue_order(0, 50)
    expected = [row.pg for row in rows_on_offer(0) if row.genres][:50]
    assert [found["pg"] for found in taken] == expected and len(taken) == 50
    assert all(found == find_classic(found["id"]) for found in taken)
    front = classics.front_page()[0]
    assert front["id"] == "popular"
    assert [found["pg"] for found in front["books"]] == expected[:len(front["books"])]
    strict = catalogue_order(95, 30)
    assert strict and all(find_classic(found["id"], min_years_since_death=95) is not None
                          for found in strict)
    assert [found["pg"] for found in strict] == [
        row.pg for row in rows_on_offer(95) if row.genres][:30]
    assert len(catalogue_order(0, 3)) == 3


def test_the_fetch_is_the_readers_guarded_fetch_with_an_honest_user_agent(monkeypatch) -> None:
    seen = []

    def served(request):
        seen.append((str(request.url), request.headers["user-agent"]))
        return httpx.Response(200, content=b"EPUBBYTES")

    monkeypatch.setattr(hosted_classics, "_transport", lambda: httpx.MockTransport(served))
    blob = hosted_classics._download(ENTRY, 1000, user_agent=prebuild.USER_AGENT)
    assert blob == b"EPUBBYTES"
    assert seen == [("https://gutenberg.pglaf.org/cache/epub/1342/pg1342-images-3.epub",
                     prebuild.USER_AGENT)]
    assert "reader" not in prebuild.USER_AGENT and "@" not in prebuild.USER_AGENT
    assert prebuild.USER_AGENT.startswith("Mothli")
    # The reader's add still says it was theirs.
    seen.clear()
    hosted_classics._download(ENTRY, 1000)
    assert seen[0][1] == classics._USER_AGENT
    monkeypatch.setattr(hosted_classics, "_transport",
                        lambda: httpx.MockTransport(
                            lambda request: httpx.Response(200, content=b"x" * 2000)))
    with pytest.raises(ClassicTooLarge):
        hosted_classics._download(ENTRY, 1000, user_agent=prebuild.USER_AGENT)


def test_the_key_is_the_one_a_readers_import_works_out() -> None:
    """``segment_epub`` is what ``store_epub`` runs; the book id an import makes up changes
    neither fingerprint, so a set built ahead is the set of every reader's copy of the file."""
    blob = book()
    first = segment_epub(blob, str(uuid.uuid4()))
    second = segment_epub(blob, str(uuid.uuid4()))
    assert first[2] == hashlib.sha256(blob).hexdigest()
    assert (first[2], first[3]) == (second[2], second[3])
    assert segment_epub(book("Another"), str(uuid.uuid4()))[2:] != first[2:]
    with pytest.raises(Exception):  # noqa: B017 - whatever the parser raises
        segment_epub(b"not an epub", "x")
    import inspect

    from app.hosted.tenant import api
    assert "segment_epub" in inspect.getsource(api.store_epub)
    assert issubclass(NoBodyChapters, ValueError)


def test_a_book_is_built_whole_kept_and_then_left_alone_without_a_fetch() -> None:
    built, fetched, clock = make({11: book("Another Lamp Book")})
    lines = []
    summary = run(built, [entry(1342), entry(11)], out=lines.append)
    assert summary.counts == {"built": 2}
    assert fetched == [1342, 11]
    rows = list(built.repository.sets.values())
    assert [row["kept_for"] for row in rows] == ["gutenberg:1342", "gutenberg:11"]
    assert all(row["ready"] and row["token"] is None and sorted(row["chapters"]) == [1, 2, 3, 4]
               for row in rows)
    assert built.embedder.windows == sum(len(row["windows"]) for row in rows)
    # Run again: both are complete and kept, so nothing is fetched or embedded.
    again, fetched_again, _clock = make(repository=built.repository)
    summary = run(again, [entry(1342), entry(11)], out=lines.append)
    assert summary.counts == {"there": 2} and fetched_again == [] and again.embedder.windows == 0
    # With --recheck the files are fetched again; unchanged, nothing is built.
    rechecked, fetched_again, _clock = make({11: book("Another Lamp Book")},
                                            repository=built.repository, recheck=True)
    assert run(rechecked, [entry(1342), entry(11)], out=lines.append).counts == {"there": 2}
    assert fetched_again == [1342, 11] and rechecked.embedder.windows == 0
    assert all(CANARY not in line and "Lamp" not in line for line in lines)
    assert lines[0].startswith("1/2 gutenberg:1342: built (4 chapters, ")


def test_a_file_already_complete_for_another_catalogue_number_stays_that_ones() -> None:
    built, _fetched, _clock = make()
    summary = run(built, [entry(1342), entry(11)], out=lambda line: None)
    assert summary.counts == {"built": 1, "there": 1}
    [row] = built.repository.sets.values()
    assert row["kept_for"] == "gutenberg:1342"


def test_downloads_come_one_at_a_time_and_the_pause_apart() -> None:
    files = {11: book("B"), 84: book("C")}
    built, fetched, clock = make(files, pause_seconds=7.5)
    run(built, [entry(1342), entry(11), entry(84)], out=lambda line: None)
    assert fetched == [1342, 11, 84]
    # Each pause counts from the end of the last download; building took no time on this clock.
    assert clock.slept == [7.5, 7.5]


def test_books_a_reader_could_not_add_are_skipped_and_a_source_away_is_a_failure() -> None:
    files = {11: ClassicTooLarge("too large"), 84: ClassicUnavailable("away"),
             98: b"not an epub at all"}
    built, fetched, _clock = make(files)
    lines = []
    summary = run(built, [entry(11), entry(84), entry(98)], out=lines.append)
    assert summary.counts == {"skipped": 2, "failed": 1}
    assert built.repository.sets == {}
    assert summary.line().startswith(
        "built 0, already there 0, partly built 0, skipped 2 (larger than a reader may add 1, "
        "not a readable EPUB 1), failed 1 (could not be fetched 1)")


def test_a_model_failure_marks_the_set_and_the_run_goes_on() -> None:
    built, _fetched, _clock = make({11: book("B")}, embedder=StandIn(fail_after=3))
    summary = run(built, [entry(1342), entry(11)], out=lambda line: None)
    assert summary.counts == {"failed": 2}
    assert all(row["failed"] and row["token"] is None
               for row in built.repository.sets.values())


def test_the_most_books_and_the_minutes_bound_a_run_and_a_cut_book_goes_on_next_time(
        monkeypatch) -> None:
    built, fetched, _clock = make({11: book("B")}, max_downloads=1)
    summary = run(built, [entry(1342), entry(11)], out=lambda line: None)
    assert fetched == [1342] and summary.stopped == "the most books for one run"
    # A deadline reached inside a book: whole chapters only, the hold let go, kept, not ready.
    monkeypatch.setattr(passage_index, "RENEW_EVERY", 1)
    clock = Clock()
    stand_in = StandIn()
    slow = SimpleNamespace(identity=stand_in.identity, windows=0)

    def embed(title, passage):
        clock.now += 30
        return stand_in.embed_passage(title, passage)

    slow.embed_passage = embed
    cut, _fetched, clock = make(embedder=slow, clock=clock, deadline=clock() + 200)
    summary = run(cut, [entry(1342), entry(11)], out=lambda line: None)
    assert summary.counts == {"partial": 1} and summary.stopped == "the time limit"
    [row] = cut.repository.sets.values()
    assert row["token"] is None and row["ready"] is None and row["kept_for"] == "gutenberg:1342"
    assert row["chapters"] and len(row["chapters"]) < 4
    # The next run fetches it again (its kept set is not complete) and builds only the rest.
    done = len(row["windows"])
    rest, fetched, _clock = make(repository=cut.repository)
    assert run(rest, [entry(1342)], out=lambda line: None).counts == {"built": 1}
    assert fetched == [1342] and row["ready"] and rest.embedder.windows == len(row["windows"]) - done


def test_stopped_mid_book_lets_go_of_the_set_and_prints_its_summary(monkeypatch) -> None:
    monkeypatch.setattr(passage_index, "RENEW_EVERY", 2)
    built, _fetched, _clock = make(embedder=StandIn(stop_after=3))
    lines = []
    summary = run(built, [entry(1342), entry(11)], out=lines.append)
    assert summary.stopped == "asked to stop"
    [row] = built.repository.sets.values()
    assert row["token"] is None and row["ready"] is None
    assert built.repository.calls == ["hold", "release"]
    # Only the whole batch before the stop was stored, and a chapter's row only with all of its
    # windows.
    assert len(row["windows"]) == 2
    _id, _result, chapters, _file, _split = prebuild._segment(book())
    every = {chapter["ordinal"]: len(list(passage_windows(normalize_source(chapter["text"]))))
             for chapter in chapters}
    for atom in row["chapters"]:
        assert len([key for key in row["windows"] if key[0] == atom]) == every[atom]
    assert lines[-2] == "1/2 gutenberg:1342: stopped; the next run goes on"
    assert "stopped: asked to stop" in lines[-1]


def test_a_set_held_by_a_readers_run_is_skipped_for_now() -> None:
    repository = Memory()
    blob = book()
    _id, _result, _chapters, file_hash, split_hash = prebuild._segment(blob)
    index_set, _made = repository.passage_set_for_file(
        file_hash, split_hash, windows=prebuild.PASSAGE_INDEX_VERSION, model=ARCTIC.identity,
        dimensions=ARCTIC.dimensions, create=True)
    repository.hold_passage_set(index_set, uuid.uuid4())
    built, _fetched, _clock = make(repository=repository)
    assert built.book(entry(1342)) == Outcome("skipped", "another run is building it")


def test_the_command_refuses_to_run_with_the_index_off(monkeypatch, capsys) -> None:
    monkeypatch.setenv("DEPLOYMENT_MODE", "local")
    with pytest.raises(SystemExit) as stopped:
        prebuild.main(["run", "--limit", "1"])
    assert stopped.value.code == 2
    assert "HOSTED_PASSAGE_INDEX is off" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        prebuild.main(["run", "--max-books", "0"])
    assert "must be positive" in capsys.readouterr().err
