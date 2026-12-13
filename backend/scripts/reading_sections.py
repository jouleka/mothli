"""Edition-specific printed divisions missed by file boundaries (contents, notes, split headings)."""

import io
import re
import zipfile

from app.ingest.segmentation.epub_segmenter import _ln, _load, _parse, _read

# PG -> (heading, match, number of sections). Reject changed editions instead of
# silently putting e.g. chapter two under chapter one. Never expose plot-bearing titles.
HEADINGS = {
    12: ("h2", r"CHAPTER ([IVX]+)\.", 12),
    18857: ("h2", r"CHAPTER \d+$", 44),
    43: ("h2", r"[A-Z]{2,}", 10),
    135: ("h3", r"CHAPTER ([IVXLC]+)", 365),
    1200: ("h2", r"Chapter (\d+)\.([IVXLCDM]+)", 258),
    3011: ("h2", r"CANTO ([A-Z]+)\.", 6),
    4300: ("h3", r"\[ (\d+) \]", 18),
    6761: ("h2", r"CHAPTER [A-Z]+", 67),
    8419: ("h2", r"\[", 1613),
    50603: ("h3", r"\d+ ", 71),  # never mix the solutions into the cases
    60976: ("h2", r"RIP VAN WINKLE$", 1),
    65238: ("h2", r"\d+ ", 31),
}


def blocks(epub: bytes):
    with zipfile.ZipFile(io.BytesIO(epub)) as archive:
        package = _load(archive)
        for item, linear in package["spine"]:
            if linear == "no":
                continue
            doc = _parse(_read(archive, package["man"][item]["href"]))
            if doc is None:
                raise ValueError("Unreadable EPUB spine item")
            for node in doc.iter():
                if node.get("id") in {"pg-footer", "pg-footer-heading"}:
                    return
                tag = _ln(node.tag)
                if tag == "div" and "pgmonospaced" in (node.get("class") or "").split():
                    tag = "verse"
                if tag in {"h1", "h2", "h3", "p", "verse"}:
                    yield tag, " ".join("".join(node.itertext()).split())


def by_heading(pg: int, epub: bytes) -> list[dict]:
    heading, pattern, count = HEADINGS[pg]
    parts = []
    volume = book = 0
    body = None
    for tag, line in blocks(epub):
        if pg == 135:
            if tag == "h2" and line.startswith("VOLUME "):
                volume, book = volume + 1, 0
            if tag == "h3" and line.startswith("BOOK "):
                book += 1
        if tag == heading and (match := re.match(pattern, line)):
            n = len(parts) + 1
            label = f"Chapter {n}"
            if pg == 12:
                label = f"Chapter {match[1]}"
            elif pg == 135:
                label = f"Vol. {volume}, Book {book}, Ch. {match[1]}"
            elif pg == 1200:
                label = f"Book {match[1]}, Chapter {match[2]}"
            elif pg == 3011:
                label = f"Canto {match[1].title()}"
            elif pg == 4300:
                label = f"Episode {match[1]}"
            elif pg == 8419:
                label = f"{n} · {line.strip('[]')}"
            elif pg == 50603:
                label = f"Case {n}"
            elif pg == 60976:
                label = "The story"
            body = []
            parts.append({"ordinal": n, "label": label, "text": body})
        elif tag == heading or (pg == 50603 and tag == "h2"):
            body = None
        elif body is not None and tag == ("verse" if pg == 3011 else "p") and line:
            body.append(line)
    if len(parts) != count or len({p["label"] for p in parts}) != count:
        raise ValueError(f"PG {pg}: check printed divisions ({len(parts)} found, {count} expected)")
    for part in parts:
        part["text"] = "\n\n".join(part["text"])
        if not part["text"]:
            raise ValueError(f"PG {pg}: empty {part['label']}")
    return parts


# The plays' EPUB spine includes front matter and sometimes an act runs across
# two files. Keep the same numbering as play_cast, even for a scene with no new speaker.
ACTS = {
    2542: [2, 3, 4],
    844: [1, 2, 3],
    3825: [1, 2, 4, 5, 6],
    4093: [1, 2, 3, 4],
    1754: [1, 2, 3, 4],
}
SCENES = {
    1514: [2, 2, 2, 2, 1],
    1523: [3, 7, 5, 3, 4],
    1524: [5, 2, 4, 7, 2],
    1510: [2, 1, 1, 3, 2],
}


