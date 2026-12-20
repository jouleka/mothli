"""Reads the files other reading apps let a reader export into plain records: the books they have
read or mean to read, and the highlights and notes they made there (ADR 0059 parts 2 and 3).

    Goodreads    goodreads_library_export.csv   (My Books > Tools > Import and export)
    StoryGraph   the export CSV                 (Manage Account > Export StoryGraph Library)
    Kindle       My Clippings.txt               (the "documents" folder of an e-ink Kindle)
    Kindle app   the notebook a phone or tablet exports (an HTML file sent by email)
    Kindle       the e-reader's emailed "Export notes" CSV
    Libby        a Timeline as a spreadsheet (CSV) or as data (JSON), or a Reading Journey (JSON)
    Readwise     the CSV export of all highlights
    KOReader     its highlight export (JSON)
    Calibre      a CSV catalogue of a library
    anything     a spreadsheet (CSV or TSV) with a title column and an author column

One parser for every client, local and hosted: the web and the apps send the file and the server
reads it here. Pure functions: no I/O, no network, no database, no clock but the deadline, and
nothing logged or printed. The format is told by what is in the file, never by its name or type.
Every refusal is a ``HistoryFileError`` whose code is from a closed set and whose message is a
fixed line for the reader; nothing of the file is ever in a message.

What comes out is only the fields of ``Book`` and ``Highlight``. Private notes, custom shelf
names, moods, tags, library cards, Amazon ids and colours are read only where a status needs them
(Goodreads' ``Bookshelves``) and are never returned.

The Kindle notebook is read with the standard library's ``html.parser``, a tokenizer that reads no
DTD, expands no entity beyond HTML5's fixed table and fetches nothing. Its linear-time behaviour on
hostile input (unclosed comments and declarations, runs of ``</``, attribute soup) depends on the
2025 fixes to that module, which the image's Python (3.12.16, ``deploy/Dockerfile``) carries; the
markup is fed in 64 KiB pieces with the deadline checked between them, so a slow piece cannot run
on past it.
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html import unescape
from html.parser import HTMLParser
from typing import Literal, TypedDict

from app.match_keys import author_key, title_key

Source = Literal["goodreads", "storygraph", "kindle", "libby", "readwise", "koreader", "calibre", "other"]
Status = Literal["read", "reading", "want", "abandoned"]


class Book(TypedDict):
    """A book the reader listed in another app: the local ``ImportedBook`` fields."""

    title: str
    author: str
    isbn: str | None
    status: Status | None
    rating: float | None
    finished_on: str | None
    added_on: str | None
    review: str | None


class Highlight(TypedDict):
    """A passage the reader marked, or a note they wrote: the local ``ImportedHighlight`` fields."""

    title: str
    author: str
    text: str
    note: str | None
    location: str | None
    position: float | None
    made_at: str | None


@dataclass(frozen=True)
class ParsedHistory:
    source: Source
    books: tuple[Book, ...]
    highlights: tuple[Highlight, ...]


HOSTED_MAX_UPLOAD_BYTES = 8 * 1024 * 1024
LOCAL_MAX_UPLOAD_BYTES = 64 * 1024 * 1024
# Rows, not bytes, set how long an import takes (31,000 rows took 3 s on the stack): 25,000 keeps a
# full file well inside the deadline.
HOSTED_MAX_ROWS = 25_000
LOCAL_MAX_ROWS = 300_000
HOSTED_SECONDS = 10.0
LOCAL_SECONDS = 120.0

# The line the reader is shown for each refusal (ADR 0059 part 6). The routes' own refusals are
# here too, so the words live in one place.
MESSAGES = {
    "file_too_large": ("This file is larger than Mothli can read at once ({megabytes} MB), so "
                       "nothing was brought in."),
    "encoded_upload": ("This upload was compressed on the way, which Mothli doesn’t accept. "
                       "Please try again."),
    "bad_upload": "Bring one file at a time.",
    "empty_file": "This file is empty, so there was nothing to bring in.",
    "nothing_found": "There is nothing in this file to bring in.",
    # Zip, gzip, bzip2, xz, 7z and RAR alike (``_refuse_by_magic``).
    "archive": ("This is a compressed file (a zip or similar). Open it on your device, then "
                "bring the file inside it."),
    "book_file": "This is a book, not a reading history. Add it to your shelf instead.",
    "database": ("Kobo and Apple Books databases can’t be brought in here. Readwise can bring "
                 "your Apple Books highlights: export them from Readwise as CSV and bring that "
                 "file."),
    "pdf": "This is a PDF. Bring the CSV, HTML, TXT or JSON file your reading app exports.",
    "not_text": "This doesn’t look like an export from a reading app.",
    "unknown_encoding": ("Mothli can’t read this file’s text encoding. Save it again as UTF-8 "
                         "(in a spreadsheet: “CSV UTF-8”), then bring it."),
    "unknown_format": ("Mothli couldn’t tell which app this file came from. A spreadsheet works "
                       "if it has a column for the title and one for the author."),
    "damaged": "This file looks damaged or cut short. Export it again, then bring the new file.",
    "too_many_columns": ("This file has more columns than any reading app writes, so Mothli "
                         "didn’t read it."),
    "too_many_rows": "This file has more entries than Mothli can bring in at once.",
    "too_slow": "This file took too long to read, so nothing was brought in.",
    "unreadable": "Mothli couldn’t read this file.",
    "already_importing": ("Mothli is still reading the last file you brought. Give it a moment, "
                          "then try again."),
    "too_many_imports": ("You’ve brought in a lot of files in the last hour. Please try again a "
                         "little later."),
    "history_busy": ("Mothli is busy reading other files just now, so nothing was brought in. "
                     "Please try again in a minute."),
    "not_saved": ("Mothli couldn’t save your history just now, so nothing was brought in. "
                  "Please try again in a moment."),
}


def too_large_detail(limit: int) -> dict:
    """The 413 refusal for a file over ``limit`` bytes: the constant limit, never the file's size."""
    return {"code": "file_too_large",
            "message": MESSAGES["file_too_large"].format(megabytes=limit // (1024 * 1024)),
            "limit": limit}


class HistoryFileError(ValueError):
    """A file this parser will not read. ``code`` is one of ``MESSAGES``; the message is its fixed
    line, never anything from the file."""

    def __init__(self, code: str) -> None:
        super().__init__(MESSAGES[code])
        self.code = code

    def __reduce__(self):
        # Rebuilt from its code when it crosses from the hosted parse's process.
        return HistoryFileError, (self.code,)


# The local caps on each field (app/api/history.py's request models).
TITLE, AUTHOR, REVIEW, TEXT, LOCATION = 500, 300, 20_000, 8_000, 80
_MAX_COLUMNS = 200
_PIECE = 64 * 1024
# A tag, comment or declaration still unfinished after this much markup is no export's.
_PENDING = _PIECE
# A "<" that cannot open a tag, comment or declaration is text to html.parser, which hands each
# one on alone (8 MiB of them took 4 s), and as "&lt;" each costs a call to unescape. It goes in
# as NUL, which no file read this far holds (_text refuses one), and handle_data turns it back.
_NOT_A_TAG = re.compile(r"<(?![A-Za-z/!?])")
_LESS_THAN = "\x00"
# Tags and character references read in one file: a notebook writes about ten a passage and a
# review a few a paragraph. html.parser takes about 1.5 µs a tag, so 8 MiB of "<b>" took 4 s here
# and 10 s on the server, and a reference costs about as much.
_TAGS_A_ROW = 16
_TAGS_ANYWAY = 20_000
# Objects and values (about one a comma) in one JSON file: a Libby timeline item has 4 and 16,
# a KOReader highlight 1 and 7. json.loads builds them all before a row is counted.
_OBJECTS_A_ROW = 8
_VALUES_A_ROW = 32
# A header and the lines before it are short; a line this long is no export's, and splitting it
# into columns three ways took 400 MB.
_HEADER_LINE = 64 * 1024
# Lines of a table are read a piece of this size at a time. A line longer than two pieces may
# hold a long review, but not this many separators: csv would make each field a Python object
# (8 MiB of commas took 170 MB) before the row could be counted too wide.
_LINES_PIECE = 1024 * 1024
_LONG_LINE_SEPARATORS = 100_000
# The longest Kindle meta line read: a real one is under 200 characters.
_META = 500
# Python's default (131,072 characters) raises on a long field; the field is read, then clipped.
csv.field_size_limit(LOCAL_MAX_UPLOAD_BYTES)


class _Clock:
    """The deadline, looked at every 1,000 records and between pieces of markup."""

    __slots__ = ("_deadline", "_count")

    def __init__(self, deadline: float) -> None:
        self._deadline = deadline
        self._count = 0

    def check(self) -> None:
        if time.monotonic() > self._deadline:
            raise HistoryFileError("too_slow")

    def tick(self) -> None:
        self._count += 1
        if self._count % 1000 == 0:
            self.check()


# ---- text hygiene (part 3.10) ---------------------------------------------------------------

_NONCHARACTERS = "\ufdd0-\ufdef" + "".join(
    f"{chr(plane * 0x10000 + 0xFFFE)}{chr(plane * 0x10000 + 0xFFFF)}" for plane in range(17))
# C0 but newline, DEL, C1, every invisible format character (Unicode's Cf: soft hyphen, zero-width
# space, word joiner, invisible operators, BOM, bidi marks, embeddings, overrides and isolates,
# interlinear annotation, tag characters, ...), the Hangul fillers that draw as blanks, and
# noncharacters. ZWJ and ZWNJ (U+200C, U+200D) stay: emoji, Persian and Indic scripts need them.
_UNWANTED = re.compile(
    "[\x00-\x09\x0b-\x1f\x7f-\x9f\xad\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2"
    "\u115f\u1160\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\u3164"
    "\ufeff\uffa0\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f\U0001bca0-\U0001bca3"
    "\U0001d173-\U0001d17a\U000e0000-\U000e007f" + _NONCHARACTERS + "]")
# The Braille blank (U+2800) is Braille's space between words: a space, so a title made of it
# alone is still empty, and a Braille title keeps its words apart.
_LINE_BREAKS = str.maketrans({"\t": " ", "\u2800": " ", "\r": "\n", "\u2028": "\n",
                              "\u2029": "\n", "\x85": "\n"})


def _clean(text, limit: int, *, long: bool = False) -> str:
    """One field as it is kept: controls, bidi and invisible characters gone, a title or an
    author on one line, NFC, clipped to ``limit`` without leaving a mark cut from its letter."""
    if not isinstance(text, str) or not text:
        return ""
    text = _UNWANTED.sub("", text.replace("\r\n", "\n").translate(_LINE_BREAKS))
    text = text.strip() if long else " ".join(text.split())
    text = unicodedata.normalize("NFC", text)
    if len(text) > limit:
        text = text[:limit]
        while text and unicodedata.combining(text[-1]):
            text = text[:-1]
        text = text.rstrip()
    return text


def _or_none(text, limit: int, *, long: bool = False) -> str | None:
    return _clean(text, limit, long=long) or None


class _Text(HTMLParser):
    """The words of some HTML: tags go, ``<br>`` is a line break, script and style are dropped.
    Words past ``limit`` characters are not kept: the field is clipped below that anyway."""

    def __init__(self, limit: int) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._room = limit
        self._hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._hidden += 1
        elif tag == "br":
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._hidden:
            self._hidden -= 1

    def handle_data(self, data):
        if not self._hidden and self._room > 0:
            self.parts.append(data[:self._room].replace(_LESS_THAN, "<"))
            self._room -= len(data)


def _feed(parser: HTMLParser, markup: str, clock: _Clock) -> None:
    for at in range(0, len(markup), _PIECE):
        # A piece at a time: over the whole markup the substitution held each run between two
        # "<" as a string of its own (240 MB for 8 MiB of "<Ā"). One character more is looked at,
        # for a "<" ending the piece, and dropped: the substitution keeps every length.
        parser.feed(_NOT_A_TAG.sub(_LESS_THAN, markup[at:at + _PIECE + 1])[:_PIECE])
        clock.check()
        # html.parser holds what it cannot finish yet in ``rawdata`` and reads it again from its
        # start with each piece fed after, so one endless tag would take time growing with the
        # square of its length.
        if len(parser.rawdata) > _PENDING:
            raise HistoryFileError("damaged")
    # What html.parser still holds at the end is words, or a "<" + letter or "<!--" that never
    # closed; close() would drop the second with everything after it ("a<b and more" -> "a").
    rest, parser.rawdata = parser.rawdata, ""
    if rest:
        parser.handle_data(unescape(rest))
    parser.close()


def _review(text: str, clock: _Clock) -> str | None:
    """A review as words: Goodreads and other apps write it as HTML."""
    if "<" in text or "&" in text:
        words = _Text(2 * REVIEW)
        _feed(words, text, clock)
        text = "".join(words.parts)
    return _or_none(text, REVIEW, long=True)


# ---- small readers --------------------------------------------------------------------------

_ISO_DAY = re.compile(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})")
_DOTTED_DAY = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")
_SLASHED_DAY = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")


