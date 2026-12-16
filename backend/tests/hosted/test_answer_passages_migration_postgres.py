"""0064 adds nullable assistant anchors to the existing owner-isolated turn."""
import uuid

import psycopg
import pytest

from tests.hosted import test_native_sessions_migration_postgres as migration

pytestmark = pytest.mark.postgres
admin_dsn = migration.admin_dsn
database = migration.database


def test_existing_turns_stay_readable_and_old_writers_can_still_write(database, monkeypatch):
    migration._apply_before(database, 64, monkeypatch)
    owner = uuid.uuid4()
    insert = "INSERT INTO conversation_turns(owner_id,role,content) VALUES (%s,'assistant','Hello')"
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO users(id,display_name) VALUES(%s,'Reader')", (owner,))
        conn.execute(insert, (owner,))
    migration._apply_before(database, 65, monkeypatch)
    migration._apply_before(database, 65, monkeypatch)
    with psycopg.connect(database) as conn:
        conn.execute(insert, (owner,))
        assert conn.execute("SELECT content,passage_refs FROM conversation_turns").fetchall() == [
            ("Hello", None), ("Hello", None)]
        assert conn.execute("SELECT relrowsecurity,relforcerowsecurity FROM pg_class "
                            "WHERE oid='conversation_turns'::regclass").fetchone() == (True, True)
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute("INSERT INTO conversation_turns(owner_id,role,content,passage_refs) "
                             "VALUES (%s,'user','Hello','[{}]')", (owner,))
