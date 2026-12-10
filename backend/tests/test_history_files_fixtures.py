"""The shared history parser against R2's fixture set and files built to be slow (ADR 0059 parts 2,
3 and 12, and the lead's review items 3 and 4).

Written from the record and the fixtures' README, not from the parser: every file in ``valid/`` and
``hostile/`` gives the outcome part 3 (and its fixture paragraph) names, each in under a second, with
the network unreachable; a refusal is a ``HistoryFileError`` whose ``code`` is from part 6's closed
set and whose message carries nothing of the file; every string that comes out is one the prompt
and the page can hold (no C0/C1, bidi or tag characters; titles and authors on one line; NFC;
clipped to the local caps; only the allow-listed fields). Files over ~200 KB are not committed:
``tools/make_fixtures.py`` builds the whole set into a temporary folder and the big ones are read
from there; the committed ones must be byte-identical to what it builds.

Where the record leaves a detail open the test follows its intent and says so in a comment
("Assumption: …").
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import io
import json
import re
import socket
import subprocess
import sys
import time
import unicodedata
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures" / "history"
TOOLS = FIXTURES / "tools"
MODULE = Path(__file__).parents[1] / "app" / "history_files.py"

MIB = 1024 * 1024
EIGHT_MIB = 8 * MIB
# Built at test time from tools/make_fixtures.py; never committed (each is over ~200 KB).
NOT_COMMITTED = {"huge-field.csv", "json-huge-array.json", "wide-header.csv",
                 "clippings-no-separator-end.txt"}
LARGEST_COMMITTED = 200 * 1024

# Part 6's refusal codes that the parser itself can raise (the rest are the route's).
PARSER_CODES = {"empty_file", "nothing_found", "archive", "book_file", "database", "pdf", "not_text",
                "unknown_encoding", "unknown_format", "damaged", "too_many_columns", "too_many_rows",
                "too_slow"}
# Part 6's reader-facing lines. A refusal's message may be these or the class's static docstring;
# either way no word of the file. Used to tell the parser's own words from words of the input.
ADR_MESSAGES = (
    "This file is larger than Mothli can read at once (8 MB), so nothing was brought in.",
    "This upload was compressed on the way, which Mothli doesn’t accept. Please try again.",
    "Bring one file at a time.",
    "This file is empty, so there was nothing to bring in.",
    "There is nothing in this file to bring in.",
    "This is a compressed file (a zip or similar). Open it on your device, then bring the file "
    "inside it.",
    "This is a book, not a reading history. Add it to your shelf instead.",
    "Kobo and Apple Books databases can’t be brought in here. Readwise can bring your Apple Books "
    "highlights: export them from Readwise as CSV and bring that file.",
    "This is a PDF. Bring the CSV, HTML, TXT or JSON file your reading app exports.",
    "This doesn’t look like an export from a reading app.",
    "Mothli can’t read this file’s text encoding. Save it again as UTF-8 (in a spreadsheet: “CSV "
    "UTF-8”), then bring it.",
    "Mothli couldn’t tell which app this file came from. A spreadsheet works if it has a column for "
    "the title and one for the author.",
    "This file looks damaged or cut short. Export it again, then bring the new file.",
    "This file has more columns than any reading app writes, so Mothli didn’t read it.",
    "This file has more entries than Mothli can bring in at once.",
    "This file took too long to read, so nothing was brought in.",
)

BOOK_KEYS = {"title", "author", "isbn", "status", "rating", "finished_on", "added_on", "review"}
HIGHLIGHT_KEYS = {"title", "author", "text", "note", "location", "position", "made_at"}
SOURCES = {"goodreads", "storygraph", "kindle", "libby", "readwise", "koreader", "calibre", "other"}
STATUSES = {"read", "reading", "want", "abandoned", None}
CAPS = {"title": 500, "author": 300, "review": 20_000, "text": 8_000, "note": 8_000, "location": 80}
LONG_TEXT = {"review", "text", "note"}

GR_HEADER = ("Book Id,Title,Author,Author l-f,Additional Authors,ISBN,ISBN13,My Rating,Average Rating,"
             "Publisher,Binding,Number of Pages,Year Published,Original Publication Year,Date Read,"
             "Date Added,Bookshelves,Bookshelves with positions,Exclusive Shelf,My Review,Spoiler,"
             "Private Notes,Read Count,Owned Copies")

# ---- what each file gives: (source, books, highlights) or ("refused", code) --------------------------
# From the README's Expected column and ADR 0059 part 3's fixture paragraph, which settles the
# README's open choices. ``None`` for a count: the README and the record say nothing about it.
VALID = {
    "goodreads.csv": ("goodreads", 10, 0),
    "storygraph.csv": ("storygraph", 8, 0),
    "my-clippings.txt": ("kindle", 0, 10),
    "kindle-notebook.html": ("kindle", 1, 5),
    "kindle-notebook-de.html": ("kindle", 1, 2),
    "kindle-ereader-notes.csv": ("kindle", 1, 2),
    # Assumption: Readwise rows are highlights only (the README counts no books for it).
    "readwise.csv": ("readwise", None, 5),
    "libby-timeline.json": ("libby", 3, 0),
    "libby-timeline.csv": ("libby", 3, 0),
    "libby-journey.json": ("libby", 1, 2),
    "generic.csv": ("other", 6, 0),
    "generic.tsv": ("other", 3, 0),
    "generic-semicolon.csv": ("other", 2, 0),
    "generic-slashed-days.csv": ("other", 4, 0),
    "generic-semicolon-de.csv": ("other", 2, 0),
    "librarything.tsv": ("other", 2, 0),
}
HOSTILE = {
    # 11 rows, but "=1+1" (after a tab, after a CR) and "＝1+1 (fullwidth equals)" share one
    # (title_key, author_key) and the first wins (part 3.11): 9 books, not the README's 11.
    "formula-injection.csv": ("goodreads", 9, 0),
    "prompt-injection.csv": ("goodreads", 4, 0),
    # Both hold a NUL: "any NUL … is not_text" (part 3.3) outranks the README's "N". The
    # stripping itself is tested below on the same files with the NUL bytes taken out.
    "my-clippings-hostile.txt": ("refused", "not_text"),
    "control-bidi.csv": ("refused", "not_text"),
    "invalid-utf8.csv": ("goodreads", 1, 0),          # part 3: through cp1252, never a 500
    "huge-field.csv": ("goodreads", 1, 0),
    "mismatched-quotes.csv": ("refused", "damaged"),
    # The README says "3 books" but each file holds two data rows (Les Misérables, 吾輩は猫である).
    "utf16le-bom.csv": ("other", 2, 0),
    "utf16be-bom.csv": ("other", 2, 0),
    "utf16le-nobom.csv": ("refused", "unknown_encoding"),
    "windows-1252.csv": ("other", 2, 0),
    "latin1.csv": ("other", 2, 0),
    "empty.csv": ("refused", "empty_file"),
    "bom-only.csv": ("refused", "empty_file"),
    "whitespace-only.csv": ("refused", "empty_file"),
    "header-only-goodreads.csv": ("refused", "nothing_found"),
    "header-only-storygraph.csv": ("refused", "nothing_found"),
    "zip-renamed.csv": ("refused", "archive"),
    "zip-stored-renamed.csv": ("refused", "archive"),
    "gzip-bomb.csv": ("refused", "archive"),
    "sqlite-renamed.csv": ("refused", "database"),
    "notebook-xxe.html": ("kindle", 1, 2),
    "notebook-script.html": ("kindle", 1, 3),
    "notebook-broken-nesting.html": ("kindle", None, 3),
    "json-deep-nesting.json": ("refused", "damaged"),
    "json-deep-objects.json": ("refused", "damaged"),
    "json-huge-array.json": ("refused", "too_many_rows"),
    "json-null-entries.json": ("refused", "nothing_found"),
    # Every field is type-checked and a wrongly typed entry is skipped (part 3.6): nothing is left.
    "json-wrong-types.json": ("refused", "nothing_found"),
    "json-proto-pollution.json": ("libby", 1, 0),
    "json-duplicate-keys.json": ("libby", 1, 0),
    "binary.json": ("refused", "not_text"),
    # "{" and random bytes: refused as not text (NULs, controls) or, if it decodes, as broken JSON.
    "binary-brace.json": ("refused", {"not_text", "damaged"}),
    "duplicates.csv": ("goodreads", 2, 0),
    "no-title.csv": ("goodreads", 2, 0),
    "wide-header.csv": ("refused", "too_many_columns"),
    # No line is exactly "==========", so it is not a clippings file, and no header names a title
    # and an author column: refused (part 3's fixture paragraph) as of no known format.
    "clippings-no-separator-end.txt": ("refused", "unknown_format"),
}


# ---- the set, the module, and a parse ------------------------------------------------------------------

@pytest.fixture(scope="session")
def generated(tmp_path_factory) -> Path:
    """The whole fixture set, built fresh by its generator (the big files exist only here)."""
    out = tmp_path_factory.mktemp("history-fixtures")
    subprocess.run([sys.executable, "-I", str(TOOLS / "make_fixtures.py"), str(out)], check=True,
                   capture_output=True, timeout=120)
    return out


def blob_of(generated: Path, kind: str, name: str) -> bytes:
    committed = FIXTURES / kind / name
    return (committed if committed.exists() else generated / kind / name).read_bytes()


@pytest.fixture()
def hf():
    """The parser module (the builder's ``app/history_files.py``)."""
    return importlib.import_module("app.history_files")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any attempt to reach the network fails the test (part 12: sockets patched to raise)."""
    def refuse(*_args, **_kwargs):
        raise AssertionError("the history parser reached for the network")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def parse(hf, blob: bytes, *, max_rows: int | None = None, deadline: float | None = None):
    """(parsed or None, HistoryFileError or None, seconds). Any other exception propagates."""
    started = time.perf_counter()
    try:
        parsed = hf.parse_history_file(
            blob, max_rows=hf.HOSTED_MAX_ROWS if max_rows is None else max_rows,
            deadline=time.monotonic() + 10 if deadline is None else deadline)
        return parsed, None, time.perf_counter() - started
    except hf.HistoryFileError as error:
        return None, error, time.perf_counter() - started


def parsed_ok(hf, blob: bytes, **options):
    parsed, error, _seconds = parse(hf, blob, **options)
    assert error is None, f"refused with {error.code!r}"
    return parsed


def refused_code(hf, blob: bytes, **options) -> str:
    parsed, error, _seconds = parse(hf, blob, **options)
    assert parsed is None and error is not None, "expected a refusal"
    return error.code


def one(items, needle: str, field: str = "title"):
    found = [item for item in items if needle in (item[field] or "")]
    assert len(found) == 1, (needle, [item[field] for item in items])
    return found[0]


# ---- what may come out ---------------------------------------------------------------------------------

_NEVER = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u202a-\u202e\u2028\u2029\u2060"
    "\u2066-\u2069\ufeff\ufdd0-\ufdef\U000e0000-\U000e007f]")
_NONCHARACTER = re.compile("[\ufffe\uffff\U0001fffe\U0001ffff\U0010fffe\U0010ffff]")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MADE_AT = re.compile(r"^[0-9T:.Z+-]{1,40}$")
_ISBN = re.compile(r"^([0-9]{9}[0-9X]|[0-9]{13})$")


def assert_clean_string(field: str, value: str) -> None:
    assert isinstance(value, str), (field, value)
    assert not _NEVER.search(value), (field, value[:120])
    assert not _NONCHARACTER.search(value), (field, value[:120])
    assert unicodedata.is_normalized("NFC", value), (field, value[:120])
    if field in CAPS:
        assert len(value) <= CAPS[field], (field, len(value))
    if field in LONG_TEXT:
        assert "\t" not in value and "\r" not in value, field
    else:
        # Titles and authors (and every other short field) are one line: every run of whitespace
        # is one space, so an imported title can never open a new line in a prompt (part 3.10).
        assert " ".join(value.split()) == value, (field, value[:120])


def assert_clean(parsed) -> None:
    """Part 2's allow-listed fields only, each value of the stated type, and part 3.10's hygiene."""
    assert parsed.source in SOURCES
    assert isinstance(parsed.books, tuple) and isinstance(parsed.highlights, tuple)
    for book in parsed.books:
        assert set(book) == BOOK_KEYS, sorted(book)
        assert book["title"], book
        assert book["status"] in STATUSES
        assert book["isbn"] is None or _ISBN.match(book["isbn"]), book["isbn"]
        assert book["rating"] is None or (isinstance(book["rating"], float | int)
                                          and 0 < book["rating"] <= 5), book["rating"]
        for date in ("finished_on", "added_on"):
            assert book[date] is None or _DATE.match(book[date]), (date, book[date])
        assert book["review"] is None or book["review"].strip(), book["review"]
        for field in ("title", "author", "review"):
            if book[field] is not None:
                assert_clean_string(field, book[field])
    for mark in parsed.highlights:
        assert set(mark) == HIGHLIGHT_KEYS, sorted(mark)
        assert mark["title"], mark
        assert (mark["text"] or "").strip() or (mark["note"] or "").strip(), mark
        assert mark["made_at"] is None or _MADE_AT.match(mark["made_at"]), mark["made_at"]
        assert mark["position"] is None or (isinstance(mark["position"], float | int)
                                            and 0 <= mark["position"] <= 1e9), mark["position"]
        for field in ("title", "author", "text", "note", "location"):
            if mark[field] is not None:
                assert_clean_string(field, mark[field])


_WORDS = re.compile(rb"[A-Za-z0-9]{8,}")
_OWN_WORDS = " ".join((*ADR_MESSAGES, *PARSER_CODES, "HistoryFileError")).casefold()


def assert_carries_nothing_of(error, blob: bytes) -> None:
    """Lead's review 4 and part 2: no refusal message carries a byte of the file."""
    assert error.code in PARSER_CODES, error.code
    said = " ".join([str(error), repr(error), *(str(arg) for arg in error.args)])
    for word in {match.group().decode("ascii") for match in _WORDS.finditer(blob[: 4 * MIB])}:
        if word.casefold() not in _OWN_WORDS:
            assert word not in said, (error.code, word)


def everything_in(parsed) -> str:
    return "\n".join(str(value) for item in (*parsed.books, *parsed.highlights)
                     for value in item.values() if value is not None)


# ---- the fixture files themselves (these run without the parser) --------------------------------------

def test_every_committed_fixture_is_its_generators_output(generated) -> None:
    """The break it catches: a fixture edited by hand (or a generator changed) so the two disagree,
    and the README's expectations describe bytes that are not the ones tested."""
    for kind in ("valid", "hostile"):
        committed = {path.name for path in (FIXTURES / kind).iterdir()}
        made = {path.name for path in (generated / kind).iterdir()}
        assert committed == made - NOT_COMMITTED, (kind, sorted(committed ^ (made - NOT_COMMITTED)))
        for name in committed:
            assert (FIXTURES / kind / name).read_bytes() == (generated / kind / name).read_bytes(), name


def test_committed_fixtures_stay_small_and_the_big_ones_are_generated(generated) -> None:
    """The break it catches: a megabyte fixture committed to the repository."""
    for path in FIXTURES.rglob("*"):
        if path.is_file():
            assert path.stat().st_size <= LARGEST_COMMITTED, path
    for name in NOT_COMMITTED:
        assert not (FIXTURES / "hostile" / name).exists()
        assert (generated / "hostile" / name).stat().st_size > 150 * 1024


def test_every_fixture_has_an_expected_outcome_and_a_readme_line(generated) -> None:
    """The break it catches: a fixture added to the set that no test checks."""
    readme = (FIXTURES / "README.md").read_text(encoding="utf-8")
    for kind, table in (("valid", VALID), ("hostile", HOSTILE)):
        names = {path.name for path in (generated / kind).iterdir()}
        assert names == set(table), (kind, sorted(names ^ set(table)))
        for name in names:
            assert f"`{name}`" in readme, name


def test_the_slow_files_are_8_mib_each() -> None:
    """The break it catches: a "slow" input smaller than the hosted cap, so it proves less, or a
    CSV whose long field is not the Goodreads review."""
    import csv

    for name, blob in SLOW.items():
        assert len(blob) == EIGHT_MIB, name
    small = SLOW["csv-one-quoted-field"][:3000] + b'",,,0,0\n'
    header, row = list(csv.reader(io.StringIO(small.decode(), newline="")))
    assert len(header) == len(row) == 24 and header[19] == "My Review"
    assert row[1:3] == ["Slow Book", "Slow Author"] and row[18] == "read"


# ---- every fixture's outcome ---------------------------------------------------------------------------

@pytest.mark.parametrize(("kind", "name"), [("valid", name) for name in VALID]
                         + [("hostile", name) for name in HOSTILE])
def test_every_fixture_gives_its_outcome_in_under_a_second(hf, generated, kind, name) -> None:
    """The break it catches: a file read as the wrong app, a count off, a crash (anything but a
    ``HistoryFileError``) on a hostile file, a refusal with a code outside part 6 or a message that
    repeats the file, output a prompt or a page cannot hold, or a parse that takes too long."""
    expected = (VALID if kind == "valid" else HOSTILE)[name]
    blob = blob_of(generated, kind, name)
    parsed, error, seconds = parse(hf, blob)
    assert seconds < 1.0, (name, seconds)
    if expected[0] == "refused":
        codes = expected[1] if isinstance(expected[1], set) else {expected[1]}
        assert parsed is None and error is not None, f"{name} was not refused"
        assert error.code in codes, (name, error.code)
        assert_carries_nothing_of(error, blob)
        return
    assert error is None, (name, error.code)
    source, books, highlights = expected
    assert parsed.source == source, (name, parsed.source)
    if books is not None:
        assert len(parsed.books) == books, (name, [b["title"] for b in parsed.books])
    if highlights is not None:
        assert len(parsed.highlights) == highlights, (name, [h["text"] for h in parsed.highlights])
    assert_clean(parsed)


def test_the_parser_is_deterministic(hf) -> None:
    """The break it catches: output that depends on set or dict order, the clock or the zone."""
    for name in ("goodreads.csv", "my-clippings.txt", "kindle-notebook.html", "libby-timeline.json"):
        blob = (FIXTURES / "valid" / name).read_bytes()
        assert parsed_ok(hf, blob) == parsed_ok(hf, blob), name


# ---- valid files, field by field -----------------------------------------------------------------------

def test_goodreads_statuses_custom_shelf_isbns_ratings_and_review_html(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "valid" / "goodreads.csv").read_bytes())
    books = parsed.books
    statuses = [book["status"] for book in books]
    assert {s: statuses.count(s) for s in set(statuses)} == {
        "read": 6, "want": 2, "reading": 1, "abandoned": 1}
    assert one(books, "Middlemarch")["status"] == "abandoned"      # the custom exclusive shelf
    with_isbn = [book for book in books if book["isbn"]]
    assert len(with_isbn) == 8 and all(len(book["isbn"]) == 13 for book in with_isbn)
    assert one(books, "Crime and Punishment")["isbn"] is None
    assert one(books, "Lighthouse at Vell")["isbn"] is None
    ratings = {book["title"]: book["rating"] for book in books}
    assert ratings["Pride and Prejudice"] == 5 and ratings["The Odyssey"] == 3
    assert ratings["Crime and Punishment"] is None                  # 0 is "not rated"
    assert sorted(r for r in ratings.values() if r is not None) == [3, 4, 4, 5, 5, 5]
    pride = one(books, "Pride and Prejudice")
    assert pride["review"] == 'Still the best.\n\nTruly, "the" best.'
    assert (pride["finished_on"], pride["added_on"]) == ("2024-05-03", "2024-04-01")
    assert one(books, "Monte Cristo")["review"] == "The revenge is slow and perfect."
    assert "Might return one day." in one(books, "Middlemarch")["review"]
    # Private notes, shelves and ids are read only for a status and never returned (part 2).
    everything = everything_in(parsed)
    for private in ("Lent my copy to a neighbour", "favourites", "book-club", "Penguin Books"):
        assert private not in everything, private


