"""Ways of signing in (ADR 0050) against a real PostgreSQL, through the real sign-in routes and the
signed stand-in sign-in service, with Google, Apple, email-code and database (``auth0|``)
subjects. Made-up identities only.

The break it catches: a valid ID token from a way of signing in the server has not opened
becoming an account or a session, on the web or in the apps, or leaving a row behind; a web
sign-in started for a method that is closed reaching the provider; an address's worth not
recorded, or not refreshed, at sign-in; or the account's name and email flipping to a later way
of signing in, or a name replaced by "Reader" or by an address.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.repository import (
    IdentityKnownError,
    InactiveUserError,
    PostgresAuthRepository,
)
from app.main import create_app
from tests.hosted import test_auth_postgres as web_gate
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_auth_postgres import (
    Clock,
    SignedOIDCProvider,
    UnusedObjectStorage,
    UnusedTenantRepository,
    _login,
)
from tests.hosted.test_native_auth_postgres import App, Native

pytestmark = pytest.mark.postgres

admin_dsn = web_gate.admin_dsn
database = web_gate.database
auth_dsn = web_gate.auth_dsn
roles = native_gate.roles


def _web(auth_dsn: str, **settings):
    clock = Clock()
    provider = SignedOIDCProvider(clock)
    app = create_app(web_gate._settings(auth_dsn, **settings),
                     oidc_http_transport=httpx.MockTransport(provider.handle), auth_clock=clock,
                     tenant_repository=UnusedTenantRepository(),
                     object_storage=UnusedObjectStorage())
    return app, provider, clock


def _rows(database: str, query: str, *args) -> list[tuple]:
    with psycopg.connect(database) as conn:
        return conn.execute(query, args).fetchall()


def _sign_in(client: TestClient, provider: SignedOIDCProvider, subject: str, **claims):
    provider.subject = subject
    provider.claim_overrides = claims
    client.cookies.clear()
    _query, callback = _login(client, provider)
    return callback


# ---- which ways of signing in are accepted ---------------------------------------------------------

@pytest.mark.parametrize("subject", ["apple|001.made-up", "email|made-up", "auth0|made-up",
                                     "github|made-up", "no-connection-made-up"])
def test_the_web_refuses_a_valid_token_from_a_way_it_has_not_opened(
        auth_dsn, database, caplog, subject) -> None:
    app, provider, _clock = _web(auth_dsn)
    with TestClient(app, base_url="https://reader.example") as client, \
            caplog.at_level(logging.WARNING):
        refused = _sign_in(client, provider, subject)
        # ADR 0053: the landing names the method's reason (not open here).
        assert (refused.status_code, refused.headers["location"]) == (303, "/?signin=not-open")
        assert client.get("/api/auth/session").status_code == 401
    assert _rows(database, "SELECT count(*) FROM users WHERE id NOT IN (SELECT account_id FROM notes_account)")[0][0] == 0
    assert _rows(database, "SELECT count(*) FROM sessions")[0][0] == 0
    assert "sign-in return failed: method closed" in caplog.messages
    assert subject not in caplog.text


def test_the_web_accepts_google_today_and_each_way_once_it_is_opened(auth_dsn, database) -> None:
    app, provider, _clock = _web(auth_dsn, sign_in_methods="google,apple,email")
    with TestClient(app, base_url="https://reader.example") as client:
        for subject in ("google-oauth2|made-up", "apple|001.made-up", "email|made-up"):
            assert _sign_in(client, provider, subject).headers["location"] == "/"
            assert client.get("/api/auth/session").status_code == 200
        # The provider's database connection is never a way in, whatever is open.
        assert _sign_in(client, provider, "auth0|made-up").headers["location"] == \
            "/?signin=not-open"
    assert _rows(database, "SELECT count(*) FROM users WHERE id NOT IN (SELECT account_id FROM notes_account)")[0][0] == 3


def test_login_names_the_connection_of_an_open_method_and_only_an_open_one(
        auth_dsn, database) -> None:
    app, provider, _clock = _web(auth_dsn, sign_in_methods="google,email")
    with TestClient(app, base_url="https://reader.example") as client:
        plain = client.get("/api/auth/login", follow_redirects=False)
        # ADR 0053: without a method, Google, so the provider's own page never lists a way
        # that is enabled there but not open here.
        assert parse_qs(urlsplit(plain.headers["location"]).query)["connection"] == [
            "google-oauth2"]
        for method, connection in (("google", "google-oauth2"), ("email", "email")):
            started = client.get("/api/auth/login", params={"method": method},
                                 follow_redirects=False)
            assert started.status_code == 302
            query = provider.observe_authorization_url(started.headers["location"])
            assert query["connection"] == connection
        before = _rows(database, "SELECT count(*) FROM oidc_login_attempts")[0][0]
        closed = client.get("/api/auth/login", params={"method": "apple"}, follow_redirects=False)
        assert (closed.status_code, closed.headers["location"]) == (303, "/?signin=not-open")
        assert _rows(database, "SELECT count(*) FROM oidc_login_attempts")[0][0] == before
        assert client.get("/api/auth/login", params={"method": "password"},
                          follow_redirects=False).status_code == 422


@pytest.fixture()
def native(database: str, roles, tmp_path):
    app = App(database, roles, tmp_path, sign_in_methods="google")
    with app.client():
        yield app


def test_the_apps_are_told_method_closed_and_nothing_is_recorded(native: App, database) -> None:
    phone = Native(native)
    for subject in ("apple|001.made-up", "email|made-up", "auth0|made-up"):
        refused = phone.sign_in(subject)
        assert (refused.status_code, refused.json()) == (
            403, {"detail": {"code": "method_closed", "reason": "not_open"}}), subject
    assert _rows(database, "SELECT count(*) FROM native_attempt_nonces")[0][0] == 0
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0
    assert _rows(database, "SELECT count(*) FROM users WHERE id NOT IN (SELECT account_id FROM notes_account)")[0][0] == 0
    # Google is open: an unknown Google identity is offered an account as before.
    assert phone.sign_in("google-oauth2|made-up").json()["detail"]["code"] == "identity_unknown"


def test_a_create_ticket_from_a_method_closed_since_creates_nothing(
        database: str, roles, tmp_path) -> None:
    opened = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        phone = Native(opened)
        ticket = phone.sign_in("apple|001.made-up").json()["detail"]["create_ticket"]
    closed = App(database, roles, tmp_path, sign_in_methods="google")
    with closed.client():
        phone.app, phone.client = closed, closed.client()
        refused = phone.client.post("/api/auth/native/create",
                                    json={"create_ticket": ticket, "device_id": phone.device},
                                    headers={"X-Mothli-Client": phone.header})
    assert (refused.status_code, refused.json()) == (
        403, {"detail": {"code": "method_closed", "reason": "not_open"}})
    assert _rows(database, "SELECT count(*) FROM users WHERE id NOT IN (SELECT account_id FROM notes_account)")[0][0] == 0


# ---- what each identity's address is worth, at every sign-in ---------------------------------------

@pytest.mark.parametrize(("subject", "claims", "normalized", "strength"), [
    ("google-oauth2|g1", {"email": "Reader@GMail.com"}, "reader@gmail.com", "strong"),
    ("google-oauth2|g2", {"email": "reader@googlemail.com"}, "reader@googlemail.com", "weak"),
    ("google-oauth2|g3", {"email": "reader@company.example"}, "reader@company.example", "weak"),
    ("google-oauth2|g4", {"email": "reader@gmail.com", "email_verified": False},
     "reader@gmail.com", "none"),
    ("apple|a1", {"email": "reader@icloud.com", "email_verified": "true"},
     "reader@icloud.com", "strong"),
    ("apple|a2", {"email": "reader@gmail.com", "email_verified": "true"},
     "reader@gmail.com", "weak"),
    ("apple|a3", {"email": "x7@privaterelay.appleid.com", "email_verified": "true",
                  "is_private_email": "true"}, "x7@privaterelay.appleid.com", "none"),
    ("email|e1", {"email": "someone@company.example"}, "someone@company.example", "strong"),
    ("email|e2", {"email": "jö@company.example"}, None, "none"),
])
def test_each_identity_records_its_address_and_its_worth(
        auth_dsn, database, subject, claims, normalized, strength) -> None:
    app, provider, clock = _web(auth_dsn, sign_in_methods="google,apple,email")
    with TestClient(app, base_url="https://reader.example") as client:
        assert _sign_in(client, provider, subject, **claims).headers["location"] == "/"
    assert _rows(database, "SELECT email_normalized, email_strength, email_checked_at"
                           " FROM external_identities WHERE subject = %s", subject) == [
        (normalized, strength, clock.value)]


def test_the_worth_is_refreshed_at_every_sign_in(auth_dsn, database) -> None:
    app, provider, clock = _web(auth_dsn)
    with TestClient(app, base_url="https://reader.example") as client:
        _sign_in(client, provider, "google-oauth2|g", email="reader@gmail.com")
        clock.value += timedelta(days=3)
        _sign_in(client, provider, "google-oauth2|g", email="reader@company.example")
    assert _rows(database, "SELECT email_normalized, email_strength, email_checked_at"
                           " FROM external_identities") == [
        ("reader@company.example", "weak", clock.value)]


# ---- the profile rule -------------------------------------------------------------------------------

def _owner(client: TestClient) -> uuid.UUID:
    return uuid.UUID(client.get("/api/auth/session").json()["user"]["id"])


def _profile(database: str, owner: uuid.UUID) -> tuple:
    return _rows(database, "SELECT display_name, email FROM users WHERE id = %s", owner)[0]


def test_the_account_shows_its_earliest_identitys_name_and_email(auth_dsn, database) -> None:
    """A later way of signing in (its own Apple relay address, its own or no name) never changes
    what the account shows; the earliest one keeps updating it."""
    app, provider, clock = _web(auth_dsn, sign_in_methods="google,apple")
    with TestClient(app, base_url="https://reader.example") as client:
        _sign_in(client, provider, "google-oauth2|first", name="Ada Reader",
                 email="ada@gmail.com")
        owner = _owner(client)
    # A second way of signing in for the same account, added later (as adding one will).
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_at)"
                     " VALUES (%s, %s, 'apple|second', %s)",
                     (owner, web_gate.ISSUER, clock.value + timedelta(minutes=1)))
    clock.value += timedelta(hours=1)
    with TestClient(app, base_url="https://reader.example") as client:
        _sign_in(client, provider, "apple|second", name="Someone Else",
                 email="x7@privaterelay.appleid.com", email_verified="true")
        assert _owner(client) == owner
        assert _profile(database, owner) == ("Ada Reader", "ada@gmail.com")
        # The earliest identity still updates them, as every sign-in did before.
        _sign_in(client, provider, "google-oauth2|first", name="Ada R. Reader",
                 email="ada.reader@gmail.com")
        assert _profile(database, owner) == ("Ada R. Reader", "ada.reader@gmail.com")
    # The later identity's own row still records its own address.
    assert _rows(database, "SELECT email, email_strength FROM external_identities"
                           " WHERE subject = 'apple|second'") == [
        ("x7@privaterelay.appleid.com", "none")]


def test_a_name_is_kept_when_a_later_token_carries_none_and_is_never_an_address(
        auth_dsn, database) -> None:
    """Apple sends the name on the first authorization only."""
    app, provider, _clock = _web(auth_dsn, sign_in_methods="google,apple")
    with TestClient(app, base_url="https://reader.example") as client:
        _sign_in(client, provider, "apple|named", name="Ada Reader", email="ada@icloud.com",
                 email_verified="true")
        owner = _owner(client)
        _sign_in(client, provider, "apple|named", name=None, email="ada@icloud.com",
                 email_verified="true")
        assert _profile(database, owner) == ("Ada Reader", "ada@icloud.com")
        _sign_in(client, provider, "apple|named", name="ada@icloud.com", email="ada@icloud.com")
        assert _profile(database, owner)[0] == "Ada Reader"
        # A new account whose token names nobody is "Reader", never its address or its subject.
        _sign_in(client, provider, "apple|nameless", name=None, email="x7@icloud.com")
        assert _profile(database, _owner(client)) == ("Reader", "x7@icloud.com")


# ---- the identity a session was made through ----------------------------------------------------

def test_a_web_session_carries_the_identity_it_was_made_through(auth_dsn, database) -> None:
    """As the apps' sessions do: for a new account and for a known identity alike."""
    app, provider, _clock = _web(auth_dsn)
    with TestClient(app, base_url="https://reader.example") as client:
        for _ in range(2):          # created, then known
            assert _sign_in(client, provider, "google-oauth2|carried").headers["location"] == "/"
    rows = _rows(database, "SELECT s.identity_id = e.id, s.revoked_at IS NULL FROM sessions AS s"
                           " JOIN external_identities AS e ON e.owner_id = s.owner_id"
                           " ORDER BY s.created_at")
    assert [carried for carried, _live in rows] == [True, True]


