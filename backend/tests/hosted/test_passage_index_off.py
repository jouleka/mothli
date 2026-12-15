"""The passage index's switches off (their default; ADR 0060 section 12). What is asserted here:
the switches default to off; importing the app, the worker and every module a reply's retrieval
runs through imports nothing of the index's model, build or search (nor the model libraries); a
finished chapter asks for no index job with ``HOSTED_PASSAGE_INDEX`` off; and with
``HOSTED_PASSAGE_SEARCH`` off the route hands a reply no lookup, without importing the index.
That a reply is then the same as before is shown elsewhere (``test_passage_reply.py``, the
Postgres reply tests).

The break it catches: a reply path that loads the model (hundreds of megabytes) or would call
the door on a server that never turned the index on; or an index job queued without the switch.
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.hosted.companion import routes
from app.hosted.tenant.models import OwnerId

BACKEND = Path(__file__).parents[2]

# Every module a reply's retrieval runs through (each uses ``semantic_hits``), the app, the
# companion's routes and the worker with its job dispatcher.
REPLY_PATH = ("app.main", "app.ask", "app.stream_conversation", "app.page_conversation",
              "app.home_conversation", "app.recap_grounding", "app.api.views",
              "app.hosted.companion.routes", "app.hosted.companion.jobs", "app.hosted.worker")
NEVER = ("app.passage_embedder", "app.hosted.companion.passage_index",
         "app.hosted.companion.passage_search", "app.hosted.companion.passage_prebuild",
         "onnxruntime", "sentencepiece", "onnx")


def test_nothing_of_the_index_is_imported_on_the_reply_path() -> None:
    code = (
        "import importlib, json, sys\n"
        f"for name in {REPLY_PATH!r}:\n"
        "    importlib.import_module(name)\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    loaded = json.loads(subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, check=True, capture_output=True,
        text=True).stdout)
    assert [name for name in loaded
            if name in NEVER or name.split(".")[0] in {"onnxruntime", "sentencepiece", "onnx"}
            ] == []


class _Queue:
    asked: list = []

    def __init__(self, dsn, owner):
        self.dsn, self.owner = dsn, owner

    def ensure(self, book):
        type(self).asked.append(book)
        return True


def test_a_finished_chapter_asks_for_no_index_with_the_switch_off(monkeypatch) -> None:
    import app.hosted.companion.passage_index as passage_index

    asked: list = []
    monkeypatch.setattr(passage_index.PassageIndexQueue, "ensure",
                        lambda self, book, **kwargs: asked.append(book) or True)
    monkeypatch.setattr(routes, "StoryMemoryQueue", _Queue)
    defaults = Settings(_env_file=None)
    assert (defaults.hosted_passage_index, defaults.hosted_passage_search,
            defaults.hosted_passage_shelf) == (False, False, False)
    for index in (False, True):
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(hosted_story_memory=True, hosted_passage_index=index),
            companion_dsn="postgresql://unused.invalid/x")))
        routes._story_memory(request, OwnerId(uuid.uuid4()), f"book-{index}")
    assert asked == ["book-True"]


def test_a_reply_with_the_search_switch_off_asks_nothing_of_the_index(monkeypatch) -> None:
    """The reply's own step: with ``HOSTED_PASSAGE_SEARCH`` off (its default) the route hands
    the reply no lookup, and does so without importing anything of the index: each module of it
    is made unimportable here, so an import would fail this test."""
    for name in NEVER:
        monkeypatch.setitem(sys.modules, name, None)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        settings=Settings(_env_file=None), companion_dsn="postgresql://unused.invalid/x")))
    assert routes._passages(request, OwnerId(uuid.uuid4()), "book") is None
    on = SimpleNamespace(hosted_passage_search=True)
    request.app.state.settings = on
    with pytest.raises(ImportError):              # proves the guard above is what kept it out
        routes._passages(request, OwnerId(uuid.uuid4()), "book")
