"""``POST /api/books`` in hosted mode against real PostgreSQL: the session and its limits are
checked before the body is read (security review R2W-2), and every answer is the one the web and
the apps had before, when FastAPI parsed the body itself.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.hosted.storage import EPUB_MEDIA_TYPE
from app.main import create_app
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_history_routes_postgres as history_routes
from tests.hosted.test_free_library_postgres import made_up_book
from tests.hosted.test_history_routes_postgres import call, sent_in_chunks
from tests.hosted.test_tenant_postgres import UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = history_routes.admin_dsn
database = history_routes.database
tenant_dsn = history_routes.tenant_dsn
readers = history_routes.readers
history_app = history_routes.history_app

BOOK = ("mine.epub", None, EPUB_MEDIA_TYPE)
SMALL = 256 * 1024
TOO_LARGE = {"detail": "EPUB upload exceeds the configured size limit"}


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