def spoken_sections(pg: int, chapters: list[dict], units: str) -> list[dict]:
    from app.book_sections import _roman
    from app.play_cast import _dialogue_begins, _PERSONS_OF_DIALOGUE

    texts = [c["text"] for c in chapters]
    if units in {"book", "part"}:
        start = next(i for i, text in enumerate(texts) if _PERSONS_OF_DIALOGUE.search(text))
        if units == "book":
            # Republic has a separate title and cast file.
            start += 1
        else:
            texts[start] = texts[start][_dialogue_begins(texts[start]) :]
        return [
            {
                "ordinal": i,
                "label": f"Book {_roman(n)}" if units == "book" else f"Part {n}",
                "text": text,
            }
            for n, (i, text) in enumerate(
                [(c["ordinal"], t) for c, t in zip(chapters, texts)][start:], 1
            )
        ]
    if units == "play":
        if pg == 779:  # Doctor Faustus: notes and variants follow the last speech
            texts = texts[:3]
        parts = [("the play", "\n\n".join(texts))]
    elif units == "act":
        starts = [i - 1 for i in ACTS[pg]] + [len(texts)]
        parts = [
            (f"Act {_roman(i)}", "\n\n".join(texts[a:b]))
            for i, (a, b) in enumerate(zip(starts, starts[1:]), 1)
        ]
    else:
        texts = texts[1:]  # contents, dramatis personae
        if pg == 1523:
            texts = texts[:-1]  # separate epilogue
        if pg == 1510:
            last, song = texts[-2:]
            first, second = last.split("SCENE II.", 1)
            texts[-2:] = [first, "SCENE II." + second + "\n" + song]
        labels = [
            f"Act {_roman(i)}, Scene {_roman(j)}"
            for i, count in enumerate(SCENES[pg], 1)
            for j in range(1, count + 1)
        ]
        parts = list(zip(labels, texts, strict=True))
        for label, text in parts:
            if not text.strip().startswith("SCENE " + label.split()[-1] + "."):
                raise ValueError(f"PG {pg}: unexpected scene {label}")
    return [
        {"ordinal": i, "label": label, "text": text} for i, (label, text) in enumerate(parts, 1)
    ]


# Extract short, non-adjacent passages in reading order. Ranking uses only this
# section, never frequency or character importance learned from the whole book.
_NOISE = re.compile(
    r"\[|\]|[{}<>_]|\d{3,}|\.(?:png|jpe?g|gif)|\b(?:gutenberg|copyright|"
    r"illustrations?|transcriber|footnote|chapter|contents|ebook|www|https?)\b",
    re.I,
)
_ACTION = re.compile(
    r"\b(?:asked|told|turned|left|returned|took|went|gave|saw|found|"
    r"brought|called|sent|came|knew|looked|stood|heard|thought|felt|"
    r"decided|answered|began|opened|reached|wrote|walked|met|said)\b",
    re.I,
)


