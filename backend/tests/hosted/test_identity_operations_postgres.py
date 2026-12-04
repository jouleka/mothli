"""The operator's side of ways of signing in (ADR 0055) against a real PostgreSQL: the
``identity_ops`` role exactly as the deployment grants it, the real sign-in routes for the web and
the apps, and the web's own roles for deletion on request. Made-up identities and addresses only;
no mail leaves the test (a recording sender).

The break it catches: the incident command touching a confirmed way unasked, or a link left with
a live session, an unpaired audit or no notice; the sweep missing a link nobody accepted or
keeping the cap's old records, or not recording that it ran; a deletion or restore on a reply that
is forged, unaligned, from another address or without the code, or one that skips the reader's
own deletion path or its audit; a device signed out for a reason it is not told, or a reason told
for expiry, signing out, an unknown token or a session that would have ended anyway.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import uuid
from contextlib import contextmanager, redirect_stdout
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import psycopg
import pytest
from psycopg import conninfo, sql

from app.hosted import identities
from app.hosted.identities import (
    IDENTITY_OPS_COLUMN_UPDATES,
    IDENTITY_OPS_TABLE_PRIVILEGES,
    IdentityOps,
    IdentityOpsConfigurationError,
    web_state,
)
from app.hosted.mail import NoMailer, RecordingMailer
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_account_deletion_postgres import _role
from tests.hosted.test_auth_postgres import ISSUER
from tests.hosted.test_linking_postgres import KEY, _csrf, _owner_account, _web
from tests.hosted.test_native_auth_postgres import App, Native
from tests.hosted.test_ways_to_sign_in_postgres import _owner, _reader, _rows

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def _link_ceremony(monkeypatch) -> None:
    """ADR 0057: this module tests the ceremony, reachable only with LINK_CEREMONY=on until it
    is deleted (test_plain_linking_postgres.py tests the default)."""
    monkeypatch.setenv("LINK_CEREMONY", "on")

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles

PLAIN = {"detail": "Authentication required"}
OPERATOR = "owner@mothli.example"


def _ended(reason: str) -> dict:
    return {"detail": {"code": "session_ended", "reason": reason,
                       "message": "Authentication required"}}


@contextmanager
def _ops_role(admin_dsn: str, database: str, *, tables=IDENTITY_OPS_TABLE_PRIVILEGES,
              columns=IDENTITY_OPS_COLUMN_UPDATES, bypass: bool = True):
    """The identity_ops role as the deployment grants it: its tables, and UPDATE of its columns."""
    grants = sorted((table, tuple(sorted(rights))) for table, rights in tables.items())
    with _role(admin_dsn, database, bypass=bypass, tables=grants) as dsn:
        role = conninfo.conninfo_to_dict(dsn)["user"]
        with psycopg.connect(database, autocommit=True) as conn:
            for table, names in columns.items():
                conn.execute(sql.SQL("GRANT UPDATE ({}) ON {} TO {}").format(
                    sql.SQL(", ").join(sql.Identifier(name) for name in sorted(names)),
                    sql.Identifier(table), sql.Identifier(role)))
        yield dsn


@pytest.fixture()
def ops_dsn(database: str, admin_dsn: str):
    with _ops_role(admin_dsn, database) as dsn:
        yield dsn


def _linking(database, roles, tmp_path, owner, **settings) -> App:
    return App(database, roles, tmp_path, sign_in_methods="google,apple,email",
               auto_link="preview", sign_in_preview_owners=str(owner), link_address_key=KEY,
               **settings)


def _run(argv, monkeypatch, dsn, **kwargs) -> tuple[int, str]:
    monkeypatch.setenv("HOSTED_IDENTITY_OPS_DSN", dsn)
    out = io.StringIO()
    with redirect_stdout(out):
        status = identities.main(argv, **kwargs)
    return status, out.getvalue()


# ---- the role -------------------------------------------------------------------------------------


def test_the_role_holds_exactly_its_rights(database, admin_dsn, ops_dsn) -> None:
    IdentityOps(ops_dsn).check_runtime_role()
    wider = dict(IDENTITY_OPS_TABLE_PRIVILEGES, users=frozenset({"SELECT", "UPDATE"}))
    every_column = dict(IDENTITY_OPS_TABLE_PRIVILEGES, sessions=frozenset({"SELECT", "UPDATE"}))
    one_more = dict(IDENTITY_OPS_COLUMN_UPDATES,
                    sessions=frozenset({"revoked_at", "ended_reason", "session_digest"}))
    for role in ({"tables": wider}, {"tables": every_column}, {"columns": one_more},
                 {"bypass": False}):
        with _ops_role(admin_dsn, database, **role) as dsn, \
                pytest.raises(IdentityOpsConfigurationError):
            IdentityOps(dsn).check_runtime_role()
    # It ends a session; it cannot change what a session is.
    with psycopg.connect(ops_dsn) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE sessions SET session_digest = %s", (b"z" * 32,))


# ---- the incident command ----------------------------------------------------------------------


def test_auto_links_lists_and_revokes_only_what_it_is_asked_with_a_paired_audit(
        database, roles, tmp_path, ops_dsn, monkeypatch) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    since = app.clock() - timedelta(minutes=1)
    with app.client():
        linked, callback = _web(app, "email|owner-code", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        assert linked.post("/api/auth/entry/accept", headers=_csrf(linked)).status_code == 204
        own, _callback = _web(app, "google-oauth2|owner", "owner@gmail.com")
        with psycopg.connect(database) as conn:
            confirmed = conn.execute(
                "INSERT INTO external_identities (owner_id, issuer, subject, email,"
                " email_verified, linked_at, linked_via, accepted_at, confirmed_at)"
                " VALUES (%s, %s, 'apple|001.kept', 'kept@icloud.com', true, %s, 'auto', %s, %s)"
                # Confirmed later, as the ceremony's "Yes, this was me" always is (ADR 0057:
                # one confirmed in the moment it was made is listed as unconfirmed).
                " RETURNING id", (owner, ISSUER, app.clock(), app.clock(),
                                  app.clock() + timedelta(minutes=1))
            ).fetchone()[0]
        ops = IdentityOps(ops_dsn)
        found = asyncio.run(ops.auto_links(since=since))
        assert [(item["connection"], item["client"], item["state"]) for item in found] == [
            ("email", "web", "young")]
        assert "@" not in json.dumps(found)
        assert len(asyncio.run(ops.auto_links(since=since, include_confirmed=True))) == 2
        assert asyncio.run(ops.auto_links(since=since, connection="apple")) == []
        assert asyncio.run(ops.auto_links(since=since, client="ios")) == []
        assert asyncio.run(ops.auto_links(since=app.clock() + timedelta(minutes=1))) == []

        status, out = _run(["auto-links", "--since", since.isoformat(), "--revoke"],
                           monkeypatch, ops_dsn, now=app.clock())
        assert status == 0 and out.splitlines()[-1] == "listed 1, revoked 1"
        line = json.loads(out.splitlines()[0])
        assert (line["revoked"], line["sessions_ended"], line["left_without_a_way"]) == (
            True, 1, False)
        identity = uuid.UUID(line["identity_id"])
        assert _rows(database, "SELECT subject FROM external_identities WHERE owner_id = %s"
                               " ORDER BY subject", owner) == [
            ("apple|001.kept",), ("google-oauth2|owner",)]
        assert _rows(database, "SELECT action, metadata FROM audit_events WHERE target_id = %s"
                               " AND action LIKE 'identity.%%' ORDER BY occurred_at", identity) == [
            ("identity.link", {"reason_code": "auto_email_web"}),
            ("identity.accept", {}),
            ("identity.unlink", {"reason_code": "operator"})]
        # The link's own device is told why; the owner's goes on and is told what happened.
        assert linked.get("/api/auth/session").json() == _ended("link_revoked")
        notices = own.get("/api/auth/session").json()["notices"]
        assert [(n["kind"], n["reason"]) for n in notices] == [("identity_removed", "operator")]
        assert confirmed is not None


# ---- the hourly sweep ----------------------------------------------------------------------------


def test_the_sweep_removes_links_nobody_accepted_prunes_the_cap_and_records_its_run(
        database, roles, tmp_path, ops_dsn, monkeypatch) -> None:
    owner = _owner_account(database, roles, tmp_path)
    app = _linking(database, roles, tmp_path, owner)
    with app.client():
        waiting, callback = _web(app, "email|owner-late", "owner@gmail.com")
        assert callback.headers["location"] == "/?signin=linked"
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO address_link_events VALUES (%s, %s)",
                         (b"o" * 32, app.clock() - timedelta(days=2)))
        ops = IdentityOps(ops_dsn)
        assert asyncio.run(ops.last_sweep()) is None
        assert asyncio.run(ops.sweep(now=app.clock())) == (0, 1)      # not yet 15 minutes
        app.clock.value += timedelta(minutes=16)
        status, out = _run(["sweep-pending"], monkeypatch, ops_dsn, now=app.clock())
        assert (status, out) == (0, "removed 1, pruned 0\n")
        last = asyncio.run(ops.last_sweep())
        assert (last["removed"], last["pruned"]) == (1, 0)
        assert datetime.fromisoformat(last["last_ran_at"]) == app.clock()
        assert _rows(database, "SELECT count(*) FROM external_identities WHERE subject ="
                               " 'email|owner-late'") == [(0,)]
        assert _rows(database, "SELECT reason FROM identity_notices WHERE owner_id = %s"
                               " AND kind = 'identity_removed'", owner) == [("not_accepted",)]
        # A link nobody accepted gives its device no reason: it never entered the account.
        assert waiting.get("/api/auth/session").json() == PLAIN
        status, out = _run(["last-sweep"], monkeypatch, ops_dsn)
        assert json.loads(out)["removed"] == 1


# ---- why a session ended ----------------------------------------------------------------------------


def test_each_ended_session_tells_its_holder_why_and_nothing_else_does(
        database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with app.client():
        web = _reader(app, "google-oauth2|made-up-why")
        owner = _owner(web)
        # One device ended from another's list of sessions.
        phone = Native(app)
        assert phone.sign_in("google-oauth2|made-up-why").status_code == 200
        mine = next(item["id"] for item in web.get("/api/auth/sessions").json()
                    if item["kind"] == "ios")
        assert web.delete(f"/api/auth/sessions/{mine}", headers=_csrf(web)).status_code == 204
        assert phone.request("GET", "/api/auth/session").json() == _ended("signed_out_remotely")
        assert phone.request("GET", "/api/books").json() == _ended("signed_out_remotely")
        # A way removed.
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                         " accepted_at, confirmed_at) VALUES (%s, %s, 'apple|001.why', 'added',"
                         " now(), now())", (owner, ISSUER))
        apple = Native(app)
        assert apple.sign_in("apple|001.why").status_code == 200
        way = next(item["id"] for item in web.get("/api/auth/identities").json()
                   if item["provider"] == "apple")
        assert web.delete(f"/api/auth/identities/{way}",
                          headers=_csrf(web)).json()["status"] == "removed"
        assert apple.request("GET", "/api/auth/session").json() == _ended("identity_removed")
        # Signed out everywhere: every device, the browser that asked included.
        other = Native(app, "android")
        assert other.sign_in("google-oauth2|made-up-why").status_code == 200
        kept = dict(web.cookies)
        assert web.post("/api/auth/sessions/revoke-all", headers=_csrf(web)).status_code == 200
        assert other.request("GET", "/api/auth/session").json() == _ended("signed_out_everywhere")
        # (The browser that asked was signed out in the answer; its old cookie is told too.)
        stale = app.client()
        stale.cookies.update(kept)
        assert stale.get("/api/auth/session").json() == _ended("signed_out_everywhere")
        assert stale.get("/api/books").json() == _ended("signed_out_everywhere")
        # None: signing out, an unknown token, a session that expired.
        web = _reader(app, "google-oauth2|made-up-why", client=web)
        cookies = dict(web.cookies)
        assert web.post("/api/auth/logout", headers=_csrf(web)).status_code in (200, 204)
        again = app.client()
        again.cookies.update(cookies)
        assert again.get("/api/auth/session").json() == PLAIN
        stranger = Native(app)
        stranger.token = "x" * 43
        assert stranger.request("GET", "/api/auth/session").json() == PLAIN
        late = Native(app)
        assert late.sign_in("google-oauth2|made-up-why").status_code == 200
        app.clock.value += timedelta(hours=2)                 # past its absolute lifetime
        assert late.request("GET", "/api/auth/session").json() == PLAIN
        # A session revoked only after it would have expired is told nothing either.
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE sessions SET ended_reason = 'signed_out_everywhere'"
                         " WHERE owner_id = %s AND ended_reason IS NULL", (owner,))
        assert late.request("GET", "/api/auth/session").json() == PLAIN


def test_a_stopped_way_tells_its_sessions_why_before_and_after_the_clean_up(
        database, roles, tmp_path) -> None:
    opened = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with opened.client():
        owner = _owner(_reader(opened, "google-oauth2|made-up-stop"))
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                         " accepted_at, confirmed_at) VALUES (%s, %s, 'apple|001.stop', 'added',"
                         " now(), now())", (owner, ISSUER))
        apple = Native(opened)
        assert apple.sign_in("apple|001.stop").status_code == 200
    stopped = App(database, roles, tmp_path, sign_in_methods="google,apple",
                  sign_in_stopped="apple")
    with stopped.client():
        apple.app, apple.client = stopped, stopped.client()
        assert apple.request("GET", "/api/auth/session").json() == _ended("method_stopped")
        with psycopg.connect(database) as conn:          # the runbook's clean-up (4i)
            conn.execute("UPDATE sessions s SET revoked_at = %s,"
                         " ended_reason = 'method_stopped' FROM external_identities i"
                         " WHERE s.owner_id = i.owner_id AND s.identity_id = i.id"
                         " AND split_part(i.subject, '|', 1) = 'apple' AND s.revoked_at IS NULL",
                         (stopped.clock(),))
    lifted = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with lifted.client():
        apple.app, apple.client = lifted, lifted.client()
        assert apple.request("GET", "/api/auth/session").json() == _ended("method_stopped")


def test_a_session_whose_way_is_gone_is_refused(database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, sign_in_methods="google,apple")
    with app.client():
        owner = _owner(_reader(app, "google-oauth2|made-up-gone"))
        with psycopg.connect(database) as conn:
            conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                         " accepted_at, confirmed_at) VALUES (%s, %s, 'apple|001.gone', 'added',"
                         " now(), now())", (owner, ISSUER))
        apple = Native(app)
        assert apple.sign_in("apple|001.gone").status_code == 200
        with psycopg.connect(database) as conn:            # as if removed while it was made
            conn.execute("DELETE FROM external_identities WHERE subject = 'apple|001.gone'")
        assert apple.request("GET", "/api/auth/session").status_code == 401


# ---- deleting or restoring at the reader's emailed request ------------------------------------------


def _reply(code: str | None, *, sender: str = "reader@gmail.com",
           results: str = "mx.google.com; dkim=pass header.i=@gmail.com header.s=s1;"
                          " spf=pass smtp.mailfrom=reader@gmail.com;"
                          " dmarc=pass (p=NONE sp=QUARANTINE dis=NONE) header.from=gmail.com",
           lower: str | None = None) -> bytes:
    message = EmailMessage()
    message["Authentication-Results"] = results
    if lower is not None:
        message["Authentication-Results"] = lower
    message["From"] = f"Made-up Reader <{sender}>"
    message["To"] = OPERATOR
    message["Subject"] = "Re: Deleting your Mothli account"
    message.set_content("Yes, please delete it.\n\n> " + (
        f"reply to this email and keep this code in your reply: {code}" if code else "Hello"))
    return bytes(message)


def _code(mailer: RecordingMailer) -> str:
    return re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}", mailer.sent[-1].text).group(0)


def test_deletion_on_request_needs_a_proven_reply_and_takes_the_readers_own_path(
        database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, operator_contact_email=OPERATOR)
    with app.client():
        reader, _callback = _web(app, "google-oauth2|made-up-asks", "Reader@Gmail.com")
        owner = _owner(reader)
        state = web_state(app.settings)
        now = app.clock()

        def run(argv, **kwargs):
            return identities.main(argv, state=state, now=now, **kwargs)

        # No mail account: nothing is sent and nothing kept.
        assert run(["request-deletion", "--owner", str(owner), "--challenge"],
                   mailer=NoMailer()) == 2
        assert _rows(database, "SELECT count(*) FROM account_challenges") == [(0,)]
        mailer = RecordingMailer()
        assert run(["request-deletion", "--owner", str(owner), "--challenge"],
                   mailer=mailer) == 0
        (mail,) = mailer.sent
        assert (mail.to, mail.reply_to) == ("Reader@Gmail.com", OPERATOR)
        code = _code(mailer)
        assert code not in json.dumps(_rows(database, "SELECT encode(code_digest, 'hex')"
                                                      " FROM account_challenges"))

        def confirm(raw: bytes) -> int:
            return run(["request-deletion", "--owner", str(owner), "--confirm",
                        "--authserv-id", "mx.google.com"], stdin=io.BytesIO(raw))

        refused = [
            # A header the sender wrote, below one from another receiving server.
            _reply(code, results="mx.attacker.example; dkim=pass header.d=gmail.com;"
                                 " dmarc=pass header.from=gmail.com"),
            _reply(code, results="mx.google.com; dkim=pass header.d=gmail.com;"
                                 " dmarc=fail header.from=gmail.com"),
            _reply(code, results="mx.google.com; dkim=pass header.d=attacker.example;"
                                 " dmarc=pass header.from=gmail.com"),
            _reply(code, sender="someone.else@gmail.com"),
        ]
        for raw in refused:
            assert confirm(raw) == 2
        assert _rows(database, "SELECT status FROM users WHERE id = %s", owner) == [("active",)]
        assert confirm(_reply(code)) == 0
        assert _rows(database, "SELECT status FROM users WHERE id = %s", owner) == [("deleting",)]
        assert _rows(database, "SELECT actor_kind, metadata FROM audit_events WHERE owner_id = %s"
                               " AND action = 'account.delete'", owner) == [
            ("system", {"reason_code": "operator"})]
        assert reader.get("/api/auth/session").status_code == 401
        assert _rows(database, "SELECT count(*) FROM account_challenges") == [(0,)]
        # The code is spent; restoring needs its own.
        assert confirm(_reply(code)) == 2
        assert run(["restore", "--owner", str(owner), "--challenge"], mailer=mailer) == 0
        restore = _code(mailer)
        assert run(["restore", "--owner", str(owner), "--confirm", "--authserv-id",
                    "mx.google.com"], stdin=io.BytesIO(_reply(code))) == 2
        assert run(["restore", "--owner", str(owner), "--confirm", "--authserv-id",
                    "mx.google.com"], stdin=io.BytesIO(_reply(restore))) == 0
        assert _rows(database, "SELECT status FROM users WHERE id = %s", owner) == [("active",)]
        assert _rows(database, "SELECT actor_kind, metadata FROM audit_events WHERE owner_id = %s"
                               " AND action = 'account.restore'", owner) == [
            ("system", {"reason_code": "operator"})]


def test_five_refused_replies_spend_the_code(database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, operator_contact_email=OPERATOR)
    with app.client():
        reader, _callback = _web(app, "google-oauth2|made-up-five", "reader@gmail.com")
        owner = _owner(reader)
        state, mailer = web_state(app.settings), RecordingMailer()
        now = datetime.now(UTC)
        assert identities.main(["request-deletion", "--owner", str(owner), "--challenge"],
                               state=state, mailer=mailer, now=now) == 0
        code = _code(mailer)
        for _attempt in range(5):
            assert identities.main(
                ["request-deletion", "--owner", str(owner), "--confirm", "--authserv-id",
                 "mx.google.com"], state=state, now=now,
                stdin=io.BytesIO(_reply("ABCD-EFGH"))) == 2
        assert identities.main(
            ["request-deletion", "--owner", str(owner), "--confirm", "--authserv-id",
             "mx.google.com"], state=state, now=now, stdin=io.BytesIO(_reply(code))) == 2
        assert _rows(database, "SELECT status FROM users WHERE id = %s", owner) == [("active",)]


# ---- review C-S1 and C-S2: who may decide by mail, and what a reply must prove --------------------


def test_the_code_goes_only_to_strong_addresses_of_settled_ways(database, roles,
                                                                tmp_path) -> None:
    """A mailbox the product keeps on probation (an unconfirmed way, a link nobody accepted), a
    weak address, or a stopped way's address may not delete or keep the account by mail."""
    app = App(database, roles, tmp_path, operator_contact_email=OPERATOR,
              sign_in_methods="google,apple,email", sign_in_stopped="email")
    with app.client():
        reader, _callback = _web(app, "google-oauth2|made-up-many", "settled@gmail.com")
        owner = _owner(reader)
        with psycopg.connect(database) as conn:
            for subject, email, strength, via, confirmed in (
                    ("apple|001.new", "new@icloud.com", "strong", "added", False),
                    ("apple|002.waiting", "waiting@icloud.com", "strong", "auto", False),
                    ("google-oauth2|work", "me@company.example", "weak", "added", True),
                    ("email|stopped", "stopped@gmail.com", "strong", "added", True)):
                conn.execute(
                    "INSERT INTO external_identities (owner_id, issuer, subject, email,"
                    " email_verified, email_normalized, email_strength, email_checked_at,"
                    " linked_via, confirmed_at, accepted_at) VALUES (%s, %s, %s, %s, true, %s,"
                    " %s, now(), %s, %s, %s)",
                    (owner, ISSUER, subject, email, email, strength, via,
                     app.clock() if confirmed else None,
                     None if via == "auto" else app.clock()))
        state, mailer = web_state(app.settings), RecordingMailer()
        assert identities.main(["request-deletion", "--owner", str(owner), "--challenge"],
                               state=state, mailer=mailer, now=app.clock()) == 0
        assert [mail.to for mail in mailer.sent] == ["settled@gmail.com"]
        # With no such address, nothing is sent and nothing kept.
        with psycopg.connect(database) as conn:
            conn.execute("UPDATE external_identities SET email_strength = 'weak'"
                         " WHERE subject = 'google-oauth2|made-up-many'")
            conn.execute("DELETE FROM account_challenges")
        none = RecordingMailer()
        assert identities.main(["request-deletion", "--owner", str(owner), "--challenge"],
                               state=state, mailer=none, now=app.clock()) == 2
        assert none.sent == []
        assert _rows(database, "SELECT count(*) FROM account_challenges") == [(0,)]


