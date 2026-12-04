"""Ways to sign in (ADR 0051) against a real PostgreSQL, through the real routes, the sign-in role
exactly as the deployment grants it, and the signed stand-in sign-in service. Made-up identities
only.

The break it catches: anything of it reachable with the default settings; a way of signing in
joining an account without a fresh sign-in from a recent session of that account and the
reader's confirmation from that same session; a way of signing in in two accounts, or a sixth
in one; the last way removed; a removed way's sessions surviving it; "sign out everywhere"
leaving a session or taking a way of signing in; a notice lost before it is acknowledged, or
one reader seeing or changing another's; the setting for connecting new ways automatically
saying anything but what applies; or two changes to one account interleaving past its locks.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, SIGN_IN_AGAIN
from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.repository import PostgresAuthRepository
from app.hosted.auth.tokens import digest_token, new_token
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_native_auth_postgres import App, Native

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def _link_ceremony(monkeypatch) -> None:
    """ADR 0057: this module tests the ceremony, reachable only with LINK_CEREMONY=on until it
    is deleted (test_plain_linking_postgres.py tests the default)."""
    monkeypatch.setenv("LINK_CEREMONY", "on")

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles

LINK_KEY = "bGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGxsbGw="  # 32 made-up bytes
WAYS_ROUTES = [
    ("GET", "/api/auth/identities"), ("POST", "/api/auth/identities/verify"),
    ("GET", "/api/auth/identities/pending"), ("POST", "/api/auth/identities/confirm"),
    ("POST", "/api/auth/identities/cancel"), ("PUT", "/api/auth/identities/auto-link"),
    ("POST", "/api/auth/identities/auto-link/seen"),
    ("DELETE", "/api/auth/identities/{id}"), ("GET", "/api/auth/sessions"),
    ("DELETE", "/api/auth/sessions/{id}"), ("POST", "/api/auth/sessions/revoke-all"),
    ("POST", "/api/auth/notices/{id}/ack"),
]


# ---- helpers ---------------------------------------------------------------------------------


def _rows(database: str, query: str, *args) -> list[tuple]:
    with psycopg.connect(database) as conn:
        return conn.execute(query, args).fetchall()


def _now(app: App) -> int:
    return int(app.clock().timestamp())


def _reader(app: App, subject: str, *, recent: bool = True,
            client: TestClient | None = None) -> TestClient:
    """A browser signed in with ``subject``; ``recent``: the provider said the person
    authenticated just now (else it said nothing, as a silent sign-in does)."""
    app.provider.claim_overrides = {"auth_time": _now(app)} if recent else {}
    try:
        return app.web(subject, client)
    finally:
        app.provider.claim_overrides = {}


def _csrf(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE)}


def _owner(client: TestClient) -> uuid.UUID:
    return uuid.UUID(client.get("/api/auth/session").json()["user"]["id"])


def _add_on_web(app: App, client: TestClient, method: str, subject: str, *,
                auth_time: int | None | str = "now", email: str | None = None):
    """``Add a way to sign in`` on the web up to the return: the start, then the provider's
    answer for ``subject``. The start's answer when it does not go to the provider. A second
    passes first, so the added way is later than the account's first."""
    app.clock.value += timedelta(seconds=1)
    started = client.get("/api/auth/login", params={"intent": "add_identity", "method": method},
                         follow_redirects=False)
    if started.status_code != 302:
        return started
    query = app.provider.observe_authorization_url(started.headers["location"])
    assert query["max_age"] == "0"
    app.provider.subject = subject
    app.provider.email = email or f"{subject.partition('|')[2]}@example.test"
    app.provider.claim_overrides = {} if auth_time is None else {
        "auth_time": _now(app) if auth_time == "now" else auth_time}
    try:
        return client.get("/api/auth/callback",
                          params={"state": query["state"], "code": "one-time-code"},
                          follow_redirects=False)
    finally:
        app.provider.claim_overrides = {}


def _start_adding(phone: Native):
    return phone.client.post("/api/auth/native/start",
                             json={"platform": phone.platform, "intent": "add_identity"},
                             headers=phone.headers())


def _add_on_phone(app: App, phone: Native, subject: str, **claims):
    app.clock.value += timedelta(seconds=1)
    started = _start_adding(phone)
    assert started.status_code == 200, started.text
    token = app.id_token(subject=subject, nonce=started.json()["nonce"], **claims)
    return phone.request("POST", "/api/auth/identities/verify",
                         json={"attempt": started.json()["attempt"], "id_token": token})


def _identities(database: str, owner) -> list[tuple]:
    return _rows(database, "SELECT subject, linked_via FROM external_identities"
                           " WHERE owner_id = %s ORDER BY linked_at, subject", owner)


def _audit(database: str, owner, action: str) -> list[dict]:
    return [row[0] for row in _rows(database, "SELECT metadata FROM audit_events"
                                              " WHERE owner_id = %s AND action = %s"
                                              " ORDER BY occurred_at", owner, action)]


def _notices(database: str, owner) -> list[tuple]:
    return _rows(database, "SELECT kind, provider, client_kind, acknowledged_at IS NOT NULL"
                           " FROM identity_notices WHERE owner_id = %s ORDER BY created_at",
                 owner)


@pytest.fixture()
def ways(database: str, roles, tmp_path):
    """Apple open to everyone: every account has Ways to sign in."""
    app = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with app.client():
        yield app


# ---- with the defaults, nothing ------------------------------------------------------------


def test_with_the_defaults_no_reader_has_ways_to_sign_in_and_the_session_is_unchanged(
        database: str, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods="google")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-default")
        session = web.get("/api/auth/session").json()
        assert not {"sign_in_methods", "notices", "auto_link"} & set(session)
        for method, template in WAYS_ROUTES:
            path = template.replace("{id}", str(uuid.uuid4()))
            body = {"state": "on"} if template.endswith("auto-link") else None
            if template.endswith("verify"):
                continue  # the apps' step: a cookie is told app_only before anything else
            response = web.request(method, path, json=body, headers=_csrf(web))
            assert (response.status_code, response.json()) == (
                404, {"detail": {"code": "ways_closed"}}), (method, path)
        phone = Native(app)
        assert phone.sign_in("google-oauth2|made-up-default").status_code == 200
        refused = _start_adding(phone)
        assert (refused.status_code, refused.json()) == (404, {"detail": {"code": "ways_closed"}})
        assert phone.request("POST", "/api/auth/identities/verify",
                             json={"attempt": "a.b", "id_token": "c"}).status_code == 404
        started = web.get("/api/auth/login", params={"intent": "add_identity",
                                                     "method": "google"},
                          follow_redirects=False)
        assert (started.status_code, started.headers["location"]) == (303, "/?ways=failed")
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0
    assert _rows(database, "SELECT count(*) FROM identity_notices")[0][0] == 0


