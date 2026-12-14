"""The passage index's model (ADR 0060 section 8), with stand-ins for the runtime and the words.

No network and no model files: the session and the SentencePiece words are stand-ins, so what is
tested is everything this code decides (ids, prefixes, pooling, kept numbers, file checks, loading
once). The real model is tested by ``test_passage_model_real.py`` when its files are given.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app import passage_embedder as module
from app.passage_embedder import (
    PassageEmbedder,
    PassageModelError,
    check_model_files,
    embedder_for,
)
from app.passage_models import (
    DEFAULT_MODEL,
    MANIFEST_FILE,
    MODELS,
    WEIGHTS_DATA_FILE,
    WEIGHTS_FILE,
    WORDS_FILE,
    passage_model,
)
from app.retrieval_passages import embedding_text

try:
    import numpy as np
except ImportError:         # the passage-index extra is not installed: its tests are skipped
    np = None
needs_runtime = pytest.mark.skipif(np is None, reason="needs the passage-index extra (numpy)")

ARCTIC = MODELS["Snowflake/snowflake-arctic-embed-m-v2.0"]
E5 = MODELS["intfloat/multilingual-e5-small"]


class _Words:
    """SentencePiece's interface: one piece per character, ``?`` unknown (SentencePiece's 0)."""

    def unk_id(self) -> int:
        return 0

    def encode(self, text: str) -> list[int]:
        return [0 if ch == "?" else 10 + (ord(ch) % 50) for ch in text]


@dataclasses.dataclass
class _Port:
    name: str


class _Session:
    """ONNX Runtime's interface. Records the feeds; answers numbers that depend on the ids."""

    def __init__(self, model, *, inputs=("input_ids", "attention_mask"), output=None, size=None):
        self.model = model
        self._inputs = inputs
        self._output = output or model.output
        self._size = size or model.native_dimensions
        self.feeds: list[dict] = []

    def get_inputs(self):
        return [_Port(name) for name in self._inputs]

    def get_outputs(self):
        return [_Port(self._output)]

    def run(self, names, feeds):
        assert names == [self.model.output]
        self.feeds.append(feeds)
        ids = feeds["input_ids"][0].astype(np.float32)
        words = np.stack([np.cos(ids[i] * np.arange(1, self._size + 1) / 7.0) + i
                          for i in range(len(ids))])
        if self.model.pooling == "pooled":
            return [words[:1].sum(axis=0, keepdims=True) * 3.0]
        return [words[None, ...]]


def test_the_registry_pins_each_model_to_its_publishers_files() -> None:
    """The break it catches: a model fetched from somewhere other than its publisher's
    repository, a file without a size or SHA-256 to check, or a setting that names no entry."""
    assert DEFAULT_MODEL == "Snowflake/snowflake-arctic-embed-m-v2.0"
    assert set(MODELS) == {"Snowflake/snowflake-arctic-embed-m-v2.0",
                           "intfloat/multilingual-e5-small"}
    for key, model in MODELS.items():
        assert model.repo == key == model.weights.repo
        for pinned in (model.weights, model.words):
            assert re.fullmatch(r"[0-9a-f]{40}", pinned.revision)
            assert re.fullmatch(r"[0-9a-f]{64}", pinned.sha256) and pinned.size > 0
            assert pinned.url().startswith(f"https://huggingface.co/{pinned.repo}/resolve/")
        assert model.weights.path.endswith(".onnx")
        assert model.words.path.endswith("sentencepiece.bpe.model")
        assert model.words.repo == "intfloat/multilingual-e5-small"
        assert 0 < model.dimensions <= model.native_dimensions and model.max_tokens == 512
        # The set's model column (migration 0060) takes this shape.
        assert re.fullmatch(r"[a-z0-9.-]{1,60}:[0-9a-f]{16}", model.identity)
    assert (ARCTIC.dimensions, E5.dimensions) == (256, 384)
    assert (ARCTIC.query_prefix, ARCTIC.passage_prefix) == ("query: ", "")
    assert (E5.query_prefix, E5.passage_prefix) == ("query: ", "passage: ")
    assert (ARCTIC.output, ARCTIC.pooling, E5.output, E5.pooling) == (
        "sentence_embedding", "pooled", "last_hidden_state", "mean")
    with pytest.raises(ValueError, match="PASSAGE_MODEL must be one of"):
        passage_model("sentence-transformers/all-MiniLM-L6-v2")


