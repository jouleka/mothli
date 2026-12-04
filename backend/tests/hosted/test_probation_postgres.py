"""Probation for a new way of signing in (ADR 0052) against a real PostgreSQL, through the real
routes and the sign-in role exactly as the deployment grants it. Made-up identities only.

Nothing links a way of signing in automatically yet (a later step does): each test makes the new
way as that step will, an identity row with ``linked_via`` ``auto`` joined now, and then signs in
with it through the real sign-in routes, on the web and in the apps.

The break it catches: a session made through a new way, web or app, able to destroy, export, pay,
keep a deleted account, add or remove ways, sign anyone out or say yes to the AI companies; one
unable to read, chat, add marks or keep its place; probation ending by the clock while the owner
is still around, or not ending once they answer; a way the reader added themselves put on
probation; "This isn't my account" from any session but the new way's own; a notice about a new
way acknowledged without being answered; or one reader answering another's.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.hosted.auth.repository import PostgresAuthRepository
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_native_auth_postgres import App, Native, _upload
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

NEW = "new_sign_in_method"


@pytest.fixture()
def world(database: str, roles, tmp_path):
    """Apple open to everyone; probation of 7 days."""
    app = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with app.client():
        yield app


def _join(app: App, owner: uuid.UUID, subject: str, *, via: str = "auto",
          notice: bool = True, accepted: bool = True) -> uuid.UUID:
    """A way of signing in joined now, as the later automatic link will join one (and accepted
    at once with "Yes, that's mine", unless ``accepted`` is false), with the notice it will
    write."""
    app.clock.value += timedelta(seconds=1)
    with psycopg.connect(app.database) as conn:
        identity = conn.execute(
            "INSERT INTO external_identities (owner_id, issuer, subject, email, email_verified,"
            " linked_at, linked_via, accepted_at) VALUES (%s, %s, %s, %s, true, %s, %s, %s)"
            " RETURNING id",
            (owner, ISSUER, subject, f"{subject.partition('|')[2]}@icloud.com", app.clock(),
             via, app.clock() if accepted else None)).fetchone()[0]
        if notice:
            conn.execute("INSERT INTO identity_notices (owner_id, kind, provider, client_kind,"
                         " automatic, created_at, identity_id) VALUES (%s, 'identity_added',"
                         " 'apple', 'ios', true, %s, %s)", (owner, app.clock(), identity))
    app.clock.value += timedelta(seconds=1)
    return identity


def _owner_and_new_way(app: App, name: str):
    """The owner signed in on the web with Google; a new Apple way joined after; a browser and
    an app signed in through it."""
    owner_web = _reader(app, f"google-oauth2|{name}")
    owner = _owner(owner_web)
    identity = _join(app, owner, f"apple|001.{name}")
    young_web = _reader(app, f"apple|001.{name}", client=app.client())
    phone = Native(app)
    assert phone.sign_in(f"apple|001.{name}").status_code == 200
    return owner, identity, owner_web, young_web, phone


def _refused(response, until=...) -> bool:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return False
    if response.status_code != 403 or not isinstance(detail, dict) or detail.get("code") != NEW:
        return False
    return until is ... or detail.get("until") == until


# ---- who is on probation ---------------------------------------------------------------------


def test_a_session_through_a_new_way_is_on_probation_on_the_web_and_in_the_apps(
        world: App, database: str) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "a")
    accepted_at = _rows(database, "SELECT accepted_at FROM external_identities WHERE id = %s",
                        identity)[0][0]
    until = (accepted_at + timedelta(days=7)).isoformat()
    for session in (young_web.get("/api/auth/session").json(),
                    phone.request("GET", "/api/auth/session").json()):
        assert session["probation"] == {"method": "apple", "until": until}
        # The notices are for the older devices, not for the new way.
        assert session["notices"] == []
    assert owner_web.get("/api/auth/session").json()["probation"] is None
    # Every session made through it records it, the web's too.
    assert {row[0] for row in _rows(database, "SELECT client_kind FROM sessions WHERE"
                                              " identity_id = %s", identity)} == {"web", "ios"}


def test_a_way_the_reader_added_is_held_like_a_linked_one_until_confirmed(
        world: App, database: str) -> None:
    """M1: a way added from a session taken just after a step-up must not be able to do what
    the owner's own ways do. Until "Yes, this was me" from another, recent session of an older,
    confirmed way, its sessions get only what probation leaves open, with no time-out; and no
    older way can be removed meanwhile."""
    web = _reader(world, "google-oauth2|made-up-added")
    assert _add_on_web(world, web, "apple", "apple|001.added").headers["location"] == \
        "/?ways=confirm"
    assert web.post("/api/auth/identities/confirm", headers=_csrf(web)).json()["status"] == "added"
    apple = _reader(world, "apple|001.added", client=world.client())
    phone = Native(world)
    assert phone.sign_in("apple|001.added").status_code == 200
    assert apple.get("/api/auth/session").json()["probation"] == {"method": "apple",
                                                                  "until": None}
    for send in (lambda m, p: apple.request(m, p, headers=_csrf(apple)),
                 lambda m, p: phone.request(m, p)):
        for method, path in (("GET", "/api/account/export"), ("POST", "/api/account/delete"),
                             ("POST", "/api/auth/sessions/revoke-all"),
                             ("DELETE", f"/api/books/{uuid.uuid4()}")):
            assert _refused(send(method, path)), (method, path)
        assert send("GET", "/api/books").status_code == 200
    assert _refused(apple.post("/api/billing/cancel", headers=_csrf(apple))) or \
        apple.post("/api/billing/cancel", headers=_csrf(apple)).status_code == 404
    world.clock.value += timedelta(days=30)
    apple = _reader(world, "apple|001.added", client=apple)
    assert apple.get("/api/auth/session").json()["probation"] == {"method": "apple",
                                                                  "until": None}
    ways = {item["provider"]: item for item in apple.get("/api/auth/identities").json()}
    assert (ways["google-oauth2"]["new"], ways["apple"]["new"]) == (False, True)
    google, added = ways["google-oauth2"]["id"], ways["apple"]["id"]
    # The session that added it cannot vouch for it, recent or not; it is told to sign in again.
    web = _reader(world, "google-oauth2|made-up-added", client=web, recent=False)
    assert web.post(f"/api/auth/identities/{added}/confirm", headers=_csrf(web)).json() == {
        "detail": {"code": "reauth_required"}}
    # Nor can the new way, or remove the older one.
    assert _refused(apple.post(f"/api/auth/identities/{added}/confirm", headers=_csrf(apple)))
    assert _refused(apple.delete(f"/api/auth/identities/{google}", headers=_csrf(apple)))
    assert web.delete(f"/api/auth/identities/{google}", headers=_csrf(web)).json() in (
        {"detail": {"code": "confirm_newer_first"}}, {"detail": {"code": "reauth_required"}})
    # Its notice asks yes or no, on the owner's other devices only; yes needs a recent sign-in.
    other = _reader(world, "google-oauth2|made-up-added", client=world.client(), recent=False)
    notice = other.get("/api/auth/session").json()["notices"][0]
    assert (notice["answer"], notice["identity_id"]) == (True, added)
    assert other.post(f"/api/auth/notices/{notice['id']}/ack", headers=_csrf(other)).json() == {
        "detail": {"code": "answer_required"}}
    assert other.post(f"/api/auth/identities/{added}/confirm", headers=_csrf(other)).json() == {
        "detail": {"code": "reauth_required"}}
    other = _reader(world, "google-oauth2|made-up-added", client=other)
    assert other.post(f"/api/auth/identities/{added}/confirm",
                      headers=_csrf(other)).json() == {"status": "confirmed"}
    assert other.get("/api/auth/session").json()["notices"] == []
    assert apple.get("/api/auth/session").json()["probation"] is None
    apple = _reader(world, "apple|001.added", client=apple)
    assert apple.delete(f"/api/auth/identities/{google}",
                        headers=_csrf(apple)).json()["status"] == "removed"
    assert _rows(database, "SELECT linked_via FROM external_identities WHERE id = %s",
                 added) == [("added",)]


def test_only_an_older_confirmed_way_vouches(world: App, roles) -> None:
    """A way joined later, even confirmed, never vouches for an older one; nor does an
    unconfirmed one (two new ways cannot confirm each other)."""
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "k")
    later = _join(world, owner, "email|k", notice=False)
    repository = PostgresAuthRepository(roles[0])

    def confirm(target, by):
        return asyncio.run(repository.confirm_identity(
            owner_id=owner, identity_id=target, session_id=uuid.uuid4(), by_identity=by,
            now=world.clock(), stopped=frozenset()))

    assert confirm(identity, later) == "not_older"
    assert confirm(later, identity) == "not_older"         # apple is unconfirmed itself
    with psycopg.connect(world.database) as conn:
        conn.execute("UPDATE external_identities SET confirmed_at = now() WHERE id = %s",
                     (later,))
    assert confirm(identity, later) == "not_older"         # confirmed, but newer
    assert confirm(identity, None) == "confirmed"          # a session from before ways were kept


def test_with_the_defaults_no_session_is_on_probation(database: str, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods="google")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-default")
        assert web.get("/api/auth/session").json()["probation"] is None


# ---- what probation shuts, and what it leaves open ----------------------------------------------


def test_probation_shuts_destruction_money_persistence_and_the_ways_and_leaves_reading(
        world: App, database: str) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "b")
    book = _upload(lambda method, path, **kw: owner_web.request(
        method, path, headers=_csrf(owner_web), **kw), "The owner's book")
    for send in (lambda m, p, **kw: young_web.request(m, p, headers=_csrf(young_web), **kw),
                 lambda m, p, **kw: phone.request(m, p, **kw)):
        # Reading, the shelf, the place, marks added, uploads and a "no" stay open.
        assert send("GET", "/api/books").status_code == 200
        assert send("GET", f"/api/books/{book}/marks").status_code == 200
        assert not _refused(send("PUT", f"/api/books/{book}/preferences", json={
            "font_size": "book", "line_height": "comfortable", "measure": "balanced",
            "theme": "paper", "margins": "balanced", "typeface": "publisher"}))
        assert not _refused(send("PUT", "/api/consent/ai",
                                 json={"version": 1, "decision": "declined"}))
        assert _upload(send, "The new way's own book")
        # Destruction, export, a "yes", and every way and session change are refused.
        for method, path, body in (
                ("DELETE", f"/api/books/{book}", None),
                ("GET", "/api/account/export", None),
                ("POST", "/api/account/keep", None),
                ("POST", "/api/account/delete", None),
                ("PUT", "/api/consent/ai", {"version": 1, "decision": "granted"}),
                ("POST", "/api/auth/sessions/revoke-all", None),
                ("PUT", "/api/auth/identities/auto-link", {"state": "off"}),
                ("POST", f"/api/auth/identities/{identity}/confirm", None),
                ("DELETE", f"/api/auth/identities/{identity}", None),
                ("POST", f"/api/books/{book}/position/reset", None)):
            response = send(method, path, json=body)
            assert _refused(response), (method, path, response.status_code, response.text)
    # Adding a way of signing in is refused too, on the web and in the apps.
    started = young_web.get("/api/auth/login", params={"intent": "add_identity",
                                                       "method": "apple"},
                            follow_redirects=False)
    assert started.headers["location"] == "/?ways=failed"
    adding = phone.client.post("/api/auth/native/start",
                               json={"platform": "ios", "intent": "add_identity"},
                               headers=phone.headers())
    assert adding.status_code == 403 and adding.json()["detail"]["code"] == NEW
    # The owner's book and ways are as they were; every session still stands.
    assert [item["id"] for item in owner_web.get("/api/books").json()].count(book) == 1
    assert _rows(database, "SELECT count(*) FROM sessions WHERE owner_id = %s"
                           " AND revoked_at IS NULL", owner)[0][0] == 3


# ---- when it ends ---------------------------------------------------------------------------------


def test_a_link_not_yet_accepted_is_never_entered_without_welcome_back(world: App) -> None:
    """Probation counts from acceptance, never from the link (ADR 0054): a link nobody has
    accepted is never an ordinary session. Here linking is off (it was made under other
    settings), so the sign-in through it removes it and is decided afresh: the identity is
    unknown, and nothing of the account is entered."""
    owner_web = _reader(world, "google-oauth2|made-up-unaccepted")
    owner = _owner(owner_web)
    _join(world, owner, "apple|001.unaccepted", accepted=False)
    answered = Native(world).sign_in("apple|001.unaccepted")
    assert answered.json()["detail"]["code"] == "identity_unknown"
    assert _rows(world.database, "SELECT count(*) FROM external_identities WHERE subject ="
                                 " 'apple|001.unaccepted'")[0][0] == 0
    world.clock.value += timedelta(days=30)
    assert Native(world).sign_in("apple|001.unaccepted").json()["detail"]["code"] == \
        "identity_unknown"


def test_seven_quiet_days_end_probation(world: App) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "c")
    world.clock.value += timedelta(days=7)
    # (The apps' sessions are idle after ten minutes: sign in again, the same young way.)
    assert phone.sign_in("apple|001.c").status_code == 200
    assert phone.request("GET", "/api/auth/session").json()["probation"] is None


def test_a_way_the_reader_added_never_times_out_even_with_an_acceptance(world: App) -> None:
    """An added way is held until answered whatever else its row says: should a later change
    give it an ``accepted_at``, seven quiet days still do not settle it."""
    owner_web = _reader(world, "google-oauth2|made-up-noclock")
    _join(world, _owner(owner_web), "apple|001.noclock", via="added", notice=False)
    world.clock.value += timedelta(days=30)
    phone = Native(world)
    assert phone.sign_in("apple|001.noclock").status_code == 200
    assert phone.request("GET", "/api/auth/session").json()["probation"] == {
        "method": "apple", "until": None}


def test_while_the_owner_is_around_probation_lasts_until_answered(
        world: App, database: str) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "d")
    # The owner uses an older session after the link: the banner was in front of them.
    world.clock.value += timedelta(seconds=5)
    session = owner_web.get("/api/auth/session").json()
    assert [(n["kind"], n["answer"], n["identity_id"]) for n in session["notices"]] == [
        ("identity_added", True, str(identity))]
    assert phone.request("GET", "/api/auth/session").json()["probation"] == {
        "method": "apple", "until": None}
    world.clock.value += timedelta(days=30)
    assert phone.sign_in("apple|001.d").status_code == 200
    assert phone.request("GET", "/api/auth/session").json()["probation"] == {
        "method": "apple", "until": None}
    # A notice about a new way is answered, not acknowledged.
    owner_web = _reader(world, "google-oauth2|d", client=owner_web)
    notice = owner_web.get("/api/auth/session").json()["notices"][0]["id"]
    acked = owner_web.post(f"/api/auth/notices/{notice}/ack", headers=_csrf(owner_web))
    assert (acked.status_code, acked.json()) == (409, {"detail": {"code": "answer_required"}})
    # "Yes, this was me", from the older way: probation ends at once, the notice is answered.
    confirmed = owner_web.post(f"/api/auth/identities/{identity}/confirm",
                               headers=_csrf(owner_web))
    assert confirmed.json() == {"status": "confirmed"}
    assert phone.request("GET", "/api/auth/session").json()["probation"] is None
    assert owner_web.get("/api/auth/session").json()["notices"] == []
    assert _rows(database, "SELECT confirmed_at IS NOT NULL FROM external_identities"
                           " WHERE id = %s", identity) == [(True,)]
    assert _rows(database, "SELECT count(*) FROM audit_events WHERE owner_id = %s"
                           " AND action = 'identity.confirm' AND target_id = %s",
                 owner, identity)[0][0] == 1
    again = owner_web.post(f"/api/auth/identities/{identity}/confirm", headers=_csrf(owner_web))
    assert (again.status_code, again.json()) == (409, {"detail": {"code": "not_new"}})


def test_no_remove_it_from_an_older_way_ends_the_new_ways_sessions(
        world: App, database: str) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "e")
    removed = owner_web.delete(f"/api/auth/identities/{identity}", headers=_csrf(owner_web))
    assert removed.json() == {"status": "removed", "this_session_ended": False}
    assert young_web.get("/api/auth/session").status_code == 401
    assert phone.request("GET", "/api/auth/session").status_code == 401
    # The notice that asked is answered by the removal; the removal tells every other device.
    assert owner_web.get("/api/auth/session").json()["notices"] == []
    elsewhere = _reader(world, "google-oauth2|e", client=world.client())
    assert [n["kind"] for n in elsewhere.get("/api/auth/session").json()["notices"]] == [
        "identity_removed"]


def test_only_a_settled_session_of_another_way_confirms(world: App) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "f")
    # The new way's own session: refused by probation itself.
    assert _refused(phone.request("POST", f"/api/auth/identities/{identity}/confirm"))
    assert _refused(young_web.post(f"/api/auth/identities/{identity}/confirm",
                                   headers=_csrf(young_web)))
    # Nor does a session confirm its own way.
    google = next(item["id"] for item in owner_web.get("/api/auth/identities").json()
                  if item["provider"] == "google-oauth2")
    assert owner_web.post(f"/api/auth/identities/{google}/confirm",
                          headers=_csrf(owner_web)).json() == {"detail": {"code": "not_new"}}
    listed = {item["provider"]: item["new"] for item in owner_web.get("/api/auth/identities").json()}
    assert listed == {"google-oauth2": False, "apple": True}


def test_this_isnt_my_account_only_from_a_session_waiting_for_welcome_back(
        world: App, database: str) -> None:
    """ADR 0054: once a link is accepted, "This isn't my account" is no longer the way out; the
    owner removes it ("No, remove it"). The pending case is test_linking_postgres.py's."""
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "g")
    for client in (owner_web, young_web):
        answer = client.post(f"/api/auth/identities/{identity}/not-mine", headers=_csrf(client))
        assert answer.json() == {"detail": {"code": "not_pending"}}
    assert _rows(database, "SELECT count(*) FROM external_identities WHERE id = %s",
                 identity)[0][0] == 1


