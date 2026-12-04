"""AI consent (ADR 0047, migration 0046) on real PostgreSQL, through the hosted HTTP app on the
RLS-enforced tenant role and the worker on a role granted exactly the reviewed lists.

Each reader is signed in twice, on the web (the cookie and its CSRF token) and in the iPhone app
(a bearer token), through a stand-in sign-in service, so one account is seen from both clients.
Proven here: the routes read, give and withdraw an answer, keep every answer with where it was
given, and keep one reader's answers from every other; an app's request to Mothli without a yes
is told so (403) before the plan is read (402), on every gated route, while the web is unchanged
until it asks too; raising the version asks again; a "no" stops background work at once, at the
claim and at the queue, whichever device asked; the copy of a reader's data holds their answers.
Stand-in writer and Jev only: no model is called and nothing is paid.
"""

from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.hosted import consent
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.hosted.auth.models import Principal
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.storage import EPUB_MEDIA_TYPE
from app.hosted.tenant.api import AIConsentOut
from app.hosted.tenant.models import OwnerId
from app.main import create_app
from tests.hosted import test_companion_notes_postgres as notes_gate
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_jobs_postgres as jobs_gate
from tests.hosted.test_background_by_state_postgres import pay
from tests.hosted.test_companion_notes_postgres import NotesModels
from tests.hosted.test_companion_recollections_postgres import HomeModels
from tests.hosted.test_companion_stream_postgres import (  # noqa: F401  (autouse fixture)
    CHAT,
    QUESTION,
    events_of,
    restore_caps,
)
from tests.hosted.test_mothli_gate_postgres import PAST_THE_GATE, requests_for
from tests.hosted.test_tenant_postgres import UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
# New readers: neither pays until a test says so.
readers = read_map_gate.new_readers
worker_dsn = jobs_gate.worker_dsn
line, lamp_book = read_map_gate.line, read_map_gate.lamp_book

NOW = datetime(2026, 7, 16, 12, tzinfo=UTC)
IOS = "platform=ios; version=1.0.0; build=1"
NATIVE = {"oidc_native_client_id": "made-up-native-client",
          "native_attempt_key": base64.b64encode(b"c" * 32).decode("ascii")}
# Chapter notes and story memory on, so a finished chapter asks for both.
BOTH = {"reader_story_notes": True, "hosted_story_memory": True}


def refused(version: int = 1) -> dict:
    return {"detail": {"code": "ai_consent_required", "version": version}}


def plan_refused() -> dict:
    return {"detail": {"code": "mothli_plan", "why": None}}


@pytest.fixture(autouse=True)
def restore_policy():
    """A test that sets the worker's consent settings puts them back."""
    before = consent.consent_policy()
    yield
    consent.set_consent_policy(required_version=before.required_version,
                               required_on_web=before.required_on_web)


class Sessions:
    """A stand-in sign-in service: each reader has a web session and an iPhone session, found
    only for the kinds asked for, as the real repository finds them."""

    def __init__(self, owners: dict) -> None:
        self.rows: dict[bytes, Principal] = {}
        self.tokens: dict[str, tuple[str, str, str]] = {}
        for label, owner in owners.items():
            web, csrf, ios = new_token(), new_token(), new_token()
            self.tokens[label] = (web, csrf, ios)
            for token, kind in ((web, "web"), (ios, "ios")):
                self.rows[digest_token(token)] = Principal(
                    owner_id=owner, session_id=uuid.uuid4(), display_name=f"Reader {label}",
                    email=None, csrf_digest=digest_token(csrf),
                    expires_at=NOW + timedelta(days=1), client_kind=kind,
                    authenticated_at=NOW - timedelta(minutes=1) if kind == "ios" else None)

    async def check_runtime_role(self) -> None:
        return None

    # ADR 0057: every hosted account's session carries its notices and setting.
    async def auto_link(self, *, owner_id):
        return "unasked", None

    async def notices(self, *, owner_id, session_id=None, identity_id=None):
        return []

    async def account_methods(self, *, owner_id, methods=frozenset()):
        return ["google"]

    async def remove_expired_links(self, **_unused):
        return 0

    async def session_ended_reason(self, **_unused):
        return None

    async def authenticate_session(self, *, session_digest, now, idle_ttl, client_kinds=("web",)):
        principal = self.rows.get(session_digest)
        return principal if principal is not None and principal.client_kind in client_kinds else None

    async def account_joined(self, *, owner_id):
        return datetime(2026, 7, 1, 9, tzinfo=UTC)