# ---- adding on the web -------------------------------------------------------------------------


def test_the_web_adds_apple_after_a_fresh_sign_in_and_the_readers_confirmation(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-a")
    owner = _owner(web)
    returned = _add_on_web(ways, web, "apple", "apple|001.made-up-a",
                           email="x7abc@privaterelay.appleid.com")
    assert (returned.status_code, returned.headers["location"]) == (303, "/?ways=confirm")
    # The browser's session is the same one: nothing signed in or out.
    assert not [h for h in returned.headers.get_list("set-cookie") if SESSION_COOKIE in h]
    # Held, not joined.
    assert _identities(database, owner) == [("google-oauth2|made-up-a", "created")]
    pending = web.get("/api/auth/identities/pending")
    assert pending.status_code == 200
    body = pending.json()
    assert body["status"] == "pending"
    assert body["account"] == {"name": "Test Reader", "provider": "google-oauth2",
                               "email_hint": "g•••@example.test"}
    assert body["new_identity"] == {"provider": "apple",
                                    "email_hint": "x•••@privaterelay.appleid.com"}
    # The confirmation is a write: its CSRF token is needed.
    assert web.post("/api/auth/identities/confirm").status_code == 403
    confirmed = web.post("/api/auth/identities/confirm", headers=_csrf(web))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "added"
    assert confirmed.json()["identity"]["provider"] == "apple"
    assert _identities(database, owner) == [("google-oauth2|made-up-a", "created"),
                                            ("apple|001.made-up-a", "added")]
    assert _rows(database, "SELECT email_normalized, email_strength FROM external_identities"
                           " WHERE subject = 'apple|001.made-up-a'") == [
        ("x7abc@privaterelay.appleid.com", "none")]
    assert _audit(database, owner, "identity.link") == [{"reason_code": "added_apple_web"}]
    assert _notices(database, owner) == [("identity_added", "apple", "web", False)]
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0
    listed = web.get("/api/auth/identities").json()
    assert [(item["provider"], item["linked_via"], item["current"]) for item in listed] == [
        ("google-oauth2", "created", True), ("apple", "added", False)]
    # Every other device is told until the reader acknowledges it there; the session that made
    # the change, and any session of the way it added, can neither see nor clear it (S1).
    assert web.get("/api/auth/session").json()["notices"] == []
    other = _reader(ways, "google-oauth2|made-up-a", client=ways.client())
    notices = other.get("/api/auth/session").json()["notices"]
    assert [(n["kind"], n["provider"], n["client_kind"]) for n in notices] == [
        ("identity_added", "apple", "web")]
    own = web.post(f"/api/auth/notices/{notices[0]['id']}/ack", headers=_csrf(web))
    assert (own.status_code, own.json()) == (409, {"detail": {"code": "own_change"}})
    # And Apple now signs in to this account, and cannot clear the notice about itself either.
    apple = _reader(ways, "apple|001.made-up-a", client=ways.client())
    assert _owner(apple) == owner
    assert apple.get("/api/auth/session").json()["notices"] == []
    # (Its sessions are held until it is confirmed, ADR 0052.)
    assert apple.post(f"/api/auth/notices/{notices[0]['id']}/ack",
                      headers=_csrf(apple)).json() == {
        "detail": {"code": "new_sign_in_method", "until": None}}
    # A way the reader added is unconfirmed until another session of an older way says yes
    # (ADR 0052): its notice is answered, not acknowledged.
    assert other.post(f"/api/auth/notices/{notices[0]['id']}/ack",
                      headers=_csrf(other)).json() == {"detail": {"code": "answer_required"}}
    assert other.post(f"/api/auth/identities/{notices[0]['identity_id']}/confirm",
                      headers=_csrf(other)).json() == {"status": "confirmed"}
    assert other.get("/api/auth/session").json()["notices"] == []
    # A retry of the confirmation that succeeded says so (not "it has gone").
    assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json() == {
        "status": "already_linked"}


def test_the_web_needs_a_recent_session_and_a_step_up_proves_this_accounts_way(
        ways: App, database: str, caplog) -> None:
    web = _reader(ways, "google-oauth2|made-up-b", recent=False)
    owner = _owner(web)
    stale = _add_on_web(ways, web, "apple", "apple|001.made-up-b")
    assert (stale.status_code, stale.headers["location"]) == (303, "/?ways=reauth")
    assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json() == {
        "detail": {"code": "reauth_required"}}
    # The step-up: a fresh sign-in with a way already of this account.
    _reader(ways, "google-oauth2|made-up-other")
    started = web.get("/api/auth/login", params={"intent": "reauth", "method": "google"},
                      follow_redirects=False)
    query = ways.provider.observe_authorization_url(started.headers["location"])
    assert (query["max_age"], query["connection"]) == ("0", "google-oauth2")
    ways.provider.subject = "google-oauth2|made-up-other"   # someone else's way: refused
    ways.provider.claim_overrides = {"auth_time": _now(ways)}
    with caplog.at_level(logging.WARNING):
        other = web.get("/api/auth/callback", params={"state": query["state"], "code": "c"},
                        follow_redirects=False)
    assert (other.status_code, other.headers["location"]) == (303, SIGN_IN_AGAIN)
    assert "sign-in return failed: step-up for another account" in caplog.messages
    started = web.get("/api/auth/login", params={"intent": "reauth"}, follow_redirects=False)
    query = ways.provider.observe_authorization_url(started.headers["location"])
    ways.provider.subject = "google-oauth2|made-up-b"
    # A silent sign-in (an auth_time from before the attempt) is not a step-up.
    ways.provider.claim_overrides = {"auth_time": _now(ways) - 3600}
    silent = web.get("/api/auth/callback", params={"state": query["state"], "code": "c"},
                     follow_redirects=False)
    assert silent.headers["location"] == SIGN_IN_AGAIN
    started = web.get("/api/auth/login", params={"intent": "reauth"}, follow_redirects=False)
    query = ways.provider.observe_authorization_url(started.headers["location"])
    ways.provider.claim_overrides = {"auth_time": _now(ways)}
    fresh = web.get("/api/auth/callback", params={"state": query["state"], "code": "c"},
                    follow_redirects=False)
    ways.provider.claim_overrides = {}
    assert fresh.headers["location"] == "/"
    assert _owner(web) == owner
    assert web.get("/api/auth/session").json()["authenticated_at"] == ways.clock().isoformat()
    added = _add_on_web(ways, web, "apple", "apple|001.made-up-b")
    assert added.headers["location"] == "/?ways=confirm"
    # Ten minutes later the session is no longer recent: the confirmation needs a step-up again.
    ways.clock.value += timedelta(seconds=601)
    assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json() == {
        "detail": {"code": "reauth_required"}}
    assert _identities(database, owner) == [("google-oauth2|made-up-b", "created")]


def test_the_return_is_refused_when_the_browser_has_another_session_by_then(
        ways: App, database: str) -> None:
    """S4: someone who signs in on the same browser during another's "add a way" is never
    offered that person's identity for their own account."""
    web = _reader(ways, "google-oauth2|made-up-ret")
    started = web.get("/api/auth/login", params={"intent": "add_identity", "method": "apple"},
                      follow_redirects=False)
    query = ways.provider.observe_authorization_url(started.headers["location"])
    # Another person signs in on this browser before the provider answers: the browser now
    # holds their session.
    other = _reader(ways, "google-oauth2|made-up-ret-other", client=ways.client())
    ways.provider.nonce, ways.provider.challenge = query["nonce"], query["code_challenge"]
    web.cookies.set(SESSION_COOKIE, other.cookies.get(SESSION_COOKIE), domain="reader.example",
                    path="/")
    ways.provider.subject = "apple|001.ret"
    ways.provider.claim_overrides = {"auth_time": _now(ways)}
    try:
        returned = web.get("/api/auth/callback", params={"state": query["state"], "code": "c"},
                           follow_redirects=False)
    finally:
        ways.provider.claim_overrides = {}
    assert (returned.status_code, returned.headers["location"]) == (303, "/?ways=failed")
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


@pytest.mark.parametrize("auth_time", [None, "an hour ago"])
def test_adding_needs_the_provider_to_say_the_person_just_authenticated(
        ways: App, database: str, auth_time) -> None:
    web = _reader(ways, "google-oauth2|made-up-c")
    value = None if auth_time is None else _now(ways) - 3600
    refused = _add_on_web(ways, web, "apple", "apple|001.made-up-c", auth_time=value)
    assert (refused.status_code, refused.headers["location"]) == (303, "/?ways=failed")
    assert web.get("/api/auth/session").status_code == 200
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


def test_a_way_of_another_account_or_already_this_ones_is_never_held(
        ways: App, database: str) -> None:
    other = _reader(ways, "apple|001.made-up-taken")
    taken_by = _owner(other)
    web = _reader(ways, "google-oauth2|made-up-d")
    owner = _owner(web)
    in_use = _add_on_web(ways, web, "apple", "apple|001.made-up-taken")
    assert in_use.headers["location"] == "/?ways=in-use"
    already = _add_on_web(ways, web, "google", "google-oauth2|made-up-d")
    assert already.headers["location"] == "/?ways=already"
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0
    assert _identities(database, owner) == [("google-oauth2|made-up-d", "created")]
    assert _identities(database, taken_by) == [("apple|001.made-up-taken", "created")]
    assert web.get("/api/auth/identities/pending").json() == {
        "detail": {"code": "link_expired"}}


def test_a_way_closed_to_this_account_is_refused_at_the_start_and_at_the_return(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-e")
    closed = web.get("/api/auth/login", params={"intent": "add_identity", "method": "email"},
                     follow_redirects=False)
    assert (closed.status_code, closed.headers["location"]) == (303, "/?ways=closed")
    # The provider answered with another connection than the one asked for.
    returned = _add_on_web(ways, web, "apple", "email|made-up-e")
    assert returned.headers["location"] == "/?ways=closed"
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


def test_an_account_holds_five_ways_at_most(ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-f0")
    owner = _owner(web)
    with psycopg.connect(database) as conn:
        for n in range(1, 5):
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via)"
                         " VALUES (%s, %s, %s, 'added')", (owner, ISSUER, f"apple|00{n}.f"))
    assert _add_on_web(ways, web, "apple", "apple|009.f").headers["location"] == "/?ways=limit"
    assert len(_identities(database, owner)) == 5


def test_cancel_drops_the_held_way_and_a_new_attempt_replaces_it(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-g")
    owner = _owner(web)
    assert _add_on_web(ways, web, "apple", "apple|001.g1").headers["location"] == "/?ways=confirm"
    assert _add_on_web(ways, web, "apple", "apple|001.g2").headers["location"] == "/?ways=confirm"
    assert _rows(database, "SELECT subject FROM pending_identities") == [("apple|001.g2",)]
    assert web.post("/api/auth/identities/cancel", headers=_csrf(web)).status_code == 204
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0
    assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json() == {
        "detail": {"code": "link_expired"}}
    # A held way expires after 15 minutes.
    assert _add_on_web(ways, web, "apple", "apple|001.g3").headers["location"] == "/?ways=confirm"
    ways.clock.value += timedelta(minutes=15)
    assert web.get("/api/auth/identities/pending").json() == {
        "detail": {"code": "link_expired"}}
    assert _identities(database, owner) == [("google-oauth2|made-up-g", "created")]


def test_the_held_way_belongs_to_the_session_that_proved_it(ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-h")
    owner = _owner(web)
    assert _add_on_web(ways, web, "apple", "apple|001.h").headers["location"] == "/?ways=confirm"
    # Another recent session of the same account (another browser) cannot confirm it.
    second = _reader(ways, "google-oauth2|made-up-h", client=ways.client())
    assert second.get("/api/auth/identities/pending").status_code == 404
    assert second.post("/api/auth/identities/confirm", headers=_csrf(second)).status_code == 404
    phone = Native(ways)
    assert phone.sign_in("google-oauth2|made-up-h").status_code == 200
    assert phone.request("POST", "/api/auth/identities/confirm").status_code == 404
    assert _identities(database, owner) == [("google-oauth2|made-up-h", "created")]


# ---- adding in the apps --------------------------------------------------------------------------


def test_an_app_adds_apple_with_a_bound_fresh_attempt_and_the_readers_confirmation(
        ways: App, database: str, caplog) -> None:
    _reader(ways, "google-oauth2|made-up-i")
    phone = Native(ways)
    assert phone.sign_in("google-oauth2|made-up-i").status_code == 200
    owner = uuid.UUID(phone.request("GET", "/api/auth/session").json()["user"]["id"])
    verified = _add_on_phone(ways, phone, "apple|001.made-up-i")
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "pending"
    assert verified.json()["new_identity"]["provider"] == "apple"
    confirmed = phone.request("POST", "/api/auth/identities/confirm")
    assert confirmed.json()["status"] == "added"
    assert _audit(database, owner, "identity.link") == [{"reason_code": "added_apple_ios"}]
    assert _notices(database, owner) == [("identity_added", "apple", "ios", False)]
    # The added way signs this account in, in the app too.
    other = Native(ways, "android")
    signed = other.sign_in("apple|001.made-up-i")
    assert signed.json()["user"]["id"] == str(owner)
    # Again: already this account's.
    assert _add_on_phone(ways, phone, "apple|001.made-up-i").json() == {
        "status": "already_linked"}
    with caplog.at_level(logging.WARNING):
        # A sign-in attempt is not an add_identity attempt, and the other way round.
        sign_in = phone.start()
        token = ways.id_token(subject="apple|001.made-up-j", nonce=sign_in["nonce"])
        refused = phone.request("POST", "/api/auth/identities/verify",
                                json={"attempt": sign_in["attempt"], "id_token": token})
        assert refused.json() == {"detail": {"code": "verification_failed"}}
        adding = _start_adding(phone).json()
        token = ways.id_token(subject="google-oauth2|made-up-i", nonce=adding["nonce"])
        assert phone.post_session(adding, token).json() == {
            "detail": {"code": "sign_in_failed"}}
        # Another session's attempt, even of the same account on the same platform (S4: the
        # attempt names its session, and only that session may use it).
        twin = Native(ways)
        assert twin.sign_in("google-oauth2|made-up-i").status_code == 200
        theirs = _start_adding(twin).json()
        token = ways.id_token(subject="apple|001.made-up-k", nonce=theirs["nonce"])
        assert phone.request("POST", "/api/auth/identities/verify",
                             json={"attempt": theirs["attempt"], "id_token": token}).json() == {
            "detail": {"code": "verification_failed"}}
        # Once used, an attempt's nonce is spent.
        adding = _start_adding(phone).json()
        token = ways.id_token(subject="apple|001.made-up-l", nonce=adding["nonce"])
        body = {"attempt": adding["attempt"], "id_token": token}
        assert phone.request("POST", "/api/auth/identities/verify", json=body).json()[
            "status"] == "pending"
        assert phone.request("POST", "/api/auth/identities/verify", json=body).json() == {
            "detail": {"code": "verification_failed"}}
        # Not a fresh sign-in.
        stale = _add_on_phone(ways, phone, "apple|001.made-up-m", auth_time=_now(ways) - 3600)
        assert stale.json() == {"detail": {"code": "verification_failed"}}
    assert "adding a way to sign in refused: attempt" in caplog.messages
    assert "adding a way to sign in refused: id token" in caplog.messages
    assert "adding a way to sign in refused: nonce already used" in caplog.messages
    assert "made-up" not in caplog.text


def test_an_app_starts_adding_only_from_its_own_recent_session(ways: App) -> None:
    _reader(ways, "google-oauth2|made-up-n")
    phone = Native(ways)
    assert phone.sign_in("google-oauth2|made-up-n", auth_time=_now(ways) - 3600
                         ).status_code == 200
    stale = _start_adding(phone)
    assert (stale.status_code, stale.json()) == (403, {"detail": {"code": "reauth_required"}})
    signed_out = phone.client.post("/api/auth/native/start",
                                   json={"platform": "ios", "intent": "add_identity"},
                                   headers={"X-Mothli-Client": phone.header})
    assert signed_out.status_code == 401
    web = _reader(ways, "google-oauth2|made-up-n", client=ways.client())
    cookie = web.post("/api/auth/native/start", json={"platform": "ios",
                                                      "intent": "add_identity"})
    assert (cookie.status_code, cookie.json()) == (403, {"detail": {"code": "app_only"}})
    assert phone.sign_in("google-oauth2|made-up-n").status_code == 200
    wrong_platform = phone.client.post("/api/auth/native/start",
                                       json={"platform": "android", "intent": "add_identity"},
                                       headers=phone.headers())
    assert wrong_platform.status_code == 401
    assert _start_adding(phone).status_code == 200


# ---- removing ------------------------------------------------------------------------------------


def test_removing_a_way_ends_its_sessions_and_never_the_last_way(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-o")
    owner = _owner(web)
    _add_on_web(ways, web, "apple", "apple|001.made-up-o")
    web.post("/api/auth/identities/confirm", headers=_csrf(web))
    apple, google = (
        _rows(database, "SELECT id FROM external_identities WHERE subject = %s", subject)[0][0]
        for subject in ("apple|001.made-up-o", "google-oauth2|made-up-o"))
    # An unconfirmed way goes without a recent sign-in ("No, remove it" only takes access
    # away); a confirmed one would need one (test_removing_a_confirmed_way_needs_a_recent_sign_in).
    ways.clock.value += timedelta(seconds=601)
    _reader(ways, "google-oauth2|made-up-o", client=web, recent=False)
    phone = Native(ways)
    assert phone.sign_in("apple|001.made-up-o").status_code == 200
    removed = web.delete(f"/api/auth/identities/{apple}", headers=_csrf(web))
    assert removed.json() == {"status": "removed", "this_session_ended": False}
    assert phone.request("GET", "/api/auth/session").status_code == 401
    assert web.get("/api/auth/session").status_code == 200
    assert _identities(database, owner) == [("google-oauth2|made-up-o", "created")]
    assert _audit(database, owner, "identity.unlink") == [{"reason_code": "removed"}]
    assert _notices(database, owner)[-1] == ("identity_removed", "apple", "web", False)
    last = web.delete(f"/api/auth/identities/{google}", headers=_csrf(web))
    assert (last.status_code, last.json()) == (409, {"detail": {"code": "last_identity"}})
    assert web.delete(f"/api/auth/identities/{uuid.uuid4()}",
                      headers=_csrf(web)).status_code == 404


def test_removing_the_way_this_session_signed_in_with_signs_it_out(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-p")
    _add_on_web(ways, web, "apple", "apple|001.made-up-p")
    web.post("/api/auth/identities/confirm", headers=_csrf(web))
    _vouch(ways, database, "google-oauth2|made-up-p", "apple|001.made-up-p")
    google = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                   "google-oauth2|made-up-p")[0][0]
    removed = web.delete(f"/api/auth/identities/{google}", headers=_csrf(web))
    assert removed.json() == {"status": "removed", "this_session_ended": True}
    assert any(SESSION_COOKIE in h and "Max-Age=0" in h
               for h in removed.headers.get_list("set-cookie"))
    assert web.get("/api/auth/session").status_code == 401


# ---- sessions, sign out everywhere ----------------------------------------------------------------


def test_sessions_are_listed_without_any_network_detail_and_one_can_be_ended(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-q")
    owner = _owner(web)
    phone = Native(ways, "android")
    assert phone.sign_in("google-oauth2|made-up-q").status_code == 200
    listed = web.get("/api/auth/sessions").json()
    assert sorted((item["kind"], item["device_label"], item["current"]) for item in listed) == [
        ("android", "Android", False), ("web", "Web", True)]
    assert set(listed[0]) == {"id", "kind", "device_label", "created_at", "last_seen_at",
                              "current"}
    android = next(item["id"] for item in listed if item["kind"] == "android")
    assert web.delete(f"/api/auth/sessions/{android}", headers=_csrf(web)).status_code == 204
    assert phone.request("GET", "/api/auth/session").status_code == 401
    assert web.delete(f"/api/auth/sessions/{android}", headers=_csrf(web)).status_code == 404
    assert _audit(database, owner, "session.revoke") == [{}]


def test_signing_out_everywhere_ends_every_session_and_keeps_every_way(
        ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-r", recent=False)
    owner = _owner(web)
    second = _reader(ways, "google-oauth2|made-up-r", client=ways.client())
    phones = [Native(ways), Native(ways, "android")]
    for phone in phones:
        assert phone.sign_in("google-oauth2|made-up-r").status_code == 200
    stranger = _reader(ways, "google-oauth2|made-up-stranger", client=ways.client())
    # Needs no recent sign-in: it only takes access away.
    ended = web.post("/api/auth/sessions/revoke-all", headers=_csrf(web))
    assert ended.json() == {"ended": 4}
    for client in (web, second):
        assert client.get("/api/auth/session").status_code == 401
    for phone in phones:
        assert phone.request("GET", "/api/auth/session").status_code == 401
    assert stranger.get("/api/auth/session").status_code == 200
    assert _identities(database, owner) == [("google-oauth2|made-up-r", "created")]
    assert _audit(database, owner, "session.revoke_all") == [{}]
    assert _notices(database, owner) == [("signed_out_everywhere", None, "web", False)]
    # The next sign-in anywhere shows it, until acknowledged (by a session that did not do it).
    again = _reader(ways, "google-oauth2|made-up-r", client=ways.client())
    notices = again.get("/api/auth/session").json()["notices"]
    assert [n["kind"] for n in notices] == ["signed_out_everywhere"]
    assert again.post(f"/api/auth/notices/{notices[0]['id']}/ack").status_code == 403
    assert again.post(f"/api/auth/notices/{notices[0]['id']}/ack",
                      headers=_csrf(again)).status_code == 204
    assert again.get("/api/auth/session").json()["notices"] == []
    assert _notices(database, owner) == [("signed_out_everywhere", None, "web", True)]
    assert again.post(f"/api/auth/notices/{notices[0]['id']}/ack",
                      headers=_csrf(again)).status_code == 404


# ---- one reader, another ----------------------------------------------------------------------------


def test_one_reader_never_sees_or_changes_anothers_ways_to_sign_in(
        ways: App, database: str) -> None:
    a = _reader(ways, "google-oauth2|made-up-a1")
    b = _reader(ways, "google-oauth2|made-up-b1", client=ways.client())
    owner_a = _owner(a)
    _add_on_web(ways, a, "apple", "apple|001.a1")
    a.post("/api/auth/identities/confirm", headers=_csrf(a))
    _add_on_web(ways, a, "apple", "apple|001.a2")                     # held for a's session
    a_phone = Native(ways)
    assert a_phone.sign_in("google-oauth2|made-up-a1").status_code == 200
    a.post("/api/auth/sessions/revoke-all", headers=_csrf(a))
    a = _reader(ways, "google-oauth2|made-up-a1", client=a)
    a_identity = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                       "apple|001.a1")[0][0]
    a_session = _rows(database, "SELECT id FROM sessions WHERE owner_id = %s"
                                " AND revoked_at IS NULL", owner_a)[0][0]
    a_notice = _rows(database, "SELECT id FROM identity_notices WHERE owner_id = %s",
                     owner_a)[0][0]
    before = {table: _rows(database, f"SELECT * FROM {table} ORDER BY 1, 2")  # noqa: S608
              for table in ("external_identities", "sessions", "identity_notices",
                            "pending_identities")}
    # b sees only b's own.
    assert [item["provider"] for item in b.get("/api/auth/identities").json()] == [
        "google-oauth2"]
    assert [item["kind"] for item in b.get("/api/auth/sessions").json()] == ["web"]
    assert b.get("/api/auth/identities/pending").status_code == 404
    assert b.get("/api/auth/session").json()["notices"] == []
    # b changes none of a's.
    assert b.delete(f"/api/auth/identities/{a_identity}", headers=_csrf(b)).status_code == 404
    assert b.delete(f"/api/auth/sessions/{a_session}", headers=_csrf(b)).status_code == 404
    assert b.post(f"/api/auth/notices/{a_notice}/ack", headers=_csrf(b)).status_code == 404
    assert b.post("/api/auth/identities/confirm", headers=_csrf(b)).status_code == 404
    assert b.post("/api/auth/identities/cancel", headers=_csrf(b)).status_code == 204
    assert b.post("/api/auth/sessions/revoke-all", headers=_csrf(b)).json() == {"ended": 1}
    after = {table: _rows(database, f"SELECT * FROM {table} ORDER BY 1, 2")  # noqa: S608
             for table in before}
    for table in ("external_identities", "pending_identities"):
        assert after[table] == before[table], table
    owner_b = _owner(_reader(ways, "google-oauth2|made-up-b1", client=b))
    assert [row for row in after["sessions"] if row[0] == owner_a] == [
        row for row in before["sessions"] if row[0] == owner_a]
    assert [row for row in after["identity_notices"] if row[0] == owner_a] == [
        row for row in before["identity_notices"] if row[0] == owner_a]
    assert owner_b != owner_a


# ---- connecting new ways automatically ---------------------------------------------------------


def _auto_link(client: TestClient) -> dict:
    return client.get("/api/auth/session").json()["auto_link"]


def test_while_auto_link_is_off_the_setting_does_not_exist(ways: App) -> None:
    web = _reader(ways, "google-oauth2|made-up-s")
    assert _auto_link(web) == {"state": "unasked", "effective": "off", "offered": False,
                               "ask": False, "notice": False}
    refused = web.put("/api/auth/identities/auto-link", json={"state": "on"},
                      headers=_csrf(web))
    assert (refused.status_code, refused.json()) == (404, {"detail": {"code": "auto_link_closed"}})


def _preview(database: str, roles, tmp_path, subject: str, **settings):
    """An account made while nothing is on, then the server with it as a preview account."""
    first = App(database, roles, tmp_path, sign_in_methods="google")
    with first.client():
        owner = _owner(_reader(first, subject))
    return owner, App(database, roles, tmp_path, sign_in_methods="google", auto_link="preview",
                      sign_in_preview_owners=str(owner), link_address_key=LINK_KEY, **settings)


def test_ask_asks_once_and_not_now_is_off(database: str, roles, tmp_path) -> None:
    owner, app = _preview(database, roles, tmp_path, "google-oauth2|made-up-t")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-t", client=app.client())
        session = web.get("/api/auth/session").json()
        assert session["sign_in_methods"] == ["google"]
        assert session["auto_link"] == {"state": "unasked", "effective": "off", "offered": True,
                                        "ask": True, "notice": False}
        answered = web.put("/api/auth/identities/auto-link", json={"state": "off"},
                           headers=_csrf(web))
        assert answered.json() == {"state": "off", "effective": "off", "offered": True,
                                   "ask": False, "notice": False}
        assert web.put("/api/auth/identities/auto-link", json={"state": "maybe"},
                       headers=_csrf(web)).status_code == 422
        turned_on = web.put("/api/auth/identities/auto-link", json={"state": "on"},
                            headers=_csrf(web))
        assert turned_on.json()["effective"] == "on"
        assert _audit(database, owner, "account.auto_link") == [
            {"reason_code": "off"}, {"reason_code": "on"}]


def test_turning_automatic_linking_on_needs_a_recent_sign_in(database: str, roles,
                                                              tmp_path) -> None:
    """It widens who may later reach the account; turning it off only narrows it."""
    owner, app = _preview(database, roles, tmp_path, "google-oauth2|made-up-t3")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-t3", client=app.client(), recent=False)
        stale = web.put("/api/auth/identities/auto-link", json={"state": "on"},
                        headers=_csrf(web))
        assert (stale.status_code, stale.json()) == (403, {"detail": {"code": "reauth_required"}})
        assert web.put("/api/auth/identities/auto-link", json={"state": "off"},
                       headers=_csrf(web)).json()["state"] == "off"
        assert _audit(database, owner, "account.auto_link") == [{"reason_code": "off"}]


def test_auto_link_on_is_refused_at_startup_until_linking_exists(tmp_path) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="AUTO_LINK=on"):
        native_gate._settings("postgresql://unused.invalid/a", "postgresql://unused.invalid/b",
                              tmp_path, auto_link="on")


@pytest.mark.parametrize(("existing", "effective", "ask", "notice"), [
    ("ask", "off", True, False), ("on", "on", False, True), ("off", "off", False, False)])
def test_how_an_unasked_account_behaves_follows_auto_link_existing(
        database: str, roles, tmp_path, existing, effective, ask, notice) -> None:
    _owner_id, app = _preview(database, roles, tmp_path, "google-oauth2|made-up-u",
                              auto_link_existing=existing)
    with app.client():
        web = _reader(app, "google-oauth2|made-up-u", client=app.client())
        assert _auto_link(web) == {"state": "unasked", "effective": effective, "offered": True,
                                   "ask": ask, "notice": notice}
        seen = web.post("/api/auth/identities/auto-link/seen", headers=_csrf(web))
        # Acknowledging the notice keeps the account unasked (it follows the setting) and the
        # notice is not shown again; the question is answered only by choosing.
        assert seen.json() == {"state": "unasked", "effective": effective, "offered": True,
                               "ask": False, "notice": False}


def test_auto_link_preview_applies_to_the_preview_accounts_only(
        database: str, roles, tmp_path) -> None:
    first = App(database, roles, tmp_path, sign_in_methods="google")
    with first.client():
        owner_web = _reader(first, "google-oauth2|made-up-owner")
        reader = _reader(first, "google-oauth2|made-up-reader", client=first.client())
        owner = _owner(owner_web)
    app = App(database, roles, tmp_path, sign_in_methods="google", auto_link="preview",
              sign_in_preview_owners=str(owner), link_address_key=LINK_KEY)
    with app.client():
        owner_web = _reader(app, "google-oauth2|made-up-owner", client=app.client())
        reader = _reader(app, "google-oauth2|made-up-reader", client=app.client())
        assert _auto_link(owner_web)["offered"] is True
        assert "auto_link" not in reader.get("/api/auth/session").json()


# ---- the owner's preview ---------------------------------------------------------------------------


def test_preview_methods_open_to_the_named_accounts_only(database: str, roles, tmp_path) -> None:
    first = App(database, roles, tmp_path, sign_in_methods="google")
    with first.client():
        owner = _owner(_reader(first, "google-oauth2|made-up-preview"))
        _reader(first, "google-oauth2|made-up-everyone", client=first.client())
    app = App(database, roles, tmp_path, sign_in_methods="google",
              sign_in_preview_owners=str(owner), sign_in_preview_methods="apple,email")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-preview", client=app.client())
        everyone = _reader(app, "google-oauth2|made-up-everyone", client=app.client())
        assert web.get("/api/auth/session").json()["sign_in_methods"] == [
            "google", "apple", "email"]
        assert "sign_in_methods" not in everyone.get("/api/auth/session").json()
        assert everyone.get("/api/auth/identities").status_code == 404
        # The preview account adds Apple, then signs in with it, on the web and in the app.
        assert _add_on_web(app, web, "apple", "apple|001.preview").headers["location"] == \
            "/?ways=confirm"
        assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json()[
            "status"] == "added"
        assert _owner(_reader(app, "apple|001.preview", client=app.client())) == owner
        phone = Native(app)
        assert phone.sign_in("apple|001.preview").json()["user"]["id"] == str(owner)
        # Anyone else's Apple ID is still refused before anything is recorded.
        assert Native(app).sign_in("apple|001.someone").json() == {
            "detail": {"code": "method_closed", "reason": "not_open"}}
        started = app.client().get("/api/auth/login", params={"method": "apple"},
                                   follow_redirects=False)
        assert started.status_code == 302                        # the return decides
        assert app.client().get("/api/auth/login", params={"method": "email"},
                                follow_redirects=False).status_code == 302


def test_preview_settings_are_checked_at_startup(tmp_path) -> None:
    from pydantic import ValidationError

    def hosted(**overrides):
        return native_gate._settings("postgresql://unused.invalid/a",
                                     "postgresql://unused.invalid/b", tmp_path, **overrides)

    with pytest.raises(ValidationError, match="SIGN_IN_PREVIEW_METHODS"):
        hosted(sign_in_preview_methods="github")
    with pytest.raises(ValidationError, match="SIGN_IN_PREVIEW_OWNERS"):
        hosted(sign_in_preview_owners="not-an-id")
    owner = uuid.uuid4()
    settings = hosted(sign_in_methods="google", sign_in_preview_owners=f" {owner} ,",
                      sign_in_preview_methods="email")
    assert settings.sign_in_methods_for(owner) == ("google", "email")
    assert settings.sign_in_methods_for(uuid.uuid4()) == ("google",)
    assert settings.sign_in_methods_for(None) == ("google",)


# ---- locks and races ------------------------------------------------------------------------------


def _claims(subject: str, email: str | None = None) -> IdentityClaims:
    return IdentityClaims(issuer=ISSUER, subject=subject, display_name="Made-up Reader",
                          email=email or f"{subject.partition('|')[2]}@icloud.com",
                          email_verified=True)


def _account(database: str, *subjects: str) -> uuid.UUID:
    owner = uuid.uuid4()
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')",
                     (owner,))
        for n, subject in enumerate(subjects):
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_at)"
                         " VALUES (%s, %s, %s, now() + %s * interval '1 second')",
                         (owner, ISSUER, subject, n))
    return owner


def _held(repository, owner, session, claims, now):
    return asyncio.run(repository.prepare_link(owner_id=owner, session_id=session,
                                               claims=claims, digest=digest_token(new_token()),
                                               now=now))


async def _together(*calls):
    return await asyncio.gather(*calls)


NOW = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)


