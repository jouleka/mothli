"""The web's side of linking by address (ADR 0054): what a return from the provider becomes when
linking applies, the create page for an identity Mothli does not know, confirming a weak address
by a fresh emailed code, and "Welcome back" for a session made by a link.

When linking does not apply to a sign-in, ``web_sign_in`` answers None and the return goes on
exactly as before (an unknown identity's account is made at once).

Cookies, each HttpOnly, for 15 minutes, holding only a random token whose digest names a held
identity (``pending_identities``):
- ``__Host-litlet-new``: "Create a new account" for the identity that just authenticated in this
  browser, and nothing else (``POST /api/auth/create``, same origin only);
- ``__Host-litlet-confirm``: a weak address waiting for a fresh emailed code. Only an emailed-code
  sign-in to that very address completes it; any other sign-in that arrives with it deletes it
  and goes on as an ordinary sign-in.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app.hosted.auth.api import (
    _NO_STORE,
    CSRF_COOKIE,
    SESSION_COOKIE,
    _clear_cookie,
    _digest_cookie,
    _now,
    _set_cookie,
    authenticated_session,
    write_allowed,
)
from app.hosted.auth.addresses import method_of
from app.hosted.auth.linking import PENDING_ENTRY_SECONDS, Outcome, SessionSpec
from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.repository import IdentityKnownError, InactiveUserError
from app.hosted.auth.tokens import digest_token, new_token

NEW_COOKIE = "__Host-litlet-new"
CONFIRM_COOKIE = "__Host-litlet-confirm"
ENTRY_PENDING = "entry_pending"
# Where each outcome lands: fixed markers the app turns into its screen.
LINKED = "/?signin=linked"
NEW = "/?signin=new"
NEW_MATCH = "/?signin=new-match"
CONFIRM = "/?signin=confirm-email"
_LOG = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


def _authenticated_at(claims: IdentityClaims) -> datetime | None:
    return (None if claims.authenticated_at is None
            else datetime.fromtimestamp(claims.authenticated_at, UTC))


def _signed_in(response: Response, request: Request, session_token: str,
               csrf_token: str) -> Response:
    max_age = request.app.state.settings.session_absolute_ttl_seconds
    _set_cookie(response, SESSION_COOKIE, session_token, http_only=True, max_age=max_age)
    _set_cookie(response, CSRF_COOKIE, csrf_token, http_only=False, max_age=max_age)
    return response


def _redirect(target: str, *clear: str) -> RedirectResponse:
    response = RedirectResponse(target, status_code=303, headers=_NO_STORE)
    for name in ("__Host-litlet-oidc", *clear):
        _clear_cookie(response, name, http_only=True)
    return response


async def _answer(request: Request, outcome: Outcome, claims: IdentityClaims, *,
                  return_to: str, session_token: str, csrf_token: str,
                  now: datetime) -> Response | None:
    """What one outcome of the decision becomes on the web; None: go on as before."""
    repository = request.app.state.auth_repository
    if outcome.kind in ("create", "link", "linked"):
        # ADR 0057: a settled link (``linked``) lands where any sign-in lands.
        target = LINKED if outcome.kind == "link" else return_to
        return _signed_in(_redirect(target, NEW_COOKIE, CONFIRM_COOKIE), request,
                          session_token, csrf_token)
    if outcome.kind == "choice":
        ticket = new_token()
        await repository.hold_identity(kind="create", digest=digest_token(ticket),
                                       claims=claims, now=now)
        response = _redirect(NEW_MATCH if outcome.hint else NEW, CONFIRM_COOKIE)
        _set_cookie(response, NEW_COOKIE, ticket, http_only=True, max_age=PENDING_ENTRY_SECONDS)
        return response
    if outcome.kind == "confirm":
        ticket = new_token()
        await repository.hold_identity(kind="confirm", digest=digest_token(ticket),
                                       claims=claims, now=now, target_owner=outcome.owner_id)
        response = _redirect(CONFIRM, NEW_COOKIE)
        _set_cookie(response, CONFIRM_COOKIE, ticket, http_only=True,
                    max_age=PENDING_ENTRY_SECONDS)
        return response
    if outcome.kind == "deleting":
        day = outcome.erase_after.astimezone(UTC).date().isoformat()
        return _redirect(f"/?signin=deleting&on={day}", NEW_COOKIE, CONFIRM_COOKIE)
    return None


async def web_sign_in(request: Request, claims: IdentityClaims, *, return_to: str,
                      now: datetime) -> Response | None:
    """A plain web sign-in, after the method checks: a confirm ticket completed by this very
    address's fresh code, a link nobody accepted removed, then the decision for an unknown
    identity. None: go on exactly as before (and clear the confirm ticket, if one came)."""
    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    session_token, csrf_token = new_token(), new_token()
    spec = SessionSpec(
        session_digest=digest_token(session_token), csrf_digest=digest_token(csrf_token),
        issuer=claims.issuer, client_kind="web",
        expires_at=now + timedelta(seconds=settings.session_absolute_ttl_seconds),
        old_session_digest=_digest_cookie(request.cookies.get(SESSION_COOKIE)),
        authenticated_at=_authenticated_at(claims))
    confirm = _digest_cookie(request.cookies.get(CONFIRM_COOKIE))
    if confirm is not None and settings.auto_link == "off":
        # Linking switched off while the code was on its way: the ticket is spent, nothing
        # links, and the person signs in again (never the create page, never an error).
        await repository.take_confirm(digest=confirm, issuer=claims.issuer, now=now)
        return _redirect("/?signin=again", CONFIRM_COOKIE)
    if confirm is not None:
        ticket = await repository.take_confirm(digest=confirm, issuer=claims.issuer, now=now)
        if ticket is not None and ticket["platform"] is None:
            outcome = await repository.complete_confirm(ticket=ticket, proof=claims,
                                                        settings=settings, spec=spec, now=now)
            if outcome.kind == "known":
                return _redirect("/?signin=again", CONFIRM_COOKIE)
            if outcome.kind != "mismatch":
                answered = await _answer(request, outcome, ticket["claims"], return_to=return_to,
                                         session_token=session_token, csrf_token=csrf_token,
                                         now=now)
                if answered is not None:
                    return answered
    # Whatever the settings say now: a link nobody accepted counts as absent, and one still
    # waiting gets only another session waiting for "Welcome back".
    await repository.remove_expired_links(now=now, issuer=claims.issuer, subject=claims.subject)
    waiting = await repository.resume_pending(claims, spec=spec, now=now, settings=settings)
    # ``removed``: something changed while the link waited; the sign-in is decided afresh.
    if waiting is not None and waiting.kind != "removed":
        return await _answer(request, waiting, claims, return_to=return_to,
                             session_token=session_token, csrf_token=csrf_token, now=now)
    if settings.auto_link == "off":
        return None
    if await repository.owner_of_identity(issuer=claims.issuer, subject=claims.subject):
        return None
    outcome = await repository.decide_link(claims, settings=settings, spec=spec, now=now)
    return await _answer(request, outcome, claims, return_to=return_to,
                         session_token=session_token, csrf_token=csrf_token, now=now)


# ---- the create page, and confirming by code --------------------------------------------------


def _same_origin(request: Request) -> bool:
    redirect = urlsplit(request.app.state.settings.oidc_redirect_uri)
    return request.headers.get("origin") == f"{redirect.scheme}://{redirect.netloc}"


@router.get("/pending-sign-in")
async def pending_sign_in(request: Request):
    """What the create page or the confirm-by-code page shows: the way just used and its
    masked address, from this browser's own cookie. ``404`` when it holds none."""
    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    now = _now(request)
    for kind, name in (("confirm", CONFIRM_COOKIE), ("create", NEW_COOKIE)):
        digest = _digest_cookie(request.cookies.get(name))
        if digest is None:
            continue
        held = await repository.pending_sign_in(digest=digest, kind=kind,
                                                issuer=settings.oidc_issuer, now=now)
        if held is not None:
            return JSONResponse({"kind": "confirm" if kind == "confirm" else "new", **held},
                                headers=_NO_STORE)
    return JSONResponse({"detail": {"code": "nothing_pending"}}, status_code=404,
                        headers=_NO_STORE)


