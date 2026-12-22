"""Series in hosted mode (ADR 0065) on real PostgreSQL: whose they are, and how far they look back.

The break it catches: a reader's series, or their word on who two books share, reached or changed by
another reader (under RLS, and on a superuser connection where only the routes' own predicates stand);
a second volume shown an earlier one past the place read in it; or the shelf work shut behind the plan.
"""
from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path

import psycopg
import pytest

from app.hosted.auth.api import CSRF_HEADER
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.migrations import apply_migrations
from app.hosted.tenant.models import OwnerId
from tests._alice_shaped import alice_shaped_epub
from tests.hosted import test_companion_story_memory_postgres as story
from tests.hosted.test_companion_story_memory_postgres import (
    Shelf,
    _readers_shelf,
    book_keys,
    give_the_plan,
    seed_edition,
    upload,
)
from tests.hosted.test_plans_postgres import gift

pytestmark = pytest.mark.postgres
admin_dsn, database, tenant_dsn = story.admin_dsn, story.database, story.tenant_dsn

ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0065_series.sql"


def _another(blob):
    """The same text as another file: one more member at its end."""
    out = io.BytesIO(blob)
    with zipfile.ZipFile(out, "a") as book:
        book.writestr("OEBPS/another.txt", "another")
    return out.getvalue()


