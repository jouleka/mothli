"""The passage index's model: a window or a question in, its meaning as numbers out (ADR 0060).

Runs on this server's processor with ONNX Runtime; no AI company is called. It is loaded lazily,
once per process, and only while a passage switch is on (``embedder_for``): with the switches off
this module's libraries are never imported.

How it runs is what the bench measured (bench report sections 4 and 5):

- words with SentencePiece and the XLM-R ``sentencepiece.bpe.model``, shifted to the model's ids
  as fairseq does (``<s>`` 0, ``</s>`` 2, ``<unk>`` 3, every other piece one up), cut to the model's
  word limit; not ``tokenizer.json``, which takes about 390 MB in memory;
- weights saved as ONNX external data, so the runtime maps the file instead of copying it;
- one text at a time, so a window's numbers never depend on what else was embedded with it;
- the first ``dimensions`` numbers kept and scaled back to length one.

Every file is checked against the manifest the image's build wrote, and the manifest against the
registry (``app.passage_models``), before the model is used.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Literal

from app.passage_models import (
    MANIFEST_FILE,
    WEIGHTS_DATA_FILE,
    WEIGHTS_FILE,
    WORDS_FILE,
    PassageModel,
    passage_model,
)
from app.retrieval_passages import embedding_text

# The model's ids for SentencePiece's own (fairseq's shift for the XLM-R vocabulary).
_START, _END, _UNKNOWN, _SHIFT = 0, 2, 3, 1
# A load that failed is not tried again in this process for this long: checking the files reads
# about 311 MB, and in the web process every question would do it again, one at a time. Replies
# fall back to today's search meanwhile; the worker's job is retried by the queue.
LOAD_RETRY_SECONDS = 300.0

logger = logging.getLogger("mothli.passage_index")
# ONNX Runtime's own switch for its telemetry, read when the library is loaded (``_runtime``).
TELEMETRY_OFF = "ORT_DISABLE_TELEMETRY"


class PassageModelError(RuntimeError):
    """The model's files are missing, altered, or not the ones the registry names."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def model_folder(model: PassageModel, model_dir: str | Path) -> Path:
    return Path(model_dir) / model.name


def check_model_files(model: PassageModel, model_dir: str | Path) -> Path:
    """The model's folder, once every file matches the manifest and the manifest the registry."""
    folder = model_folder(model, model_dir)
    try:
        manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PassageModelError("the passage model's manifest is missing or unreadable") from exc
    if not isinstance(manifest, dict):
        raise PassageModelError("the passage model's manifest is not an object")
    expected_source = {"weights": model.weights.sha256, "words": model.words.sha256}
    if manifest.get("identity") != model.identity or manifest.get("source") != expected_source:
        raise PassageModelError("the passage model's files were made for another registry entry")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != {WEIGHTS_FILE, WEIGHTS_DATA_FILE, WORDS_FILE}:
        raise PassageModelError("the passage model's manifest does not list its files")
    if files[WORDS_FILE] != model.words.sha256:
        raise PassageModelError("the passage model's words are not the publisher's file")
    for name, sha256 in files.items():
        path = folder / name
        if not path.is_file() or _sha256(path) != sha256:
            raise PassageModelError(f"the passage model's file {name} is missing or altered")
    return folder


class PassageEmbedder:
    """One model, ready to embed. Built by ``load_embedder``; tests pass a stand-in session."""

    def __init__(self, model: PassageModel, session, words) -> None:
        self.model = model
        self.identity = model.identity
        self.dimensions = model.dimensions
        self._session = session
        self._words = words
        self._inputs = {item.name for item in session.get_inputs()}
        outputs = {item.name for item in session.get_outputs()}
        if model.output not in outputs or not {"input_ids", "attention_mask"} <= self._inputs:
            raise PassageModelError("the passage model's graph is not the one the registry names")
        # One text at a time in this process: memory stays at one run's worth, and a question
        # waits for a window at most (the worker embeds no questions, the web no windows).
        self._turn = threading.Lock()

    def embed_question(self, question: str) -> tuple[float, ...]:
        return self._embed(self.model.query_prefix + question)

    def embed_passage(self, title: str, passage: str) -> tuple[float, ...]:
        return self._embed(self.model.passage_prefix + embedding_text(title, passage))

    def ids(self, text: str) -> list[int]:
        unknown = self._words.unk_id()
        pieces = [_UNKNOWN if piece == unknown else piece + _SHIFT
                  for piece in self._words.encode(text)]
        return [_START, *pieces[:self.model.max_tokens - 2], _END]

    def _embed(self, text: str) -> tuple[float, ...]:
        import numpy as np

        ids = np.asarray([self.ids(text)], dtype=np.int64)
        mask = np.ones_like(ids)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feeds["token_type_ids"] = np.zeros_like(ids)
        with self._turn:
            (out,) = self._session.run([self.model.output], feeds)
        out = np.asarray(out, dtype=np.float32)
        if self.model.pooling == "pooled":
            vector = out[0]
        elif self.model.pooling == "mean":
            vector = out[0].mean(axis=0)  # every word counts: one text, so no padding
        else:  # pragma: no cover - the registry names only these two
            raise PassageModelError("unknown pooling")
        if vector.shape != (self.model.native_dimensions,):
            raise PassageModelError("the passage model gave numbers of another size")
        vector = vector[:self.model.dimensions]
        norm = float(np.linalg.norm(vector))
        if not np.isfinite(norm) or norm <= 0:
            raise PassageModelError("the passage model gave no direction")
        return tuple(float(value) for value in vector / norm)


