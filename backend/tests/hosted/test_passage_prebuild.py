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

import contextlib
import hashlib
import itertools
import uuid
from types import SimpleNamespace

import httpx
import psycopg
import pytest

from app import classics
from app.classics import ClassicTooLarge, ClassicUnavailable, find_classic, rows_on_offer
from app.hosted.companion import passage_index
from app.hosted.companion import passage_prebuild as prebuild
from app.hosted.companion.passage_prebuild import Outcome, Prebuild, Stopped, catalogue_order, run
from app.hosted.passage_sets import HoldLost, PassageSet
from app.hosted.tenant import classics as hosted_classics
from app.hosted.tenant import api as tenant_api
from app.hosted.tenant.api import NoBodyChapters, epub_fingerprints, segment_epub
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
        self.skips: dict[str, tuple[str, float]] = {}      # tag: (reason, seconds ago)
        self.locked = False
        self._order = itertools.count()

    def _view(self, row) -> PassageSet:
        return PassageSet(None, row["id"], row["file"], row["split"], ARCTIC.dimensions,
                          row["ready"], row["failed"], row["failed"] is not None,
                          row["token"] is not None, row["kept_for"])

    def _row(self, index_set):
        return next(row for row in self.sets.values() if row["id"] == index_set.id)

    def kept_passage_sets(self, tag, *, windows, model):
        return [self._view(row) for key, row in sorted(
                    self.sets.items(), key=lambda item: item[1].get("kept_since", 0))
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
        if row["kept_for"] is None:
            row["kept_since"] = next(self._order)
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

    def prebuild_skip(self, tag):
        return self.skips.get(tag)

    def record_prebuild_skip(self, tag, reason):
        self.skips[tag] = (reason, 0.0)

    def forget_prebuild_skip(self, tag):
        self.skips.pop(tag, None)

    @contextlib.contextmanager
    def prebuild_lock(self):
        got, self.locked = not self.locked, True
        try:
            yield got
        finally:
            if got:
                self.locked = False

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

    def keys(blob):
        book_id = str(uuid.uuid4())
        return epub_fingerprints(blob, segment_epub(blob, book_id)[1], book_id)

    first = keys(blob)
    assert first[0] == hashlib.sha256(blob).hexdigest()
    assert first == keys(blob)
    assert keys(book("Another")) != first
    with pytest.raises(Exception):  # noqa: B017 - whatever the parser raises
        segment_epub(b"not an epub", "x")
    import inspect

    source = inspect.getsource(tenant_api.store_epub)
    assert "segment_epub" in source and "epub_fingerprints" in source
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
    assert summary.counts == {"built": 1, "skipped": 1}
    assert summary.reasons == {("skipped", "the same file is kept for another number"): 1}
    [row] = built.repository.sets.values()
    assert row["kept_for"] == "gutenberg:1342"
    # Remembered: the next run downloads neither.
    again, fetched, _clock = make(repository=built.repository)
    assert run(again, [entry(1342), entry(11)], out=lambda line: None).counts == {
        "there": 1, "skipped": 1}
    assert fetched == []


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
    _id, _result, chapters = prebuild._segment(book())
    every = {chapter["ordinal"]: len(list(passage_windows(normalize_source(chapter["text"]))))
             for chapter in chapters}
    for atom in row["chapters"]:
        assert len([key for key in row["windows"] if key[0] == atom]) == every[atom]
    assert lines[-2] == "1/2 gutenberg:1342: stopped; the next run goes on"
    assert "stopped: asked to stop" in lines[-1]


def test_a_set_held_by_a_readers_run_is_skipped_for_now() -> None:
    repository = Memory()
    blob = book()
    book_id, _result, chapters = prebuild._segment(blob)
    file_hash, split_hash = epub_fingerprints(blob, chapters, book_id)
    index_set, _made = repository.passage_set_for_file(
        file_hash, split_hash, windows=prebuild.PASSAGE_INDEX_VERSION, model=ARCTIC.identity,
        dimensions=ARCTIC.dimensions, create=True)
    repository.hold_passage_set(index_set, uuid.uuid4())
    built, _fetched, _clock = make(repository=repository)
    assert built.book(entry(1342)) == Outcome("skipped", "another run is building it",
                                              code="busy")


def test_the_command_refuses_to_run_with_the_index_off(monkeypatch, capsys) -> None:
    monkeypatch.setenv("DEPLOYMENT_MODE", "local")
    with pytest.raises(SystemExit) as stopped:
        prebuild.main(["run", "--limit", "1"])
    assert stopped.value.code == 2
    assert "HOSTED_PASSAGE_INDEX is off" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        prebuild.main(["run", "--max-books", "0"])
    assert "must be positive" in capsys.readouterr().err


def test_a_pause_follows_a_failed_download_too() -> None:
    built, fetched, clock = make({11: ClassicUnavailable("away"), 84: ClassicTooLarge("big")},
                                 pause_seconds=5)
    run(built, [entry(11), entry(84), entry(1342)], out=lambda line: None)
    assert fetched == [11, 84, 1342] and clock.slept == [5, 5]


def test_drm_no_body_gated_and_no_content_files_are_skipped_as_a_reader_would_be_refused(
        monkeypatch) -> None:
    """``_segment`` maps what ``segment_epub`` raises (as ``store_epub`` does for a reader) and a
    file whose chapters cannot be checked (never served by ``HostedBookSource``)."""
    from app.ingest.segmentation.epub_segmenter import EpubDrmError

    blob = book()
    real = tenant_api.segment_epub
    for raised, expected in ((EpubDrmError("drm"), ("DRM-protected", "drm")),
                             (NoBodyChapters("none"), ("no body chapters", "no_body")),
                             (ValueError("broken"), ("not a readable EPUB", "unreadable"))):
        def refuse(blob, book_id, raised=raised):
            raise raised
        monkeypatch.setattr(tenant_api, "segment_epub", refuse)
        assert prebuild._segment(blob) == Outcome("skipped", expected[0], code=expected[1])
    monkeypatch.setattr(tenant_api, "segment_epub", real)
    # A real file with nothing but a contents page: no body chapters, as a reader's add says.
    assert prebuild._segment(epub_ncx([("c1.xhtml", "Contents", "Contents", "")])) == Outcome(
        "skipped", "no body chapters", code="no_body")
    monkeypatch.setattr(prebuild, "gated", lambda result: True)
    assert prebuild._segment(blob) == Outcome(
        "skipped", "its chapters cannot be checked against the file", code="gated")
    monkeypatch.setattr(prebuild, "gated", lambda result: False)
    monkeypatch.setattr(prebuild, "is_content", lambda atom: False)
    built, _fetched, _clock = make()
    assert built.book(entry(1342)) == Outcome("skipped", "no chapters of the book proper",
                                              code="no_content")


def test_a_second_run_downloads_nothing_after_any_skip_or_failure_until_rechecked() -> None:
    """ADR 0062: "A run with nothing new to build downloads nothing." Every way a book can go
    unbuilt is remembered (or seen in its kept set) without a download the next time."""
    repository = Memory()
    # 1342 is built and kept; 11 is the same file under another number.
    files = {11: book(), 84: ClassicTooLarge("big"), 98: ClassicUnavailable("away"),
             161: b"not an epub", 2701: ValueError("a bug, with PREBUILDCANARY in it"),
             74: book("Failing Lamp Book"), 76: book("Held Lamp Book")}
    built, fetched, _clock = make(files, repository=repository)
    order = [entry(n) for n in (1342, 11, 84, 98, 161, 2701)]
    lines = []
    summary = run(built, order, out=lines.append)
    assert summary.counts == {"built": 1, "skipped": 3, "failed": 2}
    assert "1/6" in lines[0] and "6/6 gutenberg:2701: failed (internal (ValueError))" in lines[5]
    assert all(CANARY not in line and "a bug" not in line for line in lines)
    assert {tag: reason for tag, (reason, _age) in repository.skips.items()} == {
        "gutenberg:11": "other_number", "gutenberg:84": "too_large",
        "gutenberg:98": "unavailable", "gutenberg:161": "unreadable",
        "gutenberg:2701": "internal"}
    # A kept set that failed on a window, and one held by another run: seen without a download.
    failing, _f, _c = make(files, repository=repository, embedder=StandIn(fail_after=2))
    assert run(failing, [entry(74)], out=lambda line: None).counts == {"failed": 1}
    blob = files[76]
    book_id, _result, chapters = prebuild._segment(blob)
    held, _made = repository.passage_set_for_file(
        *epub_fingerprints(blob, chapters, book_id), windows=prebuild.PASSAGE_INDEX_VERSION,
        model=ARCTIC.identity, dimensions=ARCTIC.dimensions, create=True)
    repository.keep_passage_set(held, "gutenberg:76")
    repository.hold_passage_set(held, uuid.uuid4())   # another run is building it
    every = order + [entry(74), entry(76)]
    again, fetched_again, _clock = make(files, repository=repository)
    summary = run(again, every, out=lambda line: None)
    assert fetched_again == [] and again.embedder.windows == 0
    assert summary.counts == {"there": 1, "skipped": 7}
    assert summary.exit_code() == 0
    # --recheck downloads each again; the internal failure is fixed and is forgotten once built.
    files[2701] = book("Fixed Lamp Book")
    rechecked, fetched_again, _clock = make(files, repository=repository, recheck=True)
    run(rechecked, order, out=lambda line: None)
    assert fetched_again == [1342, 11, 84, 98, 161, 2701]
    assert "gutenberg:2701" not in repository.skips


def test_an_unexpected_failure_fails_that_book_only_and_the_run_goes_on() -> None:
    built, fetched, _clock = make({11: KeyError("x"), 84: book("C")})
    lines = []
    summary = run(built, [entry(11), entry(84)], out=lines.append)
    assert summary.counts == {"failed": 1, "built": 1} and fetched == [11, 84]
    assert lines[0].startswith("1/2 gutenberg:11: failed (internal (KeyError)) in ")
    assert summary.exit_code() == 1


class DatabaseDown(Memory):
    """The database stops answering after ``after`` books; ``error`` is what psycopg raises."""

    def __init__(self, after, error):
        super().__init__()
        self.after, self.error, self.asked = after, error, 0

    def kept_passage_sets(self, tag, **kwargs):
        self.asked += 1
        if self.asked > self.after:
            raise self.error
        return super().kept_passage_sets(tag, **kwargs)


def test_a_database_that_cannot_be_reached_ends_the_run_and_a_timeout_fails_one_book() -> None:
    down = DatabaseDown(1, psycopg.OperationalError("connection refused"))
    built, fetched, _clock = make({11: book("B")}, repository=down)
    lines = []
    summary = run(built, [entry(1342), entry(11), entry(84)], out=lines.append)
    assert summary.counts == {"built": 1} and fetched == [1342]
    assert summary.stopped == "the database could not be reached (OperationalError)"
    assert lines[1] == "2/3 gutenberg:11: not finished; the database could not be reached"
    assert summary.exit_code() == 1 and "built 1" in lines[-1]
    # A lock timeout is an operational error too, but the database is there: that book fails.
    busy = DatabaseDown(0, psycopg.errors.LockNotAvailable("lock timeout"))
    built, _fetched, _clock = make(repository=busy)
    summary = run(built, [entry(1342), entry(11)], out=lambda line: None)
    assert summary.counts == {"failed": 2} and not summary.stopped
    assert summary.reasons == {("failed", "internal (LockNotAvailable)"): 2}


def test_the_exit_code_says_stopped_failed_or_done() -> None:
    assert run(make()[0], [entry(1342)], out=lambda line: None).exit_code() == 0
    assert run(make({1342: ClassicUnavailable("away")})[0], [entry(1342)],
               out=lambda line: None).exit_code() == 1
    stopped = run(make(embedder=StandIn(stop_after=1))[0], [entry(1342)],
                  out=lambda line: None)
    assert stopped.exit_code() == 143


def test_two_complete_kept_sets_of_one_book_are_settled_without_a_download() -> None:
    """A run stopped between marking a new file's set ready and unmarking the old one leaves
    two complete kept sets; the next run keeps the newer, hands the older to the purge, and
    downloads nothing."""
    repository = Memory()
    first, _fetched, _clock = make(repository=repository)
    run(first, [entry(1342)], out=lambda line: None)
    second, _fetched, _clock = make({1342: book("Regenerated")}, repository=repository,
                                    recheck=True)
    second.repository.settle_kept_passage_sets = lambda index_set, tag: None   # interrupted
    run(second, [entry(1342)], out=lambda line: None)
    del second.repository.settle_kept_passage_sets
    old, new = sorted(repository.sets.values(), key=lambda row: row["kept_since"])
    assert old["kept_for"] == new["kept_for"] == "gutenberg:1342"
    after, fetched, _clock = make(repository=repository)
    assert run(after, [entry(1342)], out=lambda line: None).counts == {"there": 1}
    assert fetched == [] and old["kept_for"] is None and new["kept_for"] == "gutenberg:1342"


def test_status_and_unkeep_work_with_the_index_off_and_a_second_run_is_refused(
        monkeypatch, capsys) -> None:
    repository = Memory()
    repository.kept_passage_summary = lambda: []
    repository.prebuild_skips = lambda: []
    repository.unkeep_passage_sets = lambda tag=None: 3
    off = SimpleNamespace(deployment_mode="hosted", hosted_passage_index=False,
                          classics_enabled=True, passage_model="Snowflake/snowflake-arctic-embed-m-v2.0",
                          classics_min_years_since_death=0)
    import app.config
    monkeypatch.setattr(app.config, "Settings", lambda: off)
    monkeypatch.setattr(prebuild, "_repository", lambda parser: repository)
    assert prebuild.main(["status", "--limit", "3"]) == 0
    assert capsys.readouterr().out.startswith("kept sets 0; not built 0; of the first 3 ")
    assert prebuild.main(["unkeep", "--all"]) == 0
    assert capsys.readouterr().out == "kept sets unmarked: 3\n"
    with pytest.raises(SystemExit) as stopped:
        prebuild.main(["run"])
    assert stopped.value.code == 2 and "HOSTED_PASSAGE_INDEX is off" in capsys.readouterr().err
    # With the index on, a second run while one holds the lock does nothing, not even load
    # the model.
    off.hosted_passage_index = True
    import app.passage_embedder
    monkeypatch.setattr(app.passage_embedder, "embedder_for",
                        lambda *args: pytest.fail("the model was loaded"))
    with repository.prebuild_lock() as mine:
        assert mine
        assert prebuild.main(["run", "--limit", "1"]) == 1
    assert "another run of this command is under way" in capsys.readouterr().err