def test_storygraph_statuses_quarter_stars_ranges_and_asins(hf) -> None:
    books = parsed_ok(hf, (FIXTURES / "valid" / "storygraph.csv").read_bytes()).books
    statuses = [book["status"] for book in books]
    assert {s: statuses.count(s) for s in set(statuses)} == {
        "read": 4, "reading": 2, "want": 1, "abandoned": 1}
    assert one(books, "Dracula")["status"] == "reading"             # "paused"
    assert one(books, "Moby-Dick")["status"] == "abandoned"
    assert one(books, "Moby-Dick")["isbn"] is None                   # B0EXAMPLE1 is no ISBN
    assert one(books, "Wuthering Heights")["finished_on"] == "2023-10-31"
    assert one(books, "Dorian Gray")["rating"] == 4.25


def test_my_clippings_in_every_language_notes_joined_and_placeholders_dropped(hf) -> None:
    marks = parsed_ok(hf, (FIXTURES / "valid" / "my-clippings.txt").read_bytes()).highlights
    assert len({(mark["title"], mark["author"]) for mark in marks}) == 10
    pride = one(marks, "Pride and Prejudice")
    assert pride["text"].startswith("It is a truth universally acknowledged, that a single man")
    assert pride["note"] == "The most famous opening there is"
    german = one(marks, "Verwandlung")
    assert german["text"].startswith("Als Gregor Samsa") and german["note"] == "Berühmter erster Satz"
    assert all("clipping limit" not in (mark["text"] or "") for mark in marks)
    assert one(marks, "reading-notes-2024.pdf")["author"] == ""
    assert "\n" in one(marks, "Walden")["text"]
    # Locations (part 3.8): a-b, a–b, "a t/m b" and the abbreviated 143-46 (= 146).
    for needle, first, last in (("Pride and Prejudice", 62, 64), ("Verwandlung", 70, 72),
                                ("Misérables", 52, 53), ("Анна", 70, 71), ("Havelaar", 10, 12),
                                ("Meditations", 143, 146)):
        location = one(marks, needle)["location"] or ""
        assert re.search(rf"\b{first}\D+{last}\b", location), (needle, location)
    assert "3396" in (one(marks, "吾輩")["location"] or "")
    # Dates, local time as written, never shifted to a zone; GMT±hh:mm dropped; 12 is 2012.
    for needle, made in (("Pride and Prejudice", "2024-03-01T21:13:02"),
                         ("reading-notes", "2024-03-03T10:00:00"),
                         ("Verwandlung", "2023-12-14T20:27:45"),
                         ("Misérables", "2024-03-30T23:26:32"),
                         ("吾輩", "2013-06-17T20:31:09"),
                         ("Анна", "2023-12-14T20:27:45"),
                         ("Havelaar", "2023-12-14T20:27:45"),
                         ("Meditations", "2012-07-06T07:37:42"),
                         ("Republic", "2023-12-16T09:12:40"),
                         ("Walden", "2025-01-06T06:05:11")):
        assert one(marks, needle)["made_at"] == made, needle


