"""Reading history from other apps in hosted mode (ADR 0059), against real PostgreSQL, through the
hosted HTTP app on the RLS-enforced tenant role.

Written from the record (parts 4-9 and 12, the lead's review) and the fixtures, not from the
routes: the limits (the byte cap by Content-Length and chunked, compressed uploads, rows,
columns, the deadline on a patched clock, one import per reader, thirty an hour, two in the
process, the per-reader caps); no temporary file left behind; two readers; importing again; the
flag; the copy, the purge, keeping a pending account, removing a shelf book; the audit trail.

Where the record leaves a detail open the test follows its intent and says so ("Assumption: …").
"""

from __future__ import annotations

import csv
import gzip
import importlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import anyio
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.classics import author_key, fold, title_key
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.hosted.auth.models import Principal
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.storage import EPUB_MEDIA_TYPE
from app.hosted.tenant.models import OwnerId
from app.main import create_app
from tests.hosted import test_account_deletion_postgres as deletion_gate
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted.test_account_export_postgres import copy_of
from tests.hosted.test_tenant_postgres import SessionRepository, UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
world = deletion_gate.world          # the real sign-in, purge role and "keep my account"

FIXTURES = Path(__file__).parents[1] / "fixtures" / "history"
MIB = 1024 * 1024
CAP = 8 * MIB                         # HOSTED_MAX_UPLOAD_BYTES (part 4)
UPLOAD = "/api/history/upload"
PENDING = "account_pending_deletion"
WHEN = datetime(2026, 7, 16, 12, tzinfo=UTC)

# Part 6's lines, exactly; the web and the apps show ``message``.
MESSAGES = {
    "file_too_large": "This file is larger than Mothli can read at once (8 MB), so nothing was "
                      "brought in.",
    "encoded_upload": "This upload was compressed on the way, which Mothli doesn’t accept. Please "
                      "try again.",
    "bad_upload": "Bring one file at a time.",
    "empty_file": "This file is empty, so there was nothing to bring in.",
    "nothing_found": "There is nothing in this file to bring in.",
    "archive": "This is a compressed file (a zip or similar). Open it on your device, then "
               "bring the file inside it.",
    "database": "Kobo and Apple Books databases can’t be brought in here. Readwise can bring your "
                "Apple Books highlights: export them from Readwise as CSV and bring that file.",
    "not_text": "This doesn’t look like an export from a reading app.",
    "unknown_format": "Mothli couldn’t tell which app this file came from. A spreadsheet works if "
                      "it has a column for the title and one for the author.",
    "damaged": "This file looks damaged or cut short. Export it again, then bring the new file.",
    "too_many_columns": "This file has more columns than any reading app writes, so Mothli didn’t "
                        "read it.",
    "too_many_rows": "This file has more entries than Mothli can bring in at once.",
    "too_slow": "This file took too long to read, so nothing was brought in.",
    "unreadable": "Mothli couldn’t read this file.",
    "already_importing": "Mothli is still reading the last file you brought. Give it a moment, "
                         "then try again.",
    "too_many_imports": "You’ve brought in a lot of files in the last hour. Please try again a "
                        "little later.",
    "history_busy": "Mothli is busy reading other files just now, so nothing was brought in. "
                    "Please try again in a minute.",
    "not_saved": "Mothli couldn’t save your history just now, so nothing was brought in. Please "
                 "try again in a moment.",
}
LIST_KEYS = {"books", "highlights", "with_highlights", "free", "by_status", "matches", "entries"}
ENTRY_KEYS = {"id", "title", "author", "status", "rating", "finished_on", "added_on", "classic_id",
              "isbn", "sources", "highlights", "has_review", "book_id"}
MARK_KEYS = {"id", "text", "note", "location", "made_at", "source"}
COUNT_KEYS = {"source", "found", "books_added", "books_updated", "highlights_added", "skipped"}
EXPORT_BOOK_KEYS = {"title", "author", "isbn", "status", "rating", "added", "finished", "review",
                    "came_from", "highlights"}
EXPORT_MARK_KEYS = {"text", "note", "where", "made", "came_from"}
UNKNOWN_TITLE = (404, {"detail": "unknown title"})
UNKNOWN_BOOK = (404, {"detail": "unknown book"})

GR_HEADER = ["Book Id", "Title", "Author", "Author l-f", "Additional Authors", "ISBN", "ISBN13",
             "My Rating", "Average Rating", "Publisher", "Binding", "Number of Pages",
             "Year Published", "Original Publication Year", "Date Read", "Date Added",
             "Bookshelves", "Bookshelves with positions", "Exclusive Shelf", "My Review",
             "Spoiler", "Private Notes", "Read Count", "Owned Copies"]
RW_HEADER = ["Highlight", "Book Title", "Book Author", "Amazon Book ID", "Note", "Color", "Tags",
             "Location Type", "Location", "Highlighted at", "Document tags"]


# ---- files ---------------------------------------------------------------------------------------------

def fixture(kind: str, name: str) -> bytes:
    return (FIXTURES / kind / name).read_bytes()


def _csv(header, rows) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def table(*rows, header=("Title", "Author", "Status")) -> bytes:
    """A plain spreadsheet (the generic table, source ``other``)."""
    return _csv(header, rows)


def goodreads(*books: dict) -> bytes:
    """A Goodreads export; each book a dict of title, author and any of rating, shelf, review,
    isbn13, read (yyyy/mm/dd), added (yyyy/mm/dd)."""
    rows = []
    for n, book in enumerate(books):
        isbn = book.get("isbn13", "")
        rows.append([str(1000 + n), book["title"], book["author"], "", "", '=""',
                     f'="{isbn}"', str(book.get("rating", 0)), "4.00", "", "", "", "", "",
                     book.get("read", ""), book.get("added", "2024/01/01"), "", "",
                     book.get("shelf", "read"), book.get("review", ""), "", "", "1", "0"])
    return _csv(GR_HEADER, rows)


def readwise(*marks: dict) -> bytes:
    """A Readwise CSV; each mark a dict of text, title, author and any of note, location."""
    return _csv(RW_HEADER, [[m["text"], m["title"], m["author"], "", m.get("note", ""), "yellow",
                             "", "location", str(m.get("location", 1)),
                             "2024-03-04 07:30:00+00:00", ""] for m in marks])


def many(count: int, prefix: str = "Book") -> bytes:
    return ("Title,Author\n" + "".join(f"{prefix} {n},Author {n}\n" for n in range(count))).encode()


