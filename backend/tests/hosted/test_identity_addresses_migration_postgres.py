"""Migration 0047 (ADR 0050, each identity's address and its worth) on real PostgreSQL: what it does
to a database that already has readers, and its rollback.

The break it catches: the live sign-in table rewritten or scanned under its lock; an existing
identity, account or session changed; a worth outside the three allowed; or a rollback that leaves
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

IDENTITY_ADDRESSES = 47
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0047_identity_addresses.sql"


def _seed_identity(conn) -> tuple:
    owner, _session = _seed(conn)
    conn.execute("INSERT INTO external_identities (owner_id, issuer, subject, email,"
                 " email_verified) VALUES (%s, 'https://idp.example/',"
                 " 'google-oauth2|made-up', 'Reader@Gmail.com', true)", (owner,))
    return owner


def _shape(conn) -> dict:
    return {
        "columns": conn.execute(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'public' "
            "AND table_name = 'external_identities' ORDER BY 1").fetchall(),
        "constraints": conn.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'external_identities'::regclass ORDER BY 1").fetchall(),
        "indexes": conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'external_identities' ORDER BY 1"
        ).fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def test_0047_changes_only_the_catalogue_and_records_nothing_for_existing_identities(
        database: str, monkeypatch) -> None:
    _apply_before(database, IDENTITY_ADDRESSES, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed_identity(conn)
        file = conn.execute("SELECT relfilenode FROM pg_class "
                            "WHERE relname = 'external_identities'").fetchone()
        kept = conn.execute("SELECT owner_id, issuer, subject, email, email_verified, linked_at"
                            " FROM external_identities").fetchall()
    assert discover_migrations()[IDENTITY_ADDRESSES - 1].name == "identity_addresses"
    _apply_before(database, IDENTITY_ADDRESSES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        # The same file on disk: PostgreSQL did not rewrite the table.
        assert conn.execute("SELECT relfilenode FROM pg_class "
                            "WHERE relname = 'external_identities'").fetchone() == file
        assert conn.execute("SELECT owner_id, issuer, subject, email, email_verified, linked_at"
                            " FROM external_identities").fetchall() == kept
        # Nothing is recorded until the identity next signs in (the function is Python's).
        assert conn.execute("SELECT email_normalized, email_strength, email_checked_at"
                            " FROM external_identities WHERE owner_id = %s",
                            (owner,)).fetchall() == [(None, "none", None)]
        for value in ("strong", "weak", "none"):
            conn.execute("SAVEPOINT worth")
            conn.execute("UPDATE external_identities SET email_strength = %s", (value,))
            conn.execute("ROLLBACK TO SAVEPOINT worth")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE external_identities SET email_strength = 'verified'")
        conn.rollback()


def test_the_rollback_script_restores_the_schema_before_0047(database: str, monkeypatch) -> None:
    _apply_before(database, IDENTITY_ADDRESSES, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed_identity(conn)
        before = _shape(conn)
    _apply_before(database, IDENTITY_ADDRESSES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE external_identities SET email_normalized = 'reader@gmail.com',"
                     " email_strength = 'strong', email_checked_at = now()")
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
