"""Hosted mode: the reader's ways of signing in, sessions and notices (ADR 0051).

Every route here takes the reader's session through the credential dependencies of
``tenant/api.py`` (so a reader waiting to be erased is refused, every write needs the cookie's
CSRF token or a bearer token, and each call counts against the reader's request limit), and
exists for an account only while its "Ways to sign in" does (``Settings.ways_open_for``: a way
besides Google is open to it, or connecting new ways automatically applies to it); otherwise
``404 {"code": "ways_closed"}``. With the defaults that is every account, so nothing here is
reachable.

Adding a way of signing in is two steps, each bound to the session that started it:

1. Prove it with a fresh sign-in. The web: ``GET /api/auth/login?intent=add_identity&method=…``
   from a recent session, returning to ``/?ways=confirm`` (``api.py``). The apps:
   ``POST /api/auth/native/start {"intent": "add_identity"}`` with a recent bearer session, the
   provider with that nonce and ``max_age=0``, then ``POST /api/auth/identities/verify``.
   Either holds the identity for 15 minutes (a ``link`` pending row).
2. Confirm, after the reader has read what it means: ``POST /api/auth/identities/confirm`` from
   the same session, still recent. ``POST /api/auth/identities/cancel`` drops it.

Where later steps hook in: probation (``POST /api/auth/identities/{id}/confirm`` and
``…/not-mine``, the open dependency) adds routes beside these and fields to the notices; linking
by address reads ``ways.auto_link_view(...)["effective"]`` and takes ``ways.lock_address`` then
``ways.lock_owner`` (the order every insert here takes).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from app.hosted.auth.addresses import method_of
from app.hosted.auth.api import (
    _NO_STORE,
    CSRF_COOKIE,
    SESSION_COOKIE,
    AuthenticatedSession,
    _clear_cookie,
    _now,
    _set_cookie,
    is_recent,
)
from app.hosted.auth.oidc import OIDCError
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.auth.ways import (
    LINK_ADDED,
    LINK_ALREADY,
    LINK_PENDING,
    auto_link_view,
)
from app.hosted.tenant.api import (
    REAUTH_REQUIRED,
    _owner,
    _probation_open_writer_owner,
    _recent_bearer_owner,
    _recent_writer_owner,
    _session,
    _writer_owner,
)
from app.hosted.tenant.models import OwnerId

router = APIRouter(prefix="/api/auth", tags=["hosted-library"])
_LOG = logging.getLogger(__name__)

WAYS_CLOSED = "ways_closed"
DEVICE_LABELS = {"ios": "iPhone", "android": "Android", "web": "Web"}
# One static line per refused verification (ADR 0029: the stage only).
_VERIFY_FAILED = {
    "attempt": "adding a way to sign in refused: attempt",
    "token": "adding a way to sign in refused: id token",
    "replay": "adding a way to sign in refused: nonce already used",
}
# What preparing or confirming an addition came to, when it is a refusal.
_REFUSALS = {
    "identity_in_use": 409,
    "identity_limit": 409,
    "account_inactive": 403,
    "link_expired": 404,
    "method_closed": 403,
}


def _json(payload, status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_NO_STORE)


def _code(status_code: int, code: str) -> JSONResponse:
    return _json({"detail": {"code": code}}, status_code)


def _at(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def ways_refusal(request: Request, owner_id) -> JSONResponse | None:
    """``404 ways_closed`` where this account has no Ways to sign in; else None."""
    if request.app.state.settings.ways_open_for(owner_id):
        return None
    return _code(404, WAYS_CLOSED)


def by_hand_refusal(request: Request, owner_id) -> JSONResponse | None:
    """ADR 0057: adding and removing ways by hand, and the per-account setting, exist only with
    the ceremony (``LINK_CEREMONY=on``; then as ``ways_refusal`` says). Without it they are
    ``404 ways_closed`` for every account: a way settled at once by the address must never be
    able to add its own and remove the owner's."""
    if request.app.state.settings.link_ceremony != "on":
        return _code(404, WAYS_CLOSED)
    return ways_refusal(request, owner_id)


def sessions_refusal(request: Request, owner_id) -> JSONResponse | None:
    """ADR 0057: where the reader is signed in, signing out there or everywhere, and the notices
    of it are every hosted account's without the ceremony (``LINK_CEREMONY=off``); with it they
    belong to Ways to sign in, as before (``ways_refusal``)."""
    if request.app.state.settings.link_ceremony != "on":
        return None
    return ways_refusal(request, owner_id)