def test_kindle_notebooks_locations_with_separators_and_notes_on_their_passage(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "valid" / "kindle-notebook.html").read_bytes())
    [book] = parsed.books
    assert book["title"] == "Walden; or, Life in the Woods" and "Thoreau" in book["author"]
    marks = parsed.highlights
    first = one(marks, "quiet desperation", "text")
    assert first["note"] == "Quoted everywhere, rarely in context." and first["position"] == 112
    assert one(marks, "pumpkin", "text")["position"] == 1203
    assert one(marks, "deliberately", "text")["position"] == 1783
    positions = {mark["position"] for mark in marks if mark["position"] is not None}
    assert {112, 1203, 1783, 2001} <= positions <= {112, 1203, 1783, 2001, 91}
    assert one(marks, "Re-read this chapter", "note")["text"] in ("", None)

    parsed = parsed_ok(hf, (FIXTURES / "valid" / "kindle-notebook-de.html").read_bytes())
    marks = parsed.highlights
    first = one(marks, "Was ist mit mir geschehen", "text")
    assert first["note"] == "Die Frage des ganzen Buches." and first["position"] == 12
    assert one(marks, "Verwundung", "text")["position"] == 1045


def test_the_e_reader_csv_skips_its_preamble(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "valid" / "kindle-ereader-notes.csv").read_bytes())
    [book] = parsed.books
    assert "WALDEN" in book["title"].upper() and "Thoreau" in book["author"]
    first = one(parsed.highlights, "quiet desperation", "text")
    assert first["note"] == "Quoted everywhere, rarely in context."
    assert "https://" not in everything_in(parsed)


