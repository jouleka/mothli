"""Session-derived hosted tenant API. Client-supplied owner identity is never accepted.

Credential policy (ADR 0047): every route takes its reader through exactly one of the
dependencies below, and that choice is the route's policy, checked for every mounted route by
``tests/hosted/test_credential_policy.py``.

- ``_owner``: reads; the cookie or a native bearer token.
- ``_writer_owner``: writes; the cookie with its CSRF token, or a bearer token.
- ``_cookie_csrf_owner``: writes for the browser only (Polar's); a bearer token is ``web_only``.
- ``_bearer_owner`` / ``_bearer_owner_any_state``: the apps only (store billing); a cookie is
  ``app_only``.
- ``_recent_bearer_writer_owner``: as ``_writer_owner``, and a bearer session must have
  authenticated recently (deleting the account from the app).

AI consent (ADR 0047, ``app.hosted.consent``) is read and answered here, at
``/api/consent/ai``, by the browser and the apps alike.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import uuid
from datetime import UTC, timedelta
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from starlette.datastructures import UploadFile

from app.history_web import UploadTooLarge
from app.hosted.auth.api import (
    AuthenticatedSession,
    _now,
    authenticated_session,
    csrf_valid,
    is_recent,
    pending_deletion_detail,
    write_allowed,
)
from app.hosted import consent
from app.hosted.auth.probation import NEW_SIGN_IN_METHOD
from app.hosted.companion import CompanionDatabaseBusy
from app.hosted.limits import LimitExceededError
from app.hosted.runtime import CacheNamespace, ResourceKind, TenantCacheKey, TenantResourceKey
from app.hosted.storage import (
    EPUB_MEDIA_TYPE,
    ObjectConflictError,
    ObjectIntegrityError,
    ObjectNotFoundError,
    ObjectPolicyError,
    ObjectStorageUnavailableError,
    SourceObjectRef,
    new_source_ref,
)
from app.hosted.tenant.models import (
    FuturePositionVersionError,
    InvalidPositionError,
    MissingTenantResourceError,
    OwnerId,
    StalePositionEpochError,
)
from app.ingest.book_type import detect_book_type
from app.ingest.cover import extract_thumbnail
from app.ingest.extraction.chapter_text import segment_for_ingest, split_hash_of
from app.ingest.segmentation.epub_segmenter import EpubDrmError
from app.series import series_hint

router = APIRouter(prefix="/api", tags=["hosted-library"])
_LOG = logging.getLogger(__name__)


class AIConsentIn(BaseModel):
    """The reader's answer to the consent text of ``version``: yes, no, or no longer."""

    model_config = ConfigDict(extra="forbid")
    version: StrictInt = Field(ge=1, le=1_000_000)
    decision: Literal["granted", "declined", "withdrawn"]


class AIConsentAnswerOut(BaseModel):
    """The reader's latest answer (documentation of ``GET``/``PUT /api/consent/ai`` only)."""

    decision: Literal["granted", "declined", "withdrawn"]
    version: int
    decided_at: str
    client_kind: Literal["web", "ios", "android"]


class AIConsentProcessorOut(BaseModel):
    """A company that would receive the reader's reading and questions, and what it does."""

    name: str
    role: Literal["writer", "checker"]
    does: str


class AIConsentOut(BaseModel):
    """What ``GET`` and ``PUT /api/consent/ai`` answer. Documentation only: the routes build
    the answer themselves, and a test checks it against this model."""

    required_version: int
    current: AIConsentAnswerOut | None
    processors: list[AIConsentProcessorOut]


# The PUT's 422 (documentation only): ``{"detail": {"code": "ai_consent_version", "version":
# <the current one>}}`` for a version it cannot record (a yes to any version but the current one,
# or any answer to a version above it), or FastAPI's usual validation error for a body that is
# not an answer.
_AI_CONSENT_PUT_422 = {
    "description": "A version that cannot be recorded, or a body that is not an answer",
    "content": {"application/json": {"schema": {"anyOf": [
        {"title": "AIConsentVersionRefusal", "type": "object", "required": ["detail"],
         "properties": {"detail": {
             "type": "object", "required": ["code", "version"],
             "properties": {"code": {"const": "ai_consent_version", "type": "string"},
                            "version": {"type": "integer"}}}}},
        {"$ref": "#/components/schemas/HTTPValidationError"}]}}}}


class PositionResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position_epoch: StrictInt = Field(ge=0, le=2**63 - 1)
    # "Read it fresh": also forget what was read, as the local route does.
    fresh: StrictBool = False


class PositionUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cfi: str = Field(min_length=1, max_length=4096)
    offset: StrictInt = Field(ge=0, le=2**63 - 1)
    completed_chapter: StrictInt = Field(ge=0, le=2**31 - 1)
    position_epoch: StrictInt = Field(ge=0, le=2**63 - 1)
    base_version: StrictInt = Field(ge=0, le=2**63 - 1)
    client_id: uuid.UUID
    client_sequence: StrictInt = Field(ge=1, le=2**63 - 1)


class ReaderPreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    font_size: Literal["small", "book", "large", "x-large"]
    line_height: Literal["compact", "comfortable", "relaxed"]
    measure: Literal["narrow", "balanced", "wide"]
    theme: Literal["paper", "sepia", "night", "system"]
    margins: Literal["compact", "balanced", "generous"]
    typeface: Literal["publisher", "serif", "sans"]


class TextQuoteAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exact: str = Field(min_length=1, max_length=2000)
    prefix: str = Field(default="", max_length=200)
    suffix: str = Field(default="", max_length=200)


class ReaderMarkAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cfi: str = Field(min_length=1, max_length=4096, pattern=r"^epubcfi\(.+\)$")
    atom: StrictInt = Field(ge=1, le=2**31 - 1)
    quote: TextQuoteAnchor | None = None


class HighlightIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReaderMarkAnchor
    color: Literal["yellow", "green", "blue", "pink"] = "yellow"
    selected_text: str = Field(min_length=1, max_length=2000)

    @field_validator("selected_text")
    @classmethod
    def selected_text_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("selected text is blank")
        return value


class AnnotationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReaderMarkAnchor
    body: str = Field(min_length=1, max_length=10000)
    highlight_id: uuid.UUID | None = None

    @field_validator("body")
    @classmethod
    def body_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("annotation is blank")
        return value


class BookmarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReaderMarkAnchor
    label: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("label")
    @classmethod
    def label_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("bookmark label is blank")
        return value


class HighlightUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    color: Literal["yellow", "green", "blue", "pink"]


class AnnotationUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def body_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("annotation is blank")
        return value


class BookmarkUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=500)

    @field_validator("label")
    @classmethod
    def label_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("bookmark label is blank")
        return value


async def _session(request: Request) -> AuthenticatedSession:
    value = await authenticated_session(request)
    if value is None:
        raise HTTPException(401, "Authentication required")
    # A reader who asked to delete their account may sign in again only to keep it or sign out
    # (ADR 0041 part 8). Every reader route refuses them here, before anything of theirs is read
    # or any model is called, with a code the app recognises.
    if value.principal.erase_after is not None:
        raise HTTPException(403, pending_deletion_detail(value.principal.erase_after))
    return value


async def _owner_input_guard(request: Request) -> None:
    forbidden = {
        "owner",
        "ownerid",
        "userid",
        "credentialid",
        "objectid",
        "objectkey",
        "sourceobjectid",
        "storagekey",
    }
    for key in request.query_params:
        normalized = key.casefold().replace("_", "").replace("-", "")
        if normalized in forbidden:
            raise HTTPException(422, "storage and owner identity are server-derived")


async def _owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    return await _limited(request, session)


WEB_ONLY = "web_only"
APP_ONLY = "app_only"
REAUTH_REQUIRED = "reauth_required"


def probation_refusal(session: AuthenticatedSession) -> HTTPException:
    """ADR 0052: what a session made through a new way of signing in is told where probation
    shuts the door, with when it ends (null: when the reader answers from an older way)."""
    until = session.principal.probation_until
    return HTTPException(403, {"code": NEW_SIGN_IN_METHOD,
                               "until": None if until is None else until.astimezone(UTC).isoformat()})


def require_settled(session: AuthenticatedSession) -> None:
    """Refuse a session on probation (ADR 0052). Every write dependency below calls it, so a
    write is refused on probation unless its route takes ``_probation_open_writer_owner``; a
    route that checks the session in its body calls it itself where the list says so."""
    if session.principal.probation:
        raise probation_refusal(session)


async def _limited(request: Request, session: AuthenticatedSession) -> OwnerId:
    owner_id = OwnerId(session.principal.owner_id)
    try:
        await request.app.state.tenant_repository.consume_request_limit(owner_id)
    except LimitExceededError as exc:
        raise _limit_failure(exc) from exc
    return owner_id


async def _cookie_csrf_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """A write the browser alone may make (Polar's checkout, cancel, keep and portal): the
    cookie and its CSRF token, exactly as every write was before ADR 0047. A native bearer token
    is told ``web_only`` before anything else. The default for a route that names no other."""
    if session.via != "cookie":
        raise HTTPException(403, {"code": WEB_ONLY})
    if not csrf_valid(request, session):
        raise HTTPException(403, "CSRF validation failed")
    require_settled(session)
    return await _limited(request, session)


async def _writer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """A write the browser and the apps may both make: the cookie with its CSRF token, or a
    native bearer token (ADR 0047). Everything after is the same for both. Refused on probation
    (ADR 0052)."""
    if not write_allowed(request, session):
        raise HTTPException(403, "CSRF validation failed")
    require_settled(session)
    return await _limited(request, session)


