"""Hosted browser authentication endpoints.

Only opaque random values cross the cookie boundary. Authorization attempts, PKCE verifiers,
identity mappings, sessions, expiry, and revocation remain server-side.

Native clients (ADR 0047) present an opaque bearer token instead of the cookie, once native
sign-in is configured. A request carries exactly one credential: a cookie and an Authorization
header together are refused, and a bearer token that does not authenticate never falls back to
the cookie. ``csrf_valid`` is unchanged (cookie and double-submit token only); ``write_allowed``
also accepts a bearer session and is used only where a route's policy says so.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.history_files import HOSTED_MAX_UPLOAD_BYTES
from app.hosted.auth.addresses import METHOD_CONNECTIONS, STEP_UP_STATES, method_of
from app.hosted.auth.client import parse_client_header
from app.hosted.auth.models import Principal
from app.hosted.auth.oidc import OIDCError
from app.hosted.auth.repository import InactiveUserError
from app.hosted.auth.shapes import PendingEntry, SessionAnswer
from app.hosted.auth.tokens import digest_token, new_token, pkce_challenge, safe_return_to

SESSION_COOKIE = "__Host-litlet-session"
CSRF_COOKIE = "__Host-litlet-csrf"
OIDC_COOKIE = "__Host-litlet-oidc"
CSRF_HEADER = "X-CSRF-Token"
# A native session token as the app holds it: this prefix (for secret scanners) and 43 base64url
# characters; only the SHA-256 of the 43 characters is stored, as for the cookie.
BEARER_PREFIX = "mth_"
CREDENTIALS_AMBIGUOUS = "credentials_ambiguous"
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
# Where a return from the sign-in service that cannot become a session lands: the front page, with
# one fixed marker the app turns into a kind line and a sign-in button. A literal, never built from
# the request, so nothing is reflected and nothing can point elsewhere; it never says which step
# failed. The server's log does, in one content-free line (_RETURN_FAILED).
SIGN_IN_AGAIN = "/?signin=again"
_LOG = logging.getLogger(__name__)
# The standard OAuth error codes a provider may send back; anything else is logged as "other".
_PROVIDER_ERRORS = (
    "access_denied", "login_required", "consent_required", "interaction_required",
    "server_error", "temporarily_unavailable",
)
# One static line per failed return (ADR 0029: only reviewed static messages are logged; this
# table is checked by the same gate). No state, code, cookie, email, subject or address.
_RETURN_FAILED = {
    "no state or cookie": "sign-in return failed: no state or cookie",
    "attempt missing or expired": "sign-in return failed: attempt missing or expired",
    "provider said access_denied": "sign-in return failed: provider said error access_denied",
    "provider said login_required": "sign-in return failed: provider said error login_required",
    "provider said consent_required":
        "sign-in return failed: provider said error consent_required",
    "provider said interaction_required":
        "sign-in return failed: provider said error interaction_required",
    "provider said server_error": "sign-in return failed: provider said error server_error",
    "provider said temporarily_unavailable":
        "sign-in return failed: provider said error temporarily_unavailable",
    "provider said other": "sign-in return failed: provider said error other",
    "no code": "sign-in return failed: no code",
    "exchange or validation failed": "sign-in return failed: exchange or validation failed",
    "account inactive": "sign-in return failed: account inactive",
    # ADR 0050: a valid ID token from a way of signing in this server does not accept (yet).
    "method closed": "sign-in return failed: method closed",
    # ADR 0051: a fresh sign-in (or adding a way of signing in) returned to a browser whose
    # session is no longer the one that asked, or proved an identity of another account.
    "session changed": "sign-in return failed: session changed",
    "another account": "sign-in return failed: step-up for another account",
    # Before the sign-in service is reached: the sign-in button's own navigation lands the same.
    "provider unreachable": "sign-in start failed: provider unreachable",
    # ADR 0051: "add a way to sign in" asked for without a session that may.
    "not allowed": "sign-in start refused: adding a way to sign in not allowed",
}
# ADR 0051: where a return that adds a way of signing in lands: the front page with one fixed
# marker the app turns into the Ways to sign in screen (the confirmation, or why not). The
# browser's session is untouched, whatever happens.
WAYS_RETURN = {
    "pending": "/?ways=confirm",
    "already_linked": "/?ways=already",
    "identity_in_use": "/?ways=in-use",
    "identity_limit": "/?ways=limit",
    "closed": "/?ways=closed",
    "reauth": "/?ways=reauth",
    "failed": "/?ways=failed",
}

router = APIRouter(prefix="/api/auth", tags=["authentication"])


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    principal: Principal
    session_digest: bytes
    # How the request authenticated: the browser's cookie, or a native app's bearer token.
    via: Literal["cookie", "bearer"] = "cookie"


def _now(request: Request) -> datetime:
    value = request.app.state.auth_clock()
    if value.tzinfo is None:
        raise RuntimeError("authentication clock must return an aware datetime")
    return value.astimezone(UTC)


def _digest_cookie(value: str | None) -> bytes | None:
    if value is None or len(value) != 43:
        return None
    try:
        return digest_token(value)
    except (UnicodeEncodeError, ValueError):
        return None


def _set_cookie(response: Response, name: str, value: str, *, http_only: bool, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=http_only,
        samesite="lax",
    )


def _clear_cookie(response: Response, name: str, *, http_only: bool) -> None:
    response.delete_cookie(
        name,
        path="/",
        secure=True,
        httponly=http_only,
        samesite="lax",
    )


def _error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status_code, headers=_NO_STORE)


def unauthenticated(request: Request) -> JSONResponse:
    """``401``: no session; for a session ended for a reason its holder is told (ADR 0055),
    ``{"code": "session_ended", "reason": ..., "message": "Authentication required"}``."""
    detail = session_ended_detail(request)
    return _error(401, "Authentication required") if detail is None else JSONResponse(
        {"detail": detail}, status_code=401, headers=_NO_STORE)


async def method_refusal(request: Request, claims) -> str | None:
    """Why a verified identity may not sign in through its way of signing in (ADR 0050, 0051,
    0053), or None when it may. In this order, at every entry point:

    1. a connection that is no method at all (``auth0|`` and any other): ``not_open``, before
       any lookup;
    2. a stopped method: ``stopped``, before any lookup;
    3. an open method: None (an unknown identity goes on as before);
    4. otherwise the read-only lookup decides, never the web's account-making resolve: a known
       identity of a method closed to new readers, or of a preview method for a preview account,
       may sign in; anything else is refused with the method's reason (``existing_only`` or
       ``not_open``).

    The reason belongs to the method, not the person; whether the identity is known shows only
    to whoever holds its valid ID token."""
    settings = request.app.state.settings
    method = method_of(claims.subject)
    state = settings.method_state(method)
    if method is None or state in ("stopped", "open"):
        return None if state == "open" else ("stopped" if state == "stopped" else "not_open")
    # ADR 0054: a link still waiting for "Welcome back" is no existing way: closed means no new
    # links, so it is not completed (nor resumed) through a way that is no longer open.
    owner = await request.app.state.auth_repository.owner_of_identity(
        issuer=claims.issuer, subject=claims.subject, settled_only=True)
    if owner is not None and settings.method_state(method, owner) in STEP_UP_STATES[1:]:
        return None
    return "existing_only" if state == "existing_only" else "not_open"


def step_up_methods(settings, owner_id) -> frozenset[str]:
    """ADR 0053: the methods a step-up of this account is accepted through now: open, closed to
    new readers, or preview for a preview account (never stopped, never not open)."""
    return frozenset(method for method in METHOD_CONNECTIONS
                     if settings.method_state(method, owner_id) in STEP_UP_STATES)


# ADR 0053: where a sign-in refused for its way of signing in lands: the front page with one
# fixed marker per reason, which the app turns into the wording for it.
METHOD_REFUSED = {
    "not_open": "/?signin=not-open",
    "existing_only": "/?signin=existing-only",
    "stopped": "/?signin=stopped",
}


def _method_refused(reason: str, method: str | None = None) -> RedirectResponse:
    """The landing for ``reason``; a stopped one also names the way (``&way=apple``), so the
    screen can say which is switched off."""
    _LOG.warning(_RETURN_FAILED["method closed"])
    target = METHOD_REFUSED[reason]
    if reason == "stopped" and method in METHOD_CONNECTIONS:
        target += f"&way={method}"
    response = RedirectResponse(target, status_code=303, headers=_NO_STORE)
    _clear_cookie(response, OIDC_COOKIE, http_only=True)
    return response


def is_recent(request: Request, principal: Principal) -> bool:
    """Whether the session authenticated at the provider within RECENT_AUTH_SECONDS (ADR 0047);
    a session that does not know when (None) is never recent."""
    at = principal.authenticated_at
    window = timedelta(seconds=request.app.state.settings.recent_auth_seconds)
    return at is not None and _now(request) - at <= window


async def _browser_session(request: Request) -> AuthenticatedSession | None:
    """The browser's own session, for a top-level navigation: None when there is none, or the
    request also carries a bearer token (never both)."""
    try:
        current = await authenticated_session(request)
    except HTTPException:
        return None
    return current if current is not None and current.via == "cookie" else None


def _ways_return(outcome: str, stage: str | None = None) -> RedirectResponse:
    if stage is not None:
        _LOG.warning(_RETURN_FAILED[stage])
    response = RedirectResponse(WAYS_RETURN[outcome], status_code=303, headers=_NO_STORE)
    _clear_cookie(response, OIDC_COOKIE, http_only=True)
    return response


def _sign_in_again(stage: str) -> RedirectResponse:
    """A return that cannot become a session: one log line naming the stage, then the front page
    with the fixed marker, the one-time sign-in cookie cleared and no session made."""
    _LOG.warning(_RETURN_FAILED[stage])
    response = RedirectResponse(SIGN_IN_AGAIN, status_code=303, headers=_NO_STORE)
    _clear_cookie(response, OIDC_COOKIE, http_only=True)
    return response


@router.get("/login")
async def login(request: Request, return_to: str | None = None,
                method: Literal["google", "apple", "email"] | None = None,
                intent: Literal["sign_in", "reauth", "add_identity"] = "sign_in",
                confirm: bool = False):
    """Start a web sign-in. ``method`` (ADR 0050), from Mothli's own sign-in buttons, sends the
    reader straight to that way of signing in, if this server accepts it (open, closed to new
    readers, or a preview method, which the return then allows for their own identities only;
    ADR 0053); without it, to Google, so the provider's own page never lists a way that is
    enabled there but not open here.

    ``intent`` (ADR 0051), from a signed-in browser only: ``reauth`` is a fresh sign-in
    (``max_age=0``) with a way already of this account, so the session becomes recent;
    ``add_identity`` proves a further way of signing in (``method``, open to this account) for
    the reader to confirm, from a recent session of an account that is not waiting to be erased.
    Both are bound to the session that asked."""
    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    oidc = request.app.state.oidc_client
    session_id = None
    if intent == "sign_in":
        if method is not None and settings.method_state(method) not in ("open", "existing_only") \
                and method not in settings.sign_in_preview_method_values():
            return _method_refused("stopped" if settings.method_state(method) == "stopped"
                                   else "not_open", method)
    else:
        current = await _browser_session(request)
        if current is None:
            return _sign_in_again("session changed")
        owner_id = current.principal.owner_id
        # Adding takes a way open to this account for new ways; a step-up, any way its own
        # identities may still sign in with (ADR 0053: closed to new readers included).
        usable = (method in settings.sign_in_methods_for(owner_id) if intent == "add_identity"
                  else settings.method_state(method, owner_id) in ("open", "existing_only",
                                                                    "preview"))
        if method is not None and not usable:
            if intent == "add_identity":
                return _ways_return("closed")
            state = settings.method_state(method, owner_id)
            return _method_refused("stopped" if state == "stopped" else "not_open", method)
        if intent == "add_identity" and settings.link_ceremony != "on":
            # ADR 0057: no adding by hand without the ceremony.
            return JSONResponse({"detail": {"code": "ways_closed"}}, status_code=404,
                                headers=_NO_STORE)
        if intent == "add_identity":
            # ADR 0052: a way of signing in on probation never adds another.
            if method is None or current.principal.erase_after is not None \
                    or current.principal.probation or not settings.ways_open_for(owner_id):
                return _ways_return("failed", "not allowed")
            if not is_recent(request, current.principal):
                return _ways_return("reauth")
        session_id = current.principal.session_id
    # ADR 0054: confirming a weak address by a fresh emailed code, to the address this
    # browser's confirm ticket holds.
    login_hint = None
    if confirm and intent == "sign_in":
        held = _digest_cookie(request.cookies.get("__Host-litlet-confirm"))
        login_hint = None if held is None else await repository.peek_confirm(
            digest=held, issuer=settings.oidc_issuer, now=_now(request))
        if login_hint is None or settings.method_state("email") != "open":
            return _sign_in_again("attempt missing or expired")
        method = "email"
    # ADR 0053: without a method, Google's connection, never the provider's own list.
    connection = METHOD_CONNECTIONS[method or "google"]
    now = _now(request)
    state = new_token()
    browser = new_token()
    verifier = new_token()
    nonce = new_token()
    try:
        authorization_url = await oidc.authorization_url(
            state=state,
            nonce=nonce,
            code_challenge=pkce_challenge(verifier),
            connection=connection,
            **({} if intent == "sign_in" else {"max_age": 0}),
            **({} if login_hint is None else {"login_hint": login_hint}),
        )
        await repository.create_login_attempt(
            state_digest=digest_token(state),
            browser_digest=digest_token(browser),
            issuer=settings.oidc_issuer,
            code_verifier=verifier,
            nonce=nonce,
            return_to=safe_return_to(return_to),
            now=now,
            expires_at=now + timedelta(seconds=settings.oidc_attempt_ttl_seconds),
            **({} if intent == "sign_in" else {"intent": intent, "session_id": session_id}),
        )
    except OIDCError:
        # A top-level navigation (the sign-in button): the front page's kind line, not JSON.
        return _sign_in_again("provider unreachable")

    response = RedirectResponse(authorization_url, status_code=302, headers=_NO_STORE)
    _set_cookie(
        response,
        OIDC_COOKIE,
        browser,
        http_only=True,
        max_age=settings.oidc_attempt_ttl_seconds,
    )
    return response


@router.get("/callback")
async def callback(
    request: Request,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
):
    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    oidc = request.app.state.oidc_client
    state_digest = _digest_cookie(state)
    browser_digest = _digest_cookie(request.cookies.get(OIDC_COOKIE))
    # Always a browser's top-level navigation back from the sign-in service: a failure lands on
    # the front page, which says so kindly (SIGN_IN_AGAIN), never on a page of JSON.
    if state_digest is None or browser_digest is None:
        return _sign_in_again("no state or cookie")
    now = _now(request)
    attempt = await repository.consume_login_attempt(
        state_digest=state_digest,
        browser_digest=browser_digest,
        issuer=settings.oidc_issuer,
        now=now,
    )
    if attempt is None:
        return _sign_in_again("attempt missing or expired")
    # Adding a way of signing in never signs anyone in or out: its failures land on the Ways to
    # sign in screen, with the browser's session as it was.
    adding = attempt.intent == "add_identity"
    failed = (lambda stage: _ways_return("failed", stage)) if adding else _sign_in_again
    if error is not None:
        known = error if error in _PROVIDER_ERRORS else "other"
        return failed(f"provider said {known}")
    if code is None:
        return failed("no code")
    # A fresh sign-in must have authenticated the person during this attempt (auth_time).
    fresh_since = None
    if attempt.intent != "sign_in":
        if attempt.created_at is None or attempt.session_id is None:
            return failed("attempt missing or expired")
        fresh_since = attempt.created_at.timestamp()

    try:
        claims = await oidc.exchange_and_validate(
            code=code,
            code_verifier=attempt.code_verifier,
            nonce=attempt.nonce,
            now=now,
            **({} if fresh_since is None else {"fresh_since": fresh_since}),
        )
        if adding:
            return await _add_identity_return(request, attempt, claims, now)
        # A way of signing in this server does not accept here (ADR 0053's order).
        if (reason := await method_refusal(request, claims)) is not None:
            return _method_refused(reason, method_of(claims.subject))
        if attempt.intent == "reauth":
            # A step-up proves a way of signing in already of this session's account.
            current = await _browser_session(request)
            if current is None or current.principal.session_id != attempt.session_id:
                return _sign_in_again("session changed")
            owner = await repository.owner_of_identity(issuer=claims.issuer,
                                                       subject=claims.subject)
            if owner != current.principal.owner_id:
                return _sign_in_again("another account")
        if attempt.intent == "sign_in":
            # ADR 0054: confirming by code, links nobody accepted, and the decision for an
            # unknown identity, when linking applies; otherwise on exactly as before.
            from app.hosted.auth.entry import web_sign_in

            answered = await web_sign_in(request, claims, return_to=attempt.return_to, now=now)
            if answered is not None:
                return answered
        owner_id, identity_id = await repository.resolve_identity(claims, now=now)
        session_token = new_token()
        csrf_token = new_token()
        old_session_digest = _digest_cookie(request.cookies.get(SESSION_COOKIE))
        await repository.create_session(
            owner_id=owner_id,
            session_digest=digest_token(session_token),
            csrf_digest=digest_token(csrf_token),
            issuer=claims.issuer,
            old_session_digest=old_session_digest,
            now=now,
            expires_at=now + timedelta(seconds=settings.session_absolute_ttl_seconds),
            # The identity this session was made through, as the apps' sessions carry it, and
            # when the person last authenticated at the provider: the token's auth_time, never
            # its iat (ADR 0051: a session from a fresh sign-in is recent).
            identity_id=identity_id,
            authenticated_at=(None if claims.authenticated_at is None
                              else datetime.fromtimestamp(claims.authenticated_at, UTC)),
        )
    except OIDCError:
        return failed("exchange or validation failed")
    except InactiveUserError:
        return _sign_in_again("account inactive")

    response = RedirectResponse(attempt.return_to, status_code=303, headers=_NO_STORE)
    _clear_cookie(response, OIDC_COOKIE, http_only=True)
    if "__Host-litlet-confirm" in request.cookies:
        # A confirm ticket this sign-in did not complete is spent (ADR 0054).
        _clear_cookie(response, "__Host-litlet-confirm", http_only=True)
    _set_cookie(
        response,
        SESSION_COOKIE,
        session_token,
        http_only=True,
        max_age=settings.session_absolute_ttl_seconds,
    )
    _set_cookie(
        response,
        CSRF_COOKIE,
        csrf_token,
        http_only=False,
        max_age=settings.session_absolute_ttl_seconds,
    )
    return response


async def _add_identity_return(request: Request, attempt, claims, now: datetime):
    """The return of "add a way to sign in" (ADR 0051): the identity just proved is held for
    the reader to confirm, when the browser's session is still the recent one that asked, its
    account may add this way, and the identity is no account's yet."""
    if request.app.state.settings.link_ceremony != "on":
        # ADR 0057: an attempt started before the ceremony was switched off adds nothing.
        return _ways_return("closed", "ways closed")
    current = await _browser_session(request)
    if current is None or current.principal.session_id != attempt.session_id \
            or current.principal.erase_after is not None or current.principal.probation:
        return _ways_return("failed", "session changed")
    if not is_recent(request, current.principal):
        return _ways_return("reauth")
    owner_id = current.principal.owner_id
    if method_of(claims.subject) not in request.app.state.settings.sign_in_methods_for(owner_id):
        return _ways_return("closed", "method closed")
    outcome = await request.app.state.auth_repository.prepare_link(
        owner_id=owner_id, session_id=current.principal.session_id, claims=claims,
        digest=digest_token(new_token()), now=now)
    return _ways_return(outcome if outcome in WAYS_RETURN else "failed")