def test_anything_that_changes_the_numbers_changes_the_identity() -> None:
    """The break it catches: a changed prefix, pooling, kept size or file reusing the old
    identity, so new numbers would be mixed into a set built with the old ones."""
    changes = [dict(query_prefix=""), dict(passage_prefix="passage: "), dict(dimensions=128),
               dict(max_tokens=256), dict(pooling="mean"),
               dict(weights=dataclasses.replace(ARCTIC.weights, sha256="0" * 64))]
    identities = {dataclasses.replace(ARCTIC, **change).identity for change in changes}
    assert ARCTIC.identity not in identities and len(identities) == len(changes)
    assert ARCTIC.identity == dataclasses.replace(ARCTIC).identity  # stable


def test_words_get_the_fairseq_ids_and_are_cut_to_the_models_limit() -> None:
    """The break it catches: SentencePiece's own ids passed straight to the model (every word
    one off), the unknown piece not mapped to 3, no start and end marks, or a long window
    overrunning the model's 512 positions."""
    embedder = PassageEmbedder(ARCTIC, _Session(ARCTIC), _Words())
    assert embedder.ids("a?b") == [0, 10 + ord("a") % 50 + 1, 3, 10 + ord("b") % 50 + 1, 2]
    assert embedder.ids("") == [0, 2]
    long = embedder.ids("x" * 5000)
    assert len(long) == 512 and long[0] == 0 and long[-1] == 2


@needs_runtime
def test_questions_and_passages_get_their_models_prefixes_and_the_chapter_title() -> None:
    """The break it catches: the question and the window embedded the same way, a model's
    prefix dropped, or the window embedded without the chapter title the bench measured with."""
    for model in (ARCTIC, E5):
        session = _Session(model, inputs=("input_ids", "attention_mask", "token_type_ids"))
        embedder = PassageEmbedder(model, session, _Words())
        embedder.embed_question("who is he")
        embedder.embed_passage("Chapter 3", "He bowed.")
        question_ids, passage_ids = (feed["input_ids"][0].tolist() for feed in session.feeds)
        assert question_ids == embedder.ids(model.query_prefix + "who is he")
        assert passage_ids == embedder.ids(
            model.passage_prefix + embedding_text("Chapter 3", "He bowed."))
        for feed in session.feeds:  # one text at a time, every word counted
            assert feed["input_ids"].shape[0] == 1 and feed["attention_mask"].all()
            assert not feed["token_type_ids"].any()


@needs_runtime
def test_the_numbers_are_cut_to_the_kept_size_and_scaled_to_length_one() -> None:
    """The break it catches: arctic-m2's 768 numbers stored whole (the column is 256), the cut
    not scaled back to length one (distances would be wrong), or e5's mean taken wrongly."""
    for model in (ARCTIC, E5):
        session = _Session(model)
        embedder = PassageEmbedder(model, session, _Words())
        vector = np.array(embedder.embed_question("why so cold?"))
        assert vector.shape == (model.dimensions,)
        assert abs(float(np.linalg.norm(vector)) - 1.0) < 1e-6
        assert embedder.embed_question("why so cold?") == tuple(vector)  # same every time
        raw = session.run([model.output], session.feeds[0])[0]
        whole = raw[0] if model.pooling == "pooled" else raw[0].mean(axis=0)
        expected = whole[:model.dimensions] / np.linalg.norm(whole[:model.dimensions])
        assert np.allclose(vector, expected, atol=1e-6)
        assert "token_type_ids" not in session.feeds[0]