def multipart(blob: bytes, boundary: str = "historyboundary") -> tuple[bytes, str]:
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"x.csv\"\r\n"
            "Content-Type: text/csv\r\n\r\n").encode()
    return head + blob + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


# ---- readers, sessions and the app -------------------------------------------------------------------

@pytest.fixture()
def readers(database: str) -> dict:
    """Three readers (the third for the process-wide cap), each with the plan."""
    owners = {label: uuid.uuid4() for label in "abc"}
    with psycopg.connect(database) as conn:
        conn.cursor().executemany("INSERT INTO users (id,display_name) VALUES (%s,%s)",
                                  [(owner, f"Reader {label.upper()}") for label, owner in owners.items()])
    read_map_gate.give_the_plan(database, *owners.values())
    return owners


class Site:
    """One hosted app and its readers' sessions. Requests carry the session in a header, so two
    readers may ask at once from two threads (as ``test_free_library_postgres.as_reader``)."""

    def __init__(self, client: TestClient, tokens: dict, app, owners: dict) -> None:
        self.client, self.tokens, self.app, self.owners = client, tokens, app, owners

    def headers(self, label: str | None, *, csrf: bool = True) -> dict:
        if label is None:
            return {}
        session, token = self.tokens[label]
        return {"cookie": f"{SESSION_COOKIE}={session}; {CSRF_COOKIE}={token}",
                **({CSRF_HEADER: token} if csrf else {})}

    def call(self, label: str | None, method: str, path: str, *, csrf: bool = True, headers=None,
             **options):
        self.client.cookies.clear()
        return self.client.request(method, path, headers={**self.headers(label, csrf=csrf),
                                                          **(headers or {})}, **options)

    def upload(self, label: str, blob: bytes, *, name: str = "export.csv",
               content_type: str = "text/csv", **options):
        return self.call(label, "POST", UPLOAD, files={"file": (name, blob, content_type)}, **options)

    def imported(self, label: str, blob: bytes, **options) -> dict:
        response = self.upload(label, blob, **options)
        assert response.status_code == 200, response.text
        counts = response.json()
        assert set(counts) == COUNT_KEYS, counts
        return counts

    def listed(self, label: str, **params) -> dict:
        response = self.call(label, "GET", "/api/history", params={"limit": 100, **params})
        assert response.status_code == 200, response.text
        return response.json()

    def shelf_book(self, label: str) -> str:
        response = self.call(label, "POST", "/api/books",
                             files={"file": ("own.epub", read_map_gate.lamp_book(), EPUB_MEDIA_TYPE)})
        assert response.status_code == 201, response.text
        return response.json()["id"]


def sessions_for(owners: dict, *, pending=(), probation=()) -> tuple[dict, SessionRepository]:
    tokens, sessions = {}, {}
    for label, owner in owners.items():
        session_token, csrf_token = new_token(), new_token()
        tokens[label] = (session_token, csrf_token)
        sessions[digest_token(session_token)] = Principal(
            owner_id=owner, session_id=uuid.uuid4(), display_name=f"Reader {label.upper()}",
            email=None, csrf_digest=digest_token(csrf_token),
            expires_at=datetime(2026, 7, 17, tzinfo=UTC),
            erase_after=datetime(2026, 8, 17, tzinfo=UTC) if label in pending else None,
            probation=label in probation)
    return tokens, SessionRepository(sessions)


@contextmanager
def history_app(tenant: str, owners: dict, objects: Path, *, on: bool = True, pending=(),
                probation=(), **settings):
    tokens, sessions = sessions_for(owners, pending=pending, probation=probation)
    app = create_app(
        read_map_gate.hosted_settings(tenant, objects, hosted_history_import=on, **settings),
        auth_repository=sessions, oidc_client=UnusedOIDCClient(), auth_clock=lambda: WHEN)
    with TestClient(app, base_url="https://reader.example") as client:
        yield Site(client, tokens, app, owners)


@pytest.fixture()
def site(tenant_dsn: str, readers: dict, tmp_path):
    """The hosted app with ``HOSTED_HISTORY_IMPORT`` on."""
    with history_app(tenant_dsn, readers, tmp_path / "objects") as made:
        yield made


@pytest.fixture()
def hf():
    return importlib.import_module("app.history_files")


@pytest.fixture()
def hosted_history():
    return importlib.import_module("app.hosted.companion.history").HostedHistory


# ---- the database, read past row-level security ------------------------------------------------------

def rows(dsn: str, query: str, *params) -> list[dict]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


def entries_of(dsn: str, owner: uuid.UUID) -> list[dict]:
    return rows(dsn, "SELECT * FROM history_entries WHERE owner_id=%s ORDER BY entry_id", owner)


def marks_of(dsn: str, owner: uuid.UUID) -> list[dict]:
    return rows(dsn, "SELECT * FROM history_marks WHERE owner_id=%s ORDER BY mark_id", owner)


def held(dsn: str, owner: uuid.UUID) -> tuple:
    return entries_of(dsn, owner), marks_of(dsn, owner)


def history_audit(dsn: str, owner: uuid.UUID) -> list[dict]:
    return rows(dsn, "SELECT action,target_kind,target_id,result,metadata,to_jsonb(a)::text AS whole "
                     "FROM audit_events AS a WHERE owner_id=%s AND action LIKE 'history.%%' "
                     "ORDER BY occurred_at, action", owner)


def seed_entries(dsn: str, owner: uuid.UUID, count: int, *, prefix: str = "Seeded book",
                 author: str = "Seeded Author") -> None:
    """``count`` entries as the database owner, keyed as part 5 keys them."""
    with psycopg.connect(dsn) as conn, conn.cursor() as cursor:
        with cursor.copy("COPY history_entries (owner_id,title_key,author_key,title,author,"
                         "search_text,sources) FROM STDIN") as copy:
            copy.set_types(["uuid", "text", "text", "text", "text", "text", "text[]"])
            for n in range(count):
                title = f"{prefix} {n}"
                copy.write_row((owner, title_key(title)[:200], author_key(author)[:100], title,
                                author, fold(f"{title} {author}")[:2000], ["other"]))


def refusal(response) -> tuple[int, str]:
    """(status, code), after checking the message is part 6's line and nothing else."""
    detail = response.json()["detail"]
    assert isinstance(detail, dict), response.text
    code = detail["code"]
    assert detail["message"] == MESSAGES[code], (code, detail["message"])
    assert set(detail) <= {"code", "message", "limit"}, detail
    return response.status_code, code