def _digest_bearer(values: list[str]) -> bytes | None:
    """Exactly one ``Authorization: Bearer mth_<43 characters>``, digested; else None."""
    if len(values) != 1:
        return None
    scheme, _, token = values[0].partition(" ")
    if scheme != "Bearer" or not token.startswith(BEARER_PREFIX):
        return None
    return _digest_cookie(token.removeprefix(BEARER_PREFIX))


# ADR 0054: the only routes a session waiting for "Welcome back" may use (method, route).
ENTRY_PENDING_ROUTES = frozenset({
    ("GET", "/api/auth/session"),
    ("POST", "/api/auth/entry/accept"),
    ("POST", "/api/auth/identities/{identity_id}/not-mine"),
    ("POST", "/api/auth/logout"),
})


async def authenticated_session(request: Request) -> AuthenticatedSession | None:
    """The request's session, if any. A session made by an automatic link and still waiting for
    "Welcome back" is refused here, before any route sees it, with ``403 entry_pending``,
    except on the four routes of ``ENTRY_PENDING_ROUTES`` (ADR 0054): so every route, those
    that check the session in their own code included, is shut to it."""
    found = await _authenticated_session(request)
    if found is not None and found.principal.entry_pending:
        route = request.scope.get("route")
        if (request.method, getattr(route, "path", None)) not in ENTRY_PENDING_ROUTES:
            raise HTTPException(403, {"code": "entry_pending"}, headers=_NO_STORE)
    return found


