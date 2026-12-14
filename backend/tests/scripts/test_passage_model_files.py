"""Offline checks for the image build's model-file step (scripts/passage_model_files.py): a file
whose size or SHA-256 differs from the registry is refused. No network; the conversion itself needs
the build-only ``onnx`` package and is exercised by the image build."""

import dataclasses
import hashlib

import pytest

from app.passage_models import MODELS
from scripts import passage_model_files as script


def _cache(tmp_path, data: bytes):
    pinned = dataclasses.replace(MODELS["intfloat/multilingual-e5-small"].words,
                                 sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    source = tmp_path / "cache" / pinned.repo / pinned.path
    source.parent.mkdir(parents=True)
    source.write_bytes(data)
    into = tmp_path / "into"
    into.mkdir()
    return pinned, into


def test_a_file_matching_the_registry_is_taken(tmp_path) -> None:
    pinned, into = _cache(tmp_path, b"pieces")
    assert script._fetch(pinned, into, tmp_path / "cache").read_bytes() == b"pieces"


def test_a_file_that_differs_from_the_registry_is_refused(tmp_path) -> None:
    """The break it catches: an altered or substituted model file built into the image."""
    pinned, into = _cache(tmp_path, b"pieces")
    for wrong in (dataclasses.replace(pinned, sha256="0" * 64),
                  dataclasses.replace(pinned, size=pinned.size + 1)):
        with pytest.raises(SystemExit, match="differs from the registry"):
            script._fetch(wrong, into, tmp_path / "cache")


def test_files_come_only_from_the_publishers_repositories(tmp_path) -> None:
    """The break it catches: a registry entry pointing the build at another host or at a file
    not pinned to a revision, or a model name the registry does not have."""
    for model in MODELS.values():
        for item in (model.weights, model.words):
            assert item.url() == (f"https://huggingface.co/{item.repo}/resolve/"
                                  f"{item.revision}/{item.path}")
    with pytest.raises(SystemExit):
        script.main(["--out", str(tmp_path / "out"), "--models", "someone/else"])