def _date(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _day(text) -> str | None:
    """A day as YYYY-MM-DD. ISO and yyyy/mm/dd (the last one counts, so "2021/05/01-2021/05/03"
    is the 3rd); dd.mm.yyyy; a/b/yyyy only when the order of day and month cannot matter: both
    sides the same, or one above 12. 3/5/2024 is March or May, so it is no day."""
    if not isinstance(text, str) or not text:
        return None
    found = None
    for found in _ISO_DAY.finditer(text):
        pass
    if found:
        return _date(int(found[1]), int(found[2]), int(found[3]))
    if found := _DOTTED_DAY.search(text):
        return _date(int(found[3]), int(found[2]), int(found[1]))
    if found := _SLASHED_DAY.search(text):
        first, second, year = int(found[1]), int(found[2]), int(found[3])
        if first > 12 or first == second:
            return _date(year, second, first)
        if second > 12:
            return _date(year, first, second)
    return None


_ISBN_RUN = re.compile(r"[0-9Xx-]+")


def _isbn_valid(digits: str) -> bool:
    if len(digits) == 13 and digits.isdigit():
        return sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10 == 0
    if len(digits) == 10 and digits[:9].isdigit() and (digits[9].isdigit() or digits[9] == "X"):
        total = sum((10 - i) * (10 if d == "X" else int(d)) for i, d in enumerate(digits))
        return total % 11 == 0
    return False


def _isbn(*candidates) -> str | None:
    """The first 10- or 13-digit run with a valid checksum: ``="0141439513"`` (Goodreads),
    ``[0140434089]`` (LibraryThing); an ASIN, a StoryGraph id or Excel's ``9.78E+12`` is none."""
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        for run in _ISBN_RUN.findall(candidate):
            digits = run.replace("-", "").upper()
            if _isbn_valid(digits):
                return digits
    return None


_NUMBER = re.compile(r"\s*(\d{1,9}(?:[.,]\d{1,9})?)(?!\d)")


def _number(text) -> float | None:
    """The number a field starts with; a decimal comma is a decimal point."""
    found = _NUMBER.match(text) if isinstance(text, str) else None
    return float(found[1].replace(",", ".")) if found else None


def _stars(text) -> float | None:
    """A rating out of five; 0 is "not rated"."""
    value = _number(text)
    return value if value is not None and 0 < value <= 5 else None


def _byline(names: str) -> str:
    """Kindle writes "Austen, Jane" and "Gaiman, Neil;Pratchett, Terry": turned the usual way round."""
    turned = []
    for name in names.split(";"):
        parts = [part.strip() for part in name.split(",")]
        turned.append(f"{parts[1]} {parts[0]}" if len(parts) == 2 and all(parts) else name.strip())
    return ", ".join(name for name in turned if name)


def _stamp(value) -> str | None:
    """Epoch milliseconds as UTC YYYY-MM-DDTHH:MM:SS; anything not a number is none."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    except (OverflowError, ValueError, OSError):
        return None


def _utc(text) -> str | None:
    """An ISO-8601 time (Readwise's "2024-03-04 07:30:00+00:00") in UTC; one with no zone is
    kept as written."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        at = datetime.fromisoformat(text.strip()[:40])
    except ValueError:
        return None
    if at.tzinfo is not None:
        at = at.astimezone(UTC)
    return at.strftime("%Y-%m-%dT%H:%M:%S")


def _book(title, author, **fields) -> Book | None:
    title = _clean(title, TITLE)
    if not title:
        return None
    book: Book = {"title": title, "author": _clean(author, AUTHOR), "isbn": None, "status": None,
                  "rating": None, "finished_on": None, "added_on": None, "review": None}
    book.update(fields)
    return book


def _highlight(title, author, text, note, location, position, made_at) -> Highlight | None:
    title = _clean(title, TITLE)
    text = _clean(text, TEXT, long=True)
    note = _or_none(note, TEXT, long=True)
    if not title or not (text or note):
        return None
    if position is not None and not 0 <= position <= 1e9:
        position = None
    return {"title": title, "author": _clean(author, AUTHOR), "text": text, "note": note,
            "location": _or_none(location, LOCATION), "position": position, "made_at": made_at}


# ---- statuses -------------------------------------------------------------------------------

_GOODREADS_SHELVES = {"read": "read", "currently-reading": "reading", "to-read": "want"}
_STORYGRAPH_STATUS = {"read": "read", "currently-reading": "reading", "to-read": "want",
                      "did-not-finish": "abandoned", "paused": "reading"}
# "to-be-read", "unread", "owned-unread" and "not read" are shelves of books not read yet, so
# they are tried first; "read", "finished" and "done" count only as whole words. "Didn't finish"
# is given up, not finished; "Finished reading" is finished, not reading.
_WANT = re.compile(r"to[- ]?(?:be[- ]?)?read|\bunread\b|\bnot[- ]?(?:yet[- ]?)?read\b|want|wish|tbr|plan")
_ABANDONED = re.compile(r"dnf|did[- ]not[- ]finish|\bdidn[’']?t[- ]finish|abandon|dropped|gave up")
_DONE = re.compile(r"\b(?:finished|done|completed)\b")
_READING = re.compile(r"current|reading|progress|started|paused")
_READ = re.compile(r"\b(?:re-?)?read\b|\bfinish(?:ed)?\b|\bcompleted?\b|\bdone\b")


def _status_word(text) -> Status | None:
    """"to-read", "Currently reading", "DNF", "Finished": the words apps and people use for a shelf."""
    word = text.strip().lower() if isinstance(text, str) else ""
    if not word:
        return None
    for pattern, status in ((_WANT, "want"), (_ABANDONED, "abandoned"), (_DONE, "read"),
                            (_READING, "reading"), (_READ, "read")):
        if pattern.search(word):
            return status
    return None


# ---- delimited text (CSV, TSV, semicolons) ---------------------------------------------------

_TITLES = ("title", "book title", "name", "book", "titel", "titre", "título", "titolo")
_AUTHORS = ("author", "authors", "author(s)", "book author", "creator", "writer",
            "primary author", "author l f", "auteur", "autor", "autore")
_STATUSES = ("exclusive shelf", "read status", "status", "shelf", "bookshelf", "state",
             "reading status")
_RATINGS = ("my rating", "star rating", "rating", "stars", "score")
_FINISHED = ("date read", "last date read", "date finished", "finished", "finished at",
             "read at", "end date", "date ended", "date completed", "gelesen am")
_ADDED = ("date added", "added", "created at", "timestamp", "start date", "date started",
          "entry date", "acquired")
_ISBN13S = ("isbn13", "isbn 13")
_ISBNS = ("isbn", "isbn10", "isbn 10", "isbn/uid", "isbns", "ean")
_REVIEWS = ("my review", "review", "notes", "comments", "comment")
_KNOWN = frozenset((*_TITLES, *_AUTHORS, *_STATUSES, *_RATINGS, *_FINISHED, *_ADDED, *_ISBN13S,
                    *_ISBNS, *_REVIEWS, "bookshelves", "dates read", "annotation type",
                    "location", "starred?", "annotation", "highlight", "note", "location type",
                    "highlighted at", "activity", "title sort", "author sort"))
_DELIMITERS = (",", ";", "\t")
_SPACING = re.compile(r"[\s_-]+")


def _column(name: str) -> str:
    return _SPACING.sub(" ", name.strip().lower()).strip()


def _kind(columns: set[str]) -> str | None:
    """Which app wrote a table with these columns, or None when they name no known set."""
    if "exclusive shelf" in columns:
        return "goodreads"
    if "read status" in columns:
        return "storygraph"
    if {"annotation type", "location"} <= columns:
        return "kindle_notes"
    if {"highlight", "book title"} <= columns:
        return "readwise"
    if {"title", "author", "activity", "timestamp"} <= columns:
        return "libby"
    if columns.intersection(_TITLES) and columns.intersection(_AUTHORS):
        return "calibre" if {"title sort", "author sort"} & columns else "other"
    return None


def _split(line: str, delimiter: str) -> list[str]:
    try:
        return next(csv.reader([line], delimiter=delimiter), [])
    except csv.Error:
        return []


def _lines(text: str):
    """The text's lines with their endings, as ``io.StringIO(text, newline="")`` gives them, read
    a piece at a time: one StringIO of the whole holds it at four bytes a character. A piece ends
    after a line end, so no line is cut."""
    at = 0
    while at < len(text):
        end = _LINE_END.search(text, min(at + _LINES_PIECE, len(text)))
        piece = text[at:end.end() if end else len(text)]
        if len(piece) > 2 * _LINES_PIECE and \
                sum(piece.count(separator) for separator in _DELIMITERS) > _LONG_LINE_SEPARATORS:
            raise HistoryFileError("too_many_columns")
        yield from io.StringIO(piece, newline="")
        at += len(piece)


def _header(lines) -> tuple[str, list[str], str, list[str]]:
    """(kind, columns, delimiter, the non-empty lines before the header): the header is the first
    of the first 10 non-empty lines that names a known set of columns, split by whichever of
    comma, semicolon and tab finds the most known columns in it (ties go to the comma)."""
    before = []
    while len(before) < 10:
        line = next(lines, "")
        if not line:
            break
        # No export's header or preamble is this long: only its start is split. A header naming
        # known columns there has too many of them; any other such line is no export's.
        long = len(line) > _HEADER_LINE
        line = line[:_HEADER_LINE]
        if not line.strip():
            continue
        best, columns = ",", []
        for delimiter in _DELIMITERS:
            names = [_column(name) for name in _split(line, delimiter)]
            if sum(name in _KNOWN for name in names) > sum(name in _KNOWN for name in columns):
                best, columns = delimiter, names
        kind = _kind(set(columns))
        if kind is not None:
            if long or len(columns) > _MAX_COLUMNS:
                raise HistoryFileError("too_many_columns")
            return kind, columns, best, before
        if long:
            raise HistoryFileError("unknown_format")
        before.append(line)
    raise HistoryFileError("unknown_format")


def _rows(lines, columns: list[str], delimiter: str, max_rows: int, clock: _Clock):
    """Each data row as {column: value}, short rows padded, one at a time. Refused, not cut short:
    a damaged quote, a row wider than any app writes, or more rows than ``max_rows``."""
    count = 0
    try:
        for fields in csv.reader(lines, delimiter=delimiter, strict=True):
            clock.tick()
            if not any(field.strip() for field in fields):
                continue
            if len(fields) > _MAX_COLUMNS:
                raise HistoryFileError("too_many_columns")
            if count >= max_rows:
                raise HistoryFileError("too_many_rows")
            count += 1
            yield dict(zip(columns, fields + [""] * (len(columns) - len(fields))))
    except csv.Error as exc:
        raise HistoryFileError("damaged") from exc


def _first(row: dict, names) -> str:
    for name in names:
        value = row.get(name)
        if value and value.strip():
            return value
    return ""


def _goodreads(rows, clock):
    books = []
    for row in rows:
        shelf = row.get("exclusive shelf", "").strip().lower()
        status = (_GOODREADS_SHELVES.get(shelf) or _status_word(shelf)
                  or _status_word(row.get("bookshelves", "")))
        books.append(_book(row.get("title"), row.get("author"),
                           isbn=_isbn(row.get("isbn13"), row.get("isbn")), status=status,
                           rating=_stars(row.get("my rating")),
                           finished_on=_day(row.get("date read")),
                           added_on=_day(row.get("date added")),
                           review=_review(row.get("my review", ""), clock)))
    return "goodreads", books, []


def _storygraph(rows):
    books = []
    for row in rows:
        books.append(_book(
            row.get("title"), row.get("authors"), isbn=_isbn(row.get("isbn/uid")),
            status=_STORYGRAPH_STATUS.get(row.get("read status", "").strip().lower()),
            rating=_stars(row.get("star rating")),
            finished_on=_day(row.get("last date read")) or _day(row.get("dates read")),
            added_on=_day(row.get("date added")),
            review=_or_none(row.get("review"), REVIEW, long=True)))
    return "storygraph", books, []


def _table(rows, clock, source):
    """Any table of books with a title and an author: Calibre's catalogue, LibraryThing, a
    tracker's export, a spreadsheet."""
    books = []
    for row in rows:
        rating = _number(_first(row, _RATINGS))
        books.append(_book(
            _first(row, _TITLES), re.sub(r"\s+&\s+", ", ", _first(row, _AUTHORS)),
            isbn=_isbn(_first(row, _ISBN13S), _first(row, _ISBNS)),
            status=_status_word(_first(row, _STATUSES)),
            # Calibre and some trackers count to ten.
            rating=(min(rating / 2, 5) if rating > 5 else rating) if rating else None,
            finished_on=_day(_first(row, _FINISHED)), added_on=_day(_first(row, _ADDED)),
            review=_review(_first(row, _REVIEWS), clock)))
    return source, books, []


def _readwise(rows):
    highlights = []
    for row in rows:
        kind = row.get("location type", "").strip().lower()
        # Articles and podcasts, as the token route skips everything but books.
        if kind in ("order", "time_offset"):
            continue
        place = re.match(r"\s*(\d{1,9})(?!\d)", row.get("location", ""))
        number = int(place[1]) if place else None
        label = "Page" if "page" in kind else "Location" if "location" in kind else None
        highlights.append(_highlight(
            row.get("book title"), row.get("book author"), row.get("highlight"), row.get("note"),
            f"{label} {number}" if label and number is not None else None, number,
            _utc(row.get("highlighted at"))))
    return "readwise", [], highlights


def _libby_rows(rows):
    """Libby's timeline spreadsheet: one row per loan, return, hold or renewal. Each book once,
    with no status (a loan is not proof it was finished), added on its earliest event."""
    found: dict[tuple, dict] = {}
    for row in rows:
        title, author = _clean(row.get("title"), TITLE), _clean(row.get("author"), AUTHOR)
        if not title:
            continue
        at = _libby_day(row.get("timestamp", ""))
        book = found.setdefault((title, author), {"isbn": None, "added_on": None})
        book["isbn"] = book["isbn"] or _isbn(row.get("isbn"))
        if at and (book["added_on"] is None or at < book["added_on"]):
            book["added_on"] = at
    return "libby", [_book(title, author, **fields)
                     for (title, author), fields in found.items()], []


_SHORT_US = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2})\b")