class Person:
    """One reader, on the web and in the app (which never sends a cookie)."""

    def __init__(self, app, sessions: Sessions, label: str, owner: uuid.UUID) -> None:
        web, self.csrf, self.token = sessions.tokens[label]
        self.owner = owner
        self.browser = TestClient(app, base_url="https://reader.example")
        self.browser.cookies.set(SESSION_COOKIE, web, domain="reader.example", path="/")
        self.browser.cookies.set(CSRF_COOKIE, self.csrf, domain="reader.example", path="/")
        self.phone = TestClient(app, base_url="https://reader.example")

    def on_web(self, method: str, path: str, body=None, **kwargs):
        return self.browser.request(method, path, json=body,
                                    headers={CSRF_HEADER: self.csrf}, **kwargs)

    def in_app(self, method: str, path: str, body=None, **kwargs):
        return self.phone.request(method, path, json=body, headers={
            "Authorization": "Bearer mth_" + self.token, "X-Mothli-Client": IOS}, **kwargs)

    def answer(self, decision: str, version: int = 1, *, on_web: bool = False) -> dict:
        send = self.on_web if on_web else self.in_app
        response = send("PUT", "/api/consent/ai", {"version": version, "decision": decision})
        assert response.status_code == 200, response.text
        return response.json()

    def shelve(self, *, in_app: bool = False) -> str:
        """The lamp book, uploaded on the web, with part 1 marked read on the web (or in the
        app)."""
        posted = self.browser.post(
            "/api/books", files={"file": ("lamp.epub", lamp_book(), EPUB_MEDIA_TYPE)},
            headers={CSRF_HEADER: self.csrf})
        assert posted.status_code == 201, posted.text
        book = posted.json()["id"]
        self.mark(book, [1], in_app=in_app)
        return book

    def mark(self, book: str, atoms: list[int], *, in_app: bool = False) -> None:
        send = self.in_app if in_app else self.on_web
        response = send("PUT", f"/api/books/{book}/read-chapters", {"atoms": atoms, "read": True})
        assert response.status_code == 200, response.text

    def point(self, book: str) -> dict:
        response = self.on_web("GET", f"/api/books/{book}/read-frontier")
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture()
def make(tenant_dsn: str, readers: dict, tmp_path):
    """The hosted app with the chat on and native sign-in configured, and any settings given;
    each reader as a ``Person``."""
    with ExitStack() as stack:
        def build(**overrides):
            sessions = Sessions(readers)
            app = create_app(
                read_map_gate.hosted_settings(tenant_dsn, tmp_path / "objects",
                                              **{**CHAT, **NATIVE, **overrides}),
                auth_repository=sessions, oidc_client=UnusedOIDCClient(),
                auth_clock=lambda: NOW)
            stack.enter_context(TestClient(app, base_url="https://reader.example"))
            return app, {label: Person(app, sessions, label, owner)
                         for label, owner in readers.items()}

        yield build


def rows(dsn: str, query: str, *params) -> list[dict]:
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


def answers_of(dsn: str, owner: uuid.UUID) -> list[tuple]:
    return [(row["decision"], row["consent_version"], row["client_kind"]) for row in rows(
        dsn, "SELECT * FROM ai_consents WHERE owner_id=%s ORDER BY seq", owner)]