def passages(text: str) -> list[str]:
    from app.book_cast import sentences, _restore

    candidates = []
    source = " ".join(text.split())
    if len(source) < 38:
        return []
    for protected in sentences(text):
        line = _restore(protected)
        if not (42 <= len(line) <= 205 and line[-1] in '.!?”’"'):
            continue
        if _NOISE.search(line) or re.search(r"\b[A-Z]{3,}\b|^[A-Z] [a-z]|\w\d", line):
            continue
        if line.count("“") != line.count("”") or line.count('"') % 2:
            continue
        if not line.lstrip("‘“\"'")[:1].isupper() or line not in source:
            continue
        score = 2 * bool(_ACTION.search(line)) + 3 * bool(re.search(r" [A-Z][a-z]{2,}", line))
        score += int(75 <= len(line) <= 165)
        candidates.append((score, line))
    # At most one passage per third. Short texts (e.g. fables) get one or none.
    size = min(3, len(source) // 2500 + 1, len(candidates))
    output = []
    for i in range(size):
        group = candidates[i * len(candidates) // size : (i + 1) * len(candidates) // size]
        line = max(group, key=lambda pair: pair[0])[1]
        if line not in output and sum(map(len, output)) + len(line) <= len(source) // 3:
            output.append(line)
    if not output:
        # Very short fables, verse, and unpunctuated diary entries. Keep a
        # contiguous phrase, marked as an extract. Skip notes and image debris.
        for paragraph in text.split("\n\n"):
            words = " ".join(paragraph.split()).split()
            while words and (words[0].isupper() or words[0][:1].isdigit()):
                words.pop(0)
            fragment = " ".join(words[: min(22, len(source.split()) // 2)])
            if 26 <= len(fragment) <= 180 and not _NOISE.search(
                re.sub(r"\b180[456]\b", "", fragment)
            ):
                output.append(("…" if not source.startswith(fragment) else "") + fragment + "…")
                break
    # A few entries are fragments of verse or journals with line numbers,
    # dates or manuscript gaps. Take an unbroken stretch without the apparatus.
    if not output:
        for span in re.split(r"\[[^]]*\]|_{2,}|\d{3,}|\n", text):
            line = " ".join(span.split()[:16])
            if 24 <= len(line) <= 165 and not _NOISE.search(line) and not line.isupper():
                output.append(
                    ("…" if not source.startswith(line) else "")
                    + line
                    + ("…" if not source.endswith(line) else "")
                )
                break
    return output


def with_passages(parts: list[dict], cast: list[dict]) -> list[dict]:
    """Build the picker from real divisions, not just places where someone new is named."""
    from app.book_cast import _label

    labels = _label(parts)
    people = {s["chapter"]: s for s in cast}
    out = []
    known = {}
    for part in parts:
        ordinal = part["ordinal"]
        label = labels[ordinal]
        group = people.pop(ordinal, None)
        if group and group["label"] != label:
            raise ValueError(f"Cast mismatch at {label}")
        text = " ".join(part["text"].split())
        words = len(text.split())
        if not group and (label == "the opening pages" or (words < 10 and not part.get("label"))):
            continue
        # Do not offer a bare title or a plate as a finished chapter.
        if not group and words < 20 and (text.isupper() or ".jpg" in text or "left5050" in text):
            continue
        # Literal mentions of already known forms only. A surname may be shared,
        # so this is not evidence that a character was present or spoke.
        here = []
        if known:
            for token in set(re.findall(r"\b[\w’-]+", text)):
                for name, form in known.get(token.split("’")[0], []):
                    if form.search(text):
                        here.append(name)
        cards = group["people"] if group else []
        for person in cards:
            for alias in [person["name"], *person["also"]]:
                if token := re.match(r"[\w’-]+", alias):
                    known.setdefault(token[0].split("’")[0], []).append(
                        (person["name"], re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)"))
                    )
        out.append(
            {
                "chapter": ordinal,
                "label": label,
                "people": cards,
                "words": words,
                "passages": passages(part["text"]),
                **({"mentions": sorted(set(here))} if here else {}),
            }
        )
    if people:
        raise ValueError(f"Missing divisions {list(people)}")
    return out


# Verified boundaries in these editions. Some publishers put an entire catalogue
# in the last chapter file. Trim before finding names as well as before quoting.
BACK_MATTER = {
    # Second transcription of the same poem follows the first in this file.
    14568: "and\n \n The Green Knight:\n \n AN ALLITERATIVE ROMANCE-POEM,",
    7439: "THE ENGLISH FAIRY TALES",
    16713: "Abbot's Puzzle, The,",
    45634: "NOTES AND PARALLELS TO",
    75643: "TRANSCRIBER",
    76541: "TRANSCRIBER",
    1727: "FOOTNOTES:",
    6130: "CONCLUDING NOTE.",
    10007: "Other books by J. Sheridan LeFanu",
    53154: "THE END.",
    57426: "By INGERSOLL LOCKWOOD",
    33644: "About the Author Donald A. Wollheim",
    76689: "THE END “The Books",
    42681: "THE END A BOOK FOR EVERY FAMILY",
    53416: "[THE END.]",
    76222: "DUCKWORTH'S FICTION.",
    40361: "THE END PRINTED AT",
    76358: "LATEST FICTION",
    78040: "APPENDIX",
    38311: "THE END TRANSCRIBER",
    69087: "THE END",
    76409: "THE END",
    76914: "THE END.",
}


def story_only(pg: int, sections: list[dict]) -> list[dict]:
    marker = BACK_MATTER.get(pg)
    if not marker:
        return sections
    for i in reversed(range(len(sections))):
        part = sections[i]
        start = part["text"].rfind(marker)
        if start < 0:
            continue
        kept = sections[:i]
        if before := part["text"][:start].strip():
            kept.append({**part, "text": before})
        if kept:
            return kept
    raise ValueError(f"PG {pg}: check the end of the story")


# Capitalisation in the expedition journals regularly makes words like "Ice",
# "Snow" and "Side" look like people. Retain selected, attested names only.
JOURNAL_NAMES = frozenset(
    {
        "Capt. Lewis",
        "Capt. William Clark",
        "John Shields",
        "George Drewyer",
        "Sergeant Floyd",
        "Colter",
        "Pryor",
        "Charbono",
        "York",
        "Bratton",
        "Windsor",
        "Cruzatte",
        "Goodrich",
        "Willard",
        "Gass",
        "McNeal",
        "Collins",
        "Ordway",
        "Gibson",
        "Werner",
        "Dr. Rush",
        "Joseph Field",
        "Labiche",
        "Reubin Field",
        "Yellept",
        "Cutnose",
        "Hohastillpilp",
        "Whitehouse",
        "Mr. Jefferson",
        "Mr. Peter Chouteau",
        "Mr. Andrew Ellicott",
        "Mr. Robert Smith",
        "Mr. Charles Tayon",
        "Mr. Chaboilleiz",
        "Mr. La Rocque",
        "Mr. McTavish",
        "Mr. George Bunch",
        "Mr. Tousent Chabono",
        "Mr. James Airs",
    }
)


def journal_cast(cast: list[dict]) -> list[dict]:
    out = []
    for section in cast:
        cards = [p for p in section["people"] if p["name"] in JOURNAL_NAMES]
        if cards:
            out.append({**section, "people": cards})
    return out