def _libby_day(text: str) -> str | None:
    """ISO-8601, ``m/d/yy H:MM`` or epoch milliseconds, as a UTC day."""
    text = text.strip()
    if text.isdigit() and len(text) <= 16:
        stamp = _stamp(int(text))
        return stamp[:10] if stamp else None
    if found := _SHORT_US.match(text):
        return _date(2000 + int(found[3]), int(found[1]), int(found[2]))
    at = _utc(text)
    return at[:10] if at else _day(text)


def _kindle_notes(rows, before, delimiter):
    """The e-ink Kindle's emailed CSV: the book's title on the preamble's second line and its
    authors on the line starting "by", then one row per highlight or note."""
    said = [cells[0].strip() for cells in (_split(line, delimiter) for line in before)
            if cells and cells[0].strip()]
    title = said[1] if len(said) > 1 else ""
    author = next((line[3:] for line in said[2:] if line.lower().startswith("by ")), "")
    marks: list[dict] = []
    for row in rows:
        kind = row.get("annotation type", "").strip().lower()
        where = _clean(row.get("location"), LOCATION)
        place = re.search(r"\d{1,3}(?:[.,]\d{3})+|\d{1,9}", where)
        position = int(re.sub(r"[.,]", "", place[0])) if place else None
        words = row.get("annotation", "")
        if kind.startswith("note"):
            last = marks[-1] if marks else None
            if last and last["note"] is None and last["text"] and last["location"] == where:
                last["note"] = words
                continue
            marks.append({"text": "", "note": words, "location": where, "position": position})
        elif kind.startswith("highlight"):
            marks.append({"text": words, "note": None, "location": where, "position": position})
    highlights = [_highlight(title, author, mark["text"], mark["note"], mark["location"],
                             mark["position"], None) for mark in marks]
    book = _book(title, author)
    return "kindle", [book] if any(highlights) else [], highlights