def test_an_identity_gone_before_its_session_is_refused_as_an_inactive_account(
        auth_dsn, monkeypatch) -> None:
    """An erasure racing a sign-in: no 500, and never a session without its identity; the web
    callback turns the refusal into "sign in again"."""
    async def gone(self, conn, claims, *, now, create, only_new=False):
        return None, None

    monkeypatch.setattr(PostgresAuthRepository, "_resolve", gone)
    repository = PostgresAuthRepository(auth_dsn)
    claims = IdentityClaims(issuer=web_gate.ISSUER, subject="google-oauth2|gone",
                            display_name="Reader", email=None, email_verified=False)
    with pytest.raises(InactiveUserError):
        asyncio.run(repository.resolve_identity(claims, now=datetime.now(UTC)))
    # A create ticket's account that cannot be made is refused too ("sign in again", ADR 0054):
    # never a session without its identity.
    with pytest.raises(IdentityKnownError):
        asyncio.run(repository.create_identity_account(claims, now=datetime.now(UTC)))


def test_the_apps_are_greeted_with_the_accounts_name_and_address(native: App) -> None:
    """A returning Apple reader's token carries no name: the app is told the account's, exactly
    as /api/auth/session tells it, never "Reader"."""
    native.web("google-oauth2|made-up-greet")
    phone = Native(native)
    signed_in = phone.sign_in("google-oauth2|made-up-greet", name=None)
    assert signed_in.status_code == 200, signed_in.text
    user = signed_in.json()["user"]
    assert user["display_name"] == "Test Reader"
    assert user == phone.request("GET", "/api/auth/session").json()["user"]
