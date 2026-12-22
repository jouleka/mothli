"""The free taste (ADR 0066), on real PostgreSQL: a reader who never had a plan may see the cast,
the cards and the story so far in one book, for its first three chapters, and nothing else.

Through the hosted HTTP app on the RLS-enforced tenant role and the worker on its reviewed role.
Stand-in models only; once the worker has built, every one of them fails if it is called.
"""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

import psycopg
import pytest

from app.hosted.companion import gate
from app.hosted.migrations import apply_migrations
from app.hosted.tenant.models import OwnerId
from tests.api._epub import epub_ncx
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted import test_story_memory_jobs_postgres as memory_gate
from tests.hosted.test_background_by_state_postgres import (
    BOTH,
    drain,
    end,
    pay,
    signed_up,
    worker,
)
from tests.hosted.test_companion_notes_postgres import NotesModels
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    Reader,
    restore_caps,
)
from tests.hosted.test_mothli_gate_postgres import gate_of, requests_for
from tests.hosted.test_story_memory_jobs_postgres import Lamps, memory_app_for, rows
from tests.parity.test_story_memory_parity import _person, extraction_client

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.new_readers
worker_dsn = jobs_gate.worker_dsn

ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0066_reader_tastes.sql"
PEOPLE = {1: "Mara", 2: "Corvus", 3: "Vex", 4: "Nils", 5: "Odile"}


def book_of(parts: int, title: str) -> bytes:
    """A family tree, which the reader's footer does not count, then ``parts`` chapters: Part 3 is
    the book's fourth document."""
    return epub_ncx(
        [("trees.xhtml", "Family Tree", "Family Tree", "The lamp keepers of the quay. " * 20)] + [
            (f"c{n}.xhtml", f"Part {n}", f"Part {n}",
             " ".join(f"{PEOPLE[n]} moved lamp {i} in part {n}." for i in range(1, 61)))
            for n in range(1, parts + 1)], title=title, author="Ada Writer")


def begin(someone: Reader, book: str) -> None:
    """Read the first page of Part 1, which is what asks for the book's story memory."""
    quote = "Mara moved lamp 1 in part 1."
    ends = {"atom": 2, "quote": quote, "cfi": "epubcfi(/6/2)", "position_epoch": 0}
    response = someone.call("PUT", f"/api/books/{book}/read-page", {
        "start": {**ends, "prefix": ""}, "end": {**ends, "prefix": quote}, "skimmed": False})
    assert response.status_code == 200, response.text


@pytest.fixture()
def desk(tenant_dsn, readers, tmp_path, worker_dsn, monkeypatch):
    """``desk(**settings)``: (reader a, their app, build), with the free taste on."""
    for part in (4, 5):
        monkeypatch.setitem(memory_gate.EXTRACTIONS, part, {
            "chapter_summary": f"{PEOPLE[part]} moved the lamps.",
            "entities": [_person(PEOPLE[part])], "relationships": [], "events": [], "themes": []})
    with ExitStack() as stack:
        def make(**settings):
            client, tokens, app = memory_app_for(
                tenant_dsn, readers, tmp_path, **{**BOTH, "hosted_free_taste": True, **settings})
            stack.enter_context(client)
            extraction = extraction_client()
            Lamps(extraction, monkeypatch)
            NotesModels(app.state.platform_client, monkeypatch)
            return (Reader(client, tokens, "a", readers["a"]), app,
                    lambda: drain(worker(app, extraction, worker_dsn)))

        yield make


def shelve(someone: Reader, parts: int, title: str) -> str:
    return read_map_gate.upload(someone.client, someone.tokens, someone.label,
                                book_of(parts, title))


def tastes(database) -> list[tuple]:
    return [(str(row["book_id"]), row["through"])
            for row in rows(database, "SELECT * FROM reader_tastes")]


def money_and_work(database) -> dict:
    return {table: sorted(str(sorted(row.items())) for row in rows(
        database, f"SELECT * FROM {table}"))
        for table in ("cost_ledger", "cost_reservations", "jobs", "job_attempts")}


