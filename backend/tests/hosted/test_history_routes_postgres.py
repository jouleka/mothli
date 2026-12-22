"""The hosted history routes (ADR 0059 part 6) against real PostgreSQL, through the hosted HTTP
app on the RLS-enforced tenant role: the flag, the upload's steps and refusals, string ids, the
same 404 for any id that is not the reader's, linking, forgetting, and content-free audit rows.

The tester's own suites (``test_history_postgres.py``, ``test_history_companion_postgres.py``) go
further; these are the builder's.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import random
import string
import time
import uuid
from collections import deque
from datetime import UTC, datetime

import anyio
import psycopg
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from app.history_files import (
    HOSTED_MAX_UPLOAD_BYTES,
    HOSTED_SECONDS,
    MESSAGES,
    HistoryFileError,
    ParsedHistory,
    parse_history_file,
    too_large_detail,
)
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.hosted.companion import history as companion_history
from app.hosted.storage import EPUB_MEDIA_TYPE
from app.hosted.tenant import history as hosted_history
from app.hosted.tenant import history_parsing
from app.hosted.tenant.models import OwnerId
from app.main import create_app
from tests import history_paging
from tests.hosted import history_children
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted.test_free_library_postgres import made_up_book, rows
from tests.hosted.test_tenant_postgres import UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.readers

GOODREADS = ("Title,Author,ISBN13,My Rating,Date Read,Exclusive Shelf,My Review\n"
             'Piranesi,Susanna Clarke,"=""9781635575637""",5,2021/01/20,read,Strange and lovely\n'
             "Babel,R.F. Kuang,,0,,to-read,\n")
STORYGRAPH = ("Title,Authors,Read Status,Star Rating,Last Date Read\n"
              "Babel,R. F. Kuang,read,4.5,2023/03/01\n")
PASSAGE = "The Beauty of the House is immeasurable; its Kindness infinite."
CLIPPINGS = ("Piranesi (Clarke, Susanna)\r\n- Your Highlight on Location 62-63 | Added on Friday, "
             f"March 1, 2024 9:13:02 PM\r\n\r\n{PASSAGE}\r\n==========\r\n")
ROUTES = [("GET", "/api/history"), ("GET", "/api/history/glimpse"),
          ("GET", "/api/history/export"),
          ("GET", "/api/history/{id}"), ("GET", "/api/history/{id}/marks?after=1." + "0" * 32),
          ("POST", "/api/history/upload"),
          ("PUT", "/api/history/{id}/book"), ("DELETE", "/api/history/{id}"),
          ("DELETE", "/api/history")]


@pytest.fixture()
def history_app(tenant_dsn: str, readers: dict, tmp_path):
    tokens, sessions = read_map_gate.signed_in(readers)
    app = create_app(
        read_map_gate.hosted_settings(tenant_dsn, tmp_path / "objects", hosted_history_import=True),
        auth_repository=sessions, oidc_client=UnusedOIDCClient(),
        auth_clock=lambda: datetime(2026, 7, 16, 12, tzinfo=UTC))
    with TestClient(app, base_url="https://reader.example") as client:
        yield client, tokens, app


@pytest.fixture(autouse=True)
def fresh_limits():
    fresh_limits_now()
    yield
    fresh_limits_now()


def signed(history_app, label: str) -> dict:
    client, tokens, _app = history_app
    client.cookies.clear()
    session, csrf = tokens[label]
    return {"cookie": f"{SESSION_COOKIE}={session}; {CSRF_COOKIE}={csrf}", CSRF_HEADER: csrf}


def call(history_app, label, method, path, **kwargs):
    headers = {**signed(history_app, label), **kwargs.pop("headers", {})}
    return history_app[0].request(method, path, headers=headers, **kwargs)


def upload(history_app, label, content, name="export.csv"):
    blob = content.encode() if isinstance(content, str) else content
    return call(history_app, label, "POST", "/api/history/upload",
                files={"file": (name, blob, "text/csv")})


def test_while_the_flag_is_off_every_route_is_unknown_after_its_dependency(history_app, monkeypatch):
    client, _tokens, app = history_app
    monkeypatch.setattr(app.state.settings, "hosted_history_import", False)
    for method, path in ROUTES:
        path = path.format(id=uuid.uuid4())
        answer = call(history_app, "a", method, path, json={"book_id": "x"}
                      if method == "PUT" else None)
        assert (answer.status_code, answer.json()) == (404, {"detail": "Not Found"}), path
        client.cookies.clear()
        assert client.request(method, path).status_code == 401, path
    assert call(history_app, "a", "GET", "/api/auth/session").json()["history_import"] is False
    monkeypatch.setattr(app.state.settings, "hosted_history_import", True)
    session = call(history_app, "a", "GET", "/api/auth/session").json()
    assert session["history_import"] is True
    assert session["history_max_upload_bytes"] == 8 * 1024 * 1024