def jobs_of(dsn: str, owner: uuid.UUID) -> list[tuple[str, str]]:
    return sorted((row["kind"], row["state"]) for row in rows(
        dsn, "SELECT kind, state FROM jobs WHERE owner_id=%s", owner))


def statuses(person: Person, book: str, point: dict, *, in_app: bool) -> list:
    send = person.in_app if in_app else person.on_web
    found = []
    for method, path, body in requests_for(None, book, point):
        response = send(method, path, body)
        found.append((response.status_code, response.json() if response.status_code >= 400
                      else None))
    return found


# ---- the routes --------------------------------------------------------------------------------------

def test_the_routes_read_give_and_withdraw_an_answer_and_keep_every_one(
        make, readers, database, tenant_dsn) -> None:
    """The break it catches: an answer not kept, kept twice, kept without where it was given or
    against a version never asked about; a "no" from the web not holding for the app; the
    companies named by anything but the server's settings; a cookie write without its CSRF
    token; an audit line missing or carrying anything but the kind of client; or a reader's own
    session able to change or remove an answer."""
    _app, people = make()
    a = people["a"]
    first = a.in_app("GET", "/api/consent/ai")
    assert first.status_code == 200 and "no-store" in first.headers["cache-control"]
    assert first.json() == {
        "required_version": 1, "current": None,
        "processors": [
            {"name": "OpenAI", "role": "writer",
             "does": "Its AI model writes Mothli’s replies and notes."},
            {"name": "TypeSafe", "role": "checker",
             "does": "Checks every sentence Mothli writes against what you have read, before "
                     "you see it."}]}
    assert a.in_app("GET", "/api/auth/session").json()["ai_consent"] == {
        "required_version": 1, "granted_version": None, "decision": None}

    given = a.answer("granted")
    # The answers are exactly what the API document says they are (the apps' generated types).
    for answer in (first.json(), given):
        assert AIConsentOut.model_validate(answer).model_dump(mode="json") == answer
    assert given["current"]["decision"] == "granted" and given["current"]["version"] == 1
    assert given["current"]["client_kind"] == "ios"
    assert a.answer("granted") == given                         # the same answer, kept once
    session = a.in_app("GET", "/api/auth/session").json()
    assert session["ai_consent"] == {"required_version": 1, "granted_version": 1,
                                     "decision": "granted"}
    assert session["client_kind"] == "ios"
    assert session["authenticated_at"] == (NOW - timedelta(minutes=1)).isoformat()

    # Withdrawn on the web: the account's answer, so the app sees it too.
    assert a.on_web("PUT", "/api/consent/ai", {"version": 1, "decision": "withdrawn"}
                    ).json()["current"]["client_kind"] == "web"
    assert a.in_app("GET", "/api/consent/ai").json()["current"]["decision"] == "withdrawn"

    # Refused: a cookie without its token, a version never asked about, anything not an answer.
    no_token = a.browser.put("/api/consent/ai", json={"version": 1, "decision": "granted"})
    assert (no_token.status_code, no_token.json()) == (403, {"detail": "CSRF validation failed"})
    for body in ({"version": 2, "decision": "granted"}, {"version": 0, "decision": "granted"},
                 {"version": 1, "decision": "maybe"}, {"version": "1", "decision": "granted"},
                 {"version": 1, "decision": "granted", "owner_id": str(a.owner)}, {}):
        assert a.in_app("PUT", "/api/consent/ai", body).status_code == 422, body

    assert answers_of(database, a.owner) == [("granted", 1, "ios"), ("withdrawn", 1, "web")]
    assert a.in_app("PUT", "/api/consent/ai", {"version": 2, "decision": "withdrawn"}).json() == {
        "detail": {"code": "ai_consent_version", "version": 1}}
    assert [(row["action"], row["target_kind"], row["target_id"], row["metadata"]) for row in rows(
        database, "SELECT * FROM audit_events WHERE owner_id=%s AND action LIKE 'consent.%%'"
                  " ORDER BY occurred_at, action", a.owner)] == [
        ("consent.grant", "ai_consent", None, {"reason_code": "ios"}),
        ("consent.withdraw", "ai_consent", None, {"reason_code": "web"})]

    # Append-only for the reader's own session: no row is ever changed or removed.
    with psycopg.connect(tenant_dsn) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, false)", (str(a.owner),))
        for statement in ("UPDATE ai_consents SET decision='granted'", "DELETE FROM ai_consents"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(statement)
    assert answers_of(database, a.owner) == [("granted", 1, "ios"), ("withdrawn", 1, "web")]


def test_a_yes_is_recorded_only_for_the_version_asked_about_now(make, readers, database) -> None:
    """The break it catches: an app holding an old consent text recording a yes to it (which
    unlocks nothing, yet answers 200, so the app may not ask again, and the history shows a yes
    given after that text was replaced); or a no or a withdrawal refused for being about an
    older text, or accepted for a text never shown."""
    _app, people = make(ai_consent_version=3)
    a = people["a"]
    stale = {"detail": {"code": "ai_consent_version", "version": 3}}
    for body in ({"version": 1, "decision": "granted"}, {"version": 2, "decision": "granted"},
                 {"version": 4, "decision": "granted"}, {"version": 4, "decision": "declined"},
                 {"version": 4, "decision": "withdrawn"}):
        response = a.in_app("PUT", "/api/consent/ai", body)
        assert (response.status_code, response.json()) == (422, stale), body
    assert answers_of(database, a.owner) == []
    assert a.answer("declined", version=1)["current"]["version"] == 1
    assert a.answer("withdrawn", version=2)["current"]["version"] == 2
    assert a.answer("granted", version=3)["current"]["decision"] == "granted"
    assert answers_of(database, a.owner) == [("declined", 1, "ios"), ("withdrawn", 2, "ios"),
                                             ("granted", 3, "ios")]


def test_one_readers_consent_is_never_read_or_written_for_another(
        make, readers, database, tenant_dsn) -> None:
    """The break it catches: one reader's answer read, counted or changed for another, by the
    routes, the session, or the tenant role with only row-level security between them."""
    _app, people = make()
    a, b = people["a"], people["b"]
    a.answer("granted")
    assert b.in_app("GET", "/api/consent/ai").json()["current"] is None
    assert b.in_app("GET", "/api/auth/session").json()["ai_consent"]["decision"] is None
    b.answer("declined", on_web=True)
    assert a.in_app("GET", "/api/consent/ai").json()["current"]["decision"] == "granted"
    assert answers_of(database, a.owner) == [("granted", 1, "ios")]
    assert answers_of(database, b.owner) == [("declined", 1, "web")]

    with psycopg.connect(tenant_dsn) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, false)", (str(b.owner),))
        assert conn.execute("SELECT owner_id FROM ai_consents").fetchall() == [(b.owner,)]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("INSERT INTO ai_consents (owner_id, consent_version, decision,"
                             " client_kind) VALUES (%s, 1, 'withdrawn', 'web')", (a.owner,))
    assert answers_of(database, a.owner) == [("granted", 1, "ios")]


