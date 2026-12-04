"""Linking a new way of signing in by a matching, proven address (ADR 0054) against a real
PostgreSQL, through the real sign-in routes on the web and in the apps, the sign-in role exactly
as the deployment grants it, and the signed stand-in sign-in service. Made-up identities only.

``AUTO_LINK=on`` is refused at startup in this version, so the routes are exercised under
``preview`` with the owner's account as the preview account, as production will first exercise
them; the table's rows that only ``on`` reaches are exercised through the repository with the
setting turned on in a copy of the settings.

The break it catches: anything new with the defaults (an unknown identity's answer is pinned);
a link into an account that is ambiguous, weak, waiting to be erased, opted out, full, or held
by a fresh emailed-code identity; a weak address linked without a fresh code to it; a code to
another address completing it; a link entered without "Welcome back", or a session waiting for
it reaching anything but its four routes; "This isn't my account" touching more than the way
that just linked; a link nobody accepted surviving its 15 minutes; or two sign-ins racing past
the locks into two accounts, two rows or a link into a deleting account.
"""

from __future__ import annotations

import asyncio
import base64
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER
from app.hosted.auth.linking import SessionSpec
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

KEY = base64.b64encode(b"l" * 32).decode("ascii")
ORIGIN = "https://reader.example"
METHODS = "google,apple,email"


def _rows(database: str, query: str, *args) -> list[tuple]:
    with psycopg.connect(database) as conn:
        return conn.execute(query, args).fetchall()


def _csrf(client: TestClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE)}


def _web(app: App, subject: str, email: str, *, client: TestClient | None = None,
         **claims) -> tuple[TestClient, object]:
    """A web sign-in through the real routes; the client and the callback's answer."""
    client = client or app.client()
    app.provider.subject, app.provider.email = subject, email
    app.provider.claim_overrides = {"auth_time": int(app.clock().timestamp()), **claims}
    try:
        started = client.get("/api/auth/login", follow_redirects=False)
        query = app.provider.observe_authorization_url(started.headers["location"])
        callback = client.get("/api/auth/callback",
                              params={"state": query["state"], "code": "c"},
                              follow_redirects=False)
    finally:
        app.provider.claim_overrides = {}
    return client, callback


def _owner_account(database, roles, tmp_path, *, subject="google-oauth2|owner",
                   email="owner@gmail.com", auto_link="on") -> uuid.UUID:
    """The owner's account, made while nothing links, with its setting."""
    first = App(database, roles, tmp_path, sign_in_methods=METHODS)
    with first.client():
        client, callback = _web(first, subject, email)
        assert callback.headers["location"] == "/"
        owner = uuid.UUID(client.get("/api/auth/session").json()["user"]["id"])
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE users SET auto_link = %s WHERE id = %s", (auto_link, owner))
    return owner


def _linking(database, roles, tmp_path, owner, **settings) -> App:
    return App(database, roles, tmp_path, sign_in_methods=METHODS, auto_link="preview",
               sign_in_preview_owners=str(owner), link_address_key=KEY, **settings)


def _phone(app: App, subject: str, email: str, platform: str = "ios", **claims):
    phone = Native(app, platform)
    return phone, phone.sign_in(subject, email=email, **claims)


def _identities(database, owner) -> list[tuple]:
    return _rows(database, "SELECT subject, linked_via, accepted_at IS NOT NULL"
                           " FROM external_identities WHERE owner_id = %s"
                           " ORDER BY linked_via <> 'created', linked_at, subject",
                 owner)


# ---- with the defaults ------------------------------------------------------------------------


def test_with_linking_off_an_unknown_identity_is_answered_exactly_as_before(
        database, roles, tmp_path) -> None:
    """Q1: the web makes the account at once, the apps answer identity_unknown with a create
    ticket and nothing more, with and without a usable address, even when it matches."""
    owner = _owner_account(database, roles, tmp_path)
    app = App(database, roles, tmp_path, sign_in_methods=METHODS)
    with app.client():
        for subject, email in (("email|match", "owner@gmail.com"), ("apple|001.none", None)):
            _client, callback = _web(app, subject, email, email_verified=email is not None)
            assert (callback.status_code, callback.headers["location"]) == (303, "/")
        for subject, email in (("email|match-app", "owner@gmail.com"), ("apple|002.none", "")):
            _phone_, answer = _phone(app, subject, email)
            assert answer.status_code == 409
            assert set(answer.json()["detail"]) == {"code", "provider", "create_ticket"}
    assert _identities(database, owner) == [("google-oauth2|owner", "created", False)]
    assert _rows(database, "SELECT count(*) FROM sessions WHERE entry_pending")[0][0] == 0