def test_a_reader_brings_in_files_and_reads_links_and_forgets_them(history_app, readers, database):
    first = upload(history_app, "a", GOODREADS)
    assert first.status_code == 200, first.text
    assert first.headers["cache-control"] == "private, no-store"
    assert first.json() == {"source": "goodreads", "found": {"books": 2, "highlights": 0},
                            "books_added": 2, "books_updated": 0, "highlights_added": 0,
                            "skipped": 0}
    assert upload(history_app, "a", GOODREADS).json()["books_added"] == 0
    # Another app's record of a book fills its gaps and adds its name once.
    assert upload(history_app, "a", STORYGRAPH).json()["books_updated"] == 1
    assert upload(history_app, "a", CLIPPINGS).json()["highlights_added"] == 1

    page = call(history_app, "a", "GET", "/api/history").json()
    assert (page["books"], page["highlights"], page["with_highlights"], page["matches"]) == (2, 1, 1, 2)
    assert page["by_status"] == {"read": 2, "reading": 0, "want": 0, "abandoned": 0}
    babel, piranesi = page["entries"]                   # the newest finished first
    assert (babel["title"], babel["status"], babel["rating"], babel["sources"]) == (
        "Babel", "read", 4.5, ["goodreads", "storygraph"])
    assert (piranesi["finished_on"], piranesi["isbn"], piranesi["highlights"],
            piranesi["has_review"], piranesi["book_id"]) == (
        "2021-01-20", "9781635575637", 1, True, None)
    assert isinstance(piranesi["id"], str) and uuid.UUID(piranesi["id"])
    assert call(history_app, "a", "GET", "/api/history?q=clarke").json()["matches"] == 1
    assert call(history_app, "a", "GET", "/api/history?only=highlights").json()["matches"] == 1

    detail = call(history_app, "a", "GET", f"/api/history/{piranesi['id']}").json()
    assert detail["review"] == "Strange and lovely"
    assert detail["marks"] == [{"id": "0", "text": PASSAGE, "note": None,
                                "location": "Location 62-63", "made_at": "2024-03-01T21:13:02",
                                "source": "kindle"}]
    assert call(history_app, "a", "GET", "/api/history/glimpse").json()["mark"] == {
        "text": PASSAGE, "entry_id": piranesi["id"], "title": "Piranesi",
        "author": "Susanna Clarke"}

    book = call(history_app, "a", "POST", "/api/books",
                files={"file": ("mine.epub", made_up_book(), EPUB_MEDIA_TYPE)}).json()["id"]
    linked = call(history_app, "a", "PUT", f"/api/history/{piranesi['id']}/book",
                  json={"book_id": book})
    assert linked.status_code == 200 and linked.json()["book_id"] == book
    exported = call(history_app, "a", "GET", "/api/history/export")
    assert exported.headers["cache-control"] == "private, no-store"
    listed = parse_history_file(exported.content, max_rows=10, deadline=time.monotonic() + 10)
    assert [(row["title"], row["status"], row["rating"], row["finished_on"], row["review"])
            for row in listed.books] == [("Piranesi", "read", 5, "2021-01-20", "Strange and lovely"),
                                         ("Babel", "read", 4.5, "2023-03-01", None)]
    assert call(history_app, "a", "PUT", f"/api/history/{piranesi['id']}/book",
                json={"book_id": book, "extra": 1}).status_code == 422

    assert call(history_app, "a", "DELETE", f"/api/history/{piranesi['id']}").status_code == 204
    assert call(history_app, "a", "GET", f"/api/history/{piranesi['id']}").status_code == 404
    assert call(history_app, "a", "DELETE", "/api/history").status_code == 204
    assert call(history_app, "a", "GET", "/api/history").json()["books"] == 0

    events = rows(database, "SELECT action, target_kind, target_id, metadata FROM audit_events"
                            " WHERE owner_id=%s AND action LIKE 'history.%%' ORDER BY occurred_at,"
                            " action", readers["a"])
    # Imports that wrote nothing (the same file again) are not audited; nothing names a title.
    assert [event["action"] for event in events] == [
        "history.import", "history.import", "history.import", "history.forget",
        "history.forget_all"]
    assert [event["metadata"] for event in events[:3]] == [
        {"reason_code": "goodreads"}, {"reason_code": "storygraph"}, {"reason_code": "kindle"}]
    assert str(events[3]["target_id"]) == piranesi["id"]
    assert "Piranesi" not in repr(events) and "export.csv" not in repr(events)


