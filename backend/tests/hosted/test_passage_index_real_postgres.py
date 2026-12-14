"""The passage index end to end with the real model, on real PostgreSQL (ADR 0060 step 2): one
bench book's file built by the real job, then, for the bench's questions on that book at their
reading positions, the reply's lookup (``reply_passages``, the door, ``reply_sources``) compared
with ``scripts/passage_eval.py``'s in-memory run over the same chapters.

Opt-in: needs ``TEST_POSTGRES_DSN``, ``PASSAGE_MODEL_TEST_DIR`` (a folder prepared by
``scripts/passage_model_files.py``) and ``PASSAGE_BENCH_DIR`` (the bench's data folder, with
``questions/frankenstein.jsonl``); skipped otherwise. The book is the public-domain fixture
``frontend/golden/reader-host/fixtures/frankenstein.epub``. Set ``PASSAGE_E2E_OUT`` to a file to
keep the timings. Takes a few minutes: every window is embedded twice (by the job, and in memory).
"""

from __future__ import annotations

import importlib.util
import json
import os
import statistics
import sys
import time
from pathlib import Path

import pytest

from app.hosted.companion.passage_search import reply_passages
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.tenant.models import OwnerId
from app.passage_embedder import embedder_for
from app.read_map import read_snapshot
from app.retrieval_passages import normalize_source
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    Reader,
    StandIns,
    restore_caps,
)
from tests.hosted.test_passage_index_jobs_postgres import INDEX, app_for, drain, rows, worker

MODELS = os.environ.get("PASSAGE_MODEL_TEST_DIR", "")
BENCH = os.environ.get("PASSAGE_BENCH_DIR", "")
EPUB = (Path(__file__).parents[3] / "frontend" / "golden" / "reader-host" / "fixtures"
        / "frankenstein.epub")

RUNTIME = all(importlib.util.find_spec(name) for name in ("onnxruntime", "sentencepiece", "numpy"))

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not (MODELS and BENCH),
                                 reason="PASSAGE_MODEL_TEST_DIR and PASSAGE_BENCH_DIR are not set"),
              pytest.mark.skipif(not RUNTIME, reason="needs the passage-index extra")]

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.readers
worker_dsn = jobs_gate.worker_dsn
upload = read_map_gate.upload


@pytest.fixture()
def evaluation():
    sys.path.insert(0, str(Path(__file__).parents[2]))
    from scripts import passage_eval
    return passage_eval


def chapter_map(bench_book, product: dict[int, str]) -> dict[int, int]:
    """The bench's chapter numbers (renumbered after dropping front matter) to the file's own,
    matched by their text."""
    mapped = {}
    for chapter in bench_book["chapters"]:
        same = [ordinal for ordinal, text in product.items() if text == chapter["norm"]]
        assert len(same) == 1, f"bench chapter {chapter['ordinal']} is not one of the file's"
        mapped[chapter["ordinal"]] = same[0]
    return mapped