def _delimited(text: str, max_rows: int, clock: _Clock):
    lines = _lines(text)
    kind, columns, delimiter, before = _header(lines)
    if kind in ("goodreads", "calibre", "other"):
        _few_tags(text, max_rows)
    rows = _rows(lines, columns, delimiter, max_rows, clock)
    if kind == "goodreads":
        return _goodreads(rows, clock)
    if kind == "storygraph":
        return _storygraph(rows)
    if kind == "kindle_notes":
        return _kindle_notes(rows, before, delimiter)
    if kind == "readwise":
        return _readwise(rows)
    if kind == "libby":
        return _libby_rows(rows)
    return _table(rows, clock, kind)


# ---- Kindle My Clippings.txt (part 3.8) -------------------------------------------------------

_SEPARATOR = re.compile(r"^==========[ \t]*\r?$", re.MULTILINE)
_LINE_END = re.compile(r"\r\n|\r|\n")
_NOTE_WORDS = ("note", "notiz", "nota", "remarque", "notitie", "notatk", "заметк", "メモ", "笔记")
_BOOKMARK_WORDS = ("bookmark", "lesezeichen", "signet", "marcador", "segnalibro", "bladwijzer",
                   "zakładk", "закладк", "ブックマーク", "书签")
_PAGE_WORDS = ("page", "seite", "página", "pagina", "strona", "stronie", "стр", "ページ", "页")
_RANGE = re.compile(r"(\d{1,9})(?:\s*(?:-|–|t/m)\s*(\d{1,9}))?")
_CLIPPING_LIMIT = "<you have reached the clipping limit for this item>"
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([AaPp])\.?\s*[Mm]\b)?")
_CJK_DAY = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
# Chinese and Japanese write the half of the day before the time: 下午9:25:22, 午前0:05.
_CJK_PM = ("下午", "午後")
_CJK_AM = ("上午", "午前")
_WORD = re.compile(r"\d+|[^\W\d_]+")
_MONTH_NAMES = (
    # English, German, French, Spanish, Italian, Dutch, Portuguese, Polish and Russian (the last
    # two as the device writes them, in the genitive, and as dictionaries do).
    ("january", "januar", "jänner", "janvier", "enero", "gennaio", "januari", "janeiro",
     "stycznia", "styczeń", "января", "январь"),
    ("february", "februar", "février", "febrero", "febbraio", "februari", "fevereiro",
     "lutego", "luty", "февраля", "февраль"),
    ("march", "märz", "mars", "marzo", "maart", "março", "marca", "marzec", "марта", "март"),
    ("april", "avril", "abril", "aprile", "kwietnia", "kwiecień", "апреля", "апрель"),
    ("may", "mai", "mayo", "maggio", "mei", "maio", "maja", "maj", "мая", "май"),
    ("june", "juni", "juin", "junio", "giugno", "junho", "czerwca", "czerwiec", "июня", "июнь"),
    ("july", "juli", "juillet", "julio", "luglio", "julho", "lipca", "lipiec", "июля", "июль"),
    ("august", "août", "agosto", "augustus", "sierpnia", "sierpień", "августа", "август"),
    ("september", "septembre", "septiembre", "setiembre", "settembre", "setembro", "września",
     "wrzesień", "сентября", "сентябрь"),
    ("october", "oktober", "octobre", "octubre", "ottobre", "outubro", "października",
     "październik", "октября", "октябрь"),
    ("november", "novembre", "noviembre", "novembro", "listopada", "listopad", "ноября",
     "ноябрь"),
    ("december", "dezember", "décembre", "diciembre", "dicembre", "dezembro", "grudnia",
     "grudzień", "декабря", "декабрь"),
)
_MONTHS = {name: number for number, names in enumerate(_MONTH_NAMES, 1) for name in names}


