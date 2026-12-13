"""Build public reading plans from a selected list of PG numbers and cached no-image EPUBs.

Run from backend with python -m scripts.build_reading_plans. Use the generated EPUB mirror,
not web crawling. No catalogue synopsis or inferred chapter number is used. These plans are
separate from the hand-reviewed blurbs used for recommendations in the signed-in reader.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from pathlib import Path

from app.classics import GENRES, _rows
from app.ingest.extraction.chapter_text import _body_el
from app.ingest.segmentation.epub_segmenter import (
    _load, _parse, _preflight_zip, _read, _validate_archive, _validate_encryption,
)
from scripts.build_book_pages import display_title, slug_of

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path.home() / ".cache/mothli-book-pages"
OUT = ROOT / "frontend/src/public/library"
MOTIFS = OUT / "motifs.json"
NUMBERS = Path(__file__).with_suffix(".txt")


def edition_text(path: Path) -> str:
    """Take all linear text in spine order, including notes, never the PG licence."""
    _preflight_zip(str(path))
    pages = []
    with zipfile.ZipFile(path) as zf:
        _validate_archive(zf)
        _validate_encryption(zf)
        info = _load(zf)
        for item, linear in info["spine"]:
            if linear == "no":
                continue
            page = _parse(_read(zf, info["man"][item]["href"]))
            if page is None:
                raise ValueError(f"Unreadable document in {path.name}")
            body = _body_el(page)
            for node in body.xpath('.//*[@id="pg-header" or @id="pg-footer"]'):
                node.getparent().remove(node)
            pages.append("".join(body.itertext()))
    text = " ".join(" ".join(pages).split())
    text = re.split(r"\*\*\* END OF (?:THIS|THE) PROJECT GUTENBERG", text, maxsplit=1, flags=re.I)[0].strip()
    if not text or re.search(r"(?:START|END) OF (?:THE|THIS) PROJECT GUTENBERG|FULL PROJECT GUTENBERG LICENSE", text, re.I):
        raise ValueError(f"Check text boundaries for {path.name}")
    return text


# Plain text only. Skip headings, illustration references, notes, index debris and incomplete dialogue.
NOISE = re.compile(
    r"\b(?:illustration|figure|fig|gutenberg|edition|copyright|editor|translator|transcriber|"
    r"chapter|page|volume|printed|publisher|published|appendix|footnote|contents|preface|"
    r"print|london press|index|plates?|jpg|png|gif|www|http|isbn|ebooks?|reprinted|"
    r"nigg\w*|negro\w*|slave\w*|savage\w*|porn\w*|sexual\w*|rape\w*|suicid\w*|"
    r"pistol\w*|gun\w*|rifle\w*|weapon\w*)\b|[<>{}_\\\[\]@*]|\.\.\.|\d{2}", re.I
)
TOKEN = re.compile(r"[a-z]+")
FALLBACK = ["notice", "soundtrack", "pace", "reader", "retell"]


def excerpt(words: list[str], bank: dict, used: set[str], number: int) -> tuple[str, str]:
    source = " ".join(words)
    # Rotate the focus across the corpus. Prefer concrete images and emotions to
    # common verbs, but never pick a topic that is absent from the selected line.
    seed = int(hashlib.sha256(source.encode()).hexdigest()[:8], 16)
    choices = []
    for index, line in enumerate(re.split(r"(?<=[.!?])\s+", source)[1:-1]):
        if not 48 <= len(line) <= 182 or not line[0].isupper() or NOISE.search(line):
            continue
        if re.search(r"\b[A-Z]{3,}\b|^[A-Z] |\b(?:Dr|Mr|Mrs|Ms|St|Rev|Capt)\.$", line):
            continue
        if line.count("“") != line.count("”") or line.count('"') % 2:
            continue
        for key in set(re.findall(r"(?<![\w-])[a-z]+(?![\w-])", line.lower())).intersection(bank).difference(used, FALLBACK):
            priority = (bank[key] - seed) % len(bank)
            score = (int(bank[key] >= bank["never"]), priority, abs(len(line) - 106), index, key)
            choices.append((score, line, key))
    if choices:
        _, line, key = min(choices)
        used.add(key)
        return line, key
    # Verse and very short works may have no free-standing sentence in this interval.
    for size in (18, 12, 8):
        for start in range(len(words) // 3, len(words) - size):
            line = " ".join(words[start:start + size])
            if not NOISE.search(line) and len(line) < 180 and not re.search(r"\b[A-Z]{3,}\b", line):
                return "…" + line + "…", FALLBACK[number]
    raise ValueError("No usable excerpt")


def analyse(text: str, questions: dict[str, str]) -> tuple[int, list]:
    words = text.split()
    count = len(words)
    intervals = 5 if count >= 4500 else 3 if count >= 1700 else 1
    bank = {k: i for i, k in enumerate(questions)}
    used: set[str] = set()
    stops = []
    frequencies = Counter(TOKEN.findall(text.lower()))
    for n in range(intervals):
        start = count * n // intervals
        end = count * (n + 1) // intervals
        line, key = excerpt(words[start:end], bank, used, n)
        if line.strip("…") not in " ".join(words[start:end]):
            raise ValueError("Excerpt outside its interval")
        stops.append([end, line, key, frequencies[key] if key not in FALLBACK else 0])
    return count, stops


def build(read=edition_text):
    questions = json.loads(MOTIFS.read_text())
    catalog = {r.pg: r for r in _rows()}
    items = []
    for pg in map(int, NUMBERS.read_text().split()):
        row = catalog[pg]
        if row.language != "en" or not row.died or row.died >= 1956:
            raise ValueError(f"Check edition {pg}")
        try:
            size, stops = analyse(read(CACHE / f"pg{pg}.epub"), questions)
        except ValueError as exc:
            raise ValueError(f"PG {pg}: {exc}") from exc
        title = row.title.replace(" : $b ", ": ")
        # Use Conrad's American title in public lists. The source retains the British title.
        if pg == 17731:
            title = "The Children of the Sea"
        query = "Narcissus Conrad" if pg == 17731 else row.title.replace(" : $b ", " ")
        items.append({
            **({"query": query} if query != title else {}),
            "pg": pg, "slug": slug_of(title) or str(pg), "title": display_title(title),
            "author": row.author, "genres": [GENRES[g] for g in GENRES if g in row.genres],
            "words": size, "stops": stops,
        })
    if len({b["slug"] for b in items}) != len(items) or len({b["pg"] for b in items}) != len(items):
        raise ValueError("Non-unique public reading plan")
    (OUT / "readingPlans.json").write_text("[\n" + ",\n".join(
        json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in items
    ) + "\n]\n")


if __name__ == "__main__":
    build()