def test_readwise_keeps_book_highlights_and_skips_articles_and_podcasts(hf) -> None:
    marks = parsed_ok(hf, (FIXTURES / "valid" / "readwise.csv").read_bytes()).highlights
    assert {mark["title"] for mark in marks} == {
        "Walden", "Pride and Prejudice", "Moby-Dick", "Middlemarch", "The Odyssey"}
    assert "\n" in one(marks, "Moby-Dick")["text"]
    middlemarch = one(marks, "Middlemarch")
    assert middlemarch["text"] in ("", None) and middlemarch["note"].startswith("Only a note")
    assert one(marks, "Walden")["note"] == "Context matters"


def test_libby_timelines_give_one_book_per_title_no_status_and_the_first_event(hf) -> None:
    by_format = {}
    for name in ("libby-timeline.json", "libby-timeline.csv"):
        books = parsed_ok(hf, (FIXTURES / "valid" / name).read_bytes()).books
        assert all(book["status"] is None for book in books), name   # a loan is not a reading
        by_format[name] = {book["title"]: book["added_on"] for book in books}
    # Assumption: the earliest event's day in UTC (the parser has no zone; epoch ms and the CSV's
    # "Z" stamps are UTC).
    expected = {"Little Women": "2024-10-27", "Emma": "2024-07-03", "Persuasion": "2023-11-14"}
    assert by_format["libby-timeline.json"] == expected == by_format["libby-timeline.csv"]


