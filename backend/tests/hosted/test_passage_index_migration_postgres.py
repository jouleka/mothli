"""Migration 0060 (ADR 0060 step 3, the passage index) on real PostgreSQL: what it does to a
database that already has readers and jobs, and its rollback.

The break it catches: a job, book or read map changed by adding the index; an index table
without forced row-level security, with a vector index (which could return fewer than the best
matches under the door's filter), or written as another account than the notes account; a
passage_index job without its book, or two waiting for one book; or a rollback that leaves
anything behind or cannot be followed by the migration again.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

PASSAGE_INDEX = 60
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0060_passage_index.sql"
TABLES = ("passage_sets", "passage_chapters", "passages")


def _shape(conn) -> dict:
    return {
        "tables": conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "jobs": conn.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'jobs'::regclass ORDER BY 1").fetchall(),
        "job_indexes": conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'jobs'"
            " ORDER BY 1").fetchall(),
        "functions": conn.execute(
            "SELECT p.oid::regprocedure::text FROM pg_proc AS p JOIN pg_namespace AS n"
            " ON n.oid = p.pronamespace WHERE n.nspname = 'public' ORDER BY 1").fetchall(),
        "policies": conn.execute(
            "SELECT tablename, policyname FROM pg_policies ORDER BY 1, 2").fetchall(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def _seed(conn) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    owner, book, incarnation = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
    conn.execute("INSERT INTO books (owner_id, id, incarnation, title, schema_version,"
                 " file_hash, split_hash) VALUES (%s, %s, %s, 'A book', 1, %s, %s)",
                 (owner, book, incarnation, "a" * 64, "b" * 64))
    conn.execute("INSERT INTO jobs (owner_id, book_id, book_incarnation, kind,"
                 " idempotency_key, priority) VALUES (%s, %s, %s, 'story_memory',"
                 " 'story-memory:1', 10)", (owner, book, incarnation))
    return owner, book, incarnation


def _rows(conn) -> list:
    return conn.execute("SELECT owner_id, book_id, kind, state, priority FROM jobs"
                        " ORDER BY idempotency_key").fetchall()


def test_0060_adds_the_index_and_its_job_and_changes_nothing_else(database, monkeypatch) -> None:
    _apply_before(database, PASSAGE_INDEX, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, book, incarnation = _seed(conn)
        jobs = _rows(conn)
    assert discover_migrations()[PASSAGE_INDEX - 1].name == "passage_index"
    _apply_before(database, PASSAGE_INDEX + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert _rows(conn) == jobs
        for table in TABLES:
            assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
                                " WHERE oid = %s::regclass", (table,)).fetchone() == (True, True)
            assert {row[0] for row in conn.execute(
                "SELECT am.amname FROM pg_index AS i JOIN pg_class AS c ON c.oid = i.indexrelid"
                " JOIN pg_am AS am ON am.oid = c.relam WHERE i.indrelid = %s::regclass",
                (table,)).fetchall()} == {"btree"}
        notes = conn.execute("SELECT account_id FROM notes_account").fetchone()[0]
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute("INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows,"
                         " model, dimensions) VALUES (%s, %s, %s, 'full-source-v1',"
                         " 'm:0123456789abcdef', 4)", (owner, "a" * 64, "b" * 64))
        for statement in (
                "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model,"
                " dimensions) VALUES (%(n)s, 'x', %(b)s, 'full-source-v1',"
                " 'm:0123456789abcdef', 4)",
                "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model,"
                " dimensions) VALUES (%(n)s, %(a)s, %(b)s, 'full-source-v1', 'Model', 4)",
                "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model,"
                " dimensions, building_token) VALUES (%(n)s, %(a)s, %(b)s, 'full-source-v1',"
                " 'm:0123456789abcdef', 4, gen_random_uuid())",
                "INSERT INTO jobs (owner_id, kind, idempotency_key, priority)"
                " VALUES (%(o)s, 'passage_index', 'passage-index:x', 5)"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(statement, {"n": notes, "a": "a" * 64, "b": "b" * 64, "o": owner})
        # A window hangs from its set (a long chapter's batches come before its row), and goes
        # with it.
        set_id = conn.execute("INSERT INTO passage_sets (owner_id, file_hash, split_hash,"
                              " windows, model, dimensions) VALUES (%s, %s, %s, 'full-source-v1',"
                              " 'm:0123456789abcdef', 4) RETURNING id",
                              (notes, "a" * 64, "b" * 64)).fetchone()[0]
        # The purge's "no holder since" mark (ADR 0060 section 12): a set starts without one.
        assert conn.execute("SELECT no_holder_since FROM passage_sets WHERE id = %s",
                            (set_id,)).fetchone() == (None,)
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute("INSERT INTO passages VALUES (%s, %s, 1, 0, 10, '[1,0,0,0]')",
                         (notes, uuid.uuid4()))
        conn.execute("INSERT INTO passages VALUES (%s, %s, 1, 0, 10, '[1,0,0,0]')",
                     (notes, set_id))
        conn.execute("INSERT INTO passage_chapters VALUES (%s, %s, 1, 10)", (notes, set_id))
        conn.execute("DELETE FROM passage_sets WHERE id = %s", (set_id,))
        assert conn.execute("SELECT count(*) FROM passage_chapters").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM passages").fetchone()[0] == 0
        conn.execute("INSERT INTO jobs (owner_id, book_id, book_incarnation, kind,"
                     " idempotency_key, priority) VALUES (%s, %s, %s, 'passage_index',"
                     " 'passage-index:1', 5)", (owner, book, incarnation))
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute("INSERT INTO jobs (owner_id, book_id, book_incarnation, kind,"
                         " idempotency_key, priority) VALUES (%s, %s, %s, 'passage_index',"
                         " 'passage-index:2', 5)", (owner, book, incarnation))


def test_the_rollback_script_restores_the_schema_before_0060(database, monkeypatch) -> None:
    _apply_before(database, PASSAGE_INDEX, monkeypatch)
    with psycopg.connect(database) as conn:
        owner, book, incarnation = _seed(conn)
        before = _shape(conn)
        jobs = _rows(conn)
    _apply_before(database, PASSAGE_INDEX + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        notes = conn.execute("SELECT account_id FROM notes_account").fetchone()[0]
        set_id = conn.execute(
            "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model,"
            " dimensions, no_holder_since) VALUES (%s, %s, %s, 'full-source-v1',"
            " 'm:0123456789abcdef', 4, now()) RETURNING id",
            (notes, "a" * 64, "b" * 64)).fetchone()[0]
        conn.execute("INSERT INTO passage_chapters VALUES (%s, %s, 1, 10)", (notes, set_id))
        conn.execute("INSERT INTO passages VALUES (%s, %s, 1, 0, 10, '[1,0,0,0]')",
                     (notes, set_id))
        conn.execute("INSERT INTO jobs (owner_id, book_id, book_incarnation, kind,"
                     " idempotency_key, priority) VALUES (%s, %s, %s, 'passage_index',"
                     " 'passage-index:1', 5)", (owner, book, incarnation))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert _rows(conn) == jobs
    _apply_before(database, PASSAGE_INDEX + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            PASSAGE_INDEX
        assert conn.execute("SELECT count(*) FROM passage_sets").fetchone()[0] == 0
