"""Rebuild the English dictionary the reader looks words up in (``frontend/public/assets/dictionary/en-1``).

    python scripts/build_dictionary.py <wordnet.zip>

``wordnet.zip`` is Princeton WordNet 3.0 as NLTK packages it
(https://github.com/nltk/nltk_data, packages/corpora/wordnet.zip), refused unless its SHA-256 is the one
below. Nothing is fetched. The same file always gives the same bytes. Run by hand; the build only
copies the files. Changed data goes in a new folder (en-2, here and in ``dictionary.ts``): browsers
keep what is under /assets/ for a year (ADR 0067).

One file for each first two letters (anything but a-z is ``_``):
``{"words": {word: [[part of speech, weight, meaning], ...]}, "forms": {irregular form: [[word, part of speech], ...]}}``.
The heavier meaning is shown first (``FIRST``); a weight of 0 is a meaning WordNet never met in its texts.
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
# "Rose" is a flower too, not only three ways to rise: the commonest meaning of each part of speech
# weighs its count times this, more than any count, and the others weigh their count.
FIRST = 20_000
SHORT = 80  # characters: a longer meaning keeps only the whole clauses that fit
LONGEST = 120  # and one with no such clause is cut at a word here
WORD = re.compile(r"[a-z][a-z'-]+")
# Grammar, not vocabulary: pronouns, determiners, prepositions, conjunctions, modal verbs and "be".
# WordNet knows most of them only as something else ("his": plural of hi, "might": strength). Not
# listed: those it has nothing for ("them") and those it reads as a reader does ("before", "while").
# "Thing" is here for WordNet's answer, "a special situation". Each is still found as the base of
# another word ("mines", "willed").
NOT_THESE = set("""
he her his it its me mine none nobody or thee thou thine thy us whatever whatsoever who aught thing things tis em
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
# Met once or twice as words, but names to nearly every reader: counted as never met, so "John" with a
# capital shows nothing.
NAMES = {"john", "maria"}
# WordNet lists these as comparatives ("offer": more off). They are words of their own.
NOT_COMPARATIVES = {"dryer", "flatter", "offer", "squatter"}
# Never shown: what WordNet labels an obscenity or an ethnic slur, or words as one.
COARSE = re.compile(
    r" ;u (?:07124340|06718862) n |ethnic slur|(?:term is regarded as|now considered) offensive"
    r"|\(slang\) an? (?:disparaging|derogatory)"
    r"|(?:obscene|vulgar|offensive)(?: and \w+)?(?: British)? (?:terms?|names?|slang|words? for)\b", re.IGNORECASE)
# Of meanings counted alike, these come last ("erection").
SEXUAL = re.compile(r"sexual|penis|genital|vagina|prostitut|copulat|erotic", re.IGNORECASE)
# One key for the spellings of a word ("colour", "color"), compared only within one synset.
SPELLINGS = [(re.compile(old), new) for old, new in (
    ("[-']", ""), ("grey", "gray"), ("gaol", "jail"), ("shew", "show"), ("plough", "plow"), ("xion", "ction"), ("sce", "ske"),
    ("[ao]e", "e"), ("our", "or"), ("ou", "o"), ("ogue", "og"), ("mme", "m"), ("que", "ck"), (r"(.)\1", r"\1"),
    ("^en", "in"), ("tre(?=[sd]?$)", "ter"), ("dgem", "dgm"), ("[cz]", "s"), ("y", "i"))]


def meaning(gloss: str) -> str:
    """The definition without its examples and usage notes, kept short."""
    text = re.sub(r"`([^`']*)'", r"‘\1’", re.split(r'[;:]? ?"', gloss.strip())[0].strip())
    text = text.replace("'", "’").replace("_", " ").replace("( ", "(")
    text = re.sub(r" \([^()]*‘[^()]*\)$", "", text) or text  # "(‘mug’ is an informal term for ‘face’)"
    text = re.sub(r"^((?:primarily )?\w+ sense|with reference to action or condition); |[ ,;:(]+(e\.g\.,?)?$", "", text)
    whole = text.rfind("; ", 20, SHORT + 1)  # not "quantifier; used with ..." after its first word
    if len(text) > SHORT and whole > 0:
        return text[:whole]
    if len(text) <= LONGEST:
        return text
    return text[:text.rfind(" ", 0, LONGEST)].rstrip(" ,;(") + "…"


def spelling(word: str) -> str:
    for old, new in SPELLINGS:
        word = old.sub(new, word)
    return word


def abbreviated(word: str, written: list[str]) -> bool:
    """Whether the synset has the word only as "DOE" (a department, not a deer) or "He"."""
    written = [w for w in written if w.lower() == word]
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

    irregular = {name: [line.split() for line in lines(f"{name}.exc") if line.split()[0] not in NOT_COMPARATIVES]
                 for name in PARTS}
    # "Felt" is a cloth WordNet never counted, which the commoner "feel" would hide.
    hidden = {form for forms in irregular.values() for form, *_ in forms if not form.endswith("ed")}

    words: dict[str, list] = defaultdict(list)
    for name, part in PARTS.items():
        synsets = {}
        for line in lines(f"data.{name}"):
            head, gloss = line.split(" | ", 1)
            fields = head.split()
            written = [re.sub(r"\(\w+\)$", "", w) for w in fields[4:4 + 2 * int(fields[3], 16):2]]
            # " @i ": one person or place, not a kind of thing. The moon, written small, stays.
            single = " @i " in head and not any(re.fullmatch(WORD, w) for w in written)
            if not single and not COARSE.search(f"{head} {gloss.split(chr(34))[0]}"):
                synsets[fields[0]] = (written, meaning(gloss))
        for line in lines(f"index.{name}"):
            word, _part, senses, *rest = line.split()
            if not WORD.fullmatch(word):
                continue
            found = []
            for offset in rest[-int(senses):]:
                written, text = synsets.get(offset, ([], ""))
                if not text or text.lower() == word or (word, text) in NOT_THIS or abbreviated(word, written):
                    continue
                # Its texts are American: "colour" counts as often as "color".
                count = 0 if word in NAMES else max(
                    counted.get((w.lower(), part, offset), 0) for w in written if spelling(w.lower()) == spelling(word))
                found.append((count, not SEXUAL.search(text), text))
            found.sort(key=lambda sense: sense[:2], reverse=True)
            for place, (count, plain, text) in enumerate(found[:SENSES]):
                weight = count if place else count * FIRST or (FIRST - 1 if word in hidden else 0)
                words[word].append((weight, plain, place == 0, [part, weight, text]))
    kept = {word: [sense for *_, sense in sorted(senses, key=lambda sense: sense[:3], reverse=True)]
            for word, senses in words.items()}

    files: dict[str, dict] = defaultdict(lambda: {"words": {}, "forms": {}})
    for word, senses in kept.items():
        files[re.sub("[^a-z]", "_", word[:2])]["words"][word] = senses
    for name, part in PARTS.items():
        for form, *bases in irregular[name]:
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
