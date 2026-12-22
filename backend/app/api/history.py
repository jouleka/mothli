"""Reading history brought in from other reading apps (see ``app.history``).

The reader brings the files they exported (``POST /api/history/upload``, one at a time); this
server reads each with ``app.history_files``, keeps the titles, dates, ratings, reviews and the
reader's own highlights and notes, and does not keep the file. Kobo's and Apple Books' databases
are read here too, and the reader may paste a Readwise access token, which is used for that one
request and not kept. Covers are asked of Open Library only by ISBN, when the reader opts in.

Ids leave this server as strings, as in hosted mode (ADR 0059 part 6): a malformed, missing or
unknown id is the same 404."""
import os
import re
import sqlite3
import tempfile
import threading
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.deps import get_catalog, get_settings
from app.history import MARKS_CURSOR, MARKS_PAGE, MAX_MARKS_PAGE, STATUSES, ReadingHistory, Spending
from app.history_export import library_response, make_library
from app.history_files import (
    LOCAL_MAX_ROWS,
    LOCAL_MAX_UPLOAD_BYTES,
    LOCAL_SECONDS,
    parse_history_file,
)
from app.history_web import (
    OwnCopy,
    brought_in,
    matcher,
    read_upload,
    refusal,
    refusing_unreadable_files,
    with_shelf,
)
from app.history_sources import UnreadableSource, fetch_readwise, is_sqlite, read_databases
from app.ingest.cover import image_type
from app.ingest.manifest import AtomSetMismatch, load_manifest

router = APIRouter(prefix="/api/history", tags=["history"])

MAX_BATCH_BOOKS = 500
MAX_BATCH_HIGHLIGHTS = 1000
MAX_DATABASE_FILES = 3
MAX_DATABASE_BYTES = 600 * 1024 * 1024  # all files of one upload together; a Kobo database is tens of MB
_ENTRY_ID = re.compile(r"[0-9]{1,18}")
_stores = {}
_stores_lock = threading.Lock()


def _history(settings) -> ReadingHistory:
    path = os.path.join(settings.data_dir, "reading-history.db")
    with _stores_lock:
        store = _stores.get(path)
        if store is None:
            store = _stores[path] = ReadingHistory(path)
        return store


def _entry_number(entry_id: str) -> int | None:
    """A local entry's id as the store numbers it, or None for one that cannot name an entry."""
    return int(entry_id) if _ENTRY_ID.fullmatch(entry_id) else None


def _public(entry):
    """An entry as the API gives it: its id a string, and its marks numbered in order, unless they
    came in a page, where each mark's id is already its fingerprint."""
    entry["id"] = str(entry["id"])
    if "marks" in entry and "marks_next" not in entry:
        entry["marks"] = [{**mark, "id": str(number)} for number, mark in enumerate(entry["marks"])]
    return entry


def _merge(store, source, books, highlights, settings):
    """Imports a source read on the server, in batches, and adds up what changed."""
    total = {"books_added": 0, "books_updated": 0, "highlights_added": 0, "skipped": 0}
    match, spending = matcher(settings), Spending()
    for at in range(0, max(len(books), 1), MAX_BATCH_BOOKS):
        counts = store.import_batch(source, books[at:at + MAX_BATCH_BOOKS], [], match=match,
                                    spending=spending)
        total = {key: total[key] + counts[key] for key in total}
    for at in range(0, len(highlights), MAX_BATCH_HIGHLIGHTS):
        counts = store.import_batch(source, [], highlights[at:at + MAX_BATCH_HIGHLIGHTS], match=match,
                                    spending=spending)
        total = {key: total[key] + counts[key] for key in total}
    return total


def _import_databases(paths, settings):
    store = _history(settings)
    total = {"books_added": 0, "books_updated": 0, "highlights_added": 0, "skipped": 0}
    sources = []
    for source, books, highlights in read_databases(paths):
        counts = _merge(store, source, books, highlights, settings)
        total = {key: total[key] + counts[key] for key in total}
        sources.append({"source": source, "books": len(books), "highlights": len(highlights)})
    return {**total, "sources": sources}


