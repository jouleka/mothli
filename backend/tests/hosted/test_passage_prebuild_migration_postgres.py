"""Migration 0061 (ADR 0062, the catalogue's kept passage sets) on real PostgreSQL: what it does to
a database that already has passage sets, and its rollback.

The break it catches: a set changed by adding the columns (or born kept); a keep without its
time, or naming something other than a catalogue book; or a rollback that loses a set, leaves
anything behind, or cannot be followed by the migration again.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

KEPT = 61
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0061_passage_sets_kept.sql"


def _shape(conn) -> dict:
    return {
        "columns": conn.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = 'public' ORDER BY 1, 2").fetchall(),
        "constraints": conn.execute(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
            " FROM pg_constraint WHERE connamespace = 'public'::regnamespace"
            " ORDER BY 1, 2").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def _seed(conn):
    notes = conn.execute("SELECT account_id FROM notes_account").fetchone()[0]
    set_id = conn.execute(
        "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model, dimensions,"
        " ready_at, no_holder_since) VALUES (%s, %s, %s, 'full-source-v1',"
        " 'm:0123456789abcdef', 4, now(), now()) RETURNING id",
        (notes, "a" * 64, "b" * 64)).fetchone()[0]
    conn.execute("INSERT INTO passage_chapters VALUES (%s, %s, 1, 10)", (notes, set_id))
    conn.execute("INSERT INTO passages VALUES (%s, %s, 1, 0, 10, '[1,0,0,0]')", (notes, set_id))
    return notes, set_id


def _sets(conn) -> list:
    return conn.execute(
        "SELECT owner_id, id, file_hash, split_hash, windows, model, dimensions, ready_at,"
        " no_holder_since, created_at FROM passage_sets ORDER BY id").fetchall()


def test_0061_adds_the_keep_to_every_set_unkept_and_checks_its_shape(
        database, monkeypatch) -> None:
    _apply_before(database, KEPT, monkeypatch)
    with psycopg.connect(database) as conn:
        notes, set_id = _seed(conn)
        before = _sets(conn)
    assert discover_migrations()[KEPT - 1].name == "passage_sets_kept"
    _apply_before(database, KEPT + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert _sets(conn) == before
        assert conn.execute("SELECT kept_for, kept_since FROM passage_sets").fetchall() == [
            (None, None)]
        for statement in (
                "UPDATE passage_sets SET kept_for = 'gutenberg:1342'",
                "UPDATE passage_sets SET kept_since = now()",
                "UPDATE passage_sets SET kept_for = 'gutenberg:0', kept_since = now()",
                "UPDATE passage_sets SET kept_for = 'upload', kept_since = now()",
                "UPDATE passage_sets SET kept_for = 'gutenberg:12345678', kept_since = now()"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(statement)
        conn.execute("UPDATE passage_sets SET kept_for = 'gutenberg:1342', kept_since = now()")
        # The books the command could not build: a catalogue number, a reason from the list.
        conn.execute("INSERT INTO passage_prebuild_skips (kept_for, reason)"
                     " VALUES ('gutenberg:11', 'unavailable')")
        for statement in (
                "INSERT INTO passage_prebuild_skips VALUES ('gutenberg:12', 'no reason')",
                "INSERT INTO passage_prebuild_skips VALUES ('upload', 'drm')"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(statement)
        assert conn.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
            " WHERE oid = 'passage_prebuild_skips'::regclass").fetchone() == (True, True)
        # The cascade is unchanged: a kept set still goes with its rows when deleted directly.
        conn.execute("DELETE FROM passage_sets WHERE id = %s", (set_id,))
        assert conn.execute("SELECT count(*) FROM passages").fetchone()[0] == 0
        assert notes is not None


def test_the_rollback_script_restores_the_schema_before_0061_and_keeps_every_set(
        database, monkeypatch) -> None:
    _apply_before(database, KEPT, monkeypatch)
    with psycopg.connect(database) as conn:
        _seed(conn)
        before = _shape(conn)
        sets = _sets(conn)
    _apply_before(database, KEPT + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET kept_for = 'gutenberg:1342', kept_since = now(),"
                     " no_holder_since = NULL")
        sets = [row[:8] + (None,) + row[9:] for row in sets]
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert _sets(conn) == sets
        assert conn.execute("SELECT count(*) FROM passages").fetchone()[0] == 1
    _apply_before(database, KEPT + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            KEPT
        assert conn.execute("SELECT kept_for FROM passage_sets").fetchall() == [(None,)]
