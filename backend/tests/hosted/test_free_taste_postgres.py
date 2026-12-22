"""The free taste (ADR 0066), on real PostgreSQL: a reader who never had a plan may see the cast,
the cards and the story so far in one book, for its first three chapters, and nothing else.

Through the hosted HTTP app on the RLS-enforced tenant role and the worker on its reviewed role.
Stand-in models only; once the worker has built, every one of them fails if it is called.
"""

from __future__ import annotations

import json
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from app.hosted.companion import gate, spend
from app.hosted.jobs import background_held
from app.hosted.migrations import apply_migrations
from app.hosted.tenant.models import OwnerId
from tests.api._epub import epub_ncx
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted import test_story_memory_jobs_postgres as memory_gate
from tests.hosted.test_account_export_postgres import copy_of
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
def desk(database, tenant_dsn, readers, tmp_path, worker_dsn, monkeypatch):
    """``desk(**settings)``: (reader a, their app, build), with the free taste on. The parts in
    ``reject`` become gaps."""
    for part in (3, 4, 5):             # each on its own, so that any may be a gap
        monkeypatch.setitem(memory_gate.EXTRACTIONS, part, {
            "chapter_summary": f"{PEOPLE[part]} moved the lamps.",
            "entities": [_person(PEOPLE[part])], "relationships": [], "events": [], "themes": []})
    with ExitStack() as stack:
        def make(reject=(), **settings):
            client, tokens, app = memory_app_for(
                tenant_dsn, readers, tmp_path, **{**BOTH, "hosted_free_taste": True, **settings})
            stack.enter_context(client)
            extraction = extraction_client()
            Lamps(extraction, monkeypatch, reject=set(reject))

            async def joined(*, owner_id):                 # the fake sign-in repository has no users
                return rows(database, "SELECT created_at FROM users WHERE id=%s",
                            owner_id)[0]["created_at"]

            monkeypatch.setattr(app.state.auth_repository, "account_joined", joined, raising=False)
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
    a, app, build = desk(reject={2})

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

    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM chapter_notes")          # nothing of Part 2 recovered already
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
        # Part 2 is a gap: asking for its recap is paid for, so it is not offered.
        assert [(chapter["revealed_at"], chapter["recovery"])
                for chapter in shown[1].json()["chapters"] if chapter.get("unremembered")] == [
                    (3, "unavailable")]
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
    # Two devices choosing at once, both told there is no choice yet: the first row holds, and the
    # second is refused. No session can move it.
    with monkeypatch.context() as both:
        both.setattr(gate, "taste", lambda *_: nothing)
        assert taste(short, "POST") == (402, gate_of(None))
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

    # The copy of their data names it, and says so once they have removed it.
    for named in ("The Short Lamp Book", "a book you have since removed"):
        app.state.account_export_gate = None
        plan = json.loads(copy_of(a.call("GET", "/api/account/export"))["your plan.json"])
        assert plan["free_look"]["book"] == named
        a.call("DELETE", f"/api/books/{short}")


def test_a_book_of_gaps_never_uses_the_taste_up(desk, database) -> None:
    """The break it catches: a reader given an empty cast for their one book, or a job added for
    them by asking."""
    a, _app, build = desk(reject=PEOPLE)
    book = shelve(a, 5, "The Lamp Book")
    begin(a, book)
    a.mark(book, [2])
    build()
    before = money_and_work(database)
    response = a.call("POST", f"/api/books/{book}/taste")
    assert response.json() == {"status": "unavailable", "book_id": None, "through": None}
    assert tastes(database) == [] and money_and_work(database) == before


def test_past_the_warm_up_only_a_book_with_all_its_chapters_noted_is_offered(
        desk, readers, database, tenant_dsn, monkeypatch) -> None:
    """The break it catches: a reader for whom no more notes are made spending their one book on
    the single chapter that has them; refused a book whose notes are all there; or this rule and
    the claim's disagreeing about whose warm-up is over."""
    a, app, build = desk()
    b = Reader(a.client, a.tokens, "b", readers["b"])
    unavailable = {"status": "unavailable", "book_id": None, "through": None}

    def choose(book):
        return a.call("POST", f"/api/books/{book}/taste").json()

    alone, shared = shelve(a, 5, "The Lamp Book"), shelve(a, 5, "The Shared Lamp Book")
    begin(a, alone)
    a.mark(alone, [2])
    theirs = shelve(b, 5, "The Shared Lamp Book")
    begin(b, theirs)
    b.mark(theirs, [2, 3, 4])
    build()

    joined = rows(database, "SELECT created_at FROM users WHERE id=%s", a.owner)[0]["created_at"]
    with psycopg.connect(database, row_factory=dict_row) as conn:
        for used_up in ({}, {"warmup_new_chapters": 1}, {"warmup_notes_usd": 0},
                        {"warmup_days": 0}):
            with monkeypatch.context() as limits:
                limits.setattr(spend, "_limits", replace(spend.spend_limits(), **used_up))
                assert (gate.warm_up_over(tenant_dsn, OwnerId(a.owner), joined)
                        == background_held(conn, a.owner) == bool(used_up)), used_up

        assert gate.warm_up_over(tenant_dsn, OwnerId(a.owner), None)    # not known: over

    # Story memory off: no more notes for anyone, though the reader's warm-up goes on.
    app.state.settings.hosted_story_memory = False
    assert choose(alone) == unavailable
    app.state.settings.hosted_story_memory = True
    with monkeypatch.context() as sign_in:
        async def refused(**_):
            raise psycopg.errors.InsufficientPrivilege
        sign_in.setattr(app.state.auth_repository, "account_joined", refused)
        assert a.call("GET", f"/api/books/{alone}/taste").status_code == 503

    signed_up(database, a.owner, 31)
    assert choose(alone) == unavailable
    begin(a, shared)
    a.mark(shared, [2])
    assert choose(shared) == unavailable                   # what others have is not told
    a.mark(shared, [3, 4])
    assert tastes(database) == []
    assert choose(shared) == {"status": "open", "book_id": shared, "through": 4}

    # Chosen while notes could still be made, which then stopped: said, and no way to retry.
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM reader_tastes")
    signed_up(database, a.owner, 1)
    assert choose(alone)["status"] == "open"
    signed_up(database, a.owner, 31)
    a.mark(alone, [3, 4])
    build()
    progress = a.call("GET", f"/api/books/{alone}/ingest?details=true").json()
    assert progress["status"] == "unavailable"

    # The warm-up goes on, but this book's own work has failed for good before the last chapter.
    signed_up(database, a.owner, 1)
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM reader_tastes")
        assert conn.execute(
            "UPDATE jobs SET state='failed',"
            """ sanitized_error='{"code":"source_integrity","retryable":false}'"""
            " WHERE book_id=%s AND kind='story_memory' AND state='cancelled'", (alone,)).rowcount
    assert choose(alone) == unavailable and tastes(database) == []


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