def test_a_new_reader_sees_three_chapters_of_one_book_and_nothing_is_paid_for(
        desk, readers, database, tenant_dsn, monkeypatch) -> None:
    """The break it catches: the taste reaching a fourth chapter by any route, a second book or
    anything that stays closed; being used up by a book with nothing to show; an ended reader
    given it or a paying one limited by it; or opening it, however often, calling a model,
    holding money or adding a job."""
    a, app, build = desk()

    def taste(book, method="GET"):
        response = a.call(method, f"/api/books/{book}/taste")
        return response.status_code, response.json()

    def standing():
        return a.call("GET", "/api/auth/session").json()["mothli"]

    book, short = shelve(a, 5, "The Lamp Book"), shelve(a, 2, "The Short Lamp Book")
    nothing = {"book_id": None, "through": None}
    assert taste(book, "POST") == (200, {"status": "read", **nothing})
    begin(a, book)
    a.mark(book, [2])
    assert taste(book, "POST") == (200, {"status": "waiting", **nothing})
    a.mark(book, [3, 4, 5])                                # Parts 2, 3 and 4 as well
    build()
    begin(a, short)
    a.mark(short, [2, 3])
    build()
    assert a.call("GET", f"/api/books/{book}/entities").status_code == 402
    assert taste(book) == (200, {"status": "open", **nothing})
    assert standing() == {"state": "new", "why": None, "taste": nothing}
    assert tastes(database) == []                          # looking and asking fixed nothing

    def called(*_args, **_kwargs):
        raise AssertionError("the free taste called a model")

    models = app.state.platform_client
    monkeypatch.setattr(models, "complete", called)
    monkeypatch.setattr(models, "embed", called)
    monkeypatch.setattr(models.jev, "evaluate", called)
    before = money_and_work(database)
    chosen = {"book_id": book, "through": 4}               # Part 3, the fourth document
    assert taste(book, "POST") == (200, {"status": "open", **chosen})
    assert taste(book, "POST") == (200, {"status": "open", **chosen})
    assert standing()["taste"] == chosen and tastes(database) == [(book, 4)]

    people = {row["canonical_name"]: str(row["id"]) for row in rows(
        database, "SELECT id, canonical_name FROM entities")}
    past = {"atom": 5, "quote": "Nils moved lamp 9 in part 4.", "prefix": "", "cfi": "x"}
    for _ in range(3):
        shown = [a.call(method, f"/api/books/{book}/{path}", body) for method, path, body in (
            ("GET", "entities?bookmark=99", None), ("GET", "notes?bookmark=99", None),
            ("GET", "ingest?details=true", None), ("GET", f"character/{people['Vex']}", None),
            ("POST", "reminder", {"position_epoch": 0, "bookmark": 99}),
            ("POST", "reminder", {"position_epoch": 0, **past}))]
        assert [response.status_code for response in shown] == [200] * 6
        assert not [r.text for r in shown if "Nils" in r.text or "part 4" in r.text]
        assert "Vex" in shown[0].text and "Vex moved the lamps" in shown[1].text
        assert (shown[2].json()["ingest_progress"], shown[2].json()["status"]) == (4, "idle")
        assert shown[4].json()["as_of_chapter"] == shown[5].json()["as_of_chapter"] == 4
    assert a.call("GET", f"/api/books/{book}/character/{people['Nils']}").status_code == 404

    opened = {"entities", "notes?bookmark=1", "ingest", "reminder"}
    for method, path, body in requests_for(a, book):
        if path.removeprefix(f"/api/books/{book}/") in opened or (
                "/character/" in path and method == "GET"):
            continue
        response = a.call(method, path, body)
        assert (response.status_code, response.json()) == (402, gate_of(None)), path
    assert taste(short, "POST") == (402, gate_of(None))
    assert a.call("GET", f"/api/books/{short}/entities").status_code == 402
    # Two devices choosing at once: the first row holds. No session can move it.
    assert gate.start_taste(tenant_dsn, OwnerId(a.owner), short, 3) == chosen
    with psycopg.connect(tenant_dsn) as conn, pytest.raises(
            psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE reader_tastes SET through=9")
    assert money_and_work(database) == before

    # Another reader: this book is unknown to them, and their own free taste is not used.
    b = Reader(a.client, a.tokens, "b", readers["b"])
    assert b.call("POST", f"/api/books/{book}/taste").status_code == 404
    assert b.call("GET", "/api/auth/session").json()["mothli"]["taste"] == nothing

    # Turned off, today's answers, whatever was chosen.
    app.state.settings.hosted_free_taste = False
    assert standing() == {"state": "new", "why": None}
    assert a.call("GET", f"/api/books/{book}/entities").status_code == 402
    assert taste(book)[0] == 404
    app.state.settings.hosted_free_taste = True

    pay(database, a.owner, "gift")
    assert standing() == {"state": "paying", "why": None}
    assert "Nils" in a.call("GET", f"/api/books/{book}/entities").text
    end(database, a.owner, "gift")
    assert standing() == {"state": "ended", "why": "plan"}
    assert taste(book) == (402, gate_of("plan"))
    assert a.call("GET", f"/api/books/{book}/entities").status_code == 402

    # A book of fewer than three chapters: all of it.
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM reader_tastes")
        conn.execute("DELETE FROM reader_plans WHERE owner_id=%s", (a.owner,))
    assert taste(short, "POST") == (200, {"status": "open", "book_id": short, "through": 3})


def test_a_book_with_no_notes_and_none_coming_never_uses_the_taste_up(desk, database) -> None:
    """The break it catches: a reader past the warm-up given an empty cast for their one book,
    told to wait for notes that are never made, or a job added for them by asking."""
    a, _app, build = desk()
    book = shelve(a, 5, "The Lamp Book")
    begin(a, book)
    a.mark(book, [2])
    signed_up(database, a.owner, 31)
    build()
    before = money_and_work(database)
    response = a.call("POST", f"/api/books/{book}/taste")
    assert response.json() == {"status": "unavailable", "book_id": None, "through": None}
    assert tastes(database) == [] and money_and_work(database) == before


def test_the_book_is_not_chosen_before_the_reader_has_consented(desk, database) -> None:
    """The break it catches: a reader who has not answered about AI consent having their one
    book fixed by a press that shows them nothing."""
    a, _app, build = desk(ai_consent_required_on_web=True)

    def agree():
        assert a.call("PUT", "/api/consent/ai",
                      {"version": 1, "decision": "granted"}).status_code == 200

    agree()
    book = shelve(a, 5, "The Lamp Book")
    begin(a, book)
    a.mark(book, [2])
    build()
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM ai_consents")            # as if never asked
    refused = a.call("POST", f"/api/books/{book}/taste")
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "ai_consent_required")
    assert tastes(database) == []
    agree()
    assert a.call("POST", f"/api/books/{book}/taste").json()["status"] == "open"
    assert tastes(database) == [(book, 4)]


def test_the_migration_can_be_undone_and_applied_again(database) -> None:
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text())
        assert conn.execute("SELECT to_regclass('reader_tastes')").fetchone()[0] is None
    apply_migrations(database)
    assert tastes(database) == []
