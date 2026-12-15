"""``POST /api/books`` in hosted mode against real PostgreSQL: the session and its limits are
checked before the body is read (security review R2W-2), every answer is the one the web and the
apps had before, when FastAPI parsed the body itself, and a reader uploads one book at a time,
the process reads at most ``MAX_BOOK_READS`` at once.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime

import anyio
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from app.hosted.storage import EPUB_MEDIA_TYPE
from app.hosted.tenant import api as tenant_api
from app.main import create_app
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_history_routes_postgres as history_routes
from tests.hosted.test_free_library_postgres import made_up_book
from tests.hosted.test_history_routes_postgres import call, sent_in_chunks
from tests.hosted.test_tenant_postgres import UnusedOIDCClient
from tests.api._epub import epub_ncx

pytestmark = pytest.mark.postgres

admin_dsn = history_routes.admin_dsn
database = history_routes.database
tenant_dsn = history_routes.tenant_dsn
readers = history_routes.readers
history_app = history_routes.history_app

BOOK = ("mine.epub", None, EPUB_MEDIA_TYPE)
SMALL = 256 * 1024
TOO_LARGE = {"detail": "EPUB upload exceeds the configured size limit"}
IN_PROGRESS = {"detail": {"code": "upload_in_progress",
                          "message": tenant_api.UPLOAD_REFUSALS["upload_in_progress"]}}
BUSY = {"detail": {"code": "uploads_busy", "message": tenant_api.UPLOAD_REFUSALS["uploads_busy"]}}


def released() -> bool:
    """No upload holds a place, the reader's or the process's."""
    return not tenant_api._uploading and not tenant_api._reading_books


@pytest.fixture(autouse=True)
def places_released():
    yield
    assert released()


@pytest.fixture()
def reads(monkeypatch) -> list:
    """Every read of an uploaded file into memory, by its size argument."""
    read, sizes = UploadFile.read, []

    async def counted(self, size=-1):
        sizes.append(size)
        return await read(self, size)
    monkeypatch.setattr(UploadFile, "read", counted)
    return sizes


def in_background(work):
    """``work()`` in a thread; its answer is in the list once the thread has ended."""
    answers = []
    thread = threading.Thread(target=lambda: answers.append(work()), daemon=True)
    thread.start()
    return thread, answers


def once(condition) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "never happened"
        time.sleep(0.01)


def epub_in_chunks(app, label, blob, hold=None):
    return sent_in_chunks(app, label, blob, path="/api/books", media_type=EPUB_MEDIA_TYPE,
                          hold=hold)


@pytest.fixture()
def small_app(tenant_dsn: str, readers: dict, tmp_path):
    """``history_app`` with books limited to 256 KiB, so going past the limit is quick."""
    tokens, sessions = read_map_gate.signed_in(readers)
    app = create_app(
        read_map_gate.hosted_settings(tenant_dsn, tmp_path / "objects",
                                      epub_max_upload_bytes=SMALL),
        auth_repository=sessions, oidc_client=UnusedOIDCClient(),
        auth_clock=lambda: datetime(2026, 7, 16, 12, tzinfo=UTC))
    with TestClient(app, base_url="https://reader.example") as client:
        yield client, tokens, app


def test_an_unauthenticated_book_upload_reads_none_of_the_body(history_app):
    """Security R2W-2: FastAPI parsed the multipart body, up to 128 MiB of it, before the
    route's session dependency ran. Now nothing of it is read for a refusal."""
    status, said, pulled = sent_in_chunks(history_app, None, b"x" * (2 * 1024 * 1024),
                                          path="/api/books", media_type=EPUB_MEDIA_TYPE)
    assert (status, said, pulled) == (401, {"detail": "Authentication required"}, 0)


def test_a_book_past_the_limit_is_stopped_where_it_passes_it(small_app):
    """A chunked body names no size, so only the count of what is read can stop it: for a reader
    let in, the reading stops just past the limit and is answered as the size check answers a
    body whose Content-Length is past it."""
    status, said, pulled = sent_in_chunks(small_app, "a", b"x" * (4 * SMALL),
                                          path="/api/books", media_type=EPUB_MEDIA_TYPE)
    assert (status, said) == (413, TOO_LARGE)
    assert pulled <= SMALL // 65_536 + 2
    answer = call(small_app, "a", "POST", "/api/books",
                  files={"file": ("mine.epub", b"x" * (2 * SMALL), EPUB_MEDIA_TYPE)})
    assert (answer.status_code, answer.json()) == (413, TOO_LARGE)


# What FastAPI answered when it parsed the body itself, for a form with no file part.
MISSING = [{"type": "missing", "loc": ["body", "file"], "msg": "Field required", "input": None}]


