"""The four states of a way of signing in (ADR 0053) against a real PostgreSQL, through the real
sign-in routes on the web and in the apps, with the sign-in role exactly as the deployment grants
it. Made-up identities only.

The break it catches: closing a way to new readers stranding the readers who use it, or letting
anyone new in through it; a stopped way leaving a single sign-in, session or step-up alive
through it, or ending sessions it did not make; a connection that is no way at all looked up; the
known-or-unknown difference shown to anyone but the holder of the identity's valid token; or a
reader with the default settings seeing anything new.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from pydantic import ValidationError

from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_native_auth_postgres import App, Native
from tests.hosted.test_ways_to_sign_in_postgres import _add_on_web, _csrf, _owner, _reader, _rows

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def _link_ceremony(monkeypatch) -> None:
    """ADR 0057: this module tests the ceremony, reachable only with LINK_CEREMONY=on until it
    is deleted (test_plain_linking_postgres.py tests the default)."""
    monkeypatch.setenv("LINK_CEREMONY", "on")

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles


def _closed(reason: str) -> dict:
    return {"detail": {"code": "method_closed", "reason": reason}}


def _app(database, roles, tmp_path, **settings) -> App:
    return App(database, roles, tmp_path, **{"sign_in_methods": "google", **settings})


def _counts(database: str) -> dict:
    return {table: _rows(database, f"SELECT count(*) FROM {table}")[0][0]  # noqa: S608
            for table in ("users", "external_identities", "sessions", "native_attempt_nonces",
                          "pending_identities")}


# ---- with the defaults ----------------------------------------------------------------------


def test_with_the_defaults_nothing_a_reader_sees_changes(database, roles, tmp_path) -> None:
    app = _app(database, roles, tmp_path)
    with app.client() as client:
        assert client.get("/api/client/config").json()["sign_in_methods_existing"] == []
        assert client.get("/api/site").json()["sign_in_methods_existing"] == []
        plain = client.get("/api/auth/login", follow_redirects=False)
        assert parse_qs(urlsplit(plain.headers["location"]).query)["connection"] == [
            "google-oauth2"]
        web = _reader(app, "google-oauth2|made-up-default")
        session = web.get("/api/auth/session").json()
        assert session["methods"] == ["google"]
        assert "preview_methods" not in session


# ---- closed to new readers ---------------------------------------------------------------------


def test_a_way_closed_to_new_readers_keeps_its_readers_and_lets_nobody_new_in(
        database, roles, tmp_path) -> None:
    opened = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        owner = _owner(_reader(opened, "apple|001.kept"))
        phone = Native(opened)
        ticket = phone.sign_in("apple|001.stranger").json()["detail"]["create_ticket"]
    app = _app(database, roles, tmp_path, sign_in_methods_existing="apple")
    with app.client() as client:
        assert client.get("/api/client/config").json()["sign_in_methods_existing"] == ["apple"]
        # Its readers keep signing in, on the web and in the apps, and stepping up.
        web = _reader(app, "apple|001.kept", client=app.client())
        assert _owner(web) == owner
        assert Native(app).sign_in("apple|001.kept").status_code == 200
        started = web.get("/api/auth/login", params={"intent": "reauth", "method": "apple"},
                          follow_redirects=False)
        assert started.status_code == 302
        # Nobody new: no account on the web, none in the apps, not from an old ticket either.
        before = _counts(database)
        app.provider.subject = "apple|001.new"
        query = app.provider.observe_authorization_url(
            client.get("/api/auth/login", params={"method": "apple"},
                       follow_redirects=False).headers["location"])
        returned = client.get("/api/auth/callback", params={"state": query["state"],
                                                             "code": "c"},
                              follow_redirects=False)
        assert returned.headers["location"] == "/?signin=existing-only"
        assert Native(app).sign_in("apple|001.new").json() == _closed("existing_only")
        phone.app, phone.client = app, app.client()
        refused = phone.client.post("/api/auth/native/create",
                                    json={"create_ticket": ticket, "device_id": phone.device},
                                    headers={"X-Mothli-Client": phone.header})
        assert refused.json() == _closed("existing_only")
        after = _counts(database)
        # No account or identity; the old ticket is spent (as any ticket presented is).
        assert {k: after[k] for k in ("users", "external_identities")} == {
            k: before[k] for k in ("users", "external_identities")}
        assert after["pending_identities"] == before["pending_identities"] - 1
        # And nobody adds it as a new way.
        google_web = _reader(app, "google-oauth2|made-up-adder", client=app.client())
        assert google_web.get("/api/auth/login", params={"intent": "add_identity",
                                                         "method": "apple"},
                              follow_redirects=False).headers["location"] in (
            "/?ways=closed", "/?ways=failed")


def test_known_or_unknown_shows_only_to_the_holder_of_a_valid_token(
        database, roles, tmp_path) -> None:
    """R4.1: for a way closed to new readers, a valid token of a known identity signs in and one
    of an unknown identity is told existing_only; anything less than a valid token gets the same
    refusal for both, so nobody learns from it whether an identity is known."""
    opened = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        _reader(opened, "apple|001.known")
    app = _app(database, roles, tmp_path, sign_in_methods_existing="apple")
    with app.client():
        answers = {}
        for subject in ("apple|001.known", "apple|001.unknown"):
            phone = Native(app)
            started = phone.start()
            forged = app.id_token(subject=subject, nonce="x" * 43)          # wrong nonce
            stale = app.id_token(subject=subject, nonce=started["nonce"],
                                 iat=int(app.clock().timestamp()) - 600)     # before the attempt
            answers[subject] = [phone.post_session(started, token).json()
                                for token in (forged, stale)]
            answers[subject].append(phone.sign_in(subject).status_code)
        known, unknown = answers["apple|001.known"], answers["apple|001.unknown"]
        assert known[:2] == unknown[:2] == [{"detail": {"code": "sign_in_failed"}}] * 2
        assert (known[2], unknown[2]) == (200, 403)


# ---- stopped -------------------------------------------------------------------------------------


def test_a_stopped_way_refuses_everything_through_it_at_once_and_nothing_else(
        database, roles, tmp_path) -> None:
    opened = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        google_web = _reader(opened, "google-oauth2|made-up-s")
        owner = _owner(google_web)
        _add_on_web(opened, google_web, "apple", "apple|001.s")
        google_web.post("/api/auth/identities/confirm", headers=_csrf(google_web))
        apple_web = _reader(opened, "apple|001.s", client=opened.client())
        apple_phone = Native(opened)
        assert apple_phone.sign_in("apple|001.s").status_code == 200
        google_phone = Native(opened, "android")
        assert google_phone.sign_in("google-oauth2|made-up-s").status_code == 200
    # Stopped, though still named open: stopped wins.
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple",
               sign_in_stopped="apple")
    with app.client() as client:
        stopped_web = app.client()
        stopped_web.cookies = apple_web.cookies
        assert stopped_web.get("/api/auth/session").status_code == 401
        apple_phone.client = app.client()
        assert apple_phone.request("GET", "/api/auth/session").status_code == 401
        # Sessions through the account's other way go on.
        google_phone.client = app.client()
        assert google_phone.request("GET", "/api/auth/session").status_code == 200
        continuing = app.client()
        continuing.cookies = google_web.cookies
        assert continuing.get("/api/auth/session").status_code == 200
        # No sign-in, step-up or addition through it, known identity or not.
        before = _counts(database)
        assert Native(app).sign_in("apple|001.s").json() == _closed("stopped")
        assert Native(app).sign_in("apple|001.nobody").json() == _closed("stopped")
        assert client.get("/api/auth/login", params={"method": "apple"},
                          follow_redirects=False).headers["location"] == "/?signin=stopped&way=apple"
        assert continuing.get("/api/auth/login", params={"intent": "reauth", "method": "apple"},
                              follow_redirects=False).headers["location"] == \
            "/?signin=stopped&way=apple"
        assert _counts(database)["native_attempt_nonces"] == before["native_attempt_nonces"]
        assert client.get("/api/client/config").json()["sign_in_methods"] == ["google"]
        assert continuing.get("/api/auth/session").json()["methods"] == ["google"]
        # Not revoked: the runbook's clean-up ends them for good.
        assert _rows(database, "SELECT count(*) FROM sessions AS s JOIN external_identities AS i"
                               " ON i.owner_id = s.owner_id AND i.id = s.identity_id"
                               " WHERE s.owner_id = %s AND i.subject = 'apple|001.s'"
                               " AND s.revoked_at IS NULL", owner)[0][0] == 2
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE sessions s SET revoked_at = now() FROM external_identities i"
                         " WHERE s.owner_id = i.owner_id AND s.identity_id = i.id"
                         " AND split_part(i.subject, '|', 1) = 'apple'"
                         " AND s.revoked_at IS NULL")
    lifted = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with lifted.client():
        apple_phone.app, apple_phone.client = lifted, lifted.client()
        assert apple_phone.request("GET", "/api/auth/session").status_code == 401
        assert Native(lifted).sign_in("apple|001.s").status_code == 200


def test_stopping_google_stops_sessions_that_record_no_way(database, roles, tmp_path) -> None:
    """Web sessions from before sessions recorded their way were all Google ones."""
    first = _app(database, roles, tmp_path)
    with first.client():
        web = _reader(first, "google-oauth2|made-up-old")
    with psycopg.connect(database) as conn:
        conn.execute("ALTER TABLE sessions DROP CONSTRAINT IF EXISTS ck_sessions_identity")
        conn.execute("UPDATE sessions SET identity_id = NULL")
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple",
               sign_in_stopped="google")
    with app.client():
        old = app.client()
        old.cookies = web.cookies
        assert old.get("/api/auth/session").status_code == 401


def test_a_connection_that_is_no_way_at_all_is_refused_before_any_lookup(
        database, roles, tmp_path) -> None:
    """Even an identity of it already on an account (from before ways were checked) does not
    sign in, however the settings name methods."""
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple",
               sign_in_methods_existing="email")
    with app.client():
        owner = _owner(_reader(app, "google-oauth2|made-up-db"))
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject)"
                         " VALUES (%s, %s, 'auth0|made-up-db')", (owner, ISSUER))
        assert Native(app).sign_in("auth0|made-up-db").json() == _closed("not_open")
        client = app.client()
        app.provider.subject = "auth0|made-up-db"
        query = app.provider.observe_authorization_url(
            client.get("/api/auth/login", follow_redirects=False).headers["location"])
        returned = client.get("/api/auth/callback", params={"state": query["state"],
                                                            "code": "c"},
                              follow_redirects=False)
        assert returned.headers["location"] == "/?signin=not-open"


def test_a_held_way_whose_method_stops_is_not_added(database, roles, tmp_path) -> None:
    opened = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        web = _reader(opened, "google-oauth2|made-up-held")
        assert _add_on_web(opened, web, "apple", "apple|001.held").headers["location"] == \
            "/?ways=confirm"
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple,email",
               sign_in_stopped="apple")
    with app.client():
        same = app.client()
        same.cookies = web.cookies
        refused = same.post("/api/auth/identities/confirm", headers=_csrf(same))
        assert (refused.status_code, refused.json()) == (
            403, {"detail": {"code": "method_closed"}})
        assert _rows(database, "SELECT count(*) FROM external_identities"
                               " WHERE subject = 'apple|001.held'")[0][0] == 0


# ---- preview, and the account's own ways ----------------------------------------------------------


def test_only_a_preview_account_is_told_its_preview_methods(database, roles, tmp_path) -> None:
    first = _app(database, roles, tmp_path)
    with first.client():
        owner = _owner(_reader(first, "google-oauth2|made-up-preview"))
        _reader(first, "google-oauth2|made-up-other", client=first.client())
    app = _app(database, roles, tmp_path, sign_in_preview_owners=str(owner),
               sign_in_preview_methods="apple,email", sign_in_stopped="email")
    with app.client():
        mine = _reader(app, "google-oauth2|made-up-preview", client=app.client()).get(
            "/api/auth/session").json()
        theirs = _reader(app, "google-oauth2|made-up-other", client=app.client()).get(
            "/api/auth/session").json()
        assert mine["preview_methods"] == ["apple"]          # email is stopped
        assert "preview_methods" not in theirs
        assert app.client().get("/api/client/config").json()["sign_in_methods"] == ["google"]


def test_the_session_names_the_accounts_own_ways_for_a_step_up(database, roles, tmp_path) -> None:
    """Deleting offers a step-up only through these: never a stopped way, never an unconfirmed
    one."""
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple,email",
               sign_in_stopped="email")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-own")
        owner = _owner(web)
        app.clock.value += timedelta(seconds=1)
        with psycopg.connect(database) as conn:
            for subject, via, confirmed in (("apple|001.own", "added", True),
                                            ("email|own", "added", True),
                                            ("apple|002.own", "auto", False),
                                            ("email|own-new", "added", False)):
                conn.execute(
                    "INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                    " confirmed_at, accepted_at) VALUES (%s, %s, %s, %s, %s, now())",
                    (owner, ISSUER, subject, via, app.clock() if confirmed else None))
        assert web.get("/api/auth/session").json()["methods"] == ["google", "apple"]


# ---- settings ------------------------------------------------------------------------------------


@pytest.mark.parametrize("settings", [
    {"sign_in_methods": "google,apple", "sign_in_methods_existing": "apple"},
    {"sign_in_methods": "google", "sign_in_methods_existing": "apple",
     "sign_in_preview_methods": "apple"},
    {"sign_in_methods": "google,email", "sign_in_preview_methods": "email"},
    {"sign_in_stopped": "github"},
    {"sign_in_methods_existing": "password"},
])
def test_a_method_in_two_states_is_refused_at_startup(tmp_path, settings) -> None:
    with pytest.raises(ValidationError):
        native_gate._settings("postgresql://unused.invalid/a", "postgresql://unused.invalid/b",
                              tmp_path, **{"sign_in_methods": "google", **settings})


def test_stopped_may_name_any_method(tmp_path) -> None:
    settings = native_gate._settings(
        "postgresql://unused.invalid/a", "postgresql://unused.invalid/b", tmp_path,
        sign_in_methods="google,apple", sign_in_methods_existing="email",
        sign_in_preview_methods="", sign_in_stopped="google,apple,email")
    assert (settings.sign_in_method_values(), settings.sign_in_existing_values()) == ((), ())
    assert {settings.method_state(m) for m in ("google", "apple", "email")} == {"stopped"}
    assert settings.method_state("auth0") == "not_open"


# ---- after the review of the states ------------------------------------------------------------


def test_a_stopped_ways_identity_is_not_confirmed_while_the_stop_is_on(
        database, roles, tmp_path) -> None:
    """A way joined while its method may have been compromised never becomes permanent while
    the stop is on, even from the owner's own fresh session; "No, remove it" stays open."""
    opened = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        web = _reader(opened, "google-oauth2|made-up-sc")
        _add_on_web(opened, web, "apple", "apple|001.sc")
        assert web.post("/api/auth/identities/confirm",
                        headers=_csrf(web)).json()["status"] == "added"
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple", sign_in_stopped="apple")
    with app.client():
        fresh = _reader(app, "google-oauth2|made-up-sc", client=app.client())
        # Ways to sign in is closed (Google is the only way left open), but a new way of a
        # stopped method is still answered.
        assert fresh.get("/api/auth/identities").json() == {"detail": {"code": "ways_closed"}}
        added = _rows(database, "SELECT id FROM external_identities WHERE subject ="
                                " 'apple|001.sc'")[0][0]
        refused = fresh.post(f"/api/auth/identities/{added}/confirm", headers=_csrf(fresh))
        assert (refused.status_code, refused.json()) == (
            409, {"detail": {"code": "method_closed", "reason": "stopped"}})
        assert _rows(database, "SELECT confirmed_at FROM external_identities WHERE id = %s",
                     added) == [(None,)]
        assert fresh.delete(f"/api/auth/identities/{added}",
                            headers=_csrf(fresh)).json()["status"] == "removed"