def test_forgetting_while_an_import_stores_is_busy_not_a_server_error(
        history_app, readers, database, monkeypatch):
    """Code review S-R2-1: forget has the import's lock and statement timeouts, and a forget that
    ran out of either was a 500. Waiting for the reader's history lock (an import storing) or
    for a row (a statement past its timeout) is the busy answer, and nothing is forgotten."""
    upload(history_app, "a", GOODREADS)
    entry = call(history_app, "a", "GET", "/api/history").json()["entries"][0]["id"]
    busy = (503, {"code": "not_saved", "message": MESSAGES["not_saved"]})
    monkeypatch.setattr(companion_history, "_LOCK_TIMEOUT", "100ms")
    with psycopg.connect(database) as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text || ':history', 59))",
                       (readers["a"],))
        for path in (f"/api/history/{entry}", "/api/history"):
            answer = call(history_app, "a", "DELETE", path)
            assert (answer.status_code, answer.json()["detail"]) == busy, path
    monkeypatch.setattr(companion_history, "_LOCK_TIMEOUT", "10s")
    monkeypatch.setattr(companion_history, "_STATEMENT_TIMEOUT", "200ms")
    with psycopg.connect(database) as holder, holder.transaction():
        holder.execute("SELECT 1 FROM history_entries WHERE owner_id = %s FOR UPDATE",
                       (readers["a"],))
        for path in (f"/api/history/{entry}", "/api/history"):
            answer = call(history_app, "a", "DELETE", path)
            assert (answer.status_code, answer.json()["detail"]) == busy, path
    assert call(history_app, "a", "GET", "/api/history").json()["books"] == 2


# Read books finished in 2024 and 2022, and others with only the day they were added (2025,
# 2023) or no day at all; one wanted book added after all of them.
READ_YEARS = ("Title,Author,Date Read,Date Added,Exclusive Shelf\n"
              "Finished In March,Ann Writer,2024/03/01,2020/01/01,read\n"
              "Finished Long Ago,Ann Writer,2022/05/01,2020/01/01,read\n"
              "Added Lately,Ann Writer,,2025/01/01,read\n"
              "Finished In January,Ann Writer,2024/01/01,2019/01/01,read\n"
              "Added Between,Ann Writer,,2023/06/01,read\n"
              "Never Dated,Ann Writer,,,read\n"
              "Wanted Lately,Ann Writer,,2026/01/01,to-read\n")
# Each finished year one run, newest first, then the undated ("Sometime before"), newest added.
READ_ORDER = ["Finished In March", "Finished In January", "Finished Long Ago", "Added Lately",
              "Added Between", "Never Dated"]


def test_the_read_view_keeps_each_finished_year_together_and_the_undated_last(history_app):
    """Mobile release test P1: the read view heads a year where finished_on's year changes, but
    the page was ordered by finished_on or else added_on, so a book with only an added day fell
    between finished years and "2024" and "Sometime before" were headed again, page after page.
    The other views keep their order, newest of either day first."""
    assert upload(history_app, "a", READ_YEARS).json()["books_added"] == 7
    pages = [call(history_app, "a", "GET", f"/api/history?status=read&offset={offset}&limit=2"
                  ).json() for offset in (0, 2, 4)]
    assert [entry["title"] for page in pages for entry in page["entries"]] == READ_ORDER
    assert [entry["title"] for entry in call(history_app, "a", "GET", "/api/history").json()[
        "entries"]][:3] == ["Wanted Lately", "Added Lately", "Finished In March"]


def test_an_id_that_is_not_the_readers_is_the_same_404_whatever_it_is(history_app):
    upload(history_app, "a", GOODREADS)
    theirs = call(history_app, "a", "GET", "/api/history").json()["entries"][0]["id"]
    book = call(history_app, "b", "POST", "/api/books",
                files={"file": ("mine.epub", made_up_book(), EPUB_MEDIA_TYPE)}).json()["id"]
    for bad in (theirs, str(uuid.uuid4()), "1", "x" * 300, "not-an-id"):
        assert call(history_app, "b", "GET", f"/api/history/{bad}").json() == {
            "detail": "unknown title"}, bad
        assert call(history_app, "b", "PUT", f"/api/history/{bad}/book",
                    json={"book_id": book}).json() == {"detail": "unknown title"}, bad
        assert call(history_app, "b", "DELETE", f"/api/history/{bad}").json() == {
            "detail": "unknown title"}, bad
    upload(history_app, "b", STORYGRAPH)
    own = call(history_app, "b", "GET", "/api/history").json()["entries"][0]["id"]
    for bad in (str(uuid.uuid4()), "1", "x" * 300):
        assert call(history_app, "b", "PUT", f"/api/history/{own}/book",
                    json={"book_id": bad}).json() == {"detail": "unknown book"}, bad
    assert call(history_app, "a", "GET", f"/api/history/{theirs}").status_code == 200
    assert call(history_app, "b", "GET", "/api/history").json()["books"] == 1