# Each answer as it was before R2W-2 (recorded by this test on the code before it).
@pytest.mark.parametrize(("send", "status", "detail"), [
    ({"files": {"other": BOOK}}, 422, MISSING),
    ({"data": {"file": "words"}}, 422, [{
        "type": "value_error", "loc": ["body", "file"],
        "msg": "Value error, Expected UploadFile, received: <class 'str'>", "input": "words",
        "ctx": {"error": {}}}]),
    ({"files": {"file": BOOK}, "data": {"note": "x"}}, 422,
     "upload accepts exactly one server-addressed EPUB file"),
    ({"files": [("file", BOOK), ("file", BOOK)]}, 422,
     "upload accepts exactly one server-addressed EPUB file"),
    ({"files": {"file": ("mine.epub", None, "application/zip")}}, 415,
     "EPUB upload must use application/epub+zip"),
    ({"files": {"file": ("mine.epub", b"", EPUB_MEDIA_TYPE)}}, 422, "empty upload"),
    ({"files": {"file": ("mine.epub", b"not a zip", EPUB_MEDIA_TYPE)}}, 422,
     "not a readable EPUB: EpubSafetyError"),
    # An EPUB with nothing but a contents page (ADR 0062 moved this check into ``segment_epub``).
    ({"files": {"file": ("mine.epub", epub_ncx([("c1.xhtml", "Contents", "Contents", "")]),
                         EPUB_MEDIA_TYPE)}}, 422, "no body chapters detected in this EPUB"),
    ({"content": b"--x\r\nbroken", "headers": {"Content-Type": "multipart/form-data; boundary=x"}},
     422, MISSING),
    ({"json": {"file": "x"}}, 422, MISSING),
])
def test_a_book_upload_is_answered_as_before(history_app, send, status, detail):
    send = dict(send)
    if "files" in send:
        files = send["files"].items() if isinstance(send["files"], dict) else send["files"]
        send["files"] = [(name, (filename, made_up_book() if blob is None else blob, kind))
                         for name, (filename, blob, kind) in files]
    answer = call(history_app, "a", "POST", "/api/books", **send)
    assert (answer.status_code, answer.json()) == (status, {"detail": detail})


def test_a_book_upload_is_stored_and_answered_as_before(history_app):
    answer = call(history_app, "a", "POST", "/api/books",
                  files={"file": ("A Made Up Book.epub", made_up_book(), EPUB_MEDIA_TYPE)})
    assert answer.status_code == 201
    assert sorted(answer.json()) == ["atoms", "author", "book_id", "book_type", "bookmark",
                                     "content_language", "created_at", "id", "mode",
                                     "position_epoch", "title"]


def test_a_readers_second_upload_at_once_is_refused_before_any_of_it_is_read(history_app, reads):
    """A book is read whole into memory, up to 128 MiB: one reader's uploads at once would each
    hold that much. The second is refused before its body is read, as the history upload's is;
    another reader's goes ahead."""
    arriving = threading.Event()
    first, answers = in_background(lambda: epub_in_chunks(
        history_app, "a", made_up_book("FIRST"), hold=arriving))
    once(lambda: tenant_api._uploading)
    assert epub_in_chunks(history_app, "a", made_up_book("SECOND")) == (429, IN_PROGRESS, 0)
    answer = call(history_app, "a", "POST", "/api/books",
                  files={"file": ("mine.epub", made_up_book("SECOND"), EPUB_MEDIA_TYPE)})
    assert (answer.status_code, answer.json(), answer.headers["retry-after"]) == (
        429, IN_PROGRESS, "5")
    assert epub_in_chunks(history_app, "b", made_up_book("OTHER"))[0] == 201
    assert len(reads) == 1                                    # reader b's
    arriving.set()
    first.join(10)
    assert answers[0][0] == 201 and len(reads) == 2 and released()
    assert epub_in_chunks(history_app, "a", made_up_book("THIRD"))[0] == 201


def test_the_process_reads_at_most_max_book_reads_books_at_once(history_app, reads, monkeypatch):
    """A file that has arrived while the process's places are taken is refused unread: it stays
    on disk until the form is closed. The place is taken only once the file has arrived."""
    monkeypatch.setattr(tenant_api, "MAX_BOOK_READS", 1)
    storing, store = threading.Event(), tenant_api.store_epub

    async def held(*args, **kwargs):
        await anyio.to_thread.run_sync(storing.wait, 10)
        return await store(*args, **kwargs)
    monkeypatch.setattr(tenant_api, "store_epub", held)
    first, answers = in_background(lambda: epub_in_chunks(history_app, "a", made_up_book("A")))
    once(lambda: tenant_api._reading_books)
    status, said, _pulled = epub_in_chunks(history_app, "b", made_up_book("B"))
    assert (status, said, len(reads)) == (429, BUSY, 1)
    assert len(tenant_api._uploading) == 1                    # b's own place went with it
    # A 429, never a 503: the apps already released take a 503 here for a server out of reach.
    answer = call(history_app, "b", "POST", "/api/books",
                  files={"file": ("mine.epub", made_up_book("B"), EPUB_MEDIA_TYPE)})
    assert (answer.status_code, answer.json(), answer.headers["retry-after"], len(reads)) == (
        429, BUSY, "60", 1)
    storing.set()
    first.join(10)
    assert answers[0][0] == 201 and released()
    assert epub_in_chunks(history_app, "b", made_up_book("B"))[0] == 201


def test_a_failure_while_storing_gives_both_places_back(history_app, monkeypatch):
    """Success, each refusal and a 413 give them back (``places_released``, after every test
    here); so does an error no one foresaw."""
    async def broken(*args, **kwargs):
        assert tenant_api._uploading and tenant_api._reading_books
        raise RuntimeError("storage broke")
    monkeypatch.setattr(tenant_api, "store_epub", broken)
    with pytest.raises(RuntimeError, match="storage broke"):
        call(history_app, "a", "POST", "/api/books",
             files={"file": ("mine.epub", made_up_book(), EPUB_MEDIA_TYPE)})