def _bring_in(blob, settings):
    """Read one exported file and merge it, off the event loop."""
    with refusing_unreadable_files():
        parsed = parse_history_file(blob, max_rows=LOCAL_MAX_ROWS,
                                    deadline=time.monotonic() + LOCAL_SECONDS)
    try:
        counts = _merge(_history(settings), parsed.source, list(parsed.books),
                        list(parsed.highlights), settings)
    except sqlite3.Error:
        raise refusal(503, "not_saved") from None
    return brought_in(parsed, counts)


@router.post("/upload")
async def upload_history(request: Request, settings=Depends(get_settings)):
    """One file the reader exported from another reading app, read here and not kept."""
    return await run_in_threadpool(_bring_in, await read_upload(request, LOCAL_MAX_UPLOAD_BYTES),
                                   settings)


@router.post("/import-databases")
async def import_databases(request: Request, settings=Depends(get_settings)):
    """Kobo's KoboReader.sqlite, or the two Apple Books database files from a Mac. The files are
    kept only for the moment it takes to read them."""
    declared = request.headers.get("content-length", "")
    if not declared.isdigit() or int(declared) > MAX_DATABASE_BYTES:
        raise HTTPException(413, "These files are too large to be reading databases.")
    try:
        form = await request.form(max_files=MAX_DATABASE_FILES, max_fields=4)
    except Exception as error:  # noqa: BLE001 - any malformed upload is the sender's mistake, not ours
        raise HTTPException(422, "That upload could not be read.") from error
    uploads = [item for item in form.getlist("files") if hasattr(item, "read")]
    if not uploads:
        raise HTTPException(422, "no files")
    paths = []
    try:
        with tempfile.TemporaryDirectory(prefix="history-", dir=settings.data_dir) as folder:
            for index, upload in enumerate(uploads):
                head = await upload.read(16)
                if not is_sqlite(head):
                    raise HTTPException(422, "One of these files is not a reading database.")
                path = os.path.join(folder, f"{index}.sqlite")
                with open(path, "wb") as out:
                    out.write(head)
                    while chunk := await upload.read(1024 * 1024):
                        out.write(chunk)
                paths.append(path)
            return await run_in_threadpool(_import_databases, paths, settings)
    except UnreadableSource as error:
        raise HTTPException(422, str(error)) from error
    finally:
        await form.close()


class ReadwiseAccount(BaseModel):
    token: str = Field(min_length=20, max_length=120, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/readwise")
def import_readwise(account: ReadwiseAccount, settings=Depends(get_settings)):
    """Brings a reader's highlights from Readwise with the access token they paste. The token is
    used for this request and not kept."""
    try:
        books, highlights = fetch_readwise(account.token)
    except UnreadableSource as error:
        raise HTTPException(502, str(error)) from error
    counts = _merge(_history(settings), "readwise", books, highlights, settings)
    return {**counts, "sources": [{"source": "readwise", "books": len(books), "highlights": len(highlights)}]}


@router.get("")
def list_history(
    status: str = Query("", pattern=r"^[a-z]*$", max_length=12),
    only: str = Query("", pattern=r"^[a-z]*$", max_length=12),
    q: str = Query("", max_length=120),
    offset: int = Query(0, ge=0, le=100_000),
    limit: int = Query(60, ge=1, le=100),
    catalog=Depends(get_catalog),
    settings=Depends(get_settings),
):
    store = _history(settings)
    matches, page = store.list(status=status if status in STATUSES else None, only=only or None,
                               query=q, offset=offset, limit=limit)
    return {**store.summary(), "matches": matches,
            "entries": [_public(entry) for entry in with_shelf(page, catalog, settings)]}


@router.get("/covers/isbn/{isbn}")
def isbn_cover(isbn: str):
    """Local history's optional edition lookup. Only the ISBN is sent to Open Library."""
    if not re.fullmatch(r"(?:[0-9]{9}[0-9X]|[0-9]{13})", isbn):
        raise HTTPException(404, "unknown ISBN")
    url = f"https://covers.openlibrary.org/b/isbn/{isbn}-M.jpg?default=false"
    try:
        with httpx.stream("GET", url, timeout=5, follow_redirects=False, trust_env=False,
                          headers={"User-Agent": "Mothli (reader-requested edition cover)"}) as upstream:
            if upstream.status_code != 200:
                raise HTTPException(404, "no cover")
            picture = bytearray()
            for chunk in upstream.iter_bytes(chunk_size=16_384):
                if len(picture) + len(chunk) > 1024 * 1024:
                    raise HTTPException(404, "no cover")
                picture.extend(chunk)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "cover service unavailable") from exc
    kind = image_type(picture)
    if not kind:
        raise HTTPException(404, "no cover")
    return Response(bytes(picture), media_type=kind, headers={"Cache-Control": "private, max-age=604800"})