def test_the_answer_that_holds_is_the_last_one_given_even_if_the_clock_ran_backwards(
        make, readers, database, worker_dsn, monkeypatch) -> None:
    """The break it catches: a withdrawal losing to an earlier yes because the server's clock was
    stepped back between them (NTP, a paused machine), so Mothli and its background work go on
    for a reader who said no. The order is the order the answers were written in."""
    app, people = make(reader_story_notes=True)
    a = people["a"]
    pay(database, a.owner, "gift")
    book = a.shelve()
    point = a.point(book)
    a.answer("granted")
    with psycopg.connect(database) as conn:
        # Written after the yes, stamped an hour before it.
        conn.execute("INSERT INTO ai_consents (owner_id, consent_version, decision, client_kind,"
                     " decided_at) VALUES (%s, 1, 'withdrawn', 'web', now() - interval '1 hour')",
                     (a.owner,))
    assert a.in_app("GET", "/api/consent/ai").json()["current"]["decision"] == "withdrawn"
    assert a.in_app("GET", "/api/auth/session").json()["ai_consent"]["decision"] == "withdrawn"
    assert statuses(a, book, point, in_app=True) == [(403, refused())] * len(PAST_THE_GATE)
    # Background work stops at the worker's claim (the job part 1 asked for still waits, since
    # this "no" did not come through the route) and at the queue.
    assert jobs_of(database, a.owner) == [("chapter_notes", "pending")]
    NotesModels(app.state.platform_client, monkeypatch)
    assert notes_gate.drain(notes_gate.worker(app, worker_dsn)) == 0
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled")]
    a.mark(book, [2])
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled")]
    # And the copy lists the answers in the order they were given.
    archive = zipfile.ZipFile(io.BytesIO(a.in_app("GET", "/api/account/export").content))
    answers = json.loads(archive.read("your answers about AI.json"))["answers"]
    assert [item["answer"] for item in answers] == ["yes", "no longer"]