def _clipping_time(stamp: str) -> str | None:
    """The device's local time as written, YYYY-MM-DDTHH:MM:SS, in any of its languages: a month
    name or 年月日, a 4-digit year (2 digits on old firmware), 12- or 24-hour time. A trailing
    GMT offset is dropped, never applied."""
    stamp = unicodedata.normalize("NFC", stamp)
    if (cut := stamp.find("GMT")) >= 0:
        stamp = stamp[:cut]
    clock = _TIME.search(stamp)
    if not clock:
        return None
    hour, minute, second = int(clock[1]), int(clock[2]), int(clock[3] or 0)
    said = stamp[:clock.start()].rstrip()
    if clock[4]:
        hour = hour % 12 + (12 if clock[4] in "Pp" else 0)
    elif said.endswith(_CJK_PM):
        hour = hour % 12 + 12
    elif said.endswith(_CJK_AM):
        hour %= 12
    rest = stamp[:clock.start()] + " " + stamp[clock.end():]
    if found := _CJK_DAY.search(rest):
        year, month, day = int(found[1]), int(found[2]), int(found[3])
    else:
        words = _WORD.findall(rest)
        month = next((_MONTHS[word.casefold()] for word in words if word.casefold() in _MONTHS), None)
        numbers = [word for word in words if word.isdigit()]
        years = [number for number in numbers if len(number) == 4]
        if month is None or not numbers:
            return None
        if years:
            year = int(years[0])
            day = int(next((number for number in numbers if len(number) <= 2), "0"))
        elif len(numbers) >= 2 and len(numbers[1]) == 2:
            day, year = int(numbers[0]), 2000 + int(numbers[1])
        else:
            return None
    try:
        return datetime(year, month, day, hour, minute, second).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _place(segments: list[str]):
    """(label, start, end) from the meta line's segments before the date: a location in any of
    its languages ("Location 62-64", "bei Position 70-72", "locatie 10 t/m 12", "Loc. 143-46"),
    else a page."""
    found = None
    for segment in segments:
        is_page = any(word in segment.lower() for word in _PAGE_WORDS)
        numbers = _RANGE.search(segment)
        if not numbers:
            continue
        start, end = int(numbers[1]), numbers[2]
        if end is not None:
            # "143-46" is 143 to 146.
            if len(end) < len(numbers[1]):
                end = numbers[1][:len(numbers[1]) - len(end)] + end
            end = int(end)
        if not is_page:
            return "Location", start, end
        found = found or ("Page", start, end)
    return found


