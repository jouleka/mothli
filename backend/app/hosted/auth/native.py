"""Native sign-in for the iOS and Android apps (ADR 0047).

Mounted only when ``OIDC_NATIVE_CLIENT_ID`` is set; otherwise none of these paths exists.

1. ``POST /api/auth/native/start`` returns a signed, stateless attempt and its nonce. Nothing is
   written: the attempt is ``base64url(payload) "." base64url(HMAC-SHA256(key, payload))``.
   ``"max_age": 0`` marks a step-up: the app asks the provider for ``max_age=0`` and the ID token
   must then carry an ``auth_time`` from within this attempt; only such a session (or one whose
   token carried a recent ``auth_time`` anyway) counts as recently authenticated.
2. The app signs in at the provider with its own public client and that nonce, and posts the ID
   token with the attempt to ``POST /api/auth/native/session``. The ID token is verified by the
   web's own ``OIDCClient`` (one issuer string, one JWKS) against the native client id; the
   nonce is then recorded once, so a replay is refused; the identity ``(issuer, subject)`` is
   resolved as the web resolves it, but never created here.
3. A known identity gets a new opaque session token, stored as a digest in ``sessions`` with
   ``client_kind`` ``ios`` or ``android``. An unknown one gets ``409 identity_unknown`` with a
   15-minute single-use ticket, bound to the platform and install it was issued to, that can do
   one thing: ``POST /api/auth/native/create`` from that same install, which creates the account
   exactly as the web's first sign-in does. Mothli never links by email.

Every refused sign-in is the same ``401 {"detail": {"code": "sign_in_failed"}}`` and one static
log line naming the stage (``_NATIVE_FAILED``, checked by the ADR 0029 gate): never a token, a
nonce, an attempt, a ticket, a subject or an address. The bodies of these unauthenticated routes
are read with a cap before they are parsed (past it, 413); a malformed start is 422.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.hosted.auth.api import (
    _NO_STORE,
    BEARER_PREFIX,
    CREDENTIALS_AMBIGUOUS,
    SESSION_COOKIE,
    _digest_bearer,
    _now,
    authenticated_session,
    method_refusal,
    unauthenticated,
)
from app.hosted.auth.addresses import method_of
from app.hosted.auth.client import PLATFORMS, ClientInfo, parse_client_header
from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.oidc import OIDCError
from app.hosted.auth.repository import IdentityKnownError, InactiveUserError
from app.hosted.auth.shapes import NATIVE_RESPONSES
from app.hosted.auth.tokens import digest_token, new_token

router = APIRouter(prefix="/api/auth/native", tags=["authentication"])
_LOG = logging.getLogger(__name__)

# 30 minutes, the web's figure for time at the sign-in service (ADR 0020).
ATTEMPT_SECONDS = 1800
# A verified identity waits this long for "create a new account".
PENDING_SECONDS = 900
_START_MAX_BYTES = 8 * 1024
_SESSION_MAX_BYTES = 80 * 1024
_CREATE_MAX_BYTES = 8 * 1024
_ATTEMPT_MAX = 1024
_ATTEMPT_CONTEXT = b"mothli native attempt v1\n"
_B64URL = re.compile(r"[A-Za-z0-9_-]+")
_PROVIDER = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
SIGN_IN_FAILED = "sign_in_failed"
IDENTITY_UNKNOWN = "identity_unknown"
# ADR 0050: a valid ID token from a way of signing in this server does not accept (yet).
METHOD_CLOSED = "method_closed"

# One static line per refused native sign-in (ADR 0029: the stage only).
_NATIVE_FAILED = {
    "client": "native sign-in refused: client header",
    "body": "native sign-in refused: request body",
    "attempt": "native sign-in refused: attempt",
    "token": "native sign-in refused: id token",
    "replay": "native sign-in refused: nonce already used",
    "ticket": "native sign-in refused: create ticket",
    "inactive": "native sign-in refused: account inactive",
    "closed": "native sign-in refused: method closed",
}
# Stages anyone can trigger without getting anywhere: logged at debug, not as warnings.
_QUIET = frozenset({"client", "body"})


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    platform: Literal["ios", "android"]
    # "add_identity" (ADR 0051): adding a way to sign in from a signed-in app, with that app's
    # recent bearer session; the attempt is bound to the session and is always a fresh sign-in.
    intent: Literal["sign_in", "add_identity"]
    # 0: a step-up (auth-and-api.md 4.4); the app sends max_age=0 to the provider.
    max_age: Literal[0] | None = None


class SessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt: str = Field(min_length=1, max_length=_ATTEMPT_MAX)
    id_token: str = Field(min_length=1, max_length=64 * 1024)
    device_id: uuid.UUID
    # ADR 0054: the ticket of a weak address waiting for a fresh emailed code; this sign-in,
    # an emailed-code one to that very address, completes it.
    confirm_ticket: str | None = Field(default=None, min_length=43, max_length=43)


# A separate, email-less identity in a namespace no OIDC issuer can use. Only an
# operator can provision it. The client never supplies an account, issuer or plan.
DEMO_READER = IdentityClaims(issuer="urn:mothli:demo", subject="demo|play",
                             display_name="Demo Reader", email=None, email_verified=False)


# Keep password verification off the event loop and bound CPU work per server process.
_DEMO_SLOT = asyncio.Lock()


class DemoIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    passcode: str = Field(pattern=r"^[0-9a-f]{32}$", repr=False)
    device_id: uuid.UUID


class CreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    create_ticket: str = Field(min_length=43, max_length=43)
    device_id: uuid.UUID


def _documented(model: type[BaseModel]) -> dict:
    """The body a route reads itself (capped, then parsed strictly with ``model``), described in
    the OpenAPI document the apps generate their types from (``scripts/export_openapi.py``).
    Documentation only: FastAPI neither reads nor checks it."""
    return {"requestBody": {"required": True, "content": {
        "application/json": {"schema": model.model_json_schema()}}}}


@dataclass(frozen=True, slots=True)
class Attempt:
    nonce: str
    platform: str
    intent: str
    iat: int
    exp: int
    max_age: int | None = None
    # ADR 0051: the session an ``add_identity`` attempt was made for.
    session_id: uuid.UUID | None = None


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64url(value: str) -> bytes | None:
    if not _B64URL.fullmatch(value):
        return None
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        return None


def _mac(key: bytes, encoded_payload: str) -> str:
    return _b64url(hmac.new(key, _ATTEMPT_CONTEXT + encoded_payload.encode("ascii"),
                            hashlib.sha256).digest())


def sign_attempt(key: bytes, *, nonce: str, platform: str, now: datetime,
                 max_age: int | None = None, session_id: uuid.UUID | None = None) -> str:
    """A signed attempt: a sign-in, or (with ``session_id``, ADR 0051) adding a way of signing
    in to that session's account, which is always a fresh sign-in (``max_age`` 0)."""
    iat = int(now.timestamp())
    intent = "sign_in" if session_id is None else "add_identity"
    payload = {"v": 1, "nonce": nonce, "platform": platform, "intent": intent,
               "session_id": None if session_id is None else str(session_id),
               "max_age": 0 if session_id is not None else max_age,
               "iat": iat, "exp": iat + ATTEMPT_SECONDS}
    encoded = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii"))
    return f"{encoded}.{_mac(key, encoded)}"


