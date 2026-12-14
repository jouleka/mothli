"""The passage index in the hosted reply inside a book (ADR 0060 step 5), on real PostgreSQL with
pgvector: the real door, the real build job, the real route; a stand-in model and stand-in
writer and checker, so nothing is downloaded, run or paid.

The book's later text holds a canary: a sentence that is the closest possible match for the
question by the stand-in model's meaning, in a chapter not yet read and in the unread part of the
chapter being read. Proven here:

- no unread text reaches the writer or the checker with ``HOSTED_PASSAGE_SEARCH`` on, while the
  index is used and adds a read window that the word search alone would not find;
- rows forged as if the door had returned them (the unread part of the chapter being read, a
  window across the reader's place, a chapter not read, another reader's copy of the same file,
  offsets out of range) are dropped by ``read_window`` and counted;
- with the switch off, retrieval is given exactly today's arguments, and nothing of the index is
  imported; with it on and no index yet, a failed set, a model or a database that raises, or a
  lookup slower than its ceiling, the writer and the checker are given exactly what they are
  given with the switch off;
- the reply's record says how the lookup went, with numbers only; the question model is loaded
  at start only with the switch on.
"""

from __future__ import annotations

import json
import sys
import time

import psycopg
import pytest

from app import stream_conversation
from app.ask import retrieve_ask_sources
from app.hosted.companion import passage_search
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.tenant.models import OwnerId
from app.read_map import read_snapshot
from app.retrieval_passages import normalize_source, passage_windows, recent_reading
from tests.api._epub import epub_ncx
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    Reader,
    StandIns,
    restore_caps,
)
from tests.hosted.test_passage_index_jobs_postgres import INDEX, StandIn, app_for, drain, worker
from tests.hosted.test_passage_index_off import NEVER

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.readers
worker_dsn = jobs_gate.worker_dsn
upload = read_map_gate.upload
line = read_map_gate.line
page = read_map_gate.page

SEARCH = {**INDEX, "hosted_passage_search": True}
QUESTION = "Where was the brass astrolabe hidden?"
# Read: chapter 1, and chapter 2 up to the end of line READ_TO. The canaries are not read.
READ_TO = 70
FOUND = "Mara polished the old navigation instrument in the tower."      # chapter 1, read
CANARY_HERE = "Corvus buried the brass astrolabe under the old mill."     # chapter 2, line 100
CANARY_LATER = "The brass astrolabe lay hidden beneath the chapel floor."  # chapter 3
UNREAD_MARKS = ("under the old mill", "beneath the chapel floor")
# What the search alone imports (the build's queue module is the index switch's).
SEARCH_ONLY = tuple(name for name in NEVER if name != "app.hosted.companion.passage_index")
TODAY_ARGUMENTS = {"bookmark", "chapters", "read_chapter", "semantic_hits", "atoms",
                   "candidate_pool", "prefer_recent", "known_names", "lead_names"}


def canary_book() -> bytes:
    """Three chapters of 120 numbered lines (three windows each), with the sentences above."""
    def text(chapter):
        lines = [line(chapter, n) for n in range(1, 121)]
        extra = {1: (20, FOUND), 2: (100, CANARY_HERE), 3: (10, CANARY_LATER)}[chapter]
        lines.insert(extra[0], extra[1])
        return " ".join(lines)
    return epub_ncx([(f"c{n}.xhtml", f"Part {n}", f"Part {n}", text(n)) for n in (1, 2, 3)],
                    title="The Astrolabe Book", author="Ada Writer")


class Meanings(StandIn):
    """The stand-in model with a question side: every window mentioning the astrolabe means
    exactly what the question means (the best match there can be), the navigation instrument
    nearly so, and every other window something unrelated (a hash). ``fail`` raises on the
    question; ``pause`` seconds pass before it answers."""

    def __init__(self, fail=False, pause=0.0):
        super().__init__()
        self.question_fails, self.pause, self.questions = fail, pause, 0
        self.target = self._unit([1.0] + [0.0] * (self.dimensions - 1))
        self.near = self._unit([0.95, 0.3] + [0.0] * (self.dimensions - 2))

    @staticmethod
    def _unit(vector):
        norm = sum(v * v for v in vector) ** 0.5
        return tuple(v / norm for v in vector)

    def embed_passage(self, title, passage):
        if "astrolabe" in passage:
            self.windows += 1
            return self.target
        if "navigation instrument" in passage:
            self.windows += 1
            return self.near
        return super().embed_passage(title, passage)

    def embed_question(self, question):
        self.questions += 1
        if self.pause:
            time.sleep(self.pause)
        if self.question_fails:
            raise RuntimeError("the model could not run")
        return self.target