def test_under_preview_a_match_into_any_other_account_is_answered_as_before(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    someone = _owner_account(database, roles, tmp_path, subject="google-oauth2|someone",
                             email="someone@gmail.com")
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        _client, callback = _web(app, "email|other", "someone@gmail.com")
        assert callback.headers["location"] == "/"
    assert _identities(database, someone) == [("google-oauth2|someone", "created", False)]


# ---- row 10: a strong match links, pending "Welcome back" -------------------------------------


def test_a_strong_match_links_and_waits_for_welcome_back_on_the_web(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "email|owner-code", "Owner@Gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        session = client.get("/api/auth/session").json()
        assert set(session) == {"entry", "expires_at", "linked"}
        assert session["entry"] == "pending"
        linked = session["linked"]
        assert (linked["method"], linked["email_hint"], linked["other_methods"],
                linked["books"], linked["conversations"]) == (
            "email", "O•••@Gmail.com", ["google"], 0, 0)
        assert linked["devices"] == 1
        # Nothing of the account while it waits.
        for method, path in (("GET", "/api/books"), ("GET", "/api/account/export"),
                             ("GET", "/api/auth/identities"), ("POST", "/api/account/keep")):
            refused = client.request(method, path, headers=_csrf(client))
            assert (refused.status_code, refused.json()["detail"]) == (
                403, {"code": "entry_pending"}), path
        assert _identities(database, owner)[-1] == ("email|owner-code", "auto", False)
        notice = _rows(database, "SELECT kind, automatic, client_kind FROM identity_notices"
                                 " WHERE owner_id = %s", owner)
        assert notice == [("identity_added", True, "web")]
        assert _rows(database, "SELECT metadata FROM audit_events WHERE owner_id = %s AND"
                               " action = 'identity.link'", owner) == [
            ({"reason_code": "auto_email_web"},)]
        # "Yes, that's mine": entered, and on probation from now.
        assert client.post("/api/auth/entry/accept").status_code == 403      # its CSRF token
        assert client.post("/api/auth/entry/accept", headers=_csrf(client)).status_code == 204
        entered = client.get("/api/auth/session").json()
        assert entered["entry"] is None and entered["user"]["id"] == str(owner)
        assert entered["probation"]["method"] == "email"
        assert client.get("/api/books").status_code == 200
        assert _identities(database, owner)[-1] == ("email|owner-code", "auto", True)


def test_an_emailed_code_in_the_apps_links_only_with_its_setting(database, roles,
                                                                  tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        _p, answer = _phone(app, "email|app-code", "owner@gmail.com")
        assert answer.status_code == 409
        assert answer.json()["detail"]["hint"] == "o•••@gmail.com"
    allowed = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with allowed.client():
        phone, answer = _phone(allowed, "email|app-code-2", "owner@gmail.com")
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["entry"] == "pending"
        assert body["linked"]["other_methods"] == ["google"]
        assert phone.request("GET", "/api/books").json()["detail"] == {"code": "entry_pending"}
        assert phone.request("POST", "/api/auth/entry/accept").status_code == 204
        assert phone.request("GET", "/api/books").status_code == 200


# ---- choice, refusal --------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["two_accounts", "weak_match", "setting_off", "fresh_email",
                                  "cap"])
def test_anything_short_of_one_clear_strong_match_is_the_choice_screen(
        database, roles, tmp_path, case) -> None:
    owner = _owner_account(database, roles, tmp_path,
                           auto_link="off" if case == "setting_off" else "on")
    if case == "two_accounts":
        with psycopg.connect(database) as conn:
            other = uuid.uuid4()
            conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Other')", (other,))
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                         " email_verified, email_normalized, email_strength, email_checked_at)"
                         " VALUES (%s, %s, 'apple|009.other', 'owner@gmail.com', true,"
                         " 'owner@gmail.com', 'weak', now())", (other, ISSUER))
    if case == "weak_match":
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE external_identities SET email_strength = 'weak'"
                         " WHERE owner_id = %s", (owner,))
    if case == "fresh_email":
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE external_identities SET subject = 'email|fresh'"
                         " WHERE owner_id = %s", (owner,))
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        if case == "cap":
            for n in range(3):
                client, callback = _web(app, f"email|cap{n}", "owner@gmail.com")
                assert callback.headers["location"] == "/?signin=linked"
                client.post(f"/api/auth/identities/{_last(database, owner)}/not-mine",
                            headers=_csrf(client))
        client, callback = _web(app, "email|chooser", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=new-match"
        held = client.get("/api/auth/pending-sign-in").json()
        assert held == {"kind": "new", "method": "email",
                        "email_hint": "o•••@gmail.com"}
        # "Create a new account": same origin only, an ordinary new account.
        assert client.post("/api/auth/create").status_code == 403
        made = client.post("/api/auth/create", headers={"Origin": ORIGIN})
        assert made.json() == {"status": "created"}
        mine = uuid.UUID(client.get("/api/auth/session").json()["user"]["id"])
        assert mine != owner
        assert client.post("/api/auth/create", headers={"Origin": ORIGIN}).status_code == 404
    assert ("email|chooser", "auto", False) not in _identities(database, owner)


def _last(database, owner) -> str:
    return str(_rows(database, "SELECT id FROM external_identities WHERE owner_id = %s"
                               " AND linked_via <> 'created' ORDER BY linked_at DESC LIMIT 1",
                     owner)[0][0])


def test_an_account_waiting_to_be_erased_is_never_linked_into(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE users SET status = 'deleting', erase_after = now() + interval"
                     " '30 days' WHERE id = %s", (owner,))
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    users = _rows(database, "SELECT count(*) FROM users")[0][0]
    with app.client():
        _client, callback = _web(app, "email|late", "owner@gmail.com")
        assert callback.headers["location"].startswith("/?signin=deleting&on=")
        _p, answer = _phone(app, "email|late-app", "owner@gmail.com")
        assert answer.status_code == 403
        assert answer.json()["detail"]["code"] == "account_deleting"
    assert _identities(database, owner) == [("google-oauth2|owner", "created", False)]
    assert _rows(database, "SELECT count(*) FROM users")[0][0] == users     # nobody new


# ---- row 9: confirm by a fresh emailed code ---------------------------------------------------


def test_a_weak_address_links_only_after_a_fresh_code_to_that_address(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "apple|001.weak", "owner@gmail.com",
                                email_verified="true")
        assert callback.headers["location"] == "/?signin=confirm-email"
        assert client.get("/api/auth/pending-sign-in").json() == {
            "kind": "confirm", "method": "apple", "email_hint": "o•••@gmail.com"}
        started = client.get("/api/auth/login", params={"confirm": "1"}, follow_redirects=False)
        query = parse_qs(urlsplit(started.headers["location"]).query)
        assert (query["connection"], query["login_hint"]) == (["email"], ["owner@gmail.com"])
        app.provider.observe_authorization_url(started.headers["location"])
        app.provider.subject, app.provider.email = "email|proof", "owner@gmail.com"
        done = client.get("/api/auth/callback", params={"state": query["state"][0], "code": "c"},
                          follow_redirects=False)
        assert done.headers["location"] == "/?signin=linked"
        # The Apple identity joined, by the code; the emailed-code identity was proof only.
        assert ("apple|001.weak", "confirmed_code", False) in _identities(database, owner)
        assert not _rows(database, "SELECT 1 FROM external_identities WHERE subject = 'email|proof'")
        assert client.get("/api/auth/session").json()["linked"]["method"] == "apple"


def test_a_code_to_another_address_never_completes_the_ticket(database, roles,
                                                              tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "apple|001.weak-app", "owner@gmail.com",
                               email_verified="true")
        detail = answer.json()["detail"]
        assert (answer.status_code, detail["code"], detail["email"]) == (
            409, "confirm_email", "owner@gmail.com")
        started = phone.start()
        token = app.id_token(subject="email|elsewhere", nonce=started["nonce"],
                             email="else@gmail.com")
        other = phone.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": phone.device,
            "confirm_ticket": detail["confirm_ticket"]}, headers={"X-Mothli-Client": phone.header})
        # Not proof: an ordinary sign-in of that other address (no match there: not linked).
        assert other.status_code == 409 or other.status_code == 200
        assert ("apple|001.weak-app", "confirmed_code", False) not in _identities(database, owner)
        assert not _rows(database, "SELECT 1 FROM pending_identities WHERE kind = 'confirm'")