async def _probation_open_writer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """As ``_writer_owner``, and open to a session on probation (ADR 0052): only the writes the
    list opens, reading's own (the place, marks added, uploads, chat), use it."""
    if not write_allowed(request, session):
        raise HTTPException(403, "CSRF validation failed")
    return await _limited(request, session)


async def _recent_bearer_writer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """As ``_writer_owner``; a bearer session must also have authenticated at the provider within
    RECENT_AUTH_SECONDS, else ``reauth_required`` and the app signs in again first (ADR 0047:
    a token taken from a phone cannot delete the account). The browser's cookie is unchanged."""
    if not write_allowed(request, session):
        raise HTTPException(403, "CSRF validation failed")
    if session.via == "bearer":
        at = session.principal.authenticated_at
        window = timedelta(seconds=request.app.state.settings.recent_auth_seconds)
        if at is None or _now(request) - at > window:
            raise HTTPException(403, {"code": REAUTH_REQUIRED})
    require_settled(session)
    return await _limited(request, session)


async def _recent_writer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """As ``_writer_owner``, and the session, cookie or bearer, must have authenticated at the
    provider within RECENT_AUTH_SECONDS, else ``reauth_required`` (ADR 0051: confirming or
    removing a way of signing in). The web's step-up is a sign-in with ``intent=reauth``."""
    if not write_allowed(request, session):
        raise HTTPException(403, "CSRF validation failed")
    if not is_recent(request, session.principal):
        raise HTTPException(403, {"code": REAUTH_REQUIRED})
    require_settled(session)
    return await _limited(request, session)


async def _recent_bearer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """A route for the apps alone that also needs recent authentication (ADR 0051: verifying a
    way of signing in the app has just proved). The browser's cookie is told ``app_only``."""
    if session.via != "bearer":
        raise HTTPException(403, {"code": APP_ONLY})
    if not is_recent(request, session.principal):
        raise HTTPException(403, {"code": REAUTH_REQUIRED})
    require_settled(session)
    return await _limited(request, session)


