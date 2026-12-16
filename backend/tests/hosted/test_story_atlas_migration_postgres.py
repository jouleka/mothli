"""Migration 0062 (ADR 0063: the door hands each event's participants) on real PostgreSQL, and its
rollback.

The break it catches: the door's replacement changing anything but the one line that adds the
participants (the place, every other predicate and the key rewrite stay byte for byte), or its
owner, privileges, security, settings, arguments or result; a second way into story memory; or a
rollback that does not put the door back as 0033 left it, or cannot be followed by the migration
again. What the door hands, to each reader's place, is tested through the routes
(``test_companion_story_memory_postgres.py``).
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from app.hosted.migrations import discover_migrations
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_migrations import _DEFINERS, _LATER_DEFINERS, _definers
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

PARTICIPANTS = 62
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0062_door_hands_event_participants.sql"
DOOR = "story_memory_door(uuid)"
ADDED = ("                'live', event.retracted_at IS NULL)", """                'live', event.retracted_at IS NULL,
                'participants', COALESCE((
                  SELECT json_agg(json_build_object('id', taking.entity_id,
                                                    'revealed_at', taking.revealed_at)
                                  ORDER BY taking.recorded_at, taking.entity_id)
                  FROM public.event_participants AS taking
                  JOIN public.entities AS person
                    ON (person.owner_id, person.book_id, person.book_incarnation, person.id)
                     = (taking.owner_id, taking.book_id, taking.book_incarnation,
                        taking.entity_id)
                  WHERE (taking.owner_id, taking.book_id, taking.book_incarnation,
                         taking.event_id)
                      = (event.owner_id, event.book_id, event.book_incarnation, event.id)
                    AND taking.revealed_at <= place.through AND taking.retracted_at IS NULL
                    AND person.revealed_at <= place.through
                    AND person.retracted_at IS NULL), '[]'::json))""")


def _door(conn) -> tuple:
    return conn.execute(
        "SELECT proowner::regrole::text, proacl::text, prosecdef, provolatile, proconfig, "
        "pg_get_function_identity_arguments(oid), pg_get_function_result(oid), prosrc "
        "FROM pg_proc WHERE oid = %s::regprocedure", (DOOR,)).fetchone()


def _history(conn) -> list:
    return conn.execute("SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall()


def test_0062_adds_only_the_participants_to_the_door_and_the_rollback_takes_them_away(
        database, monkeypatch) -> None:
    _apply_before(database, PARTICIPANTS, monkeypatch)
    with psycopg.connect(database) as conn:
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname='lit38_door_reader'").fetchone() \
                is None:
            conn.execute("CREATE ROLE lit38_door_reader NOLOGIN")
        conn.execute(f"GRANT EXECUTE ON FUNCTION {DOOR} TO lit38_door_reader")
        before, history = _door(conn), _history(conn)
    assert discover_migrations()[PARTICIPANTS - 1].name == "door_hands_event_participants"
    _apply_before(database, PARTICIPANTS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        after = _door(conn)
        assert after[:-1] == before[:-1]
        assert before[-1].count(ADDED[0]) == 1
        assert after[-1] == before[-1].replace(*ADDED)
        assert _definers(conn) == _DEFINERS | _LATER_DEFINERS
        assert _history(conn) == [*history, (PARTICIPANTS, "door_hands_event_participants")]
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert (_door(conn), _history(conn)) == (before, history)
        assert _definers(conn) == _DEFINERS | _LATER_DEFINERS
    _apply_before(database, PARTICIPANTS + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert _door(conn) == after
