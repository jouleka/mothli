"""Rebuild the data behind the free-library book pages (``/library/<slug>``, frontend/src/public/library).

    python scripts/build_book_pages.py [--limit 300] [--workers 4] [--cache ~/.cache/mothli-book-pages] [--cached-only]

Which books: the free library's English books whose Project Gutenberg summary the owner has read and
judged spoiler-free (``app/classics_reviewed.tsv``, "clean"), one edition a work, most read first.
Only public-domain books are in the catalogue at all, so nothing here is about a book still in
copyright.

For each: its EPUB from Project Gutenberg's mirror (the no-images edition: the same text as the
one the free library gives a reader, a tenth of the size, without the cover and title pages the
illustrated one adds as parts of its own; kept in ``--cache`` so a second run fetches nothing), cut
into chapters by Mothli's own splitter (``chapter_texts``), and the who's who by chapter from the
book's own text (``app.book_cast``: no model, nothing from after the chapter it is listed under;
chapters named by the book's own headings). A book is kept when at least ``MIN_PEOPLE`` people are found over at least two chapters. Its cover
is written as a small WebP to ``frontend/public/book-covers/<number>.webp`` (Project Gutenberg's
cover, the same one the free library shows). Its catalogue record (``pg<number>.rdf``, also cached)
adds what the author and collection pages are built from: each author with their birth and death
years, and the book's subject headings and Project Gutenberg bookshelves.

Writes one JSON file a book to ``frontend/src/public/library/classics/`` and removes the files of books
no longer kept (only on a run without ``--limit``). Run by hand when the catalogue or the cast rules
change; the build only reads the files.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.book_cast import _label_by_files, cast_by_chapter, conflicting  # noqa: E402
from app.book_sections import _roman, divisions, files_spanning, numbered_contents_sections, spanning  # noqa: E402
from app.play_cast import dialogue_cast, play_cast  # noqa: E402
from app.classics import GENRES, _rows, title_key  # noqa: E402
from app.ingest.segmentation.epub_segmenter import _ln, _load, _parse, _read  # noqa: E402
from app.ingest.extraction.chapter_text import chapter_texts  # noqa: E402
from scripts.reading_sections import HEADINGS, by_heading, journal_cast, spoken_sections, story_only, with_passages  # noqa: E402
from scripts.build_classics_catalog import NS, squash, year_of  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
REVIEWED = ROOT / "backend" / "app" / "classics_reviewed.tsv"
OUT = ROOT / "frontend" / "src" / "public" / "library" / "classics"
COVERS = ROOT / "frontend" / "public" / "book-covers"
EPUB_URL = "https://gutenberg.pglaf.org/cache/epub/{pg}/pg{pg}.epub"
COVER_URL = "https://gutenberg.pglaf.org/cache/epub/{pg}/pg{pg}.cover.medium.jpg"
RECORD_URL = "https://gutenberg.pglaf.org/cache/epub/{pg}/pg{pg}.rdf"
USER_AGENT = "Mothli book pages (one-off catalogue build)"
MAX_EPUB_BYTES = 40 * 1024 * 1024
MIN_PEOPLE = 5
MAX_TEXT_KB = 4500
# Kinds of book that have a cast to follow, read as novels and stories.
STORIES = frozenset("adventure romance mystery scifi horror historical humour children stories myths western".split())
# Books whose only genre is "classics" are novels too (Great Expectations, Ulysses, Don Quixote), but
# for these two, which are not.
NOT_STORIES = frozenset({
    63469,  # Washington Confidential (1951), an exposé
    10,     # the King James Bible
    3600,   # Montaigne's Essays
})
# Novels catalogued only under another heading.
NOVELS = frozenset({2500, 75011})  # Siddhartha (philosophy), All Quiet on the Western Front (history)
# Plays: read by their own speaker labels and act and scene headings (app.play_cast).
PLAYS = frozenset({"plays"})
# Books of ideas: only a dialogue with its own list of persons has a cast (Plato's); the rest are left out.
IDEAS = frozenset("philosophy essays".split())
# A book of several plays: each should have its own page, not one for all of them.
SEVERAL_PLAYS = re.compile(r"(?i)^plays\b|\bplays (of|by)\b|\bsecond series\b")
# Books the section check catches that can't be cut cleanly, and why: left out rather than shipped
# with a section that spans two of the book's own divisions. Any other book the check catches stops
# the build.
LEFT_OUT: dict[int, str] = {
    60316: "The Bakhtyār Nāma: a frame tale whose stories are numbered inside chapters with headings missing; one section would hold most of the book",
    69566: "The Egyptian Book of the Dead: chapter headings are missing in several places and the files don't say where they fall",
    24869: "The Rámáyan of Válmíki: cantos inside books with no heading to tell them apart in the text; its files run cantos together",
    42389: "The Pirate: two volumes, both numbered from Chapter I, with only an \"END OF VOL. I.\" line between them",
    18947: "The Younger Edda: several works in one volume, each numbered from Chapter I under headings that aren't numbered",
    23634: "Italian Popular Tales: chapters restart under unnumbered headings, and its files run chapters together",
    76352: "The World Below: Book I's chapters have no headings in this edition, so they can't be told from Book II's",
    50742: "The Story of Beowulf (prose): two section headings are missing and the files don't say where they fall",
    66583: "The Magic of Jewels and Charms: its files run chapters together and its own headings don't number them in order",
    36034: "White Nights and Other Stories: several stories, each numbered from Chapter I, with a heading missing so one section would hold most of the book",
    36223: "The Boy with Wings: its first two chapters have no heading in this edition, and its files hold several chapters each",
    22373: "Russian Fairy Tales: its first chapter has no heading, and its files run chapters together",
    70652: "At the Mountains of Madness: its first two chapters have no heading in this edition, and its three files hold several chapters each",
}
# Reviewed against the text of these editions. An allusion in one novel may be a character
# in another (for example King Arthur), so do not put these in the general name filter.
CAST_EXCLUSIONS = {
    5199: frozenset({"Ice"}),
    84: frozenset({"King Arthur", "Sir Isaac Newton", "Werter", "Arabian"}),
    25344: frozenset({"King James", "Sir Thomas Overbury", "Sir Kenelm Digby", "Doctor Forman",
                      "Quakers", "Puritan", "Puritans", "Thou", "Lord Mayor", "Isaac Johnson"}),
}
# Two editions of one work: the one cut cleanly by its own headings is kept. A page that goes needs
# a redirect in deploy/Caddyfile, or the build stops.
CADDYFILE = ROOT / "deploy" / "Caddyfile"
COLLECTED = re.compile(r"(?i)\b(complete|collected) (works|plays|poems|novels|stories)\b|\bworks of\b")
_SMALL = frozenset("a an and as at but by for from in into nor of on or the to with".split())


def display_title(title: str) -> str:
    """"The strange case of Dr. Jekyll and Mr. Hyde" -> "The Strange Case of Dr. Jekyll and Mr. Hyde"."""
    words = title.split(" ")
    return " ".join(word if (index and word.lower() in _SMALL) or not word[:1].islower() else word[:1].upper() + word[1:]
                    for index, word in enumerate(words))
COVER_WIDTH = 240


def clean_numbers(path: Path = REVIEWED) -> set[int]:
    numbers = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            number, verdict, *_ = line.split("\t") + [""]
            if verdict.strip() == "clean":
                numbers.add(int(number))
    return numbers


def short_title(title: str) -> str:
    """"Frankenstein; or, The modern Prometheus" -> "Frankenstein"."""
    short = re.split(r";\s*or,?\s|:\s|;\s|\s—\s|\s-\s", title, maxsplit=1)[0]
    short = re.sub(r"\s+", " ", short).strip().rstrip(".,;:")
    short = re.sub(r"(?i)[,\s—-]+(complete|unabridged)$", "", short)
    return short or title


def slug_of(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    plain = re.sub(r"[’']", "", plain.lower())
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:80].rstrip("-")


def kind_of(row) -> str | None:
    """How a book's cast is read: "novel", "play", "ideas" (only as a dialogue with its own list of
    persons: headings such as "PROOF" or "COROLLARY" must never pass for speakers), or None."""
    genres = set(row.genres)
    if row.pg in NOT_STORIES:
        return None
    if genres & PLAYS:
        return "play"
    # A book of ideas is a story only with a plain story genre: "myths" or "romance" beside
    # "philosophy" is the Bhagavad Gita or a book of letters, not a novel.
    stories = genres & STORIES - ({"myths", "romance"} if genres & (IDEAS | {"biography"}) else set())
    if stories or row.pg in NOVELS or (genres and genres <= {"classics"}):
        return "novel"
    if genres & IDEAS:
        return "ideas"  # a dialogue with its own list of persons, or left out
    return None


def published_numbers() -> set[int]:
    """The books that already have a page: kept whatever the rules now say, so no address stops working."""
    return {json.loads(file.read_text(encoding="utf-8"))["pg"] for file in OUT.glob("*.json")}


def work_of(title: str, author: str) -> str:
    """What two editions of one work share: the first author and the title's first words ("A
    Christmas Carol" and "A Christmas Carol in Prose" are one work; ``same_work`` compares them)."""
    return f"{slug_of(author.split(',')[0])}/{slug_of(short_title(title))}"