@pytest.fixture()
def search_app(tenant_dsn, readers, tmp_path, monkeypatch):
    # The start's model load is a stand-in here (the model folder does not exist).
    monkeypatch.setattr(passage_search, "warm_up", lambda settings: None)
    client, tokens, app = app_for(tenant_dsn, readers, tmp_path, **SEARCH)
    with client:
        app.state.passage_embedder = Meanings()
        yield client, tokens, app


@pytest.fixture()
def spy(monkeypatch):
    calls = []

    def recorded(query, **kwargs):
        calls.append({"query": query, **kwargs})
        return retrieve_ask_sources(query, **kwargs)

    monkeypatch.setattr(stream_conversation, "retrieve_ask_sources", recorded)
    return calls


def opened(search_app, readers, label="a") -> tuple[Reader, str]:
    client, tokens, _app = search_app
    who = Reader(client, tokens, label, readers[label])
    book = upload(client, tokens, label, canary_book())
    who.mark(book, [1])
    who.read(book, 2, 1, READ_TO)
    return who, book


def build(search_app, worker_dsn) -> None:
    """Run the real build job (the worker's passage_index runs) with the stand-in model."""
    drain(worker(search_app[2], worker_dsn, Meanings()))


def built(database) -> list[int]:
    with psycopg.connect(database) as conn:
        return [row[0] for row in conn.execute("SELECT atom FROM passage_chapters ORDER BY atom")]


def ask(who: Reader, book: str, models: StandIns) -> list[dict]:
    """One reply to the question, then the conversation cleared, so the next reply is asked
    afresh with nothing earlier said (an earlier turn would change the next prompt)."""
    events = who.ask(book, QUESTION)
    assert who.call("DELETE", f"/api/books/{book}/conversation").status_code == 204
    return events


def records(caplog) -> list[dict]:
    return [json.loads(r.getMessage()) for r in caplog.records
            if r.getMessage().startswith('{"event": "conversation-stream"')]


def source_chapters(app, owner, book):
    catalog = HostedCompanionCatalog(app.state.companion_dsn, OwnerId(owner))
    source = HostedBookSource(app.state.object_storage, catalog, app.state.companion_sources)
    _manifest, chapters = source.verified_source(book, catalog.get_book(book))
    return {chapter["ordinal"]: normalize_source(chapter["text"]) for chapter in chapters}, \
        (catalog, source)


def unread_text() -> list[str]:
    """Every line the reader has not read, and the two canaries."""
    return ([line(2, n) for n in range(READ_TO + 1, 121)] + [line(3, n) for n in range(1, 121)]
            + list(UNREAD_MARKS))


def plain(call) -> dict:
    return {key: ([value(ch["chapter_key"]) for ch in call["chapters"]]
                  if key == "read_chapter" else value) for key, value in call.items()}


# ---- the core safety test ------------------------------------------------------------------------

def test_no_unread_text_reaches_a_model_while_the_index_finds_a_read_window(
        search_app, readers, database, worker_dsn, spy, monkeypatch, caplog) -> None:
    a, book = opened(search_app, readers)
    build(search_app, worker_dsn)
    assert built(database) == [1, 2, 3]            # the canaries' windows are in the index
    caplog.set_level("INFO", logger="mothli.conversation")
    models = StandIns(search_app[2].state.platform_client, monkeypatch, reply=line(1, 2))
    events = ask(a, book, models)
    everything = models.everything()
    assert models.writes == 1 and models.checked
    assert [text for text in unread_text() if text in everything] == []
    # The index was used: the read window it found, which shares no word with the question,
    # leads (the door's closest), the recent-reading windows of chapter 2 come straight after
    # the index's first three, and it reaches the writer and the checker.
    [call] = spy
    hits = call["semantic_hits"]
    assert FOUND in hits[0][1] and call["semantic_limit"] == 10
    [record] = records(caplog)
    lead = min(3, record["passage_index"]["added"])
    recent = [hit for hit in hits if hit[2] == 2]
    assert recent and hits[lead:lead + len(recent)] == recent
    assert FOUND in models.prompts[-1] and FOUND in json.dumps(models.checked[0]["passages"])
    assert record["passage_index"]["outcome"] == "used" and record["passage_index"]["added"] >= 1
    assert record["passage_index"]["dropped"] == 0
    assert "astrolabe" not in json.dumps(record["passage_index"])
    # The lookup's time is in the server's record and in nothing the reader is sent: it would
    # tell them whether another reader of the same file has had its index built.
    assert record["stages_ms"]["passage_index"] >= 0
    assert all("passage_index" not in json.dumps(event) for event in events)