def _clippings(text: str, max_rows: int, clock: _Clock):
    clippings = []
    for block in _SEPARATOR.split(text):
        clock.tick()
        lines = _LINE_END.split(block)
        while lines and not lines[0].strip():
            lines.pop(0)
        if len(lines) < 2:
            continue
        meta = lines[1].strip()[:_META]
        if not meta.startswith(("-", "–")):
            continue
        segments = meta.split("|")
        kind = segments[0].lower()
        body = "\n".join(lines[2:]).strip()
        if any(word in kind for word in _BOOKMARK_WORDS) or not body \
                or body.lower() == _CLIPPING_LIMIT:
            continue
        if len(clippings) >= max_rows:
            raise HistoryFileError("too_many_rows")
        heading = lines[0].strip()
        title, author = heading, ""
        if heading.endswith(")"):
            opening = heading.rfind("(", 0, len(heading) - 1)
            if opening >= 0 and ")" not in heading[opening + 1:-1]:
                title, author = heading[:opening], _byline(heading[opening + 1:-1])
        title, author = _clean(title, TITLE), _clean(author, AUTHOR)
        if not title:
            continue
        place = _place(segments[:-1] if len(segments) > 1 else segments)
        is_note = any(word in kind for word in _NOTE_WORDS)
        label, start, end = place or (None, None, None)
        clippings.append({
            "title": title, "author": author, "is_note": is_note,
            "text": "" if is_note else body, "note": body if is_note else None,
            "location": (f"{label} {start}" + (f"-{end}" if end is not None else "")) if place else None,
            "start": start, "end": start if end is None else end,
            "made_at": _clipping_time(segments[-1]) if len(segments) > 1 else None})
    return "kindle", [], _joined(_final_versions(clippings), clock)


def _final_versions(clippings: list[dict]) -> list[dict]:
    """Editing a highlight on the device leaves the shorter, earlier version in the file: keep the
    longest of those that begin alike at the same place."""
    kept: list[dict] = []
    longest: dict[tuple, int] = {}
    for clipping in clippings:
        if clipping["is_note"] or clipping["start"] is None:
            kept.append(clipping)
            continue
        key = (clipping["title"], clipping["author"], clipping["start"])
        at = longest.get(key)
        if at is None:
            longest[key] = len(kept)
            kept.append(clipping)
            continue
        earlier = kept[at]
        if len(clipping["text"]) > len(earlier["text"]) \
                and clipping["text"].startswith(earlier["text"][:20]):
            kept[at] = clipping
        elif not earlier["text"].startswith(clipping["text"][:20]):
            kept.append(clipping)
    return kept


def _joined(kept: list[dict], clock: _Clock) -> list[Highlight]:
    """A note belongs to the passage it was written on, when that passage is in the file: the
    range, in the same book, that holds the note's place."""
    by_book: dict[tuple, tuple[list[int], list[dict]]] = {}
    for clipping in sorted((c for c in kept if not c["is_note"] and c["start"] is not None),
                           key=lambda c: c["start"]):
        starts, marks = by_book.setdefault((clipping["title"], clipping["author"]), ([], []))
        starts.append(clipping["start"])
        marks.append(clipping)
    highlights = []
    for clipping in kept:
        clock.tick()
        if clipping["is_note"] and clipping["start"] is not None:
            starts, marks = by_book.get((clipping["title"], clipping["author"]), ([], []))
            at = bisect.bisect_right(starts, clipping["start"]) - 1
            # Look back over a few ranges at most: overlapping ranges are rare, and the search
            # stays linear in the file.
            for mark in marks[max(at - 7, 0):at + 1][::-1]:
                if mark["note"] is None and mark["end"] >= clipping["start"]:
                    mark["note"] = clipping["note"]
                    break
            else:
                highlights.append(clipping)
            continue
        highlights.append(clipping)
    return [_highlight(c["title"], c["author"], c["text"], c["note"], c["location"], c["start"],
                       c["made_at"]) for c in highlights]