@needs_runtime
def test_a_graph_that_is_not_the_registrys_is_refused() -> None:
    """The break it catches: another model's file in the model's folder giving numbers of
    another kind or size, stored as if they were this model's."""
    with pytest.raises(PassageModelError, match="graph"):
        PassageEmbedder(ARCTIC, _Session(ARCTIC, output="last_hidden_state"), _Words())
    with pytest.raises(PassageModelError, match="graph"):
        PassageEmbedder(ARCTIC, _Session(ARCTIC, inputs=("input_ids",)), _Words())
    wrong_size = PassageEmbedder(ARCTIC, _Session(ARCTIC, size=384), _Words())
    with pytest.raises(PassageModelError, match="another size"):
        wrong_size.embed_question("x")


def _model_folder(tmp_path: Path, model=ARCTIC, **override) -> Path:
    folder = tmp_path / model.name
    folder.mkdir(parents=True)
    contents = {WEIGHTS_FILE: b"graph", WEIGHTS_DATA_FILE: b"weights", WORDS_FILE: b"words"}
    for name, data in contents.items():
        (folder / name).write_bytes(data)
    files = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()}
    words = files[WORDS_FILE]
    model = dataclasses.replace(model, words=dataclasses.replace(model.words, sha256=words))
    manifest = {"identity": model.identity,
                "source": {"weights": model.weights.sha256, "words": words}, "files": files}
    manifest.update(override)
    (folder / MANIFEST_FILE).write_text(json.dumps(manifest))
    return folder, model


def test_every_model_file_is_checked_against_the_manifest_and_the_registry(tmp_path) -> None:
    """The break it catches: an altered or swapped weight file loaded without notice, or files
    made for another registry entry (another model, prefix or kept size) used as this one's."""
    folder, model = _model_folder(tmp_path / "good")
    assert check_model_files(model, tmp_path / "good") == folder
    (folder / WEIGHTS_DATA_FILE).write_bytes(b"weightz")
    with pytest.raises(PassageModelError, match="model.data is missing or altered"):
        check_model_files(model, tmp_path / "good")
    _, other = _model_folder(tmp_path / "other", identity=E5.identity)
    with pytest.raises(PassageModelError, match="another registry entry"):
        check_model_files(other, tmp_path / "other")
    _, model = _model_folder(tmp_path / "words")
    with pytest.raises(PassageModelError, match="another registry entry"):
        check_model_files(ARCTIC, tmp_path / "words")  # the words are not the publisher's
    with pytest.raises(PassageModelError, match="manifest is missing"):
        check_model_files(ARCTIC, tmp_path / "nothing")


class _Settings:
    passage_model = DEFAULT_MODEL
    passage_model_dir = "/models"
    passage_index_threads = 1
    passage_question_threads = 2

    def __init__(self, index=False, search=False):
        self.hosted_passage_index, self.hosted_passage_search = index, search


def test_the_model_is_loaded_once_per_process_and_only_with_its_switch_on(monkeypatch) -> None:
    """The break it catches: the model loaded (hundreds of megabytes) in a process whose switch
    is off, loaded again for every job or question, or building with the question's threads."""
    loads = []
    monkeypatch.setattr(module, "_loaded", {})
    monkeypatch.setattr(module, "load_embedder",
                        lambda key, folder, *, threads: loads.append((key, folder, threads))
                        or object())
    with pytest.raises(PassageModelError, match="HOSTED_PASSAGE_INDEX is off"):
        embedder_for(_Settings(), "index")
    with pytest.raises(PassageModelError, match="HOSTED_PASSAGE_SEARCH is off"):
        embedder_for(_Settings(index=True), "question")
    assert loads == []
    first = embedder_for(_Settings(index=True), "index")
    assert embedder_for(_Settings(index=True), "index") is first
    embedder_for(_Settings(index=True, search=True), "question")
    assert loads == [(DEFAULT_MODEL, "/models", 1), (DEFAULT_MODEL, "/models", 2)]