def same_work(a: str, b: str) -> bool:
    author_a, title_a = a.split("/", 1)
    author_b, title_b = b.split("/", 1)
    if author_a != author_b or not author_a:
        return False
    words_a, words_b = title_a.split("-"), title_b.split("-")
    shorter, longer = sorted((words_a, words_b), key=len)
    return len(shorter) >= 2 and longer[:len(shorter)] == shorter


def candidates(limit: int | None) -> list[dict]:
    """The books to try, most read first: English, judged clean, one edition a work."""
    clean = clean_numbers()
    published = published_numbers()
    seen, out = set(), []
    for row in _rows():
        if row.pg not in clean or row.language != "en":
            continue
        kind = kind_of(row) or ("novel" if row.pg in published else None)
        if kind is None:
            continue  # history, science, poetry, letters: no cast of characters to follow
        if COLLECTED.search(row.title) or SEVERAL_PLAYS.search(row.title) or row.kb > MAX_TEXT_KB:
            continue  # a whole shelf in one file: no one cast to list
        work = (title_key(row.title), (row.author or "").lower())
        if work in seen:
            continue
        seen.add(work)
        out.append({"pg": row.pg, "work": work_of(row.title, row.author or ""), "kind": kind, "title": row.title, "author": row.author or "", "blurb": row.blurb,
                    "genres": [label for genre, label in GENRES.items() if genre in row.genres],
                    "minutes": round(row.kb * 1024 / 6 / 250) if row.kb else None})
        if limit and len(out) >= limit:
            break
    return out