@pytest.mark.parametrize(("send", "status", "code"), [
    ({"files": [("file", ("a.csv", b"Title,Author\nX,Y\n", "text/csv")),
                ("file", ("b.csv", b"Title,Author\nZ,Y\n", "text/csv"))]}, 422, "bad_upload"),
    ({"files": {"other": ("a.csv", b"Title,Author\nX,Y\n", "text/csv")}}, 422, "bad_upload"),
    ({"json": {"books": []}}, 422, "bad_upload"),
    ({"files": {"file": ("x.csv", b"SQLite format 3\x00", "text/csv")}}, 422, "database"),
    ({"files": {"file": ("x.csv", b"%PDF-1.7", "text/csv")}}, 422, "pdf"),
    ({"files": {"file": ("x.csv", b"a,b\n1,2\n", "text/csv")}}, 422, "unknown_format"),
    ({"files": {"file": ("x.csv", b"Title,Author\n", "text/csv")}}, 422, "nothing_found"),
    ({"files": {"file": ("x.csv", gzip.compress(b"Title,Author\nX,Y\n"), "text/csv")}},
     422, "archive"),
    ({"files": {"file": ("x.csv", b"Title,Author\nX,Y\n", "text/csv")},
      "headers": {"Content-Encoding": "gzip"}}, 415, "encoded_upload"),
    ({"content": b"x", "headers": {"Content-Type": "multipart/form-data; boundary=x",
                                   "Content-Length": str(9 * 1024 * 1024)}},
     413, "file_too_large"),
])
def test_a_refused_upload_says_why_in_a_fixed_line_and_changes_nothing(
        history_app, readers, database, send, status, code):
    answer = call(history_app, "a", "POST", "/api/history/upload", **send)
    assert answer.status_code == status, answer.text
    detail = answer.json()["detail"]
    assert detail["code"] == code and detail["message"]
    assert "x.csv" not in answer.text and "a.csv" not in answer.text
    assert rows(database, "SELECT 1 FROM history_entries WHERE owner_id=%s", readers["a"]) == []
    assert rows(database, "SELECT 1 FROM audit_events WHERE owner_id=%s AND action LIKE"
                          " 'history.%%'", readers["a"]) == []
    assert not hosted_history._importing


def test_one_upload_at_a_time_thirty_an_hour_and_two_in_the_process(history_app, readers):
    a = OwnerId(readers["a"])
    hosted_history._importing.add(a)
    held = upload(history_app, "a", GOODREADS)
    assert (held.status_code, held.json()["detail"]["code"], held.headers["retry-after"]) == (
        429, "already_importing", "5")
    hosted_history._importing.clear()

    for _ in range(hosted_history.HOURLY_IMPORTS):
        assert upload(history_app, "a", GOODREADS).status_code == 200
    late = upload(history_app, "a", GOODREADS)
    assert (late.status_code, late.json()["detail"]["code"]) == (429, "too_many_imports")
    assert 1 <= int(late.headers["retry-after"]) <= 3600

    hosted_history._reading.update({OwnerId(uuid.uuid4()), OwnerId(uuid.uuid4())})
    busy = upload(history_app, "b", GOODREADS)
    assert (busy.status_code, busy.json()["detail"]["code"]) == (503, "history_busy")


BOUNDARY = "mothli-upload-boundary"


def sent_in_chunks(history_app, label, content: bytes, last=None, *,
                   path="/api/history/upload", media_type="text/csv",
                   hold=None) -> tuple[int, dict, int]:
    """``POST path`` (the history upload) straight to the ASGI app, one file part of
    ``media_type`` in 64 KiB chunks with no Content-Length, as a chunked upload arrives: the
    answer, and how many chunks the app read. ``label`` None sends no session; ``last`` runs as
    the last chunk is handed over; with ``hold`` (a ``threading.Event``), the last chunk waits
    until it is set (10 s at most), so the upload is still arriving meanwhile."""
    _client, _tokens, app = history_app
    body = (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="export"\r\n'
            f"Content-Type: {media_type}\r\n\r\n").encode() + content + (
        f"\r\n--{BOUNDARY}--\r\n".encode())
    chunks = [body[at:at + 65_536] for at in range(0, len(body), 65_536)]
    headers = {"host": "reader.example",
               "content-type": f"multipart/form-data; boundary={BOUNDARY}",
               **(signed(history_app, label) if label else {})}
    pulled, answer = 0, []

    async def receive():
        nonlocal pulled
        if pulled == len(chunks):
            return {"type": "http.disconnect"}
        pulled += 1
        if pulled == len(chunks) and hold is not None:
            await anyio.to_thread.run_sync(hold.wait, 10)
        if pulled == len(chunks) and last is not None:
            last()
        return {"type": "http.request", "body": chunks[pulled - 1],
                "more_body": pulled < len(chunks)}

    async def send(message):
        answer.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "https", "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "client": ("127.0.0.1", 50_000),
             "server": ("reader.example", 443),
             "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()]}
    history_app[0].portal.call(app, scope, receive, send)
    status = next(message["status"] for message in answer if message["type"] == "http.response.start")
    said = b"".join(message.get("body", b"") for message in answer
                    if message["type"] == "http.response.body")
    return status, json.loads(said), pulled


