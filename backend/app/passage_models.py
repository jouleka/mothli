"""The models the passage index may use, pinned to their publishers' files (ADR 0060 section 8).

Standard library only: the image's build reads this to fetch and check the files, the settings
read it to refuse an unknown model, and the purge reads a model's identity, none of them needing
the model's runtime.

Each entry says everything that decides the numbers a window gets: the weights, the words, the
prefixes, the pooling, how many numbers are kept and how many words are read. Its ``identity``
hashes all of that, so a change to any of it makes a new identity, and so a new index (a set is
keyed by the identity).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

# Where each model's files sit under PASSAGE_MODEL_DIR, one folder per model (``PassageModel.name``).
WEIGHTS_FILE = "model.onnx"
WEIGHTS_DATA_FILE = "model.data"  # the weights, as ONNX external data, mapped rather than copied
WORDS_FILE = "sentencepiece.bpe.model"
MANIFEST_FILE = "manifest.json"


@dataclass(frozen=True, slots=True)
class PinnedFile:
    """One file of a publisher's Hugging Face repository, at one revision, with its SHA-256."""

    repo: str
    revision: str
    path: str
    sha256: str
    size: int

    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.path}"


@dataclass(frozen=True, slots=True)
class PassageModel:
    name: str              # short, for folders and the identity
    repo: str              # the PASSAGE_MODEL value
    license: str
    weights: PinnedFile    # an ONNX file
    words: PinnedFile      # a SentencePiece file (XLM-R vocabulary)
    query_prefix: str
    passage_prefix: str
    output: str            # the graph output read
    pooling: str           # "pooled": the output is one vector; "mean": average over the words
    native_dimensions: int
    dimensions: int        # numbers kept: the first ones, scaled back to length one
    max_tokens: int        # words read, counting the start and end marks

    @property
    def identity(self) -> str:
        """The ``model`` of a passage set: the short name and 16 hex of the entry's SHA-256."""
        canonical = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return f"{self.name}:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"


# The XLM-R SentencePiece vocabulary, as intfloat publishes it with multilingual-e5-small. Snowflake
# publishes arctic-m2's words only as tokenizer.json (about 390 MB in memory); this 5 MB file gives
# the same ids (bench report section 4, item 1: 3,293 of 3,299 texts), and it is what was measured.
_XLMR_WORDS = PinnedFile(
    repo="intfloat/multilingual-e5-small",
    revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
    path="sentencepiece.bpe.model",
    sha256="cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
    size=5069051,
)

MODELS: dict[str, PassageModel] = {
    model.repo: model
    for model in (
        PassageModel(
            name="arctic-m2",
            repo="Snowflake/snowflake-arctic-embed-m-v2.0",
            license="Apache-2.0",
            weights=PinnedFile(
                repo="Snowflake/snowflake-arctic-embed-m-v2.0",
                revision="95c2741480856aa9666782eb4afe11959938017f",
                path="onnx/model_int8.onnx",
                sha256="03d923bb1850ebdccb068e2f3abd8aa43fe81c50d07d037ef103fe3d0fb78e3b",
                size=310916060,
            ),
            words=_XLMR_WORDS,
            # The model card and its sentence-transformers settings: "query: " before a question,
            # nothing before a passage; the first word's vector (CLS), scaled to length one, which
            # the publisher's graph gives as ``sentence_embedding``.
            query_prefix="query: ",
            passage_prefix="",
            output="sentence_embedding",
            pooling="pooled",
            native_dimensions=768,
            dimensions=256,
            max_tokens=512,
        ),
        PassageModel(
            name="e5-small",
            repo="intfloat/multilingual-e5-small",
            license="MIT",
            weights=PinnedFile(
                repo="intfloat/multilingual-e5-small",
                revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
                path="onnx/model_qint8_avx512_vnni.onnx",
                sha256="dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
                size=118346824,
            ),
            words=_XLMR_WORDS,
            # The model card: "query: " and "passage: ", the mean over the words.
            query_prefix="query: ",
            passage_prefix="passage: ",
            output="last_hidden_state",
            pooling="mean",
            native_dimensions=384,
            dimensions=384,
            max_tokens=512,
        ),
    )
}

DEFAULT_MODEL = "Snowflake/snowflake-arctic-embed-m-v2.0"


def passage_model(key: str) -> PassageModel:
    """The registry entry for a PASSAGE_MODEL value; anything else is refused."""
    try:
        return MODELS[key]
    except KeyError:
        raise ValueError("PASSAGE_MODEL must be one of: " + ", ".join(sorted(MODELS))) from None