@router.post("/pending-sign-in/cancel")
async def cancel_pending_sign_in(request: Request):
    """"Not now" / "I already use Mothli": the held identity goes, and the cookies."""
    if not _same_origin(request):
        raise HTTPException(403, "Origin check failed")
    digests = [d for d in (_digest_cookie(request.cookies.get(name))
                           for name in (NEW_COOKIE, CONFIRM_COOKIE)) if d is not None]
    if digests:
        await request.app.state.auth_repository.drop_held(digests=digests)
    response = Response(status_code=204, headers=_NO_STORE)
    for name in (NEW_COOKIE, CONFIRM_COOKIE):
        _clear_cookie(response, name, http_only=True)
    return response


@router.post("/create")
async def create_account(request: Request):
    """"Create a new account" for the identity that just authenticated in this browser (its
    ``__Host-litlet-new`` cookie), and nothing else: an ordinary new account, signed in. Same
    origin only; only through a way open to new readers. ``409 identity_known`` when that
    identity belongs to an account by now (the person signs in again): a ticket never enters
    an existing account."""
    if not _same_origin(request):
        raise HTTPException(403, "Origin check failed")
    settings = request.app.state.settings
    repository = request.app.state.auth_repository
    now = _now(request)
    digest = _digest_cookie(request.cookies.get(NEW_COOKIE))
    pending = None if digest is None else await repository.consume_pending_create(
        digest=digest, issuer=settings.oidc_issuer, now=now)
    if pending is None or pending.pop("platform") is not None \
            or pending.pop("device_id") is not None:
        response = JSONResponse({"detail": {"code": "nothing_pending"}}, status_code=404,
                                headers=_NO_STORE)
        _clear_cookie(response, NEW_COOKIE, http_only=True)
        return response
    claims = IdentityClaims(**pending)
    if settings.method_state(method_of(claims.subject)) != "open":
        return JSONResponse({"detail": {"code": "method_closed",
                                        "reason": "existing_only" if settings.method_state(
                                            method_of(claims.subject)) == "existing_only"
                                        else "not_open"}},
                            status_code=403, headers=_NO_STORE)
    try:
        owner_id, identity_id = await repository.create_identity_account(claims, now=now)
        session_token, csrf_token = new_token(), new_token()
        await repository.create_session(
            owner_id=owner_id, session_digest=digest_token(session_token),
            csrf_digest=digest_token(csrf_token), issuer=claims.issuer,
            old_session_digest=_digest_cookie(request.cookies.get(SESSION_COOKIE)), now=now,
            expires_at=now + timedelta(seconds=settings.session_absolute_ttl_seconds),
            identity_id=identity_id, created=True)
    except IdentityKnownError:
        # ADR 0054: a create ticket makes an account or nothing, never enters one (for example
        # after "This isn't my account", the same way linked again): sign in again.
        response = JSONResponse({"detail": {"code": "identity_known"}}, status_code=409,
                                headers=_NO_STORE)
        _clear_cookie(response, NEW_COOKIE, http_only=True)
        return response
    except InactiveUserError:
        return JSONResponse({"detail": {"code": "account_inactive"}}, status_code=403,
                            headers=_NO_STORE)
    response = JSONResponse({"status": "created"}, headers=_NO_STORE)
    _clear_cookie(response, NEW_COOKIE, http_only=True)
    return _signed_in(response, request, session_token, csrf_token)