class Missing(Exception):
    """The mirror has no such file (404): not asked for again."""


def _get(client: httpx.Client, url: str, limit: int) -> bytes | None:
    """The whole file, resuming where a stalled download stopped (the mirror often stalls)."""
    body = bytearray()
    for attempt in range(8):
        headers = {"range": f"bytes={len(body)}-"} if body else {}
        try:
            with client.stream("GET", url, headers=headers) as response:
                if response.status_code == 404:
                    raise Missing(url)
                if body and response.status_code != 206:
                    body.clear()  # the server ignored the range: start again
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        return None
                return bytes(body)
        except httpx.HTTPError:
            time.sleep(min(30, 3 * (attempt + 1)))
    return None


def fetch(client: httpx.Client | None, cache: Path, pg: int) -> tuple[bytes | None, bytes | None]:
    """The book's EPUB and cover, from the cache or the mirror."""
    found = []
    for name, url, limit in ((f"pg{pg}.epub", EPUB_URL, MAX_EPUB_BYTES), (f"pg{pg}.cover.jpg", COVER_URL, 2_000_000)):
        path = cache / name
        missing = cache / f"{name}.missing"
        if path.exists():
            found.append(path.read_bytes())
            continue
        if missing.exists() or client is None:
            found.append(None)
            continue
        try:
            blob = _get(client, url.format(pg=pg), limit)
        except Missing:
            missing.touch()
            blob = None
        if blob is not None:
            path.write_bytes(blob)
        found.append(blob)
    return found[0], found[1]


