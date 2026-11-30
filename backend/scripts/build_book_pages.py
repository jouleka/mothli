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
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.book_cast import cast_by_chapter  # noqa: E402
from app.play_cast import dialogue_cast, play_cast  # noqa: E402
from app.classics import GENRES, _rows, title_key  # noqa: E402
from app.ingest.extraction.chapter_text import chapter_texts  # noqa: E402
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
        out.append({"pg": row.pg, "kind": kind, "title": row.title, "author": row.author or "", "blurb": row.blurb,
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
    kind, extra = book.pop("kind"), {}
    if kind in ("play", "ideas"):
        found = dialogue_cast(chapters) or (play_cast(chapters) if kind == "play" else None)
        if not found:
            print(f"  {book['pg']}: no speakers or persons to list, left out", flush=True)
            return None
        cast, units = found
        extra = {"kind": "dialogue" if units in ("book", "part") else "play", "units": units}
    else:
        cast = cast_by_chapter(chapters) if len(chapters) >= 2 else []
        people = sum(len(section["people"]) for section in cast)
        if people < MIN_PEOPLE or len(cast) < 2:
            print(f"  {book['pg']}: {people} people over {len(cast)} chapters, left out", flush=True)
            return None
    return {**book, **extra, "title": display_title(book["title"]), "short": display_title(short_title(book["title"])),
            "chapters": len(chapters), "cover": write_cover(book["pg"], cover),
            **record_facts(fetch_record(client, cache, book["pg"])), "cast": cast}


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
        slugs[addressed[page["pg"]]] = page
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
