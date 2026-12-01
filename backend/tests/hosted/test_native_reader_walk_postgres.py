"""A first app build's whole day with a bearer session, on real PostgreSQL (ADR 0047).

The apps' sign-in, then every route a first build uses, in the order an app uses them, with the
iPhone's bearer token only (no cookie, no CSRF token): the launch configuration and the session,
consent, the shelf, adding a book and downloading it, the place, the read map and its pages,
highlights, notes and bookmarks, how the page looks, search, the chat in a book and at home, the
cast and the story so far, the plan, the copy of one's data, signing out, and deleting the
account. The real sign-in role and routes, a tenant role under RLS, the stand-in sign-in service,
stand-in writer and Jev. The break it catches: any of these routes built for the browser alone
(cookie-only by accident, a CSRF token demanded of an app, an answer that only a browser can
use), so a first build would fail where the web works.
"""

from __future__ import annotations

import io
import uuid
import zipfile

import psycopg
import pytest

from app.hosted.storage import EPUB_MEDIA_TYPE
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted.test_background_by_state_postgres import pay
from tests.hosted.test_companion_recollections_postgres import HomeModels
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    CHAT,
    QUESTION,
    events_of,
    restore_caps,
)
from tests.hosted import test_native_auth_postgres as native_gate
from tests.hosted.test_native_auth_postgres import App, Native

pytestmark = pytest.mark.postgres

admin_dsn = native_gate.admin_dsn
database = native_gate.database
roles = native_gate.roles

line, lamp_book, page = read_map_gate.line, read_map_gate.lamp_book, read_map_gate.page
# The chat, chapter notes and recollections on, as on the live server.
SERVER = {**CHAT, "reader_page_context": True, "reader_read_map": True,
          "reader_story_notes": True, "reader_recollections": True}
SUBJECT = "google-oauth2|made-up-walker"


@pytest.fixture()
def server(database: str, roles, tmp_path):
    app = App(database, roles, tmp_path, **SERVER)
    with app.client():
        yield app


def ok(response, status: int = 200):
    assert response.status_code == status, (response.request.method, response.request.url.path,
                                            response.status_code, response.text[:300])
    return response


