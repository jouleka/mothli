"""Native sign-in and bearer sessions against a real PostgreSQL (ADR 0047, R2 and R3).

Readers sign in on the web through the signed stand-in sign-in service, and in the apps by posting
an ID token that service signed for the native client. The real routes, roles (the deployment's
own sign-in grants, a tenant role without BYPASSRLS), migrations and storage. Made-up data only.

Each test names the attack it resists (auth-billing-security-review.md, auth-and-api.md 3.8).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import uuid
import zipfile
from datetime import timedelta

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from psycopg import conninfo, sql

from app.config import Settings
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, SIGN_IN_AGAIN
from app.hosted.auth.repository import AuthConfigurationError, PostgresAuthRepository
from app.hosted.auth.tokens import digest_token
from app.hosted.migrations import apply_migrations
from app.hosted.storage import EPUB_MEDIA_TYPE
from app.hosted.tenant.grants import tenant_function_grants, tenant_grants
from app.main import create_app
from tests.api._epub import epub_ncx
from tests.hosted.test_account_deletion_postgres import INVENTORY, PENDING, _role, _rows
from tests.hosted.test_auth_postgres import (
    CLIENT_ID,
    CLIENT_SECRET,
    ISSUER,
    REDIRECT_URI,
    Clock,
    SignedOIDCProvider,
    _login,
)
from tests.hosted.test_deploy import load_roles

pytestmark = pytest.mark.postgres

NATIVE_ID = "made-up-native-client"
ATTEMPT_KEY = base64.b64encode(b"n" * 32).decode("ascii")
IOS = "platform=ios; version=1.0.0; build=1"
ANDROID = "platform=android; version=1.0.0; build=1"


@pytest.fixture(scope="module")
def admin_dsn() -> str:
    import os

    dsn = os.environ.get("TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("TEST_POSTGRES_DSN is required for the real PostgreSQL suite")
    return dsn


@pytest.fixture()
def database(admin_dsn: str):
    name = f"native_{uuid.uuid4().hex}"
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = conninfo.make_conninfo(admin_dsn, dbname=name)
    apply_migrations(dsn)
    try:
        yield dsn
    finally:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()", (name,))
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


class CountingProvider(SignedOIDCProvider):
    """The stand-in sign-in service, also counting every request made to it."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock)
        self.requests: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        return super().handle(request)


def _settings(auth_dsn: str, tenant_dsn: str, tmp_path, **overrides) -> Settings:
    values = dict(
        _env_file=None, deployment_mode="hosted", hosted_auth_dsn=auth_dsn,
        hosted_tenant_dsn=tenant_dsn, oidc_issuer=ISSUER, oidc_client_id=CLIENT_ID,
        oidc_client_secret=CLIENT_SECRET, oidc_redirect_uri=REDIRECT_URI,
        trusted_hosts="reader.example", hosted_storage_backend="filesystem",
        hosted_storage_filesystem_root=str(tmp_path / "objects"),
        hosted_storage_filesystem_key=base64.b64encode(b"t" * 32).decode("ascii"),
        session_absolute_ttl_seconds=3600, session_idle_ttl_seconds=3000,
        oidc_native_client_id=NATIVE_ID, native_attempt_key=ATTEMPT_KEY,
        native_session_absolute_ttl_seconds=3600, native_session_idle_ttl_seconds=600,
        # Apple open too: these tests sign in new identities as Apple ones (ADR 0050 refuses a
        # way of signing in the server has not opened; test_sign_in_methods_postgres.py).
        sign_in_methods="google,apple", classics_enabled=False)
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def roles(database: str, admin_dsn: str):
    """The sign-in role exactly as the deployment grants it, and a tenant role under RLS."""
    auth_tables = sorted((table, tuple(sorted(privileges)))
                         for table, privileges in load_roles().AUTH_TABLE_PRIVILEGES.items())
    with (
        _role(admin_dsn, database, bypass=True, tables=auth_tables) as auth_dsn,
        _role(admin_dsn, database, bypass=False, tables=tenant_grants(),
              functions=tenant_function_grants()) as tenant_dsn,
    ):
        yield auth_dsn, tenant_dsn


class App:
    def __init__(self, database: str, roles, tmp_path, **overrides) -> None:
        auth_dsn, tenant_dsn = roles
        self.database = database
        self.clock = Clock()
        self.provider = CountingProvider(self.clock)
        self.settings = _settings(auth_dsn, tenant_dsn, tmp_path, **overrides)
        self.app = create_app(self.settings,
                              oidc_http_transport=httpx.MockTransport(self.provider.handle),
                              auth_clock=self.clock)

    def client(self) -> TestClient:
        return TestClient(self.app, base_url="https://reader.example")

    def web(self, subject: str, client: TestClient | None = None) -> TestClient:
        client = client or self.client()
        self.provider.subject = subject
        self.provider.email = f"{subject}@example.test"
        _query, callback = _login(client, self.provider)
        assert callback.status_code == 303 and callback.headers["location"] != SIGN_IN_AGAIN
        return client

    def id_token(self, *, subject: str, nonce: str | None, key: RSAKey | None = None,
                 **overrides) -> str:
        now = int(self.clock().timestamp())
        claims = {"iss": ISSUER, "sub": subject, "aud": NATIVE_ID, "exp": now + 300,
                  "iat": now, "auth_time": now, "nonce": nonce, "name": "Made-up Reader",
                  "email": f"{subject}@example.test", "email_verified": True}
        claims.update(overrides)
        claims = {name: value for name, value in claims.items() if value is not None}
        signer = key or self.provider.key
        return jwt.encode({"alg": "RS256", "kid": signer.kid}, claims, signer)