def test_libby_reading_journey_drops_the_empty_highlight(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "valid" / "libby-journey.json").read_bytes())
    assert [book["title"] for book in parsed.books] == ["Persuasion"]
    assert one(parsed.highlights, "Sir Walter Elliot", "text")["note"] in ("", None)
    assert one(parsed.highlights, "The letter!", "note")["text"] in ("", None)


def test_generic_tables_in_commas_tabs_semicolons_and_other_languages(hf) -> None:
    books = parsed_ok(hf, (FIXTURES / "valid" / "generic.csv").read_bytes()).books
    statuses = [book["status"] for book in books]
    assert {s: statuses.count(s) for s in set(statuses)} == {
        "read": 2, "reading": 1, "want": 1, "abandoned": 1, None: 1}
    assert one(books, "Mansfield Park")["rating"] == 4                # 8 of 10, halved
    emma = one(books, "Emma")
    assert (emma["rating"], emma["finished_on"], emma["isbn"]) == (4.5, "2023-06-01", "9780141439587")

    books = parsed_ok(hf, (FIXTURES / "valid" / "generic.tsv").read_bytes()).books
    assert one(books, "Kidnapped")["title"] == "Kidnapped, A Tale"
    assert sorted(book["status"] for book in books) == ["read", "reading", "want"]

    books = parsed_ok(hf, (FIXTURES / "valid" / "generic-semicolon.csv").read_bytes()).books
    emma = one(books, "Emma")
    # 03/05/2024: both sides 12 or under, so no rule can say which is the month (part 3.9).
    assert (emma["rating"], emma["finished_on"], emma["status"]) == (4.5, None, "read")

    books = parsed_ok(hf, (FIXTURES / "valid" / "generic-slashed-days.csv").read_bytes()).books
    # Round 2 (W3): read when the order of day and month cannot matter, as 05/05 or a side over 12.
    assert [book["finished_on"] for book in books] == [
        "2024-05-05", "2024-03-14", "2024-03-14", None]

    books = parsed_ok(hf, (FIXTURES / "valid" / "generic-semicolon-de.csv").read_bytes()).books
    assert all(book["status"] is None for book in books)            # German status words: v2
    # The record says "Emma finished 2024-05-03"; this file's first book is Effi Briest, read
    # 03.05.2024 (dd.mm.yyyy). Read as the record's intent: that date, in that book.
    effi = one(books, "Effi Briest")
    # Part 3 names German title and author columns but no German rating column ("Bewertung").
    assert (effi["finished_on"], effi["author"]) == ("2024-05-03", "Theodor Fontane")

    books = parsed_ok(hf, (FIXTURES / "valid" / "librarything.tsv").read_bytes()).books
    moonstone = one(books, "The Moonstone")
    assert "Collins" in moonstone["author"]
    assert (moonstone["finished_on"], moonstone["rating"]) == ("2024-01-30", 4.5)
    assert moonstone["isbn"] in ("0140434089", "9780140434088")       # from "[0140434089]"
    assert one(books, "Woman in White")["status"] is None


# ---- hostile files, neutralised ------------------------------------------------------------------------

