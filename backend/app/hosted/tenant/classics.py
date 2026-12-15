"""The free library in hosted mode (ADR 0041 part 11), at the local paths.

A signed-in reader browses and searches the same shipped catalogue local mode uses (it holds
nothing about any reader), and adds a book to their shelf: the server fetches that one catalogue
entry's EPUB with the local module's own guarded fetch (``app.classics.fetch_classic``: a URL built
from the entry's number on Project Gutenberg's fixed hosts, HTTPS only, redirects followed only
within those hosts, the upload limit read as it streams) and hands it to ``store_epub``, the one
hosted import an uploaded file goes through: the same validation, encryption, object storage and
limits (and no job). The book is then the reader's own like
any upload; nothing fetched is kept for, or shared with, another reader.

Fenced in further than locally: one fetch in flight per reader and ``MAX_FETCHES`` in this
process; a full shelf, or a book already on it, is refused before anything is fetched; the whole
fetch has a deadline (``FETCH_SECONDS``), of which the mirror gets a share (``MIRROR_SECONDS``),
beside the per-step timeouts; and no proxy from the
environment is used. On-demand cover fetches and cached images are scoped to the reader.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import threading
import time
import uuid
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.classics import (
    _DOWNLOAD_URLS,
    _TIMEOUT,
    _USER_AGENT,
    MAX_PAGE,
    SOURCE_NAME,
    SOURCE_URL,
    ClassicTooLarge,
    ClassicUnavailable,
    catalog_summary,
    fetch_classic,
    fetch_cover,
    find_classic,
    front_page,
    search,
    source_tag,
)
from app.hosted.limits import LimitExceededError
from app.hosted.runtime import CacheNamespace, ResourceKind, TenantCacheKey, TenantResourceKey
from app.ingest.cover import image_type
from app.hosted.tenant.api import (
    _limit_failure,
    _owner,
    _private,
    _probation_open_writer_owner,
    store_epub,
)
from app.hosted.tenant.models import AlreadyOnShelfError, OwnerId

router = APIRouter(prefix="/api/classics", tags=["hosted-library"])

# The whole add must answer before the proxies in front give up on it: Cloudflare answers 524 to a
# request with no reply after 100 s, Caddy 504 after 2 minutes (deploy/Caddyfile), and either way
# the reader would see a gateway error, not this module's line. Storing the book comes after:
# 0.5-0.9 s for Little Women's 16.9 MB on this stack's filesystem storage (measured 10 Dec 2026),
# so 80 s of fetching leaves more than 15 s to spare. The fetch ends at its deadline even in the
# middle of a wait on the network (``_Deadline``'s watchdog): no read timeout is added to it.
FETCH_SECONDS = 80.0
# The mirror's share of it, after which the rest goes to the main site. Measured on 10 Dec 2026:
# the mirror sent Little Women (37106, 16.9 MB with its pictures) at 43-71 KB/s, about 5 minutes,
# while the main site sent the same file in 2.5 s; a book that size never arrived in time.
MIRROR_SECONDS = 40.0
_MIRROR = urlsplit(_DOWNLOAD_URLS[0]).hostname
MAX_FETCHES = 4
# Readers with a fetch in flight in this process. Touched only on the event loop, so the check
# and the add below are one step.
_fetching: set = set()

# What a reader is told. Each says what happened and what they can do.
UNKNOWN = "That book isn’t in the library."
ON_SHELF = "This book is already on your shelf."
ADDING = "Mothli is still fetching the last book you asked for. Give it a moment, then try again."
BUSY = "The library is busy just now, so nothing was added. Please try again in a minute."
UNAVAILABLE = ("Mothli couldn’t get this book from Project Gutenberg just now, so nothing was "
               "added. Please try again in a little while.")
TOO_LARGE = "This book’s file is larger than Mothli can keep, so it wasn’t added."
NOT_A_BOOK = ("This book’s file from Project Gutenberg couldn’t be opened, so nothing was added. "
              "Another edition of it may work.")
NOT_SAVED = "Mothli couldn’t save this book just now, so nothing was added. Please try again in a moment."
LIMITS = {
    "book_quota_exceeded": ("Your shelf is full, so this book wasn’t added. Remove a book you no "
                            "longer need, then add it again."),
    "library_storage_exceeded": ("Your shelf has no room left for this book, so it wasn’t added. "
                                 "Remove a book you no longer need, then add it again."),
    "upload_size_exceeded": TOO_LARGE,
}


def _refusal(status: int, code: str, message: str, **extra) -> HTTPException:
    headers = {"Retry-After": str(extra["retry_after_seconds"])} if extra.get(
        "retry_after_seconds") else None
    return HTTPException(status, {"code": code, "message": message, **extra}, headers=headers)


def _limited(exc: LimitExceededError) -> HTTPException:
    """The upload's own limit refusal (same status, code and fields), with a line for the reader."""
    failure = _limit_failure(exc)
    failure.detail = {**failure.detail, "message": LIMITS.get(exc.code, UNAVAILABLE)}
    return failure