def _repository(request: Request):
    return request.app.state.auth_repository


def _identity_view(identity: dict, current: uuid.UUID | None, ceremony: bool = True) -> dict:
    return {
        "id": str(identity["id"]),
        "provider": identity["provider"],
        "email_hint": identity["email_hint"],
        "linked_at": _at(identity["linked_at"]),
        "last_login_at": _at(identity["last_login_at"]),
        "linked_via": identity["linked_via"],
        "current": identity["id"] == current,
        # ADR 0052: joined after the account was made and not confirmed yet: "Yes, this was me"
        # or "No, remove it" from an older way; meanwhile no older way can be removed.
        "new": identity["linked_via"] != "created" and identity["confirmed_at"] is None
        and ceremony,
    }


def _pending_view(pending: dict) -> dict:
    return {
        "status": LINK_PENDING,
        "account": pending["account"],
        "new_identity": pending["new_identity"],
        "expires_at": _at(pending["expires_at"]),
    }


def notice_view(notice: dict) -> dict:
    return {
        "id": str(notice["id"]),
        "kind": notice["kind"],
        "provider": notice["provider"],
        "client_kind": notice["client_kind"],
        "automatic": notice["automatic"],
        "at": _at(notice["created_at"]),
        # ADR 0052: the way of signing in it is about, and whether it asks "Yes, this was me" /
        # "No, remove it" (a way still new) rather than being acknowledged.
        "identity_id": None if notice["identity_id"] is None else str(notice["identity_id"]),
        "answer": notice["answer"],
        # ADR 0054: why a way was removed, and the masked address it was used with.
        "reason": notice.get("reason"),
        "email_hint": notice.get("email_hint"),
    }


async def session_extras(request: Request, principal) -> dict:
    """What ``/api/auth/session`` adds for an account with Ways to sign in (ADR 0051), and
    nothing for any other: the ways of signing in open to it, its unacknowledged notices (not
    those this session made, nor those about the way it signed in with, and none for a session
    on probation: they are for the reader's other devices, ADR 0052), and its setting for
    connecting new ways automatically."""
    owner_id = principal.owner_id
    settings = request.app.state.settings
    # ADR 0057: without the ceremony every hosted account has them (the apps show "Where you're
    # signed in" when ``sign_in_methods`` is present).
    if settings.link_ceremony == "on" and not settings.ways_open_for(owner_id):
        return {}
    repository = _repository(request)
    state, answered_at = await repository.auto_link(owner_id=owner_id)
    return {
        "sign_in_methods": list(settings.sign_in_methods_for(owner_id)),
        "notices": [] if principal.probation else [
            notice_view(notice) for notice in await repository.notices(
                owner_id=owner_id, session_id=principal.session_id,
                identity_id=principal.identity_id)],
        "auto_link": auto_link_view(settings, owner_id, state, answered_at),
    }


def _signed_out(response: Response, session: AuthenticatedSession) -> None:
    """The browser's own session ended: its cookies go too."""
    if session.via == "cookie":
        _clear_cookie(response, SESSION_COOKIE, http_only=True)
        _clear_cookie(response, CSRF_COOKIE, http_only=False)


# ---- documentation-only shapes (the OpenAPI document the apps generate their types from) -------


class IdentityOut(BaseModel):
    id: uuid.UUID
    provider: str = Field(description="The provider part of the identity: google-oauth2, apple "
                                      "or email.")
    email_hint: str | None = Field(description="First character, three dots, the domain.")
    linked_at: datetime
    last_login_at: datetime | None
    linked_via: Literal["created", "added", "auto", "confirmed_code"]
    current: bool = Field(description="The identity this session signed in with.")
    new: bool = Field(description="Joined after the account was made and not confirmed yet "
                                  "(\"Yes, this was me\" from an older way).")


class ConfirmedOut(BaseModel):
    status: Literal["confirmed"]


class NotMineOut(BaseModel):
    status: Literal["removed"]
    create_ticket: str | None = Field(default=None, description="The apps only: for \"Create "
                                      "a new account\" with the way just removed.")


class AccountHint(BaseModel):
    name: str | None
    provider: str | None
    email_hint: str | None