def test_a_former_preview_account_loses_its_preview_way(database, roles, tmp_path) -> None:
    """Preview is the named accounts' only: once the account leaves the list, its preview way
    neither signs in (whoever else is still previewing it) nor is offered for a step-up."""
    first = _app(database, roles, tmp_path)
    with first.client():
        web = _reader(first, "google-oauth2|made-up-former")
        owner = _owner(web)
        other = _owner(_reader(first, "google-oauth2|made-up-next", client=first.client()))
        first.clock.value += timedelta(seconds=1)
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                         " confirmed_at, accepted_at) VALUES (%s, %s, 'apple|001.former',"
                         " 'added', now(), now())", (owner, ISSUER))
    preview = _app(database, roles, tmp_path, sign_in_preview_owners=str(owner),
                   sign_in_preview_methods="apple")
    with preview.client():
        assert Native(preview).sign_in("apple|001.former").status_code == 200
        mine = _reader(preview, "google-oauth2|made-up-former", client=preview.client())
        assert mine.get("/api/auth/session").json()["methods"] == ["google", "apple"]
    later = _app(database, roles, tmp_path, sign_in_preview_owners=str(other),
                 sign_in_preview_methods="apple")
    with later.client():
        assert Native(later).sign_in("apple|001.former").json() == _closed("not_open")
        mine = _reader(later, "google-oauth2|made-up-former", client=later.client())
        assert mine.get("/api/auth/session").json()["methods"] == ["google"]