def verify_attempt(key: bytes, attempt: str, *, platform: str, now: datetime,
                   skew_seconds: int, intent: str = "sign_in") -> Attempt | None:
    """The attempt's claims if this server signed it, it has not expired, it is of ``intent``
    (a sign-in, or adding a way of signing in, which names a session and is fresh) and it was
    made for ``platform``; else None. The MAC is compared in constant time before the payload
    is read."""
    if not isinstance(attempt, str) or len(attempt) > _ATTEMPT_MAX or attempt.count(".") != 1:
        return None
    encoded, mac = attempt.split(".")
    if not encoded or not mac or not _B64URL.fullmatch(encoded) or not _B64URL.fullmatch(mac):
        return None
    if not secrets.compare_digest(mac.encode("ascii"), _mac(key, encoded).encode("ascii")):
        return None
    raw = _unb64url(encoded)
    if raw is None:
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict) or set(payload) != {
            "v", "nonce", "platform", "intent", "session_id", "max_age", "iat", "exp"}:
        return None
    if payload["max_age"] not in (None, 0) or type(payload["max_age"]) is bool:
        return None
    nonce, iat, exp = payload["nonce"], payload["iat"], payload["exp"]
    session_id = None
    if intent == "add_identity":
        try:
            session_id = uuid.UUID(payload["session_id"])
        except (TypeError, ValueError, AttributeError):
            return None
        if str(session_id) != payload["session_id"] or payload["max_age"] != 0:
            return None
    elif intent != "sign_in" or payload["session_id"] is not None:
        return None
    if (payload["v"] != 1 or payload["intent"] != intent
            or payload["platform"] not in PLATFORMS or payload["platform"] != platform
            or not isinstance(nonce, str) or len(nonce) != 43
            or type(iat) is not int or type(exp) is not int
            or exp - iat != ATTEMPT_SECONDS):
        return None
    timestamp = now.timestamp()
    if exp <= timestamp or iat > timestamp + skew_seconds:
        return None
    return Attempt(nonce=nonce, platform=payload["platform"], intent=intent, iat=iat, exp=exp,
                   max_age=payload["max_age"], session_id=session_id)