def _language():
    return Query("", max_length=12, pattern=r"^[a-z-]*$")


def _tag():
    return Query("", max_length=24, pattern=r"^[a-z]*$")


_BASE = {"source": SOURCE_NAME, "source_url": SOURCE_URL, "covers": True}


def _card(entry, shelved):
    return {"id": entry["id"], "title": entry["title"], "author": entry["author"],
            "language": entry["language"], "book_id": shelved.get(source_tag(entry))}


def _find(classic_id, settings):
    entry = None
    if settings.classics_enabled:
        entry = find_classic(classic_id, min_years_since_death=settings.classics_min_years_since_death)
    if entry is None:
        raise _refusal(404, "unknown_classic", UNKNOWN)
    return entry


@router.get("")
async def list_classics(
    request: Request,
    response: Response,
    q: str = Query("", max_length=120),
    language: str = _language(),
    genre: str = _tag(),
    mood: str = _tag(),
    offset: int = Query(0, ge=0, le=200_000),
    limit: int = Query(40, ge=1, le=MAX_PAGE),
    owner_id: OwnerId = Depends(_owner),
):
    """One page of the catalogue, as locally; ``book_id`` marks the reader's own copy."""
    _private(response)
    settings = request.app.state.settings
    if not settings.classics_enabled:
        return {**_BASE, "enabled": False, "total": 0, "matches": 0, "languages": [], "genres": [],
                "moods": [], "books": []}
    rule = settings.classics_min_years_since_death
    shelved = await request.app.state.tenant_repository.shelved_classics(owner_id)
    matches, page = await asyncio.to_thread(
        search, q, language=language or None, genre=genre or None, mood=mood or None,
        offset=offset, limit=limit, min_years_since_death=rule)
    summary = await asyncio.to_thread(catalog_summary, min_years_since_death=rule)
    return {**_BASE, "enabled": True, **summary, "matches": matches,
            "books": [_card(entry, shelved) for entry in page]}


@router.get("/front")
async def classics_front_page(request: Request, response: Response, language: str = _language(),
                              owner_id: OwnerId = Depends(_owner)):
    """The shelves shown before a reader searches: most read, one per mood, and a few genres."""
    _private(response)
    settings = request.app.state.settings
    if not settings.classics_enabled:
        raise _refusal(404, "library_off", UNKNOWN)
    shelved = await request.app.state.tenant_repository.shelved_classics(owner_id)
    shelves = await asyncio.to_thread(front_page, language=language or None,
                                      min_years_since_death=settings.classics_min_years_since_death)
    return {"covers": True,
            "shelves": [{**shelf, "books": [_card(entry, shelved) for entry in shelf["books"]]}
                        for shelf in shelves]}


@router.get("/{classic_id}/cover")
async def classic_cover(classic_id: str, request: Request, owner_id: OwnerId = Depends(_owner)):
    entry = _find(classic_id, request.app.state.settings)
    runtime = request.app.state.hosted_runtime
    resource = TenantResourceKey(owner_id, ResourceKind.CLASSIC, uuid.UUID(int=entry["pg"]))
    key = TenantCacheKey(resource, CacheNamespace.COVER, "v1")
    async with runtime.serialized(resource):
        blob = await runtime.cache_get(key)
        if blob is None:
            async with request.app.state.cover_downloads:
                blob = await asyncio.to_thread(_download_cover, entry)
            if not blob:
                raise HTTPException(404, "no cover")
            if len(blob) <= 128 * 1024:
                await runtime.cache_set(key, blob)
    return Response(blob, media_type=image_type(blob))


