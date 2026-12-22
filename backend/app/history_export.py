"""The reader's list of books as one CSV in the column layout of Goodreads' own library export
(ADR 0068), which Goodreads and StoryGraph take in, and so does ``app.history_files``.

It holds two lists joined: the reading history brought in from other apps, and the books on the
Mothli shelf. Local's route is ``app.api.history``; hosted's is ``app.hosted.tenant.history``.
"""

from __future__ import annotations

import csv
import io
import re
import tempfile
import unicodedata
from datetime import UTC, datetime
from html import unescape

from fastapi.responses import StreamingResponse

from app.content_scope import is_content

COLUMNS = ("Book Id", "Title", "Author", "Author l-f", "Additional Authors", "ISBN", "ISBN13",
           "My Rating", "Average Rating", "Publisher", "Binding", "Number of Pages",
           "Year Published", "Original Publication Year", "Date Read", "Date Added", "Bookshelves",
           "Bookshelves with positions", "Exclusive Shelf", "My Review", "Spoiler",
           "Private Notes", "Read Count", "Owned Copies")
# Least to furthest along. ``unsorted`` is a shelf of ours, which says nothing of whether it was
# read; the rest are Goodreads' own.
_SHELVES = {None: "unsorted", "want": "to-read", "abandoned": "did-not-finish",
            "reading": "currently-reading", "read": "read"}
_FURTHEST = tuple(_SHELVES)
_CHUNK = 64 * 1024
_SPOOL = 4 * 1024 * 1024    # past this the file is written to disk


def _further(one, other):
    return max(one, other, key=_FURTHEST.index)


def _shelf_book(book, progress, atoms) -> dict:
    """A book on the shelf as an entry. Finished is the shelf card's rule: every chapter of the
    book proper is behind the chapter counter. The day is the last one Mothli saw a page read, so
    none when its chapters were only marked as read."""
    proper = [atom["ordinal"] for atom in atoms if is_content(atom)]
    if proper and proper[-1] <= progress["counter"]:
        status = "read"
    else:
        status = "reading" if progress["counter"] or progress["begun"] else "want"
    return {"title": book["title"], "author": book["author"] or "", "status": status,
            "finished_on": progress["last_read"] if status == "read" else None,
            "added_on": book["added_at"][:10]}


def _name(book) -> str | None:
    """A book's whole title and author but for case, accents and punctuation: brackets and subtitle
    stay, since they tell volumes apart, and so do ``+`` and ``#`` (C, C++, C#). None without both:
    a title alone names too many books."""
    def plain(text):
        text = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text or "").casefold())
        return " ".join("".join(" " if unicodedata.category(letter)[0] in "PZC" and letter != "#"
                                else letter for letter in text).split())
    title, author = plain(book["title"]), plain(book["author"])
    return f"{title}\n{author}" if title and author else None


def _shelf(catalog, chapters) -> tuple[dict, dict]:
    """Every shelf book by its id, and by its name. Two copies of one book, by name or from the
    same number of the free library, are one record, the furthest along."""
    progress, by_id, known = catalog.shelf_progress(), {}, {}
    for book in catalog.list_books():
        if book["book_id"] not in progress:     # added while the file was being made
            continue
        held = _shelf_book(book, progress[book["book_id"]], chapters.get(book["book_id"], ()))
        source = book["source"] or ""
        keys = [key for key in (_name(held), source.startswith("gutenberg:") and source) if key]
        first = next((known[key] for key in keys if key in known), held)
        for key in keys:
            known.setdefault(key, first)
        by_id[book["book_id"]] = first
        if first is not held:
            first["status"] = _further(first["status"], held["status"])
            first["finished_on"] = max(filter(None, (first["finished_on"], held["finished_on"])),
                                       default=None)
    return by_id, known


def _guarded(text) -> str:
    """No spreadsheet may take a reader's or a book's words for a formula (ADR 0059)."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _html(review) -> str:
    """A review as Goodreads writes one, in HTML, with only what HTML would misread escaped."""
    text = re.sub(r"&#?\w+;?", lambda found: found[0] if unescape(found[0]) == found[0]
                  else f"&amp;{found[0][1:]}", review or "")
    return re.sub(r"<(?=[A-Za-z/!?])", "&lt;", text).replace("\n", "<br/>")


def _row(entry) -> dict:
    isbn, shelf = entry.get("isbn") or "", _SHELVES[entry["status"]]
    added = entry["added_on"] or entry["finished_on"] or entry["created_on"]
    return {"Title": _guarded(entry["title"]), "Author": _guarded(entry["author"]),
            "ISBN": f'="{isbn if len(isbn) == 10 else ""}"',
            "ISBN13": f'="{isbn if len(isbn) == 13 else ""}"',
            "My Rating": f"{entry.get('rating') or 0:g}",
            "Date Read": (entry["finished_on"] or "").replace("-", "/"),
            "Date Added": added.replace("-", "/"),
            "Bookshelves": "" if shelf == "read" else shelf, "Exclusive Shelf": shelf,
            "My Review": _guarded(_html(entry.get("review"))),
            "Read Count": int(shelf in ("read", "currently-reading")), "Owned Copies": 0}


def _joined(entry, book) -> dict:
    return {**entry, "status": _further(entry["status"], book["status"]),
            "finished_on": entry["finished_on"] or book["finished_on"]}


def _entries(pages, catalog, chapters):
    """Each imported title, with what the shelf knows of it, then the shelf books not among them:
    of two titles alike but for their subtitle Mothli's own import keeps the first, so the one with
    the reader's rating and review comes first.
    They are one row only when the reader linked them or the names are the same: a wrong pair would
    say that a book was read which was not, or lose one. The ``classic_id`` of a title does not
    pair it, being itself a guess from a title without its subtitle."""
    by_id, by_name = _shelf(catalog, chapters)
    waiting, linked = {}, set()
    for page in pages:
        for entry in page:
            own = by_id.get(entry["own_book_id"])
            book = own or by_name.get(_name(entry))
            if own:
                linked.add(id(own))
                yield _joined(entry, own)
            elif book is None or id(book) in waiting:
                yield entry
            else:       # a later title may be the one the reader linked to this book
                waiting[id(book)] = entry
    unclaimed = {id(book): book for book in by_id.values() if id(book) not in linked}
    for key, entry in waiting.items():
        yield _joined(entry, unclaimed.pop(key)) if key in unclaimed else entry
    yield from unclaimed.values()


def make_library(pages, catalog, chapters):
    """The whole file, spooled. ``pages`` are lists of history entries as ``library_pages`` of
    either store gives them; ``chapters`` is each shelf book's atoms by its id."""
    out = tempfile.SpooledTemporaryFile(max_size=_SPOOL)
    try:
        words = io.TextIOWrapper(out, encoding="utf-8", newline="")
        table = csv.DictWriter(words, COLUMNS, restval="", lineterminator="\n")
        table.writeheader()
        table.writerows(_row(entry) for entry in _entries(pages, catalog, chapters))
        words.detach()
        out.seek(0)
        return out
    except BaseException:
        out.close()
        raise


def library_response(out) -> StreamingResponse:
    day = datetime.now(UTC).strftime("%Y-%m-%d")
    return StreamingResponse(
        iter(lambda: out.read(_CHUNK), b""), media_type="text/csv; charset=utf-8",
        headers={"Cache-Control": "private, no-store", "Pragma": "no-cache",
                 "Content-Disposition": f'attachment; filename="mothli-library-{day}.csv"'})