def test_an_upload_is_refused_before_its_body_is_read(history_app, readers, monkeypatch):
    """Security S3: the body was spooled whole, 8 MiB of it, before the session or any limit was
    looked at, so anyone could make the process hold files. Now a refusal reads none of it, a
    body past the limit is read only up to it, and a file still arriving holds no place among
    the process's ``MAX_IMPORTS``."""
    big = b"Title,Author\n" + b"x" * (2 * 1024 * 1024)
    assert sent_in_chunks(history_app, None, big)[::2] == (401, 0)

    a = OwnerId(readers["a"])
    hosted_history._importing.add(a)
    status, said, pulled = sent_in_chunks(history_app, "a", big)
    assert (status, said["detail"]["code"], pulled) == (429, "already_importing", 0)
    fresh_limits_now()
    hosted_history._started[a] = deque([time.monotonic()] * hosted_history.HOURLY_IMPORTS)
    status, said, pulled = sent_in_chunks(history_app, "a", big)
    assert (status, said["detail"]["code"], pulled) == (429, "too_many_imports", 0)
    fresh_limits_now()
    hosted_history._reading.update({OwnerId(uuid.uuid4()), OwnerId(uuid.uuid4())})
    status, said, pulled = sent_in_chunks(history_app, "a", big)
    assert (status, said["detail"]["code"], pulled) == (503, "history_busy", 0)
    fresh_limits_now()
    monkeypatch.setattr(history_app[2].state.settings, "hosted_history_import", False)
    assert sent_in_chunks(history_app, "a", big)[::2] == (404, 0)
    monkeypatch.setattr(history_app[2].state.settings, "hosted_history_import", True)

    # No Content-Length to go by: the count stops it at the limit, short of the rest.
    status, said, pulled = sent_in_chunks(history_app, "a", b"Title,Author\n" + b"x" * (
        HOSTED_MAX_UPLOAD_BYTES + 1024 * 1024))
    assert (status, said) == (413, {"detail": too_large_detail(HOSTED_MAX_UPLOAD_BYTES)})
    assert pulled == (HOSTED_MAX_UPLOAD_BYTES + 64 * 1024) // 65_536 + 1

    # While it arrives the reader is in flight, so a second is refused, but holds no place yet.
    seen = []
    original = hosted_history.read_upload

    async def watched(request, cap, before_reading):
        seen.append((a in hosted_history._importing, set(hosted_history._reading)))
        return await original(request, cap, before_reading)
    monkeypatch.setattr(hosted_history, "read_upload", watched)
    status, said, pulled = sent_in_chunks(history_app, "a", GOODREADS.encode())
    assert (status, said["books_added"], pulled, seen) == (200, 2, 1, [(True, set())])
    assert not hosted_history._importing and not hosted_history._reading


def test_a_file_that_arrives_while_the_places_are_taken_is_never_read_into_memory(
        history_app, readers, monkeypatch):
    """Security R2W-1: the place among ``MAX_IMPORTS`` was taken after the file had been read
    into memory, so readers whose files all arrived at once each held a whole file before most
    were refused. The place is now taken once the file is spooled to disk and before it is read:
    a file refused then is never read, and the try is not counted against the reader's hour."""
    reads = []
    original = UploadFile.read

    async def counted(self, size=-1):
        reads.append(size)
        return await original(self, size)
    monkeypatch.setattr(UploadFile, "read", counted)
    others = {OwnerId(uuid.uuid4()), OwnerId(uuid.uuid4())}
    status, said, pulled = sent_in_chunks(
        history_app, "a", GOODREADS.encode() + b"x" * (3 * 65_536),
        last=lambda: hosted_history._reading.update(others))
    assert (status, said["detail"]["code"], pulled) == (503, "history_busy", 4)
    assert reads == []
    assert hosted_history._reading == others and not hosted_history._importing
    assert not hosted_history._started[OwnerId(readers["a"])]

    hosted_history._reading.clear()
    assert upload(history_app, "a", GOODREADS).status_code == 200
    assert len(reads) == 1 and len(hosted_history._started[OwnerId(readers["a"])]) == 1


def test_what_does_not_fit_the_readers_room_is_skipped_and_counted(history_app, monkeypatch):
    monkeypatch.setattr(companion_history, "MAX_ENTRIES", 1)
    answer = upload(history_app, "a", GOODREADS).json()
    assert (answer["books_added"], answer["skipped"]) == (1, 1)
    # A highlight of a book with no entry and no room for one is skipped too.
    assert upload(history_app, "a", CLIPPINGS.replace("Piranesi", "Babel")).json()[
        "skipped"] == 1


