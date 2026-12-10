"""What the local and hosted reading-history routes share (ADR 0059 part 6): the one-file
upload and its refusals, the answer to it, the body that names the reader's own copy, and how an
entry learns whether it is on the shelf or free in the library.

Local's routes are ``app.api.history``; hosted's are ``app.hosted.tenant.history``.
"""

from __future__ import annotations

from contextlib import contextmanager
from difflib import SequenceMatcher

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.classics import find_classic, match_title, source_tag
from app.history_files import MESSAGES, HistoryFileError, ParsedHistory, too_large_detail
from app.match_keys import author_key, title_key


class UploadTooLarge(OSError):
    """A body counted past its route's limit while the route read it (``_UploadBodyLimit`` in
    ``app.main``, streaming): the reading stops there. An ``OSError``, because that is what
    Starlette's form parser closes its spooled parts on before passing the error up."""


def refusal(status: int, code: str) -> HTTPException:
    """A refusal the web shows as it is: ``{"detail": {"code", "message"}}``, the message fixed."""
    return HTTPException(status, {"code": code, "message": MESSAGES[code]})


async def read_upload(request: Request, cap: int, before_reading=None) -> bytes:
    """The one file of a ``POST …/upload``: exactly one part, named ``file``, of at most ``cap``
    bytes. Its name and type are not looked at: what is in it says which app wrote it.

    ``before_reading`` runs once the body has arrived, spooled to disk, and before the file is
    read into memory: a refusal it raises reads none of it."""
    try:
        form = await request.form(max_files=1, max_fields=1)
    except UploadTooLarge:
        raise HTTPException(413, too_large_detail(cap)) from None
    except Exception:  # noqa: BLE001 - any malformed upload is the sender's mistake, not ours
        raise refusal(422, "bad_upload") from None
    try:
        uploads = form.getlist("file")
        if set(form) != {"file"} or len(uploads) != 1 or not hasattr(uploads[0], "read"):
            raise refusal(422, "bad_upload")
        if before_reading is not None:
            before_reading()
        blob = await uploads[0].read(cap + 1)
        if len(blob) > cap:
            raise HTTPException(413, too_large_detail(cap))
        return blob
    finally:
        await form.close()


@contextmanager
def refusing_unreadable_files():
    """Around reading a file: its refusal as the route answers it, and any other failure to read
    it as the file's, told plainly (never the exception's words)."""
    try:
        yield
    except HistoryFileError as exc:
        # The worker was lost to another reader's file: nothing is wrong with this one.
        raise refusal(503 if exc.code == "history_busy" else 422, exc.code) from None
    except Exception:  # noqa: BLE001 - any other failure to read a file is the file's, told plainly
        raise refusal(422, "unreadable") from None


def brought_in(parsed: ParsedHistory, counts: dict) -> dict:
    """The answer to an upload: which app wrote the file, what it held, and what changed."""
    return {"source": parsed.source,
            "found": {"books": len(parsed.books), "highlights": len(parsed.highlights)}, **counts}


class OwnCopy(BaseModel):
    """``PUT …/{entry_id}/book``: the shelf book that is the reader's own copy of this title."""

    model_config = ConfigDict(extra="forbid")

    book_id: str = Field(max_length=1000)


def _own_copy(entry, by_title):
    """The reader's own book on the shelf that this title is: same title, and the same author give
    or take a spelling. A book the reader added themselves is theirs to read whatever it is."""
    surname = author_key(entry["author"])
    for other, book_id in by_title.get(title_key(entry["title"]), ()):
        if surname == other or not surname or not other or SequenceMatcher(None, surname, other).ratio() >= 0.84:
            return book_id
    return None


def with_shelf(entries, catalog, settings):
    """Says, for each title, whether it is on the shelf already or free to add from the library.
    With no entries, as while hosted history is off, the shelf is not read."""
    if not entries:
        return entries
    books = catalog.list_books()
    shelved = {book["source"]: book["book_id"] for book in books if book.get("source")}
    on_shelf = {book["book_id"] for book in books}
    by_title = {}
    for book in books:
        key = title_key(book.get("title") or "")
        if key:
            by_title.setdefault(key, []).append((author_key(book.get("author") or ""), book["book_id"]))
    rule = settings.classics_min_years_since_death
    for entry in entries:
        classic = None
        if settings.classics_enabled and entry["classic_id"]:
            classic = find_classic(entry["classic_id"], min_years_since_death=rule)
        entry["classic_id"] = classic["id"] if classic else None
        said = entry.pop("own_book_id", None)
        entry["book_id"] = ((said if said in on_shelf else None)
                            or (shelved.get(source_tag(classic)) if classic else None)
                            or _own_copy(entry, by_title))
    return entries


def matcher(settings):
    rule = settings.classics_min_years_since_death
    if not settings.classics_enabled:
        return None
    return lambda title, author: match_title(title, author, min_years_since_death=rule)
