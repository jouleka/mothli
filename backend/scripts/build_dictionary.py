"""Rebuild the English dictionary the reader looks words up in (``frontend/public/assets/dictionary/en-1``).

    python scripts/build_dictionary.py <wordnet.zip>

``wordnet.zip`` is Princeton WordNet 3.0 as NLTK packages it
(https://github.com/nltk/nltk_data, packages/corpora/wordnet.zip), refused unless its SHA-256 is the one
below. Nothing is fetched. The same file always gives the same bytes. Run by hand; the build only
copies the files. Changed data goes in a new folder (en-2, here and in ``dictionary.ts``): browsers
keep what is under /assets/ for a year (ADR 0067).

One file for each first two letters (anything but a-z is ``_``):
``{"words": {word: [[part of speech, times counted, meaning], ...]}, "forms": {irregular form: [[word, part of speech], ...]}}``.
A form's words are copied into its own file, so a lookup reads one file. A form of nothing (``[]``) is a
word to show no meaning for.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "assets" / "dictionary" / "en-1"
SHA256 = "cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59"
PARTS = {"noun": "n", "verb": "v", "adj": "a", "adv": "r"}
SENSES = 3  # of each part of speech
SHORT = 80  # characters: a longer meaning keeps only the whole clauses that fit
LONGEST = 120  # and one with no such clause is cut at a word here
WORD = re.compile(r"[a-z][a-z'-]+")
# Grammar, not vocabulary: pronouns, determiners, prepositions, conjunctions, modal verbs and "be".
# WordNet knows most of them only as something else ("his": plural of hi, "might": strength). Not
# listed: those it has nothing for ("them") and those it reads as a reader does ("before", "while").
# "Thing" is here for WordNet's answer, "a special situation". Each is still found as the base of
# another word ("mines", "willed").
NOT_THESE = set("""
he her his it its me mine none nobody or thee thou thine thy us whatever whatsoever who aught thing things
an any each either every few least less many more most much neither no some such
about above along around as at behind between betwixt but by despite down except in inside off on out
outside over regarding so through till under up why wherefore within
can may might must will am are be been being is was were
""".split())
# Meanings that are no help, or not what a reader of these words means: the next one takes their place.
NOT_THIS = {
    ("bear", "have"), ("do", "engage in"), ("make", "engage in"), ("now", "in the historical present"), ("take", "carry out"),
    ("led", "diode such that light emitted at a p-n junction is proportional to the bias current; color depends on the material used"),
    ("thus", "an aromatic gum resin obtained from various Arabian or East African trees"),
}
# Its own labels: obscenity, ethnic slur. Left out where the word has another meaning, as are
# abbreviations ("DOE" is a department, "doe" a deer).
COARSE = re.compile(r" ;u (?:07124340|06718862) n ")


def meaning(gloss: str) -> str:
    """The definition without its examples and usage notes, kept short."""
    text = re.sub(r"`([^`']*)'", r"‘\1’", re.split(r'[;:]? ?"', gloss.strip())[0].strip())
    text = text.replace("'", "’").replace("_", " ").replace("( ", "(")
    text = re.sub(r"^((?:primarily )?\w+ sense|with reference to action or condition); |[ ,;:(]+(e\.g\.,?)?$", "", text)
    text = re.sub(r" \([^()]*‘[^()]*\)$", "", text) or text  # "(‘mug’ is an informal term for ‘face’)"
    whole = text.rfind("; ", 20, SHORT + 1)  # not "quantifier; used with ..." after its first word
    if len(text) > SHORT and whole > 0:
        return text[:whole]
    if len(text) <= LONGEST:
        return text
    return text[:text.rfind(" ", 0, LONGEST)].rstrip(" ,;(") + "…"


def abbreviated(word: str, head: str) -> bool:
    """Whether the synset has the word only as "DOE" or "He"."""
    written = [w for w in re.sub(r"\(\w+\)", "", head).split() if w.lower() == word]
    return all(w != word and (w.isupper() or len(w) == 2) for w in written)


def build(source: Path, out: Path = OUT) -> None:
    if hashlib.sha256(source.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("This is not the WordNet 3.0 file the dictionary is built from.")
    archive = zipfile.ZipFile(source)

    def lines(name: str) -> list[str]:
        # The files open with the licence, on lines that start with a space.
        return [line for line in archive.read(f"wordnet/{name}").decode("latin-1").splitlines()
                if line and line[0] != " "]

    counted = {}
    for line in lines("index.sense"):
        key, offset, _number, count = line.split()
        word, rest = key.split("%")
        counted[word, "nvara"[int(rest[0]) - 1], offset] = int(count)

    words: dict[str, list] = {}
    for name, part in PARTS.items():
        synsets = {}
        for line in lines(f"data.{name}"):
            head, gloss = line.split(" | ", 1)
            synsets[head[:8]] = (head + " ", meaning(gloss))
        for line in lines(f"index.{name}"):
            word, _part, senses, *rest = line.split()
            if not WORD.fullmatch(word):
                continue
            # " @i ": one person or place, not a kind of thing.
            offsets = [o for o in rest[-int(senses):] if " @i " not in synsets[o][0]]
            words.setdefault(word, []).extend(
                (COARSE.search(synsets[o][0]) is not None or abbreviated(word, synsets[o][0]), [part, counted.get((word, part, o), 0), synsets[o][1]])
                for o in offsets if (word, synsets[o][1]) not in NOT_THIS)
    kept = {}
    for word, senses in words.items():
        clean = [sense for coarse, sense in senses if not coarse] or [sense for _, sense in senses]
        shown = [s for part in PARTS.values() for s in [x for x in clean if x[0] == part][:SENSES]]
        if shown:
            kept[word] = shown

    files: dict[str, dict] = defaultdict(lambda: {"words": {}, "forms": {}})
    for word, senses in kept.items():
        files[re.sub("[^a-z]", "_", word[:2])]["words"][word] = senses
    for name, part in PARTS.items():
        for line in lines(f"{name}.exc"):
            form, *bases = line.split()
            for base in bases:
                if WORD.fullmatch(form) and base != form and any(sense[0] == part for sense in kept.get(base, [])):
                    file = files[re.sub("[^a-z]", "_", form[:2])]
                    file["words"][base] = kept[base]
                    known = file["forms"].setdefault(form, [])
                    if [base, part] not in known:
                        known.append([base, part])
    for word in NOT_THESE:
        files[word[:2]]["forms"][word] = []

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for name, content in files.items():
        (out / f"{name}.json").write_text(
            json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    (out / "LICENSE.txt").write_bytes(archive.read("wordnet/LICENSE"))
    print(f"{len(kept)} words, {len(files)} files, {sum(f.stat().st_size for f in out.iterdir())} bytes")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    build(Path(sys.argv[1]))