def test_one_reader_never_answers_anothers_new_way_of_signing_in(
        world: App, database: str) -> None:
    owner, identity, owner_web, young_web, phone = _owner_and_new_way(world, "i")
    stranger = _reader(world, "google-oauth2|stranger", client=world.client())
    for path in (f"/api/auth/identities/{identity}/confirm",
                 f"/api/auth/identities/{identity}/not-mine"):
        response = stranger.post(path, headers=_csrf(stranger))
        assert response.status_code in (404, 409), (path, response.text)
    stranger_notice = _rows(database, "SELECT id FROM identity_notices WHERE identity_id = %s",
                            identity)[0][0]
    assert stranger.post(f"/api/auth/notices/{stranger_notice}/ack",
                         headers=_csrf(stranger)).status_code == 404
    assert _rows(database, "SELECT confirmed_at FROM external_identities WHERE id = %s",
                 identity) == [(None,)]
    assert phone.request("GET", "/api/auth/session").json()["probation"]


# ---- the schema --------------------------------------------------------------------------------


def test_a_session_without_its_way_of_signing_in_cannot_be_stored(database: str) -> None:
    owner = uuid.uuid4()
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up')", (owner,))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO sessions (owner_id, session_digest, csrf_digest, expires_at)"
                         " VALUES (%s, %s, %s, now() + interval '1 day')",
                         (owner, b"s" * 32, b"c" * 32))