# ---- an upload, the list, a title, the glimpse ---------------------------------------------------------

def test_an_upload_answers_its_counts_and_echoes_nothing_of_the_file(site, readers, database):
    """The break it catches: an answer that carries the file's name, its type or its words; counts
    that are not part 6's; the list, a title or the glimpse in another shape than part 6's, with
    integer ids, or with a mark id that is a database sequence."""
    counts = site.imported("a", fixture("valid", "goodreads.csv"),
                           name="SECRET-NAME-CANARY.csv", content_type="text/x-type-canary")
    assert counts == {"source": "goodreads", "found": {"books": 10, "highlights": 0},
                      "books_added": 10, "books_updated": 0, "highlights_added": 0, "skipped": 0}
    marks = site.imported("a", fixture("valid", "readwise.csv"))
    assert (marks["source"], marks["found"]["highlights"], marks["highlights_added"]) == (
        "readwise", 5, 5)
    refused = site.upload("a", b"Dear diary, SECRET-WORDS-CANARY.\n", name="SECRET-NAME-CANARY.txt")
    assert refusal(refused) == (422, "unknown_format")
    for response in (refused,):
        for canary in ("SECRET-NAME-CANARY", "text/x-type-canary", "SECRET-WORDS-CANARY"):
            assert canary not in response.text

    page = site.listed("a")
    assert set(page) == LIST_KEYS
    assert (page["books"], page["highlights"], page["with_highlights"], page["matches"]) == (
        12, 5, 5, 12)
    assert page["by_status"] == {"read": 6, "reading": 1, "want": 2, "abandoned": 1}
    for entry in page["entries"]:
        assert set(entry) == ENTRY_KEYS, entry
        assert isinstance(entry["id"], str) and uuid.UUID(entry["id"])
    stored = {str(row["public_id"]) for row in entries_of(database, readers["a"])}
    assert {entry["id"] for entry in page["entries"]} == stored
    found = site.listed("a", q="austen pride")
    assert found["matches"] == 1 and found["entries"][0]["title"] == "Pride and Prejudice"
    assert site.listed("a", status="abandoned")["entries"][0]["title"] == "Middlemarch"
    assert {e["title"] for e in site.listed("a", only="highlights")["entries"]} == {
        "Walden", "Pride and Prejudice", "Moby-Dick", "Middlemarch", "The Odyssey"}

    pride = next(e for e in page["entries"] if e["title"] == "Pride and Prejudice")
    assert pride["sources"] == ["goodreads", "readwise"] and pride["has_review"] is True
    detail = site.call("a", "GET", f"/api/history/{pride['id']}").json()
    assert set(detail) == ENTRY_KEYS | {"review", "marks"}
    assert detail["review"] == 'Still the best.\n\nTruly, "the" best.'
    assert [mark["id"] for mark in detail["marks"]] == ["0"]
    assert set(detail["marks"][0]) == MARK_KEYS and detail["marks"][0]["source"] == "readwise"

    glimpse = site.call("a", "GET", "/api/history/glimpse").json()
    assert set(glimpse) == {"mark"} and set(glimpse["mark"]) == {"text", "entry_id", "title", "author"}
    assert glimpse["mark"]["entry_id"] in stored and 40 <= len(glimpse["mark"]["text"]) <= 360


# ---- limits ------------------------------------------------------------------------------------------

def test_one_byte_over_the_cap_is_413_before_parsing_by_length_and_chunked(site, hf, monkeypatch,
                                                                           readers, database):
    """The break it catches: an upload over 8 MiB read in whole or parsed (by its declared length,
    by a chunked body with no length, or far over the cap), or refused with a limit that echoes
    the request."""
    parsed = []

    def must_not_parse(*_args, **_kwargs):
        parsed.append(1)
        raise RuntimeError("an upload over the cap was parsed")

    patch_parser(monkeypatch, hf, must_not_parse)
    over = b"Title,Author\n" + b"x" * (CAP + 1 - 13)
    assert len(over) == CAP + 1
    by_length = site.upload("a", over)
    body, kind = multipart(over)
    chunked = site.call("a", "POST", UPLOAD, headers={"content-type": kind},
                        content=(body[i:i + MIB] for i in range(0, len(body), MIB)))
    far = site.upload("a", over + b"y" * MIB)
    for response in (by_length, chunked, far):
        assert refusal(response) == (413, "file_too_large"), response.text
        assert response.json()["detail"]["limit"] == hf.HOSTED_MAX_UPLOAD_BYTES == CAP
    assert parsed == [] and entries_of(database, readers["a"]) == []
    # Exactly at the cap is read.
    monkeypatch.undo()
    at_cap = many(1) + b" " * (CAP - len(many(1)))
    assert len(at_cap) == CAP
    assert site.imported("a", at_cap)["books_added"] == 1


def test_a_compressed_upload_is_415_before_its_body_is_read(site, readers, database):
    """The break it catches: a gzip bomb inflated by the server because the request said
    ``Content-Encoding: gzip`` (part 3.1)."""
    bomb = fixture("hostile", "gzip-bomb.csv")
    body, kind = multipart(gzip.decompress(bomb)[:1000])
    for encoding in ("gzip", "deflate", "br", "GZIP"):
        response = site.call("a", "POST", UPLOAD, content=bomb,
                             headers={"content-type": kind, "content-encoding": encoding})
        assert refusal(response) == (415, "encoded_upload"), encoding
    assert site.call("a", "POST", UPLOAD, content=body, headers={
        "content-type": kind, "content-encoding": "identity"}).status_code == 200
    # Uploaded as a file it is refused by its magic bytes and never inflated.
    assert refusal(site.upload("a", bomb)) == (422, "archive")


def test_one_file_at_a_time(site):
    """Part 6 step 3: exactly one part, named ``file``."""
    two = site.call("a", "POST", UPLOAD, files=[("file", ("a.csv", many(1), "text/csv")),
                                               ("file", ("b.csv", many(1), "text/csv"))])
    other = site.call("a", "POST", UPLOAD, files={"upload": ("a.csv", many(1), "text/csv")})
    field = site.call("a", "POST", UPLOAD, data={"file": "Title,Author\nEmma,Jane Austen\n"})
    for response in (two, other, field):
        assert refusal(response) == (422, "bad_upload"), response.text