def _key(request: Request) -> bytes:
    key = request.app.state.settings.native_attempt_key_bytes()
    if key is None:  # refused by the settings already; never sign with nothing
        raise RuntimeError("native sign-in is not configured")
    return key


def _failed(stage: str) -> JSONResponse:
    if stage in _QUIET:
        _LOG.debug(_NATIVE_FAILED[stage])
    else:
        _LOG.warning(_NATIVE_FAILED[stage])
    return JSONResponse({"detail": {"code": SIGN_IN_FAILED}}, status_code=401, headers=_NO_STORE)


def _closed(reason: str) -> JSONResponse:
    """A valid ID token through a way of signing in this server does not accept here (ADR 0050,
    0053), with why: ``not_open``, ``existing_only`` (only for readers who already use it) or
    ``stopped`` (switched off for now). The app picks its words by the reason. Told apart from
    every other refusal, which are one."""
    _LOG.warning(_NATIVE_FAILED["closed"])
    return JSONResponse({"detail": {"code": METHOD_CLOSED, "reason": reason}}, status_code=403,
                        headers=_NO_STORE)


def _too_large() -> JSONResponse:
    return JSONResponse({"detail": "Request body too large"}, status_code=413, headers=_NO_STORE)


def _ambiguous(request: Request) -> JSONResponse | None:
    """One credential per request (ADR 0047, T3), here too: the browser's cookie and an
    Authorization header together are refused before anything is read."""
    if SESSION_COOKIE in request.cookies and request.headers.getlist("authorization"):
        return JSONResponse({"detail": {"code": CREDENTIALS_AMBIGUOUS}}, status_code=401,
                            headers=_NO_STORE)
    return None


