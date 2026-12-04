"""A link is entered only by "Yes, that's mine" (ADR 0054), against a real PostgreSQL, the real
routes on the web and in the apps, and the sign-in role exactly as the deployment grants it: the
review of the linking step. Made-up identities only.

The break it catches: a create ticket that enters an account instead of making one; a sign-in
through a waiting link that becomes an ordinary session after anything changed during the wait;
a link accepted after its 15 minutes, or a waiting session outliving them; a link that lands
without its match, or a lock order that deadlocks, when two requests really run at once; links
nobody accepted counted as ways; a confirm ticket completed by anything but a fresh, strong code
to the same address in the same install into the same one account; and the decision's rows the
first tests reached only by luck.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from datetime import timedelta

import psycopg
import pytest

from app.hosted.auth.repository import IdentityKnownError, PostgresAuthRepository
from app.hosted.auth.shapes import NativeSession, PendingEntry
from app.hosted.auth.tokens import digest_token, new_token
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_linking_postgres import (
    KEY,
    METHODS,
    ORIGIN,
    _claims,
    _csrf,
    _identities,
    _last,
    _on,
    _owner_account,
    _phone,
    _rows,
    _spec,
    _web,
)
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


def _linking(database, roles, tmp_path, owner, **settings) -> App:
    """Linking under preview for ``owner``'s account, any setting changed."""
    values = {"sign_in_methods": METHODS, "auto_link": "preview",
              "sign_in_preview_owners": str(owner), "link_address_key": KEY, **settings}
    return App(database, roles, tmp_path, **values)


def _entered_in(database, owner) -> int:
    """Sessions of ``owner`` that are entered and live."""
    return _rows(database, "SELECT count(*) FROM sessions WHERE owner_id = %s AND NOT"
                           " entry_pending AND revoked_at IS NULL", owner)[0][0]