# ---- "Welcome back" ---------------------------------------------------------------------------


def _counts(dsn: str, owner) -> tuple[int, int] | None:
    """The account's books and conversations, through the tenant role (the sign-in role reads
    no tenant table); None when they cannot be read just now."""
    import psycopg

    from app.hosted.companion import CompanionDatabaseBusy, OwnerBoundAdapter
    from app.hosted.tenant.models import OwnerId

    class _Counts(OwnerBoundAdapter):
        __slots__ = ()

        def read(self) -> tuple[int, int]:
            with self._transaction() as conn:
                books = conn.execute("SELECT count(*) AS n FROM public.books WHERE owner_id = %s"
                                     " AND deleted_at IS NULL",
                                     (self._owner.value,)).fetchone()["n"]
                talks = conn.execute(
                    "SELECT count(DISTINCT book_id) + bool_or(book_id IS NULL)::int AS n"
                    " FROM public.conversation_turns WHERE owner_id = %s",
                    (self._owner.value,)).fetchone()["n"]
                return books, talks or 0

    try:
        return _Counts(dsn, OwnerId(owner)).read()
    except (CompanionDatabaseBusy, psycopg.Error):
        return None


async def welcome_back(request: Request, principal) -> dict:
    """What "Welcome back" shows before anything of the account is entered: the way that
    linked and the address it matched, when the account was started, its books and
    conversations, its other ways by name only, and how many devices are signed in to it."""
    from fastapi.concurrency import run_in_threadpool

    data = await request.app.state.auth_repository.welcome_back(
        owner_id=principal.owner_id, identity_id=principal.identity_id, now=_now(request))
    counts = await run_in_threadpool(_counts, request.app.state.companion_dsn,
                                     principal.owner_id)
    started = data["account_created_at"]
    return {**data,
            "account_created_at": None if started is None else started.astimezone(UTC).isoformat(),
            "books": None if counts is None else counts[0],
            "conversations": None if counts is None else counts[1]}


@router.post("/entry/accept", status_code=204)
async def accept_entry(request: Request):
    """"Yes, that's mine": the way that linked is accepted (its probation counts from now) and
    this session is entered, with its ordinary lifetime. Only from a session waiting for it
    (``409 not_pending`` otherwise); a cookie needs its CSRF token. ``403 method_closed`` with
    the way's ``reason`` when the way that linked has since closed or stopped."""
    session = await authenticated_session(request)
    if session is None:
        raise HTTPException(401, "Authentication required")
    if not write_allowed(request, session):
        raise HTTPException(403, "CSRF validation failed")
    principal = session.principal
    if not principal.entry_pending or principal.identity_id is None:
        return JSONResponse({"detail": {"code": "not_pending"}}, status_code=409,
                            headers=_NO_STORE)
    settings = request.app.state.settings
    now = _now(request)
    seconds = (settings.session_absolute_ttl_seconds if principal.client_kind == "web"
               else settings.native_session_absolute_ttl_seconds)
    accepted = await request.app.state.auth_repository.accept_entry(
        owner_id=principal.owner_id, session_id=principal.session_id,
        identity_id=principal.identity_id, expires_at=now + timedelta(seconds=seconds), now=now,
        settings=settings)
    if accepted in ("stopped", "existing_only", "not_open"):
        # ADR 0053: a link is completed only through a way still open to new readers.
        return JSONResponse({"detail": {"code": "method_closed", "reason": accepted}},
                            status_code=403, headers=_NO_STORE)
    if accepted != "accepted":
        return JSONResponse({"detail": {"code": "not_pending"}}, status_code=409,
                            headers=_NO_STORE)
    return Response(status_code=204, headers=_NO_STORE)