def test_rows_and_columns_over_the_caps_are_refused_and_store_nothing(site, readers, database):
    a = readers["a"]
    assert refusal(site.upload("a", many(25_001))) == (422, "too_many_rows")
    def wide(columns: int) -> bytes:
        return (",".join(["Title", "Author", *(f"c{i}" for i in range(columns - 2))])
                + "\nWide Book,Wide Author\n").encode()

    assert refusal(site.upload("a", wide(201))) == (422, "too_many_columns")
    assert held(database, a) == ([], [])
    assert site.imported("a", wide(200))["books_added"] == 1


class _ClockAfterFirst:
    """``time.monotonic`` that is true on its first call and an hour on after it."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return time.monotonic() + (0 if self.calls == 1 else 3600)


class _TimeWith:
    def __init__(self, clock) -> None:
        self.monotonic = clock

    def __getattr__(self, name):
        return getattr(time, name)


def test_the_deadline_fires_on_a_patched_clock_and_nothing_is_kept(site, hf, monkeypatch, readers,
                                                                   database):
    """Part 3.12: the parser checks the clock every 1,000 rows. Assumption: it reads the clock
    as ``time.monotonic()`` (or a ``monotonic`` imported from ``time``) in ``app.history_files``;
    the first reading is left true, in case the deadline is taken from it."""
    clock = _ClockAfterFirst()
    parse_here(monkeypatch, hf)
    if hasattr(hf, "monotonic"):
        monkeypatch.setattr(hf, "monotonic", clock)
    if getattr(hf, "time", None) is time:
        monkeypatch.setattr(hf, "time", _TimeWith(clock))
    assert refusal(site.upload("a", many(5_000))) == (422, "too_slow")
    assert clock.calls >= 2
    assert held(database, readers["a"]) == ([], [])
    assert history_audit(database, readers["a"]) == []


class Held:
    """Holds every ``HostedHistory.import_parsed`` until ``release`` is set; ``entered`` counts the
    imports that have started."""

    def __init__(self, monkeypatch, hosted_history) -> None:
        self.entered = threading.Semaphore(0)
        self.release = threading.Event()
        original = hosted_history.import_parsed

        def held_import(adapter, *args, **kwargs):
            self.entered.release()
            assert self.release.wait(30)
            return original(adapter, *args, **kwargs)

        monkeypatch.setattr(hosted_history, "import_parsed", held_import)


def test_one_import_per_reader_and_two_in_the_process(site, hosted_history, monkeypatch, readers,
                                                      database):
    """The break it catches: a reader pressing "bring" again and again making the server parse the
    same reader's files at once, or many readers making it hold any number of files in memory."""
    gate = Held(monkeypatch, hosted_history)
    answers: dict[str, object] = {}

    def bring(label: str, blob: bytes) -> threading.Thread:
        thread = threading.Thread(target=lambda: answers.__setitem__(label, site.upload(label, blob)))
        thread.start()
        return thread

    first = bring("a", many(3, "First"))
    try:
        assert gate.entered.acquire(timeout=10)
        again = site.upload("a", many(3, "Again"))
        assert refusal(again) == (429, "already_importing")
        assert again.headers["retry-after"] == "5"
        second = bring("b", many(3, "Second"))
        assert gate.entered.acquire(timeout=10)            # another reader is not held up
        busy = site.upload("c", many(3, "Third"))
        assert refusal(busy) == (503, "history_busy")
    finally:
        gate.release.set()
        first.join(30)
        second.join(30)
    assert answers["a"].status_code == answers["b"].status_code == 200
    assert len(entries_of(database, readers["a"])) == len(entries_of(database, readers["b"])) == 3
    assert entries_of(database, readers["c"]) == []
    # Once done, each may bring the next.
    for label in "abc":
        assert site.upload(label, many(2, f"Next {label}")).status_code == 200


def test_the_31st_import_in_an_hour_waits_and_another_reader_does_not(site):
    for n in range(30):
        assert site.upload("a", many(1, f"Hour {n}")).status_code == 200, n
    refused = site.upload("a", many(1, "Hour 30"))
    assert refusal(refused) == (429, "too_many_imports")
    assert int(refused.headers["retry-after"]) > 0
    assert site.upload("b", many(1, "Other")).status_code == 200


def test_the_per_reader_caps_skip_and_count_what_does_not_fit(site, readers, database):
    """Part 5: 50,000 entries, 100,000 marks, 64 MiB of review, text and note per reader; what
    does not fit is skipped and counted, never refused, and another reader is not affected."""
    a, b, c = readers["a"], readers["b"], readers["c"]
    seed_entries(database, a, 49_999)
    counts = site.imported("a", table(*[(f"Over cap {n}", "New Author", "Read") for n in range(3)]))
    assert (counts["books_added"], counts["skipped"]) == (1, 2)
    assert len(entries_of(database, a)) == 50_000
    counts = site.imported("a", table(("Seeded book 7", "Seeded Author", "Read")))
    assert (counts["books_added"], counts["books_updated"], counts["skipped"]) == (0, 1, 0)
    assert site.imported("b", many(3))["books_added"] == 3          # B's room is B's own

    seed_entries(database, b, 1, prefix="Marked")
    with psycopg.connect(database) as conn:
        entry = conn.execute("SELECT entry_id FROM history_entries WHERE owner_id=%s AND title=%s",
                             (b, "Marked 0")).fetchone()[0]
        conn.execute("INSERT INTO history_marks (owner_id,entry_id,fingerprint,text,source) "
                     "SELECT %s,%s,md5(g::text),'mark ' || g,'other' "
                     "FROM generate_series(1,100000) AS g", (b, entry))
    counts = site.imported("b", readwise({"text": "One more passage, over the cap.", "title": "Walden",
                                          "author": "Henry David Thoreau"},
                                         {"text": "And another passage over it.", "title": "Walden",
                                          "author": "Henry David Thoreau"}))
    assert counts["highlights_added"] == 0 and counts["skipped"] >= 2
    assert len(marks_of(database, b)) == 100_000

    # 64 MiB less 4,864 bytes of text: a passage of 6,000 does not fit, one of 100 does.
    seed_entries(database, c, 1, prefix="Full")
    with psycopg.connect(database) as conn:
        entry = conn.execute("SELECT entry_id FROM history_entries WHERE owner_id=%s", (c,)
                             ).fetchone()[0]
        conn.execute("INSERT INTO history_marks (owner_id,entry_id,fingerprint,text,source) "
                     "SELECT %s,%s,md5(g::text),repeat('x',8000),'other' "
                     "FROM generate_series(1,8388) AS g", (c, entry))
    counts = site.imported("c", readwise(
        {"text": "y" * 6_000, "title": "Walden", "author": "Henry David Thoreau"},
        {"text": "z" * 100, "title": "Walden", "author": "Henry David Thoreau"}))
    # Assumption: the cap is applied mark by mark ("what does not fit is skipped").
    assert (counts["highlights_added"], counts["skipped"]) == (1, 1)
    assert rows(database, "SELECT sum(octet_length(text)) AS n FROM history_marks WHERE owner_id=%s",
                c)[0]["n"] <= 64 * MIB