async def _bearer_owner(
    request: Request,
    session: AuthenticatedSession = Depends(_session),
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """A route for the apps alone (store purchases): a native bearer token; the browser's cookie
    is told ``app_only``. A reader waiting to be erased is refused by ``_session``, and one on
    probation here (store purchase management, ADR 0052)."""
    if session.via != "bearer":
        raise HTTPException(403, {"code": APP_ONLY})
    require_settled(session)
    return await _limited(request, session)


async def _bearer_owner_any_state(
    request: Request,
    _guard: None = Depends(_owner_input_guard),
) -> OwnerId:
    """As ``_bearer_owner``, for a reader in any state, one waiting to be erased included (as
    ``/api/account/export`` is): store purchase verification must record a purchase whatever
    the account's state."""
    session = await authenticated_session(request)
    if session is None:
        raise HTTPException(401, "Authentication required")
    if session.via != "bearer":
        raise HTTPException(403, {"code": APP_ONLY})
    owner = await _limited(request, session)
    # The route answers with the plan as this session sees it (ADR 0058).
    request.state.mothli_session = session
    return owner


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"


def _resource(owner_id: OwnerId, kind: ResourceKind, resource_id: uuid.UUID) -> TenantResourceKey:
    return TenantResourceKey(owner_id, kind, resource_id)


def _storage_failure(exc: Exception) -> HTTPException:
    if isinstance(exc, ObjectPolicyError):
        return HTTPException(422, str(exc))
    if isinstance(exc, ObjectNotFoundError):
        return HTTPException(404, "source EPUB not found")
    return HTTPException(503, "source object storage is unavailable")


def _limit_failure(exc: LimitExceededError) -> HTTPException:
    status = 429 if exc.retry_after_seconds is not None else (
        413 if exc.code == "upload_size_exceeded" else 409
    )
    headers = (
        {"Retry-After": str(exc.retry_after_seconds)}
        if exc.retry_after_seconds is not None
        else None
    )
    return HTTPException(
        status,
        {
            "code": exc.code,
            "limit": exc.limit,
            "retry_after_seconds": exc.retry_after_seconds,
            "action": exc.action,
        },
        headers=headers,
    )


# The upload's body as the API document has always described it, when FastAPI parsed it from an
# ``UploadFile`` parameter. The route now reads the body itself, so FastAPI documents none.
_UPLOAD_BODY = {"required": True, "content": {"multipart/form-data": {"schema": {
    "title": "Body_upload_book_api_books_post", "type": "object", "required": ["file"],
    "properties": {"file": {"title": "File", "type": "string",
                            "contentMediaType": "application/octet-stream"}}}}}}
# Also what ``_UploadBodyLimit`` in ``app.main`` answers when the size says so before any reading.
_TOO_LARGE = "EPUB upload exceeds the configured size limit"
_UPLOAD_INVALID = {422: {"description": "Validation Error", "content": {"application/json": {
    "schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}}}


# A book is read whole into memory (up to ``epub_max_upload_bytes``, 128 MiB) and then split into
# chapters, so this process reads or stores at most ``MAX_BOOK_READS`` uploads at once, and each
# reader one upload at a time. As for the history upload (``app.hosted.tenant.history``): a
# reader's upload holds its place in ``_uploading`` from the start, and one of the process's
# places in ``_reading_books`` only once its file has arrived on disk and before it is read into
# memory, so a slow connection keeps no one else out. Touched only on the event loop, so each
# check and the change after it are one step.
MAX_BOOK_READS = 2
_uploading: set = set()
_reading_books: set = set()
UPLOAD_REFUSALS = {
    "upload_in_progress": "Mothli is still adding the last book you uploaded. Give it a moment, "
                          "then try again.",
    "uploads_busy": "Mothli is busy adding other books just now, so this one wasn’t added. Please "
                    "try again in a minute.",
}


def _upload_refused(status: int, code: str, headers: dict | None = None) -> HTTPException:
    """In the history upload's words (``app.history_web.refusal``): a code and a message to show."""
    return HTTPException(status, {"code": code, "message": UPLOAD_REFUSALS[code]},
                         headers=headers)


@router.post("/books", status_code=201, openapi_extra={"requestBody": _UPLOAD_BODY},
             responses=_UPLOAD_INVALID)
async def upload_book(
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
):
    """The body is read here, once the session and its limits have let the reader in: a
    parameter for the file would have FastAPI spool all of it first, for anyone (security review
    R2W-2). Every refusal is answered as FastAPI answered it then."""
    _private(response)
    if owner_id in _uploading:
        raise _upload_refused(429, "upload_in_progress", {"Retry-After": "5"})
    _uploading.add(owner_id)
    try:
        return await _upload_book(request, owner_id)
    finally:
        _reading_books.discard(owner_id)
        _uploading.discard(owner_id)


async def _upload_book(request: Request, owner_id: OwnerId) -> dict:
    try:
        form = await request.form()
    except UploadTooLarge:
        raise HTTPException(413, _TOO_LARGE) from None
    except Exception:  # noqa: BLE001 - FastAPI's own answer to a body it cannot parse
        raise HTTPException(400, "There was an error parsing the body") from None
    try:
        file = form.get("file")
        if file is None or file == "":
            raise RequestValidationError([{"type": "missing", "loc": ("body", "file"),
                                           "msg": "Field required", "input": None}])
        if not isinstance(file, UploadFile):
            raise RequestValidationError([{
                "type": "value_error", "loc": ("body", "file"),
                "msg": f"Value error, Expected UploadFile, received: {type(file)}",
                "input": file, "ctx": {"error": {}}}])
        if set(form) != {"file"} or len(form.getlist("file")) != 1:
            raise HTTPException(422, "upload accepts exactly one server-addressed EPUB file")
        if file.content_type != EPUB_MEDIA_TYPE:
            raise HTTPException(415, "EPUB upload must use application/epub+zip")
        # Others' files may have arrived first while this one did. Refused here, the file stays
        # on disk, unread. A 429, not the history upload's 503: released app builds take a 503
        # from this route for a server they cannot reach, and stop opening books.
        if len(_reading_books) >= MAX_BOOK_READS:
            raise _upload_refused(429, "uploads_busy", {"Retry-After": "60"})
        _reading_books.add(owner_id)
        limit = request.app.state.settings.epub_max_upload_bytes
        blob = await file.read(limit + 1)
    finally:
        await form.close()
    if len(blob) > limit:
        raise HTTPException(413, _TOO_LARGE)
    if not blob:
        raise HTTPException(422, "empty upload")
    return await store_epub(
        request, owner_id, blob, fallback_title=(file.filename or "book.epub").rsplit(".", 1)[0]
    )


class NoBodyChapters(ValueError):
    """The EPUB opened, but no chapter of the book proper was found in it."""


def segment_epub(blob: bytes, book_id: str):
    """``(result, chapters)`` of one EPUB, as an import of it under ``book_id`` makes them.
    Raises ``EpubDrmError``, ``NoBodyChapters``, or whatever the parser raises on a file it
    cannot read."""
    result, chapters = segment_for_ingest(blob, book_id)
    if result.mode == "none" or not chapters:
        raise NoBodyChapters("no body chapters detected in this EPUB")
    return result, chapters


def epub_fingerprints(blob: bytes, chapters, book_id: str) -> tuple[str, str]:
    """The file's SHA-256 and its split fingerprint (ADR 0044 section 1), which key its story
    memory and its passage index. ``segment_epub`` and this are the one place an import works
    them out: ``store_epub`` for every reader's import, and the catalogue's pre-built passage
    index (ADR 0062), so a set built ahead is keyed exactly as a reader's copy of the same file
    is."""
    return hashlib.sha256(blob).hexdigest(), split_hash_of(chapters, book_id)


async def store_epub(
    request: Request,
    owner_id: OwnerId,
    blob: bytes,
    *,
    fallback_title: str,
    fallback_author: str | None = None,
    source_kind: str = "upload",
) -> dict:
    """The hosted import of one EPUB for this owner: validated and segmented, stored encrypted
    under the owner's own object, then its rows and search text written in one transaction under the owner's limits; the object is removed again if that
    transaction fails.
    The upload route and the free library's add both come here, so a book from either is
    imported the same way (ADR 0041 part 11)."""
    book_id = uuid.uuid4()
    incarnation = uuid.uuid4()
    ref = new_source_ref(owner_id)
    try:
        result, chapters = await asyncio.to_thread(segment_epub, blob, str(book_id))
    except EpubDrmError as exc:
        raise HTTPException(
            422, "DRM-protected EPUBs are not supported; import a DRM-free EPUB"
        ) from exc
    except NoBodyChapters:
        raise HTTPException(422, "no body chapters detected in this EPUB") from None
    except Exception as exc:
        raise HTTPException(422, f"not a readable EPUB: {type(exc).__name__}") from exc

    profile = detect_book_type(result, chapters)
    title = result.title or fallback_title
    author = result.author or fallback_author
    # The file's hash and how it was split into chapters (ADR 0044 section 1): two copies are one
    # book only when both are equal, since story memory is stamped by chapter number.
    # Off the event loop (hashing up to 128 MB), and outside the ``try`` above as before, so
    # nothing it raises is answered as an unreadable EPUB.
    checksum, split_hash = await asyncio.to_thread(epub_fingerprints, blob, chapters, str(book_id))
    hint = await asyncio.to_thread(series_hint, io.BytesIO(blob))
    char_start = 0
    search_documents = []
    for _atom, chapter in zip(result.atoms, chapters, strict=True):
        char_end = char_start + max(1, len(chapter["text"]))
        search_documents.append(
            {
                "ordinal": chapter["ordinal"],
                "href": chapter["href"],
                "title": chapter["title"],
                "part_label": chapter["part_label"],
                "content": chapter["text"],
                "char_start": char_start,
                "char_end": char_end,
            }
        )
        char_start = char_end
    library_key = _resource(owner_id, ResourceKind.LIBRARY, owner_id.value)
    async with request.app.state.hosted_runtime.serialized(library_key):
        try:
            receipt = await asyncio.to_thread(
                request.app.state.object_storage.put,
                ref,
                blob,
                media_type=EPUB_MEDIA_TYPE,
                expected_sha256=checksum,
            )
        except (
            ObjectConflictError,
            ObjectPolicyError,
            ObjectIntegrityError,
            ObjectStorageUnavailableError,
        ) as exc:
            raise _storage_failure(exc) from exc
        try:
            book = await request.app.state.tenant_repository.create_uploaded_book(
                owner_id,
                book_id=book_id,
                incarnation=incarnation,
                title=title,
                author=author,
                file_hash=checksum,
                split_hash=split_hash,
                content_language=result.content_language,
                book_type=profile.book_type,
                object_id=ref.object_id,
                storage_provider=receipt.provider,
                media_type=receipt.media_type,
                byte_size=receipt.byte_size,
                encryption=receipt.encryption,
                search_documents=search_documents,
                source_kind=source_kind,
                series_hint=hint,
            )
        except BaseException as exc:
            try:
                await asyncio.shield(
                    asyncio.to_thread(request.app.state.object_storage.delete, ref)
                )
            except Exception:
                _LOG.error("source object compensation failed after metadata transaction error")
            if isinstance(exc, LimitExceededError):
                raise _limit_failure(exc) from exc
            raise
    return {**book, "mode": result.mode, "atoms": len(chapters)}


@router.get("/limits")
async def get_limits(
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    return await request.app.state.tenant_repository.limit_status(owner_id)


@router.get("/books")
async def list_books(request: Request, response: Response, owner_id: OwnerId = Depends(_owner)):
    _private(response)
    key = _resource(owner_id, ResourceKind.LIBRARY, owner_id.value)
    async with request.app.state.hosted_runtime.serialized(key):
        return await request.app.state.tenant_repository.list_books(owner_id)


@router.get("/books/{book_id}")
async def get_book(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    resource = _resource(owner_id, ResourceKind.BOOK, book_id)
    cache_key = TenantCacheKey(resource, CacheNamespace.BOOK_METADATA, "v1")
    async with request.app.state.hosted_runtime.serialized(resource):
        cached = await request.app.state.hosted_runtime.cache_get(cache_key)
        if cached is not None:
            return cached
        book = await request.app.state.tenant_repository.get_book(owner_id, book_id)
        if book is None:
            raise HTTPException(404, "unknown book")
        await request.app.state.hosted_runtime.cache_set(cache_key, book)
        return book


@router.get("/books/{book_id}/manifest")
async def get_book_manifest(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        manifest = await request.app.state.tenant_repository.get_book_manifest(
            owner_id, book_id
        )
        if manifest is None:
            raise HTTPException(404, "unknown book")
        return manifest


async def _source_record(request, owner_id, book_id):
    record = await request.app.state.tenant_repository.source_object(owner_id, book_id)
    if record is None:
        raise HTTPException(404, "unknown book")
    return record


async def _read_source(request, owner_id, record):
    if record.provider != request.app.state.object_storage.provider:
        raise HTTPException(503, "source object storage is unavailable")
    ref = SourceObjectRef(owner_id, record.object_id)
    try:
        stored = await asyncio.to_thread(request.app.state.object_storage.get, ref)
    except (ObjectNotFoundError, ObjectIntegrityError, ObjectStorageUnavailableError) as exc:
        raise _storage_failure(exc) from exc
    if (
        stored.media_type != record.media_type
        or stored.byte_size != record.byte_size
        or stored.sha256 != record.sha256
    ):
        raise HTTPException(503, "source object metadata does not match stored bytes")
    return stored


@router.get("/books/{book_id}/cover")
async def book_cover(book_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_owner)):
    resource = _resource(owner_id, ResourceKind.BOOK, book_id)
    runtime = request.app.state.hosted_runtime
    async with runtime.serialized(resource):
        record = await _source_record(request, owner_id, book_id)
        key = TenantCacheKey(resource, CacheNamespace.COVER, str(record.book_incarnation))
        picture = await runtime.cache_get(key)
        if picture is None:
            async with request.app.state.cover_extractions:
                stored = await _read_source(request, owner_id, record)
                picture = await asyncio.to_thread(extract_thumbnail, io.BytesIO(stored.data))
            await runtime.cache_set(key, picture)
    if not picture:
        raise HTTPException(404, "no cover")
    return Response(picture, media_type="image/webp")


@router.get("/books/{book_id}/epub")
async def stream_epub(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    resource = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(resource):
        record = await _source_record(request, owner_id, book_id)
        stored = await _read_source(request, owner_id, record)

    def chunks():
        for offset in range(0, len(stored.data), 64 * 1024):
            yield stored.data[offset : offset + 64 * 1024]

    return StreamingResponse(
        chunks(),
        media_type=EPUB_MEDIA_TYPE,
        headers={
            "Content-Length": str(stored.byte_size),
            "Content-Disposition": f'inline; filename="{book_id}.epub"',
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
        },
    )


@router.delete("/books/{book_id}", status_code=204)
async def delete_book(
    book_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId = Depends(_writer_owner),
):
    resource = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(resource):
        record = await request.app.state.tenant_repository.source_object(owner_id, book_id)
        if record is None:
            raise HTTPException(404, "unknown book")
        if record.provider != request.app.state.object_storage.provider:
            raise HTTPException(503, "source object storage is unavailable")
        try:
            await asyncio.to_thread(
                request.app.state.object_storage.delete,
                SourceObjectRef(owner_id, record.object_id),
            )
        except ObjectStorageUnavailableError as exc:
            raise _storage_failure(exc) from exc
        if not await request.app.state.tenant_repository.remove_book(owner_id, book_id):
            raise HTTPException(404, "unknown book")
        await request.app.state.hosted_runtime.cache_invalidate_resource(resource)
    return Response(status_code=204)


@router.get("/books/{book_id}/position")
async def get_position(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        position = await request.app.state.tenant_repository.get_position(owner_id, book_id)
        if position is None:
            raise HTTPException(404, "unknown book")
        return position


@router.get("/books/{book_id}/preferences")
async def get_reader_preferences(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        preferences = await request.app.state.tenant_repository.get_reader_preferences(
            owner_id, book_id
        )
        if preferences is None:
            raise HTTPException(404, "unknown book")
        return preferences


@router.get("/books/{book_id}/search")
async def search_book(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    q: str = Query(min_length=2, max_length=200),
    limit: int = Query(default=20, ge=1, le=50),
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(422, "search query is too short")
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        results = await request.app.state.tenant_repository.search_book(
            owner_id, book_id, query, limit=limit
        )
        if results is None:
            raise HTTPException(404, "unknown book")
        return results


@router.get("/books/{book_id}/marks")
async def list_reader_marks(
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        marks = await request.app.state.tenant_repository.list_reader_marks(owner_id, book_id)
        if marks is None:
            raise HTTPException(404, "unknown book")
        return marks


@router.get("/books/{book_id}/marks/export")
async def export_reader_marks(
    book_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId = Depends(_owner),
):
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        marks = await request.app.state.tenant_repository.list_reader_marks(owner_id, book_id)
        if marks is None:
            raise HTTPException(404, "unknown book")
    payload = {
        "format": "litlet-reader-marks",
        "version": 1,
        "book_id": str(book_id),
        **marks,
    }
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "Content-Disposition": f'attachment; filename="litlet-marks-{book_id}.json"',
        },
    )


async def _create_reader_mark(
    *,
    kind: str,
    body: HighlightIn | AnnotationIn | BookmarkIn,
    book_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId,
    expected_epoch: int | None,
):
    _private(response)
    values = body.model_dump()
    anchor = values.pop("anchor")
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        try:
            return await request.app.state.tenant_repository.create_reader_mark(
                owner_id, book_id, kind=kind, anchor=anchor, expected_epoch=expected_epoch, **values
            )
        except MissingTenantResourceError as exc:
            raise HTTPException(404, "unknown book or linked highlight") from exc
        except InvalidPositionError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post("/books/{book_id}/highlights", status_code=201)
async def create_highlight(
    book_id: uuid.UUID,
    body: HighlightIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
    x_reader_epoch: int | None = Header(default=None, ge=0, le=2**63 - 1),
):
    return await _create_reader_mark(
        kind="highlight", body=body, book_id=book_id, request=request,
        response=response, owner_id=owner_id, expected_epoch=x_reader_epoch,
    )


@router.post("/books/{book_id}/annotations", status_code=201)
async def create_annotation(
    book_id: uuid.UUID,
    body: AnnotationIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
    x_reader_epoch: int | None = Header(default=None, ge=0, le=2**63 - 1),
):
    return await _create_reader_mark(
        kind="annotation", body=body, book_id=book_id, request=request,
        response=response, owner_id=owner_id, expected_epoch=x_reader_epoch,
    )


@router.post("/books/{book_id}/bookmarks", status_code=201)
async def create_bookmark(
    book_id: uuid.UUID,
    body: BookmarkIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
    x_reader_epoch: int | None = Header(default=None, ge=0, le=2**63 - 1),
):
    return await _create_reader_mark(
        kind="bookmark", body=body, book_id=book_id, request=request,
        response=response, owner_id=owner_id, expected_epoch=x_reader_epoch,
    )


async def _update_reader_mark(
    *,
    kind: str,
    value: str,
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    request: Request,
    response: Response,
    owner_id: OwnerId,
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        mark = await request.app.state.tenant_repository.update_reader_mark(
            owner_id, book_id, mark_id, kind=kind, value=value
        )
        if mark is None:
            raise HTTPException(404, "unknown mark")
        return mark


@router.patch("/books/{book_id}/highlights/{mark_id}")
async def update_highlight(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    body: HighlightUpdateIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _update_reader_mark(
        kind="highlight", value=body.color, book_id=book_id, mark_id=mark_id,
        request=request, response=response, owner_id=owner_id,
    )


@router.patch("/books/{book_id}/annotations/{mark_id}")
async def update_annotation(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    body: AnnotationUpdateIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _update_reader_mark(
        kind="annotation", value=body.body, book_id=book_id, mark_id=mark_id,
        request=request, response=response, owner_id=owner_id,
    )


@router.patch("/books/{book_id}/bookmarks/{mark_id}")
async def update_bookmark(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    body: BookmarkUpdateIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _update_reader_mark(
        kind="bookmark", value=body.label, book_id=book_id, mark_id=mark_id,
        request=request, response=response, owner_id=owner_id,
    )


async def _delete_reader_mark(
    *,
    kind: str,
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId,
):
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        deleted = await request.app.state.tenant_repository.delete_reader_mark(
            owner_id, book_id, mark_id, kind=kind
        )
        if not deleted:
            raise HTTPException(404, "unknown mark")
    return Response(status_code=204)


@router.delete("/books/{book_id}/highlights/{mark_id}", status_code=204)
async def delete_highlight(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _delete_reader_mark(
        kind="highlight", book_id=book_id, mark_id=mark_id,
        request=request, owner_id=owner_id,
    )


@router.delete("/books/{book_id}/annotations/{mark_id}", status_code=204)
async def delete_annotation(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _delete_reader_mark(
        kind="annotation", book_id=book_id, mark_id=mark_id,
        request=request, owner_id=owner_id,
    )


@router.delete("/books/{book_id}/bookmarks/{mark_id}", status_code=204)
async def delete_bookmark(
    book_id: uuid.UUID,
    mark_id: uuid.UUID,
    request: Request,
    owner_id: OwnerId = Depends(_writer_owner),
):
    return await _delete_reader_mark(
        kind="bookmark", book_id=book_id, mark_id=mark_id,
        request=request, owner_id=owner_id,
    )


@router.put("/books/{book_id}/preferences")
async def put_reader_preferences(
    book_id: uuid.UUID,
    preferences: ReaderPreferencesIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        try:
            return await request.app.state.tenant_repository.upsert_reader_preferences(
                owner_id,
                book_id,
                **preferences.model_dump(),
            )
        except MissingTenantResourceError as exc:
            raise HTTPException(404, "unknown book") from exc


@router.put("/books/{book_id}/position")
async def update_position(
    book_id: uuid.UUID,
    update: PositionUpdateIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_probation_open_writer_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    settings = request.app.state.settings
    async with request.app.state.hosted_runtime.serialized(key):
        try:
            return await request.app.state.tenant_repository.update_position(
                owner_id,
                book_id,
                cfi=update.cfi,
                offset=update.offset,
                completed_chapter=update.completed_chapter,
                expected_epoch=update.position_epoch,
                base_version=update.base_version,
                client_id=update.client_id,
                client_sequence=update.client_sequence,
                # With the read map the chapter counter moves when chapters are read, not when a
                # page is reached, as locally (app/api/reading.py put_position): a chapter the
                # reader said they have not read is never counted again by turning past it.
                move_counter=not (settings.reader_read_map and settings.reader_page_context),
            )
        except MissingTenantResourceError as exc:
            raise HTTPException(404, "unknown book") from exc
        except StalePositionEpochError as exc:
            raise HTTPException(
                409, "reading position was reset in another session; reload before continuing"
            ) from exc
        except FuturePositionVersionError as exc:
            raise HTTPException(
                409, "reading position version is ahead of the server; reload before continuing"
            ) from exc
        except InvalidPositionError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/books/{book_id}/position/reset")
async def reset_position(
    book_id: uuid.UUID,
    reset: PositionResetIn,
    request: Request,
    response: Response,
    owner_id: OwnerId = Depends(_writer_owner),
):
    _private(response)
    key = _resource(owner_id, ResourceKind.BOOK, book_id)
    async with request.app.state.hosted_runtime.serialized(key):
        try:
            return await request.app.state.tenant_repository.reset_position(
                owner_id, book_id, reset.position_epoch, fresh=reset.fresh
            )
        except MissingTenantResourceError as exc:
            raise HTTPException(404, "unknown book") from exc
        except StalePositionEpochError as exc:
            raise HTTPException(
                409, "reading position was reset in another session; reload before continuing"
            ) from exc


@router.get("/costs")
async def list_costs(
    request: Request,
    response: Response,
    book_id: uuid.UUID | None = None,
    owner_id: OwnerId = Depends(_owner),
):
    _private(response)
    kind = ResourceKind.BOOK if book_id is not None else ResourceKind.COSTS
    key = _resource(owner_id, kind, book_id or owner_id.value)
    async with request.app.state.hosted_runtime.serialized(key):
        costs = await request.app.state.tenant_repository.list_costs(owner_id, book_id)
        if costs is None:
            raise HTTPException(404, "unknown book")
        return costs


# ---- AI consent (ADR 0047, migration 0046) ------------------------------------------------------


def _consent_payload(request: Request, answer: consent.Answer) -> dict:
    """What the consent screens are given: the version to ask about, the reader's latest answer
    (or null), and the companies that would receive their reading, named by the server."""
    settings = request.app.state.settings
    return {"required_version": settings.ai_consent_version,
            "current": consent.current_view(answer),
            "processors": consent.processors(settings)}


def _consent_busy() -> HTTPException:
    return HTTPException(503, "the reading service is busy; try again shortly")


@router.get("/consent/ai", responses={200: {"model": AIConsentOut}})
async def get_ai_consent(request: Request, response: Response,
                         owner_id: OwnerId = Depends(_owner)):
    """The reader's answer about sending their reading and questions to the AI companies, and
    what they would be asked. A reader waiting to be erased is refused, as on every reader
    route."""
    _private(response)
    try:
        answer = await run_in_threadpool(consent.answer_of, request.app.state.companion_dsn,
                                         owner_id)
    except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
        raise _consent_busy() from exc
    return _consent_payload(request, answer)


@router.put("/consent/ai", responses={200: {"model": AIConsentOut}, 422: _AI_CONSENT_PUT_422})
async def put_ai_consent(body: AIConsentIn, request: Request, response: Response,
                         owner_id: OwnerId = Depends(_probation_open_writer_owner),
                         session: AuthenticatedSession = Depends(_session)):
    """Give, refuse or withdraw consent for the text and companies of ``version``. A yes is
    recorded only for the version asked about now (a yes to an older text would unlock nothing,
    and the history would show a yes given after that text was replaced); a no or a withdrawal,
    for any version this server has asked about. Anything else is ``422`` with the code
    ``ai_consent_version`` and the current version, so the app fetches the current text and asks
    again. Kept as a new answer in the reader's history, with where it was given; the same answer
    twice is kept once. A "no" stops the reader's waiting and running background work at once
    (``ConsentStore.record``). The answer: the same as ``GET``."""
    _private(response)
    # ADR 0052: a "yes" is never given by a way of signing in still on probation; a "no" may be.
    if body.decision == consent.GRANTED:
        require_settled(session)
    required = request.app.state.settings.ai_consent_version
    if body.version > required or (body.decision == consent.GRANTED and body.version != required):
        raise HTTPException(422, {"code": "ai_consent_version", "version": required})
    store = consent.ConsentStore(request.app.state.companion_dsn, owner_id)
    try:
        answer, _changed = await run_in_threadpool(
            lambda: store.record(decision=body.decision, version=body.version,
                                 client_kind=session.principal.client_kind))
    except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
        raise _consent_busy() from exc
    return _consent_payload(request, answer)
