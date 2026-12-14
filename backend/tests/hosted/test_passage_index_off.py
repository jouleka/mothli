"""With the passage index's switches off (their default), a reply is found exactly as before
(ADR 0060 section 12): nothing of the index's model, build or search is imported by the app, the
worker or any module a reply's retrieval runs through, and no index job is asked for.

The break it catches: a reply path that loads the model (hundreds of megabytes) or calls the
door on a server that never turned the index on; or an index job queued without the switch.
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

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
         "app.hosted.companion.passage_search", "onnxruntime", "sentencepiece", "onnx")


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