def test_the_step_up_list_leaves_out_a_way_that_is_only_unconfirmed(
        database, roles, tmp_path) -> None:
    app = _app(database, roles, tmp_path, sign_in_methods="google,apple")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-unconf")
        app.clock.value += timedelta(seconds=1)
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                         " accepted_at) VALUES (%s, %s, 'apple|001.unconf', 'added', now())",
                         (_owner(web), ISSUER))
        assert web.get("/api/auth/session").json()["methods"] == ["google"]


def test_a_connection_that_is_no_way_at_all_is_never_looked_up(tmp_path) -> None:
    from types import SimpleNamespace

    from app.hosted.auth.api import method_refusal

    class Untouched:
        async def owner_of_identity(self, **_unused):
            raise AssertionError("looked up")

    settings = native_gate._settings(
        "postgresql://unused.invalid/a", "postgresql://unused.invalid/b", tmp_path,
        sign_in_methods="google", sign_in_methods_existing="email", sign_in_stopped="apple")
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        settings=settings, auth_repository=Untouched())))
    for subject, reason in (("auth0|made-up", "not_open"), ("github|made-up", "not_open"),
                            ("apple|001.made-up", "stopped")):
        claims = SimpleNamespace(issuer=ISSUER, subject=subject)
        assert asyncio.run(method_refusal(request, claims)) == reason