# What Project Gutenberg's catalogue writes after a name that is not part of the name a reader
# knows: a rank ("Tolstoy, Leo, graf"), a form of address ("Mrs."), or when they were active.
# Suffixes that tell people apart ("fils", "Jr.") are kept.
NAME_TITLES = frozenset("graf count countess baron baroness sir lady lord viscount marquis earl mrs. mr. miss".split())
NOT_NAME = re.compile(r"(?i)^(active|fl\.|approximately|ca\.|\d)")
# Not a person: a book with no named author has no author page.
NO_AUTHOR = frozenset({"anonymous", "unknown", "various"})
# Library of Congress class letters, kept beside the subjects: PR English, PS American, PG Slavic...
LOC_CLASS = re.compile(r"[A-Z]{1,2}")


def fetch_record(client: httpx.Client | None, cache: Path, pg: int) -> bytes | None:
    """The book's catalogue record (Project Gutenberg's RDF), from the cache or the mirror."""
    path = cache / f"pg{pg}.rdf"
    missing = cache / f"pg{pg}.rdf.missing"
    if path.exists():
        return path.read_bytes()
    if missing.exists() or client is None:
        return None
    try:
        blob = _get(client, RECORD_URL.format(pg=pg), 4_000_000)
    except Missing:
        missing.touch()
        return None
    if blob is not None:
        path.write_bytes(blob)
    return blob


def author_name(raw: str) -> str:
    """"Tolstoy, Leo, graf" -> "Leo Tolstoy"; "Dumas, Alexandre, fils" -> "Alexandre Dumas, fils";
    "Chrétien, de Troyes, active 12th century" -> "Chrétien de Troyes"."""
    parts = [part.strip() for part in squash(re.sub(r"\([^)]*\)", "", raw or "")).split(",")]
    parts = [part for part in parts if part and part.lower() not in NAME_TITLES and not NOT_NAME.match(part)]
    if len(parts) <= 1:
        return parts[0] if parts else ""
    last, rest, *suffix = parts
    # A name that goes on with a particle ("de Troyes") is said in the catalogue's order.
    full = f"{last} {rest}" if rest[:1].islower() else f"{rest} {last}"
    return ", ".join([full, *suffix])


def record_facts(blob: bytes | None) -> dict:
    """From the catalogue record: the authors (not translators or editors) with their years and
    Project Gutenberg's number for them, the subject headings, the class letters and the bookshelves.
    Nothing when there is no record, so a page never claims what the catalogue doesn't say."""
    if not blob:
        return {}
    try:
        ebook = ET.fromstring(blob).find("pgterms:ebook", NS)
    except ET.ParseError:
        return {}
    if ebook is None:
        return {}
    authors = []
    for agent in ebook.findall("dcterms:creator/pgterms:agent", NS):
        name = author_name(agent.findtext("pgterms:name", "", NS))
        number = re.search(r"agents/(\d+)$", agent.get(f"{{{NS['rdf']}}}about", ""))
        if name and name.lower() not in NO_AUTHOR and all(author["name"] != name for author in authors):
            authors.append({"name": name, "born": year_of(agent.findtext("pgterms:birthdate", "", NS)),
                            "died": year_of(agent.findtext("pgterms:deathdate", "", NS)),
                            "gutenberg": int(number.group(1)) if number else None})
    headings = [squash(node.text or "") for node in ebook.findall("dcterms:subject//rdf:value", NS)]
    shelves = [squash(node.text or "").removeprefix("Category: ") for node in ebook.findall("pgterms:bookshelf//rdf:value", NS)]
    return {"authors": authors,
            "subjects": sorted({heading for heading in headings if heading and not LOC_CLASS.fullmatch(heading)}),
            "loc_class": sorted({heading for heading in headings if LOC_CLASS.fullmatch(heading)}),
            "shelves": sorted({shelf for shelf in shelves if shelf})}


def write_cover(pg: int, blob: bytes | None) -> bool:
    target = COVERS / f"{pg}.webp"
    if target.exists():
        return True
    if not blob:
        return False
    from PIL import Image

    try:
        with Image.open(io.BytesIO(blob)) as image:
            image = image.convert("RGB")
            height = round(image.height * COVER_WIDTH / image.width)
            image.resize((COVER_WIDTH, height), Image.LANCZOS).save(target, "WEBP", quality=68, method=6)
        return True
    except Exception:  # a broken picture: the page shows the cloth cover instead
        return False