async def _authenticated_session(request: Request) -> AuthenticatedSession | None:
    settings = request.app.state.settings
    cookie = request.cookies.get(SESSION_COOKIE)
    # Until native sign-in is configured no bearer token can exist, and the header is ignored
    # exactly as it always was.
    if settings.native_sign_in():
        authorization = request.headers.getlist("authorization")
        if authorization:
            if cookie is not None:
                # Never both (ADR 0047, T3): which one was meant cannot be known.
                raise HTTPException(401, {"code": CREDENTIALS_AMBIGUOUS}, headers=_NO_STORE)
            return await _bearer_session(request, authorization)
    digest = _digest_cookie(cookie)
    if digest is None:
        return None
    idle_ttl = timedelta(seconds=settings.session_idle_ttl_seconds)
    principal = await request.app.state.auth_repository.authenticate_session(
        session_digest=digest,
        now=_now(request),
        idle_ttl=idle_ttl,
    )
    # The repository finds web sessions only (its default); checked again here.
    if principal is None or principal.client_kind != "web":
        if principal is None:
            await _note_ended(request, digest, idle_ttl, WEB_KINDS)
        return None
    return AuthenticatedSession(principal=principal, session_digest=digest)


WEB_KINDS = ("web",)
ENDED_REASON = "session_ended_reason"