class NewIdentityHint(BaseModel):
    provider: str
    email_hint: str | None


class PendingOut(BaseModel):
    status: Literal["pending"]
    account: AccountHint
    new_identity: NewIdentityHint
    expires_at: datetime


class AlreadyOut(BaseModel):
    status: Literal["already_linked"]


class AddedOut(BaseModel):
    status: Literal["added"]
    identity: IdentityOut


class RemovedOut(BaseModel):
    status: Literal["removed"]
    this_session_ended: bool


class SessionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["web", "ios", "android"]
    device_label: Literal["Web", "iPhone", "Android"]
    created_at: datetime
    last_seen_at: datetime
    current: bool


class RevokeAllOut(BaseModel):
    ended: int


class AutoLinkOut(BaseModel):
    state: Literal["on", "off", "unasked"]
    effective: Literal["on", "off"] = Field(description="What applies now.")
    offered: bool = Field(description="Whether the setting exists for this account.")
    ask: bool = Field(description="Ask the one-time question now.")
    notice: bool = Field(description="Show the one-time notice now.")


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt: str = Field(min_length=1, max_length=1024)
    id_token: str = Field(min_length=1, max_length=64 * 1024)


class AutoLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["on", "off"]


# ---- ways of signing in -----------------------------------------------------------------


@router.get("/identities", response_model=list[IdentityOut])
async def list_identities(request: Request, account: OwnerId = Depends(_owner),
                          session: AuthenticatedSession = Depends(_session)):
    owner = account.value
    if (closed := ways_refusal(request, owner)) is not None:
        return closed
    identities = await _repository(request).list_identities(owner_id=owner, now=_now(request))
    ceremony = request.app.state.settings.link_ceremony == "on"  # ADR 0057
    return _json([_identity_view(identity, session.principal.identity_id, ceremony)
                  for identity in identities])


@router.post("/identities/verify",
                    responses={200: {"model": PendingOut | AlreadyOut}})
async def verify_identity(body: VerifyIn, request: Request,
                          account: OwnerId = Depends(_recent_bearer_owner),
                          session: AuthenticatedSession = Depends(_session)):
    """The apps' step 1 (ADR 0051): the ID token of a fresh sign-in made with an
    ``add_identity`` attempt of this very session (so only where the apps can sign in: without
    OIDC_NATIVE_CLIENT_ID no bearer session exists and this is always 401). Held for the reader to confirm, unless it is
    already this account's (200 ``already_linked``) or another's (409 ``identity_in_use``), or
    the account holds five ways (409 ``identity_limit``)."""
    from app.hosted.auth.native import _key, verify_attempt

    owner = account.value
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    settings = request.app.state.settings
    principal = session.principal
    now = _now(request)
    attempt = verify_attempt(_key(request), body.attempt, platform=principal.client_kind,
                             now=now, skew_seconds=settings.oidc_clock_skew_seconds,
                             intent="add_identity")
    if attempt is None or attempt.session_id != principal.session_id:
        _LOG.warning(_VERIFY_FAILED["attempt"])
        return _code(403, "verification_failed")
    try:
        claims = await request.app.state.oidc_client.validate_id_token(
            body.id_token, audience=settings.oidc_native_client_id, nonce=attempt.nonce,
            now=now, not_before=attempt.iat, fresh=True)
    except OIDCError:
        _LOG.warning(_VERIFY_FAILED["token"])
        return _code(403, "verification_failed")
    if method_of(claims.subject) not in settings.sign_in_methods_for(owner):
        return _code(403, "method_closed")
    repository = _repository(request)
    if not await repository.record_native_nonce(
            nonce_digest=digest_token(attempt.nonce),
            expires_at=datetime.fromtimestamp(attempt.exp, UTC), now=now):
        _LOG.warning(_VERIFY_FAILED["replay"])
        return _code(403, "verification_failed")
    outcome = await repository.prepare_link(
        owner_id=owner, session_id=principal.session_id, claims=claims,
        digest=digest_token(new_token()), now=now)
    return await _outcome(request, owner, principal.session_id, outcome, now)


async def _outcome(request: Request, owner, session_id, outcome: str, now: datetime):
    if outcome == LINK_ALREADY:
        return _json({"status": LINK_ALREADY})
    if outcome in _REFUSALS:
        return _code(_REFUSALS[outcome], outcome)
    pending = await _repository(request).pending_link(owner_id=owner, session_id=session_id,
                                                      now=now)
    if pending is None:
        return _code(404, "link_expired")
    return _json(_pending_view(pending))