# ---- consent before the plan -------------------------------------------------------------------------

def test_an_app_reader_is_asked_about_consent_before_the_plan_on_every_gated_route(
        make, readers, database, monkeypatch) -> None:
    """ADR 0047 (SEC B5): one order for both clients, consent first. The break it catches: an
    app reader with no answer reaching a model or being asked to pay (402) before being asked
    about consent; the web reader of the same account refused before the web asks; a yes not
    letting the plan decide; or a "no", given on either client, not refusing both."""
    app, people = make()
    a = people["a"]
    book = a.shelve()
    point = a.point(book)
    models = HomeModels(app.state.platform_client, monkeypatch, reply=line(1, 2))
    gated = len(PAST_THE_GATE)

    # No answer, not paying: the app is asked about consent; the web, as before, about the plan.
    assert statuses(a, book, point, in_app=True) == [(403, refused())] * gated
    assert statuses(a, book, point, in_app=False) == [(402, plan_refused())] * gated
    a.answer("granted")
    assert statuses(a, book, point, in_app=True) == [(402, plan_refused())] * gated
    assert models.writes == models.judged == 0

    pay(database, a.owner, "gift")
    for (method, path, body), past in zip(requests_for(None, book, point), PAST_THE_GATE,
                                          strict=True):
        response = a.in_app(method, path, body)
        assert response.status_code == past, (path, response.text)
        if path.endswith("/stream"):
            assert events_of(response)[-1]["type"] == "done", path
    assert models.writes >= 2

    # A "no" from the web holds in the app, and the other way round, paying or not.
    for decision, on_web in (("withdrawn", True), ("declined", False)):
        a.answer(decision, on_web=on_web)
        writes = models.writes
        assert statuses(a, book, point, in_app=True) == [(403, refused())] * gated
        assert statuses(a, book, point, in_app=False) == [(403, refused())] * gated
        assert models.writes == writes
        a.answer("granted", on_web=not on_web)


