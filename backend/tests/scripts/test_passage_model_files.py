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


def test_fetching_alone_lays_the_files_out_as_from_dir_reads_them(tmp_path, monkeypatch) -> None:
    """The image's download stage (``--fetch-to``) feeds the prepare stage (``--from-dir``):
    the break it catches is a layout the second cannot read, or an unchecked file kept."""
    words, weights = b"pieces", b"weights"
    model = MODELS["intfloat/multilingual-e5-small"]
    pinned_words = dataclasses.replace(model.words, sha256=hashlib.sha256(words).hexdigest(),
                                       size=len(words))
    pinned_weights = dataclasses.replace(model.weights,
                                         sha256=hashlib.sha256(weights).hexdigest(),
                                         size=len(weights))
    fake = dataclasses.replace(model, words=pinned_words, weights=pinned_weights)
    monkeypatch.setitem(script.MODELS, "intfloat/multilingual-e5-small", fake)
    source = tmp_path / "source"
    for pinned, data in ((pinned_words, words), (pinned_weights, weights)):
        (source / pinned.repo / pinned.path).parent.mkdir(parents=True, exist_ok=True)
        (source / pinned.repo / pinned.path).write_bytes(data)
    assert script.main(["--fetch-to", str(tmp_path / "cache"), "--from-dir", str(source),
                        "--models", "intfloat/multilingual-e5-small"]) == 0
    for pinned, data in ((pinned_words, words), (pinned_weights, weights)):
        assert (tmp_path / "cache" / pinned.repo / pinned.path).read_bytes() == data
        assert script._fetch(pinned, tmp_path, tmp_path / "cache").read_bytes() == data
    (source / pinned_words.repo / pinned_words.path).write_bytes(b"altered")
    with pytest.raises(SystemExit, match="differs from the registry"):
        script.main(["--fetch-to", str(tmp_path / "again"), "--from-dir", str(source),
                     "--models", "intfloat/multilingual-e5-small"])
    assert not (tmp_path / "again" / pinned_words.repo / pinned_words.path).exists()
    for both in (["--out", "x", "--fetch-to", "y"], []):
        with pytest.raises(SystemExit):
            script.main(both)


def test_none_makes_an_empty_folder_without_downloading_or_onnx(tmp_path, monkeypatch) -> None:
    """``PASSAGE_MODELS=none`` (the CI smoke build): the break it catches is a build that still
    reaches Hugging Face, needs the ``onnx`` package, or leaves no folder for the image's COPY."""
    def refuse(*args, **kwargs):
        raise AssertionError("nothing may be fetched or prepared")

    monkeypatch.setattr(script, "_fetch", refuse)
    monkeypatch.setattr(script, "_external_data", refuse)
    monkeypatch.setattr(script.urllib.request, "urlopen", refuse)
    assert script.main(["--fetch-to", str(tmp_path / "cache"), "--models", "none"]) == 0
    assert script.main(["--out", str(tmp_path / "out"), "--models", "none",
                        "--from-dir", str(tmp_path / "cache")]) == 0
    assert list((tmp_path / "cache").iterdir()) == [] and list((tmp_path / "out").iterdir()) == []
    for mixed in ("none,intfloat/multilingual-e5-small", ""):
        with pytest.raises(SystemExit):
            script.main(["--out", str(tmp_path / "x"), "--models", mixed])