@router.get("/glimpse")
def history_glimpse(settings=Depends(get_settings)):
    """A passage the reader once marked, for the page to greet them with. None when there are none."""
    mark = _history(settings).glimpse()
    return {"mark": {**mark, "entry_id": str(mark["entry_id"])} if mark else None}


def _chapters(book_id, settings):
    try:
        return load_manifest(settings.data_dir, book_id)["atoms"]
    # One book's damaged record does not keep the list from the reader.
    except (AtomSetMismatch, AttributeError, KeyError, TypeError):
        return ()


@router.get("/export")
def export_library(catalog=Depends(get_catalog), settings=Depends(get_settings)):
    """The reader's history and shelf as one CSV, in Goodreads' columns (ADR 0068)."""
    chapters = {book["book_id"]: _chapters(book["book_id"], settings)
                for book in catalog.list_books()}
    return library_response(make_library(_history(settings).library_pages(), catalog, chapters))


@router.get("/{entry_id}")
def history_entry(entry_id: str, marks_limit: int | None = Query(None, ge=1, le=MAX_MARKS_PAGE),
                  catalog=Depends(get_catalog), settings=Depends(get_settings)):
    """The title with its review and marks: every mark, numbered, for clients that predate pages;
    with ``marks_limit``, the first page and ``marks_next`` (ADR 0059 addendum, 2026-12-10)."""
    number = _entry_number(entry_id)
    entry = None if number is None else _history(settings).detail(number, marks_limit)
    if entry is None:
        raise HTTPException(404, "unknown title")
    return _public(with_shelf([entry], catalog, settings)[0])


@router.get("/{entry_id}/marks")
def history_marks(entry_id: str, after: str = Query(..., pattern=MARKS_CURSOR),
                  limit: int = Query(MARKS_PAGE, ge=1, le=MAX_MARKS_PAGE),
                  settings=Depends(get_settings)):
    """The page of a title's marks after the cursor ``after``, a previous page's ``next``."""
    number = _entry_number(entry_id)
    found = None if number is None else _history(settings).marks(number, after, limit)
    if found is None:
        raise HTTPException(404, "unknown title")
    return found


@router.put("/{entry_id}/book")
def set_own_copy(entry_id: str, copy: OwnCopy, catalog=Depends(get_catalog), settings=Depends(get_settings)):
    """The reader added their own file for this title: remember which shelf book it is, so the
    history opens it even when the file names the book differently."""
    if catalog.get_book(copy.book_id) is None:
        raise HTTPException(404, "unknown book")
    store, number = _history(settings), _entry_number(entry_id)
    if number is None or not store.set_own_copy(number, copy.book_id):
        raise HTTPException(404, "unknown title")
    return _public(with_shelf([store.entry(number)], catalog, settings)[0])


@router.delete("/{entry_id}", status_code=204)
def forget_entry(entry_id: str, settings=Depends(get_settings)):
    number = _entry_number(entry_id)
    if number is None or not _history(settings).forget(number):
        raise HTTPException(404, "unknown title")


@router.delete("", status_code=204)
def forget_history(settings=Depends(get_settings)):
    _history(settings).forget()
