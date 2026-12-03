"""Migration 0048 (ADR 0051, ways to sign in) on real PostgreSQL: what it does to a database that
already has readers, and its rollback.

The break it catches: a live sign-in table rewritten or scanned under its lock; an existing
account, identity or notice changed; a value outside the allowed ones; or a rollback that leaves
anything behind or cannot be followed by the migration again.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import (
    SESSION_IDENTITIES,
    _apply_before,
    _seed,
)

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database          # an empty database: each test applies what it needs

WAYS = 48
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0048_ways_to_sign_in.sql"
TABLES = ("users", "external_identities", "identity_notices")


def _seed_reader(conn):
    owner, _session = _seed(conn)
    conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                 " email_verified) VALUES (%s, 'https://idp.example/',"
                 " 'google-oauth2|made-up', 'reader@gmail.com', true)", (owner,))
    conn.execute("INSERT INTO identity_notices (owner_id, kind, provider, created_at)"
                 " VALUES (%s, 'signed_out_everywhere', NULL, now())", (owner,))
    return owner


def _files(conn) -> dict:
    return {table: conn.execute("SELECT relfilenode FROM pg_class WHERE relname = %s",
                                (table,)).fetchone() for table in TABLES}


def _shape(conn) -> dict:
    return {
        table: (
            conn.execute("SELECT column_name, data_type, is_nullable, column_default"
                         " FROM information_schema.columns WHERE table_schema = 'public'"
                         " AND table_name = %s ORDER BY 1", (table,)).fetchall(),
            conn.execute("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
                         " WHERE conrelid = %s::regclass ORDER BY 1", (table,)).fetchall(),
        )
        for table in TABLES
    } | {"history": conn.execute(
        "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall()}


def _refused(conn, statement: str) -> None:
    conn.execute("SAVEPOINT probe")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(statement)
    conn.execute("ROLLBACK TO SAVEPOINT probe")


def test_0048_changes_only_the_catalogue_and_every_existing_row_keeps_its_meaning(
        database: str, monkeypatch) -> None:
    _apply_before(database, WAYS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed_reader(conn)
        files = _files(conn)
    assert discover_migrations()[WAYS - 1].name == "ways_to_sign_in"
    _apply_before(database, WAYS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        # The same files on disk: PostgreSQL rewrote none of the three tables.
        assert _files(conn) == files
        assert conn.execute("SELECT auto_link, auto_link_answered_at FROM users WHERE id = %s",
                            (owner,)).fetchall() == [("unasked", None)]
        assert conn.execute("SELECT linked_via, confirmed_at FROM external_identities"
                            " WHERE owner_id = %s", (owner,)).fetchall() == [("created", None)]
        assert conn.execute("SELECT client_kind, automatic, acknowledged_at, mailed_at"
                            " FROM identity_notices WHERE owner_id = %s",
                            (owner,)).fetchall() == [(None, False, None, None)]
        _refused(conn, "UPDATE users SET auto_link = 'maybe'")
        _refused(conn, "UPDATE external_identities SET linked_via = 'merged'")
        _refused(conn, "UPDATE identity_notices SET client_kind = 'desktop'")
        for value in ("on", "off", "unasked"):
            conn.execute("UPDATE users SET auto_link = %s WHERE id = %s", (value, owner))
        for value in ("created", "added", "auto", "confirmed_code"):
            conn.execute("UPDATE external_identities SET linked_via = %s", (value,))
        conn.rollback()


def test_the_rollback_script_restores_the_schema_before_0048(database: str, monkeypatch) -> None:
    _apply_before(database, WAYS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed_reader(conn)
        before = _shape(conn)
    _apply_before(database, WAYS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE users SET auto_link = 'on', auto_link_answered_at = now()")
        conn.execute("UPDATE external_identities SET linked_via = 'added'")
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert conn.execute("SELECT count(*) FROM external_identities WHERE owner_id = %s",
                            (owner,)).fetchone()[0] == 1
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            SESSION_IDENTITIES - 1


NOTICE_SOURCES = 49


def test_0049_records_where_notices_come_from_and_rolls_back(database: str, monkeypatch) -> None:
    """Which session made a change and which way it is about: nullable, so every notice written
    before stays as it was (and may be acknowledged by any session, as before)."""
    _apply_before(database, NOTICE_SOURCES, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed_reader(conn)
        before = _shape(conn)
        file = conn.execute("SELECT relfilenode FROM pg_class"
                            " WHERE relname = 'identity_notices'").fetchone()
    assert discover_migrations()[NOTICE_SOURCES - 1].name == "notice_sources"
    _apply_before(database, NOTICE_SOURCES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT relfilenode FROM pg_class"
                            " WHERE relname = 'identity_notices'").fetchone() == file
        assert conn.execute("SELECT made_by_session, identity_id FROM identity_notices"
                            " WHERE owner_id = %s", (owner,)).fetchall() == [(None, None)]
    rollback = Path(__file__).parents[2] / "scripts" / "rollback_0049_notice_sources.sql"
    with psycopg.connect(database) as conn:
        conn.execute(rollback.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