@pytest.mark.parametrize("role", ["tenant", "superuser"])
def test_a_series_is_its_readers_own_and_looks_back_only_as_far_as_they_read(
        role, tenant_dsn, database, tmp_path):
    readers = {"a": uuid.uuid4(), "b": uuid.uuid4()}
    with psycopg.connect(database) as conn:
        for label, owner in readers.items():
            conn.execute("INSERT INTO users (id,display_name) VALUES (%s,%s)", (owner, label))
    give_the_plan(database, *readers.values())
    dsn = tenant_dsn if role == "tenant" else database
    with Shelf(dsn, readers, tmp_path, superuser=role == "superuser") as shelf:
        first, theirs, _ids = _readers_shelf(shelf, database, readers, receipts=(1, 2, 3, 4, 5))
        sequel = upload(shelf.client, shelf.tokens, "a", _another(alice_shaped_epub()))
        people = seed_edition(database, readers["a"], sequel, book_keys(shelf.app, readers["a"], sequel),
                              receipts=(1, 2, 3, 4, 5))
        shelf.read("a", sequel, [3])

        def send(reader, method, path, body=None):
            csrf = shelf.as_reader(reader)
            return shelf.client.request(method, path, json=body, headers={CSRF_HEADER: csrf})

        both = {"name": "Lamps", "books": [{"book_id": first, "number": 1}, {"book_id": sequel, "number": 2}]}
        made = send("a", "POST", "/api/series", both)
        assert made.status_code == 201, made.text
        one = made.json()["series"][0]
        path = f"/api/series/{one['series_id']}"
        assert [book["place"]["state"] for book in one["books"]] == ["reading", "reading"]

        # What A read of the first is shown in the second: chapter 4's person, and not chapter 5's.
        earlier = send("a", "GET", f"/api/books/{sequel}/earlier").json()
        assert [book["book_id"] for book in earlier["books"]] == [first]
        mara = next(person for person in earlier["people"] if person["entity_id"] == people["mara"])
        refresher = send("a", "GET", f"/api/books/{sequel}/refresher").text
        assert "Corvus" in refresher and "Vex" not in refresher
        assert send("a", "GET", f"/api/books/{first}/earlier").json()["books"] == []
        person = f"/api/books/{sequel}/earlier/{people['mara']}"
        assert send("a", "POST", person, {}).json()["books"][0]["book_id"] == first
        shelf.read("a", first, [4], read=False)
        assert "Corvus" not in send("a", "GET", f"/api/books/{sequel}/refresher").text

        # B: every one of A's is missing, as a random id is, and B can neither take nor add a book.
        word = {"book_id": first, "entity_id": mara["earlier"][0]["entity_id"], "same": False}
        assert send("b", "GET", "/api/series").json()["series"] == []
        assert send("b", "POST", "/api/series", both).status_code == 409
        assert send("b", "POST", "/api/series", {"name": "Mine", "books": [
            {"book_id": theirs, "number": 1}, {"book_id": first, "number": 2}]}).status_code == 409
        assert send("b", "PUT", path, {**both, "revision": 1}).status_code == 409
        assert send("b", "DELETE", path).status_code == 404
        for method, at, body in (("GET", f"/api/books/{sequel}/earlier", None),
                                 ("GET", f"/api/books/{sequel}/refresher", None),
                                 ("POST", person, {}), ("PUT", person, word)):
            assert send("b", method, at, body).status_code in (200, 404)
            assert "Mara" not in send("b", method, at, body).text
        assert send("b", "PUT", person, word).status_code == 404
        assert send("b", "POST", "/api/series/not-together", {"book_ids": [first]}).status_code == 204
        assert send("a", "GET", f"/api/books/{sequel}/earlier").json()["people"]

        assert send("a", "PUT", person, word).status_code == 204
        said_no = next(person for person in send("a", "GET", f"/api/books/{sequel}/earlier").json()["people"]
                       if person["entity_id"] == people["mara"])["earlier"][0]
        assert (said_no["how"], said_no["note"], said_no["met"]) == ("apart", None, None)
        changed = {**both, "name": "The Lamps", "revision": one["revision"]}
        assert send("a", "PUT", path, changed).json()["series"][0]["name"] == "The Lamps"
        assert send("a", "PUT", path, changed).status_code == 409

        # What was said of the sequel with the first in mind goes with the first.
        with psycopg.connect(database) as conn:
            conn.execute(
                """INSERT INTO recollections (owner_id,book_id,book_incarnation,kind,text,tied,drew_on,said,said_at)
                   SELECT owner_id,id,incarnation,'feeling',note.text,tied,%s::jsonb,'x',now()
                   FROM books,(VALUES ('of the story',true),('of me',false)) AS note(text,tied)
                   WHERE books.id=%s""",
                (json.dumps({first: [1, []], sequel: [1, []]}), sequel))

        # Without the plan the books still belong together; what is remembered of them is shut.
        gift(database, readers["a"], None)
        assert send("a", "GET", f"/api/books/{sequel}/earlier").status_code == 402
        assert send("a", "GET", "/api/series").status_code == 200
        assert send("a", "DELETE", f"/api/books/{first}").status_code == 204
        assert len(send("a", "GET", "/api/series").json()["series"][0]["books"]) == 1
        # Nor is a reply kept that was still being written then.
        catalog = HostedCompanionCatalog(shelf.app.state.companion_dsn, OwnerId(readers["a"]))
        said = dict(incarnation=catalog.get_book(sequel)["incarnation"], position_epoch=0, atom=0, offset=0,
                    role="assistant", content="As in the first…")
        with pytest.raises(LookupError):
            catalog.add_turn(sequel, drew_on={first: [1, []], sequel: [1, []]}, **said)
        assert catalog.add_turn(sequel, drew_on={sequel: [1, []]}, **said)
        assert send("a", "DELETE", path).status_code == 204
        with psycopg.connect(database) as conn:
            assert conn.execute("SELECT text,said,drew_on FROM recollections").fetchall() == [("of me", "", None)]
            for table in ("series", "series_books", "series_links"):
                assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,), table


def test_the_rollback_takes_0065_away_and_the_migration_can_follow_it_again(database):
    def schema(conn):
        return conn.execute("SELECT table_name,column_name,data_type FROM information_schema.columns "
                            "WHERE table_schema='public' AND (table_name LIKE 'series%' OR column_name='series_hint') "
                            "ORDER BY 1,2").fetchall()

    with psycopg.connect(database) as conn:
        made = schema(conn)
        # Newest first: the migrations after it go before it does.
        conn.execute(ROLLBACK.with_name("rollback_0066_reader_tastes.sql").read_text())
        conn.execute(ROLLBACK.read_text())
        assert made and schema(conn) == []
    apply_migrations(database)
    with psycopg.connect(database) as conn:
        assert schema(conn) == made
