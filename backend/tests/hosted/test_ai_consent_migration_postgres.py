"""Migration 0046 (ADR 0047, AI consent) on real PostgreSQL: what it does to a database that already
has readers, and its rollback.

The break it catches: the migration writing an answer for any existing reader (every account
must start with none, so nothing changes for a web reader on deploy), the table losing forced
row-level security, or a rollback that leaves anything behind or cannot be followed by the
migration again.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import apply_migrations, discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import (
    SESSION_IDENTITIES,
    _apply_before,
    _seed,
)

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database          # an empty database: each test applies what it needs

AI_CONSENT = 46
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0046_ai_consent.sql"


def _shape(conn) -> dict:
    return {
        "tables": conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "policies": conn.execute(
            "SELECT tablename, policyname FROM pg_policies ORDER BY 1, 2").fetchall(),
        "indexes": conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def test_0046_starts_every_existing_reader_with_no_answer_under_forced_row_security(
        database: str, monkeypatch) -> None:
    _apply_before(database, AI_CONSENT, monkeypatch)
    with psycopg.connect(database) as conn:
        _seed(conn)
        users = conn.execute("SELECT count(*) FROM users").fetchone()[0]
    assert discover_migrations()[AI_CONSENT - 1].name == "ai_consent"
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM ai_consents").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == users
        assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                            "WHERE oid = 'ai_consents'::regclass").fetchone() == (True, True)
        assert conn.execute("SELECT policyname FROM pg_policies WHERE tablename = 'ai_consents'"
                            ).fetchall() == [("ai_consents_owner_isolation",)]
        # Only the three answers, from the three kinds of client, for a real version.
        owner = conn.execute("SELECT id FROM users LIMIT 1").fetchone()[0]
        for decision, version, kind in (("maybe", 1, "web"), ("granted", 0, "web"),
                                        ("granted", 1, "watch")):
            with pytest.raises(psycopg.errors.CheckViolation):
                with conn.transaction():
                    conn.execute("INSERT INTO ai_consents (owner_id, consent_version, decision,"
                                 " client_kind) VALUES (%s, %s, %s, %s)",
                                 (owner, version, decision, kind))


def test_the_rollback_script_restores_the_schema_before_0046(database: str, monkeypatch) -> None:
    _apply_before(database, AI_CONSENT, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, _session = _seed(conn)
        before = _shape(conn)
    _apply_before(database, AI_CONSENT + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO ai_consents (owner_id, consent_version, decision, client_kind)"
                     " VALUES (%s, 1, 'granted', 'ios')", (owner,))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert conn.execute("SELECT count(*) FROM users WHERE id = %s",
                            (owner,)).fetchone()[0] == 1
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            SESSION_IDENTITIES - 1
        assert conn.execute("SELECT count(*) FROM ai_consents").fetchone()[0] == 0


def test_a_new_reader_row_never_gets_an_answer_by_itself(database: str) -> None:
    """No default, trigger or rule writes an answer: a reader created after 0046 has none."""
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        owner = uuid.uuid4()
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')",
                     (owner,))
        assert conn.execute("SELECT count(*) FROM ai_consents WHERE owner_id = %s",
                            (owner,)).fetchone()[0] == 0