@router.get("/identities/pending", response_model=PendingOut)
async def pending_identity(request: Request, account: OwnerId = Depends(_owner),
                           session: AuthenticatedSession = Depends(_session)):
    """The way of signing in this session is adding, for the confirmation screen (the web reads
    it on ``/?ways=confirm``); ``404 link_expired`` when there is none."""
    owner = account.value
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    return await _outcome(request, owner, session.principal.session_id, LINK_PENDING,
                          _now(request))


@router.post("/identities/confirm", response_model=AddedOut,
             responses={200: {"model": AddedOut | AlreadyOut}})
async def confirm_identity(request: Request, account: OwnerId = Depends(_recent_writer_owner),
                           session: AuthenticatedSession = Depends(_session)):
    """Step 2: the reader confirmed. From the session that proved it, still recent."""
    owner = account.value
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    settings = request.app.state.settings
    outcome, identity = await _repository(request).confirm_link(
        owner_id=owner, session_id=session.principal.session_id,
        client_kind=session.principal.client_kind,
        methods=settings.sign_in_methods_for(owner), now=_now(request))
    if outcome == LINK_ADDED:
        return _json({"status": LINK_ADDED,
                      "identity": _identity_view(identity, session.principal.identity_id)})
    if outcome == LINK_ALREADY:
        return _json({"status": LINK_ALREADY})
    return _code(_REFUSALS.get(outcome, 404), outcome)


@router.post("/identities/cancel", status_code=204)
async def cancel_identity(request: Request, account: OwnerId = Depends(_writer_owner),
                          session: AuthenticatedSession = Depends(_session)):
    owner = account.value
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    await _repository(request).cancel_link(owner_id=owner,
                                           session_id=session.principal.session_id)
    return Response(status_code=204, headers=_NO_STORE)


@router.put("/identities/auto-link", response_model=AutoLinkOut)
async def set_auto_link(body: AutoLinkIn, request: Request,
                        account: OwnerId = Depends(_writer_owner),
                        session: AuthenticatedSession = Depends(_session)):
    """The reader's answer to "Connect new ways to sign in automatically?": "Turn on" is
    ``on``, "Not now" is ``off``; the same setting in Ways to sign in. ``404
    auto_link_closed`` where connecting automatically does not apply to this account. Turning
    it on widens who may later reach the account, so it needs a recent sign-in
    (``reauth_required``); turning it off is an ordinary write."""
    owner = account.value
    if request.app.state.settings.link_ceremony != "on":
        return _code(404, WAYS_CLOSED)  # ADR 0057
    if body.state == "on" and not is_recent(request, session.principal):
        return _code(403, REAUTH_REQUIRED)
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    settings = request.app.state.settings
    if not settings.auto_link_open_for(owner):
        return _code(404, "auto_link_closed")
    repository = _repository(request)
    await repository.set_auto_link(owner_id=owner, state=body.state, now=_now(request))
    state, answered_at = await repository.auto_link(owner_id=owner)
    return _json(auto_link_view(settings, owner, state, answered_at))


@router.post("/identities/auto-link/seen", response_model=AutoLinkOut)
async def auto_link_seen(request: Request, account: OwnerId = Depends(_writer_owner)):
    """The reader acknowledged the one-time notice that new ways are now connected
    automatically (``AUTO_LINK_EXISTING=on``); it is not shown again."""
    owner = account.value
    if (closed := by_hand_refusal(request, owner)) is not None:
        return closed
    settings = request.app.state.settings
    repository = _repository(request)
    await repository.acknowledge_auto_link(owner_id=owner, now=_now(request))
    state, answered_at = await repository.auto_link(owner_id=owner)
    return _json(auto_link_view(settings, owner, state, answered_at))