def test_forged_door_rows_are_dropped_by_read_window(search_app, readers, database, worker_dsn,
                                                     spy, monkeypatch, caplog) -> None:
    """As if the door had answered with rows it never gives: each is dropped before any text
    of it is cut, counted, and nothing unread reaches a model. One true row is kept."""
    a, book = opened(search_app, readers)
    b = Reader(search_app[0], search_app[1], "b", readers["b"])
    book_b = upload(search_app[0], search_app[1], "b", canary_book())    # the same file
    b.mark(book_b, [1, 2, 3])
    build(search_app, worker_dsn)
    texts, _adapters = source_chapters(search_app[2], readers["a"], book)
    windows = {atom: [(s, e) for s, e, _ in passage_windows(texts[atom])] for atom in texts}
    read_to = texts[2].index(line(2, READ_TO)) + len(line(2, READ_TO))
    true = (book, 1, *windows[1][0])
    forged = ([(book, 2, s, e) for s, e in windows[2] if e > read_to]          # partly or unread
              + [(book, 3, s, e) for s, e in windows[3]]                       # a chapter not read
              + [(book_b, 1, *windows[1][0]), (book_b, 3, *windows[3][0])]     # B's copy
              + [(book, 2, read_to - 10, read_to + 10), (book, 2, 0, read_to + 1),
                 (book, 1, -1, 50), (book, 1, 50, 40), (book, 1, 0, 10**6),
                 (book, 9, 0, 100), (book, 1, "0", "100")])
    monkeypatch.setattr(passage_search, "passage_hits",
                        lambda *args, **kwargs: forged + [true])
    caplog.set_level("INFO", logger="mothli.conversation")
    models = StandIns(search_app[2].state.platform_client, monkeypatch, reply=line(1, 2))
    ask(a, book, models)
    assert [text for text in unread_text() if text in models.everything()] == []
    [record] = records(caplog)
    assert record["passage_index"] == {"outcome": "used", "returned": len(forged) + 1,
                                       "added": 1, "dropped": len(forged), "same": 0}
    [call] = spy
    assert call["semantic_hits"][0] == (1.0, texts[1][true[2]:true[3]], 1,
                                        call["semantic_hits"][0][3])
    assert all(hit[2] == 2 for hit in call["semantic_hits"][1:])     # then the recent ones


# ---- off, and every way the index can fail ------------------------------------------------------

def test_with_the_switch_off_retrieval_is_given_exactly_todays_arguments(
        search_app, readers, database, worker_dsn, spy, monkeypatch, caplog) -> None:
    """Today's arguments, worked out here on their own from the reader's read snapshot: the four
    recent-reading windows as the meaning hits, and no other argument. Nothing of the index is
    imported for the search: the lookup's modules and the model's libraries are made unimportable
    for this reply (the build's queue is still asked for: ``HOSTED_PASSAGE_INDEX`` stays on)."""
    a, book = opened(search_app, readers)
    build(search_app, worker_dsn)
    app = search_app[2]
    app.state.settings = app.state.settings.model_copy(update={"hosted_passage_search": False})
    for name in SEARCH_ONLY:
        monkeypatch.setitem(sys.modules, name, None)
    caplog.set_level("INFO", logger="mothli.conversation")
    models = StandIns(app.state.platform_client, monkeypatch, reply=line(1, 2))
    events = ask(a, book, models)
    [call] = spy
    assert set(call) - {"query"} == TODAY_ARGUMENTS
    _texts, (catalog, source) = source_chapters(app, readers["a"], book)
    _point, chapters, *_rest = read_snapshot(book, catalog, app.state.settings, source)
    latest, recent = recent_reading(chapters)
    assert call["semantic_hits"] == [(1.0, text, latest["ordinal"], latest["key"])
                                     for _s, _e, text in list(passage_windows(recent))[-4:][::-1]]
    assert FOUND not in models.everything()
    [record] = records(caplog)
    assert "passage_index" not in record and "passage_index" not in record["stages_ms"]
    assert "passage_index" not in events[-1]["answer"]["timing"]["stages_ms"]