def test_raising_the_version_asks_again_and_a_stale_yes_stops_everything_on_every_client(
        make, readers, database, worker_dsn, monkeypatch) -> None:
    """AI_CONSENT_VERSION raised (the text or the companies changed). The break it catches: a yes
    to the old list still counting anywhere: the app's or the web's Mothli, chapter notes asked
    for, or a waiting job run by the worker, so a reader's chapters go to a company they were
    never asked about; a new yes not letting everything back; or, once AI_CONSENT_REQUIRED_ON_WEB
    is on, a web reader who never answered reaching Mothli."""
    app, people = make(reader_story_notes=True)
    a = people["a"]
    pay(database, a.owner, "gift")
    book = a.shelve()                                     # part 1's notes asked for
    point = a.point(book)
    a.answer("granted")
    gated = len(PAST_THE_GATE)
    assert jobs_of(database, a.owner) == [("chapter_notes", "pending")]

    app, people = make(ai_consent_version=2, reader_story_notes=True)
    a = people["a"]
    models = HomeModels(app.state.platform_client, monkeypatch, reply=line(1, 2))
    assert a.in_app("GET", "/api/auth/session").json()["ai_consent"] == {
        "required_version": 2, "granted_version": 1, "decision": "granted"}
    assert statuses(a, book, point, in_app=True) == [(403, refused(2))] * gated
    assert statuses(a, book, point, in_app=False) == [(403, refused(2))] * gated
    assert models.writes == 0
    a.mark(book, [2])                                     # nothing new asked for
    consent.set_consent_policy(required_version=2, required_on_web=False)
    assert notes_gate.drain(notes_gate.worker(app, worker_dsn)) == 0
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled")]

    a.answer("granted", version=2, on_web=True)
    assert [status for status, _ in statuses(a, book, point, in_app=False)] == PAST_THE_GATE
    assert [status for status, _ in statuses(a, book, point, in_app=True)] == PAST_THE_GATE
    a.mark(book, [2])
    assert ("chapter_notes", "pending") in jobs_of(database, a.owner)

    app, people = make(ai_consent_version=2, ai_consent_required_on_web=True)
    b = people["b"]
    # A reader who never answered is asked on the web too, before the plan.
    book_b = b.shelve()
    assert statuses(b, book_b, b.point(book_b), in_app=False) == [(403, refused(2))] * gated


def test_a_reply_already_under_way_when_the_reader_withdraws_finishes_and_the_next_is_refused(
        make, readers, database, monkeypatch) -> None:
    """ADR 0047 part 7, stated: consent is checked once per request, before the reply starts. A
    withdrawal recorded while a reply streams does not cut it (it ends within the reply's own
    time limit, as a background job already claimed finishes); every later request is refused.
    The break it catches: the next question after a withdrawal reaching a model, or a reply under
    way failing half-written."""
    app, people = make()
    a = people["a"]
    pay(database, a.owner, "gift")
    book = a.shelve()
    point = a.point(book)
    a.answer("granted")

    def withdrawn_meanwhile():
        if models.writes == 1:
            consent.ConsentStore(app.state.companion_dsn, OwnerId(a.owner)).record(
                decision="withdrawn", version=1, client_kind="web")

    models = HomeModels(app.state.platform_client, monkeypatch, reply=line(1, 2),
                        write_hook=withdrawn_meanwhile)
    streamed = a.in_app("POST", f"/api/books/{book}/ask/stream",
                        {"question": QUESTION, "read_frontier": point})
    assert streamed.status_code == 200
    assert events_of(streamed)[-1]["type"] == "done"
    assert answers_of(database, a.owner)[-1] == ("withdrawn", 1, "web")
    writes = models.writes
    again = a.in_app("POST", f"/api/books/{book}/ask/stream",
                     {"question": QUESTION, "read_frontier": point})
    assert (again.status_code, again.json()) == (403, refused())
    assert models.writes == writes


# ---- background work ---------------------------------------------------------------------------------