GOOD = ("mx.google.com; dkim=pass header.i=@gmail.com header.s=s1;"
        " spf=pass smtp.mailfrom=reader@gmail.com;"
        " dmarc=pass (p=NONE sp=QUARANTINE dis=NONE) header.from=gmail.com")


@pytest.mark.parametrize("case", [
    "lowest_header_passes", "forged_same_id_below", "dmarc_other_domain", "quoted_injection",
    "two_from", "dkim_aligned_fail", "two_dmarc", "no_header", "malformed"])
def test_a_reply_proves_nothing_beyond_its_providers_own_topmost_header(case) -> None:
    from app.hosted.auth.challenges import code_digest, read_reply

    code = "ABCD-EFGH"
    raw = {
        # The provider's header says fail; a passing one below it is the sender's.
        "lowest_header_passes": lambda: _reply(code, results=(
            "mx.google.com; dkim=fail header.d=gmail.com; dmarc=fail header.from=gmail.com"),
            lower=GOOD.replace("mx.google.com", "mx.relay.example")),
        # A forged header naming the operator's own provider, below the provider's real one.
        "forged_same_id_below": lambda: _reply(code, lower=GOOD),
        "dmarc_other_domain": lambda: _reply(code, results=GOOD.replace(
            "header.from=gmail.com", "header.from=attacker.example")),
        # A quoted value holding "; dmarc=pass ..." is one value, never a second result.
        "quoted_injection": lambda: _reply(code, results=(
            'mx.google.com; dkim=fail header.d=gmail.com; dmarc=fail header.from=gmail.com;'
            ' spf=pass smtp.mailfrom="x; dkim=pass header.d=gmail.com; dmarc=pass'
            ' header.from=gmail.com"@attacker.example')),
        "two_from": lambda: _two_from(code),
        "dkim_aligned_fail": lambda: _reply(code, results=GOOD.replace(
            "dkim=pass header.i=@gmail.com header.s=s1;",
            "dkim=pass header.i=@gmail.com; dkim=fail header.d=gmail.com;")),
        "two_dmarc": lambda: _reply(code, results=GOOD + "; dmarc=pass header.from=gmail.com"),
        "no_header": lambda: _without_results(code),
        "malformed": lambda: _reply(code, results=GOOD + ' (an open comment'),
    }[case]()
    reply = read_reply(raw, authserv_id="mx.google.com")
    assert reply.problems, case
    assert code_digest(code) in reply.code_digests or case == "two_from"