@router.delete("/identities/{identity_id}", response_model=RemovedOut)
async def remove_identity(identity_id: uuid.UUID, request: Request,
                          account: OwnerId = Depends(_writer_owner),
                          session: AuthenticatedSession = Depends(_session)):
    """Remove a way of signing in: never the last (409 ``last_identity``), never an older one
    while a newer one is unconfirmed (409 ``confirm_newer_first``). A confirmed way needs a
    recent sign-in (``reauth_required``); an unconfirmed one ("No, remove it") does not, since
    removing it only takes access away (ADR 0052). Every session it signed in ends, this one
    included when it did. Where Ways to sign in is closed (as when the only way besides Google
    is stopped), "No, remove it" for an unconfirmed way is still answered (ADR 0053); anything
    else is ``404 ways_closed``."""
    owner = account.value
    if request.app.state.settings.link_ceremony != "on":
        return _code(404, WAYS_CLOSED)  # ADR 0057: no removing by hand
    closed = ways_refusal(request, owner)
    outcome = await _repository(request).remove_identity(
        owner_id=owner, identity_id=identity_id, session_id=session.principal.session_id,
        client_kind=session.principal.client_kind, now=_now(request),
        recent=is_recent(request, session.principal), unconfirmed_only=closed is not None)
    if closed is not None and outcome in ("confirmed", "unknown"):
        return closed
    if outcome == REAUTH_REQUIRED:
        return _code(403, REAUTH_REQUIRED)
    if outcome in ("last_identity", "confirm_newer_first"):
        return _code(409, outcome)
    if outcome != "removed":
        return _code(404, "unknown_identity")
    ended = session.principal.identity_id == identity_id
    response = _json({"status": "removed", "this_session_ended": ended})
    if ended:
        _signed_out(response, session)
    return response


# ---- sessions -----------------------------------------------------------------------------


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(request: Request, account: OwnerId = Depends(_owner),
                        session: AuthenticatedSession = Depends(_session)):
    owner = account.value
    if (closed := sessions_refusal(request, owner)) is not None:
        return closed
    settings = request.app.state.settings
    now = _now(request)
    rows = await _repository(request).list_sessions(owner_id=owner, now=now)
    views = []
    for row in rows:
        # A session past its idle limit is already over, though nothing has revoked it.
        ttl = (settings.session_idle_ttl_seconds if row["kind"] == "web"
               else settings.native_session_idle_ttl_seconds)
        if now - row["last_seen_at"] > timedelta(seconds=ttl):
            continue
        views.append({"id": str(row["id"]), "kind": row["kind"],
                      "device_label": DEVICE_LABELS.get(row["kind"], "Web"),
                      "created_at": _at(row["created_at"]),
                      "last_seen_at": _at(row["last_seen_at"]),
                      "current": row["id"] == session.principal.session_id})
    return _json(views)


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: uuid.UUID, request: Request,
                      account: OwnerId = Depends(_writer_owner),
                      session: AuthenticatedSession = Depends(_session)):
    owner = account.value
    if (closed := sessions_refusal(request, owner)) is not None:
        return closed
    if not await _repository(request).end_session(owner_id=owner, session_id=session_id,
                                                  now=_now(request)):
        return _code(404, "unknown_session")
    response = Response(status_code=204, headers=_NO_STORE)
    if session_id == session.principal.session_id:
        _signed_out(response, session)
    return response


@router.post("/sessions/revoke-all", response_model=RevokeAllOut)
async def sign_out_everywhere(request: Request, account: OwnerId = Depends(_writer_owner),
                              session: AuthenticatedSession = Depends(_session)):
    """"Sign out everywhere": every session of the account ends, web and apps, this one
    included; the ways of signing in stay, and nothing at the providers changes. Needs no
    recent authentication: it only ever takes access away."""
    owner = account.value
    if (closed := sessions_refusal(request, owner)) is not None:
        return closed
    ended = await _repository(request).sign_out_everywhere(
        owner_id=owner, client_kind=session.principal.client_kind, now=_now(request),
        session_id=session.principal.session_id)
    response = _json({"ended": ended})
    _signed_out(response, session)
    return response


# ---- notices ------------------------------------------------------------------------------