def test_a_no_stops_background_work_at_once_and_a_yes_lets_it_be_asked_for_again(
        make, readers, database) -> None:
    """The break it catches: chapter notes or story memory left waiting (to be sent to the AI
    companies) after a reader withdraws; new work asked for after a "no"; work not asked for
    again after a yes; or, before any answer and with the web not asking, whether work is asked
    for depending on which device finished the chapter (consistency review C7)."""
    _app, people = make(**BOTH)
    a, b = people["a"], people["b"]
    for someone in (a, b):
        pay(database, someone.owner, "gift")
    book = a.shelve()
    assert jobs_of(database, a.owner) == [("chapter_notes", "pending"),
                                          ("story_memory", "pending")]

    a.answer("withdrawn")
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled"),
                                          ("story_memory", "cancelled")]
    a.mark(book, [2])
    a.mark(book, [3], in_app=True)
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled"),
                                          ("story_memory", "cancelled")]
    reads = rows(database, "SELECT count(*) AS n FROM read_ranges WHERE owner_id=%s", a.owner)
    assert reads[0]["n"] > 0                                   # reading is still recorded

    a.answer("granted")
    a.mark(book, [3])
    assert sorted(state for kind, state in jobs_of(database, a.owner)).count("pending") == 2

    # No answer yet: a chapter finished in the app asks for work exactly as one on the web does.
    assert jobs_of(database, b.owner) == []
    b.shelve(in_app=True)
    assert jobs_of(database, b.owner) == [("chapter_notes", "pending"),
                                          ("story_memory", "pending")]


def test_the_worker_claim_finishes_without_work_the_jobs_of_a_reader_whose_answer_stops_them(
        make, readers, database, worker_dsn, monkeypatch) -> None:
    """The break it catches: the worker sending a reader's chapters to the AI companies after
    a "no" that reached the database some other way than the route (which also cancels), or,
    once the web asks, for a reader with no current yes; or holding a reader who said yes."""
    app, people = make(reader_story_notes=True)
    a, b = people["a"], people["b"]
    for someone in (a, b):
        pay(database, someone.owner, "gift")
    a.shelve()
    book_b = b.shelve()
    assert jobs_of(database, a.owner) == jobs_of(database, b.owner) == [
        ("chapter_notes", "pending")]
    with psycopg.connect(database) as conn:
        conn.execute("INSERT INTO ai_consents (owner_id, consent_version, decision, client_kind)"
                     " VALUES (%s, 1, 'declined', 'ios')", (a.owner,))
    models = NotesModels(app.state.platform_client, monkeypatch)
    assert notes_gate.drain(notes_gate.worker(app, worker_dsn)) == 1      # b's only
    assert [row["attempt_count"] for row in rows(
        database, "SELECT attempt_count FROM jobs WHERE owner_id=%s", a.owner)] == [0]
    assert jobs_of(database, a.owner) == [("chapter_notes", "cancelled")]
    assert jobs_of(database, b.owner) == [("chapter_notes", "succeeded")]
    assert all("Part 1" in prompt for prompt in models.notes_prompts) and models.notes_prompts

    # Once the web asks too, a reader without a yes to the current version is held as well.
    consent.set_consent_policy(required_version=2, required_on_web=True)
    b.mark(book_b, [2])
    assert ("chapter_notes", "pending") in jobs_of(database, b.owner)
    prompts = len(models.notes_prompts)
    assert notes_gate.drain(notes_gate.worker(app, worker_dsn)) == 0
    assert len(models.notes_prompts) == prompts
    assert ("chapter_notes", "pending") not in jobs_of(database, b.owner)


# ---- the copy of a reader's data ---------------------------------------------------------------------

def test_the_copy_of_a_readers_data_holds_every_answer_they_gave(make, readers, database) -> None:
    """The break it catches: a reader's answers missing from their copy, or another reader's in
    it."""
    _app, people = make()
    a, b = people["a"], people["b"]
    a.answer("granted")
    a.answer("withdrawn", on_web=True)
    b.answer("declined")
    copy = a.in_app("GET", "/api/account/export")
    assert copy.status_code == 200, copy.text
    archive = zipfile.ZipFile(io.BytesIO(copy.content))
    answers = json.loads(archive.read("your answers about AI.json"))["answers"]
    assert [(item["answer"], item["version_of_the_question"], item["where"])
            for item in answers] == [("yes", 1, "in the iPhone app"), ("no longer", 1, "on the web")]
    assert "your answers about AI.json" in archive.read("READ ME.txt").decode("utf-8")