class Native:
    """One app install: no cookies ever, its own install id, its platform's header."""

    def __init__(self, app: App, platform: str = "ios", header: str | None = None) -> None:
        self.app = app
        self.platform = platform
        self.header = header or (IOS if platform == "ios" else ANDROID)
        self.device = str(uuid.uuid4())
        self.client = app.client()
        self.token: str | None = None

    def start(self, *, step_up: bool = False) -> dict:
        body = {"platform": self.platform, "intent": "sign_in"}
        if step_up:
            body["max_age"] = 0
        response = self.client.post("/api/auth/native/start", json=body,
                                    headers={"X-Mothli-Client": self.header})
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["cache-control"]
        return response.json()

    def post_session(self, started: dict, id_token: str, **headers):
        return self.client.post(
            "/api/auth/native/session",
            json={"attempt": started["attempt"], "id_token": id_token, "device_id": self.device},
            headers={"X-Mothli-Client": self.header, **headers})

    def sign_in(self, subject: str, *, step_up: bool = False, **overrides):
        started = self.start(step_up=step_up)
        response = self.post_session(
            started, self.app.id_token(subject=subject, nonce=started["nonce"], **overrides))
        if response.status_code == 200:
            self.token = response.json()["token"]
        return response

    def headers(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": "Bearer " + (token or self.token), "X-Mothli-Client": self.header}

    def request(self, method: str, path: str, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        return self.client.request(method, path, headers=headers, **kwargs)


@pytest.fixture()
def hosted(database: str, roles, tmp_path):
    app = App(database, roles, tmp_path)
    with app.client():
        yield app


def _count(database: str, query: str, *args) -> int:
    with psycopg.connect(database) as conn:
        return conn.execute(query, args).fetchone()[0]


def _upload(send, title: str) -> str:
    payload = epub_ncx([("one.xhtml", "Chapter I", "Chapter I", "Made-up words. " * 30)],
                       title=title, author="Nobody")
    response = send("POST", "/api/books",
                    files={"file": ("book.epub", payload, EPUB_MEDIA_TYPE)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---- sign-in -----------------------------------------------------------------------------------


def test_a_native_sign_in_with_the_web_readers_identity_reaches_the_same_account(
        hosted: App) -> None:
    """SEC B8: one issuer string, so the same (issuer, sub) on the web and in the app is one
    account; and the session is stored as a digest, of its own kind, with the install id."""
    web = hosted.web("google-oauth2|made-up-1")
    owner = web.get("/api/auth/session").json()["user"]["id"]
    app = Native(hosted)
    signed_in = app.sign_in("google-oauth2|made-up-1")
    assert signed_in.status_code == 200, signed_in.text
    body = signed_in.json()
    assert body["user"]["id"] == owner
    assert re.fullmatch(r"mth_[A-Za-z0-9_-]{43}", body["token"])
    assert body["idle_ttl_seconds"] == 600
    assert "no-store" in signed_in.headers["cache-control"]
    assert not signed_in.headers.get_list("set-cookie")
    raw = body["token"].removeprefix("mth_")
    with psycopg.connect(hosted.database) as conn:
        kind, device, identity, authenticated_at, digest, expires = conn.execute(
            "SELECT client_kind, device_id, identity_id, authenticated_at, session_digest, "
            "expires_at FROM sessions WHERE owner_id = %s AND client_kind <> 'web'",
            (owner,)).fetchone()
        identity_owner = conn.execute(
            "SELECT owner_id FROM external_identities WHERE id = %s", (identity,)).fetchone()[0]
        audit = conn.execute(
            "SELECT action, metadata FROM audit_events WHERE owner_id = %s ORDER BY occurred_at",
            (owner,)).fetchall()
        everything = conn.execute("SELECT * FROM sessions").fetchall()
    assert (kind, str(device), str(identity_owner)) == ("ios", app.device, owner)
    assert authenticated_at == hosted.clock()
    assert bytes(digest) == digest_token(raw)
    assert raw not in repr(everything) and raw.encode() not in repr(everything).encode()
    assert expires == hosted.clock() + timedelta(seconds=3600)
    assert audit == [("session.login", {}), ("session.login", {"reason_code": "ios"})]
    # Both sessions stand side by side; each reads the same account.
    assert app.request("GET", "/api/auth/session").json()["user"]["id"] == owner
    assert web.get("/api/auth/session").status_code == 200


def test_a_bearer_write_needs_no_csrf_token_and_a_cookie_write_still_does(hosted: App) -> None:
    """T4: bearer writes on routes that take both; the browser's CSRF check is unchanged."""
    web = hosted.web("google-oauth2|made-up-2")
    app = Native(hosted)
    assert app.sign_in("google-oauth2|made-up-2").status_code == 200
    book = _upload(app.request, "Made-up book")
    preferences = {"font_size": "book", "line_height": "comfortable", "measure": "balanced",
                   "theme": "paper", "margins": "balanced", "typeface": "publisher"}
    assert app.request("PUT", f"/api/books/{book}/preferences", json=preferences
                       ).status_code == 200
    assert web.put(f"/api/books/{book}/preferences", json=preferences).status_code == 403
    assert web.put(f"/api/books/{book}/preferences", json=preferences,
                   headers={CSRF_HEADER: web.cookies.get(CSRF_COOKIE)}).status_code == 200
    assert [item["id"] for item in web.get("/api/books").json()] == [book]


def test_a_replayed_nonce_is_refused_and_leaves_one_session(hosted: App, caplog) -> None:
    """T5: one attempt, one session. The same ID token again, or a fresh token carrying the
    same nonce, is refused once the first has been used."""
    caplog.set_level(logging.DEBUG)
    hosted.web("google-oauth2|made-up-3")
    app = Native(hosted)
    started = app.start()
    token = hosted.id_token(subject="google-oauth2|made-up-3", nonce=started["nonce"])
    assert app.post_session(started, token).status_code == 200
    for again in (token, hosted.id_token(subject="google-oauth2|made-up-3",
                                         nonce=started["nonce"], iat=int(hosted.clock()
                                                                         .timestamp()) - 1)):
        replay = app.post_session(started, again)
        assert (replay.status_code, replay.json()) == (401, {"detail": {"code": "sign_in_failed"}})
    assert _count(hosted.database, "SELECT count(*) FROM sessions WHERE client_kind = 'ios'") == 1
    assert _count(hosted.database, "SELECT count(*) FROM native_attempt_nonces") == 1
    assert "native sign-in refused: nonce already used" in caplog.text


@pytest.mark.parametrize(("overrides", "label"), [
    ({"aud": CLIENT_ID}, "a token issued to the web client"),
    ({"aud": [NATIVE_ID, CLIENT_ID]}, "two audiences without azp"),
    ({"azp": CLIENT_ID}, "azp naming the web client"),
    ({"iss": "https://login.example.test/"}, "the custom-domain issuer"),
    ({"iat": "early"}, "issued before the attempt"),
    ({"nonce": "x" * 43}, "another attempt's nonce"),
    ({"exp": 1}, "expired"),
    ({"signature": "forged"}, "a forged signature"),
])
def test_an_id_token_failing_any_check_makes_no_row_anywhere(hosted: App, overrides,
                                                             label) -> None:
    """T5/T6/SEC B8: every refusal is the same 401, and none leaves a nonce, a session, an
    identity or an account behind (rows exist only for real sign-ins)."""
    hosted.web("google-oauth2|made-up-4")
    before = {table: _count(hosted.database, f"SELECT count(*) FROM {table}")  # noqa: S608
              for table in ("sessions", "native_attempt_nonces", "pending_identities", "users",
                            "external_identities")}
    app = Native(hosted)
    hosted.clock.value += timedelta(minutes=5)
    started = app.start()
    claims = dict(overrides)
    key = None
    if claims.pop("signature", None):
        key = RSAKey.generate_key(auto_kid=True)
    if claims.get("iat") == "early":
        claims["iat"] = int(hosted.clock().timestamp()) - 120
        claims["auth_time"] = claims["iat"]
    nonce = claims.pop("nonce", started["nonce"])
    token = hosted.id_token(subject="google-oauth2|made-up-4", nonce=nonce, key=key, **claims)
    refused = app.post_session(started, token)
    assert (refused.status_code, refused.json()) == (401, {"detail": {"code": "sign_in_failed"}}), label
    after = {table: _count(hosted.database, f"SELECT count(*) FROM {table}")  # noqa: S608
             for table in before}
    assert after == before, label


def test_a_native_token_is_refused_at_the_web_callback(hosted: App) -> None:
    """T6, the other way: a code exchange answered with a token for the native client."""
    hosted.provider.claim_overrides = {"aud": NATIVE_ID}
    client = hosted.client()
    _query, callback = _login(client, hosted.provider)
    assert (callback.status_code, callback.headers["location"]) == (303, SIGN_IN_AGAIN)
    assert client.get("/api/auth/session").status_code == 401


def test_the_unauthenticated_routes_write_nothing_and_ask_the_provider_nothing_when_forged(
        hosted: App) -> None:
    """SEC N3/N8, T10: starting a sign-in writes no row; a forged attempt or a missing header is
    refused before the ID token is looked at, so it costs the provider nothing; bodies are capped
    before they are parsed. (Per-address limits are the edge's: the runbook's Cloudflare rule.)"""
    tables = ("sessions", "native_attempt_nonces", "pending_identities", "oidc_login_attempts",
              "users", "audit_events")
    before = {table: _count(hosted.database, f"SELECT count(*) FROM {table}")  # noqa: S608
              for table in tables}
    app = Native(hosted)
    for _ in range(50):
        app.start()
    started = app.start()
    token = hosted.id_token(subject="google-oauth2|nobody", nonce=started["nonce"])
    forged = started["attempt"][:-1] + ("A" if started["attempt"][-1] != "A" else "B")
    for _ in range(50):
        assert app.post_session({"attempt": forged}, token).status_code == 401
        assert app.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": app.device}
        ).status_code == 401  # no client header
    assert hosted.provider.requests == []
    assert {table: _count(hosted.database, f"SELECT count(*) FROM {table}")  # noqa: S608
            for table in tables} == before
    huge = app.client.post("/api/auth/native/session", content=b"{" + b" " * (81 * 1024),
                           headers={"X-Mothli-Client": IOS, "Content-Type": "application/json"})
    assert huge.status_code == 413
    assert app.client.post("/api/auth/native/start", content=b" " * (9 * 1024),
                           headers={"Content-Type": "application/json"}).status_code == 413
    # Adding a way to sign in (ADR 0051) starts only from a signed-in app: without its session
    # it is refused before anything is signed.
    assert app.client.post("/api/auth/native/start", json={
        "platform": "ios", "intent": "add_identity"}).status_code == 401
    for bad in ({"platform": "web", "intent": "sign_in"}, {"platform": "ios"},
                {"platform": "ios", "intent": "link"},
                {"platform": "ios", "intent": "sign_in", "extra": 1}):
        assert app.client.post("/api/auth/native/start", json=bad).status_code == 422


# ---- one credential, kinds that never cross ----------------------------------------------------


def test_a_cookie_and_a_bearer_token_together_are_refused_and_kinds_never_cross(
        hosted: App) -> None:
    """T3, SEC N9."""
    web = hosted.web("google-oauth2|made-up-5")
    app = Native(hosted)
    assert app.sign_in("google-oauth2|made-up-5").status_code == 200
    both = web.get("/api/books", headers=app.headers())
    assert (both.status_code, both.json()) == (401, {"detail": {"code": "credentials_ambiguous"}})
    both = web.post("/api/auth/native/session", json={}, headers=app.headers())
    assert both.json() == {"detail": {"code": "credentials_ambiguous"}}
    # The web token as a bearer token, and the native token as the cookie.
    cookie = web.cookies.get(SESSION_COOKIE)
    assert app.client.get("/api/auth/session",
                          headers=app.headers("mth_" + cookie)).status_code == 401
    stray = hosted.client()
    stray.cookies.set(SESSION_COOKIE, app.token.removeprefix("mth_"), domain="reader.example",
                      path="/")
    assert stray.get("/api/auth/session").status_code == 401
    # An iOS token presented as Android's.
    assert app.client.get("/api/auth/session", headers={
        "Authorization": "Bearer " + app.token, "X-Mothli-Client": ANDROID}).status_code == 401
    # Nothing was revoked by any of that.
    assert app.request("GET", "/api/auth/session").status_code == 200
    assert web.get("/api/auth/session").status_code == 200


# ---- revocation and expiry --------------------------------------------------------------------


def test_signing_out_in_the_app_ends_only_that_session(hosted: App) -> None:
    web = hosted.web("google-oauth2|made-up-6")
    phone, tablet = Native(hosted), Native(hosted, "android")
    assert phone.sign_in("google-oauth2|made-up-6").status_code == 200
    assert tablet.sign_in("google-oauth2|made-up-6").status_code == 200
    out = phone.request("POST", "/api/auth/logout")
    assert out.status_code == 204 and not out.headers.get_list("set-cookie")
    assert phone.request("GET", "/api/auth/session").status_code == 401
    assert tablet.request("GET", "/api/auth/session").status_code == 200
    assert web.get("/api/auth/session").status_code == 200
    with psycopg.connect(hosted.database) as conn:
        actions = [row[0] for row in conn.execute(
            "SELECT action FROM audit_events WHERE action = 'session.logout'").fetchall()]
    assert actions == ["session.logout"]


def test_a_new_native_sign_in_revokes_the_token_it_presents(hosted: App) -> None:
    """Session fixation: each sign-in mints a new token; one presented with it is ended."""
    app = Native(hosted)
    hosted.web("google-oauth2|made-up-7")
    assert app.sign_in("google-oauth2|made-up-7").status_code == 200
    old = app.token
    started = app.start()
    again = app.post_session(started, hosted.id_token(subject="google-oauth2|made-up-7",
                                                      nonce=started["nonce"]),
                             Authorization="Bearer " + old)
    assert again.status_code == 200
    assert app.client.get("/api/auth/session", headers=app.headers(old)).status_code == 401
    assert app.client.get("/api/auth/session", headers=app.headers(again.json()["token"])
                          ).status_code == 200


def test_a_token_of_another_account_presented_with_a_sign_in_is_ignored_not_ended(
        hosted: App) -> None:
    """A sign-in to account B that presents account A's token (an app bug, or a token copied
    from elsewhere) must not sign A out: only the same account's presented token is ended."""
    hosted.web("google-oauth2|made-up-a")
    hosted.web("google-oauth2|made-up-b")
    first, second = Native(hosted), Native(hosted)
    assert first.sign_in("google-oauth2|made-up-a").status_code == 200
    token_a = first.token
    started = second.start()
    signed_in = second.post_session(started, hosted.id_token(subject="google-oauth2|made-up-b",
                                                             nonce=started["nonce"]),
                                    Authorization="Bearer " + token_a)
    assert signed_in.status_code == 200
    owners = {name: first.client.get("/api/auth/session", headers=first.headers(token)).json()
              ["user"]["id"] for name, token in (("a", token_a), ("b", signed_in.json()["token"]))}
    assert owners["a"] != owners["b"]
    assert _count(hosted.database, "SELECT count(*) FROM sessions WHERE revoked_at IS NULL "
                  "AND client_kind = 'ios'") == 2


def test_native_sessions_expire_when_idle_and_at_their_absolute_life(hosted: App) -> None:
    hosted.web("google-oauth2|made-up-8")
    idle, busy = Native(hosted), Native(hosted)
    assert idle.sign_in("google-oauth2|made-up-8").status_code == 200
    assert busy.sign_in("google-oauth2|made-up-8").status_code == 200
    for _ in range(6):
        hosted.clock.value += timedelta(seconds=599)
        assert busy.request("GET", "/api/auth/session").status_code == 200
    assert idle.request("GET", "/api/auth/session").status_code == 401
    hosted.clock.value += timedelta(seconds=3600 - 6 * 599)
    assert busy.request("GET", "/api/auth/session").status_code == 401


# ---- deletion and the pending-deletion gate --------------------------------------------------


def test_deleting_from_the_app_needs_a_recent_sign_in_and_signs_out_every_device(
        hosted: App) -> None:
    """T1/T12, SEC A3: a token taken from a phone cannot delete the account; a fresh sign-in
    can, and then no session of the account, web or native, signs in anything."""
    web = hosted.web("google-oauth2|made-up-9")
    owner = uuid.UUID(web.get("/api/auth/session").json()["user"]["id"])
    phone, tablet = Native(hosted), Native(hosted, "android")
    assert phone.sign_in("google-oauth2|made-up-9").status_code == 200
    assert tablet.sign_in("google-oauth2|made-up-9").status_code == 200
    # Eleven minutes on, both devices in use all along (idle is ten minutes here): no longer a
    # recent sign-in.
    for minutes in (5, 6):
        hosted.clock.value += timedelta(minutes=minutes)
        for device in (phone, tablet):
            assert device.request("GET", "/api/auth/session").status_code == 200
    stale = phone.request("POST", "/api/account/delete")
    assert (stale.status_code, stale.json()) == (403, {"detail": {"code": "reauth_required"}})
    assert _user_status(hosted, owner) == "active"
    assert phone.sign_in("google-oauth2|made-up-9", step_up=True).status_code == 200
    deleted = phone.request("POST", "/api/account/delete")
    assert deleted.status_code == 200, deleted.text
    assert _user_status(hosted, owner) == "deleting"
    assert _count(hosted.database, "SELECT count(*) FROM sessions WHERE owner_id = %s "
                  "AND revoked_at IS NULL", owner) == 0
    for device in (phone, tablet):
        assert device.request("GET", "/api/auth/session").status_code == 401
    assert web.get("/api/auth/session").status_code == 401


def test_a_reader_waiting_to_be_erased_gets_only_the_pending_refusal_with_a_bearer_token(
        hosted: App) -> None:
    """SEC B13, ADR 0041 part 8: every inventoried route answers a bearer session of a deleting
    account with the one refusal; the copy, keeping the account and signing out stay open, and
    a bearer token keeps the account without a CSRF token."""
    web = hosted.web("google-oauth2|made-up-10")
    owner = uuid.UUID(web.get("/api/auth/session").json()["user"]["id"])
    book = _upload(lambda method, path, **kw: web.request(
        method, path, headers={CSRF_HEADER: web.cookies.get(CSRF_COOKIE)}, **kw), "Made up")
    assert web.post("/api/account/delete",
                    headers={CSRF_HEADER: web.cookies.get(CSRF_COOKIE)}).status_code == 200
    app = Native(hosted)
    signed_in = app.sign_in("google-oauth2|made-up-10")
    assert signed_in.status_code == 200
    session = app.request("GET", "/api/auth/session").json()
    erase_after = session["erase_after"]
    with psycopg.connect(hosted.database) as conn:
        before = _rows(conn, owner, leave_out={"sessions", "audit_events", "external_identities",
                                               "owner_request_windows"})
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    walked = 0
    for item in inventory["enabled"]:
        if item["path"] in ("/api/account/keep", "/api/account/export"):
            continue
        path = re.sub(r"\{(\w+)\}", lambda m: book if m[1] == "book_id" else str(uuid.uuid4()),
                      item["path"])
        body = {} if item["method"] in {"POST", "PUT", "PATCH"} else None
        response = app.request(item["method"], path, json=body)
        assert response.status_code == 403, (item["method"], path, response.text)
        assert response.json()["detail"] == {"code": PENDING, "erase_after": erase_after}, path
        walked += 1
    assert walked == len(inventory["enabled"]) - 2
    with psycopg.connect(hosted.database) as conn:
        assert _rows(conn, owner, leave_out={"sessions", "audit_events", "external_identities",
                                             "owner_request_windows"}) == before
    copy = app.request("GET", "/api/account/export")
    assert copy.status_code == 200
    assert "shelf.json" in zipfile.ZipFile(io.BytesIO(copy.content)).namelist()
    assert app.request("POST", "/api/account/keep").status_code == 204
    assert _user_status(hosted, owner) == "active"
    assert app.request("GET", "/api/books").status_code == 200


def _user_status(hosted: App, owner: uuid.UUID) -> str:
    with psycopg.connect(hosted.database) as conn:
        return conn.execute("SELECT status FROM users WHERE id = %s", (owner,)).fetchone()[0]


# ---- an identity Mothli does not know ---------------------------------------------------------


def test_an_unknown_identity_can_only_create_a_new_account_once(hosted: App) -> None:
    """SEC A4/T8/T14: an unknown identity is never linked to anyone, by email or otherwise; its
    ticket creates one new account, once, within 15 minutes, and does nothing else."""
    web = hosted.web("google-oauth2|made-up-11")
    web_owner = web.get("/api/auth/session").json()["user"]["id"]
    accounts = _count(hosted.database, "SELECT count(*) FROM users")
    app = Native(hosted)
    unknown = app.sign_in("apple|made-up-11", email="google-oauth2|made-up-11@example.test")
    assert unknown.status_code == 409
    detail = unknown.json()["detail"]
    assert (detail["code"], detail["provider"]) == ("identity_unknown", "apple")
    ticket = detail["create_ticket"]
    assert _count(hosted.database, "SELECT count(*) FROM users") == accounts
    assert _count(hosted.database, "SELECT count(*) FROM sessions WHERE client_kind='ios'") == 0
    # The ticket is not a session, and only the create route takes it.
    assert app.client.get("/api/auth/session", headers=app.headers("mth_" + ticket)
                          ).status_code == 401
    created = app.client.post("/api/auth/native/create",
                              json={"create_ticket": ticket, "device_id": app.device},
                              headers={"X-Mothli-Client": IOS})
    assert created.status_code == 200, created.text
    new_owner = created.json()["user"]["id"]
    assert new_owner != web_owner
    with psycopg.connect(hosted.database) as conn:
        assert conn.execute("SELECT metadata FROM audit_events WHERE owner_id = %s",
                            (new_owner,)).fetchall() == [({"reason_code": "ios_created"},)]
    again = app.client.post("/api/auth/native/create",
                            json={"create_ticket": ticket, "device_id": app.device},
                            headers={"X-Mothli-Client": IOS})
    assert (again.status_code, again.json()) == (401, {"detail": {"code": "sign_in_failed"}})
    assert _count(hosted.database, "SELECT count(*) FROM users") == accounts + 1
    # The new account's identity now signs in directly; it was never "recent" from the ticket.
    assert app.sign_in("apple|made-up-11").json()["user"]["id"] == new_owner
    # A ticket left 15 minutes does nothing.
    late = Native(hosted)
    stale = late.sign_in("apple|made-up-12").json()["detail"]["create_ticket"]
    hosted.clock.value += timedelta(minutes=15, seconds=1)
    assert late.client.post("/api/auth/native/create",
                            json={"create_ticket": stale, "device_id": late.device},
                            headers={"X-Mothli-Client": IOS}).status_code == 401
    assert _count(hosted.database, "SELECT count(*) FROM users") == accounts + 1


# ---- row-level security on the new path ------------------------------------------------------


def test_a_native_reader_and_a_web_reader_see_only_their_own_books(hosted: App) -> None:
    """The owner comes from the bearer session alone and every read runs as the tenant role
    under RLS: a native reader cannot reach a web reader's book, nor the reverse."""
    web = hosted.web("google-oauth2|made-up-web")
    app = Native(hosted)
    unknown = app.sign_in("apple|made-up-native")
    ticket = unknown.json()["detail"]["create_ticket"]
    created = app.client.post("/api/auth/native/create",
                              json={"create_ticket": ticket, "device_id": app.device},
                              headers={"X-Mothli-Client": IOS})
    app.token = created.json()["token"]
    mine = _upload(app.request, "The app's book")
    theirs = _upload(lambda method, path, **kw: web.request(
        method, path, headers={CSRF_HEADER: web.cookies.get(CSRF_COOKIE)}, **kw), "The web's")
    assert [item["id"] for item in app.request("GET", "/api/books").json()] == [mine]
    assert [item["id"] for item in web.get("/api/books").json()] == [theirs]
    for path in (f"/api/books/{theirs}", f"/api/books/{theirs}/epub",
                 f"/api/books/{theirs}/position"):
        assert app.request("GET", path).status_code == 404, path
    assert web.get(f"/api/books/{mine}").status_code == 404
    assert app.request("DELETE", f"/api/books/{theirs}").status_code == 404
    assert [item["id"] for item in web.get("/api/books").json()] == [theirs]
    with psycopg.connect(hosted.database) as conn:
        bypass = conn.execute(
            "SELECT rolbypassrls FROM pg_roles WHERE rolname = %s",
            (conninfo.conninfo_to_dict(hosted.settings.hosted_tenant_dsn
                                       .get_secret_value())["user"],)).fetchone()[0]
    assert bypass is False


# ---- nothing secret in the log ----------------------------------------------------------------


def test_no_token_id_token_nonce_attempt_ticket_subject_or_email_is_ever_logged(
        hosted: App, caplog) -> None:
    """T2: through every native path, success and refusal, the log holds static lines only."""
    caplog.set_level(logging.DEBUG)
    secrets_seen: list[str] = []
    hosted.web("google-oauth2|made-up-log")
    app = Native(hosted)
    started = app.start()
    id_token = hosted.id_token(subject="google-oauth2|made-up-log", nonce=started["nonce"])
    ok = app.post_session(started, id_token)
    app.token = ok.json()["token"]
    secrets_seen += [started["attempt"], started["nonce"], id_token, app.token,
                     app.token.removeprefix("mth_"), "google-oauth2|made-up-log",
                     "made-up-log@example.test"]
    app.post_session(started, id_token)                             # replay
    app.post_session({"attempt": "x.y"}, id_token)                  # forged attempt
    other = app.start()
    app.post_session(other, hosted.id_token(subject="google-oauth2|made-up-log",
                                            nonce=other["nonce"], aud=CLIENT_ID))
    unknown = Native(hosted).sign_in("apple|made-up-log-2")
    ticket = unknown.json()["detail"]["create_ticket"]
    secrets_seen += [ticket, "apple|made-up-log-2"]
    app.client.post("/api/auth/native/create", json={"create_ticket": ticket[:-1] + "A",
                                                     "device_id": app.device},
                    headers={"X-Mothli-Client": IOS})
    app.request("GET", "/api/books")
    app.request("POST", "/api/auth/logout")
    app.request("GET", "/api/auth/session")
    logged = caplog.text
    assert "native sign-in refused" in logged
    for secret in secrets_seen:
        assert secret not in logged


# ---- the sign-in role ------------------------------------------------------------------------


def test_native_sign_in_refuses_to_start_without_its_grants(
        hosted: App, database: str, admin_dsn: str, tmp_path) -> None:
    """R2: the role lists move together. A sign-in role holding only the web's privileges starts
    a server with native sign-in off, and stops one with it on; extra rights anywhere else are
    refused either way."""
    import asyncio

    # (ADR 0051: the web's own privileges include managing ways to sign in and their notices.)
    web_only = [("users", ("SELECT", "INSERT", "UPDATE", "DELETE")),
                ("external_identities", ("SELECT", "INSERT", "UPDATE", "DELETE")),
                ("identity_notices", ("SELECT", "INSERT", "UPDATE")),
                ("address_link_events", ("SELECT", "INSERT", "DELETE")),
                ("account_challenges", ("SELECT", "INSERT", "UPDATE", "DELETE")),
                ("identity_sweep", ("SELECT",)),
                ("sessions", ("SELECT", "INSERT", "UPDATE")),
                ("oidc_login_attempts", ("SELECT", "INSERT", "DELETE")),
                ("audit_events", ("INSERT",))]
    with _role(admin_dsn, database, bypass=True, tables=web_only) as narrow:
        asyncio.run(PostgresAuthRepository(narrow).check_runtime_role())
        with pytest.raises(AuthConfigurationError):
            asyncio.run(PostgresAuthRepository(narrow, native_sign_in=True).check_runtime_role())
    granted = hosted.settings.hosted_auth_dsn.get_secret_value()
    asyncio.run(PostgresAuthRepository(granted, native_sign_in=True).check_runtime_role())
    asyncio.run(PostgresAuthRepository(granted).check_runtime_role())


# ---- recent authentication means a real one (S1) ----------------------------------------------


def _authenticated_at(hosted: App, token: str):
    with psycopg.connect(hosted.database) as conn:
        return conn.execute("SELECT authenticated_at FROM sessions WHERE session_digest = %s",
                            (digest_token(token.removeprefix("mth_")),)).fetchone()[0]


@pytest.mark.parametrize("auth_time", [None, "an hour ago"])
def test_a_silent_sign_in_is_never_recent_enough_to_delete(hosted: App, auth_time) -> None:
    """A sign-in through the provider's existing session (Auth0 sends no auth_time unless asked,
    or the old one) mints a brand-new ID token; that is not proof that the person is there."""
    hosted.web("google-oauth2|made-up-silent")
    app = Native(hosted)
    value = None if auth_time is None else int(hosted.clock().timestamp()) - 3600
    assert app.sign_in("google-oauth2|made-up-silent", auth_time=value).status_code == 200
    stored = _authenticated_at(hosted, app.token)
    assert stored is None if auth_time is None else stored < hosted.clock()
    refused = app.request("POST", "/api/account/delete")
    assert (refused.status_code, refused.json()) == (403, {"detail": {"code": "reauth_required"}})


@pytest.mark.parametrize(("auth_time", "accepted"), [
    (None, False), (-3600, False), (-120, False), (0, True)])
def test_a_step_up_needs_the_provider_to_say_the_person_just_authenticated(
        hosted: App, auth_time, accepted) -> None:
    hosted.web("google-oauth2|made-up-step")
    app = Native(hosted)
    value = None if auth_time is None else int(hosted.clock().timestamp()) + auth_time
    response = app.sign_in("google-oauth2|made-up-step", step_up=True, auth_time=value)
    if not accepted:
        assert (response.status_code, response.json()) == (
            401, {"detail": {"code": "sign_in_failed"}})
        assert _count(hosted.database,
                      "SELECT count(*) FROM sessions WHERE client_kind = 'ios'") == 0
        return
    assert response.status_code == 200
    assert _authenticated_at(hosted, app.token) == hosted.clock()
    assert app.request("POST", "/api/account/delete").status_code == 200


# ---- the create ticket is bound to its install (S5) -------------------------------------------


@pytest.mark.parametrize("presented_by", ["another install", "the other platform"])
def test_a_create_ticket_works_only_from_the_install_that_signed_in(
        hosted: App, presented_by) -> None:
    app = Native(hosted)
    ticket = app.sign_in("apple|made-up-bound").json()["detail"]["create_ticket"]
    accounts = _count(hosted.database, "SELECT count(*) FROM users")
    if presented_by == "another install":
        thief = Native(hosted)
    else:
        thief = Native(hosted, "android")
        thief.device = app.device
    stolen = thief.client.post("/api/auth/native/create",
                               json={"create_ticket": ticket, "device_id": thief.device},
                               headers={"X-Mothli-Client": thief.header})
    assert (stolen.status_code, stolen.json()) == (401, {"detail": {"code": "sign_in_failed"}})
    # Spent: not even the install it was issued to can use it now; it signs in again.
    late = app.client.post("/api/auth/native/create",
                           json={"create_ticket": ticket, "device_id": app.device},
                           headers={"X-Mothli-Client": IOS})
    assert late.status_code == 401
    assert _count(hosted.database, "SELECT count(*) FROM users") == accounts
    fresh = app.sign_in("apple|made-up-bound").json()["detail"]["create_ticket"]
    assert app.client.post("/api/auth/native/create",
                           json={"create_ticket": fresh, "device_id": app.device},
                           headers={"X-Mothli-Client": IOS}).status_code == 200


# ---- an old build can still delete (S4) -------------------------------------------------------


def test_an_old_build_can_sign_in_again_and_delete_but_nothing_else(
        database: str, roles, tmp_path) -> None:
    """App Store 5.1.1(v): a build below the minimum is told to update everywhere but where it
    signs in, signs out, deletes, keeps or copies the account."""
    hosted = App(database, roles, tmp_path, mobile_min_build_ios=10)
    with hosted.client():
        web = hosted.web("google-oauth2|made-up-old")
        owner = uuid.UUID(web.get("/api/auth/session").json()["user"]["id"])
        old = Native(hosted, header="platform=ios; version=0.9.0; build=9")
        assert old.sign_in("google-oauth2|made-up-old", auth_time=None).status_code == 200
        assert old.request("GET", "/api/books").status_code == 426
        assert old.request("GET", "/api/auth/session").status_code == 200
        assert old.request("POST", "/api/account/delete").json() == {
            "detail": {"code": "reauth_required"}}
        assert old.sign_in("google-oauth2|made-up-old", step_up=True).status_code == 200
        assert old.request("POST", "/api/account/delete").status_code == 200
        assert _user_status(hosted, owner) == "deleting"
        # Creating an account is not something an old build may do.
        assert old.client.post("/api/auth/native/create", json={},
                               headers={"X-Mothli-Client": old.header}).status_code == 426


def test_demo_pass_only_opens_the_provisioned_android_reader(database, roles, tmp_path, caplog):
    from app.hosted.auth.native import DEMO_READER

    code = uuid.uuid4().hex
    url = "/api/auth/native/demo"
    headers = {"X-Mothli-Client": ANDROID}
    data = {"passcode": code, "device_id": str(uuid.uuid4())}
    salt = uuid.uuid4().bytes
    verifier = salt + hashlib.pbkdf2_hmac("sha256", code.encode(), salt, 600_000)
    app = App(database, roles, tmp_path, android_demo_pass_hash=verifier.hex())
    with app.client() as client:
        assert client.get("/api/client/config").json()["android"]["demo_pass"] is True
        before = _count(database, "SELECT count(*) FROM users")
        assert client.post(url, headers=headers, json=data).status_code == 401
        assert _count(database, "SELECT count(*) FROM users") == before
        owner, _ = client.portal.call(
            lambda: app.app.state.auth_repository.create_identity_account(DEMO_READER, now=app.clock()))
        for extra, fields in [
            ({"X-Mothli-Client": IOS}, {}),
            ({"Authorization": "Bearer other"}, {}),
            ({"Cookie": SESSION_COOKIE + "=other"}, {}),
            ({}, {"owner_id": str(uuid.uuid4())}),
            ({}, {"passcode": uuid.uuid4().hex}),
            ({}, {"passcode": ""}),
        ]:
            denied = client.post(url, headers=headers | extra, json=data | fields)
            assert denied.status_code == 401 and code not in denied.text
        assert client.post(url, headers=headers, content=b"x" * 9000).status_code == 413
        assert _count(database, "SELECT count(*) FROM sessions") == 0
        response = client.post(url, headers=headers, json=data)
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        assert response.json()["user"]["id"] == str(owner)
        auth = headers | {"Authorization": "Bearer " + response.json()["token"]}
        assert client.get("/api/auth/session", headers=auth).json()["authenticated_at"] is None
        assert client.get("/api/books", headers=auth).status_code == 200
        assert client.post("/api/account/delete", headers=auth).status_code == 403
        assert client.post(url, headers=headers, json=data).json()["token"] != response.json()["token"]
        assert code not in caplog.text
    with App(database, roles, tmp_path).client() as disabled:
        assert disabled.post(url, headers=headers, json=data).status_code == 401
        assert disabled.get("/api/auth/session", headers=auth).status_code == 401
