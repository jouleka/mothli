"""Migrations 0050 (when an automatic link was accepted) and 0052 (every session records its way
of signing in), ADR 0052, on real PostgreSQL: what they do to a database that already has readers,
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

PROBATION, SESSION_IDENTITIES = 50, 52
SCRIPTS = Path(__file__).parents[2] / "scripts"


def _account(conn, *subjects: str) -> tuple[uuid.UUID, list[uuid.UUID]]:
    owner = uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
    ids = [conn.execute("INSERT INTO external_identities (owner_id, issuer, subject)"
                        " VALUES (%s, 'https://idp.example/', %s) RETURNING id",
                        (owner, subject)).fetchone()[0] for subject in subjects]
    return owner, ids


def _session(conn, owner, identity=None, *, revoked: bool = False,
             hours_ago: int = 2) -> uuid.UUID:
    """A session made ``hours_ago`` (made by older code, when it records no way)."""
    return conn.execute(
        "INSERT INTO sessions (owner_id, session_digest, csrf_digest, created_at, last_seen_at,"
        " expires_at, identity_id, revoked_at) VALUES (%s, %s, %s,"
        " now() - make_interval(hours => %s), now() - make_interval(hours => %s),"
        " now() + interval '1 day', %s, %s) RETURNING id",
        (owner, uuid.uuid4().bytes * 2, uuid.uuid4().bytes * 2, hours_ago, hours_ago, identity,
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


def test_0052_gives_every_session_its_way_or_ends_it_and_then_requires_one(
        database: str, monkeypatch) -> None:
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        single, (google,) = _account(conn, "google-oauth2|single")
        older = _session(conn, single)                       # made before the web recorded it
        ended = _session(conn, single, revoked=True)
        recorded = _session(conn, single, google)
        several, ways = _account(conn, "google-oauth2|several", "apple|several")
        unknowable = _session(conn, several)
        kept = _session(conn, several, ways[1])
        # The owner signed in once with the code that records it, as the runbook says.
        newest = _session(conn, single, google, hours_ago=0)
    assert discover_migrations()[SESSION_IDENTITIES - 1].name == "session_identities"
    _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        rows = dict(conn.execute("SELECT id, identity_id FROM sessions").fetchall())
        assert rows == {older: google, ended: google, recorded: google, kept: ways[1],
                        newest: google}
        assert unknowable not in rows
        assert conn.execute("SELECT convalidated FROM pg_constraint"
                            " WHERE conname = 'ck_sessions_identity'").fetchone() == (True,)
        with pytest.raises(psycopg.errors.CheckViolation):
            _session(conn, single, hours_ago=0)


def test_0052_refuses_to_run_while_older_code_is_serving(database: str, monkeypatch) -> None:
    """A session made in the last hour without its way of signing in is proof that code from
    before sessions recorded it is still serving: the deployment stops before anything changes."""
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        single, (google,) = _account(conn, "google-oauth2|serving")
        _session(conn, single, google, hours_ago=0)
        fresh = _session(conn, single, hours_ago=0)
        conn.execute("UPDATE sessions SET created_at = created_at - interval '1 minute'"
                     " WHERE id = %s", (fresh,))     # not the newest: the hour's check finds it
    with pytest.raises(psycopg.errors.InvalidTextRepresentation, match="migration 0052 refused"):
        _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT identity_id FROM sessions WHERE id = %s",
                            (fresh,)).fetchone() == (None,)
        assert conn.execute("SELECT count(*) FROM pg_constraint"
                            " WHERE conname = 'ck_sessions_identity'").fetchone() == (0,)


def test_0052_refuses_on_no_evidence_from_a_quiet_server(database: str, monkeypatch) -> None:
    """Nobody signed in during the last hour: a quiet night proves nothing about the code
    serving. Unless the newest session records its way, it refuses; one sign-in with the new
    code lets it run."""
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        single, (google,) = _account(conn, "google-oauth2|quiet")
        _session(conn, single, hours_ago=3)
    with pytest.raises(psycopg.errors.InvalidTextRepresentation,
                       match="migration 0052 refused: the newest session"):
        _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        _session(conn, single, google, hours_ago=0)
    _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM sessions WHERE identity_id IS NULL"
                            ).fetchone() == (0,)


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


def test_the_rollback_script_restores_the_schema_before_0052(
        database: str, monkeypatch) -> None:
    _apply_before(database, SESSION_IDENTITIES, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, (google,) = _account(conn, "google-oauth2|back52")
        _session(conn, owner, google, hours_ago=0)
        before = _shape(conn)
    _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute((SCRIPTS / "rollback_0052_session_identities.sql").read_text(
            encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
    _apply_before(database, SESSION_IDENTITIES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            SESSION_IDENTITIES
