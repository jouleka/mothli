"""Reading history from other reading apps in hosted mode (ADR 0059 part 6), at local's paths.

A signed-in reader brings one file they exported (``POST /api/history/upload``); it is read here
by ``app.history_files``, merged into their rows by ``HostedHistory`` in one transaction, and not
kept: its name, type and bytes are never stored, logged or echoed. The routes are always mounted
(the inventory holds no route that hangs on a switch) and answer 404 inside, after their
dependency, while ``HOSTED_HISTORY_IMPORT`` is off.

Fenced in beyond local: one upload in flight per reader and ``MAX_IMPORTS`` files read or stored
in this process, at most ``HOURLY_IMPORTS`` a reader in a rolling hour, ``HOSTED_MAX_UPLOAD_BYTES``
a file (the body is read only after the session and these limits are checked, and counted as it
is read by ``_UploadBodyLimit`` in ``app.main``), ``HOSTED_MAX_ROWS`` records and a
``HOSTED_SECONDS`` deadline for reading and storing it; it is read in a process of its own
(``history_parsing``). Refusals are fixed lines (``app.history_files.MESSAGES``).
"""

from __future__ import annotations

import math
import time
from collections import deque

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.history import MARKS_CURSOR, MARKS_PAGE, MAX_MARKS_PAGE, STATUSES
from app.history_export import library_response, make_library
from app.history_files import (
    HOSTED_MAX_ROWS,
    HOSTED_MAX_UPLOAD_BYTES,
    HOSTED_SECONDS,
    HistoryFileError,
)
from app.hosted.auth.api import AuthenticatedSession
from app.hosted.companion import CompanionDatabaseBusy
from app.hosted.companion.history import HostedHistory
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.tenant import history_parsing
from app.hosted.tenant.export import ExportGate, ExportRefused
from app.hosted.tenant.api import (
    _owner,
    _private,
    _probation_open_writer_owner,
    _session,
    _writer_owner,
    require_settled,
)
from app.hosted.tenant.models import OwnerId
from app.history_web import (
    OwnCopy,
    brought_in,
    matcher,
    read_upload,
    refusal,
    refusing_unreadable_files,
    with_shelf,
)

router = APIRouter(prefix="/api/history", tags=["hosted-library"])

MAX_IMPORTS = 2           # one parsing in the worker process, one waiting or storing
HOURLY_IMPORTS = 30       # a Kindle notebook is one file per book
_HOUR = 3600.0
_MAX_READERS_COUNTED = 10_000
UNKNOWN_TITLE = "unknown title"
UNKNOWN_BOOK = "unknown book"

# Module state, touched only on the event loop (never in a thread), so each check and the change
# after it are one step: readers with an upload in flight here; of those, the ones whose file has
# arrived and is being read or stored; and when each reader's uploads of the last hour began
# (pruned on each look; readers with none are dropped, and the map is bounded). A file still
# arriving holds no place among ``MAX_IMPORTS``: a slow connection would otherwise keep others out.
# It takes one once it has arrived on disk and before it is read into memory, so only the files
# with a place are ever held in memory, however many arrive at once.
_importing: set = set()
_reading: set = set()
_started: dict = {}
# Lists being made into a file: one at a time for a reader, two in this process.
_making = ExportGate(apart_seconds=0)


def _on(request: Request) -> None:
    """While the feature is off every route is unknown, as it was before it existed."""
    if not request.app.state.settings.history_import():
        raise HTTPException(404, "Not Found")


def _busy() -> HTTPException:
    """A write that could not reach the database: nothing of the reader's changed."""
    return refusal(503, "not_saved")


def _reading_busy() -> HTTPException:
    """A read that could not reach the database, in the companion's words for it."""
    return HTTPException(503, "the reading service is busy; try again shortly")