def test_the_open_list_is_what_a_reader_on_probation_can_reach(world: App) -> None:
    """The apps learn it from the session; the web greys out the rest. Answering a new way is
    the one ways-route the new way itself may use."""
    _owner_id, identity, _owner_web, young_web, _phone = _owner_and_new_way(world, "j")
    client = TestClient(world.app, base_url="https://reader.example")
    assert client.post(f"/api/auth/identities/{identity}/not-mine").status_code == 401
    assert young_web.get("/api/auth/identities").status_code == 200
    assert young_web.get("/api/auth/sessions").status_code == 200


def test_the_session_that_added_a_way_is_told_to_confirm_it_elsewhere(world: App) -> None:
    """S2: the honest single-device reader. "Yes" from the session that added it says how to
    go on: sign in again the way used before (a new session), then answer."""
    web = _reader(world, "google-oauth2|made-up-single")
    _add_on_web(world, web, "apple", "apple|001.single")
    web.post("/api/auth/identities/confirm", headers=_csrf(web))
    added = next(item["id"] for item in web.get("/api/auth/identities").json()
                 if item["provider"] == "apple")
    assert web.post(f"/api/auth/identities/{added}/confirm", headers=_csrf(web)).json() == {
        "detail": {"code": "confirm_elsewhere"}}
    web = _reader(world, "google-oauth2|made-up-single", client=web)     # signed in again
    assert web.post(f"/api/auth/identities/{added}/confirm",
                    headers=_csrf(web)).json() == {"status": "confirmed"}