async def _capped_body(request: Request, limit: int) -> bytes | None:
    """The body as sent, or None past ``limit`` bytes (read no further than that)."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


def _provider(subject: str) -> str | None:
    """The provider part of an Auth0 user id (``apple|...`` -> ``apple``), if it looks like one."""
    head, separator, _rest = subject.partition("|")
    return head if separator and _PROVIDER.fullmatch(head) else None


async def _adding_refused(request: Request, platform: str) -> JSONResponse | uuid.UUID:
    """The bearer session that may start adding a way of signing in (its id), or the refusal:
    401 without one, ``app_only`` for the browser's cookie, the pending-deletion refusal,
    ``ways_closed`` where this account has no Ways to sign in, ``reauth_required`` when the
    session is not recent. The same codes as ``/api/auth/identities``."""
    from fastapi import HTTPException

    from app.hosted.auth.api import is_recent, pending_deletion_detail
    from app.hosted.auth.identities import ways_refusal
    from app.hosted.tenant.api import probation_refusal

    try:
        current = await authenticated_session(request)
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                            headers=_NO_STORE)
    if current is None:
        return unauthenticated(request)
    if current.via == "bearer" and current.principal.client_kind != platform:
        return JSONResponse({"detail": "Authentication required"}, status_code=401,
                            headers=_NO_STORE)
    if current.via != "bearer":
        return JSONResponse({"detail": {"code": "app_only"}}, status_code=403, headers=_NO_STORE)
    if current.principal.erase_after is not None:
        return JSONResponse({"detail": pending_deletion_detail(current.principal.erase_after)},
                            status_code=403, headers=_NO_STORE)
    if current.principal.probation:
        # ADR 0052: a way of signing in on probation never adds another.
        refusal = probation_refusal(current)
        return JSONResponse({"detail": refusal.detail}, status_code=403, headers=_NO_STORE)
    if request.app.state.settings.link_ceremony != "on":
        # ADR 0057: no adding by hand without the ceremony.
        return JSONResponse({"detail": {"code": "ways_closed"}}, status_code=404,
                            headers=_NO_STORE)
    if (closed := ways_refusal(request, current.principal.owner_id)) is not None:
        return closed
    if not is_recent(request, current.principal):
        return JSONResponse({"detail": {"code": "reauth_required"}}, status_code=403,
                            headers=_NO_STORE)
    return current.principal.session_id


@router.post("/start", openapi_extra=_documented(StartIn))
async def start(request: Request) -> JSONResponse:
    raw = await _capped_body(request, _START_MAX_BYTES)
    if raw is None:
        return _too_large()
    try:
        body = StartIn.model_validate_json(raw)
    except ValidationError:
        return JSONResponse({"detail": "Invalid sign-in request"}, status_code=422,
                            headers=_NO_STORE)
    session_id = None
    if body.intent == "add_identity":
        # ADR 0051: only from the app's own recent bearer session, of the platform named, of an
        # account that may add a way of signing in; refused as the identity routes refuse.
        refused = await _adding_refused(request, body.platform)
        if isinstance(refused, JSONResponse):
            return refused
        session_id = refused
    nonce = new_token()
    attempt = sign_attempt(_key(request), nonce=nonce, platform=body.platform, now=_now(request),
                           max_age=body.max_age, session_id=session_id)
    return JSONResponse({"attempt": attempt, "nonce": nonce, "expires_in": ATTEMPT_SECONDS},
                        headers=_NO_STORE)


@router.post("/demo", openapi_extra=_documented(DemoIn),
             responses={status: NATIVE_RESPONSES[status] for status in (200, 401)})
async def demo(request: Request) -> JSONResponse:
    """Redeem a private demo pass for a normal Android reader session.

    This never creates or links identities, and cannot prove recent authentication
    for account changes. A subscription, if any, is granted separately by the operator.
    """
    expected = request.app.state.settings.android_demo_pass_hash
    client = parse_client_header(request.headers)
    if (not expected or client is None or client.platform != "android"
            or "authorization" in request.headers or SESSION_COOKIE in request.cookies):
        return _failed("client")
    raw = await _capped_body(request, _CREATE_MAX_BYTES)
    if raw is None:
        return _too_large()
    try:
        body = DemoIn.model_validate_json(raw)
    except ValidationError:
        return _failed("body")
    if _DEMO_SLOT.locked():
        return _failed("body")
    verifier = bytes.fromhex(expected)
    async with _DEMO_SLOT:
        derived = await asyncio.to_thread(
            hashlib.pbkdf2_hmac, "sha256", body.passcode.encode("ascii"), verifier[:16], 600_000)
    if not secrets.compare_digest(derived, verifier[16:]):
        return _failed("body")
    now = _now(request)
    identity = await request.app.state.auth_repository.find_identity(DEMO_READER, now=now)
    if identity is None:
        return _failed("inactive")
    owner, identity_id = identity
    return await _issue(request, client=client, owner_id=owner, identity_id=identity_id,
                        device_id=body.device_id, claims=DEMO_READER,
                        authenticated_at=None, now=now)


@router.post("/session", openapi_extra=_documented(SessionIn), responses=NATIVE_RESPONSES)
async def session(request: Request) -> JSONResponse:
    if (refused := _ambiguous(request)) is not None:
        return refused
    client = parse_client_header(request.headers)
    if client is None:
        return _failed("client")
    raw = await _capped_body(request, _SESSION_MAX_BYTES)
    if raw is None:
        return _too_large()
    try:
        body = SessionIn.model_validate_json(raw)
    except ValidationError:
        return _failed("body")
    settings = request.app.state.settings
    now = _now(request)
    attempt = verify_attempt(_key(request), body.attempt, platform=client.platform, now=now,
                             skew_seconds=settings.oidc_clock_skew_seconds)
    if attempt is None:
        return _failed("attempt")
    try:
        claims = await request.app.state.oidc_client.validate_id_token(
            body.id_token,
            audience=settings.oidc_native_client_id,
            nonce=attempt.nonce,
            now=now,
            not_before=attempt.iat,
            fresh=attempt.max_age == 0,
        )
    except OIDCError:
        return _failed("token")
    # Before anything is recorded: a way of signing in this server does not accept here (ADR
    # 0053's order: no method or stopped before any lookup, then the read-only lookup).
    if (reason := await method_refusal(request, claims)) is not None:
        return _closed(reason)
    repository = request.app.state.auth_repository
    if not await repository.record_native_nonce(
        nonce_digest=digest_token(attempt.nonce),
        expires_at=datetime.fromtimestamp(attempt.exp, UTC),
        now=now,
    ):
        return _failed("replay")
    # ADR 0054: a confirm ticket completed by this sign-in's fresh code, a link nobody accepted
    # in time removed, then the decision for an unknown identity when linking applies.
    linked = await _linking(request, body, client, claims, now)
    if linked is not None:
        return linked
    found = await repository.find_identity(claims, now=now)
    if found is None:
        ticket = new_token()
        await repository.create_pending_identity(
            digest=digest_token(ticket), claims=claims, now=now,
            expires_at=now + timedelta(seconds=PENDING_SECONDS),
            platform=client.platform, device_id=body.device_id,
        )
        return JSONResponse(
            {"detail": {"code": IDENTITY_UNKNOWN, "provider": _provider(claims.subject),
                        "create_ticket": ticket}},
            status_code=409, headers=_NO_STORE)
    owner_id, identity_id = found
    # When the person last authenticated at the provider: the token's auth_time, never its iat
    # (a silent sign-in mints a new iat). None is "not recent".
    authenticated_at = (None if claims.authenticated_at is None
                        else datetime.fromtimestamp(claims.authenticated_at, UTC))
    return await _issue(request, client=client, owner_id=owner_id, identity_id=identity_id,
                        device_id=body.device_id, claims=claims,
                        authenticated_at=authenticated_at, now=now)


def _spec(request: Request, client: ClientInfo, device_id: uuid.UUID, claims: IdentityClaims,
          token: str, now: datetime):
    from app.hosted.auth.linking import SessionSpec

    settings = request.app.state.settings
    authorization = request.headers.getlist("authorization")
    return SessionSpec(
        session_digest=digest_token(token), csrf_digest=digest_token(new_token()),
        issuer=claims.issuer, client_kind=client.platform,
        expires_at=now + timedelta(seconds=settings.native_session_absolute_ttl_seconds),
        old_session_digest=_digest_bearer(authorization) if authorization else None,
        device_id=device_id,
        authenticated_at=(None if claims.authenticated_at is None
                          else datetime.fromtimestamp(claims.authenticated_at, UTC)))


async def _linking(request: Request, body, client: ClientInfo, claims: IdentityClaims,
                   now: datetime) -> JSONResponse | None:
    """ADR 0054 in the apps. None: go on exactly as before."""
    from app.hosted.auth.ways import email_hint

    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    token = new_token()
    spec = _spec(request, client, body.device_id, claims, token, now)
    held = claims
    outcome = None
    if body.confirm_ticket is not None:
        ticket = await repository.take_confirm(digest=digest_token(body.confirm_ticket),
                                               issuer=claims.issuer, now=now)
        if ticket is None or ticket["platform"] != client.platform \
                or ticket["device_id"] != body.device_id:
            # Unknown, spent, past its 15 minutes, or another install's (and spent now): told
            # apart from a code to another address, which goes on as an ordinary sign-in. The
            # app starts again.
            return JSONResponse({"detail": {"code": "confirm_expired"}}, status_code=409,
                                headers=_NO_STORE)
        outcome = await repository.complete_confirm(ticket=ticket, proof=claims,
                                                    settings=settings, spec=spec, now=now)
        if outcome.kind in ("mismatch", "known"):
            outcome = None
        else:
            held = ticket["claims"]
    if outcome is None:
        # Whatever the settings say now: a link nobody accepted counts as absent, and one still
        # waiting gets only another session waiting for "Welcome back".
        await repository.remove_expired_links(now=now, issuer=claims.issuer,
                                              subject=claims.subject)
        outcome = await repository.resume_pending(claims, spec=spec, now=now, settings=settings)
        # ``removed``: something changed while the link waited; the sign-in is decided afresh.
        if outcome is not None and outcome.kind == "removed":
            outcome = None
    if outcome is None:
        if settings.auto_link == "off" or await repository.owner_of_identity(
                issuer=claims.issuer, subject=claims.subject):
            return None
        outcome = await repository.decide_link(claims, settings=settings, spec=spec, now=now)
    if outcome.kind in ("create", "link", "linked"):
        return await _issued(request, token=token, expires_at=spec.expires_at,
                             owner_id=outcome.owner_id, claims=held,
                             pending=outcome.kind == "link", identity_id=outcome.identity_id,
                             now=now, pending_until=outcome.extra.get("expires_at"))
    if outcome.kind == "choice":
        ticket = new_token()
        await repository.hold_identity(kind="create", digest=digest_token(ticket), claims=held,
                                       now=now, platform=client.platform,
                                       device_id=body.device_id)
        detail = {"code": IDENTITY_UNKNOWN, "provider": _provider(held.subject),
                  "create_ticket": ticket}
        if outcome.hint:
            detail["hint"] = outcome.hint
        return JSONResponse({"detail": detail}, status_code=409, headers=_NO_STORE)
    if outcome.kind == "confirm":
        ticket = new_token()
        await repository.hold_identity(kind="confirm", digest=digest_token(ticket), claims=held,
                                       now=now, platform=client.platform,
                                       device_id=body.device_id, target_owner=outcome.owner_id)
        return JSONResponse({"detail": {
            "code": "confirm_email", "provider": _provider(held.subject),
            "email_hint": email_hint(held.email), "email": held.email,
            "confirm_ticket": ticket}}, status_code=409, headers=_NO_STORE)
    if outcome.kind == "deleting":
        return JSONResponse({"detail": {
            "code": "account_deleting", "email_hint": outcome.hint,
            "erase_after": outcome.erase_after.astimezone(UTC).isoformat()}},
            status_code=403, headers=_NO_STORE)
    return None


async def _issued(request: Request, *, token: str, expires_at: datetime, owner_id: uuid.UUID,
                  claims: IdentityClaims, pending: bool, identity_id: uuid.UUID,
                  now: datetime, pending_until: datetime | None = None) -> JSONResponse:
    """The answer for a session made by the decision: an ordinary one for a new account, or
    one waiting for "Welcome back" with what that screen shows (``entry`` and ``linked``)."""
    from app.hosted.auth.entry import welcome_back
    from app.hosted.auth.models import Principal

    settings = request.app.state.settings
    payload = {
        "token": BEARER_PREFIX + token,
        "expires_at": (pending_until or now + timedelta(seconds=PENDING_SECONDS) if pending
                       else expires_at).isoformat(),
        "idle_ttl_seconds": settings.native_session_idle_ttl_seconds,
    }
    if not pending:
        profile = await request.app.state.auth_repository.account_profile(owner_id=owner_id)
        display_name, email = profile if profile is not None else (claims.display_name,
                                                                   claims.email)
        payload["user"] = {"id": str(owner_id), "display_name": display_name, "email": email}
    else:
        # Nothing of the account but what "Welcome back" shows (its masked address, when it
        # was started, its counts, its other ways by name, its devices): no name, no address,
        # no id. The app fetches the session once the person has said "Yes, that's mine".
        principal = Principal(owner_id=owner_id, session_id=uuid.uuid4(), display_name="",
                              email=None, csrf_digest=b"", expires_at=expires_at,
                              identity_id=identity_id)
        payload["entry"] = "pending"
        payload["linked"] = await welcome_back(request, principal)
    return JSONResponse(payload, headers=_NO_STORE)


@router.post("/create", openapi_extra=_documented(CreateIn), responses=NATIVE_RESPONSES)
async def create(request: Request) -> JSONResponse:
    if (refused := _ambiguous(request)) is not None:
        return refused
    client = parse_client_header(request.headers)
    if client is None:
        return _failed("client")
    raw = await _capped_body(request, _CREATE_MAX_BYTES)
    if raw is None:
        return _too_large()
    try:
        body = CreateIn.model_validate_json(raw)
    except ValidationError:
        return _failed("body")
    now = _now(request)
    repository = request.app.state.auth_repository
    # Taken once whatever happens next: a ticket presented by another install or platform is
    # spent and refused (the person signs in again for a new one).
    pending = await repository.consume_pending_create(
        digest=digest_token(body.create_ticket), issuer=request.app.state.settings.oidc_issuer,
        now=now)
    if (pending is None or pending.pop("platform") != client.platform
            or pending.pop("device_id") != body.device_id):
        return _failed("ticket")
    claims = IdentityClaims(**pending)
    # A new account only through an open method (ADR 0053): a ticket made while its method was
    # open, presented after it closed or stopped, makes none.
    state = request.app.state.settings.method_state(method_of(claims.subject))
    if state != "open":
        return _closed("stopped" if state == "stopped"
                       else "existing_only" if state == "existing_only" else "not_open")
    try:
        owner_id, identity_id = await repository.create_identity_account(claims, now=now)
    except IdentityKnownError:
        # ADR 0054: a create ticket makes an account or nothing, never enters one: the person
        # signs in again.
        return JSONResponse({"detail": {"code": "identity_known"}}, status_code=409,
                            headers=_NO_STORE)
    # The ID token's auth_time is not kept with the ticket, so this session is not "recent".
    return await _issue(request, client=client, owner_id=owner_id, identity_id=identity_id,
                        device_id=body.device_id, claims=claims, authenticated_at=None, now=now,
                        created=True)


async def _issue(request: Request, *, client: ClientInfo, owner_id: uuid.UUID,
                 identity_id: uuid.UUID, device_id: uuid.UUID, claims: IdentityClaims,
                 authenticated_at: datetime | None, now: datetime,
                 created: bool = False) -> JSONResponse:
    """A new native session. Its CSRF digest is of a token nobody is ever given, so the session
    can never pass a cookie route's CSRF check, whatever carries it. A bearer token of the same
    platform presented with the sign-in is revoked, as the web revokes its old cookie."""
    settings = request.app.state.settings
    token = new_token()
    expires_at = now + timedelta(seconds=settings.native_session_absolute_ttl_seconds)
    authorization = request.headers.getlist("authorization")
    try:
        await request.app.state.auth_repository.create_session(
            owner_id=owner_id,
            session_digest=digest_token(token),
            csrf_digest=digest_token(new_token()),
            issuer=claims.issuer,
            old_session_digest=_digest_bearer(authorization) if authorization else None,
            now=now,
            expires_at=expires_at,
            client_kind=client.platform,
            device_id=device_id,
            identity_id=identity_id,
            authenticated_at=authenticated_at,
            created=created,
        )
    except InactiveUserError:
        return _failed("inactive")
    # The account's name and address, as /api/auth/session shows them: a returning Apple
    # reader's token carries no name, and a later way of signing in may carry another address.
    profile = await request.app.state.auth_repository.account_profile(owner_id=owner_id)
    display_name, email = profile if profile is not None else (claims.display_name, claims.email)
    return JSONResponse(
        {
            "token": BEARER_PREFIX + token,
            "expires_at": expires_at.isoformat(),
            "idle_ttl_seconds": settings.native_session_idle_ttl_seconds,
            "user": {"id": str(owner_id), "display_name": display_name, "email": email},
        },
        headers=_NO_STORE,
    )