def test_one_identity_confirmed_into_two_accounts_at_once_joins_exactly_one(
        database: str, roles) -> None:
    repository = PostgresAuthRepository(roles[0])
    one, two = _account(database, "google-oauth2|r1"), _account(database, "google-oauth2|r2")
    s1, s2 = uuid.uuid4(), uuid.uuid4()
    claims = _claims("apple|001.contested")
    assert _held(repository, one, s1, claims, NOW) == "pending"
    assert _held(repository, two, s2, claims, NOW) == "pending"
    results = asyncio.run(_together(
        repository.confirm_link(owner_id=one, session_id=s1, client_kind="web",
                                methods=("google", "apple"), now=NOW),
        repository.confirm_link(owner_id=two, session_id=s2, client_kind="ios",
                                methods=("google", "apple"), now=NOW)))
    assert sorted(outcome for outcome, _identity in results) == ["added", "identity_in_use"]
    assert _rows(database, "SELECT count(*) FROM external_identities WHERE subject = %s",
                 "apple|001.contested")[0][0] == 1
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


def test_two_confirmations_into_one_account_at_its_cap_add_exactly_one(
        database: str, roles) -> None:
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, *(f"apple|00{n}.cap" for n in range(4)))
    s1, s2 = uuid.uuid4(), uuid.uuid4()
    assert _held(repository, owner, s1, _claims("apple|101.cap"), NOW) == "pending"
    assert _held(repository, owner, s2, _claims("apple|102.cap"), NOW) == "pending"
    results = asyncio.run(_together(*(
        repository.confirm_link(owner_id=owner, session_id=session, client_kind="web",
                                methods=("google", "apple"), now=NOW) for session in (s1, s2))))
    assert sorted(outcome for outcome, _identity in results) == ["added", "identity_limit"]
    assert _rows(database, "SELECT count(*) FROM external_identities WHERE owner_id = %s",
                 owner)[0][0] == 5


