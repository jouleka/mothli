"""Signing in without the ceremony (ADR 0057, ``LINK_CEREMONY=off``, the default) against a real
PostgreSQL, the real sign-in routes on the web and in the apps, and the sign-in role exactly as
the deployment grants it. Made-up identities only.

The owner's rule: a reader signs in with Google, Apple or an emailed code and lands in the app.
The same account if and only if the provider states the address verified and it is the address
of an identity an existing account already has; otherwise a new account. No "Welcome back", no
probation, no confirm-by-code, no per-account setting or question.

The break it catches: a link that waits, is put on probation or asks for a code; a link on an
unverified or private address; two accounts merged; ``AUTO_LINK=on`` refused for want of the
notices mail account when nothing needs it.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from pydantic import ValidationError

from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.repository import PostgresAuthRepository
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted import notice_mail
from app.hosted.identities import IdentityOps
from app.hosted.mail import RecordingMailer
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted import test_identity_operations_postgres as ops_gate
from tests.hosted.test_notice_mail_postgres import MAIL
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_linking_postgres import (
    KEY,
    METHODS,
    _csrf,
    _owner_account,
    _phone,
    _rows,
    _web,
)
from tests.hosted.test_native_auth_postgres import App

pytestmark = pytest.mark.postgres

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles
ops_dsn = ops_gate.ops_dsn



@pytest.fixture(autouse=True)
def _no_ceremony(monkeypatch) -> None:
    """The default, whatever the environment says."""
    monkeypatch.setenv("LINK_CEREMONY", "off")


ON = {"sign_in_methods": METHODS, "auto_link": "on", "link_address_key": KEY}


def _swept(database: str) -> None:
    """AUTO_LINK=on starts once the hourly sweep has run (ADR 0056); it has, here."""
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO identity_sweep VALUES (true, now(), 0, 0)"
                     " ON CONFLICT DO NOTHING")


def _linking_on(database, roles, tmp_path, **settings) -> App:
    """AUTO_LINK=on with the defaults otherwise: no LINK_CEREMONY, no notices mail account."""
    _swept(database)
    return App(database, roles, tmp_path, **{**ON, **settings})


def _owner_of(client) -> uuid.UUID:
    return uuid.UUID(client.get("/api/auth/session").json()["user"]["id"])


def _ways(database, owner) -> list[tuple]:
    return _rows(database, "SELECT subject, linked_via, accepted_at IS NOT NULL,"
                           " confirmed_at IS NOT NULL FROM external_identities"
                           " WHERE owner_id = %s ORDER BY linked_at, subject", owner)


def _nothing_waits(database) -> None:
    assert _rows(database, "SELECT count(*) FROM sessions WHERE entry_pending")[0][0] == 0
    assert _rows(database, "SELECT count(*) FROM pending_identities")[0][0] == 0


# ---- the setting ------------------------------------------------------------------------------


def test_the_ceremony_is_off_by_default_and_auto_link_on_starts_without_the_mail(
        database, roles, tmp_path) -> None:
    app = _linking_on(database, roles, tmp_path)
    assert app.settings.link_ceremony == "off"
    assert not app.settings.identity_mail_from and app.settings.identity_mail_api_key is None
    with app.client() as client:
        assert client.get("/api/health/live").status_code == 200
    # The ceremony keeps its condition.
    with pytest.raises(ValidationError, match="notices mail account"):
        App(database, roles, tmp_path, **ON, link_ceremony="on")
    with pytest.raises(ValidationError):
        App(database, roles, tmp_path, **ON, link_ceremony="maybe")


# ---- the same address: the same account, at once ----------------------------------------------


def test_an_emailed_code_to_a_google_accounts_address_is_that_account_at_once(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path, auto_link="unasked")
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        client, callback = _web(app, "email|owner-code", "Owner@Gmail.com")
        # Where any sign-in lands: never "Welcome back".
        assert (callback.status_code, callback.headers["location"]) == (303, "/")
        session = client.get("/api/auth/session").json()
        assert session["user"]["id"] == str(owner)
        # The "nothing to do" values, in the shape released clients read.
        assert session["entry"] is None
        assert session["probation"] is None
        assert session["notices"] == []
        assert session["auto_link"] == {"state": "unasked", "effective": "on",
                                        "offered": True, "ask": False, "notice": False}
        assert "email" in session["methods"]
        # What probation refused (ADR 0052) and pending entry refused (ADR 0054) is allowed.
        assert client.get("/api/books").status_code == 200
        export = client.get("/api/account/export")
        assert export.status_code == 200, export.text
        assert client.post("/api/account/keep", headers=_csrf(client)).status_code != 403
    assert set(_ways(database, owner)) == {("google-oauth2|owner", "created", False, False),
                                           ("email|owner-code", "auto", True, True)}
    assert _rows(database, "SELECT metadata FROM audit_events WHERE owner_id = %s AND"
                           " action = 'identity.link'", owner) == [
        ({"reason_code": "auto_email_web"},)]
    # The owner's other devices hear of it, for information only (no answer asked).
    assert _rows(database, "SELECT kind, automatic, acknowledged_at IS NULL FROM"
                           " identity_notices WHERE owner_id = %s", owner) == [
        ("identity_added", True, True)]
    _nothing_waits(database)


def test_the_owners_other_device_sees_an_information_notice_never_a_question(
        database, roles, tmp_path) -> None:
    _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        first, _callback = _web(app, "google-oauth2|owner", "owner@gmail.com")
        _client, _callback = _web(app, "email|owner-code", "owner@gmail.com")
        notices = first.get("/api/auth/session").json()["notices"]
        assert [(n["kind"], n["answer"]) for n in notices] == [("identity_added", False)]
        notice = notices[0]["id"]
        acknowledged = first.post(f"/api/auth/notices/{notice}/ack", headers=_csrf(first))
        assert acknowledged.status_code == 204, acknowledged.text
        assert first.get("/api/auth/session").json()["notices"] == []


def test_apple_vouching_for_a_gmail_address_links_in_the_apps_with_no_code(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        phone, answer = _phone(app, "apple|001.owner", "owner@gmail.com")
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert "entry" not in body and "linked" not in body
        assert body["user"]["id"] == str(owner)
        session = phone.request("GET", "/api/auth/session").json()
        assert (session["entry"], session["probation"], session["notices"]) == (None, None, [])
        assert phone.request("GET", "/api/account/export").status_code == 200
        # An emailed code in the apps links too (AUTO_LINK_NATIVE_EMAIL is the ceremony's).
        _phone_, answer = _phone(app, "email|app-code", "owner@gmail.com", platform="android")
        assert answer.status_code == 200, answer.text
        assert answer.json()["user"]["id"] == str(owner)
    assert set(_ways(database, owner)) == {
        ("google-oauth2|owner", "created", False, False),
        ("apple|001.owner", "auto", True, True),
        ("email|app-code", "auto", True, True)}
    _nothing_waits(database)


def test_apple_vouching_for_a_gmail_address_links_on_the_web_with_no_code(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        client, callback = _web(app, "apple|002.owner", "owner@gmail.com")
        assert callback.headers["location"] == "/"
        assert _owner_of(client) == owner
    _nothing_waits(database)


def test_a_weak_existing_address_is_matched_too(database, roles, tmp_path) -> None:
    """A Google account on a company domain (weak under ADR 0050) is the same account for an
    emailed code to that address: there is no weak tier any more."""
    owner = _owner_account(database, roles, tmp_path, subject="google-oauth2|work",
                           email="reader@company.example")
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        client, callback = _web(app, "email|work-code", "reader@company.example")
        assert callback.headers["location"] == "/"
        assert _owner_of(client) == owner


def test_signing_in_again_through_the_linked_way_is_an_ordinary_sign_in(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        _web(app, "email|owner-code", "owner@gmail.com")
        client, callback = _web(app, "email|owner-code", "owner@gmail.com")
        assert callback.headers["location"] == "/"
        assert _owner_of(client) == owner
    assert len(_ways(database, owner)) == 2


# ---- anything else: a new account -------------------------------------------------------------


def test_a_different_address_is_a_new_account(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        client, callback = _web(app, "email|someone", "someone@gmail.com")
        assert callback.headers["location"] == "/"
        assert _owner_of(client) != owner
        _phone_, answer = _phone(app, "apple|003.someone", "someone.else@icloud.com")
        assert answer.status_code == 200, answer.text
        assert answer.json()["user"]["id"] not in (str(owner), str(_owner_of(client)))
    assert len(_ways(database, owner)) == 1
    _nothing_waits(database)


@pytest.mark.parametrize("case", ["unverified_web", "unverified_app", "private_claim",
                                  "relay_address"])
def test_an_unverified_or_private_address_never_links(database, roles, tmp_path,
                                                       case) -> None:
    owner = _owner_account(database, roles, tmp_path)
    if case == "relay_address":
        # An account made by Apple with its relay address: an emailed code to that same relay
        # address is still a new account (a relay address proves nothing about who reads it).
        relay = "x7k2@privaterelay.appleid.com"
        owner = _owner_account(database, roles, tmp_path, subject="apple|004.relay",
                               email=relay)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        if case == "unverified_web":
            client, callback = _web(app, "google-oauth2|other", "owner@gmail.com",
                                    email_verified=False)
            assert callback.headers["location"] == "/"
            mine = _owner_of(client)
        elif case == "unverified_app":
            _p, answer = _phone(app, "apple|005.other", "owner@gmail.com",
                                email_verified=False)
            assert answer.status_code == 200, answer.text
            mine = uuid.UUID(answer.json()["user"]["id"])
        elif case == "private_claim":
            client, callback = _web(app, "apple|006.other", "owner@gmail.com",
                                    is_private_email="true")
            assert callback.headers["location"] == "/"
            mine = _owner_of(client)
        else:
            client, callback = _web(app, "email|relay-code", "x7k2@privaterelay.appleid.com")
            assert callback.headers["location"] == "/"
            mine = _owner_of(client)
    assert mine != owner
    assert len(_ways(database, owner)) == 1
    _nothing_waits(database)


def test_an_address_two_accounts_hold_merges_nothing(database, roles, tmp_path) -> None:
    """Never a merge, never a pick: the reader is offered a new account (the choice screen, as
    before ADR 0057), and neither account gains a way."""
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        other = uuid.uuid4()
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Other')", (other,))
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                     " email_verified, email_normalized, email_strength, email_checked_at)"
                     " VALUES (%s, %s, 'apple|009.other', 'owner@gmail.com', true,"
                     " 'owner@gmail.com', 'weak', now())", (other, ISSUER))
    accounts = _rows(database, "SELECT count(*) FROM users")[0][0]
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        client, callback = _web(app, "email|both", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=new-match"
        assert client.get("/api/auth/session").status_code == 401
        _p, answer = _phone(app, "email|both-app", "owner@gmail.com")
        assert answer.status_code == 409
        assert answer.json()["detail"]["code"] == "identity_unknown"
        assert answer.json()["detail"]["hint"] == "o•••@gmail.com"
    assert len(_ways(database, owner)) == 1
    assert len(_ways(database, other)) == 1
    # No account is made until the reader asks for one on the choice screen.
    assert _rows(database, "SELECT count(*) FROM users")[0][0] == accounts


def test_an_identity_another_account_holds_signs_in_there_and_moves_nowhere(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    someone = _owner_account(database, roles, tmp_path, subject="email|someone",
                             email="someone@gmail.com")
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        # The identity of someone's account now carries the owner's address.
        client, callback = _web(app, "email|someone", "owner@gmail.com")
        assert callback.headers["location"] == "/"
        assert _owner_of(client) == someone
    assert len(_ways(database, owner)) == 1


# ---- the protections that stay ----------------------------------------------------------------


def test_the_per_address_cap_still_holds(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        # Three links a day per address (and four ways, under the cap of five).
        for n in range(3):
            client, _callback = _web(app, f"email|cap{n}", "owner@gmail.com")
            assert _owner_of(client) == owner
        _client, callback = _web(app, "email|cap3", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=new-match"


def test_an_account_waiting_to_be_erased_is_never_linked_into(database, roles,
                                                               tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE users SET status = 'deleting', erase_after = now() + interval"
                     " '30 days' WHERE id = %s", (owner,))
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        _client, callback = _web(app, "email|late", "owner@gmail.com")
        assert callback.headers["location"].startswith("/?signin=deleting")
    assert len(_ways(database, owner)) == 1


def test_a_way_added_by_hand_is_settled_at_once(database, roles, tmp_path) -> None:
    """The Ways to sign in screen's addition (kept until it is deleted) leaves nothing
    unconfirmed either, so nothing is ever on probation."""
    owner = _owner_account(database, roles, tmp_path)
    session = _rows(database, "SELECT id FROM sessions WHERE owner_id = %s", owner)[0][0]
    repository = PostgresAuthRepository(roles[0], link_ceremony=False)
    now = datetime.now(UTC)
    claims = IdentityClaims(issuer=ISSUER, subject="apple|010.added", email="owner@icloud.com",
                            email_verified=True, display_name="Reader")

    async def add() -> str:
        assert await repository.prepare_link(owner_id=owner, session_id=session, claims=claims,
                                             digest=digest_token(new_token()), now=now) \
            == "pending"
        outcome, _way = await repository.confirm_link(
            owner_id=owner, session_id=session, client_kind="web",
            methods=("google", "apple", "email"), now=now)
        return outcome

    assert asyncio.run(add()) == "added"
    assert ("apple|010.added", "added", False, True) in _ways(database, owner)


# ---- where the reader is signed in, for every account -----------------------------------------


def test_google_only_with_linking_off_still_has_where_you_are_signed_in(
        database, roles, tmp_path) -> None:
    """The defaults (Google only, AUTO_LINK off): the session carries ``sign_in_methods`` (the
    apps show "Where you're signed in" on it), and listing, ending one and signing out
    everywhere all work; the Ways to sign in endpoints stay closed."""
    app = App(database, roles, tmp_path, sign_in_methods="google")
    assert (app.settings.auto_link, app.settings.link_ceremony) == ("off", "off")
    with app.client():
        first, callback = _web(app, "google-oauth2|plain", "plain@gmail.com")
        assert callback.headers["location"] == "/"
        second, _callback = _web(app, "google-oauth2|plain", "plain@gmail.com")
        third, _callback = _web(app, "google-oauth2|plain", "plain@gmail.com")
        session = first.get("/api/auth/session").json()
        assert session["sign_in_methods"] == ["google"]
        assert (session["entry"], session["probation"], session["notices"]) == (None, None, [])
        assert session["auto_link"] == {"state": "unasked", "effective": "off",
                                        "offered": False, "ask": False, "notice": False}
        listed = first.get("/api/auth/sessions")
        assert listed.status_code == 200, listed.text
        assert len(listed.json()) == 3
        mine = next(row["id"] for row in listed.json() if row["current"])
        other = next(row["id"] for row in listed.json() if not row["current"])
        ended = first.delete(f"/api/auth/sessions/{other}", headers=_csrf(first))
        assert ended.status_code == 204, ended.text
        assert [row["id"] for row in first.get("/api/auth/sessions").json()].count(mine) == 1
        assert len(first.get("/api/auth/sessions").json()) == 2
        everywhere = first.post("/api/auth/sessions/revoke-all", headers=_csrf(first))
        assert everywhere.status_code == 200, everywhere.text
        assert everywhere.json()["ended"] >= 2
        for client in (first, second, third):
            assert client.get("/api/auth/session").status_code == 401
        # The next sign-in hears of it, plainly, and can clear it.
        fourth, _callback = _web(app, "google-oauth2|plain", "plain@gmail.com")
        notices = fourth.get("/api/auth/session").json()["notices"]
        assert [(n["kind"], n["answer"]) for n in notices] == [("signed_out_everywhere", False)]
        assert fourth.post(f"/api/auth/notices/{notices[0]['id']}/ack",
                           headers=_csrf(fourth)).status_code == 204
        # Adding or listing ways is still Ways to sign in's, closed here.
        assert fourth.get("/api/auth/identities").json() == {"detail": {"code": "ways_closed"}}


def test_no_notice_points_at_the_setting_readers_no_longer_have(database, roles,
                                                                 tmp_path) -> None:
    """Neither the one-time "We now connect a new way..." notice (AUTO_LINK_EXISTING=on) nor a
    link-not-continued notice left from the ceremony is ever shown by default."""
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        for reason in ("not_accepted", "not_mine"):
            conn.execute("INSERT INTO identity_notices (owner_id, kind, provider, created_at,"
                         " reason, email_hint, automatic) VALUES (%s, 'identity_removed',"
                         " 'apple', now(), %s, 'o•••@gmail.com', true)", (owner, reason))
    app = _linking_on(database, roles, tmp_path, auto_link_existing="on")
    with app.client():
        client, _callback = _web(app, "google-oauth2|owner", "owner@gmail.com")
        session = client.get("/api/auth/session").json()
        assert session["notices"] == []
        assert session["auto_link"]["notice"] is False and session["auto_link"]["ask"] is False


# ---- no adding or removing ways by hand (review of ADR 0057) ----------------------------------


def _by_hand_refused(client=None, phone=None, way: str | None = None) -> None:
    """Every route that adds or removes a way by hand, or writes the per-account setting, is
    ``404 ways_closed``, for a cookie or a bearer session."""
    closed = {"detail": {"code": "ways_closed"}}
    calls = [("POST", "/api/auth/identities/verify", {"json": {"attempt": "a", "id_token": "t"}}),
             ("GET", "/api/auth/identities/pending", {}),
             ("POST", "/api/auth/identities/confirm", {}),
             ("POST", "/api/auth/identities/cancel", {}),
             ("PUT", "/api/auth/identities/auto-link", {"json": {"state": "off"}}),
             ("POST", "/api/auth/identities/auto-link/seen", {})]
    if way is not None:
        calls.append(("DELETE", f"/api/auth/identities/{way}", {}))
    for method, path, extra in calls:
        if client is not None:
            answer = client.request(method, path, headers=_csrf(client), **extra)
        else:
            answer = phone.request(method, path, **extra)
        if path.endswith("/verify") and client is not None:
            # The apps' route: a cookie never reaches it (401 or 403 before anything).
            assert answer.status_code in (401, 403), (path, answer.text)
            continue
        assert (answer.status_code, answer.json()) == (404, closed), (method, path, answer.text)
    if client is not None:
        started = client.get("/api/auth/login", params={"intent": "add_identity",
                                                        "method": "apple"},
                             follow_redirects=False)
        assert (started.status_code, started.json()) == (404, closed)
    if phone is not None:
        started = phone.client.post("/api/auth/native/start",
                                    json={"platform": phone.platform, "intent": "add_identity"},
                                    headers=phone.headers())
        assert (started.status_code, started.json()) == (404, closed)


def test_ways_are_never_added_or_removed_by_hand(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    original = str(_rows(database, "SELECT id FROM external_identities WHERE owner_id = %s",
                         owner)[0][0])
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        # The owner's own, ordinary session.
        own, _callback = _web(app, "google-oauth2|owner", "owner@gmail.com")
        _by_hand_refused(client=own, way=original)
        # A session the address match just made, on the web and in the apps: it can neither
        # add its own way nor remove the owner's (the chain that would lock the owner out).
        linked, _callback = _web(app, "email|owner-code", "owner@gmail.com")
        assert _owner_of(linked) == owner
        _by_hand_refused(client=linked, way=original)
        phone, answer = _phone(app, "apple|011.owner", "owner@gmail.com")
        assert answer.status_code == 200 and answer.json()["user"]["id"] == str(owner)
        _by_hand_refused(phone=phone, way=original)
        # What Ways to sign in still answers: the list, read only.
        listed = linked.get("/api/auth/identities")
        assert listed.status_code == 200
        assert all(way["new"] is False for way in listed.json())
    ways = {row[0] for row in _ways(database, owner)}
    assert ways == {"google-oauth2|owner", "email|owner-code", "apple|011.owner"}


# ---- the courtesy email -------------------------------------------------------------------------


def test_the_courtesy_email_has_plain_words_without_the_ceremony(database, roles, tmp_path,
                                                                 monkeypatch) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path, operator_contact_email="help@reader.example",
                      **MAIL)
    with app.client():
        _web(app, "apple|012.owner", "owner@gmail.com")
    monkeypatch.setattr("app.config.Settings", lambda: app.settings)
    mailer = RecordingMailer()
    assert notice_mail.main([], mailer=mailer, now=app.clock()) == 0
    (mail,) = mailer.sent
    day = f"{app.clock().day} {app.clock():%b %Y}"
    assert (mail.to, mail.subject) == ("owner@gmail.com", "A new way to sign in to Mothli")
    assert mail.text == (
        f"Apple was added as a way to sign in to your Mothli account on {day}, because it "
        "proved the same email address. If this wasn't you, open Mothli, go to Where you're "
        "signed in and choose Sign out everywhere, then write to help@reader.example.\n")
    assert "confirm" not in mail.text and "No, remove it" not in mail.text
    assert _rows(database, "SELECT count(*) FROM identity_notices WHERE owner_id = %s"
                           " AND mailed_at IS NOT NULL", owner)[0][0] == 1
    # The ceremony keeps its own words (test_notice_mail_postgres.py pins them under on).
    ceremony = notice_mail.notice_mail("a@b.example", method="apple", day=app.clock())
    assert "confirm it in the app" in ceremony.text and "No, remove it" in ceremony.text
    plain = notice_mail.notice_mail("a@b.example", method="apple", day=app.clock(),
                                    ceremony=False)
    assert plain.text.endswith("choose Sign out everywhere.\n")


# ---- ways left unconfirmed from before ----------------------------------------------------------


def test_a_way_left_unconfirmed_from_before_asks_nothing(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        way = conn.execute(
            "INSERT INTO external_identities (owner_id, issuer, subject, email, email_verified,"
            " linked_at, linked_via, email_normalized, email_strength, email_checked_at)"
            " VALUES (%s, %s, 'email|old-added', 'owner@gmail.com', true, now(), 'added',"
            " 'owner@gmail.com', 'strong', now()) RETURNING id", (owner, ISSUER)).fetchone()[0]
        conn.execute("INSERT INTO identity_notices (owner_id, kind, provider, created_at,"
                     " identity_id) VALUES (%s, 'identity_added', 'email', now(), %s)",
                     (owner, way))
    app = _linking_on(database, roles, tmp_path)
    with app.client():
        own, _callback = _web(app, "google-oauth2|owner", "owner@gmail.com")
        session = own.get("/api/auth/session").json()
        assert [(n["kind"], n["answer"]) for n in session["notices"]] == [
            ("identity_added", False)]
        assert "email" in session["methods"]
        assert all(item["new"] is False for item in own.get("/api/auth/identities").json())
        assert own.post(f"/api/auth/notices/{session['notices'][0]['id']}/ack",
                        headers=_csrf(own)).status_code == 204
        # A session through it is not on probation either.
        through, _callback = _web(app, "email|old-added", "owner@gmail.com")
        assert through.get("/api/auth/session").json()["probation"] is None
        assert through.get("/api/account/export").status_code == 200


# ---- the operator's incident command ------------------------------------------------------------


def test_auto_links_lists_links_settled_at_once(database, roles, tmp_path, ops_dsn) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking_on(database, roles, tmp_path)
    since = app.clock() - timedelta(minutes=1)
    with app.client():
        _web(app, "email|owner-code", "owner@gmail.com")
    found = asyncio.run(IdentityOps(ops_dsn).auto_links(since=since))
    assert [(item["owner_id"], item["connection"]) for item in found] == [(str(owner), "email")]
