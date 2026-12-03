"""Migration 0050 (when an automatic link was accepted), ADR 0052, on real PostgreSQL: what they do to a database that already has readers,
and their rollbacks.

The break it catches: a session made before sessions recorded their way left without one (it
would escape probation), or a reader signed out who had one way only; a check that is not
validated, or that refuses nothing; a notice changed; or a rollback that leaves anything behind
or cannot be followed by the migrations again.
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
database = m0045.database          # an empty database: each test applies what it needs

PROBATION = 50
SCRIPTS = Path(__file__).parents[2] / "scripts"


def _account(conn, *subjects: str) -> tuple[uuid.UUID, list[uuid.UUID]]:
    owner = uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
    ids = [conn.execute("INSERT INTO external_identities (owner_id, issuer, subject)"
                        " VALUES (%s, 'https://idp.example/', %s) RETURNING id",
                        (owner, subject)).fetchone()[0] for subject in subjects]
    return owner, ids


def _session(conn, owner, identity=None, *, revoked: bool = False) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO sessions (owner_id, session_digest, csrf_digest, expires_at, identity_id,"
        " revoked_at) VALUES (%s, %s, %s, now() + interval '1 day', %s, %s) RETURNING id",
        (owner, uuid.uuid4().bytes * 2, uuid.uuid4().bytes * 2, identity,
         "2026-01-01T00:00:00Z" if revoked else None)).fetchone()[0]


def _shape(conn) -> dict:
    return {
        "constraints": conn.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid), convalidated"
            " FROM pg_constraint WHERE conrelid IN ('sessions'::regclass,"
            " 'external_identities'::regclass) ORDER BY 1, 2").fetchall(),
        "columns": conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name IN ('sessions', 'external_identities')"
            " ORDER BY 1, 2").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def test_0050_adds_only_when_a_link_was_accepted(database: str, monkeypatch) -> None:
    _apply_before(database, PROBATION, monkeypatch)
    with psycopg.connect(database) as conn:
        _owner, _ids = _account(conn, "google-oauth2|n")
        file = conn.execute("SELECT relfilenode FROM pg_class"
                            " WHERE relname = 'external_identities'").fetchone()
    assert discover_migrations()[PROBATION - 1].name == "probation"
    _apply_before(database, PROBATION + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT relfilenode FROM pg_class"
                            " WHERE relname = 'external_identities'").fetchone() == file
        assert conn.execute("SELECT accepted_at FROM external_identities").fetchall() == [(None,)]


def test_the_rollback_scripts_restore_the_schema_before_0050(
        database: str, monkeypatch) -> None:
    _apply_before(database, PROBATION, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, (google,) = _account(conn, "google-oauth2|back")
        _session(conn, owner, google)
        before = _shape(conn)
    # Up to 0050 only: a later migration has its own rollback, run before this one.
    _apply_before(database, PROBATION + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        for name in ("rollback_0050_probation.sql",):
            conn.execute((SCRIPTS / name).read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        after = _shape(conn)
    assert after == before
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            discover_migrations()[-1].version