def test_two_removals_at_once_never_leave_an_account_without_a_way_in(
        database: str, roles) -> None:
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|rm", "apple|001.rm")
    ids = [row[0] for row in _rows(database, "SELECT id FROM external_identities"
                                             " WHERE owner_id = %s", owner)]
    results = asyncio.run(_together(*(
        repository.remove_identity(owner_id=owner, identity_id=identity, client_kind="web",
                                   session_id=uuid.uuid4(), now=NOW, recent=True)
        for identity in ids)))
    assert sorted(results) == ["last_identity", "removed"]
    assert _rows(database, "SELECT count(*) FROM external_identities WHERE owner_id = %s",
                 owner)[0][0] == 1


def _waits_on(database: str, start: float, kind: str) -> bool:
    deadline = start + 10
    while time.monotonic() < deadline:
        if _rows(database, "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                           " AND wait_event = %s", kind)[0][0]:
            return True
        time.sleep(0.05)
    return False


def _in_thread(call):
    outcome = {}
    thread = threading.Thread(target=lambda: outcome.setdefault("value", asyncio.run(call())))
    thread.start()
    return thread, outcome


def test_holding_and_confirming_take_the_address_lock_first(database: str, roles) -> None:
    """R5: any identity insert takes the lock of its address, so a later step that links by
    that address (and takes the same lock first) never races it."""
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|lock")
    session = uuid.uuid4()
    claims = _claims("apple|001.lock", "Reader@iCloud.com")
    with psycopg.connect(database) as holder:
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       ("mothli.address:reader@icloud.com",))
        thread, outcome = _in_thread(lambda: repository.prepare_link(
            owner_id=owner, session_id=session, claims=claims,
            digest=digest_token(new_token()), now=NOW))
        assert _waits_on(database, time.monotonic(), "advisory")
        assert "value" not in outcome
        holder.rollback()
    thread.join(10)
    assert outcome["value"] == "pending"
    with psycopg.connect(database) as holder:
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       ("mothli.address:reader@icloud.com",))
        thread, outcome = _in_thread(lambda: repository.confirm_link(
            owner_id=owner, session_id=session, client_kind="web",
            methods=("google", "apple"), now=NOW))
        assert _waits_on(database, time.monotonic(), "advisory")
        holder.rollback()
    thread.join(10)
    assert outcome["value"][0] == "added"