async def _note_ended(request: Request, digest: bytes, idle_ttl: timedelta,
                      client_kinds: tuple[str, ...]) -> None:
    """ADR 0055: why the presented session no longer signs in, kept on the request for its
    ``401`` (``session_ended``, with ``reason``). Only the holder of the session's own token
    gets here with its digest, so the reason says nothing to anyone else; expiry, signing out
    and a token never issued all leave none."""
    reason = await request.app.state.auth_repository.session_ended_reason(
        session_digest=digest, now=_now(request), idle_ttl=idle_ttl, client_kinds=client_kinds)
    if reason is not None:
        setattr(request.state, ENDED_REASON, reason)


def session_ended_detail(request: Request) -> dict | None:
    """The ``401`` detail for a session ended for a reason its holder is told, else None."""
    reason = getattr(request.state, ENDED_REASON, None)
    if reason is None:
        return None
    return {"code": "session_ended", "reason": reason, "message": "Authentication required"}


async def _bearer_session(request: Request, authorization: list[str]) -> AuthenticatedSession | None:
    """A native app's session: a well-formed bearer token and a well-formed client header, and a
    session of that header's platform only. Anything less is no session (never the cookie)."""
    client = parse_client_header(request.headers)
    digest = _digest_bearer(authorization)
    if client is None or digest is None:
        return None
    settings = request.app.state.settings
    idle_ttl = timedelta(seconds=settings.native_session_idle_ttl_seconds)
    principal = await request.app.state.auth_repository.authenticate_session(
        session_digest=digest,
        now=_now(request),
        idle_ttl=idle_ttl,
        client_kinds=(client.platform,),
    )
    if principal is None or principal.client_kind != client.platform:
        if principal is None:
            await _note_ended(request, digest, idle_ttl, (client.platform,))
        return None
    return AuthenticatedSession(principal=principal, session_digest=digest, via="bearer")


