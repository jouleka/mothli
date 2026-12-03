"""Migration 0045 (ADR 0047) on a database that already has sessions, and its rollback.

The break it catches: the migration rewriting the live sessions table (a long lock on every
sign-in), changing an existing session, letting a session of an unknown kind in, an owner table
without row-level security, or a rollback script that does not bring back exactly the schema
before it (or that leaves a native token able to sign in on the older code)."""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import conninfo, sql

from app.hosted.migrations import apply_migrations, discover_migrations

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def admin_dsn() -> str:
    import os

    dsn = os.environ.get("TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("TEST_POSTGRES_DSN is required for the real PostgreSQL suite")
    return dsn


@pytest.fixture()
def database(admin_dsn: str):
    """An empty database: each test applies the migrations it needs."""
    name = f"m0045_{uuid.uuid4().hex}"
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield conninfo.make_conninfo(admin_dsn, dbname=name)
    finally:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()", (name,))
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))

NATIVE_SESSIONS = 45
# Migration 0052 refuses while sessions record no way of signing in (as this seed's do: older
# code still serving); the earlier migrations' tests apply everything before it. Its own tests
# cover it.
SESSION_IDENTITIES = 52
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0045_native_sessions.sql"


def _apply_before(database: str, version: int, monkeypatch) -> None:
    from app.hosted import migrations

    older = tuple(item for item in discover_migrations() if item.version < version)
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "discover_migrations", lambda: older)
        apply_migrations(database)


def _shape(conn) -> dict:
    """Everything 0045 touches: the two tables' columns and constraints, the public tables, the
    policies, and the migration history."""
    return {
        "columns": conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'public' "
            "AND table_name IN ('sessions', 'oidc_login_attempts') ORDER BY 1, 2").fetchall(),
        "constraints": conn.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
            "FROM pg_constraint WHERE conrelid IN ('sessions'::regclass, "
            "'oidc_login_attempts'::regclass) ORDER BY 1, 2").fetchall(),
        "tables": conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "policies": conn.execute(
            "SELECT tablename, policyname FROM pg_policies ORDER BY 1, 2").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def _seed(conn) -> tuple[uuid.UUID, uuid.UUID]:
    owner, session = uuid.uuid4(), uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
    conn.execute(
        "INSERT INTO sessions (owner_id, id, session_digest, csrf_digest, oidc_issuer, "
        "expires_at) VALUES (%s, %s, %s, %s, 'https://idp.example/', now() + interval '1 day')",
        (owner, session, uuid.uuid4().bytes * 2, uuid.uuid4().bytes * 2))
    conn.execute(
        "INSERT INTO oidc_login_attempts (state_digest, browser_digest, issuer, code_verifier, "
        "nonce, return_to, created_at, expires_at) VALUES (%s, %s, 'https://idp.example/', %s, "
        "%s, '/', now(), now() + interval '30 minutes')",
        (uuid.uuid4().bytes * 2, uuid.uuid4().bytes * 2, "v" * 43, "n" * 43))
    return owner, session


def test_0045_changes_only_the_catalogue_of_the_live_tables_and_keeps_every_session(
        database: str, monkeypatch) -> None:
    _apply_before(database, NATIVE_SESSIONS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, session = _seed(conn)
        files = conn.execute(
            "SELECT relname, relfilenode FROM pg_class WHERE relname IN "
            "('sessions', 'oidc_login_attempts') ORDER BY 1").fetchall()
        kept = conn.execute("SELECT session_digest, csrf_digest, expires_at FROM sessions"
                            ).fetchall()
    # (0052 later gives every session its way of signing in; this seed has none to give.)
    _apply_before(database, NATIVE_SESSIONS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        # Same files on disk: PostgreSQL did not rewrite either table.
        assert conn.execute(
            "SELECT relname, relfilenode FROM pg_class WHERE relname IN "
            "('sessions', 'oidc_login_attempts') ORDER BY 1").fetchall() == files
        assert conn.execute("SELECT session_digest, csrf_digest, expires_at FROM sessions"
                            ).fetchall() == kept
        assert conn.execute(
            "SELECT client_kind, device_id, identity_id, authenticated_at FROM sessions "
            "WHERE owner_id = %s AND id = %s", (owner, session)).fetchone() == (
            "web", None, None, None)
        assert conn.execute("SELECT intent, session_id FROM oidc_login_attempts").fetchone() == (
            "sign_in", None)
        for value in ("ios", "android", "web"):
            conn.execute("SAVEPOINT kind")
            conn.execute("UPDATE sessions SET client_kind = %s", (value,))
            conn.execute("ROLLBACK TO SAVEPOINT kind")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE sessions SET client_kind = 'desktop'")
        conn.rollback()
    with psycopg.connect(database) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE oidc_login_attempts SET intent = 'link_ticket'")
        conn.rollback()
    with psycopg.connect(database) as conn:
        assert conn.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN "
            "('identity_notices', 'native_attempt_nonces', 'pending_identities') ORDER BY 1"
        ).fetchall() == [("identity_notices", True, True),
                         ("native_attempt_nonces", False, False),
                         ("pending_identities", False, False)]
        # Revision 2 has no link tickets and no stored native attempts.
        assert not conn.execute(
            "SELECT 1 FROM pg_tables WHERE tablename IN ('identity_link_tickets', "
            "'native_login_attempts')").fetchall()
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO pending_identities (digest, kind, issuer, subject, "
                         "email_verified, display_name, created_at, expires_at) VALUES "
                         "(%s, 'link', 'i', 's', false, 'd', now(), now() + interval '1 minute')",
                         (b"d" * 32,))
        conn.rollback()


def test_the_rollback_script_restores_the_schema_before_0045_and_ends_native_sessions(
        database: str, monkeypatch) -> None:
    _apply_before(database, NATIVE_SESSIONS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, _session = _seed(conn)
        before = _shape(conn)
    # Up to 0045 only: a later migration has its own rollback, run before this one (newest first).
    _apply_before(database, NATIVE_SESSIONS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        native = uuid.uuid4()
        conn.execute(
            "INSERT INTO sessions (owner_id, id, session_digest, csrf_digest, expires_at, "
            "client_kind, device_id, authenticated_at) VALUES (%s, %s, %s, %s, "
            "now() + interval '1 day', 'ios', %s, now())",
            (owner, native, uuid.uuid4().bytes * 2, uuid.uuid4().bytes * 2, uuid.uuid4()))
        conn.execute("INSERT INTO native_attempt_nonces VALUES (%s, now())", (b"n" * 32,))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        # The native session is revoked, so the older code (no kind filter) cannot use it.
        assert conn.execute("SELECT revoked_at IS NOT NULL FROM sessions WHERE id = %s",
                            (native,)).fetchone() == (True,)
        assert conn.execute("SELECT count(*) FROM sessions WHERE revoked_at IS NULL"
                            ).fetchone()[0] == 1
    # And the migration applies again on top, as on the next deployment of the newer code (up
    # to 0051: 0052 refuses while sessions made within the hour record no way of signing in,
    # as these seeded ones do; its own test covers it).
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            SESSION_IDENTITIES - 1
