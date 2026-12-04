"""Migration 0053 (ADR 0055, operating ways of signing in) on real PostgreSQL: what it does to a
database that already has readers, and its rollback.

The break it catches: an existing session given a reason it was never ended for; a reason or a
challenge outside the allowed ones; an owner's challenge readable across owners by the tenant
role; or a rollback that leaves anything behind or cannot be followed by the migration again.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_link_decision_migration_postgres import _seed, _shape
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

OPERATIONS = 53
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0053_identity_operations.sql"


def test_0053_adds_reasons_and_records_and_changes_no_session(database, monkeypatch) -> None:
    _apply_before(database, OPERATIONS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed(conn)
    assert discover_migrations()[OPERATIONS - 1].name == "identity_operations"
    _apply_before(database, OPERATIONS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT ended_reason FROM sessions").fetchall() == [(None,)]
        for statement, values in (
                ("UPDATE sessions SET ended_reason = 'expired'", ()),
                ("INSERT INTO identity_notices (owner_id, kind, reason, created_at) VALUES"
                 " (%s, 'identity_removed', 'hacked', now())", (owner,)),
                ("INSERT INTO account_challenges (owner_id, purpose, code_digest, sent_to,"
                 " created_at, expires_at) VALUES (%s, 'merge', %s, ARRAY[%s], now(), now())",
                 (owner, b"c" * 32, b"a" * 32)),
                ("INSERT INTO identity_sweep (singleton, last_ran_at, removed, pruned)"
                 " VALUES (false, now(), 0, 0)", ())):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(statement, values)
        assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
                            " WHERE oid = 'account_challenges'::regclass").fetchone() == (
            True, True)


def test_the_rollback_script_restores_the_schema_before_0053(database, monkeypatch) -> None:
    _apply_before(database, OPERATIONS, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _seed(conn)
        before = _shape(conn)
    _apply_before(database, OPERATIONS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE sessions SET revoked_at = now(), ended_reason = 'link_revoked'")
        conn.execute("INSERT INTO identity_notices (owner_id, kind, reason, created_at) VALUES"
                     " (%s, 'identity_removed', 'operator', now())", (owner,))
        conn.execute("INSERT INTO account_challenges (owner_id, purpose, code_digest, sent_to,"
                     " created_at, expires_at) VALUES (%s, 'delete', %s, ARRAY[%s], now(),"
                     " now() + interval '1 day')", (owner, b"c" * 32, b"a" * 32))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert conn.execute("SELECT reason FROM identity_notices").fetchall() == [("removed",)]
    _apply_before(database, OPERATIONS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            OPERATIONS
