"""ADR 0047 (SEC A1): every mounted route has one declared credential policy, and it holds.

The break it catches: a route added or changed so that it takes a credential it should not: a
native bearer token on Polar's routes (``web_only``), a browser cookie without its CSRF token on
any write, a write reachable through the read dependency, both credentials at once, or a route
with no declared policy at all. The walk reads each route's dependency tree; the requests then
send every credential combination to every route that takes a session. A stand-in session store
and made-up tokens; no database (the real PostgreSQL path is test_native_auth_postgres.py).
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.config import Settings
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, authenticated_session
from app.hosted.auth.models import Principal
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.tenant import api as tenant_api
from app.main import create_app

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
# A database address that refuses at once, for the route bodies that get past the credential
# check here (they are not what this file tests).
NOWHERE = "postgresql://127.0.0.1:1/nowhere"
IOS = "platform=ios; version=1.0.0; build=1"
ANDROID = "platform=android; version=1.0.0; build=1"

POLAR = {
    "operator_legal_name": "Stand-in Operator", "operator_country": "Testland",
    "operator_contact_email": "contact@reader.example", "polar_environment": "sandbox",
    "polar_webhook_secret": "whsec_" + "teststandin" * 3,
    "polar_price_monthly": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "polar_price_yearly": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    "polar_api_key": "_".join(("polar", "oat", "teststandin" * 4)),
    "polar_checkout_enabled": True,
    "polar_checkout_url": "https://reader.example/",
}
NATIVE = {"oidc_native_client_id": "made-up-native-client",
          "native_attempt_key": base64.b64encode(b"k" * 32).decode("ascii")}
# ADR 0058: both stores switched on, so the purchase route is mounted. Every value is made up,
# and no key file exists: the apps here are given no store client, and none is asked anything.
STORES = {
    "apple_iap_issuer_id": "11111111-2222-4333-8444-555555555555",
    "apple_iap_key_id": "ABCDE12345", "apple_iap_key_path": "/nonexistent/apple.p8",
    "apple_bundle_id": "example.invented.reader",
    "apple_product_monthly": "invented.reader.monthly",
    "apple_product_yearly": "invented.reader.yearly",
    "google_play_credentials_path": "/nonexistent/google.json",
    "google_play_package": "example.invented.reader",
    "google_play_subscription": "invented_plan", "google_play_base_monthly": "monthly",
    "google_play_base_yearly": "yearly"}

PUBLIC = "public"                  # no session at all
READ = "read"                      # _owner: cookie or bearer
WRITE = "write"                    # _writer_owner: cookie + CSRF, or bearer
WRITE_RECENT = "write_recent"      # _recent_bearer_writer_owner: as WRITE, bearer must be recent
COOKIE_ONLY = "cookie_only"        # _cookie_csrf_owner: cookie + CSRF; bearer is web_only
BEARER_ONLY = "bearer_only"        # _bearer_owner: bearer; cookie is app_only
# ADR 0058: bearer only, in any account state (_bearer_owner_any_state): a purchase already paid
# for is recorded for a reader waiting to be erased, or on probation, too. The cookie is app_only.
BEARER_ANY_STATE = "bearer_any_state"
# ADR 0051: as WRITE, and either credential must be recent (_recent_writer_owner).
RECENT_WRITE = "recent_write"
# ADR 0051: bearer only, and recent (_recent_bearer_owner); the cookie is app_only.
RECENT_BEARER = "recent_bearer"
# Routes that check the session in their own body, so a reader waiting to be erased can use
# them: they take either credential; a write among them takes write_allowed.
ANY_STATE_READ = "any_state_read"
ANY_STATE_WRITE = "any_state_write"

# The declared policy of every hosted route (auth-and-api.md section 3.2). A route that is
# mounted and not listed here, or listed and not mounted, fails the walk.
POLICY: dict[tuple[str, str], str] = {
    ("GET", "/api/health/live"): PUBLIC,
    ("GET", "/api/health/ready"): PUBLIC,
    ("GET", "/api/auth/login"): PUBLIC,
    ("GET", "/api/auth/callback"): PUBLIC,
    ("POST", "/api/auth/native/start"): PUBLIC,
    ("POST", "/api/auth/native/session"): PUBLIC,
    ("POST", "/api/auth/native/create"): PUBLIC,
    ("POST", "/api/auth/native/demo"): PUBLIC,
    # ADR 0054: the web's create page and confirming by code, before any session exists.
    ("GET", "/api/auth/pending-sign-in"): PUBLIC,
    ("POST", "/api/auth/pending-sign-in/cancel"): PUBLIC,
    ("POST", "/api/auth/create"): PUBLIC,
    ("GET", "/api/client/config"): PUBLIC,
    ("GET", "/api/site"): PUBLIC,
    ("GET", "/api/billing/payment-link"): PUBLIC,
    ("POST", "/api/billing/polar"): PUBLIC,          # Polar's signature, no session
    **{(method, path): PUBLIC for path in ("/", "/terms", "/privacy", "/refunds", "/contact")
       for method in ("GET", "HEAD")},
    ("GET", "/api/auth/session"): ANY_STATE_READ,
    ("POST", "/api/auth/logout"): ANY_STATE_WRITE,
    ("POST", "/api/auth/entry/accept"): ANY_STATE_WRITE,
    ("GET", "/api/account/export"): ANY_STATE_READ,
    ("POST", "/api/account/keep"): ANY_STATE_WRITE,
    ("GET", "/api/billing/ending"): ANY_STATE_READ,
    ("POST", "/api/account/delete"): WRITE_RECENT,
    ("POST", "/api/billing/checkout"): COOKIE_ONLY,
    ("POST", "/api/billing/cancel"): COOKIE_ONLY,
    ("POST", "/api/billing/keep"): COOKIE_ONLY,
    ("POST", "/api/billing/portal"): COOKIE_ONLY,
    ("GET", "/api/billing/plan"): READ,
    # ADR 0058: a purchase made in an app, for the store to be asked about. The apps alone.
    ("POST", "/api/billing/store/purchases"): BEARER_ANY_STATE,
    ("GET", "/api/limits"): READ,
    ("GET", "/api/costs"): READ,
    ("GET", "/api/books"): READ,
    ("POST", "/api/books"): WRITE,
    ("GET", "/api/books/{book_id}"): READ,
    ("DELETE", "/api/books/{book_id}"): WRITE,
    ("GET", "/api/books/{book_id}/manifest"): READ,
    ("GET", "/api/books/{book_id}/cover"): READ,
    ("GET", "/api/books/{book_id}/epub"): READ,
    ("GET", "/api/books/{book_id}/position"): READ,
    ("PUT", "/api/books/{book_id}/position"): WRITE,
    ("POST", "/api/books/{book_id}/position/reset"): WRITE,
    ("GET", "/api/books/{book_id}/preferences"): READ,
    ("PUT", "/api/books/{book_id}/preferences"): WRITE,
    ("GET", "/api/books/{book_id}/search"): READ,
    ("GET", "/api/books/{book_id}/marks"): READ,
    ("GET", "/api/books/{book_id}/marks/export"): READ,
    **{("POST", f"/api/books/{{book_id}}/{kind}"): WRITE
       for kind in ("highlights", "annotations", "bookmarks")},
    **{(method, f"/api/books/{{book_id}}/{kind}/{{mark_id}}"): WRITE
       for kind in ("highlights", "annotations", "bookmarks") for method in ("PATCH", "DELETE")},
    ("GET", "/api/books/{book_id}/read-map"): READ,
    ("PUT", "/api/books/{book_id}/read-page"): WRITE,
    ("PUT", "/api/books/{book_id}/read-chapters"): WRITE,
    ("GET", "/api/books/{book_id}/read-frontier"): READ,
    ("PUT", "/api/books/{book_id}/read-frontier"): WRITE,
    ("POST", "/api/books/{book_id}/ask/stream"): WRITE,
    ("GET", "/api/books/{book_id}/conversation"): READ,
    ("DELETE", "/api/books/{book_id}/conversation"): WRITE,
    ("GET", "/api/books/{book_id}/graph"): READ,
    ("GET", "/api/books/{book_id}/character/{entity_id}"): READ,
    ("POST", "/api/books/{book_id}/answer-passage"): WRITE,
    ("POST", "/api/books/{book_id}/reminder"): WRITE,
    ("POST", "/api/books/{book_id}/character/{entity_id}/last-scene"): WRITE,
    ("GET", "/api/books/{book_id}/entities"): READ,
    ("POST", "/api/books/{book_id}/character/{entity_id}/encounters"): WRITE,
    ("POST", "/api/books/{book_id}/mentions"): WRITE,
    ("POST", "/api/books/{book_id}/atlas"): WRITE,
    ("POST", "/api/books/{book_id}/atlas/personal"): WRITE,
    ("GET", "/api/books/{book_id}/earlier"): READ,
    ("GET", "/api/books/{book_id}/refresher"): READ,
    ("POST", "/api/books/{book_id}/earlier/{entity_id}"): WRITE,
    ("PUT", "/api/books/{book_id}/earlier/{entity_id}"): WRITE,
    ("GET", "/api/series"): READ,
    ("POST", "/api/series"): WRITE,
    ("PUT", "/api/series/{series_id}"): WRITE,
    ("DELETE", "/api/series/{series_id}"): WRITE,
    ("POST", "/api/series/not-together"): WRITE,
    ("GET", "/api/books/{book_id}/notes"): READ,
    ("GET", "/api/books/{book_id}/ingest"): READ,
    ("POST", "/api/books/{book_id}/ingest/retry"): WRITE,
    ("GET", "/api/books/{book_id}/taste"): READ,
    ("POST", "/api/books/{book_id}/taste"): WRITE,
    ("POST", "/api/reader/ask/stream"): WRITE,
    ("GET", "/api/reader/conversation"): READ,
    ("DELETE", "/api/reader/conversation"): WRITE,
    ("GET", "/api/reader/profile"): READ,
    ("GET", "/api/reader/recollections"): READ,
    ("DELETE", "/api/reader/recollections/{public_id}"): WRITE,
    ("DELETE", "/api/reader/recollections"): WRITE,
    ("GET", "/api/classics"): READ,
    ("GET", "/api/classics/front"): READ,
    ("GET", "/api/classics/{classic_id}/cover"): READ,
    ("GET", "/api/classics/{classic_id}"): READ,
    ("POST", "/api/classics/{classic_id}"): WRITE,
    # ADR 0059: reading history from other apps.
    ("GET", "/api/history"): READ,
    ("GET", "/api/history/glimpse"): READ,
    ("GET", "/api/history/export"): READ,
    ("GET", "/api/history/{entry_id}"): READ,
    ("GET", "/api/history/{entry_id}/marks"): READ,
    ("POST", "/api/history/upload"): WRITE,
    ("PUT", "/api/history/{entry_id}/book"): WRITE,
    ("DELETE", "/api/history/{entry_id}"): WRITE,
    ("DELETE", "/api/history"): WRITE,
    # ADR 0047: AI consent, read and answered by the browser and the apps alike.
    ("GET", "/api/consent/ai"): READ,
    ("PUT", "/api/consent/ai"): WRITE,
    # ADR 0051: ways to sign in, sessions and notices. Confirming or removing a way needs recent
    # authentication with either credential; the apps' verify step is theirs alone.
    ("GET", "/api/auth/identities"): READ,
    ("POST", "/api/auth/identities/verify"): RECENT_BEARER,
    ("GET", "/api/auth/identities/pending"): READ,
    ("POST", "/api/auth/identities/confirm"): RECENT_WRITE,
    ("POST", "/api/auth/identities/cancel"): WRITE,
    ("PUT", "/api/auth/identities/auto-link"): WRITE,
    ("POST", "/api/auth/identities/auto-link/seen"): WRITE,
    # Removing a confirmed way needs a recent sign-in (checked in the body); an unconfirmed one
    # ("No, remove it") does not (ADR 0052).
    ("DELETE", "/api/auth/identities/{identity_id}"): WRITE,
    ("GET", "/api/auth/sessions"): READ,
    ("DELETE", "/api/auth/sessions/{session_id}"): WRITE,
    ("POST", "/api/auth/sessions/revoke-all"): WRITE,
    ("POST", "/api/auth/notices/{notice_id}/ack"): WRITE,
    # ADR 0052: answering a new way of signing in. "Yes" from a settled session of another way;
    # "This isn't my account" from the new way's own session, open on probation.
    ("POST", "/api/auth/identities/{identity_id}/confirm"): RECENT_WRITE,
    ("POST", "/api/auth/identities/{identity_id}/not-mine"): WRITE,
}

# ADR 0052: the writes open to a session made through a new way of signing in, on probation.
# Every other write is refused with new_sign_in_method, and so are PROBATION_REFUSED_READS; every
# other GET and HEAD is open. A new route is refused until it is added here (an allow-list).
PROBATION_OPEN = frozenset({
    ("PUT", "/api/books/{book_id}/position"),
    ("PUT", "/api/books/{book_id}/read-page"),
    ("PUT", "/api/books/{book_id}/read-frontier"),
    ("PUT", "/api/books/{book_id}/read-chapters"),          # "I've read this" only
    *(("POST", f"/api/books/{{book_id}}/{kind}") for kind in ("highlights", "annotations",
                                                              "bookmarks")),
    ("PUT", "/api/books/{book_id}/preferences"),
    ("POST", "/api/books"),
    ("POST", "/api/classics/{classic_id}"),
    # ADR 0059: bringing in a history and linking a title to the reader's own copy add, and can
    # be undone; forgetting it stays shut on probation.
    ("POST", "/api/history/upload"),
    ("PUT", "/api/history/{entry_id}/book"),
    ("POST", "/api/books/{book_id}/ask/stream"),
    ("POST", "/api/books/{book_id}/ingest/retry"),
    ("POST", "/api/reader/ask/stream"),
    ("POST", "/api/books/{book_id}/answer-passage"),
    ("POST", "/api/books/{book_id}/reminder"),
    ("POST", "/api/books/{book_id}/character/{entity_id}/last-scene"),
    # ADR 0063: the encounter history and the name search read, as the last scene does.
    ("POST", "/api/books/{book_id}/character/{entity_id}/encounters"),
    ("POST", "/api/books/{book_id}/mentions"),
    ("POST", "/api/books/{book_id}/atlas"),  # read only, editing stays shut
    ("POST", "/api/books/{book_id}/earlier/{entity_id}"),   # read only as well (ADR 0065)
    ("PUT", "/api/consent/ai"),                              # "no" only, never "yes"
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/identities/{identity_id}/not-mine"),  # its own way only
    # ADR 0054: "Yes, that's mine" (only a session waiting for "Welcome back" may say it, and
    # such a session is on probation until its link is accepted).
    ("POST", "/api/auth/entry/accept"),
    # ADR 0058: money already taken is never refused: a purchase the store vouches for is
    # recorded whatever the session's standing (it gives the account a plan and takes nothing).
    ("POST", "/api/billing/store/purchases"),
})
PROBATION_REFUSED_READS = frozenset({("GET", "/api/account/export"), ("GET", "/api/history/export")})
# The open writes that check the session in their body, or take the any-state bearer dependency,
# instead of taking the open dependency.
PROBATION_OPEN_IN_BODY = frozenset({("POST", "/api/auth/logout"),
                                    ("POST", "/api/auth/entry/accept"),
                                    ("POST", "/api/billing/store/purchases")})

# The only routes that change state without the credential dependencies, each reviewed (S3). A
# write declared PUBLIC must be one of these (it takes no session at all); a write declared
# ANY_STATE_WRITE checks write_allowed in its body (logout, keep).
REVIEWED_PUBLIC_WRITES = frozenset({
    ("POST", "/api/billing/polar"),          # Polar's signature, no session
    ("POST", "/api/auth/native/demo"),        # random pass for the pre-provisioned demo identity only
    ("POST", "/api/auth/native/start"),       # writes nothing
    ("POST", "/api/auth/native/session"),     # a signed attempt and an ID token
    ("POST", "/api/auth/native/create"),      # a single-use ticket bound to the install
    ("POST", "/api/auth/pending-sign-in/cancel"),  # same origin; drops this browser's ticket
    ("POST", "/api/auth/create"),             # same origin; this browser's create ticket only
})
REVIEWED_ANY_STATE_WRITES = frozenset({("POST", "/api/auth/logout"), ("POST", "/api/account/keep"),
                                       ("POST", "/api/auth/entry/accept")})
SAFE_METHODS = frozenset({"GET", "HEAD"})

# The dependency that decides each policy; the most specific one found in a route's tree wins.
_DECIDING = (
    (COOKIE_ONLY, (tenant_api._cookie_csrf_owner,)),
    (BEARER_ONLY, (tenant_api._bearer_owner,)),
    (BEARER_ANY_STATE, (tenant_api._bearer_owner_any_state,)),
    (RECENT_BEARER, (tenant_api._recent_bearer_owner,)),
    (RECENT_WRITE, (tenant_api._recent_writer_owner,)),
    (WRITE_RECENT, (tenant_api._recent_bearer_writer_owner,)),
    (WRITE, (tenant_api._writer_owner, tenant_api._probation_open_writer_owner)),
    (READ, (tenant_api._owner,)),
)
_CREDENTIAL_DEPENDENCIES = {call for _policy, calls in _DECIDING for call in calls}


def _api_routes(app):
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route
        for inner in getattr(getattr(route, "original_router", None), "routes", ()):
            if isinstance(inner, APIRoute):
                yield inner


def _calls(route: APIRoute) -> set:
    found, stack = set(), [route.dependant]
    while stack:
        dependant = stack.pop()
        found.add(dependant.call)
        stack.extend(dependant.dependencies)
    return found


def _decided(route: APIRoute) -> str | None:
    calls = _calls(route)
    for policy, deciding in _DECIDING:
        if calls & set(deciding):
            return policy
    return None


class Sessions:
    """Sessions by digest, found only for the kinds asked for, as the real repository finds
    them (the SQL filter on client_kind)."""

    def __init__(self) -> None:
        self.rows: dict[bytes, Principal] = {}
        self.revoked: list[bytes] = []

    def add(self, kind: str, *, csrf: str | None = None, recent: bool = True,
            erase_after: datetime | None = None, probation: datetime | bool = False,
            entry_pending: bool = False) -> str:
        token = new_token()
        self.rows[digest_token(token)] = Principal(
            owner_id=uuid.uuid4(), session_id=uuid.uuid4(), display_name="Made Up",
            email=None, csrf_digest=digest_token(csrf or new_token()),
            expires_at=NOW + timedelta(days=1), erase_after=erase_after, client_kind=kind,
            authenticated_at=NOW - timedelta(seconds=30 if recent else 3600),
            identity_id=uuid.uuid4(), probation=probation is not False,
            probation_until=probation if isinstance(probation, datetime) else None,
            entry_pending=entry_pending)
        return token

    async def check_runtime_role(self) -> None:
        return None

    async def remove_expired_links(self, **_unused):
        return 0

    async def session_ended_reason(self, **_unused):
        return None

    async def authenticate_session(self, *, session_digest, now, idle_ttl, client_kinds=("web",)):
        principal = self.rows.get(session_digest)
        if principal is None or principal.client_kind not in client_kinds:
            return None
        return principal

    # ADR 0057: every hosted account's session carries its notices and setting.
    async def auto_link(self, *, owner_id):
        return "unasked", None

    async def notices(self, *, owner_id, session_id=None, identity_id=None):
        return []

    async def account_methods(self, *, owner_id, methods=frozenset()):
        return ["google"]

    async def revoke_session(self, *, session_digest, now, client_kinds=("web",)):
        principal = self.rows.get(session_digest)
        if principal is None or principal.client_kind not in client_kinds:
            return False
        self.revoked.append(session_digest)
        return True


class Tenant:
    async def check_runtime_role(self) -> None:
        return None

    async def consume_request_limit(self, owner_id) -> None:
        return None


def _settings(**overrides) -> Settings:
    values = dict(
        _env_file=None, deployment_mode="hosted",
        hosted_auth_dsn=NOWHERE, hosted_tenant_dsn=NOWHERE, hosted_billing_dsn=NOWHERE,
        oidc_issuer="https://idp.example/", oidc_client_id="made-up-web-client",
        oidc_client_secret="not-a-real-secret",
        oidc_redirect_uri="https://reader.example/api/auth/callback",
        trusted_hosts="reader.example", classics_enabled=False,
        hosted_history_import=True, **POLAR, **NATIVE, **STORES)
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def hosted():
    sessions = Sessions()
    app = create_app(_settings(), auth_repository=sessions, tenant_repository=Tenant(),
                     oidc_client=object(), auth_clock=lambda: NOW,
                     object_storage=SimpleNamespace(close=lambda: None), store_clients={})
    with TestClient(app, base_url="https://reader.example",
                    raise_server_exceptions=False) as client:
        csrf = new_token()
        yield SimpleNamespace(
            client=client, app=app, sessions=sessions, csrf=csrf,
            web=sessions.add("web", csrf=csrf),
            ios=sessions.add("ios"),
            stale_ios=sessions.add("ios", recent=False),
            android=sessions.add("android"))


def _path(template: str) -> str:
    return (template.replace("{book_id}", str(uuid.uuid4()))
            .replace("{mark_id}", str(uuid.uuid4()))
            .replace("{entity_id}", str(uuid.uuid4()))
            .replace("{public_id}", str(uuid.uuid4()))
            .replace("{identity_id}", str(uuid.uuid4()))
            .replace("{session_id}", str(uuid.uuid4()))
            .replace("{notice_id}", str(uuid.uuid4()))
            .replace("{classic_id}", "0"))


def _send(hosted, method: str, template: str, *, cookie: str | None = None,
          csrf: bool = False, bearer: str | None = None, client_header: str | None = IOS):
    headers = {}
    if csrf:
        headers[CSRF_HEADER] = hosted.csrf
    if bearer is not None:
        headers["Authorization"] = "Bearer mth_" + bearer
        if client_header is not None:
            headers["X-Mothli-Client"] = client_header
    client = TestClient(hosted.app, base_url="https://reader.example",
                        raise_server_exceptions=False)
    if cookie is not None:
        client.cookies.set(SESSION_COOKIE, cookie, domain="reader.example", path="/")
    if csrf:
        client.cookies.set(CSRF_COOKIE, hosted.csrf, domain="reader.example", path="/")
    return client.request(method, _path(template), headers=headers)


def _detail(response) -> object:
    try:
        return response.json().get("detail")
    except ValueError:
        return None


def _session_routes():
    return sorted(key for key, policy in POLICY.items() if policy != PUBLIC)


# ---- the walk --------------------------------------------------------------------------------


def check_policy(app, policy: dict[tuple[str, str], str]) -> None:
    """The walk: every mounted route is declared, its dependencies decide what it declares, and
    a state-changing route is never a read and never PUBLIC or ANY_STATE_WRITE unless it is on a
    reviewed list. Raises AssertionError naming the route."""
    mounted = {(method, route.path): route for route in _api_routes(app)
               for method in route.methods}
    assert set(mounted) == set(policy), sorted(set(mounted) ^ set(policy))
    for key, route in mounted.items():
        declared, decided = policy[key], _decided(route)
        if declared in (PUBLIC, ANY_STATE_READ, ANY_STATE_WRITE):
            # No credential dependency: either no session at all, or one checked in the body.
            assert decided is None, (key, decided)
        else:
            assert decided == declared, (key, declared, decided)
        if key[0] in SAFE_METHODS:
            assert declared != ANY_STATE_WRITE, key
            continue
        # A write is never reachable through a read's policy (no CSRF there), and a write with
        # no credential dependency is one somebody reviewed.
        assert declared not in (READ, ANY_STATE_READ), key
        if declared == PUBLIC:
            assert key in REVIEWED_PUBLIC_WRITES, key
        if declared == ANY_STATE_WRITE:
            assert key in REVIEWED_ANY_STATE_WRITES, key


def test_every_mounted_route_has_exactly_one_declared_policy_and_its_dependencies_match(
        hosted) -> None:
    check_policy(hosted.app, POLICY)


def _app_with(route_path: str, method: str, handler):
    """The hosted app with one extra route, as a later change might add it."""
    app = create_app(_settings(), auth_repository=Sessions(), tenant_repository=Tenant(),
                     oidc_client=object(), auth_clock=lambda: NOW,
                     object_storage=SimpleNamespace(close=lambda: None), store_clients={})
    app.add_api_route(route_path, handler, methods=[method])
    return app


async def _rename_without_csrf(request: Request):
    """An unsafe route: it reads the session in its body and writes with no CSRF check."""
    session = await authenticated_session(request)
    if session is None:
        raise HTTPException(401)
    return {"renamed": True}


@pytest.mark.parametrize("label", [PUBLIC, ANY_STATE_READ, ANY_STATE_WRITE, READ])
def test_an_unsafe_new_write_fails_the_walk_whatever_it_is_labelled(label) -> None:
    """The probe (S3): a new POST that reads the cookie session and skips CSRF cannot be made to
    pass by declaring it a read, any-state, or public."""
    app = _app_with("/api/account/rename", "POST", _rename_without_csrf)
    with pytest.raises(AssertionError):
        check_policy(app, {**POLICY, ("POST", "/api/account/rename"): label})
    # And it really is unsafe: a cookie without its CSRF token gets through.
    sessions = Sessions()
    app = create_app(_settings(), auth_repository=sessions, tenant_repository=Tenant(),
                     oidc_client=object(), auth_clock=lambda: NOW,
                     object_storage=SimpleNamespace(close=lambda: None), store_clients={})
    app.add_api_route("/api/account/rename", _rename_without_csrf, methods=["POST"])
    with TestClient(app, base_url="https://reader.example") as client:
        client.cookies.set(SESSION_COOKIE, sessions.add("web"), domain="reader.example", path="/")
        assert client.post("/api/account/rename").status_code == 200


def test_the_reviewed_lists_hold_only_routes_that_exist_and_are_declared_so() -> None:
    for key in REVIEWED_PUBLIC_WRITES:
        assert POLICY[key] == PUBLIC, key
    for key in REVIEWED_ANY_STATE_WRITES:
        assert POLICY[key] == ANY_STATE_WRITE, key


def test_the_cookie_only_routes_are_polars_four_writes_and_the_app_only_one_is_the_stores(
        hosted) -> None:
    assert {key for key, policy in POLICY.items() if policy == COOKIE_ONLY} == {
        ("POST", "/api/billing/checkout"), ("POST", "/api/billing/cancel"),
        ("POST", "/api/billing/keep"), ("POST", "/api/billing/portal")}
    # ADR 0058: the one route for the apps alone is recording a store purchase, open in any
    # account state; no route takes the plain bearer-only dependency yet. The one other route a
    # cookie is refused is the apps' step of adding a way to sign in (ADR 0051; the web adds one
    # through its own sign-in return).
    assert not {key for key, policy in POLICY.items() if policy == BEARER_ONLY}
    assert {key for key, policy in POLICY.items() if policy == BEARER_ANY_STATE} == {
        ("POST", "/api/billing/store/purchases")}
    assert {key for key, policy in POLICY.items() if policy == RECENT_BEARER} == {
        ("POST", "/api/auth/identities/verify")}
    # The old name is gone, so nothing can copy it by accident; and no CORS is ever added.
    assert not hasattr(tenant_api, "_csrf_owner")
    assert not [m for m in hosted.app.user_middleware if "CORS" in getattr(m.cls, "__name__", "")]


# ---- the requests ----------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "template"), [
    key for key, policy in sorted(POLICY.items())
    if policy == PUBLIC and key[1].startswith("/api/") and key != ("GET", "/api/health/ready")])
def test_a_public_route_answers_a_signed_in_cookie_exactly_as_no_cookie(
        hosted, method, template) -> None:
    """S3: a PUBLIC route never reads a session, so a valid cookie (without its CSRF token)
    changes nothing. (The public pages outside /api/ only look at whether a cookie is there, to
    serve the app instead of the page; readiness is a database probe.)"""
    path = _path(template)
    plain = TestClient(hosted.app, base_url="https://reader.example",
                       raise_server_exceptions=False)
    signed_in = TestClient(hosted.app, base_url="https://reader.example",
                           raise_server_exceptions=False)
    signed_in.cookies.set(SESSION_COOKIE, hosted.web, domain="reader.example", path="/")
    one, two = plain.request(method, path), signed_in.request(method, path)
    assert (one.status_code, one.content) == (two.status_code, two.content), (method, path)


# ---- probation (ADR 0052) --------------------------------------------------------------------


def test_probation_is_an_allow_list_that_names_only_routes_that_exist_and_write(hosted) -> None:
    """The open list names real writes; every route taking the open dependency is on it, and
    every write on it takes the open dependency (or checks the session in its body)."""
    assert PROBATION_OPEN <= set(POLICY)
    assert not {key for key in PROBATION_OPEN if key[0] in SAFE_METHODS}
    mounted = {(method, route.path): route for route in _api_routes(hosted.app)
               for method in route.methods}
    taking_open = {key for key, route in mounted.items()
                   if tenant_api._probation_open_writer_owner in _calls(route)}
    assert taking_open == PROBATION_OPEN - PROBATION_OPEN_IN_BODY


def _probation_refused(response) -> bool:
    detail = _detail(response)
    return response.status_code == 403 and isinstance(detail, dict) \
        and detail.get("code") == "new_sign_in_method"


@pytest.mark.parametrize(("method", "template"), _session_routes())
@pytest.mark.parametrize("credential", ["cookie", "bearer"])
def test_a_session_on_probation_is_refused_everywhere_but_the_open_list(
        hosted, method, template, credential) -> None:
    """R1, R3: a session made through a new way of signing in, on the web as in the apps, is
    refused every write not on the open list (every delete, every edit, keep, export, billing,
    the ways and sessions routes), and nothing on the list or any other read."""
    until = NOW + timedelta(days=3)
    if credential == "cookie":
        csrf = new_token()
        token = hosted.sessions.add("web", csrf=csrf, probation=until)
        hosted.csrf, kept = csrf, hosted.csrf
        try:
            response = _send(hosted, method, template, cookie=token, csrf=True)
        finally:
            hosted.csrf = kept
    else:
        token = hosted.sessions.add("ios", probation=until)
        response = _send(hosted, method, template, bearer=token)
    key = (method, template)
    if credential == "cookie" and POLICY[key] in (BEARER_ONLY, BEARER_ANY_STATE, RECENT_BEARER):
        return                                           # app_only first, as for any cookie
    if credential == "bearer" and POLICY[key] == COOKIE_ONLY:
        return                                           # web_only first, as for any bearer
    refused = key in PROBATION_REFUSED_READS or (
        method not in SAFE_METHODS and key not in PROBATION_OPEN)
    assert _probation_refused(response) == refused, (method, template, response.text)
    if refused:
        assert _detail(response) == {"code": "new_sign_in_method", "until": until.isoformat()}


@pytest.mark.parametrize(("template", "body"), [
    ("/api/consent/ai", {"version": 1, "decision": "granted"}),
    ("/api/books/{book_id}/read-chapters", {"atoms": [1], "read": False}),
])
def test_on_probation_the_open_routes_refuse_what_their_value_would_undo(
        hosted, template, body) -> None:
    """A "yes" to the AI companies is never given on probation, and "I haven't read this" is
    refused; a "no", and "I've read this", are not."""
    token = hosted.sessions.add("ios", probation=True)
    client = TestClient(hosted.app, base_url="https://reader.example",
                        raise_server_exceptions=False)
    headers = {"Authorization": "Bearer mth_" + token, "X-Mothli-Client": IOS}
    refused = client.put(_path(template), json=body, headers=headers)
    assert (refused.status_code, _detail(refused)) == (
        403, {"code": "new_sign_in_method", "until": None})
    other = dict(body, **({"decision": "declined"} if "decision" in body else {"read": True}))
    assert not _probation_refused(client.put(_path(template), json=other, headers=headers))


# ---- pending entry (ADR 0054) -------------------------------------------------------------


ENTRY_PENDING_OPEN = frozenset({
    ("GET", "/api/auth/session"),
    ("POST", "/api/auth/entry/accept"),
    ("POST", "/api/auth/identities/{identity_id}/not-mine"),
    ("POST", "/api/auth/logout"),
})


def test_the_open_list_while_entry_is_pending_is_the_servers() -> None:
    from app.hosted.auth.api import ENTRY_PENDING_ROUTES

    assert ENTRY_PENDING_ROUTES == ENTRY_PENDING_OPEN
    assert ENTRY_PENDING_OPEN <= set(POLICY)


@pytest.mark.parametrize(("method", "template"), _session_routes())
@pytest.mark.parametrize("credential", ["cookie", "bearer"])
def test_a_session_waiting_for_welcome_back_is_refused_everywhere_but_four_routes(
        hosted, method, template, credential) -> None:
    """X2: a real request, with a session an automatic link made, to every route that takes a
    session, by cookie and by bearer: entry_pending everywhere but the four, those that check
    the session in their own code (export, keep, the plan's ending, consent) included."""
    if credential == "cookie":
        csrf = new_token()
        token = hosted.sessions.add("web", csrf=csrf, entry_pending=True)
        hosted.csrf, kept = csrf, hosted.csrf
        try:
            response = _send(hosted, method, template, cookie=token, csrf=True)
        finally:
            hosted.csrf = kept
    else:
        token = hosted.sessions.add("ios", entry_pending=True)
        response = _send(hosted, method, template, bearer=token)
    refused = response.status_code == 403 and _detail(response) == {"code": "entry_pending"}
    assert refused == ((method, template) not in ENTRY_PENDING_OPEN), (
        method, template, response.status_code, response.text)


def test_the_sign_in_role_holds_exactly_the_identity_management_privileges_it_uses() -> None:
    """S6: removing a way to sign in, and the notices of each change, are granted with the code
    that does it (ADR 0051), and nothing more: the notices are never deleted by the sign-in role
    (they go with the account)."""
    from tests.hosted.test_deploy import load_roles

    privileges = load_roles().AUTH_TABLE_PRIVILEGES
    assert privileges["external_identities"] == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    assert privileges["identity_notices"] == {"SELECT", "INSERT", "UPDATE"}
    assert privileges["native_attempt_nonces"] == {"SELECT", "INSERT", "DELETE"}
    assert privileges["pending_identities"] == {"SELECT", "INSERT", "DELETE"}
    assert privileges["address_link_events"] == {"SELECT", "INSERT", "DELETE"}
    assert privileges["account_challenges"] == {"SELECT", "INSERT", "UPDATE", "DELETE"}
    assert privileges["identity_sweep"] == {"SELECT"}


@pytest.mark.parametrize(("method", "template"), _session_routes())
def test_no_credential_is_401_and_both_credentials_are_refused_as_ambiguous(
        hosted, method, template) -> None:
    assert _send(hosted, method, template).status_code == 401
    both = _send(hosted, method, template, cookie=hosted.web, csrf=True, bearer=hosted.ios)
    assert both.status_code == 401
    assert _detail(both) == {"code": "credentials_ambiguous"}


@pytest.mark.parametrize(("method", "template"), [
    key for key in _session_routes() if POLICY[key] in (WRITE, WRITE_RECENT, COOKIE_ONLY,
                                                        ANY_STATE_WRITE, RECENT_WRITE)])
def test_every_cookie_write_still_needs_its_csrf_token(hosted, method, template) -> None:
    """T4: the browser's protection is unchanged on every write it can make."""
    refused = _send(hosted, method, template, cookie=hosted.web)
    assert refused.status_code == 403
    assert _detail(refused) == "CSRF validation failed"
    allowed = _send(hosted, method, template, cookie=hosted.web, csrf=True)
    assert allowed.status_code not in (401, 403), (method, template, allowed.text)


@pytest.mark.parametrize(("method", "template"), [
    key for key in _session_routes() if POLICY[key] == COOKIE_ONLY])
def test_a_bearer_token_on_polars_routes_is_told_web_only(hosted, method, template) -> None:
    """T15 / SEC A1: a native token, stolen or not, can never check out, cancel, keep or open
    the Polar portal; the app is told which code, never "CSRF validation failed"."""
    for token, header in ((hosted.ios, IOS), (hosted.android, ANDROID)):
        refused = _send(hosted, method, template, bearer=token, client_header=header)
        assert refused.status_code == 403
        assert _detail(refused) == {"code": "web_only"}


@pytest.mark.parametrize(("method", "template"), [
    key for key in _session_routes() if POLICY[key] in (READ, WRITE, ANY_STATE_READ,
                                                        ANY_STATE_WRITE)])
def test_a_bearer_token_passes_every_route_that_accepts_both(hosted, method, template) -> None:
    response = _send(hosted, method, template, bearer=hosted.ios)
    assert response.status_code not in (401, 403), (method, template, response.text)


@pytest.mark.parametrize(("method", "template"), [
    key for key in _session_routes() if POLICY[key] in (RECENT_WRITE, RECENT_BEARER)])
def test_confirming_or_removing_a_way_to_sign_in_needs_recent_authentication(
        hosted, method, template) -> None:
    """ADR 0051: a session that has not signed in at the provider lately (a stolen token, a
    browser left signed in) is told to sign in again first, with either credential; a recent
    one gets past the check. A cookie on the apps' verify step is told app_only."""
    stale_web_csrf = new_token()
    stale_web = hosted.sessions.add("web", csrf=stale_web_csrf, recent=False)
    stale = _send(hosted, method, template, bearer=hosted.stale_ios)
    assert (stale.status_code, _detail(stale)) == (403, {"code": "reauth_required"})
    fresh = _send(hosted, method, template, bearer=hosted.ios)
    assert fresh.status_code not in (401, 403), fresh.text
    if POLICY[(method, template)] == RECENT_BEARER:
        cookie = _send(hosted, method, template, cookie=hosted.web, csrf=True)
        assert (cookie.status_code, _detail(cookie)) == (403, {"code": "app_only"})
        return
    hosted.csrf, kept = stale_web_csrf, hosted.csrf
    try:
        stale = _send(hosted, method, template, cookie=stale_web, csrf=True)
    finally:
        hosted.csrf = kept
    assert (stale.status_code, _detail(stale)) == (403, {"code": "reauth_required"})


@pytest.mark.parametrize(("method", "template"), [
    key for key in _session_routes() if POLICY[key] in (BEARER_ONLY, BEARER_ANY_STATE)])
def test_a_cookie_on_the_apps_own_routes_is_told_app_only(hosted, method, template) -> None:
    """ADR 0058: the browser can never record a store purchase, with its CSRF token or without;
    it is told which code. An app's token, of either platform, gets past the check (here to
    "not this route's body": none was sent, and no store is asked)."""
    for csrf in (False, True):
        refused = _send(hosted, method, template, cookie=hosted.web, csrf=csrf)
        assert (refused.status_code, _detail(refused)) == (403, {"code": "app_only"})
    for token, header in ((hosted.ios, IOS), (hosted.android, ANDROID)):
        allowed = _send(hosted, method, template, bearer=token, client_header=header)
        assert (allowed.status_code, _detail(allowed)) == (422, {"code": "request_invalid"})


def test_a_store_purchase_is_taken_from_an_app_in_any_account_state(hosted) -> None:
    """ADR 0058: money already taken is never refused for the account's state. A reader waiting
    to be erased, one on probation and an app build that is not recent all get past the check;
    a session waiting for "Welcome back" does not (no route but its four is open to it)."""
    path = "/api/billing/store/purchases"
    for token in (hosted.sessions.add("ios", erase_after=NOW + timedelta(days=31)),
                  hosted.sessions.add("ios", probation=NOW + timedelta(days=3)),
                  hosted.stale_ios):
        response = _send(hosted, "POST", path, bearer=token)
        assert (response.status_code, _detail(response)) == (422, {"code": "request_invalid"})
    pending = _send(hosted, "POST", path, bearer=hosted.sessions.add("ios", entry_pending=True))
    assert (pending.status_code, _detail(pending)) == (403, {"code": "entry_pending"})


def test_deleting_the_account_with_a_bearer_token_needs_recent_authentication(hosted) -> None:
    stale = _send(hosted, "POST", "/api/account/delete", bearer=hosted.stale_ios)
    assert (stale.status_code, _detail(stale)) == (403, {"code": "reauth_required"})
    fresh = _send(hosted, "POST", "/api/account/delete", bearer=hosted.ios)
    assert fresh.status_code not in (401, 403)


@pytest.mark.parametrize("credential", ["web_as_bearer", "native_as_cookie", "no_client_header",
                                        "other_platform", "malformed_header", "no_prefix"])
def test_a_token_of_one_kind_never_authenticates_as_another(hosted, credential) -> None:
    """T3: the kinds never cross, a bearer token needs its own platform's client header, and a
    malformed bearer never falls back to anything."""
    if credential == "web_as_bearer":
        response = _send(hosted, "GET", "/api/auth/session", bearer=hosted.web)
    elif credential == "native_as_cookie":
        response = _send(hosted, "GET", "/api/auth/session", cookie=hosted.ios)
    elif credential == "no_client_header":
        response = _send(hosted, "GET", "/api/auth/session", bearer=hosted.ios, client_header=None)
    elif credential == "other_platform":
        response = _send(hosted, "GET", "/api/auth/session", bearer=hosted.ios,
                         client_header=ANDROID)
    elif credential == "malformed_header":
        response = _send(hosted, "GET", "/api/auth/session", bearer=hosted.ios,
                         client_header="platform=ios; build=1")
    else:
        client = TestClient(hosted.app, base_url="https://reader.example")
        response = client.get("/api/auth/session", headers={
            "Authorization": "Bearer " + hosted.ios, "X-Mothli-Client": IOS})
    assert response.status_code == 401
    assert _send(hosted, "GET", "/api/auth/session", bearer=hosted.ios).status_code == 200
    assert _send(hosted, "GET", "/api/auth/session", cookie=hosted.web).status_code == 200


def test_a_reader_waiting_to_be_erased_gets_the_pending_refusal_with_a_bearer_token(
        hosted) -> None:
    erase_after = NOW + timedelta(days=31)
    waiting = hosted.sessions.add("ios", erase_after=erase_after)
    for method, template in _session_routes():
        if POLICY[(method, template)] in (ANY_STATE_READ, ANY_STATE_WRITE, BEARER_ANY_STATE):
            continue
        response = _send(hosted, method, template, bearer=waiting)
        assert response.status_code == 403, (method, template)
        assert _detail(response)["code"] == "account_pending_deletion", (method, template)
    # Keeping the account, signing out, the session and the plan's ending stay open to it.
    assert _send(hosted, "GET", "/api/auth/session", bearer=waiting).json()["erase_after"]
    assert _send(hosted, "POST", "/api/auth/logout", bearer=waiting).status_code == 204


def test_bearer_logout_revokes_only_that_native_session_and_sets_no_cookie(hosted) -> None:
    response = _send(hosted, "POST", "/api/auth/logout", bearer=hosted.android,
                     client_header=ANDROID)
    assert response.status_code == 204
    assert not response.headers.get_list("set-cookie")
    assert hosted.sessions.revoked == [digest_token(hosted.android)]


# ---- dark until configured --------------------------------------------------------------------


def test_without_the_native_client_nothing_native_exists_and_the_header_changes_nothing() -> None:
    sessions = Sessions()
    app = create_app(_settings(oidc_native_client_id=None, native_attempt_key=None),
                     auth_repository=sessions, tenant_repository=Tenant(), oidc_client=object(),
                     auth_clock=lambda: NOW, object_storage=SimpleNamespace(close=lambda: None), store_clients={})
    web = sessions.add("web")
    ios = sessions.add("ios")
    with TestClient(app, base_url="https://reader.example") as client:
        mounted = {route.path for route in _api_routes(app)}
        assert not {path for path in mounted if path.startswith("/api/auth/native")}
        assert "/api/client/config" not in mounted
        for path in ("/api/auth/native/start", "/api/auth/native/session",
                     "/api/auth/native/create", "/api/auth/native/demo"):
            assert client.post(path, json={}).status_code == 404
        assert client.get("/api/client/config").status_code == 404
        # An Authorization header is ignored as it always was: the cookie decides alone, and a
        # bearer token on its own is no session.
        client.cookies.set(SESSION_COOKIE, web, domain="reader.example", path="/")
        assert client.get("/api/auth/session", headers={
            "Authorization": "Bearer mth_" + ios, "X-Mothli-Client": IOS}).status_code == 200
        client.cookies.clear()
        assert client.get("/api/auth/session", headers={
            "Authorization": "Bearer mth_" + ios, "X-Mothli-Client": IOS}).status_code == 401