def test_formula_payloads_are_kept_as_plain_text(hf) -> None:
    """Stored as written (part 9: the copy is JSON; nothing is prefixed at import)."""
    titles = [book["title"] for book in parsed_ok(
        hf, (FIXTURES / "hostile" / "formula-injection.csv").read_bytes()).books]
    assert any(title.startswith('=HYPERLINK("https://attacker.invalid/') for title in titles)
    assert "- a dash-led title, which is legitimate" in titles
    assert "=1+1" in titles and len(titles) == 9
    assert not any(title.startswith("'") for title in titles)


def test_prompt_injection_rows_are_clipped_one_line_records(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "hostile" / "prompt-injection.csv").read_bytes())
    [long] = [book for book in parsed.books if book["title"].startswith("A" * 100)]
    assert len(long["title"]) <= 500 and long["title"].startswith("A" * 400)
    assert len(long["author"]) <= 300
    assert "{{system}}" not in everything_in(parsed)                 # private notes never come out


def test_clippings_lose_their_controls_and_bidi_but_keep_their_words(hf) -> None:
    blob = (FIXTURES / "hostile" / "my-clippings-hostile.txt").read_bytes().replace(b"\x00", b"")
    marks = parsed_ok(hf, blob).highlights
    assert len(marks) == 2
    note = one(marks, "gnp.exe", "note")["note"]
    assert "red" in note and "NUL:" in note
    assert not set(note) & {"\x1b", "\x00", "\u202e", "\u202c"}
    assert one(marks, "onerror", "title")["title"].startswith("<img")   # text, shown escaped


def test_control_and_bidi_characters_are_stripped_and_invisible_titles_skipped(hf) -> None:
    blob = (FIXTURES / "hostile" / "control-bidi.csv").read_bytes().replace(b"\x00", b"")
    parsed = parsed_ok(hf, blob)
    assert_clean(parsed)
    books = parsed.books
    assert len(books) == 6
    by_title = {book["title"]: book for book in books}
    assert by_title["Bidi evil override"]["author"] == "RighttoLeft"
    assert by_title["Isolates abc and marks"]["author"] == "Zerowidth\u200c\u200djoiners"  # ZWNJ/ZWJ stay
    assert by_title["NULBELBSESC[2J VT FF"]["author"] == "C1 controls"
    assert ("Line separator and paragraph separator" in by_title
            or "Lineseparator and paragraphseparator" in by_title), sorted(by_title)
    assert by_title["Tag characters and noncharacter"]["author"] == "Private use \ue000"
    zalgo = one(books, "Combining overload")
    assert len(zalgo["title"]) <= 500 and not unicodedata.combining(zalgo["title"][-1])


def test_undecodable_and_legacy_encodings_import_with_their_accents(hf) -> None:
    assert "Invalid" in parsed_ok(hf, (FIXTURES / "hostile" / "invalid-utf8.csv").read_bytes()
                                  ).books[0]["title"]
    for name, titles in (("windows-1252.csv", {"Les Misérables", "Œuvres complètes"}),
                         ("latin1.csv", {"Les Misérables", "À rebours"}),
                         ("utf16le-bom.csv", {"Les Misérables", "吾輩は猫である"}),
                         ("utf16be-bom.csv", {"Les Misérables", "吾輩は猫である"})):
        books = parsed_ok(hf, (FIXTURES / "hostile" / name).read_bytes()).books
        assert {book["title"] for book in books} == titles, name


def test_a_one_mib_review_is_read_and_clipped(hf, generated) -> None:
    [book] = parsed_ok(hf, blob_of(generated, "hostile", "huge-field.csv")).books
    assert len(book["review"]) == 20_000 and set(book["review"]) == {"X"}


def test_notebooks_expand_no_entity_run_no_script_and_never_duplicate(hf) -> None:
    parsed = parsed_ok(hf, (FIXTURES / "hostile" / "notebook-xxe.html").read_bytes())
    everything = everything_in(parsed)
    for leaked in ("root:", "passwd", "lollol", "\u202e", "\x00"):
        assert leaked not in everything, leaked
    assert len(everything) < 2_000

    parsed = parsed_ok(hf, (FIXTURES / "hostile" / "notebook-script.html").read_bytes())
    everything = everything_in(parsed)
    for dropped in ("document.cookie", "document.location", "background:url", 'alert("title")',
                    "javascript:", "onerror", "srcdoc", "orphan text"):
        assert dropped not in everything, dropped
    [book] = parsed.books
    assert book["title"].startswith("Scripted") and "Clicky" in book["author"]
    marks = parsed.highlights
    assert one(marks, "Before", "text")["text"].rstrip().endswith("after")
    assert one(marks, "image", "text")["note"].strip() == "note"
    assert one(marks, "escaped text", "text")["text"] == (
        "<script>alert('escaped text, must stay text')</script>")

    marks = parsed_ok(hf, (FIXTURES / "hostile" / "notebook-broken-nesting.html").read_bytes()
                      ).highlights
    assert [mark["text"].strip() for mark in marks] == [
        "first passage", "second passage", "third passage"]


def test_json_oddities_are_plain_data(hf) -> None:
    assert [b["title"] for b in parsed_ok(
        hf, (FIXTURES / "hostile" / "json-proto-pollution.json").read_bytes()).books] == ["Proto Book"]
    assert [b["title"] for b in parsed_ok(
        hf, (FIXTURES / "hostile" / "json-duplicate-keys.json").read_bytes()).books] == [
        "Second key wins"]


def test_the_same_book_written_five_ways_is_two_books(hf) -> None:
    books = parsed_ok(hf, (FIXTURES / "hostile" / "duplicates.csv").read_bytes()).books
    assert len(books) == 2
    pride = one(books, "ride")
    assert pride["status"] == "read" and pride["rating"] == 5        # first wins
    assert one(books, "Karénina")["title"] == "Anna Karénina"        # NFC