# These editions have unambiguous printed XHTML headings. A chapter can span files,
# or share the last file with the licence. Verify the entire sequence before using it.
PRINTED_HEADINGS = {
    58866: ("h2", [str(n) for n in range(1, 29)]),  # The Murder on the Links
    3623: ("h3", [_roman(n) + "." for n in range(1, 70)]),  # The Golden Bough
}

# The first line of the story after the illustrated contents, title or editorial pages.
# Match the text instead of assuming that EPUB front matter has a fixed number of files.
STORY_STARTS = {
    78126: "PROLOGUE A Letter from the Splendour",  # past the dedication and papyrus contents
    14522: "I When Mr. Hiram B. Otis",              # The Canterville Ghost
    78057: "“Don Hartley!” The little blonde",      # The Vidiot (a single short story)
    78055: "Had Lynne Fenlay been less proud",      # The White Rain Came
    236: "Mowgli’s Brothers Now Rann the Kite",     # The Jungle Book
}


def printed_chapters(epub: bytes, heading_tag: str, numbers: list[str]) -> list[dict]:
    sections = []
    paragraphs: list[str] = []
    numeral = re.compile(r"[IVXLCDM]+\." if numbers[0].endswith(".") else r"\d+")
    reached_footer = False
    with zipfile.ZipFile(io.BytesIO(epub)) as archive:
        package = _load(archive)
        for item, linear in package["spine"]:
            if reached_footer:
                break
            if linear == "no":
                continue
            doc = _parse(_read(archive, package["man"][item]["href"]))
            if doc is None:
                return []
            for node in doc.iter():
                if node.get("id") in {"pg-footer", "pg-footer-heading"}:
                    reached_footer = True
                    break
                tag = _ln(node.tag)
                if tag == heading_tag:
                    words = " ".join(node.itertext()).split()
                    if not words or not numeral.fullmatch(words[0]):
                        continue
                    index = len(sections)
                    if index >= len(numbers) or words[0] != numbers[index]:
                        return []
                    paragraphs = []
                    sections.append({"ordinal": index + 1, "label": f"Chapter {words[0].rstrip('.')}",
                                     "paragraphs": paragraphs})
                elif sections and tag == "p":
                    line = "".join(node.itertext()).strip()
                    if line:
                        paragraphs.append(line)
    if len(sections) != len(numbers) or any(not s["paragraphs"] for s in sections):
        return []
    for section in sections:
        section["text"] = "\n\n".join(section.pop("paragraphs"))
    return sections


