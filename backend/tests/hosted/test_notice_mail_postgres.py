"""The notice email of a new way of signing in, and switching linking on (ADR 0056), against a
real PostgreSQL, the real sign-in routes and the sign-in role exactly as the deployment grants it.
No mail leaves the test: a recording sender, or the provider's client on a stand-in transport.
Made-up identities and addresses only.

The break it catches: a link nobody accepted, or one already answered, mailed; an email that
holds a link, a code, a device or an address; one notice mailed twice, or not again after the
provider failed; more than ten a day for one account; the notices key reaching anything but the
notices provider; or AUTO_LINK=on starting without the mail account, without the
session-identities check, or before the sweep has ever run.
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import psycopg
import pytest
from pydantic import ValidationError

from app.hosted.auth.repository import AuthConfigurationError
from app.hosted.mail import Mail, MailUnavailable, NoMailer, RecordingMailer, ResendMailer
from app.hosted.notice_mail import send_owed
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_linking_postgres import KEY, _csrf, _owner_account, _web
from tests.hosted.test_native_auth_postgres import App
from tests.hosted.test_ways_to_sign_in_postgres import _rows

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def _link_ceremony(monkeypatch) -> None:
    """ADR 0057: this module tests the ceremony, reachable only with LINK_CEREMONY=on until it
    is deleted (test_plain_linking_postgres.py tests the default)."""
    monkeypatch.setenv("LINK_CEREMONY", "on")

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles

MAIL = {"identity_mail_from": "notices@mail.mothli.example",
        "identity_mail_api_key": "re_madeup_notices_key_0123456789"}
WORDING = ("Email was added as a way to sign in to your Mothli account on {day}. If this was "
           "you, you can confirm it in the app. If it wasn't, open Mothli on a device you already "
           "use and choose No, remove it.\n")


class Failing:
    def send(self, mail: Mail) -> None:
        raise MailUnavailable("the notices mail provider answered 503")


def _linking(database, roles, tmp_path, owner) -> App:
    return App(database, roles, tmp_path, sign_in_methods="google,apple,email",
               auto_link="preview", sign_in_preview_owners=str(owner), link_address_key=KEY,
               **MAIL)


def test_only_an_accepted_link_is_mailed_once_in_the_designs_words(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    auth = app.settings.hosted_auth_dsn.get_secret_value()
    with app.client():
        linked, callback = _web(app, "email|owner-code", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        mailer = RecordingMailer()
        # Waiting for "Welcome back": nothing is owed yet.
        assert send_owed(auth, mailer, now=app.clock()) == (0, 0, 0)
        assert linked.post("/api/auth/entry/accept", headers=_csrf(linked)).status_code == 204
        # The provider fails: nothing is marked, and the next run sends it.
        assert send_owed(auth, Failing(), now=app.clock()) == (0, 0, 1)
        assert _rows(database, "SELECT mailed_at FROM identity_notices WHERE owner_id = %s",
                     owner) == [(None,)]
        assert send_owed(auth, mailer, now=app.clock()) == (1, 0, 0)
        assert send_owed(auth, mailer, now=app.clock()) == (0, 0, 0)
    (mail,) = mailer.sent                     # one address, proved by both ways
    day = f"{app.clock().day} {app.clock():%b %Y}"
    assert (mail.to, mail.subject, mail.text, mail.reply_to) == (
        "owner@gmail.com", "A new way to sign in to Mothli", WORDING.format(day=day), None)
    assert "http" not in mail.text and "@" not in mail.text
    assert _rows(database, "SELECT mailed_at FROM identity_notices WHERE owner_id = %s",
                 owner) == [(app.clock(),)]


def test_a_removed_or_answered_link_and_an_old_notice_are_not_mailed(
        database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    auth = app.settings.hosted_auth_dsn.get_secret_value()
    with app.client():
        linked, _callback = _web(app, "email|owner-gone", "owner@gmail.com")
        assert linked.post("/api/auth/entry/accept", headers=_csrf(linked)).status_code == 204
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE identity_notices SET acknowledged_at = now() WHERE owner_id = %s",
                         (owner,))
        assert send_owed(auth, RecordingMailer(), now=app.clock()) == (0, 0, 0)
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE identity_notices SET acknowledged_at = NULL WHERE owner_id = %s",
                         (owner,))
        assert send_owed(auth, RecordingMailer(),
                         now=app.clock() + timedelta(days=1, minutes=1)) == (0, 0, 0)


def test_no_more_than_ten_a_day_for_one_account(database, roles, tmp_path) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    auth = app.settings.hosted_auth_dsn.get_secret_value()
    with app.client():
        linked, _callback = _web(app, "email|owner-busy", "owner@gmail.com")
        assert linked.post("/api/auth/entry/accept", headers=_csrf(linked)).status_code == 204
        with psycopg.connect(database) as conn:
            for _number in range(10):
                conn.execute("INSERT INTO identity_notices (owner_id, kind, provider, created_at,"
                             " mailed_at, acknowledged_at) VALUES (%s, 'identity_added', 'apple',"
                             " %s, %s, %s)", (owner, app.clock(), app.clock(), app.clock()))
        assert send_owed(auth, RecordingMailer(), now=app.clock()) == (0, 1, 0)
        assert send_owed(auth, RecordingMailer(),
                         now=app.clock() + timedelta(hours=23)) == (0, 1, 0)


def test_the_notices_key_goes_only_to_the_notices_provider() -> None:
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200 if len(seen) == 1 else 503, json={"id": "made-up"})

    mailer = ResendMailer(api_key=MAIL["identity_mail_api_key"],
                          sender=MAIL["identity_mail_from"],
                          transport=httpx.MockTransport(answer))
    message = Mail(to="reader@example.test", subject="A new way to sign in to Mothli",
                   text="Words.\n", reply_to="owner@mothli.example")
    mailer.send(message)
    with pytest.raises(MailUnavailable, match="503"):
        mailer.send(message)
    request = seen[0]
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == f"Bearer {MAIL['identity_mail_api_key']}"
    assert json.loads(request.content) == {
        "from": MAIL["identity_mail_from"], "to": ["reader@example.test"],
        "subject": "A new way to sign in to Mothli", "text": "Words.\n",
        "reply_to": "owner@mothli.example"}

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("made-up", request=request)

    with pytest.raises(MailUnavailable, match="could not be reached"):
        ResendMailer(api_key="k" * 20, sender="a@b.example",
                     transport=httpx.MockTransport(down)).send(message)


def test_without_the_notices_account_nothing_is_sent(tmp_path, capsys, monkeypatch) -> None:
    from app.hosted import notice_mail
    from app.hosted.mail import notice_mailer

    settings = native_gate._settings("postgresql://unused.invalid/a",
                                     "postgresql://unused.invalid/b", tmp_path)
    assert isinstance(notice_mailer(settings), NoMailer)
    monkeypatch.setattr("app.config.Settings", lambda: settings)
    assert notice_mail.main([]) == 0
    assert "nothing sent" in capsys.readouterr().out
    with pytest.raises(ValidationError, match="go together"):
        native_gate._settings("postgresql://unused.invalid/a", "postgresql://unused.invalid/b",
                              tmp_path, identity_mail_from=MAIL["identity_mail_from"])


# ---- AUTO_LINK=on ------------------------------------------------------------------------------


def test_linking_on_starts_only_with_mail_the_session_check_and_a_swept_database(
        database, roles, tmp_path) -> None:
    on = {"sign_in_methods": "google,apple,email", "auto_link": "on", "link_address_key": KEY}
    with pytest.raises(ValidationError, match="notices mail account"):
        App(database, roles, tmp_path, **on)
    # The sweep has never run.
    with pytest.raises(AuthConfigurationError, match="hourly sweep"), \
            App(database, roles, tmp_path, **on, **MAIL).client():
        pass
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO identity_sweep VALUES (true, now(), 0, 0)")
        conn.execute("ALTER TABLE sessions DROP CONSTRAINT ck_sessions_identity")
    with pytest.raises(AuthConfigurationError, match="session-identities"), \
            App(database, roles, tmp_path, **on, **MAIL).client():
        pass
    with psycopg.connect(database) as conn:
        conn.execute("ALTER TABLE sessions ADD CONSTRAINT ck_sessions_identity"
                     " CHECK (identity_id IS NOT NULL) NOT VALID")
    with pytest.raises(AuthConfigurationError, match="session-identities"), \
            App(database, roles, tmp_path, **on, **MAIL).client():
        pass
    with psycopg.connect(database) as conn:
        conn.execute("ALTER TABLE sessions VALIDATE CONSTRAINT ck_sessions_identity")
    owner = _owner_account(database, roles, tmp_path)
    app = App(database, roles, tmp_path, **on, **MAIL)
    with app.client():
        _client, callback = _web(app, "email|owner-on", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
    assert _rows(database, "SELECT linked_via FROM external_identities WHERE owner_id = %s"
                           " AND subject = 'email|owner-on'", owner) == [("auto",)]