@router.get("/{classic_id}")
async def classic_detail(classic_id: str, request: Request, response: Response,
                         owner_id: OwnerId = Depends(_owner)):
    _private(response)
    entry = _find(classic_id, request.app.state.settings)
    shelved = await request.app.state.tenant_repository.shelved_classics(owner_id)
    labels = {genre["id"]: genre["label"] for genre in catalog_summary()["genres"]}
    return {**_card(entry, shelved),
            "genres": [{"id": genre, "label": labels[genre]} for genre in entry["genres"]],
            "minutes": entry["minutes"], "blurb": entry["blurb"],
            "source_url": f"{SOURCE_URL}ebooks/{entry['pg']}"}


@router.post("/{classic_id}", status_code=201)
async def add_classic(classic_id: str, request: Request, response: Response,
                      owner_id: OwnerId = Depends(_probation_open_writer_owner)):
    """Fetch one catalogue entry's EPUB and import it onto this reader's shelf as an upload is.

    Refused before any fetch: an unknown entry (404), a fetch of this reader's already in flight
    (429), the process's fetches all in use (503), the book already on the shelf (409, with its
    id), a shelf at its limits (the upload's own refusal). A fetch or import that fails leaves
    nothing behind: no row, no stored file."""
    _private(response)
    return await add_entry(request, owner_id, _find(classic_id, request.app.state.settings))


async def add_entry(request, owner_id: OwnerId, entry: dict) -> dict:
    """The add itself, for one catalogue entry, called by the reader's route above. Only
    ``request.app.state`` is read."""
    settings = request.app.state.settings
    tag = source_tag(entry)
    if owner_id.value in _fetching:
        raise _refusal(429, "already_adding", ADDING, retry_after_seconds=5)
    if len(_fetching) >= MAX_FETCHES:
        raise _refusal(503, "library_busy", BUSY, retry_after_seconds=30)
    _fetching.add(owner_id.value)
    try:
        repository = request.app.state.tenant_repository
        shelved = await repository.shelved_classics(owner_id)
        if tag in shelved:
            raise _refusal(409, "already_on_shelf", ON_SHELF, book_id=shelved[tag])
        try:
            await repository.admit_book(owner_id)
        except LimitExceededError as exc:
            raise _limited(exc) from exc
        try:
            blob = await asyncio.to_thread(_download, entry, settings.epub_max_upload_bytes)
        except ClassicTooLarge as exc:
            raise _refusal(413, "too_large", TOO_LARGE) from exc
        except ClassicUnavailable as exc:
            raise _refusal(502, "source_unavailable", UNAVAILABLE) from exc
        try:
            book = await store_epub(request, owner_id, blob, fallback_title=entry["title"],
                                    fallback_author=entry["author"], source_kind=tag)
        except AlreadyOnShelfError as exc:
            raise _refusal(409, "already_on_shelf", ON_SHELF, book_id=str(exc.book_id)) from exc
        except HTTPException as exc:
            if isinstance(exc.__cause__, LimitExceededError):
                raise _limited(exc.__cause__) from exc
            if exc.status_code in (415, 422):
                raise _refusal(422, "not_a_book", NOT_A_BOOK) from exc
            raise _refusal(503, "not_saved", NOT_SAVED) from exc
        except Exception as exc:          # the rows could not be written; the file is gone again
            raise _refusal(503, "not_saved", NOT_SAVED) from exc
    finally:
        _fetching.discard(owner_id.value)
    return book


# ---- the fetch ----------------------------------------------------------------------------------

def _transport() -> httpx.BaseTransport:
    """The network. Tests replace this with a fixture; nothing else may."""
    return httpx.HTTPTransport()