def test_an_app_build_uses_every_route_it_needs_with_its_bearer_token_alone(
        server: App, monkeypatch) -> None:
    server.web(SUBJECT)                              # the account exists, made on the web
    phone = Native(server)
    ok(phone.sign_in(SUBJECT))
    assert not phone.client.cookies                  # the app never holds a cookie
    owner = uuid.UUID(ok(phone.request("GET", "/api/auth/session")).json()["user"]["id"])
    models = HomeModels(server.app.state.platform_client, monkeypatch, reply=line(1, 2))

    # Launch: configuration (no session needed), the session, consent, the plan.
    config = ok(phone.client.get("/api/client/config", headers={"X-Mothli-Client": phone.header}))
    assert config.json()["max_upload_bytes"] > 0
    session = ok(phone.request("GET", "/api/auth/session")).json()
    assert (session["client_kind"], session["chat"]) == ("ios", True)
    assert session["ai_consent"] == {"required_version": 1, "granted_version": None,
                                     "decision": None}
    assert ok(phone.request("GET", "/api/consent/ai")).json()["processors"]
    ok(phone.request("PUT", "/api/consent/ai", json={"version": 1, "decision": "granted"}))
    pay(server.database, owner, "gift")
    assert ok(phone.request("GET", "/api/billing/plan")).json()
    ok(phone.request("GET", "/api/limits"))

    # The shelf: add a book, list it, open it, download it.
    blob = lamp_book()
    book = ok(phone.request("POST", "/api/books",
                            files={"file": ("lamp.epub", blob, EPUB_MEDIA_TYPE)}), 201).json()["id"]
    assert [item["id"] for item in ok(phone.request("GET", "/api/books")).json()] == [book]
    ok(phone.request("GET", f"/api/books/{book}"))
    assert ok(phone.request("GET", f"/api/books/{book}/manifest")).json()
    assert phone.request("GET", f"/api/books/{book}/cover").status_code in (200, 404)
    download = ok(phone.request("GET", f"/api/books/{book}/epub"))
    assert download.content == blob
    assert download.headers["content-type"].startswith(EPUB_MEDIA_TYPE)

    # The place, two devices' worth of it, and how the page looks.
    ok(phone.request("PUT", f"/api/books/{book}/position", json={
        "cfi": "epubcfi(/6/2)", "offset": 1, "completed_chapter": 0, "position_epoch": 0,
        "base_version": 0, "client_id": phone.device, "client_sequence": 1}))
    assert ok(phone.request("GET", f"/api/books/{book}/position")).json()
    looks = {"font_size": "large", "line_height": "relaxed", "measure": "narrow",
             "theme": "night", "margins": "generous", "typeface": "sans"}
    ok(phone.request("PUT", f"/api/books/{book}/preferences", json=looks))
    assert ok(phone.request("GET", f"/api/books/{book}/preferences")).json()["theme"] == "night"

    # The read map: a page, the frontier both ways, whole chapters, the map.
    ok(phone.request("PUT", f"/api/books/{book}/read-page", json=page(1, 1, 30)))
    point = ok(phone.request("GET", f"/api/books/{book}/read-frontier")).json()
    ok(phone.request("PUT", f"/api/books/{book}/read-frontier", json=page(1, 30, 31)["end"]))
    ok(phone.request("PUT", f"/api/books/{book}/read-chapters", json={"atoms": [1], "read": True}))
    point = ok(phone.request("GET", f"/api/books/{book}/read-frontier")).json()
    assert ok(phone.request("GET", f"/api/books/{book}/read-map")).json()["chapters"]
    assert ok(phone.request("GET", f"/api/books/{book}/search", params={"q": "lamp"})).json()

    # Highlights, notes and bookmarks.
    anchor = {"cfi": "epubcfi(/6/2!/4/2,/1:0,/1:4)", "atom": 1}
    mark = ok(phone.request("POST", f"/api/books/{book}/highlights",
                            json={"anchor": anchor, "selected_text": "Mara"}), 201).json()["id"]
    ok(phone.request("POST", f"/api/books/{book}/annotations",
                     json={"anchor": anchor, "body": "A made-up note."}), 201)
    ok(phone.request("POST", f"/api/books/{book}/bookmarks",
                     json={"anchor": anchor, "label": "Here"}), 201)
    ok(phone.request("PATCH", f"/api/books/{book}/highlights/{mark}", json={"color": "blue"}))
    assert len(ok(phone.request("GET", f"/api/books/{book}/marks")).json()["marks"]) == 3
    ok(phone.request("GET", f"/api/books/{book}/marks/export"))
    ok(phone.request("DELETE", f"/api/books/{book}/highlights/{mark}"), 204)

    # Mothli: the chat in the book (streamed), at home, what was said, the cast, the story so far.
    for path, body in ((f"/api/books/{book}/ask/stream",
                        {"question": QUESTION, "read_frontier": point}),
                       ("/api/reader/ask/stream", {"question": "Who is Mara?"})):
        streamed = ok(phone.request("POST", path, json=body))
        assert streamed.headers["content-type"].startswith("text/event-stream")
        assert streamed.headers["x-accel-buffering"] == "no"
        assert events_of(streamed)[-1]["type"] == "done", path
    assert models.writes >= 2
    assert ok(phone.request("GET", f"/api/books/{book}/conversation")).json()["turns"]
    ok(phone.request("GET", "/api/reader/conversation"))
    for view in ("graph", "notes", "ingest"):
        ok(phone.request("GET", f"/api/books/{book}/{view}"))
    ok(phone.request("GET", "/api/reader/profile"))
    ok(phone.request("GET", "/api/reader/recollections"))
    ok(phone.request("DELETE", f"/api/books/{book}/conversation"), 204)

    # The copy of one's data, as a file the app saves.
    copy = ok(phone.request("GET", "/api/account/export"))
    assert copy.headers["content-type"] == "application/zip"
    assert "attachment" in copy.headers["content-disposition"]
    assert "shelf.json" in zipfile.ZipFile(io.BytesIO(copy.content)).namelist()

    # Signing out ends this session only; signing in again and deleting the account work too.
    ok(phone.request("POST", "/api/auth/logout"), 204)
    assert phone.request("GET", "/api/auth/session").status_code == 401
    ok(phone.sign_in(SUBJECT, step_up=True))
    ok(phone.request("DELETE", f"/api/books/{book}"), 204)
    deleted = ok(phone.request("POST", "/api/account/delete")).json()
    assert deleted["erase_after"]
    with psycopg.connect(server.database) as conn:
        assert conn.execute("SELECT status FROM users WHERE id = %s",
                            (owner,)).fetchone()[0] == "deleting"