def csrf_valid(request: Request, authenticated: AuthenticatedSession) -> bool:
    """Validate the session-bound double-submit token for any hosted unsafe request."""
    header = request.headers.get(CSRF_HEADER)
    cookie = request.cookies.get(CSRF_COOKIE)
    header_digest = _digest_cookie(header)
    return bool(
        header is not None
        and cookie is not None
        and len(header) == 43
        and len(cookie) == 43
        and secrets.compare_digest(header, cookie)
        and header_digest is not None
        and secrets.compare_digest(header_digest, authenticated.principal.csrf_digest)
    )


def write_allowed(request: Request, authenticated: AuthenticatedSession) -> bool:
    """A write by a session: a native app's bearer token (which a browser cannot send across
    origins, and Mothli allows no CORS), or the browser's cookie with its CSRF token, exactly as
    ``csrf_valid``. Used only by the routes whose policy accepts both (ADR 0047)."""
    return authenticated.via == "bearer" or csrf_valid(request, authenticated)


PENDING_DELETION = "account_pending_deletion"


def pending_deletion_detail(erase_after: datetime) -> dict[str, str]:
    """What every reader route answers while the account waits to be erased: a code the app
    tells apart from any other refusal, and the moment, so it can name the day."""
    return {"code": PENDING_DELETION, "erase_after": erase_after.astimezone(UTC).isoformat()}