def poems(count: int) -> ParsedHistory:
    """``count`` books all called "Poems", each by a different made-up poet: the file that
    compared every author with every one before it."""
    letters = random.Random(59)
    return ParsedHistory("goodreads", tuple(
        {"title": "Poems", "author": "Ann " + "".join(letters.choices(string.ascii_lowercase, k=9)),
         "isbn": None, "status": "read", "rating": None, "finished_on": None, "added_on": None,
         "review": None} for _ in range(count)), ())


def test_one_title_by_thousands_of_authors_is_brought_in_in_bounded_time(history_app, readers,
                                                                        tenant_dsn):
    """Security M1 / performance 3: same-title matching was quadratic, after the deadline."""
    csv = "Title,Author,Exclusive Shelf\n" + "".join(
        f"Poems,{book['author']},read\n" for book in poems(2_000).books)
    started = time.monotonic()
    answer = upload(history_app, "a", csv)
    assert answer.status_code == 200, answer.text
    assert answer.json()["books_added"] == 2_000
    assert time.monotonic() - started < 3
    # Past the row cap of a file, as the store meets it: the store's own bound, not the parser's.
    store = companion_history.HostedHistory(tenant_dsn, OwnerId(readers["b"]))
    started = time.monotonic()
    assert store.import_parsed(poems(49_000), match=lambda title, author: None)[
        "books_added"] == 49_000
    assert time.monotonic() - started < 3


def test_storing_a_file_keeps_the_deadline_and_a_bound_on_the_database(readers, tenant_dsn,
                                                                     database, monkeypatch):
    """The import has the upload's deadline (nothing kept past it), and its transaction, as a
    forget's, a statement and a lock timeout: a wait on the reader's history lock ends, and so
    would a slow statement."""
    a = OwnerId(readers["a"])
    store = companion_history.HostedHistory(tenant_dsn, a)
    with pytest.raises(HistoryFileError) as late:
        store.import_parsed(poems(1_000), deadline=time.monotonic() - 1)
    assert late.value.code == "too_slow"
    assert rows(database, "SELECT 1 FROM history_entries WHERE owner_id=%s", a.value) == []

    monkeypatch.setattr(companion_history, "_LOCK_TIMEOUT", "100ms")
    with psycopg.connect(database) as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text || ':history', 59))",
                       (a.value,))
        started = time.monotonic()
        with pytest.raises(psycopg.errors.LockNotAvailable):
            store.import_parsed(poems(1))
        assert time.monotonic() - started < 2
        # Forgetting waits no longer (performance NEW-1).
        for entry in (None, str(uuid.uuid4())):
            with pytest.raises(psycopg.errors.LockNotAvailable):
                store.forget(entry)
        assert time.monotonic() - started < 4
    monkeypatch.setattr(companion_history, "_STATEMENT_TIMEOUT", "1ms")
    with pytest.raises(psycopg.errors.QueryCanceled):
        store.import_parsed(poems(20_000))
    assert rows(database, "SELECT 1 FROM history_entries WHERE owner_id=%s", a.value) == []


def library(count: int) -> ParsedHistory:
    return ParsedHistory("goodreads", tuple(
        {"title": f"Book {n}", "author": f"Ann Writer{n}", "isbn": None, "status": "read",
         "rating": None, "finished_on": None, "added_on": None, "review": None}
        for n in range(count)), ())


def passages(books: int, count: int) -> ParsedHistory:
    """``count`` highlights spread over the books of ``library(books)``."""
    return ParsedHistory("readwise", (), tuple(
        {"title": f"Book {n % books}", "author": f"Ann Writer{n % books}",
         "text": f"Passage {n} of a book.", "note": None, "location": None, "position": None,
         "made_at": None} for n in range(count)))


def test_a_second_large_file_is_stored_in_time_while_the_statistics_say_the_tables_are_empty(
        readers, tenant_dsn, database):
    """Performance NEW-1: with the planner's statistics taken while the tables were empty (a
    fresh deployment, or histories forgotten since), each new mark's foreign-key check read the
    reader's whole history, so a second large file (a library, then its highlights) was refused
    ``too_slow``, and forgetting everything was as slow. Autovacuum is held off so nothing
    freshens the statistics behind the test's back."""
    with psycopg.connect(database, autocommit=True) as admin:
        for table in ("history_entries", "history_marks"):
            admin.execute(f"ALTER TABLE {table} SET (autovacuum_enabled = false)")
        # Another reader's large history, forgotten: the tables are empty, their pages are not.
        admin.execute("INSERT INTO history_entries (owner_id, title_key, author_key, title,"
                      " search_text, sources, status) SELECT %s, 'gone ' || n, 'ann', 'Gone',"
                      " 'gone', ARRAY['goodreads'], 'read' FROM generate_series(1, 17000) AS n",
                      (readers["a"],))
        admin.execute("INSERT INTO history_marks (owner_id, entry_id, fingerprint, text, source)"
                      " SELECT owner_id, entry_id, md5(entry_id::text), 'Gone.', 'readwise'"
                      " FROM history_entries")
        admin.execute("DELETE FROM history_entries")
        admin.execute("ANALYZE history_entries")
        admin.execute("ANALYZE history_marks")
    store = companion_history.HostedHistory(tenant_dsn, OwnerId(readers["b"]))
    took = {}
    for name, parsed, counted, expected in (
            ("library", library(17_000), "books_added", 17_000),
            ("highlights", passages(17_000, 20_000), "highlights_added", 20_000)):
        started = time.monotonic()
        assert store.import_parsed(parsed, deadline=started + HOSTED_SECONDS)[counted] == expected
        took[name] = time.monotonic() - started
    started = time.monotonic()
    assert store.forget() == 17_000
    took["forget"] = time.monotonic() - started
    assert max(took.values()) < HOSTED_SECONDS / 2, took