def _admit(owner_id: OwnerId) -> None:
    """Step 2 of the upload, before its body is read: one at a time per reader, 30 an hour, and
    none while this process already reads or stores ``MAX_IMPORTS`` files."""
    if owner_id in _importing:
        raise _refused(429, "already_importing", retry_after=5)
    now = time.monotonic()
    started = _started.get(owner_id)
    if started is not None:
        while started and started[0] <= now - _HOUR:
            started.popleft()
        if len(started) >= HOURLY_IMPORTS:
            raise _refused(429, "too_many_imports",
                           retry_after=max(1, math.ceil(started[0] + _HOUR - now)))
    if len(_reading) >= MAX_IMPORTS:
        raise refusal(503, "history_busy")
    if started is None:
        if len(_started) >= _MAX_READERS_COUNTED:
            for reader in [reader for reader, times in _started.items()
                           if not times or times[-1] <= now - _HOUR]:
                del _started[reader]
            if len(_started) >= _MAX_READERS_COUNTED:
                del _started[next(iter(_started))]
        started = _started[owner_id] = deque()
    started.append(now)
    _importing.add(owner_id)


def _refused(status: int, code: str, *, retry_after: int) -> HTTPException:
    refused = refusal(status, code)
    refused.headers = {"Retry-After": str(retry_after)}
    return refused


def _bound(request: Request, owner_id: OwnerId):
    dsn = request.app.state.companion_dsn
    return HostedHistory(dsn, owner_id), HostedCompanionCatalog(dsn, owner_id)