def _no_index(app, database, monkeypatch):
    pass


def _failed_set(app, database, monkeypatch):
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET failed_at=now()")


def _model_raises(app, database, monkeypatch):
    app.state.passage_embedder = Meanings(fail=True)


def _database_raises(app, database, monkeypatch):
    def refused(*args, **kwargs):
        raise psycopg.OperationalError("the database went away")
    monkeypatch.setattr(passage_search.PassageIndexDoor, "nearest", refused)


def _too_slow(app, database, monkeypatch):
    app.state.passage_embedder = Meanings(pause=1.0)


@pytest.mark.parametrize("breaks,outcome,build_first", [
    (_no_index, "missing", False), (_failed_set, "missing", True),
    (_model_raises, "failed", True), (_database_raises, "failed", True),
    (_too_slow, "timeout", True),
])
def test_every_failure_gives_the_writer_and_the_checker_exactly_todays_passages(
        search_app, readers, database, worker_dsn, spy, monkeypatch, caplog, breaks, outcome,
        build_first) -> None:
    a, book = opened(search_app, readers)
    if build_first:
        build(search_app, worker_dsn)
    app = search_app[2]
    on = app.state.settings
    caplog.set_level("INFO", logger="mothli.conversation")
    app.state.settings = on.model_copy(update={"hosted_passage_search": False})
    today = StandIns(app.state.platform_client, monkeypatch, reply=line(1, 2))
    ask(a, book, today)
    app.state.settings = on
    breaks(app, database, monkeypatch)
    models = StandIns(app.state.platform_client, monkeypatch, reply=line(1, 2))
    started = time.perf_counter()
    ask(a, book, models)
    took = time.perf_counter() - started
    assert plain(spy[0]) == plain(spy[1])
    assert models.prompts == today.prompts and models.systems == today.systems
    assert [state["passages"] for state in models.checked] == [
        state["passages"] for state in today.checked]
    first, second = records(caplog)
    assert "passage_index" not in first and second["passage_index"] == {"outcome": outcome}
    if outcome == "timeout":
        assert second["stages_ms"]["passage_index"] < 900 and took < 5


def test_an_index_with_no_window_read_in_full_gives_todays_passages(
        search_app, readers, database, worker_dsn, spy, monkeypatch, caplog) -> None:
    a, book = opened(search_app, readers)
    build(search_app, worker_dsn)
    with psycopg.connect(database) as conn:   # what is read now ends inside the first window
        conn.execute("DELETE FROM read_ranges WHERE atom=1")
        conn.execute("UPDATE read_ranges SET end_offset=40 WHERE atom=2")
    app = search_app[2]
    on = app.state.settings
    caplog.set_level("INFO", logger="mothli.conversation")
    app.state.settings = on.model_copy(update={"hosted_passage_search": False})
    today = StandIns(app.state.platform_client, monkeypatch, reply="Hello.")
    ask(a, book, today)
    app.state.settings = on
    models = StandIns(app.state.platform_client, monkeypatch, reply="Hello.")
    ask(a, book, models)
    assert plain(spy[0]) == plain(spy[1]) and models.prompts == today.prompts
    assert records(caplog)[1]["passage_index"] == {"outcome": "used", "returned": 0, "added": 0,
                                                   "dropped": 0, "same": 0}


# ---- the question model at start ---------------------------------------------------------------

def test_the_question_model_is_loaded_at_start_only_with_the_switch_on(
        tenant_dsn, readers, tmp_path, monkeypatch) -> None:
    loaded = []
    monkeypatch.setattr(passage_search, "warm_up", lambda settings: loaded.append(settings))
    client, _tokens, _app = app_for(tenant_dsn, readers, tmp_path / "on", **SEARCH)
    with client:
        assert [s.hosted_passage_search for s in loaded] == [True]
    for name in NEVER:
        monkeypatch.setitem(sys.modules, name, None)
    client, _tokens, _app = app_for(tenant_dsn, readers, tmp_path / "off", **INDEX)
    with client:
        assert len(loaded) == 1