def test_a_newer_way_never_silences_a_notice_it_did_not_make(world: App, database: str) -> None:
    """S1: a taken session removes the owner's second way, then adds its own; that way's
    session cannot acknowledge "removed", so the owner's devices still show it."""
    owner_web = _reader(world, "google-oauth2|made-up-s1")
    _add_on_web(world, owner_web, "apple", "apple|001.s1b")
    owner_web.post("/api/auth/identities/confirm", headers=_csrf(owner_web))
    from tests.hosted.test_ways_to_sign_in_postgres import _vouch
    _vouch(world, database, "google-oauth2|made-up-s1", "apple|001.s1b")
    taken = _reader(world, "google-oauth2|made-up-s1", client=world.client())
    second = _rows(database, "SELECT id FROM external_identities WHERE subject = %s",
                   "apple|001.s1b")[0][0]
    assert taken.delete(f"/api/auth/identities/{second}",
                        headers=_csrf(taken)).json()["status"] == "removed"
    _add_on_web(world, taken, "apple", "apple|001.s1x")
    taken.post("/api/auth/identities/confirm", headers=_csrf(taken))
    theirs = _reader(world, "apple|001.s1x", client=world.client())
    removed = _rows(database, "SELECT id FROM identity_notices WHERE identity_id = %s"
                              " AND kind = 'identity_removed'", second)[0][0]
    assert _refused(theirs.post(f"/api/auth/notices/{removed}/ack", headers=_csrf(theirs)))
    seen = {n["kind"] for n in owner_web.get("/api/auth/session").json()["notices"]}
    assert "identity_removed" in seen