def _mothli(request: Request, owner) -> dict | None:
    """Where the reader stands with Mothli (ADR 0045 step 5, ``gate.standing``): ``state``,
    ``why``, or None where this server has no chat or the plan cannot be read
    just now (the gate still answers every Mothli route itself). While the free taste is on
    (ADR 0066) a new reader's also holds ``taste``: its book and last chapter, None until chosen."""
    if not request.app.state.settings.companion_chat():
        return None
    from app.hosted.companion import CompanionDatabaseBusy, gate
    from app.hosted.tenant.models import OwnerId

    try:
        dsn = request.app.state.companion_dsn
        standing = gate.standing(dsn, OwnerId(owner))
        if standing["state"] == "new" and request.app.state.settings.hosted_free_taste:
            standing["taste"] = gate.taste(dsn, OwnerId(owner))
        return standing
    except (CompanionDatabaseBusy, psycopg.Error):
        return None


def _ai_consent(request: Request, owner) -> dict | None:
    """The reader's answer about AI consent and the version asked for now (ADR 0047), read with
    the tenant role as ``_mothli`` reads the plan (the sign-in role reads no tenant table); None
    where it cannot be read just now (every Mothli route still checks it itself)."""
    from app.hosted import consent
    from app.hosted.companion import CompanionDatabaseBusy
    from app.hosted.tenant.models import OwnerId

    try:
        answer = consent.answer_of(request.app.state.companion_dsn, OwnerId(owner))
    except (CompanionDatabaseBusy, psycopg.Error):
        return None
    return consent.session_view(answer, request.app.state.settings.ai_consent_version)