# ---- the Kindle app's notebook (part 3.7) ----------------------------------------------------

_NOTEBOOK_CLASSES = ("bookTitle", "authors", "sectionHeading", "noteHeading", "noteText")
# How the notebook is known, as parsers.ts knew it: older Kindle apps quote with ' or not at all.
_NOTEBOOK_MARK = re.compile(r"class\s*=\s*[\"']?(?:noteHeading|bookTitle)\b")
# "Location 1,783", "Position 1.045", "Page 40", "Seite 61": a location wins over a page.
_NOTEBOOK_PLACES = tuple(
    (label, re.compile(rf"(?:{words})\s+(\d{{1,3}}(?:[.,]\d{{3}})+|\d{{1,9}})", re.IGNORECASE))
    for label, words in (("Location", "location|position"), ("Page", "page|seite")))


class _Notebook(HTMLParser):
    """The notebook's parts in order, each as ``(class, words, coloured)``. A part's words run
    from its start tag to its own end tag or the next part's start tag, whichever comes first, so
    a part closed with the wrong tag cannot swallow the parts after it."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[tuple[str, str, bool]] = []
        self._open: list | None = None     # [class, tag, depth, words, coloured, room]
        self._hidden = 0

    def _close(self) -> None:
        if self._open is not None:
            kind, _tag, _depth, words, coloured, _room = self._open
            self.parts.append((kind, " ".join("".join(words).split()), coloured))
            self._open = None

    # Outside a part, plain formatting tags have no effect. Avoid parsing attributes
    # for each one in a long run. Leave partial tags, script/style and all nesting
    # inside a part to HTMLParser.
    _formatting = re.compile(r"<(?:b|i|u|em|strong|span|div|p|br)>")

    def parse_starttag(self, i):
        if self._open is None and (tag := self._formatting.match(self.rawdata, i)):
            return tag.end()
        return super().parse_starttag(i)

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._hidden += 1
            return
        classes = next((value.split() for name, value in attrs if name == "class" and value), [])
        kind = next((name for name in _NOTEBOOK_CLASSES if name in classes), None)
        if kind is not None:
            self._close()
            self._open = [kind, tag, 0, [], False, 2 * TEXT]
        elif self._open is not None:
            if tag == self._open[1]:
                self._open[2] += 1
            if any(name.startswith(("highlight_", "annotation_")) for name in classes):
                self._open[4] = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._hidden = max(self._hidden - 1, 0)
        elif self._open is not None and tag == self._open[1]:
            if self._open[2]:
                self._open[2] -= 1
            else:
                self._close()

    def handle_data(self, data):
        # Words past twice the longest kept passage are not kept: it is clipped below that.
        if self._open is not None and not self._hidden and self._open[5] > 0:
            self._open[3].append(data[:self._open[5]].replace(_LESS_THAN, "<"))
            self._open[5] -= len(data)

    def close(self):
        super().close()
        self._close()


def _few_tags(text: str, max_rows: int) -> None:
    if text.count("<") + text.count("&") > _TAGS_ANYWAY + _TAGS_A_ROW * max_rows:
        raise HistoryFileError("too_many_rows")


def _notebook(text: str, max_rows: int, clock: _Clock):
    _few_tags(text, max_rows)
    reader = _Notebook()
    _feed(reader, text, clock)
    title = next((words for kind, words, _ in reader.parts if kind == "bookTitle"), "")
    author = _byline(next((words for kind, words, _ in reader.parts if kind == "authors"), ""))
    if not _clean(title, TITLE):
        raise HistoryFileError("damaged")
    marks: list[dict] = []
    heading, coloured, chapter = "", False, ""
    for kind, words, has_colour in reader.parts:
        clock.tick()
        if kind == "sectionHeading":
            chapter = words
        elif kind == "noteHeading":
            heading, coloured = words[:_META], has_colour
        elif kind == "noteText" and heading:
            # An empty passage is a bookmark.
            if words:
                if len(marks) >= max_rows:
                    raise HistoryFileError("too_many_rows")
                label, place = next(((label, found) for label, pattern in _NOTEBOOK_PLACES
                                     if (found := pattern.search(heading))), (None, None))
                number = int(re.sub(r"[.,]", "", place[1])) if place else None
                where = f"{label} {number}" if place else (_clean(chapter, LOCATION) or None)
                last = marks[-1] if marks else None
                if coloured:
                    marks.append({"text": words, "note": None, "location": where,
                                  "position": number})
                elif last and last["note"] is None and last["text"] and last["location"] == where:
                    # A note follows the passage it was written on.
                    last["note"] = words
                else:
                    marks.append({"text": "", "note": words, "location": where,
                                  "position": number})
            heading = ""
    return "kindle", [_book(title, author)], [
        _highlight(title, author, mark["text"], mark["note"], mark["location"],
                   mark["position"], None) for mark in marks]


# ---- JSON: Libby, KOReader (part 3.6) --------------------------------------------------------

def _refuse_constant(name):
    raise ValueError(name)


def _words(value) -> str:
    """A string, or the ``text`` of an object (Libby's ``{"text": ...}`` titles); else nothing."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return value["text"]
    return ""


def _entries(value, max_rows: int) -> list:
    if not isinstance(value, list):
        return []
    if len(value) > max_rows:
        raise HistoryFileError("too_many_rows")
    return value


def _number_or_none(value):
    return value if isinstance(value, int | float) and not isinstance(value, bool) else None


def _page(page) -> str | None:
    """"Page 40", and a whole page in a float as a whole number (``:g`` wrote 1234567 as
    1.23457e+06)."""
    if page is None:
        return None
    return f"Page {int(page) if isinstance(page, float) and page.is_integer() else page}"


def _koreader(documents, max_rows, clock):
    books, highlights = [], []
    for document in _entries(documents, max_rows):
        clock.tick()
        if not isinstance(document, dict):
            continue
        book = _book(_words(document.get("title")), _words(document.get("author")))
        if book is None:
            continue
        books.append(book)
        entries = _entries(document.get("entries"), max_rows)
        # The cap is on the file's highlights, not each book's.
        if len(highlights) + len(entries) > max_rows:
            raise HistoryFileError("too_many_rows")
        for entry in entries:
            clock.tick()
            if not isinstance(entry, dict):
                continue
            page, seconds = _number_or_none(entry.get("page")), _number_or_none(entry.get("time"))
            highlights.append(_highlight(
                book["title"], book["author"], _words(entry.get("text")), _words(entry.get("note")),
                _clean(_words(entry.get("chapter")), LOCATION) or _page(page),
                page, _stamp(seconds * 1000) if seconds is not None else None))
    return "koreader", books, highlights


def _journey(data, max_rows, clock):
    journey = data["readingJourney"]
    book = _book(_words(journey.get("title")), _words(journey.get("author")),
                 isbn=_isbn(_words(journey.get("isbn"))))
    if book is None:
        return "libby", [], []
    highlights = []
    for mark in _entries(data.get("highlights"), max_rows):
        clock.tick()
        if not isinstance(mark, dict):
            continue
        highlights.append(_highlight(
            book["title"], book["author"], _words(mark.get("quote")), _words(mark.get("note")),
            _words(mark.get("chapter")), _number_or_none(mark.get("percent")),
            _stamp(mark.get("timestamp"))))
    return "libby", [book], highlights


def _timeline(items, max_rows, clock):
    """Libby's timeline: each book once, with no status (a loan is not proof it was finished)."""
    books, seen = [], set()
    for item in _entries(items, max_rows):
        clock.tick()
        if not isinstance(item, dict):
            continue
        stamp = item.get("timestamp")
        if stamp is not None and _number_or_none(stamp) is None:
            continue
        book = _book(_words(item.get("title")), _words(item.get("author")),
                     isbn=_isbn(_words(item.get("isbn"))),
                     added_on=(_stamp(stamp) or "")[:10] or None)
        if book is None or (book["title"], book["author"]) in seen:
            continue
        seen.add((book["title"], book["author"]))
        books.append(book)
    return "libby", books, []


def _json(text: str, max_rows: int, clock: _Clock):
    if (text.count("{") > _OBJECTS_A_ROW * max_rows + 1000
            or text.count(",") > _VALUES_A_ROW * max_rows + 1000):
        raise HistoryFileError("too_many_rows")
    try:
        data = json.loads(text, parse_constant=_refuse_constant)
    except (ValueError, RecursionError) as exc:
        raise HistoryFileError("damaged") from exc
    clock.check()
    if not isinstance(data, dict):
        raise HistoryFileError("unknown_format")
    if isinstance(data.get("documents"), list):
        return _koreader(data["documents"], max_rows, clock)
    if isinstance(data.get("entries"), list) and data.get("title"):
        return _koreader([data], max_rows, clock)
    if isinstance(data.get("readingJourney"), dict):
        return _journey(data, max_rows, clock)
    if isinstance(data.get("timeline"), list):
        return _timeline(data["timeline"], max_rows, clock)
    raise HistoryFileError("unknown_format")


# ---- bytes to text (part 3.2-3.3) -------------------------------------------------------------

_ARCHIVES = (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"7z\xbc\xaf\x27\x1c", b"Rar!")
_PICTURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")
_CONTROLS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x80-\x9f]")