def test_the_real_index_on_postgres_gives_the_in_memory_runs_passages(
        tenant_dsn, readers, worker_dsn, database, tmp_path, monkeypatch, evaluation,
        caplog) -> None:
    settings = {**INDEX, "hosted_passage_search": True, "passage_model_dir": MODELS,
                "passage_question_threads": 2}
    client, tokens, app = app_for(tenant_dsn, readers, tmp_path, **settings)
    with client:
        a = Reader(client, tokens, "a", readers["a"])
        book_id = upload(client, tokens, "a", EPUB.read_bytes())
        catalog = HostedCompanionCatalog(app.state.companion_dsn, OwnerId(readers["a"]))
        source = HostedBookSource(app.state.object_storage, catalog, app.state.companion_sources)
        _manifest, chapters = source.verified_source(book_id, catalog.get_book(book_id))
        product = {chapter["ordinal"]: normalize_source(chapter["text"]) for chapter in chapters}
        books, questions = evaluation.load(Path(BENCH), {"frankenstein"})
        mapped = chapter_map(books["frankenstein"], product)
        asked = [q for q in questions if q["cat"] != "unread"]
        assert len(asked) >= 20
        furthest = mapped[max(q["read"] for q in asked)]

        # The real job, the real model: everything up to the furthest question (and two more).
        a.mark(book_id, list(range(1, furthest + 1)))
        index_model = embedder_for(app.state.settings, "index")
        started = time.perf_counter()
        runs = drain(worker(app, worker_dsn, index_model), most=500)
        build_seconds = time.perf_counter() - started
        built = rows(database, "SELECT count(*) AS chapters, sum(length) AS characters"
                               " FROM passage_chapters")[0]
        windows = rows(database, "SELECT count(*) AS n FROM passages")[0]["n"]

        # The in-memory run over the same chapters, as the file's own: titles, numbers, text.
        local = {"book": f"product-{book_id}", "chapters": [
            {"ordinal": ch["ordinal"], "key": ch["key"], "title": ch["title"],
             "norm": product[ch["ordinal"]]}
            for ch in chapters if ch["ordinal"] <= furthest + 2]}
        memory = evaluation.Index(local, index_model, None)
        assert len(memory.rows) == windows
        question_model = embedder_for(app.state.settings, "question")
        lookup = reply_passages(app.state.companion_dsn, OwnerId(readers["a"]), book_id,
                                settings=app.state.settings)

        compared, same_rows, same_passages, unread, timings, reply_ms = 0, 0, 0, 0, [], []
        marked = furthest
        caplog.set_level("INFO", logger="mothli.conversation")
        StandIns(app.state.platform_client, monkeypatch, reply="Yes.")
        for q in sorted(asked, key=lambda q: -q["read"]):
            read = mapped[q["read"]]
            if read < marked:
                a.mark(book_id, list(range(read + 1, marked + 1)), read=False)
                marked = read
            _point, snap, _state, manifest, _book, held = read_snapshot(
                book_id, catalog, app.state.settings, source)
            reach = max(ch["ordinal"] for ch in snap)
            started = time.perf_counter()
            real = [(str(b), atom, s, e) for b, atom, s, e in lookup(q["query"]) or []]
            timings.append((time.perf_counter() - started) * 1000)
            in_memory = [(book_id, atom, s, e) for _b, atom, s, e in
                         memory.door(question_model.embed_question(q["query"]), held)]
            compared += 1
            same_rows += real == in_memory
            found, report = evaluation.search(q, snap, held, manifest, reach, rows=real,
                                              book_id=book_id)
            expected, _report = evaluation.search(q, snap, held, manifest, reach,
                                                  rows=in_memory, book_id=book_id)
            same_passages += [(p["ordinal"], p["source_offset"], p["text"]) for p in found] == [
                (p["ordinal"], p["source_offset"], p["text"]) for p in expected]
            assert report["outcome"] in {"used", "skipped"}
            if report["outcome"] == "used":
                assert report["dropped"] == 0 and report["added"] >= 1
            unread += sum(evaluation.unread_characters(p, local, held) for p in found)
            # The same lookup through the streamed reply, for its own timing (the server's log
            # record has it; the reader's payload never does).
            events = a.ask(book_id, q["q"])
            assert a.call("DELETE", f"/api/books/{book_id}/conversation").status_code == 204
            assert "passage_index" not in events[-1]["answer"]["timing"]["stages_ms"]
        logged = [json.loads(r.getMessage()) for r in caplog.records
                  if r.getMessage().startswith('{"event": "conversation-stream"')]
        outcomes = [record.get("passage_index", {}).get("outcome") for record in logged]
        reply_ms = [record["stages_ms"]["passage_index"] for record in logged
                    if "passage_index" in record["stages_ms"]]

    def spread(values):
        values = sorted(values)
        return {"median": round(statistics.median(values), 1),
                "p95": round(values[min(len(values) - 1, int(0.95 * len(values)))], 1),
                "n": len(values)}

    result = {"build_seconds": round(build_seconds, 1), "runs": runs,
              "chapters": built["chapters"], "windows": windows,
              "questions": compared, "same_rows": same_rows, "same_passages": same_passages,
              "unread_characters": unread, "lookup_ms": spread(timings),
              "reply_lookup_ms": spread(reply_ms) if reply_ms else None,
              "reply_outcomes": {o: outcomes.count(o) for o in set(outcomes)}}
    print(json.dumps(result))
    if os.environ.get("PASSAGE_E2E_OUT"):
        Path(os.environ["PASSAGE_E2E_OUT"]).write_text(json.dumps(result, indent=1) + "\n")
    assert compared >= 20 and unread == 0
    assert same_passages == compared, result
    assert same_rows == compared, result