def build(book: dict, client: httpx.Client | None, cache: Path) -> dict | None:
    epub, cover = fetch(client, cache, book["pg"])
    if not epub:
        if client is not None:
            print(f"  {book['pg']}: no EPUB", flush=True)
        return None
    try:
        chapters = chapter_texts(epub, f"pg{book['pg']}")
    except Exception as exc:  # noqa: BLE001 - one bad book must not stop the run
        print(f"  {book['pg']}: could not be read ({type(exc).__name__})", flush=True)
        return None
    chapters = [chapter for chapter in chapters if chapter.get("text")]
    first_line = STORY_STARTS.get(book["pg"])
    if first_line:
        starts = [i for i, c in enumerate(chapters) if " ".join(c["text"].split()).startswith(first_line)]
        if len(starts) != 1:
            return {"pg": book["pg"], "problems": ["reviewed opening is missing or ambiguous"]}
        chapters = [{**c, "ordinal": n} for n, c in enumerate(chapters[starts[0]:], 1)]
    # Exclude the separate publisher catalogue and the notes on the life of Aesop.
    end = {78126: "PUBLICATIONS OF", 21: "FOOTNOTES"}.get(book["pg"])
    if end:
        if not chapters[-1]["text"].strip().startswith(end):
            return {"pg": book["pg"], "problems": ["reviewed closing is missing"]}
        chapters = chapters[:-1]
    kind, extra = book.pop("kind"), {}
    if kind in ("play", "ideas"):
        found = dialogue_cast(chapters) or (play_cast(chapters) if kind == "play" else None)
        if not found:
            print(f"  {book['pg']}: no speakers or persons to list, left out", flush=True)
            return None
        cast, units = found
        extra = {"kind": "dialogue" if units in ("book", "part") else "play", "units": units}
        problems = names_check(cast, None)
        if problems:
            return {"pg": book["pg"], "problems": problems}
        if extra["kind"] == "dialogue":
            parts = [{**chapter, "label": f"part {chapter['ordinal']}"} for chapter in chapters]
            problems = spanning(parts)
            if problems:
                return {"pg": book["pg"], "problems": problems}
    else:
        # Where the EPUB splits each heading in two, match the printed contents against
        # the body first. Otherwise cut at the book's own headings as usual.
        if book["pg"] in HEADINGS:
            sections = by_heading(book["pg"], epub)
        elif book["pg"] in PRINTED_HEADINGS:
            sections = printed_chapters(epub, *PRINTED_HEADINGS[book["pg"]])
            if not sections:
                return {"pg": book["pg"], "problems": ["printed chapter headings incomplete or out of order"]}
        else:
            sections = numbered_contents_sections(chapters)
        if book["pg"] == 25344 and len(sections or []) != 24:
            return {"pg": book["pg"], "problems": ["printed contents no longer match the 24 chapter headings"]}
        problems = []
        if sections is None:
            sections, problems = divisions(chapters)
        if sections is None or problems:
            # Its files, when they keep to the book's divisions (each holds one at most).
            labels = _label_by_files(chapters)
            by_files = spanning([{**chapter, "label": labels[chapter["ordinal"]]} for chapter in chapters]) \
                + files_spanning(chapters, sections or [])
            if by_files:
                return {"pg": book["pg"], "problems": problems + by_files}
            sections, problems = chapters, []
        sections = story_only(book["pg"], sections)
        single_story = book["pg"] in (78057, 60976) and len(sections) == 1
        cast = cast_by_chapter(sections, excluded=CAST_EXCLUSIONS.get(book["pg"], frozenset()))
        if book["pg"] == 8419:
            cast = journal_cast(cast)
        people = sum(len(section["people"]) for section in cast)
        if people < MIN_PEOPLE or (len(cast) < 2 and not single_story):
            print(f"  {book['pg']}: {people} people over {len(cast)} chapters, left out", flush=True)
            return None
        problems = names_check(cast, sections)
        if problems:
            return {"pg": book["pg"], "problems": problems}
        extra = {"_cut": "headings" if sections is not chapters else "files"}
        if all(section.get("label", "").startswith("Stave ") for section in sections):
            extra["units"] = "stave"  # A Christmas Carol: "stave by stave"
        chapters = sections
    if kind in ("play", "ideas"):
        chapters = spoken_sections(book["pg"], chapters, units)
    cast = with_passages(chapters, cast)
    return {**book, **extra, "title": display_title(book["title"]).replace(" : $b ", ": "), "short": display_title(short_title(book["title"])),
            "chapters": len(cast), "cover": write_cover(book["pg"], cover),
            **record_facts(fetch_record(client, cache, book["pg"])), "cast": cast}


def names_check(cast: list[dict], sections: list[dict] | None) -> list[str]:
    """The names given for each person: never two people's (``conflicting``: "Bob Cratchit" with
    "Mrs. Cratchit"), and, with the book's ``sections``, every one of them in the text by the end of
    the section the person is listed under: a married name or a revealed identity first used later
    must not show early."""
    problems = []
    first_seen: dict[str, int] = {}
    if sections is not None:
        texts = [(section["ordinal"], section.get("text", "")) for section in sections]
    for section in cast:
        for person in section["people"]:
            forms = [person["name"], *person["also"]]
            why = conflicting(forms)
            if why:
                problems.append(f"{section['label']}: {person['name']}: {why}")
            if sections is None:
                continue
            for form in forms:
                if form not in first_seen:
                    spaced = r"\s+".join(re.escape(word) for word in form.split())  # a name may break across lines
                    pattern = re.compile(rf"(?<!\w){spaced}(?!\w)")
                    first_seen[form] = next((ordinal for ordinal, text in texts if pattern.search(text)), 10**9)
                if first_seen[form] > section["chapter"]:
                    problems.append(f"{section['label']}: {person['name']} is also called {form}, "
                                    f"which the book first uses later")
    return problems


