"""The passage index's real model, run only when its files are given (ADR 0060 section 8).

Set ``PASSAGE_MODEL_TEST_DIR`` to a folder prepared by ``scripts/passage_model_files.py`` (one
sub-folder per model, as in the image). Skipped otherwise: the suite needs no network and no model
files. Uses public-domain text only.
"""

from __future__ import annotations

import importlib.util
import os
import resource
import sys
import time
from pathlib import Path

import pytest

from app.passage_embedder import load_embedder
from app.passage_models import MODELS

FOLDER = os.environ.get("PASSAGE_MODEL_TEST_DIR", "")

RUNTIME = all(importlib.util.find_spec(name) for name in ("onnxruntime", "sentencepiece", "numpy"))

pytestmark = [pytest.mark.skipif(not FOLDER, reason="PASSAGE_MODEL_TEST_DIR is not set"),
              pytest.mark.skipif(not RUNTIME, reason="needs the passage-index extra")]

# Pride and Prejudice, chapter 3 (public domain), and an unrelated passage.
DANCE = ("Mr. Darcy danced only once with Mrs. Hurst and once with Miss Bingley, declined being "
         "introduced to any other lady, and spent the rest of the evening in walking about the "
         "room, speaking occasionally to one of his own party. His character was decided. He "
         "was the proudest, most disagreeable man in the world.")
SEA = ("The ship lay becalmed for three days under a white sky, and the sailors mended sails "
       "and spoke of the harbour they had left, of fish and of the price of rope.")


def _peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


@pytest.mark.parametrize("key", sorted(MODELS))
def test_the_real_model_finds_the_reworded_passage(key) -> None:
    """The break it catches: files that load but give the wrong numbers (wrong words, pooling,
    prefix or cut), seen as a reworded question no closer to its passage than to another."""
    model = MODELS[key]
    if not (Path(FOLDER) / model.name).is_dir():
        pytest.skip(f"no {model.name} folder in PASSAGE_MODEL_TEST_DIR")
    started = time.perf_counter()
    embedder = load_embedder(key, FOLDER, threads=2)
    loaded = time.perf_counter() - started
    question = embedder.embed_question("Why did people at the ball dislike him?")
    dance = embedder.embed_passage("Chapter 3", DANCE)
    sea = embedder.embed_passage("Chapter 3", SEA)
    assert len(question) == len(dance) == model.dimensions
    assert abs(sum(v * v for v in dance) - 1.0) < 1e-5
    close = sum(a * b for a, b in zip(question, dance, strict=True))
    far = sum(a * b for a, b in zip(question, sea, strict=True))
    assert close > far
    assert embedder.embed_passage("Chapter 3", DANCE) == dance  # one at a time: reproducible
    started = time.perf_counter()
    for _ in range(10):
        embedder.embed_question("Why did people at the ball dislike him?")
    per_question = (time.perf_counter() - started) / 10
    print(f"\n{model.name}: load {loaded:.2f} s, question {per_question * 1000:.1f} ms, "
          f"peak resident {_peak_mb():.0f} MB, closeness {close:.3f} against {far:.3f}")


def test_the_timing_command_runs_the_configured_question_model(monkeypatch, capsys) -> None:
    """``python -m app.passage_embedder time`` (runbook 4o, before HOSTED_PASSAGE_SEARCH)."""
    from app import passage_embedder

    monkeypatch.setenv("PASSAGE_MODEL_DIR", FOLDER)
    assert passage_embedder.main(["time", "--count", "20"]) == 0
    line = capsys.readouterr().out
    assert line.startswith("model arctic-m2:") and "20 questions: median" in line