def _runtime():
    """ONNX Runtime, imported with its telemetry off. Microsoft's builds (1.32 on Linux and macOS)
    otherwise upload a device id and what they find of the machine to Microsoft's collector from
    the moment the library is loaded; only this setting, read at that moment, stops it (calling
    ``disable_telemetry_events`` afterwards does not). Set here as well as in the image, so no
    process that loads the model can do without it."""
    os.environ[TELEMETRY_OFF] = "1"
    import onnxruntime

    return onnxruntime


def load_embedder(model_key: str, model_dir: str | Path, *, threads: int) -> PassageEmbedder:
    """Check the files and open the model. Expensive: use ``embedder_for``, which keeps it."""
    model = passage_model(model_key)
    if not model_dir:
        raise PassageModelError("PASSAGE_MODEL_DIR is not set")
    if not isinstance(threads, int) or isinstance(threads, bool) or not 1 <= threads <= 16:
        raise ValueError("threads must be between 1 and 16")
    folder = check_model_files(model, model_dir)

    onnxruntime = _runtime()
    import sentencepiece

    words = sentencepiece.SentencePieceProcessor(model_file=str(folder / WORDS_FILE))
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
    options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.log_severity_level = 3  # errors only; the runtime logs nothing of the inputs
    session = onnxruntime.InferenceSession(
        str(folder / WEIGHTS_FILE), options, providers=["CPUExecutionProvider"])
    return PassageEmbedder(model, session, words)


_loaded: dict[tuple[str, str, int], PassageEmbedder] = {}
_failed: dict[tuple[str, str, int], float] = {}     # when a load last failed (``clock``)
_loading = threading.Lock()


def embedder_for(settings, purpose: Literal["index", "question"], *,
                 clock=time.monotonic) -> PassageEmbedder:
    """This process's model for building (``index``) or for a question, loaded on first use.

    Refused while the matching switch is off, so a process with the switches off never loads it.
    A load that fails raises, is logged in one line naming only its kind, and is not tried again
    for ``LOAD_RETRY_SECONDS``: until then ``PassageModelError`` is raised at once.
    """
    if purpose == "index":
        if not settings.hosted_passage_index:
            raise PassageModelError("HOSTED_PASSAGE_INDEX is off")
        threads = settings.passage_index_threads
    elif purpose == "question":
        if not settings.hosted_passage_search:
            raise PassageModelError("HOSTED_PASSAGE_SEARCH is off")
        threads = settings.passage_question_threads
    else:
        raise ValueError("purpose must be index or question")
    key = (settings.passage_model, str(settings.passage_model_dir), threads)
    with _loading:
        embedder = _loaded.get(key)
        if embedder is not None:
            return embedder
        failed = _failed.get(key)
        if failed is not None and clock() - failed < LOAD_RETRY_SECONDS:
            raise PassageModelError("the passage model failed to load a moment ago")
        try:
            embedder = _loaded[key] = load_embedder(
                settings.passage_model, settings.passage_model_dir, threads=threads)
        except Exception as exc:
            _failed[key] = clock()
            logger.warning("passage index: the %s model could not be loaded (%s); not tried "
                           "again for %d s", purpose, type(exc).__name__, LOAD_RETRY_SECONDS)
            raise
        _failed.pop(key, None)
        return embedder


# Made-up questions of the lengths readers ask, for timing only (no book's words).
_TIMING_QUESTIONS = (
    "Who is she?",
    "Why did he leave the house so suddenly that night?",
    "What happened to the letter?",
    "Remind me where they first met and what was said between them.",
    "Is the old man the same one who was at the station earlier in the story?",
    "What did the doctor say about the fever?",
    "Where are they going now?",
    "How do the two brothers feel about each other at this point, and why?",
)


def time_questions(model_key: str, model_dir: str | Path, *, threads: int, count: int) -> dict:
    """Load the model and embed ``count`` made-up questions one at a time, as a reply does:
    the load's seconds and each question's milliseconds (median, 95th percentile, slowest)."""
    import time

    started = time.perf_counter()
    embedder = load_embedder(model_key, model_dir, threads=threads)
    loaded = time.perf_counter() - started
    embedder.embed_question(_TIMING_QUESTIONS[0])          # the first call sets things up
    took = []
    for number in range(count):
        started = time.perf_counter()
        embedder.embed_question(_TIMING_QUESTIONS[number % len(_TIMING_QUESTIONS)])
        took.append((time.perf_counter() - started) * 1000)
    took.sort()
    return {"model": embedder.identity, "threads": threads, "load_seconds": round(loaded, 1),
            "questions": count, "median_ms": round(took[len(took) // 2], 1),
            "p95_ms": round(took[min(len(took) - 1, int(0.95 * len(took)))], 1),
            "slowest_ms": round(took[-1], 1)}


def main(argv: list[str] | None = None) -> int:
    """``python -m app.passage_embedder time``: how fast this server turns a question into its
    meaning with the configured model and question threads (runbook section 4o). Needs only the
    model's settings; no switch, database or book."""
    import argparse

    parser = argparse.ArgumentParser(description="Time the passage index's question model")
    parser.add_argument("command", choices=["time"])
    parser.add_argument("--count", type=int, default=50)
    args = parser.parse_args(argv)
    from app.config import Settings

    settings = Settings()
    if not settings.passage_model_dir:
        parser.error("PASSAGE_MODEL_DIR is not set")
    result = time_questions(settings.passage_model, settings.passage_model_dir,
                            threads=settings.passage_question_threads, count=max(1, args.count))
    print(f"model {result['model']}, {result['threads']} threads: loaded in "
          f"{result['load_seconds']} s; {result['questions']} questions: median "
          f"{result['median_ms']} ms, p95 {result['p95_ms']} ms, slowest {result['slowest_ms']} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