def one_edition_a_work(built: list[dict]) -> list[dict]:
    """One page a work: of two editions, the one cut by its own headings, then the one with more
    sections in its who's who, then the most read (``built`` is most read first)."""
    kept: list[dict] = []
    for page in built:
        rival = next((other for other in kept if same_work(other["work"], page["work"])), None)
        if rival is None:
            kept.append(page)
            continue
        better = (page.get("_cut") == "headings", len(page["cast"])) > (rival.get("_cut") == "headings", len(rival["cast"]))
        loser = rival if better else page
        print(f"  {loser['pg']}: another edition of {loser['short']} is kept", flush=True)
        if better:
            kept[kept.index(rival)] = page
    for page in kept:
        page.pop("work", None)
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=None, help="try only the first N books")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "mothli-book-pages")
    parser.add_argument("--cached-only", action="store_true",
                        help="fetch nothing: build only the books already in the cache (keeps the other pages)")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    COVERS.mkdir(parents=True, exist_ok=True)
    books = candidates(args.limit)
    print(f"{len(books)} books to try", flush=True)
    client = None if args.cached_only else httpx.Client(
        timeout=httpx.Timeout(30.0, connect=15.0), follow_redirects=False, headers={"user-agent": USER_AGENT})
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        built = [page for page in pool.map(lambda book: build(book, client, args.cache), books) if page]
    if client is not None:
        client.close()
    caught = {page["pg"]: page["problems"] for page in built if "problems" in page}
    stopping = {pg: problems for pg, problems in caught.items() if pg not in LEFT_OUT}
    for pg, reason in LEFT_OUT.items():
        print(f"  {pg}: left out: {reason}", flush=True)
    if stopping:
        for pg, problems in stopping.items():
            print(f"  {pg}: a section spans two of the book's own divisions: {'; '.join(problems[:3])}", flush=True)
        sys.exit(f"{len(stopping)} books fail the section check: fix them or add them to LEFT_OUT with a reason")
    built = [page for page in built if "problems" not in page]
    built = one_edition_a_work(built)
    # A page already published keeps its address, whatever is added before it.
    published = {}
    for file in OUT.glob("*.json"):
        published[json.loads(file.read_text(encoding="utf-8"))["pg"]] = file.stem
    taken = set(published.values())
    addressed = {}
    for page in built:  # most read first, so the best-known new work gets the plain address
        if page["pg"] in published:
            addressed[page["pg"]] = published[page["pg"]]
            continue
        slug = slug_of(page["short"]) or f"book-{page['pg']}"
        if slug in taken:
            slug = slug_of(f"{page['short']} {page['author'].split(',')[0].split()[-1] if page['author'] else page['pg']}")
        if slug in taken:
            slug = f"{slug}-{page['pg']}"
        taken.add(slug)
        addressed[page["pg"]] = slug
    slugs: dict[str, dict] = {}
    for page in built:
        page.pop("_cut", None)
        slugs[addressed[page["pg"]]] = page
    # A published page that is no longer built must send its readers somewhere.
    if args.limit is None and not args.cached_only:
        caddyfile = CADDYFILE.read_text(encoding="utf-8")
        gone = [slug for pg, slug in published.items() if slug not in slugs]
        unsent = [slug for slug in gone if not re.search(rf"redir /library/{re.escape(slug)} /library(/[a-z0-9-]+)? 301", caddyfile)]
        if unsent:
            sys.exit(f"published pages no longer built, with no redirect in deploy/Caddyfile: {', '.join(unsent)}")
    written = set()
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    for rank, (slug, page) in enumerate(slugs.items(), start=1):
        record = {"slug": slug, "rank": rank, "built": stamp, **page}
        target = OUT / f"{slug}.json"
        if target.exists():  # unchanged but for the date and its place: keep the date it last changed
            before = json.loads(target.read_text(encoding="utf-8"))
            if {**before, "built": stamp, "rank": rank} == record:
                record["built"] = before["built"]
        target.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written.add(f"{slug}.json")
    if args.limit is None and not args.cached_only:
        for stale in OUT.glob("*.json"):
            if stale.name not in written:
                stale.unlink()
        kept = {f"{page['pg']}.webp" for page in slugs.values()}
        for cover in COVERS.glob("*.webp"):
            if cover.name not in kept:
                cover.unlink()
    print(f"{len(written)} book pages -> {OUT.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    main()