def test_the_file_is_read_in_a_worker_process_that_is_recycled_killed_and_shut_down(
        history_app, readers, database, monkeypatch):
    """Lead's review item 2 / performance M1: the parse holds no GIL of the web process. A child
    that dies is ``unreadable`` and one that overruns is killed and ``too_slow``, never a 500, and
    the next file gets a fresh worker; the app's shutdown ends it."""
    monkeypatch.setattr(history_parsing, "_parse", history_children.whose)
    assert asyncio.run(_parsed_by(history_parsing)) != os.getpid()
    pool = history_parsing._pool
    assert (pool._max_workers, pool._mp_context.get_start_method(), pool._max_tasks_per_child) == (
        1, "spawn", history_parsing._TASKS_PER_WORKER)

    monkeypatch.setattr(history_parsing, "_parse", history_children.crash)
    assert refusal_of(upload(history_app, "a", GOODREADS)) == (422, "unreadable")
    monkeypatch.setattr(history_parsing, "_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(hosted_history, "HOSTED_SECONDS", 0.5)
    monkeypatch.setattr(history_parsing, "_parse", history_children.hang)
    started = time.monotonic()
    assert refusal_of(upload(history_app, "a", GOODREADS)) == (422, "too_slow")
    assert time.monotonic() - started < 5
    hung = history_parsing._pool
    assert hung is None
    monkeypatch.undo()
    fresh_limits_now()
    assert upload(history_app, "a", GOODREADS).json()["books_added"] == 2
    assert rows(database, "SELECT count(*) AS n FROM history_entries WHERE owner_id=%s",
                readers["a"])[0]["n"] == 2
    child = next(iter(history_parsing._pool._processes.values()))
    history_app[0].__exit__(None, None, None)            # the app shuts down
    assert history_parsing._pool is None
    child.join(5)
    assert not child.is_alive()


async def _parsed_by(parsing) -> int:
    try:
        return int((await parsing.parse_apart(b"x", max_rows=1,
                                              deadline=time.monotonic() + 30)).source)
    except HistoryFileError:
        raise AssertionError("the stand-in's answer did not come back") from None


def refusal_of(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def fresh_limits_now() -> None:
    hosted_history._importing.clear()
    hosted_history._reading.clear()
    hosted_history._started.clear()


def test_files_queued_behind_a_stuck_one_are_told_to_try_again(monkeypatch):
    """Security N1 / code N-R1: killing one reader's stuck child failed the files queued behind
    it as unreadable, and one still waiting for the call queue came out as a bare
    ``CancelledError``. Each is ``history_busy`` (503, try again); the stuck one is too_slow."""
    monkeypatch.setattr(history_parsing, "_parse", history_children.stuck_or_whose)
    monkeypatch.setattr(history_parsing, "_GRACE_SECONDS", 0.2)

    async def three():
        soon, later = time.monotonic() + 0.5, time.monotonic() + 30
        return await asyncio.gather(
            *(history_parsing.parse_apart(blob, max_rows=1, deadline=deadline)
              for blob, deadline in ((b"stuck", soon), (b"next", later), (b"last", later))),
            return_exceptions=True)

    try:
        answers = asyncio.run(three())
        assert [(type(answer).__name__, getattr(answer, "code", None)) for answer in answers] == [
            ("HistoryFileError", "too_slow"), ("HistoryFileError", "history_busy"),
            ("HistoryFileError", "history_busy")]
        assert history_parsing._pool is None
        assert asyncio.run(_parsed_by(history_parsing)) != os.getpid()   # a fresh worker
    finally:
        history_parsing.shut_down()


def test_the_worker_keeps_the_uploads_deadline(monkeypatch):
    """The child reads the clock the web process set the deadline by."""
    many = ("Title,Author\n" + "".join(f"Book {n},Author {n}\n" for n in range(20_000))).encode()
    with pytest.raises(HistoryFileError) as late:
        asyncio.run(history_parsing.parse_apart(many, max_rows=25_000,
                                                deadline=time.monotonic() - 1))
    assert late.value.code == "too_slow"
    history_parsing.shut_down()


def test_a_review_left_out_for_room_is_counted_and_lists_skip_counting_marks(
        history_app, readers, tenant_dsn, monkeypatch):
    """Code review nits: a review dropped because the reader's 64 MiB was full was not counted in
    ``skipped``; ``list()`` (home chat, profile) counted every entry's marks, which neither reads;
    a page counted the marks of every entry it skipped. Counts on a page stay right."""
    monkeypatch.setattr(companion_history, "MAX_STORED_BYTES", 10)
    answer = upload(history_app, "a", "Title,Author,My Review\nWalden,Thoreau,Far too long a review\n")
    assert (answer.json()["books_added"], answer.json()["skipped"]) == (1, 1)
    monkeypatch.undo()
    fresh_limits_now()
    assert upload(history_app, "a", CLIPPINGS).json()["highlights_added"] == 1
    store = companion_history.HostedHistory(tenant_dsn, OwnerId(readers["a"]))
    assert {entry["highlights"] for entry in store.list()[1]} == {None}
    whole = store.page(limit=100)["entries"]
    assert sorted(entry["highlights"] for entry in whole) == [0, 1]
    assert [entry["id"] for entry in store.page(offset=1, limit=1)["entries"]] == [whole[1]["id"]]
    assert store.page(offset=1, limit=1)["entries"][0]["highlights"] == whole[1]["highlights"]


# ---- a title's highlights in pages (ADR 0059 addendum, 2026-12-10): the contract in
# tests/history_paging.py, which local mode passes too ---------------------------------------------

def reader_a(history_app):
    def get(path):
        return call(history_app, "a", "GET", path)

    def sent(text):
        return upload(history_app, "a", text)
    return get, sent


def test_without_marks_limit_a_title_is_answered_byte_for_byte_as_before_pages(history_app):
    entry_id, body = history_paging.old_form(*reader_a(history_app))
    assert body.decode() == history_paging.OLD_FORM_ANSWER.format(entry_id=entry_id)


def test_following_next_walks_a_titles_marks_in_the_old_lists_order(history_app):
    get, sent = reader_a(history_app)
    history_paging.the_walk_returns_the_full_list(get, sent)
    entry = history_paging.entry_titled(get)["id"]
    following = get(f"/api/history/{entry}?marks_limit=1").json()["marks_next"]
    assert get(f"/api/history/{entry}/marks?after={following}").headers["cache-control"] == (
        "private, no-store")


def test_a_title_with_no_marks_opens_with_no_next(history_app):
    history_paging.a_title_with_no_marks_has_no_next(*reader_a(history_app))


def test_a_malformed_cursor_is_refused_and_one_from_elsewhere_is_unknown(history_app):
    history_paging.refusals(*reader_a(history_app))


def test_an_import_or_a_forget_between_pages(history_app):
    history_paging.changes_during_a_walk(
        *reader_a(history_app),
        lambda entry_id: call(history_app, "a", "DELETE", f"/api/history/{entry_id}"))


def test_after_a_first_import_a_cursor_is_found_by_one_probe_of_the_fingerprint_index(
        history_app, readers, database):
    """Performance R2-N1: before autovacuum had analyzed history_marks, a page's cursor read the
    title's marks with the fingerprint as a filter. The import's refresh now covers the marks
    (migration 0056), so right after a reader's first import the anchor is a unique probe."""
    get, sent = reader_a(history_app)
    sent(history_paging.readwise([(f"Passage {number}", None, number) for number in range(400)]))
    entry = history_paging.entry_titled(get)["id"]
    following = get(f"/api/history/{entry}?marks_limit=50").json()["marks_next"]
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT reltuples FROM pg_class WHERE oid = 'history_marks'::regclass"
                            ).fetchone()[0] >= 400
        plan = conn.execute(
            "EXPLAIN (FORMAT JSON) SELECT mark.entry_id, mark.position, mark.mark_id"
            " FROM history_entries AS entry JOIN history_marks AS mark"
            "   ON (mark.owner_id, mark.entry_id) = (entry.owner_id, entry.entry_id)"
            " WHERE entry.owner_id = %s AND entry.public_id = %s AND mark.owner_id = %s"
            "   AND mark.fingerprint = %s",
            (readers["a"], entry, readers["a"], following[2:])).fetchone()[0]
    assert "history_marks_owner_id_entry_id_fingerprint_key" in json.dumps(plan)


def test_naming_the_readers_copy_answers_the_lists_entry(history_app):
    def link(entry_id):
        book = call(history_app, "a", "POST", "/api/books",
                    files={"file": ("mine.epub", made_up_book(), EPUB_MEDIA_TYPE)}).json()["id"]
        return call(history_app, "a", "PUT", f"/api/history/{entry_id}/book",
                    json={"book_id": book})
    history_paging.linking_answers_the_lists_entry(*reader_a(history_app), link)
