"""Migration 0055 (ADR 0059, reading history from other apps) on real PostgreSQL: what it does to a
database that already has readers, and its rollback.

The break it catches: the migration writing a row for any existing reader, a table losing forced
row-level security, a row one reader's session can read or write for another, a status, source or
fingerprint outside the allowed ones, a mark that outlives its entry, or a rollback that leaves
anything behind or cannot be followed by the migration again.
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

READING_HISTORY = 55
MARKS_STATISTICS = 56
TABLES = ("history_entries", "history_marks")
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0055_reading_history.sql"
ROLLBACK_0056 = Path(__file__).parents[2] / "scripts" / "rollback_0056_history_statistics_marks.sql"
ENTRY = ("INSERT INTO history_entries (owner_id, title_key, author_key, title, search_text, sources)"
         " VALUES (%s, %s, 'austen', 'Emma', 'emma jane austen', ARRAY['goodreads'])"
         " RETURNING entry_id")
MARK = ("INSERT INTO history_marks (owner_id, entry_id, fingerprint, text, source)"
        " VALUES (%s, %s, %s, %s, %s)")


def _reader(conn) -> uuid.UUID:
    owner = uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
    return owner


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
        "functions": conn.execute(
            "SELECT p.oid::regprocedure::text FROM pg_proc AS p JOIN pg_namespace AS n"
            " ON n.oid = p.pronamespace WHERE n.nspname = 'public' ORDER BY 1").fetchall(),
    }


def test_0055_adds_two_empty_owner_tables_under_forced_row_security(
        database: str, monkeypatch) -> None:
    _apply_before(database, READING_HISTORY, monkeypatch)
    with psycopg.connect(database) as conn:
        _reader(conn)
        users = conn.execute("SELECT count(*) FROM users").fetchone()[0]
    assert discover_migrations()[READING_HISTORY - 1].name == "reading_history"
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == users
        for table in TABLES:
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
            assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                                "WHERE oid = %s::regclass", (table,)).fetchone() == (True, True)
            assert conn.execute("SELECT policyname FROM pg_policies WHERE tablename = %s",
                                (table,)).fetchall() == [(f"{table}_owner_isolation",)]
        # Nothing ties an entry to a shelf book by a column the book's removal would erase.
        assert conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_name"
                            " = ANY(%s) AND column_name = 'book_id'", (list(TABLES),)
                            ).fetchone()[0] == 0


def test_only_plain_reading_records_fit_and_marks_go_with_their_entry(database: str) -> None:
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        owner = _reader(conn)
        entry = conn.execute(ENTRY, (owner, "emma")).fetchone()[0]
        conn.execute(MARK, (owner, entry, "0" * 32, "x" * 40, "kindle"))
        assert conn.execute("SELECT glimpse FROM history_marks").fetchone() == (True,)
        refused = [
            ("UPDATE history_entries SET status = 'loved'", psycopg.errors.CheckViolation),
            ("UPDATE history_entries SET rating = 0", psycopg.errors.CheckViolation),
            ("UPDATE history_entries SET isbn = 'abc'", psycopg.errors.CheckViolation),
            ("UPDATE history_entries SET sources = ARRAY['pirate']", psycopg.errors.CheckViolation),
            ("UPDATE history_entries SET sources = ARRAY[]::text[]", psycopg.errors.CheckViolation),
            ("UPDATE history_entries SET review = ''", psycopg.errors.CheckViolation),
            ("UPDATE history_marks SET fingerprint = 'XYZ'", psycopg.errors.CheckViolation),
            ("UPDATE history_marks SET text = '', note = NULL", psycopg.errors.CheckViolation),
            ("UPDATE history_marks SET made_at = 'yesterday'", psycopg.errors.CheckViolation),
            ("UPDATE history_marks SET source = 'web'", psycopg.errors.CheckViolation),
        ]
        for statement, error in refused:
            with pytest.raises(error), conn.transaction():
                conn.execute(statement)
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(ENTRY, (owner, "emma"))
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(MARK, (owner, entry, "0" * 32, "y" * 40, "readwise"))
        # A mark names an entry of its own reader only.
        other = _reader(conn)
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute(MARK, (other, entry, "1" * 32, "z", "kindle"))
        conn.execute("DELETE FROM history_entries WHERE owner_id = %s", (owner,))
        assert conn.execute("SELECT count(*) FROM history_marks").fetchone()[0] == 0


def test_the_statistics_refresh_runs_as_its_owner_and_only_when_the_numbers_miss_the_reader(
        database: str) -> None:
    """Performance NEW-1: an import refreshes the planner's numbers for history_entries through
    a security definer that PUBLIC cannot call, with a pinned search path and a short lock wait,
    and that analyzes only when the numbers hold fewer rows than the calling reader has."""
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        assert conn.execute(
            "SELECT prosecdef, proconfig, pg_get_function_identity_arguments(oid),"
            " pg_get_function_result(oid), has_function_privilege('public', oid, 'EXECUTE')"
            " FROM pg_proc WHERE oid = 'history_statistics_refresh()'::regprocedure").fetchone() == (
            True, ["search_path=pg_catalog, public, pg_temp", "lock_timeout=2s"], "", "boolean",
            False)
        # No role but its owner holds it: the tenant role's EXECUTE comes from its grant list
        # (app.hosted.tenant.grants), and the worker's list does not name it.
        assert conn.execute(
            "SELECT count(*) FROM pg_proc, aclexplode(proacl) AS held WHERE pg_proc.oid ="
            " 'history_statistics_refresh()'::regprocedure AND held.grantee <> proowner"
            ).fetchone() == (0,)
        # Its marks' key starts with the columns the cascade from an entry deletes by.
        assert conn.execute("SELECT pg_get_indexdef('history_marks_pkey'::regclass)").fetchone()[
            0].endswith("(owner_id, entry_id, mark_id)")
        owner = _reader(conn)
        conn.execute("ANALYZE history_entries")
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        for title in ("emma", "persuasion", "sanditon"):
            conn.execute(ENTRY, (owner, title))
        refresh = "SELECT history_statistics_refresh()"
        assert conn.execute(refresh).fetchone() == (True,)
        assert conn.execute("SELECT reltuples FROM pg_class WHERE oid = 'history_entries'::regclass"
                            ).fetchone() == (3,)
        assert conn.execute(refresh).fetchone() == (False,)


def _refresh_source(conn) -> str:
    return conn.execute("SELECT prosrc FROM pg_proc WHERE oid ="
                        " 'history_statistics_refresh()'::regprocedure").fetchone()[0]


def _reltuples(conn, table: str) -> float:
    return conn.execute("SELECT reltuples FROM pg_class WHERE oid = %s::regclass",
                        (table,)).fetchone()[0]


def test_0056_refreshes_the_marks_numbers_too_and_its_rollback_restores_0055s_refresh(
        database: str, monkeypatch) -> None:
    """Performance R2-N1: right after a first import history_marks had no numbers, so a page's
    cursor read the title's marks instead of probing the fingerprint index. 0056's refresh
    analyzes history_marks too when its numbers miss the calling reader's marks, as it does
    history_entries, and keeps the function's owner, settings and grants."""
    _apply_before(database, MARKS_STATISTICS, monkeypatch)
    with psycopg.connect(database) as conn:
        source_0055 = _refresh_source(conn)
    _apply_before(database, MARKS_STATISTICS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert _refresh_source(conn) != source_0055
        assert conn.execute(
            "SELECT prosecdef, proconfig, has_function_privilege('public', oid, 'EXECUTE')"
            " FROM pg_proc WHERE oid = 'history_statistics_refresh()'::regprocedure").fetchone() == (
            True, ["search_path=pg_catalog, public, pg_temp", "lock_timeout=2s"], False)
        owner = _reader(conn)
        conn.execute("ANALYZE history_entries")
        conn.execute("ANALYZE history_marks")
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        entry = conn.execute(ENTRY, (owner, "emma")).fetchone()[0]
        refresh = "SELECT history_statistics_refresh()"
        assert conn.execute(refresh).fetchone() == (True,)        # the entry
        assert conn.execute(refresh).fetchone() == (False,)
        for number in range(40):
            conn.execute(MARK, (owner, entry, f"{number:032x}", f"words {number}", "kindle"))
        assert conn.execute(refresh).fetchone() == (True,)        # the marks
        assert (_reltuples(conn, "history_entries"), _reltuples(conn, "history_marks")) == (1, 40)
        assert conn.execute(refresh).fetchone() == (False,)
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK_0056.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _refresh_source(conn) == source_0055
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            READING_HISTORY
    _apply_before(database, MARKS_STATISTICS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            MARKS_STATISTICS


def test_the_rollback_script_restores_the_schema_before_0055(database: str, monkeypatch) -> None:
    _apply_before(database, READING_HISTORY, monkeypatch)
    with psycopg.connect(database) as conn:
        owner = _reader(conn)
        before = _shape(conn)
    _apply_before(database, MARKS_STATISTICS, monkeypatch)
    with psycopg.connect(database) as conn:
        entry = conn.execute(ENTRY, (owner, "emma")).fetchone()[0]
        conn.execute(MARK, (owner, entry, "0" * 32, "words", "kindle"))
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        assert conn.execute("SELECT count(*) FROM users WHERE id = %s", (owner,)).fetchone()[0] == 1
    _apply_before(database, MARKS_STATISTICS, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            READING_HISTORY
        assert conn.execute("SELECT count(*) FROM history_entries").fetchone()[0] == 0


def test_a_new_reader_starts_with_no_history(database: str) -> None:
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        owner = uuid.uuid4()
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up Reader')", (owner,))
        for table in TABLES:
            assert conn.execute(f"SELECT count(*) FROM {table} WHERE owner_id = %s",
                                (owner,)).fetchone()[0] == 0