def test_a_failed_load_is_not_tried_again_for_a_while_and_is_logged_once(monkeypatch,
                                                                         caplog) -> None:
    """The break it catches: a broken model on the web process re-reading its 311 MB for every
    question, one at a time under the load lock; or one warning per question in the log; or a
    model that was fixed never tried again."""
    now, loads, broken = [1000.0], [], [True]

    def load(key, folder, *, threads):
        loads.append(threads)
        if broken[0]:
            raise PassageModelError("the passage model's manifest is missing or unreadable")
        return object()

    monkeypatch.setattr(module, "_loaded", {})
    monkeypatch.setattr(module, "_failed", {})
    monkeypatch.setattr(module, "load_embedder", load)
    caplog.set_level("WARNING", logger="mothli.passage_index")
    settings = _Settings(index=True, search=True)
    clock = lambda: now[0]  # noqa: E731
    with pytest.raises(PassageModelError, match="manifest"):
        embedder_for(settings, "question", clock=clock)
    for later in (1.0, 60.0, module.LOAD_RETRY_SECONDS - 1):
        now[0] = 1000.0 + later
        with pytest.raises(PassageModelError, match="a moment ago"):
            embedder_for(settings, "question", clock=clock)
    assert loads == [2]
    with pytest.raises(PassageModelError, match="manifest"):
        embedder_for(settings, "index", clock=clock)        # another key: its own load
    assert loads == [2, 1]
    now[0] = 1000.0 + module.LOAD_RETRY_SECONDS
    with pytest.raises(PassageModelError, match="manifest"):
        embedder_for(settings, "question", clock=clock)     # tried again once the time is up
    assert loads == [2, 1, 2]
    warnings = [r.getMessage() for r in caplog.records]
    assert len(warnings) == 3 and all("PassageModelError" in w for w in warnings)
    assert ["question" in w for w in warnings] == [True, False, True]
    broken[0] = False
    now[0] += module.LOAD_RETRY_SECONDS
    first = embedder_for(settings, "question", clock=clock)
    assert embedder_for(settings, "question", clock=clock) is first and loads == [2, 1, 2, 2]


def test_importing_the_embedder_loads_no_model_library() -> None:
    """The break it catches: ONNX Runtime, SentencePiece or numpy imported by the settings or
    by importing this module, so every process pays for them with the switches off."""
    code = ("import sys, app.config, app.passage_embedder, app.passage_models;"
            "print(sorted(m for m in ('onnxruntime', 'sentencepiece', 'numpy', 'onnx')"
            " if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "[]"


def test_the_runtime_is_loaded_with_its_telemetry_off(tmp_path) -> None:
    """The break it catches: ONNX Runtime loaded without ``ORT_DISABLE_TELEMETRY``, so the
    library uploads a device id and the machine's description to Microsoft from every process
    that loads the model. The setting is read when the library is loaded, so it must be in the
    environment before the import (a stand-in library here records what it found), and the image
    sets it too."""
    (tmp_path / "onnxruntime.py").write_text(
        "import os\nseen = os.environ.get('ORT_DISABLE_TELEMETRY')\n")
    code = ("import os, sys; os.environ.pop('ORT_DISABLE_TELEMETRY', None);"
            f"sys.path.insert(0, {str(tmp_path)!r});"
            "from app import passage_embedder; print(passage_embedder._runtime().seen)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "1"
    dockerfile = (Path(__file__).resolve().parents[2] / "deploy" / "Dockerfile").read_text()
    backend = dockerfile.split(" AS backend\n", 1)[1]
    assert re.search(r"^\s+ORT_DISABLE_TELEMETRY=1$", backend, re.M)


def test_nothing_imports_the_runtime_but_the_one_place_that_turns_its_telemetry_off() -> None:
    """The break it catches: a bare ``import onnxruntime`` anywhere in the app or its scripts,
    which would load the library without the setting above when the image's own is absent (a
    local run, CI)."""
    backend = Path(__file__).resolve().parents[1]
    found = sorted(
        (path.relative_to(backend).as_posix(), line.strip())
        for folder in ("app", "scripts") for path in (backend / folder).rglob("*.py")
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"\s*(import onnxruntime\b|from onnxruntime\b)", line))
    assert found == [("app/passage_embedder.py", "import onnxruntime")]
    source = (backend / "app" / "passage_embedder.py").read_text(encoding="utf-8")
    runtime = source.split("def _runtime():", 1)[1].split("\ndef ", 1)[0]
    assert runtime.index('os.environ[TELEMETRY_OFF] = "1"') < runtime.index("import onnxruntime")
    assert "onnxruntime = _runtime()" in source