def test_an_unexpected_parser_failure_and_a_database_failure_answer_their_fixed_lines(
        site, hf, hosted_history, monkeypatch, readers, database):
    def boom(*_args, **_kwargs):
        raise RuntimeError("SECRET-EXCEPTION-CANARY")

    patch_parser(monkeypatch, hf, boom)
    response = site.upload("a", many(2))
    assert refusal(response) == (422, "unreadable") and "SECRET" not in response.text
    monkeypatch.undo()

    def down(*_args, **_kwargs):
        raise psycopg.OperationalError("SECRET-DATABASE-CANARY")

    monkeypatch.setattr(hosted_history, "import_parsed", down)
    response = site.upload("a", many(2))
    assert refusal(response) == (503, "not_saved") and "SECRET" not in response.text
    assert held(database, readers["a"]) == ([], [])


def patch_parser(monkeypatch, hf, replacement) -> None:
    """Replace ``parse_history_file`` wherever an ``app`` module holds it (by module or by name)."""
    original = hf.parse_history_file
    for module in list(sys.modules.values()):
        if (getattr(module, "__name__", "").startswith("app")
                and getattr(module, "parse_history_file", None) is original):
            monkeypatch.setattr(module, "parse_history_file", replacement)
    parse_here(monkeypatch, hf)


def parse_here(monkeypatch, hf) -> None:
    """Hosted mode parses in a worker process (``history_parsing``), which a patch made in this
    process does not reach: run that step here instead, through ``hf`` as patched."""
    from fastapi.concurrency import run_in_threadpool

    from app.hosted.tenant import history_parsing

    async def here(blob, *, max_rows, deadline):
        return await run_in_threadpool(hf.parse_history_file, blob, max_rows=max_rows,
                                       deadline=deadline)

    monkeypatch.setattr(history_parsing, "parse_apart", here)


# ---- no temporary file left behind ---------------------------------------------------------------------

async def _drop_mid_upload(app, headers: dict, body: bytes, declared: int) -> None:
    """Send part of a multipart body, then the client goes away (``http.disconnect``)."""
    pending = [{"type": "http.request", "body": body, "more_body": True}]

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(_message):
        return None

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "https", "path": UPLOAD, "raw_path": UPLOAD.encode(), "query_string": b"",
             "root_path": "", "client": ("127.0.0.1", 50000), "server": ("reader.example", 443),
             "headers": [(b"host", b"reader.example"), (b"content-length", str(declared).encode()),
                         *((key.lower().encode(), value.encode()) for key, value in headers.items())]}
    with anyio.fail_after(30):
        try:
            await app(scope, receive, send)
        except Exception:       # a client gone mid-body may surface as an error or not at all
            pass