@pytest.mark.parametrize("operation", ["remove", "auto_link", "sign_out_everywhere", "confirm"])
def test_every_change_to_an_account_waits_for_its_row(database: str, roles, operation) -> None:
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|row", "apple|001.row")
    session = uuid.uuid4()
    if operation == "confirm":
        assert _held(repository, owner, session, _claims("apple|002.row"), NOW) == "pending"
    apple = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                  "apple|001.row")[0][0]
    calls = {
        "remove": lambda: repository.remove_identity(owner_id=owner, identity_id=apple,
                                                     client_kind="web", session_id=session,
                                                     now=NOW, recent=True),
        "auto_link": lambda: repository.set_auto_link(owner_id=owner, state="on", now=NOW),
        "sign_out_everywhere": lambda: repository.sign_out_everywhere(
            owner_id=owner, client_kind="web", now=NOW),
        "confirm": lambda: repository.confirm_link(owner_id=owner, session_id=session,
                                                   client_kind="web",
                                                   methods=("google", "apple"), now=NOW),
    }
    with psycopg.connect(database) as holder:
        holder.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (owner,))
        thread, outcome = _in_thread(calls[operation])
        assert _waits_on(database, time.monotonic(), "transactionid")
        assert "value" not in outcome
        holder.rollback()
    thread.join(10)
    assert "value" in outcome