# ---- "This isn't my account", and links nobody accepted --------------------------------------


def test_this_isnt_my_account_removes_only_that_way_and_offers_a_new_account(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        owner_web, _cb = _web(app, "google-oauth2|owner", "owner@gmail.com")
        phone, answer = _phone(app, "email|stranger", "owner@gmail.com")
        assert answer.json()["entry"] == "pending"
        stranger = _last(database, owner)
        gone = phone.request("POST", f"/api/auth/identities/{stranger}/not-mine")
        assert gone.json()["status"] == "removed"
        assert phone.request("GET", "/api/auth/session").status_code == 401
        # The owner's ways, setting and sessions are as they were; they are told.
        assert _identities(database, owner) == [("google-oauth2|owner", "created", False)]
        assert _rows(database, "SELECT auto_link FROM users WHERE id = %s", owner) == [("on",)]
        assert owner_web.get("/api/auth/session").status_code == 200
        assert [(n["kind"], n["reason"]) for n in
                owner_web.get("/api/auth/session").json()["notices"]] == [
            ("identity_removed", "not_mine")]
        # "Create a new account" for that identity alone.
        made = phone.client.post("/api/auth/native/create", json={
            "create_ticket": gone.json()["create_ticket"], "device_id": phone.device},
            headers={"X-Mothli-Client": phone.header})
        assert made.status_code == 200
        assert made.json()["user"]["id"] != str(owner)


def test_a_link_nobody_accepted_goes_after_15_minutes(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "email|ignored", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        # Within the 15 minutes, signing in through it again waits for "Welcome back" again.
        app.clock.value += timedelta(minutes=5)
        again, callback = _web(app, "email|ignored", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        assert again.get("/api/auth/session").json()["entry"] == "pending"
        app.clock.value += timedelta(minutes=16)
        owner_web, _cb = _web(app, "google-oauth2|owner", "owner@gmail.com")
        owner_web.get("/api/auth/session")
        assert _identities(database, owner) == [("google-oauth2|owner", "created", False)]
        assert _rows(database, "SELECT metadata FROM audit_events WHERE owner_id = %s"
                               " AND action = 'identity.unlink'", owner) == [
            ({"reason_code": "not_accepted"},)]
        assert _rows(database, "SELECT reason, email_hint FROM identity_notices WHERE"
                               " owner_id = %s AND kind = 'identity_removed'", owner) == [
            ("not_accepted", "o•••@gmail.com")]
        assert again.get("/api/auth/session").status_code == 401


# ---- the decision itself, and its locks (AUTO_LINK=on only through the repository) ------------


def _on(app: App):
    return app.settings.model_copy(update={"auto_link": "on"})


def _spec(now) -> SessionSpec:
    return SessionSpec(session_digest=digest_token(new_token()),
                       csrf_digest=digest_token(new_token()), issuer=ISSUER, client_kind="web",
                       expires_at=now + timedelta(hours=1))


def _claims(subject: str, email: str | None, verified: bool = True) -> IdentityClaims:
    return IdentityClaims(issuer=ISSUER, subject=subject, display_name="Made-up", email=email,
                          email_verified=verified)


def test_with_linking_on_no_match_makes_an_account_and_no_address_is_a_choice(
        database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods=METHODS, link_address_key=KEY,
              auto_link="preview", sign_in_preview_owners=str(uuid.uuid4()))
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    made = asyncio.run(repository.decide_link(_claims("email|alone", "alone@gmail.com"),
                                              settings=_on(app), spec=_spec(now), now=now))
    assert made.kind == "create" and made.session_id is not None
    hidden = asyncio.run(repository.decide_link(_claims("apple|001.hidden", None, False),
                                                settings=_on(app), spec=_spec(now), now=now))
    assert (hidden.kind, hidden.hint) == ("choice", None)


def test_two_unknown_identities_with_one_strong_address_make_one_account(
        database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods=METHODS, link_address_key=KEY,
              auto_link="preview", sign_in_preview_owners=str(uuid.uuid4()))
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()

    async def both():
        return await asyncio.gather(*(
            repository.decide_link(_claims(subject, "twin@gmail.com"), settings=_on(app),
                                   spec=_spec(now), now=now)
            for subject in ("email|twin-a", "email|twin-b")))

    outcomes = asyncio.run(both())
    assert sorted(o.kind for o in outcomes) == ["choice", "create"]
    assert _rows(database, "SELECT count(DISTINCT owner_id) FROM external_identities"
                           " WHERE email_normalized = 'twin@gmail.com'")[0][0] == 1


def test_one_identity_racing_itself_makes_one_row(database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods=METHODS, link_address_key=KEY,
              auto_link="preview", sign_in_preview_owners=str(uuid.uuid4()))
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()

    async def twice():
        return await asyncio.gather(*(
            repository.decide_link(_claims("email|self", "self@gmail.com"), settings=_on(app),
                                   spec=_spec(now), now=now) for _ in range(2)))

    outcomes = asyncio.run(twice())
    assert sorted(o.kind for o in outcomes) == ["create", "known"]
    assert _rows(database, "SELECT count(*) FROM external_identities"
                           " WHERE subject = 'email|self'")[0][0] == 1


@pytest.mark.parametrize("change", ["deletion", "setting_off"])
def test_a_link_against_a_change_to_the_account_never_lands_after_it(
        database, roles, tmp_path, change) -> None:
    """Deletion asked, or the setting turned off, under the account's row lock: a link decided
    after it is refused, never a linked session into a deleting account."""
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()

    async def race():
        if change == "deletion":
            first = repository.request_deletion(owner_id=owner, now=now)
        else:
            first = repository.set_auto_link(owner_id=owner, state="off", now=now)
        await first
        return await repository.decide_link(_claims("email|racer", "owner@gmail.com"),
                                            settings=app.settings, spec=_spec(now), now=now)

    outcome = asyncio.run(race())
    assert outcome.kind == ("deleting" if change == "deletion" else "choice")
    assert _rows(database, "SELECT count(*) FROM sessions WHERE owner_id = %s"
                           " AND entry_pending", owner)[0][0] == 0


def test_the_backfill_records_what_a_sign_in_would(database, tmp_path) -> None:
    from app.hosted.address_backfill import backfill_addresses

    owner = uuid.uuid4()
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Old')", (owner,))
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                     " email_verified) VALUES (%s, %s, 'google-oauth2|old', 'Old@Gmail.com',"
                     " true)", (owner, ISSUER))
    assert backfill_addresses(database) >= 1
    assert _rows(database, "SELECT email_normalized, email_strength FROM external_identities"
                           " WHERE subject = 'google-oauth2|old'") == [("old@gmail.com", "strong")]
    assert backfill_addresses(database) == 0


# ---- the states of a way of signing in (ADR 0053) at the decision --------------------------------


def test_only_a_way_open_to_new_readers_links_and_only_live_ways_are_candidates(
        database, roles, tmp_path) -> None:
    """The new identity's way is checked as every candidate's is: a way closed to new readers
    (or stopped) never makes a link, and an identity of a way its account can no longer sign in
    with (stopped, or a former preview way) is no candidate."""
    owner = _owner_account(database, roles, tmp_path)
    app = App(database, roles, tmp_path, sign_in_methods="google,email",
              sign_in_methods_existing="apple", link_address_key=KEY, auto_link="preview",
              sign_in_preview_owners=str(owner))
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    closed = asyncio.run(repository.decide_link(_claims("apple|001.closed", "owner@gmail.com"),
                                                settings=_on(app), spec=_spec(now), now=now))
    assert closed.kind == "not_applicable"
    # The owner's only matching identity becomes a former preview way's: no candidate, so the
    # same address now makes a new account rather than a link.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE external_identities SET subject = 'apple|001.owner' WHERE owner_id"
                     " = %s", (owner,))
    later = App(database, roles, tmp_path, sign_in_methods="google,email", link_address_key=KEY,
                auto_link="preview", sign_in_preview_owners=str(uuid.uuid4()),
                sign_in_preview_methods="apple")
    made = asyncio.run(repository.decide_link(_claims("email|after", "owner@gmail.com"),
                                              settings=_on(later), spec=_spec(now), now=now))
    assert made.kind == "create" and made.owner_id != owner


def test_a_link_waiting_for_welcome_back_is_not_completed_once_its_way_closes(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "email|waits", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
    closed = App(database, roles, tmp_path, sign_in_methods="google,apple",
                 sign_in_methods_existing="email", auto_link="preview",
                 sign_in_preview_owners=str(owner), link_address_key=KEY)
    with closed.client():
        same = closed.client()
        same.cookies = client.cookies
        refused = same.post("/api/auth/entry/accept", headers=_csrf(same))
        assert (refused.status_code, refused.json()) == (
            403, {"detail": {"code": "method_closed", "reason": "existing_only"}})
        # Nor is it resumed by signing in through it again: it is no existing way.
        again = Native(closed).sign_in("email|waits", email="owner@gmail.com")
        assert again.json() == {"detail": {"code": "method_closed", "reason": "existing_only"}}
        _client, back = _web(closed, "email|waits", "owner@gmail.com")
        assert back.headers["location"] == "/?signin=existing-only"
    assert _identities(database, owner)[-1] == ("email|waits", "auto", False)
