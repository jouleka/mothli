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
from datetime import UTC, datetime
from html import unescape

from fastapi.responses import StreamingResponse

from app.content_scope import is_content
from app.history_web import with_shelf
from app.match_keys import author_key, fold, title_key

COLUMNS = ("Book Id", "Title", "Author", "Author l-f", "Additional Authors", "ISBN", "ISBN13",
           "My Rating", "Average Rating", "Publisher", "Binding", "Number of Pages",
           "Year Published", "Original Publication Year", "Date Read", "Date Added", "Bookshelves",
           "Bookshelves with positions", "Exclusive Shelf", "My Review", "Spoiler",
           "Private Notes", "Read Count", "Owned Copies")
# Least to furthest along. The last two are not shelves Goodreads begins with: the first is
# StoryGraph's own word, the second a shelf of ours that says nothing of whether it was read.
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
            "added_on": book["added_at"][:10],
            "from_library": (book["source"] or "").startswith("gutenberg:")}


def _shelf(catalog, chapters) -> dict:
    """Every shelf book by id; two copies of one book are one record, the furthest along."""
    progress, records, by_id = catalog.shelf_progress(), {}, {}
    for book in catalog.list_books():
        if book["book_id"] not in progress:     # added while the file was being made
            continue
        held = _shelf_book(book, progress[book["book_id"]], chapters.get(book["book_id"], ()))
        name = (fold(" ".join(held["title"].split())), author_key(held["author"]))
        first = by_id[book["book_id"]] = records.setdefault(name, held)
        if first is not held:
            first["status"] = _further(first["status"], held["status"])
            first["finished_on"] = max(filter(None, (first["finished_on"], held["finished_on"])),
                                       default=None)
    return by_id


def _other_volume(title, other) -> bool:
    """Whether two titles alike up to their subtitles name different books of a series."""
    one, two = title_key(title, whole=True), title_key(other, whole=True)
    return not (one.startswith(two) or two.startswith(one))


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
            "Read Count": int(shelf == "read"), "Owned Copies": 0}


def _entries(pages, catalog, chapters, settings):
    """Each imported title, with what the shelf knows of it, then the shelf books not among them."""
    shelf = _shelf(catalog, chapters)
    by_title = {}
    for book in shelf.values():
        by_title.setdefault((title_key(book["title"], whole=True), author_key(book["author"])), book)
    written = set()
    for page in pages:
        own = [entry["own_book_id"] for entry in page]
        for entry, said in zip(with_shelf(page, catalog, settings), own, strict=True):
            book = shelf.get(entry["book_id"])
            # A link by title alone, which leaves subtitles out, may be to another volume.
            if (book and said != entry["book_id"] and _other_volume(entry["title"], book["title"])
                    and not (entry["classic_id"] and book["from_library"])):
                book = None
            book = book or by_title.get((title_key(entry["title"], whole=True),
                                         author_key(entry["author"])))
            if book and id(book) not in written:
                written.add(id(book))
                entry["status"] = _further(entry["status"], book["status"])
                entry["finished_on"] = entry["finished_on"] or book["finished_on"]
            yield entry
    for book in shelf.values():
        if id(book) not in written:
            written.add(id(book))
            yield book


def make_library(pages, catalog, chapters, settings):
    """The whole file, spooled. ``pages`` are lists of history entries as ``library_pages`` of
    either store gives them; ``chapters`` is each shelf book's atoms by its id."""
    out = tempfile.SpooledTemporaryFile(max_size=_SPOOL)
    try:
        words = io.TextIOWrapper(out, encoding="utf-8", newline="")
        table = csv.DictWriter(words, COLUMNS, restval="", lineterminator="\n")
        table.writeheader()
        table.writerows(_row(entry) for entry in _entries(pages, catalog, chapters, settings))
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