def test_a_confirmation_after_deletion_was_asked_adds_nothing(database: str, roles) -> None:
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|del")
    session = uuid.uuid4()
    assert _held(repository, owner, session, _claims("apple|001.del"), NOW) == "pending"
    asyncio.run(repository.request_deletion(owner_id=owner, now=NOW))
    assert asyncio.run(repository.confirm_link(
        owner_id=owner, session_id=session, client_kind="web", methods=("google", "apple"),
        now=NOW)) == ("account_inactive", None)
    assert _rows(database, "SELECT count(*) FROM external_identities WHERE owner_id = %s",
                 owner)[0][0] == 1
    assert _held(repository, owner, uuid.uuid4(), _claims("apple|002.del"), NOW) == \
        "account_inactive"


def test_a_way_closed_since_it_was_held_is_not_added(database: str, roles) -> None:
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|shut")
    session = uuid.uuid4()
    assert _held(repository, owner, session, _claims("apple|001.shut"), NOW) == "pending"
    assert asyncio.run(repository.confirm_link(
        owner_id=owner, session_id=session, client_kind="web", methods=("google",),
        now=NOW)) == ("method_closed", None)
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


def test_signing_out_everywhere_can_end_only_one_connections_sessions(
        database: str, roles) -> None:
    """For an operator closing a way of signing in: the sessions of that connection end, the
    rest stay."""
    repository = PostgresAuthRepository(roles[0])
    owner = _account(database, "google-oauth2|by", "apple|001.by")
    google, apple = (_rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                           subject)[0][0] for subject in ("google-oauth2|by", "apple|001.by"))
    with psycopg.connect(database) as conn:
        for identity in (google, apple, google):
            conn.execute("INSERT INTO sessions (owner_id, session_digest, csrf_digest,"
                         " expires_at, identity_id)"
                         " VALUES (%s, %s, %s, now() + interval '1 day', %s)",
                         (owner, digest_token(new_token()), digest_token(new_token()), identity))

    def live():
        return sorted(str(row[0]) for row in _rows(
            database, "SELECT identity_id FROM sessions WHERE owner_id = %s"
                      " AND revoked_at IS NULL", owner))

    assert asyncio.run(repository.sign_out_everywhere(
        owner_id=owner, client_kind="web", now=NOW, connection="apple")) == 1
    assert live() == sorted([str(google), str(google)])
    assert asyncio.run(repository.sign_out_everywhere(
        owner_id=owner, client_kind="web", now=NOW, connection="google-oauth2")) == 2
    assert live() == []