@router.get("")
async def list_history(
    request: Request,
    response: Response,
    status: str = Query("", pattern=r"^[a-z]*$", max_length=12),
    only: str = Query("", pattern=r"^[a-z]*$", max_length=12),
    q: str = Query("", max_length=120),
    offset: int = Query(0, ge=0, le=100_000),
    limit: int = Query(60, ge=1, le=100),
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    _on(request)
    store, catalog = _bound(request, owner_id)
    settings = request.app.state.settings

    def page():
        found = store.page(status=status if status in STATUSES else None,
                           only=only if only in ("highlights", "free") else None,
                           query=q, offset=offset, limit=limit)
        found["entries"] = with_shelf(found["entries"], catalog, settings)
        return found
    try:
        return await run_in_threadpool(page)
    except CompanionDatabaseBusy:
        raise _reading_busy() from None


@router.get("/glimpse")
async def history_glimpse(request: Request, response: Response,
                          owner_id: OwnerId = Depends(_owner)):
    """A passage the reader once marked, for the page to greet them with. None when there are none."""
    _private(response)
    _on(request)
    store, _catalog = _bound(request, owner_id)
    try:
        return {"mark": await run_in_threadpool(store.glimpse)}
    except CompanionDatabaseBusy:
        raise _reading_busy() from None


@router.get("/export")
async def export_library(request: Request, owner_id: OwnerId = Depends(_owner),
                         session: AuthenticatedSession = Depends(_session)):
    """The reader's history and shelf as one CSV, in Goodreads' columns (ADR 0068). As with
    the account's copy, a way of signing in on probation takes none (ADR 0052)."""
    _on(request)
    require_settled(session)
    try:
        _making.admit(owner_id)
    except ExportRefused as refused:
        raise HTTPException(refused.status,
                            {"code": refused.code, "message": refused.message}) from None
    store, catalog = _bound(request, owner_id)
    try:
        out = await run_in_threadpool(lambda: make_library(
            store.library_pages(), catalog, catalog.shelf_chapters()))
    except CompanionDatabaseBusy:
        raise _reading_busy() from None
    finally:
        _making.finished(owner_id, made=False)
    return library_response(out)


@router.get("/{entry_id}")
async def history_entry(entry_id: str, request: Request, response: Response,
                        marks_limit: int | None = Query(None, ge=1, le=MAX_MARKS_PAGE),
                        owner_id: OwnerId = Depends(_owner)):
    """The title with its review and marks: every mark, numbered, for app builds that predate
    pages; with ``marks_limit``, the first page and ``marks_next`` (ADR 0059 addendum)."""
    _private(response)
    _on(request)
    store, catalog = _bound(request, owner_id)
    settings = request.app.state.settings

    def detail():
        entry = store.detail(entry_id, marks_limit)
        return None if entry is None else with_shelf([entry], catalog, settings)[0]
    try:
        entry = await run_in_threadpool(detail)
    except CompanionDatabaseBusy:
        raise _reading_busy() from None
    if entry is None:
        raise HTTPException(404, UNKNOWN_TITLE)
    return entry


@router.get("/{entry_id}/marks")
async def history_marks(entry_id: str, request: Request, response: Response,
                        after: str = Query(..., pattern=MARKS_CURSOR),
                        limit: int = Query(MARKS_PAGE, ge=1, le=MAX_MARKS_PAGE),
                        owner_id: OwnerId = Depends(_owner)):
    """The page of a title's marks after the cursor ``after``, a previous page's ``next``."""
    _private(response)
    _on(request)
    store, _catalog = _bound(request, owner_id)
    try:
        found = await run_in_threadpool(store.marks, entry_id, after, limit)
    except CompanionDatabaseBusy:
        raise _reading_busy() from None
    if found is None:
        raise HTTPException(404, UNKNOWN_TITLE)
    return found


async def _bring_in(blob: bytes, store: HostedHistory, settings) -> dict:
    """Parse in the worker process, then store in a thread-pool thread, both by one deadline:
    the event loop only read the body."""
    deadline = time.monotonic() + HOSTED_SECONDS
    with refusing_unreadable_files():
        parsed = await history_parsing.parse_apart(blob, max_rows=HOSTED_MAX_ROWS,
                                                   deadline=deadline)
    try:
        counts = await run_in_threadpool(store.import_parsed, parsed, match=matcher(settings),
                                         deadline=deadline)
    except HistoryFileError as exc:
        raise refusal(422, exc.code) from None
    except (CompanionDatabaseBusy, psycopg.Error):
        raise _busy() from None
    return brought_in(parsed, counts)


@router.post("/upload")
async def upload_history(request: Request, response: Response,
                         owner_id: OwnerId = Depends(_probation_open_writer_owner)):
    """One file the reader exported from another reading app. Its name and type are not looked
    at: what is in it says which app wrote it."""
    _private(response)
    _on(request)
    _admit(owner_id)

    def take_a_place():
        # Others' files may have arrived first while this one did. Refused here, the file stays
        # on disk, unread, and the try does not count against the reader's hour.
        if len(_reading) >= MAX_IMPORTS:
            if started := _started.get(owner_id):
                started.pop()
            raise refusal(503, "history_busy")
        _reading.add(owner_id)
    try:
        blob = await read_upload(request, HOSTED_MAX_UPLOAD_BYTES, take_a_place)
        store, _catalog = _bound(request, owner_id)
        return await _bring_in(blob, store, request.app.state.settings)
    finally:
        _reading.discard(owner_id)
        _importing.discard(owner_id)


@router.put("/{entry_id}/book")
async def set_own_copy(entry_id: str, copy: OwnCopy, request: Request, response: Response,
                       owner_id: OwnerId = Depends(_probation_open_writer_owner)):
    """The reader added their own file for this title: remember which shelf book it is."""
    _private(response)
    _on(request)
    store, catalog = _bound(request, owner_id)
    settings = request.app.state.settings

    def link():
        if catalog.get_book(copy.book_id) is None:
            raise HTTPException(404, UNKNOWN_BOOK)
        if not store.set_own_copy(entry_id, copy.book_id):
            return None
        entry = store.entry(entry_id)
        return None if entry is None else with_shelf([entry], catalog, settings)[0]
    try:
        entry = await run_in_threadpool(link)
    except CompanionDatabaseBusy:
        raise _busy() from None
    if entry is None:
        raise HTTPException(404, UNKNOWN_TITLE)
    return entry


@router.delete("/{entry_id}", status_code=204)
async def forget_entry(entry_id: str, request: Request,
                       owner_id: OwnerId = Depends(_writer_owner)):
    _on(request)
    store, _catalog = _bound(request, owner_id)
    try:
        gone = await run_in_threadpool(store.forget, entry_id)
    except (CompanionDatabaseBusy, psycopg.OperationalError):
        # Its lock or statement timeout (an import of the reader's is storing): nothing changed.
        raise _busy() from None
    if not gone:
        raise HTTPException(404, UNKNOWN_TITLE)
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.delete("", status_code=204)
async def forget_history(request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    """Everything brought in from other apps, with its highlights. Conversations already had keep
    what was said in them."""
    _on(request)
    store, _catalog = _bound(request, owner_id)
    try:
        await run_in_threadpool(store.forget)
    except (CompanionDatabaseBusy, psycopg.OperationalError):
        raise _busy() from None
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})