def test_no_temporary_file_is_left_after_any_upload(site, readers, database, monkeypatch, tmp_path):
    """Part 6: the temp directory is the same before and after a good, a refused, a too-large and
    a disconnected upload (each large enough that Starlette spools it to disk)."""
    spool = tmp_path / "spool"
    spool.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spool))
    assert tempfile.gettempdir() == str(spool)
    before = sorted(os.listdir(spool))

    good = goodreads({"title": "Spooled", "author": "Big Review", "review": "word " * (MIB // 2)})
    assert len(good) > 2 * MIB
    assert site.upload("a", good).status_code == 200
    assert sorted(os.listdir(spool)) == before
    assert refusal(site.upload("a", b"\x89PNG\r\n\x1a\n" + bytes(3 * MIB))) == (422, "not_text")
    assert sorted(os.listdir(spool)) == before
    assert refusal(site.upload("a", b"Title,Author\n" + b"x" * CAP)) == (413, "file_too_large")
    assert sorted(os.listdir(spool)) == before
    body, kind = multipart(many(200_000))
    site.client.portal.call(_drop_mid_upload, site.app,
                            {**site.headers("b"), "content-type": kind}, body[: 2 * MIB], len(body))
    assert sorted(os.listdir(spool)) == before
    assert entries_of(database, readers["b"]) == []


# ---- two readers ---------------------------------------------------------------------------------------

def test_second_reader_cannot_see_import_or_forget_first_readers_history(site, readers, database,
                                                                         tenant_dsn, hosted_history):
    """The break it catches: reader B reading, linking, forgetting or exporting anything of reader
    A's history, or paging A's marks with a cursor naming one of them (by A's public id, a random
    UUID, ``1`` or a 300-character id, all answered with the same 404), through the routes on the
    RLS-enforced role, through that role alone with ``app.owner_id`` = B, and through the adapter
    bound to B on a superuser connection, where only its own owner predicates keep readers apart
    (``test_companion_recollections_postgres.py``)."""
    a, b = readers["a"], readers["b"]
    site.imported("a", fixture("valid", "goodreads.csv"))
    site.imported("a", fixture("valid", "readwise.csv"))
    a_book = site.shelf_book("a")
    a_rows = held(database, a)
    public = [str(row["public_id"]) for row in a_rows[0]]
    a_page = site.listed("a")
    # A page's cursor names a mark by its fingerprint: here one of A's, with A's title among public.
    a_cursor = f"1.{a_rows[1][0]['fingerprint']}"
    assert a_rows[1][0]["entry_id"] in {row["entry_id"] for row in a_rows[0]}

    b_book = site.shelf_book("b")
    site.imported("b", table(("B's Own Canary Book", "B Writer", "Read")))
    b_page = site.listed("b")
    assert [entry["title"] for entry in b_page["entries"]] == ["B's Own Canary Book"]
    assert (b_page["books"], b_page["highlights"]) == (1, 0)
    for words in ("pride", "austen", "walden", "middlemarch"):
        assert site.listed("b", q=words)["entries"] == []
    assert site.call("b", "GET", "/api/history/glimpse").json() == {"mark": None}

    for target in (*public[:4], str(uuid.uuid4()), "1", "x" * 300):
        for method, path, body in (("GET", f"/api/history/{target}", None),
                                   ("GET", f"/api/history/{target}?marks_limit=50", None),
                                   ("GET", f"/api/history/{target}/marks?after={a_cursor}", None),
                                   ("PUT", f"/api/history/{target}/book", {"book_id": b_book}),
                                   ("DELETE", f"/api/history/{target}", None)):
            response = site.call("b", method, path, json=body)
            assert (response.status_code, response.json()) == UNKNOWN_TITLE, (method, target)
    b_entry = b_page["entries"][0]["id"]
    response = site.call("b", "GET", f"/api/history/{b_entry}/marks?after={a_cursor}")
    assert (response.status_code, response.json()) == UNKNOWN_TITLE
    for book in (a_book, str(uuid.uuid4()), "1", "x" * 300):
        response = site.call("b", "PUT", f"/api/history/{b_entry}/book", json={"book_id": book})
        assert (response.status_code, response.json()) == UNKNOWN_BOOK, book
    assert site.call("b", "DELETE", "/api/history").status_code == 204
    assert held(database, a) == a_rows
    assert site.listed("a") == a_page

    copy = copy_of(site.call("b", "GET", "/api/account/export"))
    everything = "\n".join(copy.values()) + site.call("b", "GET", "/api/history/export").text
    for foreign in ("Middlemarch", "Still the best", "quiet desperation", str(a), *public):
        assert foreign not in everything, foreign

    # Row-level security alone.
    with psycopg.connect(tenant_dsn, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, false)", (str(b),))
        for name in ("history_entries", "history_marks"):
            assert conn.execute(f"SELECT count(*) FROM {name} WHERE owner_id=%s",
                                (a,)).fetchone()[0] == 0
            assert conn.execute(f"DELETE FROM {name} WHERE owner_id=%s", (a,)).rowcount == 0
        assert conn.execute("UPDATE history_entries SET title='Planted' WHERE owner_id=%s",
                            (a,)).rowcount == 0
        assert conn.execute("UPDATE history_entries SET title='Planted'").rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO history_entries (owner_id,title_key,author_key,title,"
                         "search_text,sources) VALUES (%s,'planted','','Planted','planted',"
                         "ARRAY['other'])", (a,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO history_marks (owner_id,entry_id,fingerprint,text,source) "
                         "VALUES (%s,%s,%s,'Planted','other')",
                         (a, a_rows[0][0]["entry_id"], "0" * 32))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):    # marks are never updated
            conn.execute("UPDATE history_marks SET text='Planted'")
    assert held(database, a) == a_rows

    # The adapter's own predicates alone: bound to B on a superuser connection.
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]
    bound = hosted_history(database, OwnerId(b))
    _total, listed = bound.list(500)
    assert "Middlemarch" not in json.dumps([listed, *bound.library_pages()], default=str)
    shelf = HostedCompanionCatalog(database, OwnerId(b))
    assert set(shelf.shelf_progress()) == set(shelf.shelf_chapters()) == {b_book}
    # Assumption: as local's store (app/history.py), a missing title is None from ``detail`` and
    # nothing changed (0 / False) from ``forget`` and ``set_own_copy``.
    for target in public:
        assert not bound.detail(target)
        assert not bound.detail(target, 50)
        assert bound.marks(target, a_cursor, 50) is None
        assert not bound.forget(target)
        assert not bound.set_own_copy(target, b_book)
    bound.forget()
    assert held(database, a) == a_rows


# ---- importing again -----------------------------------------------------------------------------------

def test_the_same_file_twice_adds_nothing_and_a_second_source_fills_gaps(site, readers, database):
    a = readers["a"]
    first = site.imported("a", fixture("valid", "goodreads.csv"))
    again = site.imported("a", fixture("valid", "goodreads.csv"))
    assert first["books_added"] == 10
    assert (again["books_added"], again["books_updated"], again["highlights_added"]) == (0, 0, 0)
    clippings = fixture("valid", "my-clippings.txt")
    assert site.imported("a", clippings)["highlights_added"] == 10
    assert site.imported("a", clippings)["highlights_added"] == 0
    before = held(database, a)

    site.imported("a", table(("Emma", "Jane Austen", "Want to read")))
    filled = site.imported("a", goodreads({"title": "Emma", "author": "Jane Austen", "rating": 4,
                                           "shelf": "read", "read": "2024/05/03",
                                           "review": "Lovely.", "isbn13": "9780141439587"}))
    assert (filled["books_added"], filled["books_updated"]) == (0, 1)
    emma = next(row for row in entries_of(database, a) if row["title"] == "Emma")
    assert (emma["status"], emma["rating"], str(emma["finished_on"]), emma["review"],
            emma["isbn"]) == ("read", 4.0, "2024-05-03", "Lovely.", "9780141439587")
    assert emma["sources"] == ["other", "goodreads"]
    # Nothing to fill: "want" never replaces "read", a rating is never overwritten, no-op skipped.
    assert site.imported("a", table(("Emma", "Jane Austen", "Want to read")))["books_updated"] == 0
    assert site.imported("a", goodreads({"title": "Emma", "author": "Jane Austen", "rating": 2})
                         )["books_updated"] == 0
    emma = next(row for row in entries_of(database, a) if row["title"] == "Emma")
    assert (emma["status"], emma["rating"], emma["sources"]) == ("read", 4.0, ["other", "goodreads"])
    assert held(database, a)[0][: len(before[0])] == before[0]


def test_the_same_book_written_five_ways_is_two_entries(site, readers, database):
    blob = fixture("hostile", "duplicates.csv")
    assert site.imported("a", blob)["books_added"] == 2
    assert site.imported("a", blob)["books_added"] == 0
    assert len(entries_of(database, readers["a"])) == 2


# ---- the flag ------------------------------------------------------------------------------------------

ROUTES = (("GET", "/api/history", None), ("GET", "/api/history/glimpse", None),
          ("GET", "/api/history/export", None),
          ("GET", "/api/history/{id}", None), ("POST", UPLOAD, "file"),
          ("PUT", "/api/history/{id}/book", {"book_id": "{book}"}),
          ("DELETE", "/api/history/{id}", None), ("DELETE", "/api/history", None))


def _ask(site: Site, label, method, path, body, *, entry: str, book: str, csrf: bool = True):
    path = path.replace("{id}", entry)
    if body == "file":
        return site.call(label, method, path, csrf=csrf,
                         files={"file": ("x.csv", table(("Emma", "Jane Austen", "Read")), "text/csv")})
    if body is not None:
        body = {key: value.replace("{book}", book) for key, value in body.items()}
    return site.call(label, method, path, json=body, csrf=csrf)


def test_with_the_flag_off_every_route_is_404_after_its_dependency(tenant_dsn, readers, database,
                                                                    tmp_path):
    """The break it catches: a history route that serves (or refuses with anything but 404)
    while ``HOSTED_HISTORY_IMPORT`` is off, or answers before its dependency, so a pending reader
    learns the feature exists or a signed-out request is not told to sign in; a session that
    says ``history_import`` is on."""
    seed_entries(database, readers["a"], 3)
    entry = str(entries_of(database, readers["a"])[0]["public_id"])
    with history_app(tenant_dsn, readers, tmp_path / "objects", on=False, pending=("c",),
                     probation=("b",)) as off:
        book = off.shelf_book("a")
        for method, path, body in ROUTES:
            answer = _ask(off, "a", method, path, body, entry=entry, book=book)
            assert (answer.status_code, answer.json()) == (404, {"detail": "Not Found"}), path
            pending = _ask(off, "c", method, path, body, entry=entry, book=book)
            assert pending.status_code == 403 and pending.json()["detail"]["code"] == PENDING, path
            assert _ask(off, None, method, path, body, entry=entry, book=book).status_code == 401
            if method != "GET":                      # the CSRF check comes first, too
                assert _ask(off, "a", method, path, body, entry=entry, book=book,
                            csrf=False).status_code == 403, path
        assert off.call("b", "GET", "/api/history/export").status_code == 404
        session = off.call("a", "GET", "/api/auth/session").json()
        assert session["history_import"] is False
    assert len(entries_of(database, readers["a"])) == 3              # nothing was touched


def test_with_the_flag_on_every_route_answers_and_the_session_says_so(site, readers, database):
    book = site.shelf_book("a")
    site.imported("a", table(("Emma", "Jane Austen", "Read")))
    entry = site.listed("a")["entries"][0]["id"]
    expected = {"/api/history": 200, "/api/history/glimpse": 200, "/api/history/{id}": 200,
                "/api/history/export": 200,
                UPLOAD: 200, "/api/history/{id}/book": 200}
    for method, path, body in ROUTES:
        if method == "DELETE":
            continue
        answer = _ask(site, "a", method, path, body, entry=entry, book=book)
        assert answer.status_code == expected[path], (path, answer.text)
        assert _ask(site, None, method, path, body, entry=entry, book=book).status_code == 401
    assert site.call("a", "DELETE", f"/api/history/{entry}").status_code == 204
    assert site.call("a", "DELETE", "/api/history").status_code == 204
    session = site.call("a", "GET", "/api/auth/session").json()
    assert session["history_import"] is True and session["history_max_upload_bytes"] == CAP


def test_a_pending_reader_is_refused_by_every_history_route_with_the_flag_on(tenant_dsn, readers,
                                                                            database, tmp_path):
    seed_entries(database, readers["c"], 2)
    entry = str(entries_of(database, readers["c"])[0]["public_id"])
    before = held(database, readers["c"])
    with history_app(tenant_dsn, readers, tmp_path / "objects", pending=("c",)) as on:
        for method, path, body in ROUTES:
            answer = _ask(on, "c", method, path, body, entry=entry, book=str(uuid.uuid4()))
            assert answer.status_code == 403 and answer.json()["detail"]["code"] == PENDING, path
    assert held(database, readers["c"]) == before


def test_on_probation_a_reader_may_bring_and_link_but_not_forget(tenant_dsn, readers, database,
                                                                 tmp_path):
    """Part 6: upload and ``PUT …/book`` are in ``PROBATION_OPEN``; forgetting is not."""
    with history_app(tenant_dsn, readers, tmp_path / "objects", probation=("a",)) as on:
        on.imported("a", table(("Emma", "Jane Austen", "Read")))
        entry = on.listed("a")["entries"][0]["id"]
        book = on.shelf_book("a")
        linked = on.call("a", "PUT", f"/api/history/{entry}/book", json={"book_id": book})
        assert linked.status_code == 200 and linked.json()["book_id"] == book
        for path in (f"/api/history/{entry}", "/api/history"):
            refused = on.call("a", "DELETE", path)
            assert refused.status_code == 403
            assert refused.json()["detail"]["code"] == "new_sign_in_method"
    assert len(entries_of(database, readers["a"])) == 1


def test_routes_local_mode_keeps_are_not_mounted_in_hosted(site):
    """Part 6: no ``/import``, ``/import-databases``, ``/readwise`` or ISBN covers in hosted.
    FastAPI answers 405 where the path also matches ``/api/history/{entry_id}`` for another method;
    either way nothing is there."""
    for method, path in (("POST", "/api/history/import"), ("POST", "/api/history/import-databases"),
                         ("POST", "/api/history/readwise"),
                         ("GET", "/api/history/covers/isbn/9780141439587")):
        answer = site.call("a", method, path, json={})
        assert answer.status_code in (404, 405), (path, answer.status_code)


# ---- the copy, the purge, keeping the account, removing a book -----------------------------------------

def _history_file(copy: dict) -> dict:
    [name] = [name for name in copy if name.endswith("your reading history from other apps.json")]
    return json.loads(copy[name])


def test_the_copy_holds_the_history_with_exactly_part_9s_fields(site, readers, database):
    a = readers["a"]
    site.imported("a", fixture("valid", "goodreads.csv"))
    site.imported("a", fixture("valid", "readwise.csv"))
    site.imported("b", table(("B's Own Canary Book", "B Writer", "Read")))
    copy = copy_of(site.call("a", "GET", "/api/account/export"))
    history = _history_file(copy)
    assert set(history) == {"books"} and len(history["books"]) == 12
    for book in history["books"]:
        assert set(book) == EXPORT_BOOK_KEYS, sorted(book)
        assert isinstance(book["came_from"], list) and book["came_from"]
        for mark in book["highlights"]:
            assert set(mark) == EXPORT_MARK_KEYS, sorted(mark)
    pride = next(book for book in history["books"] if book["title"] == "Pride and Prejudice")
    assert (pride["author"], pride["status"], pride["rating"], pride["finished"], pride["added"],
            len(pride["isbn"])) == ("Jane Austen", "read", 5, "2024-05-03", "2024-04-01", 13)
    assert pride["review"].startswith("Still the best.") and pride["came_from"] == [
        "goodreads", "readwise"]
    assert [mark["text"] for mark in pride["highlights"]] == ["It is a truth universally acknowledged"]
    assert pride["highlights"][0]["came_from"] == "readwise"
    text = copy[[n for n in copy if n.endswith("reading history from other apps.json")][0]]
    for internal in ("title_key", "search_text", "shelf_book_id", "classic_id", "entry_id",
                     *(str(row["public_id"]) for row in entries_of(database, a))):
        assert internal not in text, internal
    assert "B's Own Canary Book" not in "\n".join(copy.values())

    b_copy = _history_file(copy_of(site.call("b", "GET", "/api/account/export")))
    assert [book["title"] for book in b_copy["books"]] == ["B's Own Canary Book"]


def test_the_copy_holds_the_history_with_the_flag_off(tenant_dsn, readers, database, tmp_path):
    """Part 9: written whether or not the flag is on."""
    seed_entries(database, readers["a"], 2, prefix="Kept from before")
    with history_app(tenant_dsn, readers, tmp_path / "objects", on=False) as off:
        history = _history_file(copy_of(off.call("a", "GET", "/api/account/export")))
    assert sorted(book["title"] for book in history["books"]) == [
        "Kept from before 0", "Kept from before 1"]


def test_removing_a_shelf_book_keeps_the_entry_and_clears_the_link(site, readers, database):
    """Part 5: ``remove_book`` unlinks (``shelf_book_id`` = NULL), never deletes."""
    a = readers["a"]
    site.imported("a", table(("A Title Unlike The Book", "Some Writer", "Read")))
    entry = site.listed("a")["entries"][0]["id"]
    book = site.shelf_book("a")
    linked = site.call("a", "PUT", f"/api/history/{entry}/book", json={"book_id": book})
    assert linked.status_code == 200 and linked.json()["book_id"] == book
    # The ADR 0059 addendum (2026-12-10) supersedes part 6 here: the list's entry, in both modes.
    assert set(linked.json()) == ENTRY_KEYS
    assert str(entries_of(database, a)[0]["shelf_book_id"]) == book
    assert site.call("a", "DELETE", f"/api/books/{book}").status_code == 204
    [kept] = entries_of(database, a)
    assert kept["shelf_book_id"] is None and str(kept["public_id"]) == entry
    assert site.call("a", "GET", f"/api/history/{entry}").json()["book_id"] is None


@pytest.fixture()
def history_world(monkeypatch, request):
    """``test_account_deletion_postgres``'s world (real sign-in, purge role) with the flag on."""
    monkeypatch.setenv("HOSTED_HISTORY_IMPORT", "true")
    return request.getfixturevalue("world")


def _bring(world, label: str, blob: bytes) -> dict:
    response = world.readers[label]["client"].post(
        UPLOAD, files={"file": ("x.csv", blob, "text/csv")}, headers=world.csrf(label))
    assert response.status_code == 200, response.text
    return response.json()


def test_purge_leaves_no_history_row_and_the_other_readers_stay(history_world):
    world = history_world
    a, b = world.readers["a"]["owner"], world.readers["b"]["owner"]
    _bring(world, "a", fixture("valid", "goodreads.csv"))
    _bring(world, "a", fixture("valid", "readwise.csv"))
    _bring(world, "b", fixture("valid", "storygraph.csv"))
    b_rows = held(world.database, b)
    assert all(held(world.database, a)) and b_rows[0]
    deletion_gate._ask_to_delete(world, "a")
    deletion_gate._past_due(world, a)
    assert deletion_gate._purge(world).erased == 1
    assert held(world.database, a) == ([], [])
    assert held(world.database, b) == b_rows


def test_keeping_a_pending_account_keeps_its_history(history_world):
    world = history_world
    reader = world.readers["a"]
    _bring(world, "a", fixture("valid", "goodreads.csv"))
    before = held(world.database, reader["owner"])
    page = reader["client"].get("/api/history").json()
    deletion_gate._ask_to_delete(world, "a")
    reader["client"].cookies.clear()
    assert world.sign_in("a").status_code == 303
    refused = reader["client"].get("/api/history")
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == PENDING
    assert reader["client"].post("/api/account/keep", headers=world.csrf("a")).status_code == 204
    assert held(world.database, reader["owner"]) == before
    assert reader["client"].get("/api/history").json() == page


# ---- the audit trail -----------------------------------------------------------------------------------

def test_imports_and_forgetting_are_audited_without_a_title_a_name_or_a_count(site, readers, database):
    """Part 5: ``history.import`` (reason = the source, only when something was written),
    ``history.forget`` (the public id), ``history.forget_all``; refused files are not audited;
    no row carries a title, a file name, a size or a count."""
    a = readers["a"]
    assert refusal(site.upload("a", b"")) == (422, "empty_file")
    assert history_audit(database, a) == []
    site.imported("a", fixture("valid", "goodreads.csv"), name="AUDIT-NAME-CANARY.csv")
    site.imported("a", fixture("valid", "goodreads.csv"))             # writes nothing
    entry = site.listed("a", q="middlemarch")["entries"][0]["id"]
    assert site.call("a", "DELETE", f"/api/history/{entry}").status_code == 204
    assert site.call("a", "DELETE", "/api/history").status_code == 204
    events = history_audit(database, a)
    assert [(e["action"], e["target_kind"], e["target_id"], e["result"], e["metadata"])
            for e in events] == [
        ("history.import", "history", None, "succeeded", {"reason_code": "goodreads"}),
        ("history.forget", "history_entry", uuid.UUID(entry), "succeeded", {}),
        ("history.forget_all", "history", None, "succeeded", {})]
    whole = "\n".join(event["whole"] for event in events)
    for leaked in ("Middlemarch", "Pride", "AUDIT-NAME-CANARY", "text/csv", '"10"', ": 10"):
        assert leaked not in whole, leaked
    assert held(database, a) == ([], [])
    assert history_audit(database, readers["b"]) == []
    assert not re.search(r"\b2522\b", whole)                            # the file's size