def test_removing_the_google_way_ends_sessions_made_before_sessions_recorded_their_way(
        ways: App, database: str) -> None:
    """Web sessions made before sessions recorded their way of signing in were all Google ones."""
    web = _reader(ways, "google-oauth2|made-up-old")
    owner = _owner(web)
    _add_on_web(ways, web, "apple", "apple|001.old")
    web.post("/api/auth/identities/confirm", headers=_csrf(web))
    apple_web = _reader(ways, "apple|001.old", client=ways.client())
    old = _reader(ways, "google-oauth2|made-up-old", client=ways.client())
    with psycopg.connect(database) as conn:
        # As before migration 0051, when such sessions could still exist.
        conn.execute("ALTER TABLE sessions DROP CONSTRAINT IF EXISTS ck_sessions_identity")
        conn.execute("UPDATE sessions SET identity_id = NULL WHERE owner_id = %s AND id = %s",
                     (owner, _session_id(conn, old)))
    added = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                  "apple|001.old")[0][0]
    # Such a session counts as the account's first way: it may say "Yes, this was me".
    assert old.post(f"/api/auth/identities/{added}/confirm",
                    headers=_csrf(old)).json() == {"status": "confirmed"}
    google = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                   "google-oauth2|made-up-old")[0][0]
    assert apple_web.delete(f"/api/auth/identities/{google}",
                            headers=_csrf(apple_web)).json()["status"] == "removed"
    assert old.get("/api/auth/session").status_code == 401
    assert apple_web.get("/api/auth/session").status_code == 200