ENDED_REASONS = Literal["signed_out_everywhere", "identity_removed", "link_revoked",
                        "signed_out_remotely", "method_stopped"]


class SessionEndedDetail(BaseModel):
    """ADR 0055: why the presented session no longer signs in, told to its holder only."""

    code: Literal["session_ended"]
    reason: ENDED_REASONS
    message: str


class Unauthenticated(BaseModel):
    """``401``: "Authentication required", or, for a session ended for a reason its holder is
    told, that reason (any route that needs a session answers the same)."""

    detail: SessionEndedDetail | str


@router.get("/session", responses={200: {"model": PendingEntry | SessionAnswer},
                                   401: {"model": Unauthenticated}})
async def session(request: Request):
    authenticated = await authenticated_session(request)
    if authenticated is None:
        return unauthenticated(request)
    principal = authenticated.principal
    settings = request.app.state.settings
    if principal.entry_pending:
        # ADR 0054: "Welcome back", and nothing of the account beyond it.
        from app.hosted.auth.entry import welcome_back

        return JSONResponse({"entry": "pending",
                             "expires_at": principal.expires_at.isoformat(),
                             "linked": await welcome_back(request, principal)},
                            headers=_NO_STORE)
    # ADR 0054: links into this account that nobody accepted in time go now, whatever AUTO_LINK
    # says now (with none, this only looks).
    await request.app.state.auth_repository.remove_expired_links(
        now=_now(request), owner_id=principal.owner_id)
    payload = {
        "user": {
            "id": str(principal.owner_id),
            "display_name": principal.display_name,
            "email": principal.email,
        },
        "expires_at": principal.expires_at.isoformat(),
        # Whether this server has Mothli's chat: the app shows no way into one where it has not.
        "chat": request.app.state.settings.companion_chat(),
        # ADR 0059: whether the reader may bring in a history from other reading apps (absent,
        # as from older servers, means not), and the largest file the app should send.
        "history_import": request.app.state.settings.history_import(),
        "history_max_upload_bytes": HOSTED_MAX_UPLOAD_BYTES,
        # Where the reader stands with Mothli; the plan's kind and dates are /api/billing/plan's.
        "mothli": await run_in_threadpool(_mothli, request, principal.owner_id),
        # ADR 0047: the reader's answer about sending their reading to the AI companies, against
        # the version asked for now; the app asks when granted_version is below required_version.
        "ai_consent": await run_in_threadpool(_ai_consent, request, principal.owner_id),
        # Which client this session was issued to, and when its sign-in last authenticated at
        # the provider (null: not known, never "recent").
        "client_kind": principal.client_kind,
        "authenticated_at": (None if principal.authenticated_at is None
                             else principal.authenticated_at.astimezone(UTC).isoformat()),
    }
    if principal.erase_after is not None:
        payload["erase_after"] = principal.erase_after.astimezone(UTC).isoformat()
    # ADR 0052: null for a settled session; for one made through a way joined automatically and
    # on probation, its method and until when (null: until the reader answers from an older
    # way). The app greys out what is shut.
    until = principal.probation_until
    payload["probation"] = None if not principal.probation else {
        "method": principal.probation_method,
        "until": None if until is None else until.astimezone(UTC).isoformat()}
    # ADR 0054: entered (a session waiting for "Welcome back" is answered above).
    payload["entry"] = None
    # ADR 0053: the account's own ways a step-up may use (deleting offers only these), and, for
    # a preview account only, the preview methods its devices show on the sign-in screen.
    payload["methods"] = await request.app.state.auth_repository.account_methods(
        owner_id=principal.owner_id, methods=step_up_methods(settings, principal.owner_id))
    if previews := settings.preview_methods_for(principal.owner_id):
        payload["preview_methods"] = list(previews)
    # ADR 0051: for an account with Ways to sign in only (none with the defaults), the ways open
    # to it, its unacknowledged notices and its setting for connecting new ways automatically.
    from app.hosted.auth.identities import session_extras

    payload.update(await session_extras(request, principal))
    return JSONResponse(payload, headers=_NO_STORE)


@router.post("/logout")
async def logout(request: Request):
    authenticated = await authenticated_session(request)
    if authenticated is None:
        return unauthenticated(request)
    if not write_allowed(request, authenticated):
        return _error(403, "CSRF validation failed")
    if authenticated.via == "bearer":
        await request.app.state.auth_repository.revoke_session(
            session_digest=authenticated.session_digest,
            now=_now(request),
            client_kinds=(authenticated.principal.client_kind,),
        )
        return Response(status_code=204, headers=_NO_STORE)
    await request.app.state.auth_repository.revoke_session(
        session_digest=authenticated.session_digest,
        now=_now(request),
    )
    response = Response(status_code=204, headers=_NO_STORE)
    _clear_cookie(response, SESSION_COOKIE, http_only=True)
    _clear_cookie(response, CSRF_COOKIE, http_only=False)
    return response