def _waits(database: str, kind: str | None, count: int = 1) -> bool:
    """Whether ``count`` requests wait on a lock (of ``kind``; any kind with None: a second
    waiter on one row waits on its tuple)."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if _rows(database, "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type ="
                           " 'Lock' AND (%s::text IS NULL OR wait_event = %s)",
                 kind, kind)[0][0] >= count:
            return True
        time.sleep(0.05)
    return False


def _in_thread(call):
    outcome = {}

    def run():
        try:
            outcome["value"] = asyncio.run(call())
        except Exception as exc:  # noqa: BLE001 - the test reads it
            outcome["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


# ---- B1: a create ticket makes an account or nothing --------------------------------------------


def test_a_create_ticket_never_enters_the_account_it_was_refused_from_in_the_apps(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "email|disowned", "owner@gmail.com")
        assert answer.json()["entry"] == "pending"
        gone = phone.request("POST", f"/api/auth/identities/{_last(database, owner)}/not-mine")
        ticket = gone.json()["create_ticket"]
        # The same way signs in again (another try of the app): it links again, and waits.
        again, answer = _phone(app, "email|disowned", "owner@gmail.com")
        assert answer.json()["entry"] == "pending"
        entered = _entered_in(database, owner)
        made = phone.client.post("/api/auth/native/create", json={
            "create_ticket": ticket, "device_id": phone.device},
            headers={"X-Mothli-Client": phone.header})
        assert (made.status_code, made.json()) == (409, {"detail": {"code": "identity_known"}})
        assert _entered_in(database, owner) == entered
        assert ("email|disowned", "auto", False) in _identities(database, owner)


def test_a_create_ticket_never_enters_the_account_it_was_refused_from_on_the_web(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        first, callback = _web(app, "email|disowned-web", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        gone = first.post(f"/api/auth/identities/{_last(database, owner)}/not-mine",
                          headers=_csrf(first))
        assert gone.json() == {"status": "removed"}
        _second, callback = _web(app, "email|disowned-web", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        entered = _entered_in(database, owner)
        made = first.post("/api/auth/create", headers={"Origin": ORIGIN})
        assert (made.status_code, made.json()) == (409, {"detail": {"code": "identity_known"}})
        assert first.get("/api/auth/session").status_code == 401
        assert _entered_in(database, owner) == entered


def test_creating_for_an_identity_an_account_holds_makes_nothing(database, roles,
                                                                  tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    repository = PostgresAuthRepository(roles[0])
    users = _rows(database, "SELECT count(*) FROM users")[0][0]
    with pytest.raises(IdentityKnownError):
        asyncio.run(repository.create_identity_account(
            _claims("google-oauth2|owner", "owner@gmail.com"), now=App(
                database, roles, tmp_path).clock()))
    assert _rows(database, "SELECT count(*) FROM users")[0][0] == users
    assert owner is not None


# ---- B2: anything that changed during the wait: the link goes, the sign-in is decided afresh ----


CHANGES = ["deletion", "suspended", "linking_off", "setting_off", "match_gone", "match_stopped",
           "out_of_preview", "second_account", "fresh_email_way", "fifth_way"]


@pytest.mark.parametrize("change", CHANGES)
def test_a_waiting_link_is_never_an_ordinary_session_after_a_change(
        database, roles, tmp_path, change) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        waiting, callback = _web(app, "email|waits", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
    waited = _last(database, owner)
    settings = {}
    with psycopg.connect(database) as conn:
        if change == "deletion":
            conn.execute("UPDATE users SET status = 'deleting', erase_after = now() + interval"
                         " '30 days' WHERE id = %s", (owner,))
        elif change == "suspended":
            conn.execute("UPDATE users SET status = 'suspended' WHERE id = %s", (owner,))
        elif change == "setting_off":
            conn.execute("UPDATE users SET auto_link = 'off' WHERE id = %s", (owner,))
        elif change == "match_gone":
            conn.execute("UPDATE external_identities SET email_normalized = 'elsewhere@gmail.com'"
                         " WHERE owner_id = %s AND subject = 'google-oauth2|owner'", (owner,))
        elif change == "fresh_email_way":
            # A strong emailed-code way on the same address, made just now (row 8).
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                         " email_verified, email_normalized, email_strength, email_checked_at,"
                         " linked_via, confirmed_at, accepted_at) VALUES (%s, %s, 'email|fresh',"
                         " 'owner@gmail.com', true, 'owner@gmail.com', 'strong', now(), 'added',"
                         " now(), now())", (owner, ISSUER))
        elif change == "fifth_way":
            for n in range(4):
                conn.execute("INSERT INTO external_identities (owner_id, issuer, subject,"
                             " linked_via, confirmed_at, accepted_at) VALUES (%s, %s, %s,"
                             " 'added', now(), now())", (owner, ISSUER, f"apple|00{n}.many"))
        elif change == "second_account":
            other = uuid.uuid4()
            conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Other')", (other,))
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                         " email_verified, email_normalized, email_strength, email_checked_at)"
                         " VALUES (%s, %s, 'google-oauth2|other', 'owner@gmail.com', true,"
                         " 'owner@gmail.com', 'strong', now())", (other, ISSUER))
    if change == "linking_off":
        settings = {"auto_link": "off"}
    if change == "match_stopped":
        settings = {"sign_in_stopped": "google"}
    if change == "out_of_preview":
        settings = {"sign_in_preview_owners": str(uuid.uuid4())}
    after = _linking(database, roles, tmp_path, owner, **settings)
    with after.client():
        after.clock.value += timedelta(minutes=2)
        # Its own session cannot accept it either.
        stale = after.client()
        stale.cookies = waiting.cookies
        if change not in ("match_stopped",):
            assert stale.post("/api/auth/entry/accept", headers=_csrf(stale)).json() == {
                "detail": {"code": "not_pending"}} or change in ("deletion", "suspended")
        again, callback = _web(after, "email|waits", "owner@gmail.com")
        place = callback.headers["location"]
        expected = {"deletion": "/?signin=deleting&on=", "suspended": "/?signin=new-match",
                    "setting_off": "/?signin=new-match", "second_account": "/?signin=new-match",
                    "fresh_email_way": "/?signin=new-match", "fifth_way": "/?signin=new-match"}
        assert place.startswith(expected.get(change, "/")), place
        session = again.get("/api/auth/session")
        if session.status_code == 200 and session.json().get("user"):
            assert session.json()["user"]["id"] != str(owner)
    # The waiting link was removed, never entered; nothing of the account was entered by it.
    assert not _rows(database, "SELECT 1 FROM external_identities WHERE id = %s", waited)
    assert _rows(database, "SELECT count(*) FROM sessions WHERE identity_id = %s AND NOT"
                           " entry_pending", waited)[0][0] == 0


def test_a_waiting_link_into_an_account_now_deleting_is_answered_so_in_the_apps(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "email|waits-app", "owner@gmail.com")
        assert answer.json()["entry"] == "pending"
        waited = _last(database, owner)
        asyncio.run(PostgresAuthRepository(roles[0]).request_deletion(owner_id=owner,
                                                                      now=app.clock()))
        assert phone.request("POST", "/api/auth/entry/accept").status_code in (401, 409)
        _again, answer = _phone(app, "email|waits-app", "owner@gmail.com")
        assert (answer.status_code, answer.json()["detail"]["code"]) == (403, "account_deleting")
    assert not _rows(database, "SELECT 1 FROM external_identities WHERE id = %s", waited)
    assert _entered_in(database, owner) == 0


# ---- S1: the link's own 15 minutes --------------------------------------------------------------


def test_a_link_is_accepted_only_within_its_own_15_minutes(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        first, callback = _web(app, "email|late-yes", "owner@gmail.com")
        linked_at = app.clock()
        assert _rows(database, "SELECT expires_at FROM sessions WHERE owner_id = %s AND"
                               " entry_pending", owner) == [(linked_at + timedelta(minutes=15),)]
        app.clock.value += timedelta(minutes=14)
        again, callback = _web(app, "email|late-yes", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        # The resumed session ends with the link, not 15 minutes after the resumption.
        assert again.get("/api/auth/session").json()["expires_at"] == (
            linked_at + timedelta(minutes=15)).isoformat()
        app.clock.value += timedelta(minutes=2)
        assert again.post("/api/auth/entry/accept", headers=_csrf(again)).status_code == 401
        assert first.get("/api/auth/session").status_code == 401
    assert ("email|late-yes", "auto", True) not in _identities(database, owner)


def test_accept_after_the_links_15_minutes_is_refused_even_from_a_live_session(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    with app.client():
        client, _callback = _web(app, "email|old-link", "owner@gmail.com")
        identity = uuid.UUID(_last(database, owner))
        session = _rows(database, "SELECT id FROM sessions WHERE identity_id = %s", identity)[0][0]
        with psycopg.connect(database) as conn:          # as if its session had lived on
            conn.execute("UPDATE sessions SET expires_at = expires_at + interval '1 hour'"
                         " WHERE id = %s", (session,))
        later = app.clock() + timedelta(minutes=16)
        assert asyncio.run(repository.accept_entry(
            owner_id=owner, session_id=session, identity_id=identity,
            expires_at=later + timedelta(hours=1), now=later,
            settings=app.settings)) == "not_pending"
    assert not _rows(database, "SELECT 1 FROM external_identities WHERE id = %s", identity)


def test_a_sign_in_through_a_link_past_its_time_removes_it_with_no_owner_visit(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        _client, _callback = _web(app, "email|day-eight", "owner@gmail.com")
        old = _last(database, owner)
        app.clock.value += timedelta(days=8)
        again, callback = _web(app, "email|day-eight", "owner@gmail.com")
        # The old link went at this sign-in; this one is decided afresh (a new link, waiting).
        assert callback.headers["location"] == "/?signin=linked"
        assert not _rows(database, "SELECT 1 FROM external_identities WHERE id = %s", old)
        assert again.get("/api/auth/session").json()["entry"] == "pending"
    assert _rows(database, "SELECT metadata FROM audit_events WHERE target_id = %s AND"
                           " action = 'identity.unlink'", old) == [
        ({"reason_code": "not_accepted"},)]


# ---- S2: really at once (two connections, a barrier) -------------------------------------------


def _two_way_owner(database, roles, tmp_path) -> uuid.UUID:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                     " email_verified, email_normalized, email_strength, email_checked_at,"
                     " linked_via, confirmed_at, accepted_at) VALUES (%s, %s, 'apple|001.keep',"
                     " 'keep@icloud.com', true, 'keep@icloud.com', 'strong', now(), 'added',"
                     " now(), now())", (owner, ISSUER))
    return owner


def test_a_link_against_a_remove_of_its_match_that_lands_first(database, roles,
                                                                tmp_path) -> None:
    owner = _two_way_owner(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    with psycopg.connect(database) as remover:
        # A Remove of the matching way, holding the account's row, not yet committed.
        remover.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (owner,))
        remover.execute("DELETE FROM external_identities WHERE owner_id = %s AND subject ="
                        " 'google-oauth2|owner'", (owner,))
        thread, outcome = _in_thread(lambda: repository.decide_link(
            _claims("email|racing-remove", "owner@gmail.com"), settings=_on(app),
            spec=_spec(now), now=now))
        assert _waits(database, "transactionid")
        remover.commit()
    thread.join(15)
    assert outcome["value"].kind == "choice"
    assert ("email|racing-remove", "auto", False) not in _identities(database, owner)


def test_a_link_against_a_remove_that_waits_for_it(database, roles, tmp_path) -> None:
    owner = _two_way_owner(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock() + timedelta(minutes=1)       # later than the account's own ways
    google = _rows(database, "SELECT id FROM external_identities WHERE subject ="
                             " 'google-oauth2|owner'")[0][0]
    with psycopg.connect(database) as holder:
        holder.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (owner,))
        linking, linked = _in_thread(lambda: repository.decide_link(
            _claims("email|first-in", "owner@gmail.com"), settings=_on(app), spec=_spec(now),
            now=now))
        assert _waits(database, "transactionid", 1)
        removing, removed = _in_thread(lambda: repository.remove_identity(
            owner_id=owner, identity_id=google, session_id=uuid.uuid4(), client_kind="web",
            now=now, recent=True))
        assert _waits(database, None, 2)
        holder.rollback()
    linking.join(15)
    removing.join(15)
    pair = (linked["value"].kind, removed["value"])
    # Whichever came first, never a link that landed after its match was removed.
    assert pair in (("link", "confirm_newer_first"), ("choice", "removed")), pair


def test_adding_a_way_against_a_link_for_the_same_address_makes_no_second_account(
        database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods=METHODS, link_address_key=KEY,
              auto_link="preview", sign_in_preview_owners=str(uuid.uuid4()))
    repository = PostgresAuthRepository(roles[0])
    reader = _owner_account(database, roles, tmp_path, subject="google-oauth2|adder",
                            email="adder@example.org")
    now = app.clock()
    session = uuid.uuid4()
    added = _claims("email|added-way", "new@gmail.com")
    assert asyncio.run(repository.prepare_link(
        owner_id=reader, session_id=session, claims=added,
        digest=digest_token(new_token()), now=now)) == "pending"
    with psycopg.connect(database) as holder:
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       ("mothli.address:new@gmail.com",))
        adding, add = _in_thread(lambda: repository.confirm_link(
            owner_id=reader, session_id=session, client_kind="web",
            methods=("google", "apple", "email"), now=now))
        assert _waits(database, "advisory", 1)
        deciding, decided = _in_thread(lambda: repository.decide_link(
            _claims("email|second-way", "new@gmail.com"), settings=_on(app), spec=_spec(now),
            now=now))
        assert _waits(database, "advisory", 2)
        holder.rollback()
    adding.join(15)
    deciding.join(15)
    assert add["value"][0] == "added"
    # Decided after the addition, under its lock: never a second account for the address.
    assert decided["value"].kind != "create"
    assert _rows(database, "SELECT count(DISTINCT owner_id) FROM external_identities"
                           " WHERE email_normalized = 'new@gmail.com'")[0][0] == 1


def test_an_address_change_and_a_link_never_deadlock(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()

    async def together(round_: int):
        moved = _claims("google-oauth2|owner",
                        "owner@gmail.com" if round_ % 2 else "moved@gmail.com")
        return await asyncio.gather(
            repository.resolve_identity(moved, now=now),
            repository.decide_link(_claims(f"email|meets{round_}", "moved@gmail.com"),
                                   settings=_on(app), spec=_spec(now), now=now),
            repository.decide_link(_claims(f"email|meets-b{round_}", "owner@gmail.com"),
                                   settings=_on(app), spec=_spec(now), now=now),
            return_exceptions=True)

    for round_ in range(4):
        results = asyncio.run(together(round_))
        assert not any(isinstance(result, Exception) for result in results), results


@pytest.mark.parametrize("change", ["deletion", "setting_off"])
def test_a_link_against_a_change_that_commits_while_it_waits(database, roles, tmp_path,
                                                              change) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    with psycopg.connect(database) as changer:
        changer.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (owner,))
        if change == "deletion":
            changer.execute("UPDATE users SET status = 'deleting', erase_after = now() +"
                            " interval '30 days' WHERE id = %s", (owner,))
        else:
            changer.execute("UPDATE users SET auto_link = 'off' WHERE id = %s", (owner,))
        thread, outcome = _in_thread(lambda: repository.decide_link(
            _claims("email|meanwhile", "owner@gmail.com"), settings=_on(app), spec=_spec(now),
            now=now))
        assert _waits(database, "transactionid")
        changer.commit()
    thread.join(15)
    assert outcome["value"].kind == ("deleting" if change == "deletion" else "choice")
    assert _rows(database, "SELECT count(*) FROM sessions WHERE owner_id = %s AND entry_pending",
                 owner)[0][0] == 0


def test_the_web_sign_in_that_makes_an_account_takes_the_address_lock(database, roles,
                                                                      tmp_path) -> None:
    App(database, roles, tmp_path)
    repository = PostgresAuthRepository(roles[0])
    with psycopg.connect(database) as holder:
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       ("mothli.address:locked@gmail.com",))
        thread, outcome = _in_thread(lambda: repository.resolve_identity(
            _claims("email|locked", "locked@gmail.com"), now=App(
                database, roles, tmp_path).clock()))
        assert _waits(database, "advisory")
        assert "value" not in outcome
        holder.rollback()
    thread.join(15)
    assert "value" in outcome


# ---- S5, S6: linking off with a code in flight; links nobody accepted are no ways --------------


@pytest.mark.parametrize("key", [True, False])
def test_with_linking_switched_off_a_code_in_flight_signs_in_again(database, roles, tmp_path,
                                                                    key) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "apple|001.flight", "owner@gmail.com",
                                email_verified="true")
        assert callback.headers["location"] == "/?signin=confirm-email"
    off = App(database, roles, tmp_path, sign_in_methods=METHODS,
              **({"link_address_key": KEY} if key else {}))
    with off.client():
        returning = off.client()
        returning.cookies = client.cookies
        started = returning.get("/api/auth/login", follow_redirects=False)
        query = off.provider.observe_authorization_url(started.headers["location"])
        off.provider.subject, off.provider.email = "email|flight-proof", "owner@gmail.com"
        done = returning.get("/api/auth/callback", params={"state": query["state"], "code": "c"},
                             follow_redirects=False)
        assert done.headers["location"] == "/?signin=again"
    assert not _rows(database, "SELECT 1 FROM pending_identities")
    assert ("apple|001.flight", "confirmed_code", False) not in _identities(database, owner)


def test_links_nobody_accepted_in_time_are_no_ways(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        for n in range(4):
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_at,"
                         " linked_via) VALUES (%s, %s, %s, now() - interval '2 hours', 'auto')",
                         (owner, ISSUER, f"apple|00{n}.stale"))
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE external_identities SET linked_at = %s WHERE subject LIKE"
                     " 'apple|%%.stale'", (now - timedelta(hours=2),))
    outcome = asyncio.run(repository.decide_link(_claims("email|fifth", "owner@gmail.com"),
                                                 settings=_on(app), spec=_spec(now), now=now))
    assert outcome.kind == "link"


# ---- S7: the decision's rows, and every check of confirming by code ----------------------------


def test_row_4_two_strong_accounts_is_the_choice_screen(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    # A second account whose matching identity is strong too (row 5 cannot answer for it).
    other = uuid.uuid4()
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO users (id, display_name, auto_link) VALUES"
                     " (%s, 'Other', 'on')", (other,))
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                     " email_verified, email_normalized, email_strength, email_checked_at,"
                     " linked_at) VALUES (%s, %s, 'google-oauth2|other', 'owner@gmail.com',"
                     " true, 'owner@gmail.com', 'strong', now(), now() - interval '90 days')",
                     (other, ISSUER))
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    outcome = asyncio.run(repository.decide_link(_claims("email|two", "owner@gmail.com"),
                                                 settings=_on(app), spec=_spec(now), now=now))
    assert (outcome.kind, outcome.hint) == ("choice", "o•••@gmail.com")


@pytest.mark.parametrize("case", ["suspended", "five_ways"])
def test_row_7_a_suspended_or_full_account_is_the_choice_screen(database, roles, tmp_path,
                                                                 case) -> None:
    owner = _owner_account(database, roles, tmp_path)
    with psycopg.connect(database) as conn:
        if case == "suspended":
            conn.execute("UPDATE users SET status = 'suspended' WHERE id = %s", (owner,))
        else:
            for n in range(4):
                conn.execute("INSERT INTO external_identities (owner_id, issuer, subject,"
                             " linked_via, accepted_at, confirmed_at) VALUES (%s, %s, %s,"
                             " 'added', now(), now())", (owner, ISSUER, f"apple|00{n}.full"))
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    outcome = asyncio.run(repository.decide_link(_claims("email|full", "owner@gmail.com"),
                                                 settings=_on(app), spec=_spec(now), now=now))
    assert outcome.kind == "choice"


def test_row_2_an_unverified_address_that_matches_is_the_choice_screen(database, roles,
                                                                        tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock()
    outcome = asyncio.run(repository.decide_link(
        _claims("apple|001.unverified", "owner@gmail.com", verified=False), settings=_on(app),
        spec=_spec(now), now=now))
    assert (outcome.kind, outcome.hint) == ("choice", None)


def test_row_9_in_the_apps_waits_for_the_apps_emailed_code_setting(database, roles,
                                                                   tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        _phone_, answer = _phone(app, "apple|001.weak-off", "owner@gmail.com",
                                 email_verified="true")
        assert (answer.status_code, answer.json()["detail"]["code"]) == (409, "identity_unknown")


def test_the_create_page_refuses_a_way_closed_since_the_ticket(database, roles,
                                                               tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path, auto_link="off")
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        client, callback = _web(app, "email|closing", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=new-match"
    closed = App(database, roles, tmp_path, sign_in_methods="google,apple",
                 sign_in_methods_existing="email", link_address_key=KEY, auto_link="preview",
                 sign_in_preview_owners=str(owner))
    with closed.client():
        stale = closed.client()
        stale.cookies = client.cookies
        refused = stale.post("/api/auth/create", headers={"Origin": ORIGIN})
        assert (refused.status_code, refused.json()) == (
            403, {"detail": {"code": "method_closed", "reason": "existing_only"}})


def _confirm(repository, app, *, held, target, proof, settings=None, kind="confirm",
             platform=None, device=None, now=None):
    now = now or app.clock()
    digest = digest_token(new_token())
    asyncio.run(repository.hold_identity(kind=kind, digest=digest, claims=held, now=app.clock(),
                                         target_owner=target if kind == "confirm" else None,
                                         platform=platform, device_id=device))
    ticket = asyncio.run(repository.take_confirm(digest=digest, issuer=ISSUER, now=now))
    if ticket is None:
        return None
    return asyncio.run(repository.complete_confirm(
        ticket=ticket, proof=proof, settings=settings or _on(app), spec=_spec(now), now=now))


@pytest.mark.parametrize("case", ["google_proof", "unverified_proof", "another_address",
                                  "ambiguous_now", "held_way_closed", "expired", "create_kind",
                                  "other_account_now"])
def test_a_confirm_ticket_completes_only_by_a_fresh_strong_code_into_the_same_account(
        database, roles, tmp_path, case) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    held = _claims("apple|001.held", "owner@gmail.com")
    proof = _claims("email|proof", "owner@gmail.com")
    settings, now, kind = None, None, "confirm"
    if case == "google_proof":
        proof = _claims("google-oauth2|proof", "owner@gmail.com")
    elif case == "unverified_proof":
        proof = _claims("email|proof", "owner@gmail.com", verified=False)
    elif case == "another_address":
        proof = _claims("email|proof", "else@gmail.com")
    elif case == "held_way_closed":
        settings = _on(app).model_copy(update={"sign_in_methods": "google,email",
                                               "sign_in_methods_existing": "apple"})
    elif case == "expired":
        now = app.clock() + timedelta(minutes=16)
    elif case == "create_kind":
        kind = "create"
    elif case in ("ambiguous_now", "other_account_now"):
        other = uuid.uuid4()
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO users (id, display_name, auto_link) VALUES"
                         " (%s, 'Other', 'on')", (other,))
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                         " email_verified, email_normalized, email_strength, email_checked_at,"
                         " linked_at) VALUES (%s, %s, 'google-oauth2|other', 'owner@gmail.com',"
                         " true, 'owner@gmail.com', 'strong', now(), now() - interval"
                         " '90 days')", (other, ISSUER))
            if case == "other_account_now":
                conn.execute("UPDATE external_identities SET email_normalized ="
                             " 'elsewhere@gmail.com' WHERE owner_id = %s", (owner,))
    outcome = _confirm(repository, app, held=held, target=owner, proof=proof,
                       settings=settings, kind=kind, now=now)
    assert outcome is None or outcome.kind in ("mismatch", "choice"), outcome
    assert ("apple|001.held", "confirmed_code", False) not in _identities(database, owner)
    # And the ticket was single use: taken once, whatever happened (an expired one is not
    # taken at all).
    if case != "expired":
        assert not _rows(database, "SELECT 1 FROM pending_identities WHERE kind = 'confirm'")


def test_a_confirm_ticket_completes_once_and_only_from_its_own_install(database, roles,
                                                                       tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "apple|001.install", "owner@gmail.com",
                               email_verified="true")
        ticket = answer.json()["detail"]["confirm_ticket"]
        other = Native(app)
        started = other.start()
        token = app.id_token(subject="email|install-proof", nonce=started["nonce"],
                             email="owner@gmail.com")
        elsewhere = other.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": other.device,
            "confirm_ticket": ticket}, headers={"X-Mothli-Client": other.header})
        # Another install's ticket is told apart from a code to another address: start again.
        assert (elsewhere.status_code, elsewhere.json()) == (
            409, {"detail": {"code": "confirm_expired"}})
        assert ("apple|001.install", "confirmed_code", False) not in _identities(database, owner)
        # The ticket was spent by that try: its own install cannot use it now either.
        started = phone.start()
        token = app.id_token(subject="email|install-proof", nonce=started["nonce"],
                             email="owner@gmail.com")
        late = phone.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": phone.device,
            "confirm_ticket": ticket}, headers={"X-Mothli-Client": phone.header})
        assert late.json() == {"detail": {"code": "confirm_expired"}}
    assert ("apple|001.install", "confirmed_code", False) not in _identities(database, owner)


def test_a_confirm_ticket_from_its_own_install_links_once(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "apple|001.own", "owner@gmail.com", email_verified="true")
        ticket = answer.json()["detail"]["confirm_ticket"]
        started = phone.start()
        token = app.id_token(subject="email|own-proof", nonce=started["nonce"],
                             email="owner@gmail.com")
        done = phone.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": phone.device,
            "confirm_ticket": ticket}, headers={"X-Mothli-Client": phone.header})
        assert done.json()["entry"] == "pending"
        # The answer is what the exported document says a native session is.
        assert NativeSession.model_validate(done.json()).user is None
        # Nothing of the account but what "Welcome back" shows.
        assert "user" not in done.json()
        assert set(done.json()["linked"]) == {
            "identity_id", "method", "email_hint", "account_created_at", "books",
            "conversations", "other_methods", "devices"}
    assert ("apple|001.own", "confirmed_code", False) in _identities(database, owner)


def test_a_pending_answer_holds_nothing_of_the_account_but_welcome_back(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "email|shown", "owner@gmail.com")
        body = answer.json()
        assert set(body) == {"token", "expires_at", "idle_ttl_seconds", "entry", "linked"}
        assert "owner@gmail.com" not in str(body) and str(owner) not in str(body)
        assert NativeSession.model_validate(body).linked is not None
        web, _callback = _web(app, "email|shown-web", "owner@gmail.com")
        session = web.get("/api/auth/session").json()
        assert PendingEntry.model_validate(session).entry == "pending"
        assert set(session) == {"entry", "expires_at", "linked"}
        assert "owner@gmail.com" not in str(session) and str(owner) not in str(session)


def test_a_link_nobody_accepted_in_time_never_blocks_removing_an_older_way(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    repository = PostgresAuthRepository(roles[0])
    now = app.clock() + timedelta(hours=3)
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_at,"
                     " linked_via, confirmed_at, accepted_at) VALUES (%s, %s, 'apple|001.kept',"
                     " %s, 'added', %s, %s)", (owner, ISSUER, app.clock(), app.clock(),
                                               app.clock()))
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_at,"
                     " linked_via) VALUES (%s, %s, 'email|stale', %s, 'auto')",
                     (owner, ISSUER, now - timedelta(hours=2)))
    google = _rows(database, "SELECT id FROM external_identities WHERE subject ="
                             " 'google-oauth2|owner'")[0][0]
    assert asyncio.run(repository.remove_identity(
        owner_id=owner, identity_id=google, session_id=uuid.uuid4(), client_kind="web",
        now=now, recent=True)) == "removed"


def test_the_apps_confirm_ticket_with_linking_off_and_no_key_links_nothing(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "apple|001.off", "owner@gmail.com", email_verified="true")
        ticket = answer.json()["detail"]["confirm_ticket"]
    off = App(database, roles, tmp_path, sign_in_methods=METHODS)
    with off.client():
        phone.app, phone.client = off, off.client()
        started = phone.start()
        token = off.id_token(subject="email|off-proof", nonce=started["nonce"],
                             email="owner@gmail.com")
        done = phone.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": phone.device,
            "confirm_ticket": ticket}, headers={"X-Mothli-Client": phone.header})
        # An ordinary sign-in of the code's own identity, as with linking off: never a link,
        # never an error.
        assert (done.status_code, done.json()["detail"]["code"]) == (409, "identity_unknown")
    assert ("apple|001.off", "confirmed_code", False) not in _identities(database, owner)
    assert not _rows(database, "SELECT 1 FROM pending_identities WHERE kind = 'confirm'")


def test_an_expired_confirm_ticket_in_the_apps_is_told_apart(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner, auto_link_native_email=True)
    with app.client():
        phone, answer = _phone(app, "apple|001.slow", "owner@gmail.com", email_verified="true")
        ticket = answer.json()["detail"]["confirm_ticket"]
        app.clock.value += timedelta(minutes=16)
        started = phone.start()
        token = app.id_token(subject="email|slow-proof", nonce=started["nonce"],
                             email="owner@gmail.com")
        late = phone.client.post("/api/auth/native/session", json={
            "attempt": started["attempt"], "id_token": token, "device_id": phone.device,
            "confirm_ticket": ticket}, headers={"X-Mothli-Client": phone.header})
        assert (late.status_code, late.json()) == (409, {"detail": {"code": "confirm_expired"}})
    assert ("apple|001.slow", "confirmed_code", False) not in _identities(database, owner)