def _refuse_by_magic(head: bytes) -> None:
    """Files that are not text are told by how they begin. Nothing is ever decompressed."""
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        raise HistoryFileError(
            "book_file" if head[30:58] == b"mimetypeapplication/epub+zip" else "archive")
    if head.startswith(_ARCHIVES):
        raise HistoryFileError("archive")
    if head.startswith(b"SQLite format 3\x00"):
        raise HistoryFileError("database")
    if head.startswith(b"%PDF-"):
        raise HistoryFileError("pdf")
    if head.startswith(_PICTURES):
        raise HistoryFileError("not_text")


def _decode(blob: bytes) -> str:
    """The file's text: by its byte-order mark (UTF-8, UTF-16LE, UTF-16BE), else UTF-8, else
    Windows-1252 (Excel's "CSV" on Windows). UTF-32 and UTF-16 without a mark are refused."""
    if blob.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        raise HistoryFileError("unknown_encoding")
    marked = {b"\xef\xbb\xbf": "utf-8", b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}
    for mark, encoding in marked.items():
        if blob.startswith(mark):
            try:
                return blob[len(mark):].decode(encoding)
            except UnicodeDecodeError as exc:
                raise HistoryFileError("unknown_encoding") from exc
    sample = blob[:4096]
    for half in (sample[0::2], sample[1::2]):
        if half and half.count(0) >= 0.3 * len(half):
            raise HistoryFileError("unknown_encoding")
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        return blob.decode("cp1252", errors="replace")


def _text(blob: bytes) -> str:
    _refuse_by_magic(blob[:64])
    text = _decode(blob)
    head = text[:_PIECE]
    if "\x00" in text or len(_CONTROLS.findall(head)) > 0.01 * len(head):
        raise HistoryFileError("not_text")
    # Kindle's clippings carry byte-order marks in the middle of the file too.
    if "\ufeff" in text:
        text = text.replace("\ufeff", "")
    if not text.strip():
        raise HistoryFileError("empty_file")
    return text


# ---- the whole file -------------------------------------------------------------------------

def fingerprint(text: str, note: str | None) -> str:
    """What makes two highlights of one book the same: their words and note, case and spacing
    aside (ADR 0059 part 5)."""
    said = " ".join(text.split()).casefold() + "\x00" + " ".join((note or "").split()).casefold()
    return hashlib.sha256(said.encode()).hexdigest()[:32]


def parse_history_file(blob: bytes, *, max_rows: int, deadline: float) -> ParsedHistory:
    """Read one exported file. ``deadline`` is a ``time.monotonic()`` value; past it the file is
    refused (``too_slow``). Raises ``HistoryFileError``; the first refusal wins."""
    clock = _Clock(deadline)
    text = _text(blob)
    clock.check()
    if text.lstrip()[:1] in ("{", "["):
        source, books, highlights = _json(text, max_rows, clock)
    elif _SEPARATOR.search(text):
        source, books, highlights = _clippings(text, max_rows, clock)
    elif _NOTEBOOK_MARK.search(text, 0, _PIECE):
        source, books, highlights = _notebook(text, max_rows, clock)
    else:
        source, books, highlights = _delimited(text, max_rows, clock)
    kept_books, kept_highlights, seen = [], [], set()
    for book in books:
        if book is None:
            continue
        key = (title_key(book["title"]), author_key(book["author"]))
        if key[0] and key not in seen:
            seen.add(key)
            kept_books.append(book)
    seen = set()
    for highlight in highlights:
        if highlight is None or not title_key(highlight["title"]):
            continue
        key = (highlight["title"], highlight["author"],
               fingerprint(highlight["text"], highlight["note"]))
        if key not in seen:
            seen.add(key)
            kept_highlights.append(highlight)
    if not kept_books and not kept_highlights:
        raise HistoryFileError("nothing_found")
    return ParsedHistory(source, tuple(kept_books), tuple(kept_highlights))
