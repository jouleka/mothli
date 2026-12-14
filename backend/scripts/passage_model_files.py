"""Fetch, check and prepare the passage index's model files (ADR 0060 section 8).

Run by the image's build (deploy/Dockerfile, stage ``passage-models``), never by the running app:

    python scripts/passage_model_files.py --out /opt/mothli/passage-models
    python scripts/passage_model_files.py --out DIR --models all
    python scripts/passage_model_files.py --out DIR --from-dir CACHE   # no download
    python scripts/passage_model_files.py --fetch-to CACHE              # download only
    python scripts/passage_model_files.py --out DIR --models none       # no model: an empty DIR

For each model of the registry (``app/passage_models.py``) it takes the publisher's ONNX weights
and the SentencePiece words, from the publisher's own Hugging Face repository at the pinned
revision (or from ``CACHE/<repo>/<path>``, laid out the same way), and refuses any file whose size
or SHA-256 differs from the registry. It then saves the weights as ONNX external data, so the
runtime maps them from disk instead of copying them, and writes ``manifest.json`` with the SHA-256
of every file it made. The app checks every file against that manifest when it loads the model.

``--fetch-to CACHE`` only downloads and checks the publishers' files into ``CACHE/<repo>/<path>``,
the layout ``--from-dir`` reads, with the standard library alone: the image's build runs it in a
stage of its own, so the download is kept in Docker's cache until the registry or this script
changes, not every time the lock file does.

``--models none`` makes the folder and puts nothing in it, with no download and without the
``onnx`` package: an image built that way (``PASSAGE_MODELS=none``, as the CI smoke build does)
runs normally with the passage switches off, and refuses to load a model if one is turned on.

Only ONNX and SentencePiece files are read: no pickle, no code from the repositories. Preparing
needs the ``onnx`` package (the ``passage-model-files`` extra), which the running image does not
have.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.passage_models import (  # noqa: E402
    DEFAULT_MODEL,
    MANIFEST_FILE,
    MODELS,
    WEIGHTS_DATA_FILE,
    WEIGHTS_FILE,
    WORDS_FILE,
    PassageModel,
    PinnedFile,
)

_TIMEOUT_SECONDS = 120


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _checked(path: Path, pinned: PinnedFile) -> Path:
    if path.stat().st_size != pinned.size or _sha256(path) != pinned.sha256:
        raise SystemExit(f"{pinned.repo}/{pinned.path}: size or SHA-256 differs from the registry")
    return path


def _fetch(pinned: PinnedFile, into: Path, cache: Path | None) -> Path:
    target = into / Path(pinned.path).name
    if cache is not None:
        source = cache / pinned.repo / pinned.path
        if not source.is_file():
            raise SystemExit(f"{source}: not found")
        shutil.copyfile(source, target)
        return _checked(target, pinned)
    url = pinned.url()
    if not url.startswith("https://huggingface.co/"):
        raise SystemExit("model files come only from the publishers' Hugging Face repositories")
    request = urllib.request.Request(url, headers={"User-Agent": "model-files-fetch"})
    with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:  # nosec B310
        with target.open("wb") as handle:
            shutil.copyfileobj(response, handle, 1 << 20)
    return _checked(target, pinned)


def fetch_to(model: PassageModel, cache: Path, source: Path | None = None) -> list[Path]:
    """Save ``model``'s two publisher files, checked, as ``cache/<repo>/<path>`` (from
    ``source``, laid out the same way, instead of downloading when given)."""
    saved = []
    for pinned in (model.weights, model.words):
        target = cache / pinned.repo / pinned.path
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
            fetched = _fetch(pinned, Path(scratch), source)
            fetched.replace(target)
        saved.append(target)
    return saved


def _external_data(source: Path, folder: Path) -> None:
    import onnx

    model = onnx.load(str(source))
    onnx.save_model(model, str(folder / WEIGHTS_FILE), save_as_external_data=True,
                    all_tensors_to_one_file=True, location=WEIGHTS_DATA_FILE,
                    size_threshold=1024)
    onnx.checker.check_model(str(folder / WEIGHTS_FILE))


def prepare(model: PassageModel, out: Path, cache: Path | None) -> Path:
    folder = out / model.name
    if folder.exists():
        folder.chmod(0o755)
        for path in folder.iterdir():
            path.chmod(0o644)
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        scratch_dir = Path(scratch)
        weights = _fetch(model.weights, scratch_dir, cache)
        words = _fetch(model.words, scratch_dir, cache)
        _external_data(weights, folder)
        shutil.copyfile(words, folder / WORDS_FILE)
    manifest = {
        "identity": model.identity,
        "source": {"weights": model.weights.sha256, "words": model.words.sha256},
        "files": {name: _sha256(folder / name)
                  for name in (WEIGHTS_FILE, WEIGHTS_DATA_FILE, WORDS_FILE)},
    }
    (folder / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                        encoding="utf-8")
    # Readable by the image's unprivileged user; written by nobody after the build.
    for path in folder.iterdir():
        path.chmod(0o444)
    folder.chmod(0o555)
    return folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None,
                        help="where to write the prepared model folders")
    parser.add_argument("--fetch-to", type=Path, default=None,
                        help="only download and check the publishers' files, into this folder")
    parser.add_argument("--models", default=DEFAULT_MODEL,
                        help="PASSAGE_MODEL values separated by commas, 'all', or 'none'")
    parser.add_argument("--from-dir", type=Path, default=None,
                        help="take the publishers' files from here instead of downloading them")
    args = parser.parse_args(argv)
    if args.models.strip() == "none":
        keys = []
    else:
        keys = sorted(MODELS) if args.models == "all" else [
            key.strip() for key in args.models.split(",") if key.strip()]
        unknown = [key for key in keys if key not in MODELS]
        if unknown or not keys:
            parser.error("unknown model: " + ", ".join(unknown or ["(none)"]))
    if (args.out is None) == (args.fetch_to is None):
        parser.error("give one of --out and --fetch-to")
    if not keys:
        (args.out or args.fetch_to).mkdir(parents=True, exist_ok=True)
        print("no passage model")
        return 0
    if args.fetch_to is not None:
        for key in keys:
            for path in fetch_to(MODELS[key], args.fetch_to, args.from_dir):
                print(f"{key}: {path}")
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    for key in keys:
        folder = prepare(MODELS[key], args.out, args.from_dir)
        print(f"{key}: {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
