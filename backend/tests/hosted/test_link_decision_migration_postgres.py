"""Migration 0051 (ADR 0054, linking by address) on real PostgreSQL: what it does to a database
that already has readers, and its rollback.

The break it catches: a live table rewritten under its lock; an existing session left able to
skip "Welcome back" or a held identity changed; a kind or reason outside the allowed ones; or a
rollback that leaves anything behind or cannot be followed by the migration again.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import apply_migrations, discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

LINK_DECISION = 51
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0051_link_decision.sql"


def _seed(conn) -> uuid.UUID:
    owner = uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up')", (owner,))
    identity = conn.execute("INSERT INTO external_identities (owner_id, issuer, subject)"
                            " VALUES (%s, 'https://idp.example/', 'google-oauth2|m')"
                            " RETURNING id", (owner,)).fetchone()[0]
    conn.execute("INSERT INTO sessions (owner_id, session_digest, csrf_digest, expires_at,"
                 " identity_id) VALUES (%s, %s, %s, now() + interval '1 day', %s)",
                 (owner, b"s" * 32, b"c" * 32, identity))
    return owner


def _shape(conn) -> dict:
    return {
        "columns": conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name IN ('sessions', 'pending_identities',"
            " 'identity_notices') ORDER BY 1, 2").fetchall(),
        "constraints": conn.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
            " FROM pg_constraint WHERE conrelid IN ('sessions'::regclass,"
            " 'pending_identities'::regclass, 'identity_notices'::regclass) ORDER BY 1, 2"
        ).fetchall(),
        "tables": conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "indexes": conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'external_identities'"
            " ORDER BY 1").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def test_0051_changes_the_catalogue_only_and_every_session_is_entered(
        database: str, monkeypatch) -> None:
    _apply_before(database, LINK_DECISION, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed(conn)
        files = {table: conn.execute("SELECT relfilenode FROM pg_class WHERE relname = %s",
                                     (table,)).fetchone()
                 for table in ("sessions", "pending_identities", "identity_notices")}
    assert discover_migrations()[LINK_DECISION - 1].name == "link_decision"
    _apply_before(database, LINK_DECISION + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        for table, file in files.items():
            assert conn.execute("SELECT relfilenode FROM pg_class WHERE relname = %s",
                                (table,)).fetchone() == file, table
        assert conn.execute("SELECT entry_pending FROM sessions WHERE owner_id = %s",
                            (owner,)).fetchall() == [(False,)]
        conn.execute("SAVEPOINT probe")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO identity_notices (owner_id, kind, created_at, reason)"
                         " VALUES (%s, 'identity_removed', now(), 'because')", (owner,))
        conn.execute("ROLLBACK TO SAVEPOINT probe")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO address_link_events VALUES (%s, now())", (b"short",))
        conn.rollback()


def test_the_rollback_script_restores_the_schema_before_0051(database: str, monkeypatch) -> None:
    _apply_before(database, LINK_DECISION, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed(conn)
        before = _shape(conn)
    _apply_before(database, LINK_DECISION + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE sessions SET entry_pending = true WHERE owner_id = %s", (owner,))
        # A link nobody accepted, with its session and its notice; and one accepted.
        waiting = conn.execute(
            "INSERT INTO external_identities (owner_id, issuer, subject, linked_via)"
            " VALUES (%s, 'https://idp.example/', 'email|waiting', 'auto') RETURNING id",
            (owner,)).fetchone()[0]
        conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, linked_via,"
                     " accepted_at) VALUES (%s, 'https://idp.example/', 'apple|accepted',"
                     " 'auto', now())", (owner,))
        conn.execute("INSERT INTO sessions (owner_id, session_digest, csrf_digest, expires_at,"
                     " identity_id) VALUES (%s, %s, %s, now() + interval '1 day', %s)",
                     (owner, b"w" * 32, b"x" * 32, waiting))
        conn.execute("INSERT INTO identity_notices (owner_id, kind, created_at, identity_id)"
                     " VALUES (%s, 'identity_added', now(), %s)", (owner, waiting))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        # Sessions that waited for "Welcome back", or were made through a link nobody accepted,
        # are ended, and that link is gone, so older code can enter neither.
        assert conn.execute("SELECT bool_and(revoked_at IS NOT NULL) FROM sessions"
                            " WHERE owner_id = %s", (owner,)).fetchone() == (True,)
        assert conn.execute("SELECT subject FROM external_identities WHERE owner_id = %s"
                            " ORDER BY subject", (owner,)).fetchall() == [
            ("apple|accepted",), ("google-oauth2|m",)]
        assert conn.execute("SELECT acknowledged_at IS NOT NULL FROM identity_notices"
                            " WHERE owner_id = %s", (owner,)).fetchall() == [(True,)]
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            discover_migrations()[-1].version