def test_a_genuine_reply_passes() -> None:
    from app.hosted.auth.challenges import read_reply

    assert read_reply(_reply("ABCD-EFGH"), authserv_id="mx.google.com").problems == ()


def _two_from(code: str) -> bytes:
    raw = _reply(code)
    return raw.replace(b"From: ", b"From: Other <other@gmail.com>\nFrom: ", 1)


def _without_results(code: str) -> bytes:
    raw = _reply(code)
    head, _sep, rest = raw.partition(b"\n")
    assert head.startswith(b"Authentication-Results:")
    return rest


def test_an_expired_code_is_refused(database, roles, tmp_path) -> None:
    app = App(database, roles, tmp_path, operator_contact_email=OPERATOR)
    with app.client():
        reader, _callback = _web(app, "google-oauth2|made-up-late", "reader@gmail.com")
        owner = _owner(reader)
        state, mailer = web_state(app.settings), RecordingMailer()
        assert identities.main(["request-deletion", "--owner", str(owner), "--challenge"],
                               state=state, mailer=mailer, now=app.clock()) == 0
        later = app.clock() + timedelta(hours=73)
        assert identities.main(
            ["request-deletion", "--owner", str(owner), "--confirm", "--authserv-id",
             "mx.google.com"], state=state, now=later,
            stdin=io.BytesIO(_reply(_code(mailer)))) == 2
        assert _rows(database, "SELECT status FROM users WHERE id = %s", owner) == [("active",)]