class _Deadline(httpx.BaseTransport):
    """One whole fetch, every hop and every chunk, must finish within ``seconds``. The mirror's
    requests must also finish within ``mirror_seconds`` of the first of them, redirects included:
    a mirror that sends slowly would otherwise spend the whole deadline, and ``fetch_classic``
    would never try the main site. Running out of either is a timeout, which sends
    ``fetch_classic`` on to its next address.

    Cutting each request's timeouts to the time left bounds its connect, its write and its wait
    for the headers, but not its body: httpcore reads the body's read timeout once, as the body
    starts, so a stall late in the body would wait out the whole read timeout (30 s) past the
    deadline. So a watchdog shuts down the host's connections when the time runs out, which ends
    whatever wait is under way at once."""

    def __init__(self, inner: httpx.BaseTransport, seconds: float,
                 mirror_seconds: float | None = None) -> None:
        self._inner, self._until = inner, time.monotonic() + seconds
        self._mirror_seconds, self._mirror_until = mirror_seconds, None
        # A duplicate of every connection's socket this fetch opened, by host (a later request to
        # the same host may reuse one without opening it again). Taken as the connection opens,
        # so it reaches the connection while its TLS handshake waits too, and closed with the
        # fetch.
        self._opened: dict[str, list[socket.socket]] = {}

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host, until = request.url.host, self._until
        if self._mirror_seconds is not None and host == _MIRROR:
            if self._mirror_until is None:
                self._mirror_until = time.monotonic() + self._mirror_seconds
            until = min(until, self._mirror_until)
        left = until - time.monotonic()
        if left <= 0:
            raise httpx.ReadTimeout("the fetch took too long")
        own = request.extensions.get("timeout") or {}
        request.extensions["timeout"] = {
            step: left if own.get(step) is None else min(own[step], left)
            for step in ("connect", "read", "write", "pool")}
        opened = self._opened.setdefault(host, [])

        def trace(event: str, info: dict) -> None:
            if event == "connection.connect_tcp.complete":
                sock = info["return_value"].get_extra_info("socket")
                if sock is not None:
                    opened.append(sock.dup())
        request.extensions["trace"] = trace
        watchdog = _Watchdog(left, opened)
        try:
            response = self._inner.handle_request(request)
        except Exception as exc:
            watchdog.stop()
            if watchdog.fired.is_set():
                raise httpx.ReadTimeout("the fetch took too long") from exc
            raise
        return httpx.Response(response.status_code, headers=response.headers,
                              stream=_Timed(response.stream, watchdog),
                              extensions=response.extensions)

    def close(self) -> None:
        for sockets in self._opened.values():
            for sock in sockets:
                sock.close()
        self._inner.close()


class _Watchdog:
    """After ``seconds``, shut down every connection ``opened`` holds a socket of: a read blocked
    on one returns at once, as a broken connection, which ``_Timed`` and ``_Deadline`` report as
    the timeout it is. A shutdown, not a close, because only a shutdown wakes a read already
    blocked in another thread, and it acts on the connection, whichever socket names it."""

    def __init__(self, seconds: float, opened: list[socket.socket]) -> None:
        self.fired = threading.Event()
        self._opened = opened
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def _fire(self) -> None:
        self.fired.set()
        for sock in self._opened:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    def stop(self) -> None:
        self._timer.cancel()


class _Timed(httpx.SyncByteStream):
    """The body, ended as a timeout once the watchdog has fired."""

    def __init__(self, inner, watchdog: _Watchdog) -> None:
        self._inner, self._watchdog = inner, watchdog

    def __iter__(self):
        fired = self._watchdog.fired
        try:
            for chunk in self._inner:
                if fired.is_set():
                    raise httpx.ReadTimeout("the fetch took too long")
                yield chunk
            # A body that ends when the connection closes ends normally at the shutdown too: it
            # is cut short all the same.
            if fired.is_set():
                raise httpx.ReadTimeout("the fetch took too long")
        except Exception as exc:
            if fired.is_set() and not isinstance(exc, httpx.ReadTimeout):
                raise httpx.ReadTimeout("the fetch took too long") from exc
            raise
        finally:
            self._watchdog.stop()

    def close(self) -> None:
        self._watchdog.stop()
        close = getattr(self._inner, "close", None)
        if close is not None:
            close()


def _download_cover(entry):
    with httpx.Client(transport=_Deadline(_transport(), 10), timeout=5, trust_env=False,
                      headers={"user-agent": _USER_AGENT}) as client:
        return fetch_cover(entry, client=client)


def _download(entry: dict, max_bytes: int, *, user_agent: str = _USER_AGENT) -> bytes:
    """``fetch_classic`` on a client of our own: no redirects followed by the client itself (the
    local module follows them only within its allowed hosts), no proxy from the environment, the
    local per-step timeouts, a deadline for the whole fetch and the mirror's share of it. The
    catalogue's pre-built index (ADR 0062) fetches through here too, saying so in
    ``user_agent``."""
    with httpx.Client(transport=_Deadline(_transport(), FETCH_SECONDS, MIRROR_SECONDS),
                      timeout=_TIMEOUT, follow_redirects=False, trust_env=False,
                      headers={"user-agent": user_agent}) as client:
        return fetch_classic(entry, max_bytes=max_bytes, client=client)