@router.post("/notices/{notice_id}/ack", status_code=204)
async def acknowledge_notice(notice_id: uuid.UUID, request: Request,
                             account: OwnerId = Depends(_writer_owner),
                             session: AuthenticatedSession = Depends(_session)):
    """The reader has seen a notice: it is no longer shown on any device. Never from the
    session that made the change, nor from one made through the way it is about (``409
    own_change``): whoever made a change may not be the owner, and the owner's other devices
    must still see it. A notice about a way of signing in not yet confirmed is answered instead
    (``409 answer_required``, ADR 0052)."""
    owner = account.value
    if (closed := sessions_refusal(request, owner)) is not None:
        return closed
    outcome = await _repository(request).acknowledge_notice(
        owner_id=owner, notice_id=notice_id, session_id=session.principal.session_id,
        identity_id=session.principal.identity_id, now=_now(request))
    if outcome in ("own_change", "answer_required"):
        return _code(409, outcome)
    if outcome != "acknowledged":
        return _code(404, "unknown_notice")
    return Response(status_code=204, headers=_NO_STORE)


# ---- answering a new way of signing in (ADR 0052) -------------------------------------------


@router.post("/identities/{identity_id}/confirm", response_model=ConfirmedOut)
async def confirm_new_identity(identity_id: uuid.UUID, request: Request,
                               account: OwnerId = Depends(_recent_writer_owner),
                               session: AuthenticatedSession = Depends(_session)):
    """"Yes, this was me" for a way not yet confirmed (ADR 0052): from a recent session (it
    widens access: the way stays, and older ways may be removed again) of an older, confirmed
    way, not on probation, that did not make the change. Its sessions leave probation and its
    notices are answered on every device. ``409``: ``not_new`` (nothing to confirm);
    ``confirm_elsewhere`` (this session made the change, or its way is not older: the reader
    signs in again the way they used before, then answers here); ``method_closed`` with
    ``reason: "stopped"`` while the way's method is stopped (ADR 0053). Not behind
    ``ways_closed``: a new way is answered whatever the settings say now."""
    owner = account.value
    outcome = await _repository(request).confirm_identity(
        owner_id=owner, identity_id=identity_id, session_id=session.principal.session_id,
        by_identity=session.principal.identity_id, now=_now(request),
        stopped=request.app.state.settings.stopped_connections())
    if outcome == "confirmed":
        return _json({"status": "confirmed"})
    if outcome == "unknown":
        return _code(404, "unknown_identity")
    if outcome in ("own_change", "not_older", "own_identity"):
        return _code(409, "confirm_elsewhere")
    if outcome == "stopped":
        # ADR 0053: a way of a stopped method is not made permanent while the stop is on.
        return _json({"detail": {"code": "method_closed", "reason": "stopped"}}, 409)
    return _code(409, outcome)


@router.post("/identities/{identity_id}/not-mine", response_model=NotMineOut)
async def not_mine(identity_id: uuid.UUID, request: Request,
                   account: OwnerId = Depends(_probation_open_writer_owner),
                   session: AuthenticatedSession = Depends(_session)):
    """"This isn't my account" (ADR 0054), from the session an automatic link made, while it
    waits for "Welcome back": only that way leaves the account, only its sessions end (this one
    with them), and the owner is told. The answer carries "Create a new account" for that
    identity alone: a ``create_ticket`` for the app's install, or the browser's create cookie.
    ``409 not_pending`` from any other session."""
    from app.hosted.auth.entry import NEW_COOKIE
    from app.hosted.auth.linking import PENDING_ENTRY_SECONDS
    from app.hosted.auth.models import IdentityClaims
    from app.hosted.auth.tokens import digest_token, new_token

    owner = account.value
    principal = session.principal
    if not principal.entry_pending or principal.identity_id != identity_id:
        return _code(409, "not_pending")
    now = _now(request)
    repository = _repository(request)
    removed = await repository.not_mine(
        owner_id=owner, identity_id=identity_id, session_id=principal.session_id,
        client_kind=principal.client_kind, now=now)
    if isinstance(removed, str):
        return _code(404 if removed == "unknown" else 409, removed)
    claims = IdentityClaims(issuer=removed["issuer"], subject=removed["subject"],
                            display_name="Reader", email=removed["email"],
                            email_verified=removed["email_verified"], name_given=False)
    ticket = new_token()
    native = principal.client_kind != "web"
    await repository.hold_identity(
        kind="create", digest=digest_token(ticket), claims=claims, now=now,
        platform=principal.client_kind if native else None,
        device_id=removed["device_id"] if native else None)
    if native:
        return _json({"status": "removed", "create_ticket": ticket})
    response = _json({"status": "removed"})
    _signed_out(response, session)
    _set_cookie(response, NEW_COOKIE, ticket, http_only=True, max_age=PENDING_ENTRY_SECONDS)
    return response