def _vouch(app: App, database: str, older: str, newer: str) -> None:
    """"Yes, this was me" for ``newer`` from a new session of ``older`` (ADR 0052)."""
    voucher = _reader(app, older, client=app.client())
    added = _rows(database, "SELECT id FROM external_identities WHERE subject = %s", newer)[0][0]
    assert voucher.post(f"/api/auth/identities/{added}/confirm",
                        headers=_csrf(voucher)).json() == {"status": "confirmed"}


def _session_id(conn, client: TestClient) -> uuid.UUID:
    from app.hosted.auth.api import SESSION_COOKIE as COOKIE
    from app.hosted.auth.tokens import digest_token as digest

    return conn.execute("SELECT id FROM sessions WHERE session_digest = %s",
                        (digest(client.cookies.get(COOKIE)),)).fetchone()[0]


def test_an_expired_held_way_is_purged_when_ways_are_next_read(ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-purge")
    assert _add_on_web(ways, web, "apple", "apple|001.purge").headers["location"] == \
        "/?ways=confirm"
    ways.clock.value += timedelta(minutes=16)
    other = _reader(ways, "google-oauth2|made-up-purge-other", client=ways.client())
    assert other.get("/api/auth/identities").status_code == 200
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


def test_removing_a_confirmed_way_needs_a_recent_sign_in(ways: App, database: str) -> None:
    web = _reader(ways, "google-oauth2|made-up-cw")
    _add_on_web(ways, web, "apple", "apple|001.cw")
    web.post("/api/auth/identities/confirm", headers=_csrf(web))
    _vouch(ways, database, "google-oauth2|made-up-cw", "apple|001.cw")
    apple = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                  "apple|001.cw")[0][0]
    stale = _reader(ways, "google-oauth2|made-up-cw", client=ways.client(), recent=False)
    assert stale.delete(f"/api/auth/identities/{apple}", headers=_csrf(stale)).json() == {
        "detail": {"code": "reauth_required"}}