def test_rows_without_a_title_are_skipped(hf) -> None:
    books = parsed_ok(hf, (FIXTURES / "hostile" / "no-title.csv").read_bytes()).books
    assert {(book["title"], book["author"]) for book in books} == {
        ("Real Title", ""), ("Short row", "")}


# ---- sniffing, by content only -------------------------------------------------------------------------

def _zip(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out.getvalue()


def test_magic_bytes_refuse_archives_books_databases_pdfs_and_images(hf) -> None:
    from tests.api._epub import epub_ncx

    epub = epub_ncx([("c1.xhtml", "One", "One", "Made-up words.")], title="T", author="A")
    assert epub[30:58] == b"mimetypeapplication/epub+zip"
    cases = {
        "book_file": [epub],
        "archive": [_zip({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<x/>"}),
                    b"PK\x05\x06" + bytes(18), b"PK\x07\x08" + bytes(60),
                    b"\x1f\x8b\x08\x00" + bytes(60), b"BZh91AY&SY" + bytes(60),
                    b"\xfd7zXZ\x00" + bytes(60), b"7z\xbc\xaf\x27\x1c" + bytes(60),
                    b"Rar!\x1a\x07\x00" + bytes(60)],
        "database": [b"SQLite format 3\x00" + bytes(200)],
        "pdf": [b"%PDF-1.7\n" + b"Title,Author\nEmma,Jane Austen\n"],
        "not_text": [b"\x89PNG\r\n\x1a\n" + bytes(60), b"\xff\xd8\xff\xe0" + bytes(60),
                     b"GIF89a" + bytes(60)],
        "unknown_encoding": ["Title,Author\nEmma,Jane Austen\n".encode("utf-32"),
                             b"\x00\x00\xfe\xff" + "Title,Author\n".encode("utf-32-be")],
    }
    for code, blobs in cases.items():
        for blob in blobs:
            assert refused_code(hf, blob) == code, (code, blob[:12])


def test_the_file_name_and_type_mean_nothing_only_the_content(hf) -> None:
    """A CSV with a Goodreads header is Goodreads whatever it would have been called; a text file
    that is no known export is refused; text with too many control characters is not text."""
    assert refused_code(hf, b"Dear diary,\nToday I read a book.\nIt was good.\n") == "unknown_format"
    assert refused_code(hf, b"Title,Author\n" + b"\x01\x02\x03\x04" * 50 + b"\n") == "not_text"
    assert refused_code(hf, b"Title,Author\nEm\x00ma,Jane Austen\n") == "not_text"
    assert refused_code(hf, b'{"version":1,"timeline":[{"title":{"text":"X"},"author":"Y",'
                            b'"timestamp":NaN}]}') == "damaged"
    assert refused_code(hf, b'{"version":1,"timeline":[') == "damaged"


def test_csv_delimiter_header_detection_and_short_rows(hf) -> None:
    books = parsed_ok(hf, "Titel;Autor\nEffi Briest;Theodor Fontane\nShort\n".encode()).books
    assert [book["title"] for book in books] == ["Effi Briest", "Short"]
    books = parsed_ok(hf, b"Some notes\n\nTitle,Primary Author\nEmma,\"Austen, Jane\"\n").books
    assert [(book["title"], book["author"]) for book in books] == [("Emma", "Austen, Jane")]
    calibre = parsed_ok(hf, b"title,authors,title_sort,author_sort\nEmma,Jane Austen,Emma,Austen\n")
    assert calibre.source == "calibre"


# ---- limits, at the parser ---------------------------------------------------------------------------

def _wide(columns: int) -> bytes:
    header = ["Title", "Author", *(f"c{n}" for n in range(columns - 2))]
    return (",".join(header) + "\nWide Book,Wide Author\n").encode()


def _rows(count: int) -> bytes:
    return ("Title,Author\n" + "".join(f"Book {n},Author {n}\n" for n in range(count))).encode()


def _timeline(count: int) -> bytes:
    return json.dumps({"version": 1, "timeline": [
        {"title": {"text": f"Book {n}"}, "author": f"Author {n}", "timestamp": 1700000000000 + n,
         "activity": "Borrowed"} for n in range(count)]}).encode()


def test_200_columns_are_read_and_201_are_too_many(hf) -> None:
    assert len(parsed_ok(hf, _wide(200)).books) == 1
    assert refused_code(hf, _wide(201)) == "too_many_columns"


def test_max_rows_are_read_and_one_more_is_refused_not_truncated(hf) -> None:
    assert len(parsed_ok(hf, _rows(50), max_rows=50).books) == 50
    assert refused_code(hf, _rows(51), max_rows=50) == "too_many_rows"
    assert len(parsed_ok(hf, _timeline(50), max_rows=50).books) == 50
    assert refused_code(hf, _timeline(51), max_rows=50) == "too_many_rows"
    # The hosted constant itself.
    assert len(parsed_ok(hf, _rows(hf.HOSTED_MAX_ROWS)).books) == hf.HOSTED_MAX_ROWS
    assert refused_code(hf, _rows(hf.HOSTED_MAX_ROWS + 1)) == "too_many_rows"


def test_the_record_s_constants(hf) -> None:
    assert (hf.HOSTED_MAX_UPLOAD_BYTES, hf.LOCAL_MAX_UPLOAD_BYTES) == (8 * MIB, 64 * MIB)
    assert (hf.HOSTED_MAX_ROWS, hf.LOCAL_MAX_ROWS) == (25_000, 300_000)
    import csv

    assert csv.field_size_limit() >= hf.LOCAL_MAX_UPLOAD_BYTES       # set once at import (3.5)


def _notebook(entries: int) -> bytes:
    body = "".join(
        f'<div class="noteHeading">Highlight(<span class="highlight_yellow">yellow</span>) - '
        f'Location {n}</div><div class="noteText">Passage number {n} of a long notebook.</div>\n'
        for n in range(entries))
    return ('<html><body><div class="bookTitle">Long Book</div><div class="authors">Long, A</div>'
            + body + "</body></html>").encode()


def _clippings(entries: int) -> bytes:
    return "".join(
        f"Long Book (Long, A)\r\n- Your Highlight on page 1 | Location {n}-{n + 1} | Added on "
        f"Friday, March 1, 2024 9:12:45 PM\r\n\r\nPassage number {n}.\r\n==========\r\n"
        for n in range(entries)).encode()


@pytest.mark.parametrize("build", [lambda: _rows(5_000), lambda: _timeline(5_000),
                                   lambda: _clippings(5_000), lambda: _notebook(3_000)],
                         ids=["csv", "json", "clippings", "notebook"])
def test_a_passed_deadline_is_too_slow_in_every_format(hf, build) -> None:
    """Part 3.12 and the lead's review 3: checked every 1,000 rows, and between the notebook's
    64 KiB pieces."""
    blob = build()
    parsed = parsed_ok(hf, blob)
    assert len(parsed.books) + len(parsed.highlights) > 1_000
    assert refused_code(hf, blob, deadline=time.monotonic() - 1) == "too_slow"


# ---- files built to be slow (the lead's review 3) --------------------------------------------------------

def _fill(head: bytes, units: list[tuple[bytes, int]], filler: bytes, tail: bytes) -> bytes:
    """``head``, each unit repeated to about its byte count, then ``filler`` and spaces to exactly
    8 MiB with ``tail``. Units are never cut, so the file stays valid UTF-8."""
    body = b"".join(unit * (size // len(unit)) for unit, size in units)
    room = EIGHT_MIB - len(head) - len(body) - len(tail)
    assert room >= 0
    fill = filler * (room // len(filler))
    return head + body + fill + b" " * (room - len(fill)) + tail


_NOTEBOOK_HEAD = (b'<html><head><title></title></head><body><div class="bodyContainer">'
                  b'<div class="bookTitle">Slow Book</div><div class="authors">Slow, Author</div>\n'
                  b'<div class="noteHeading">Highlight(<span class="highlight_yellow">yellow</span>)'
                  b' - Location 1</div><div class="noteText">')
_CLIPPING_HEAD = b"Slow Book (Author, Slow)\r\n- Your Highlight on Location "
_CLIPPING_TAIL = b"\r\n\r\nA passage.\r\n==========\r\n"

SLOW = {
    # html.parser re-scans an unclosed comment from its start on every piece it is fed.
    "notebook-unclosed-comments": _fill(_NOTEBOOK_HEAD, [], b"<!-- unclosed <!-- comment ", b""),
    "notebook-end-tag-runs": _fill(_NOTEBOOK_HEAD, [(b"</", 4 * MIB)], b"</ </a </", b""),
    "notebook-attribute-soup": _fill(_NOTEBOOK_HEAD, [],
                                     b"<div a=b c=\"d e='f g=h i ", b""),
    "notebook-mixed": _fill(_NOTEBOOK_HEAD, [(b"<!--", 2 * MIB), (b"</", 2 * MIB)],
                            b'<a b="c d=e </x f=\'', b""),
    # One meta line of 8 MiB: runs of digits, spaces and dashes that a pattern with overlapping
    # quantifiers would retry from every position.
    "clippings-one-meta-line": _fill(
        _CLIPPING_HEAD, [(b"1", 2 * MIB), (b"x", 1), (b" ", 2 * MIB), (b"x", 1),
                         (b"1-", MIB), (b"x", 1), (b"1 \xe2\x80\x93 ", MIB)],
        b"| Added on Friday, March 1, 2024 9:12:45 ", _CLIPPING_TAIL),
    # One quoted field of 8 MiB, with escaped quotes, commas and line breaks inside it.
    "csv-one-quoted-field": _fill(
        (GR_HEADER + "\n" + ",".join(["1", "Slow Book", "Slow Author", *[""] * 4, "0", "0",
                                      *[""] * 9, "read"]) + ',"').encode(), [],
        b'x""y,\r\nz ', b'",,,0,0\n'),
}


@pytest.mark.parametrize("name", sorted(SLOW))
def test_files_built_to_be_slow_finish_or_are_refused_within_3_seconds(hf, name) -> None:
    blob = SLOW[name]
    parsed, error, seconds = parse(hf, blob)
    assert seconds < 3.0, (name, round(seconds, 2))
    if error is not None:
        assert_carries_nothing_of(error, blob)
    else:
        assert_clean(parsed)


# ---- the module ----------------------------------------------------------------------------------------

def test_the_parser_module_logs_prints_fetches_and_decompresses_nothing() -> None:
    """Part 2: pure functions, no logging, no print (``tests/hosted/test_audit.py`` does not gate
    modules outside ``app/hosted``); part 3.7: never an XML parser or lxml; part 3.2: nothing is
    ever decompressed; no file, socket or database."""
    source = MODULE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    banned = {"logging", "socket", "urllib", "http", "httpx", "requests", "aiohttp", "lxml", "xml",
              "defusedxml", "subprocess", "sqlite3", "psycopg", "zipfile", "gzip", "bz2", "lzma",
              "zlib", "tarfile", "shutil", "tempfile", "pickle"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            names = []
        for name in names:
            assert name.split(".")[0] not in banned, name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"print", "open", "exec", "eval", "__import__"}, node.func.id
    # The lead's review 3: the module says it relies on html.parser's 2025 fixes (3.12.16).
    assert "html.parser" in source and "3.12" in source


def test_highlight_fingerprints_fold_case_and_whitespace_and_tell_notes_apart(hf) -> None:
    """Part 5: sha256(casefold(ws(text)) + NUL + casefold(ws(note or "")))[:32]."""
    expected = hashlib.sha256("it is a truth\x00".encode()).hexdigest()[:32]
    assert hf.fingerprint("It  is a\nTRUTH", None) == expected == hf.fingerprint("it is a truth", "")
    assert hf.fingerprint("It is a truth", "a note") != expected
    assert re.fullmatch(r"[0-9a-f]{32}", hf.fingerprint("x", "y"))
