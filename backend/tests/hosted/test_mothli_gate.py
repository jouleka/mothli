"""The gate in front of Mothli (ADR 0045 step 5, ADR 0046), without a database.

Which hosted routes are behind the gate and which are reading (and so never gated), checked
against every route the hosted app has, so a new route has to be placed on one side; the gate's
answer to a new or an ended reader on every gated route, given before anything of the reader's
is opened; and the session's ``mothli``. Where the reader stands is stood in for
(``gate.standing``), and so is their answer about AI consent (``consent.answer_of``, never
answered unless a test says otherwise), so no database and no model is needed. AI consent before
the plan (ADR 0047): a browser reader's "no" is answered 403 before the plan is read. The same rules on real PostgreSQL,
from the plan's own row, are in ``test_mothli_gate_postgres.py``.
"""

from __future__ import annotations

import uuid
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime

import psycopg
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import stream_conversation
from app.hosted import consent
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.hosted.auth.models import Principal
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.companion import gate, jobs, routes
from app.hosted.companion.memory import HostedBookStore
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.spend import SpendStore
from app.hosted.companion.store import HostedCompanionCatalog
from app.main import create_app
from tests.hosted.test_companion_stream_settings import CHAT, hosted_settings

BOOK = str(uuid.uuid4())

# Every route behind the gate: what Mothli wrote or knows.
GATED = {
    ("POST", "/api/books/{book_id}/ask/stream"),
    ("GET", "/api/books/{book_id}/conversation"),
    ("GET", "/api/books/{book_id}/graph"),
    ("GET", "/api/books/{book_id}/character/{entity_id}"),
    ("POST", "/api/books/{book_id}/answer-passage"),
    ("POST", "/api/books/{book_id}/reminder"),
    ("POST", "/api/books/{book_id}/character/{entity_id}/last-scene"),
    # ADR 0063: the places, groups and things, the encounter history and the name search.
    ("GET", "/api/books/{book_id}/entities"),
    ("POST", "/api/books/{book_id}/character/{entity_id}/encounters"),
    ("POST", "/api/books/{book_id}/mentions"),
    ("POST", "/api/books/{book_id}/atlas"),
    ("POST", "/api/books/{book_id}/atlas/personal"),
    # ADR 0065: what is remembered of the earlier volumes of a series.
    ("GET", "/api/books/{book_id}/earlier"), ("GET", "/api/books/{book_id}/refresher"),
    ("POST", "/api/books/{book_id}/earlier/{entity_id}"),
    ("PUT", "/api/books/{book_id}/earlier/{entity_id}"),
    ("GET", "/api/books/{book_id}/notes"),
    ("GET", "/api/books/{book_id}/ingest"),
    ("POST", "/api/books/{book_id}/ingest/retry"),
    ("POST", "/api/reader/ask/stream"),
    ("GET", "/api/reader/conversation"),
}
# Every other route a signed-in reader has, deliberately not behind it: reading, the place,
# highlights, notes, bookmarks, the library and the free library, the account and the copy of
# one's data, what Mothli remembers (the reader's own data, to read and to forget), clearing a
# conversation, and the plan itself.
NOT_GATED = {
    ("GET", "/api/limits"), ("POST", "/api/books"), ("GET", "/api/books"),
    ("GET", "/api/books/{book_id}"), ("GET", "/api/books/{book_id}/manifest"),
    ("GET", "/api/books/{book_id}/cover"),
    ("GET", "/api/books/{book_id}/epub"), ("DELETE", "/api/books/{book_id}"),
    ("GET", "/api/books/{book_id}/position"), ("PUT", "/api/books/{book_id}/position"),
    ("POST", "/api/books/{book_id}/position/reset"),
    ("GET", "/api/books/{book_id}/preferences"), ("PUT", "/api/books/{book_id}/preferences"),
    ("GET", "/api/books/{book_id}/search"), ("GET", "/api/books/{book_id}/marks"),
    ("GET", "/api/books/{book_id}/marks/export"),
    ("POST", "/api/books/{book_id}/highlights"), ("POST", "/api/books/{book_id}/annotations"),
    ("POST", "/api/books/{book_id}/bookmarks"),
    ("PATCH", "/api/books/{book_id}/highlights/{mark_id}"),
    ("PATCH", "/api/books/{book_id}/annotations/{mark_id}"),
    ("PATCH", "/api/books/{book_id}/bookmarks/{mark_id}"),
    ("DELETE", "/api/books/{book_id}/highlights/{mark_id}"),
    ("DELETE", "/api/books/{book_id}/annotations/{mark_id}"),
    ("DELETE", "/api/books/{book_id}/bookmarks/{mark_id}"),
    ("GET", "/api/costs"),
    ("GET", "/api/books/{book_id}/read-map"), ("PUT", "/api/books/{book_id}/read-page"),
    ("PUT", "/api/books/{book_id}/read-chapters"), ("GET", "/api/books/{book_id}/read-frontier"),
    ("PUT", "/api/books/{book_id}/read-frontier"), ("DELETE", "/api/books/{book_id}/conversation"),
    ("DELETE", "/api/reader/conversation"), ("GET", "/api/reader/profile"),
    ("GET", "/api/reader/recollections"), ("DELETE", "/api/reader/recollections/{public_id}"),
    ("DELETE", "/api/reader/recollections"),
    ("GET", "/api/classics"), ("GET", "/api/classics/front"),
    ("GET", "/api/classics/{classic_id}/cover"),
    ("GET", "/api/classics/{classic_id}"), ("POST", "/api/classics/{classic_id}"),
    # ADR 0059: the reader's own history from other apps; no model reads it on these routes.
    ("GET", "/api/history"), ("GET", "/api/history/glimpse"), ("GET", "/api/history/{entry_id}"),
    ("GET", "/api/history/{entry_id}/marks"), ("GET", "/api/history/export"),
    ("POST", "/api/history/upload"), ("PUT", "/api/history/{entry_id}/book"),
    ("DELETE", "/api/history/{entry_id}"), ("DELETE", "/api/history"),
    # ADR 0065: which books belong together is the reader's own shelf work.
    ("GET", "/api/series"), ("POST", "/api/series"), ("PUT", "/api/series/{series_id}"),
    ("DELETE", "/api/series/{series_id}"), ("POST", "/api/series/not-together"),
    ("POST", "/api/account/delete"), ("POST", "/api/account/keep"), ("GET", "/api/account/export"),
    ("GET", "/api/billing/plan"),
    # ADR 0066: whether, and in which book, a reader without a plan has a free taste. Its own
    # body checks consent and the plan; 404 while the taste is off.
    ("GET", "/api/books/{book_id}/taste"), ("POST", "/api/books/{book_id}/taste"),
    # The public pages' read (ADR 0045 step 8): signed out, nothing of any reader's.
    ("GET", "/api/site"),
    ("GET", "/api/auth/login"), ("GET", "/api/auth/callback"), ("GET", "/api/auth/session"),
    ("POST", "/api/auth/logout"),
    # AI consent itself (ADR 0047): reading and answering it must never need it.
    ("GET", "/api/consent/ai"), ("PUT", "/api/consent/ai"),
    # Ways to sign in, sessions and notices (ADR 0051): the account's own safety, never paid for.
    ("GET", "/api/auth/identities"), ("POST", "/api/auth/identities/verify"),
    ("GET", "/api/auth/identities/pending"), ("POST", "/api/auth/identities/confirm"),
    ("POST", "/api/auth/identities/cancel"), ("PUT", "/api/auth/identities/auto-link"),
    ("POST", "/api/auth/identities/auto-link/seen"),
    ("DELETE", "/api/auth/identities/{identity_id}"),
    ("GET", "/api/auth/sessions"), ("DELETE", "/api/auth/sessions/{session_id}"),
    ("POST", "/api/auth/sessions/revoke-all"), ("POST", "/api/auth/notices/{notice_id}/ack"),
    ("POST", "/api/auth/identities/{identity_id}/confirm"),
    ("POST", "/api/auth/identities/{identity_id}/not-mine"),
    # Linking by address (ADR 0054): before or at the entry into an account.
    ("GET", "/api/auth/pending-sign-in"), ("POST", "/api/auth/pending-sign-in/cancel"),
    ("POST", "/api/auth/create"), ("POST", "/api/auth/entry/accept"),
}
_THE_GATE = (routes._mothli, routes._writer_mothli, routes._personal_writer,
             routes._tasting, routes._writer_tasting)

ENDED = {"state": "ended", "why": "plan"}
NEW = {"state": "new", "why": None}


class _Reader:
    """A sign-in service that knows one reader, with a CSRF token."""

    def __init__(self) -> None:
        self.session, self.csrf, self.owner = new_token(), new_token(), uuid.uuid4()

    async def check_runtime_role(self) -> None:
        return None

    async def remove_expired_links(self, **_unused):
        return 0

    async def session_ended_reason(self, **_unused):
        return None

    async def authenticate_session(self, *, session_digest, now, idle_ttl):
        if session_digest != digest_token(self.session):
            return None
        return Principal(owner_id=self.owner, session_id=uuid.uuid4(), display_name="Reader",
                         email=None, csrf_digest=digest_token(self.csrf),
                         expires_at=datetime(2026, 7, 17, tzinfo=UTC))

    # ADR 0057: every hosted account's session carries its notices and setting.
    async def auto_link(self, *, owner_id):
        return "unasked", None

    async def notices(self, *, owner_id, session_id=None, identity_id=None):
        return []

    async def account_methods(self, *, owner_id, methods=frozenset()):
        return ["google"]


class _Tenant:
    async def check_runtime_role(self) -> None:
        return None

    async def consume_request_limit(self, owner_id) -> None:
        return None


class Answers:
    """The reader's answer about AI consent, as the database would give it; every read kept."""

    def __init__(self) -> None:
        self.answer, self.asked = consent.NONE, []

    def __call__(self, dsn, owner_id):
        self.asked.append(owner_id.value)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture(autouse=True)
def answers(monkeypatch) -> Answers:
    held = Answers()
    monkeypatch.setattr(consent, "answer_of", held)
    return held


def said(decision: str | None, version: int = 1) -> consent.Answer:
    if decision is None:
        return consent.NONE
    return consent.Answer(decision, version, datetime(2026, 7, 15, tzinfo=UTC), "ios")


@pytest.fixture()
def signed_in(tmp_path):
    """(client, reader) on the hosted app with the chat on, signed in, with no database."""
    with ExitStack() as stack:
        yield lambda **values: stack.enter_context(_signed_in(tmp_path, **values))


@contextmanager
def _signed_in(tmp_path, **values):
    reader = _Reader()
    app = create_app(hosted_settings(tmp_path, **{**CHAT, **values}),
                     auth_repository=reader, tenant_repository=_Tenant(), oidc_client=object(),
                     auth_clock=lambda: datetime(2026, 7, 16, tzinfo=UTC))
    with TestClient(app, base_url="https://reader.example") as client:
        client.cookies.set(SESSION_COOKIE, reader.session, domain="reader.example", path="/")
        client.cookies.set(CSRF_COOKIE, reader.csrf, domain="reader.example", path="/")
        yield client, reader


def stand(monkeypatch, *answers) -> list:
    """Where the reader stands, as the database would answer, one answer per read (the last
    repeated); the owners it was asked for are kept."""
    asked, left = [], list(answers)

    def standing(dsn, owner_id):
        asked.append(owner_id.value)
        return dict(left.pop(0) if len(left) > 1 else left[0])

    monkeypatch.setattr(gate, "standing", standing)
    return asked


class Touched:
    """Everything behind a gated route that opens the reader's catalog, source, search or story
    memory, reserves or asks for background work: each call is kept, then
    refused, so a route that went past the gate would fail here even if nothing else noticed."""

    PLACES = [(HostedCompanionCatalog, "__init__"), (HostedBookStore, "__init__"),
              (HostedBookSource, "__init__"), (SpendStore, "reserve_cost"),
              (jobs.ChapterNotesQueue, "ensure"),
              (jobs.RecollectQueue, "ensure"), (routes, "stream_read_prefix"),
              (routes, "stream_home"), (routes, "read_snapshot"), (routes, "home_turns"),
              (routes, "visible_turns"), (stream_conversation, "compact_candidates")]

    def __init__(self, monkeypatch) -> None:
        self.seen = []
        for owner, name in self.PLACES:
            def touched(*_args, _where=f"{owner.__name__}.{name}", **_kwargs):
                self.seen.append(_where)
                raise AssertionError(f"{_where} reached behind the gate")

            monkeypatch.setattr(owner, name, touched)


def _api_routes(app):
    """Every route the app serves, including those of the routers it includes."""
    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route
        for inner in getattr(getattr(route, "original_router", None), "routes", ()):
            if isinstance(inner, APIRoute):
                yield inner


def _gated_on(route: APIRoute) -> bool:
    stack = [route.dependant]
    while stack:
        dependant = stack.pop()
        if dependant.call in _THE_GATE:
            return True
        stack.extend(dependant.dependencies)
    return False


def requests_for(book: str = BOOK) -> list[tuple[str, str, dict | None]]:
    point = {"id": "a" * 64, "atom": 1, "offset": 0, "position_epoch": 0,
             "available_chapter": 1}
    return [
        ("POST", f"/api/books/{book}/ask/stream", {"question": "Who?", "read_frontier": point}),
        ("GET", f"/api/books/{book}/conversation", None),
        ("GET", f"/api/books/{book}/graph", None),
        ("GET", f"/api/books/{book}/character/{uuid.uuid4()}", None),
        ("POST", f"/api/books/{book}/answer-passage", {"id": "a" * 32, "home": False}),
        ("POST", f"/api/books/{book}/reminder", {"bookmark": 1, "position_epoch": 0}),
        ("POST", f"/api/books/{book}/character/{uuid.uuid4()}/last-scene",
         {"atom": 1, "quote": "Book", "prefix": "", "cfi": "place", "position_epoch": 0}),
        ("GET", f"/api/books/{book}/entities", None),
        ("POST", f"/api/books/{book}/character/{uuid.uuid4()}/encounters",
         {"anchor": {"atom": 1, "quote": "Book", "prefix": "", "cfi": "place",
                     "position_epoch": 0}}),
        ("POST", f"/api/books/{book}/atlas",
         {"anchor": {"atom": 1, "quote": "Book", "prefix": "", "cfi": "place",
                     "position_epoch": 0}}),
        ("POST", f"/api/books/{book}/atlas/personal",
         {"anchor": {"atom": 1, "quote": "Book", "prefix": "", "cfi": "place",
                     "position_epoch": 0}, "entity_id": str(uuid.uuid4()), "revision": 0}),
        ("POST", f"/api/books/{book}/mentions",
         {"anchor": {"atom": 1, "quote": "Book", "prefix": "", "cfi": "place",
                     "position_epoch": 0}, "query": "Mara"}),
        ("GET", f"/api/books/{book}/earlier", None),
        ("GET", f"/api/books/{book}/refresher", None),
        ("POST", f"/api/books/{book}/earlier/{uuid.uuid4()}", {}),
        ("PUT", f"/api/books/{book}/earlier/{uuid.uuid4()}",
         {"book_id": str(uuid.uuid4()), "entity_id": str(uuid.uuid4()), "same": True}),
        ("GET", f"/api/books/{book}/notes?bookmark=3", None),
        ("GET", f"/api/books/{book}/ingest", None),
        ("POST", f"/api/books/{book}/ingest/retry", None),
        ("POST", "/api/reader/ask/stream", {"question": "What next?"}),
        ("GET", "/api/reader/conversation", None),
    ]


# ---- which routes ----------------------------------------------------------------------------------

def test_every_hosted_route_is_placed_and_the_gate_stands_in_front_of_exactly_the_gated(
        signed_in) -> None:
    """The break it catches: a route that serves what Mothli wrote or knows left open to a
    reader who does not pay (or a new route added without a decision), or a reading route (the place, a page
    report, highlights, what Mothli remembers) shut by the gate."""
    client, _reader = signed_in(polar_api_key=None)
    every = list(_api_routes(client.app))
    found = {(method, route.path) for route in every if route.path.startswith("/api/")
             and not route.path.startswith("/api/health") for method in route.methods}
    assert not GATED & NOT_GATED
    assert found == GATED | NOT_GATED, sorted(found ^ (GATED | NOT_GATED))
    behind = {(method, route.path) for route in every if _gated_on(route)
              for method in route.methods}
    assert behind == GATED
    assert len(requests_for()) == len(GATED)


# ---- the answer ------------------------------------------------------------------------------------

@pytest.mark.parametrize("standing", [NEW, ENDED])
def test_a_reader_who_does_not_pay_gets_the_gates_answer_on_every_gated_route_and_nothing_runs(
        signed_in, monkeypatch, standing) -> None:
    """The break it catches: a new reader (who has never had a plan or a gift, so who would have
    started free weeks before ADR 0046) or an ended one opening their catalog, source, search or
    story memory, reserving or asking for background work before they are refused; a refusal of
    another shape (a 429, a stream that opens and then fails); or one whose body differs by route
    or by book."""
    client, reader = signed_in()
    why = standing["why"]
    asked = stand(monkeypatch, standing)
    touched = Touched(monkeypatch)
    answers = []
    for book in (BOOK, str(uuid.uuid4())):
        for method, path, body in requests_for(book):
            response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
            assert response.status_code == 402, (path, response.text)
            assert response.headers["content-type"].startswith("application/json")
            answers.append(response.json())
    assert answers == [{"detail": {"code": "mothli_plan", "why": why}}] * len(answers)
    assert touched.seen == []
    assert asked == [reader.owner] * len(answers)


def test_a_gated_write_checks_the_csrf_token_before_the_gate(signed_in, monkeypatch) -> None:
    """The break it catches: the gate answering a request that carries no CSRF token (telling a
    cross-site page where a reader stands)."""
    client, _reader = signed_in()
    for standing in (NEW, ENDED):
        asked = stand(monkeypatch, standing)
        for path, body in (("/api/reader/ask/stream", {"question": "Hi"}),
                           (f"/api/books/{BOOK}/ask/stream", {"question": "Hi"})):
            assert client.post(path, json=body).status_code == 403
        assert asked == []


def test_a_paying_reader_goes_past_the_gate_to_the_route_as_before(
        signed_in, monkeypatch) -> None:
    """The break it catches: the gate refusing a paying reader (a gift or a live Polar plan).
    Past it, the route's own body runs (here it reaches the catalog, which the stand-in stops)."""
    client, reader = signed_in()
    stand(monkeypatch, {"state": "paying", "why": None})
    touched = Touched(monkeypatch)
    for method, path, body in requests_for():
        with pytest.raises(AssertionError, match="reached behind the gate"):
            client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
    assert touched.seen and all(where in {"HostedCompanionCatalog.__init__",
                                          "HostedBookStore.__init__"} for where in touched.seen)


def test_a_plan_that_cannot_be_read_serves_nothing(signed_in, monkeypatch) -> None:
    """The break it catches: a database that cannot be reached letting a request past the gate."""
    client, reader = signed_in()

    def down(dsn, owner_id):
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(gate, "standing", down)
    touched = Touched(monkeypatch)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert response.status_code == 503, path
    assert touched.seen == []


# ---- the session ------------------------------------------------------------------------------------

def test_the_session_says_where_the_reader_stands_and_nothing_more(signed_in, monkeypatch) -> None:
    """The break it catches: the screens learning a reader is ended only from a refused request;
    the session carrying a date, an amount or a count; or a session that fails because the plan
    cannot be read (the gate still answers every route)."""
    client, reader = signed_in()
    for standing in (NEW, {"state": "paying", "why": None}, ENDED):
        asked = stand(monkeypatch, standing)
        session = client.get("/api/auth/session")
        assert session.status_code == 200
        assert session.json()["mothli"] == standing and asked == [reader.owner]
        assert set(session.json()) == {"user", "expires_at", "chat", "mothli", "ai_consent",
                                       "client_kind", "authenticated_at",
                                       "probation", "methods", "entry",  # ADR 0052-0054
                                       "sign_in_methods", "notices", "auto_link",  # ADR 0057
                                       "history_import", "history_max_upload_bytes"}  # ADR 0059

    def down(dsn, owner_id):
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(gate, "standing", down)
    session = client.get("/api/auth/session")
    assert session.status_code == 200 and session.json()["mothli"] is None


def test_without_the_chat_there_is_no_mothli_in_the_session(signed_in, monkeypatch) -> None:
    """The break it catches: a server with no chat telling the app about a plan for a Mothli it
    does not have."""
    client, _reader = signed_in(reader_conversation_jev=False, jev_enabled=False,
                                typesafe_api_key=None, openai_api_key=None)
    asked = stand(monkeypatch, ENDED)
    session = client.get("/api/auth/session").json()
    assert session["chat"] is False and session["mothli"] is None
    assert asked == []


# ---- AI consent, before the plan (ADR 0047) --------------------------------------------------------

def _consent_refusal(version: int = 1) -> dict:
    return {"detail": {"code": "ai_consent_required", "version": version}}


@pytest.mark.parametrize("standing", [NEW, ENDED, {"state": "paying", "why": None}])
@pytest.mark.parametrize("decision", ["declined", "withdrawn"])
def test_a_browser_readers_no_is_answered_403_before_the_plan_on_every_gated_route(
        signed_in, monkeypatch, answers, standing, decision) -> None:
    """The break it catches: a reader who said no (in an app, since the web does not ask yet)
    reaching Mothli on the web, or being asked to pay (402) before being told about consent;
    the plan, the catalog, a source, a model or a queue reached before the refusal."""
    client, reader = signed_in()
    answers.answer = said(decision)
    asked = stand(monkeypatch, standing)
    touched = Touched(monkeypatch)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert (response.status_code, response.json()) == (403, _consent_refusal()), path
    assert asked == [] and touched.seen == []
    assert answers.asked == [reader.owner] * len(GATED)


@pytest.mark.parametrize("answer", [None, ("granted", 1)])
def test_with_the_web_not_asking_yet_a_browser_reader_without_a_no_goes_on_to_the_plan(
        signed_in, monkeypatch, answers, answer) -> None:
    """The break it catches: deploying consent changing anything for a web reader who was never
    asked: they must get exactly the plan's answer they got before, and nothing else."""
    client, reader = signed_in()
    answers.answer = said(*answer) if answer else consent.NONE
    asked = stand(monkeypatch, NEW)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert (response.status_code, response.json()) == (
            402, {"detail": {"code": "mothli_plan", "why": None}}), path
    assert asked == [reader.owner] * len(GATED)


@pytest.mark.parametrize("answer", [None, ("granted", 1), ("granted", 2)])
def test_once_the_web_asks_too_a_browser_reader_needs_a_yes_to_the_current_version(
        signed_in, monkeypatch, answers, answer) -> None:
    """AI_CONSENT_REQUIRED_ON_WEB on and the version raised to 3: no answer, or a yes to an older
    text, is refused with the version to ask about, before the plan. (A yes to the current
    version goes on: the PostgreSQL tests.)"""
    client, reader = signed_in(ai_consent_required_on_web=True, ai_consent_version=3)
    answers.answer = said(*answer) if answer else consent.NONE
    asked = stand(monkeypatch, NEW)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert (response.status_code, response.json()) == (403, _consent_refusal(3)), path
    assert asked == []
    answers.answer = said("granted", 3)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert response.status_code == 402, path


def test_a_yes_to_an_older_version_is_refused_on_the_web_even_before_the_web_asks(
        signed_in, monkeypatch, answers) -> None:
    """The version was raised (the text or the companies changed): a browser reader who said yes
    to the old one has answered, for a list that is no longer the list, so their questions must
    not go to the new one. Refused before the plan, with the version to ask about, whatever
    AI_CONSENT_REQUIRED_ON_WEB says; a reader who never answered still goes on to the plan."""
    client, reader = signed_in(ai_consent_version=2)
    answers.answer = said("granted", 1)
    asked = stand(monkeypatch, {"state": "paying", "why": None})
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert (response.status_code, response.json()) == (403, _consent_refusal(2)), path
    assert asked == []
    answers.answer = consent.NONE
    stand(monkeypatch, NEW)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert response.status_code == 402, path


@pytest.mark.parametrize(("answer", "flag", "routes", "background"), [
    # (answer, AI_CONSENT_REQUIRED_ON_WEB) -> (refused for the browser, for an app), background
    (None, False, (False, True), False),
    (None, True, (True, True), True),
    (("granted", 2), False, (False, False), False),
    (("granted", 2), True, (False, False), False),
    (("granted", 1), False, (True, True), True),
    (("granted", 1), True, (True, True), True),
    (("declined", 2), False, (True, True), True),
    (("withdrawn", 1), True, (True, True), True),
])
def test_the_two_rules_are_the_truth_table_of_adr_0047(answer, flag, routes, background) -> None:
    """ADR 0047 part 7's table, cell by cell, with version 2 asked for now."""
    held = said(*answer) if answer else consent.NONE
    assert tuple(consent.refuses_mothli(held, required_version=2, bearer=bearer,
                                        required_on_web=flag)
                 for bearer in (False, True)) == routes
    assert consent.stops_background(held, required_version=2, required_on_web=flag) == background


def test_an_answer_that_cannot_be_read_serves_nothing(signed_in, monkeypatch, answers) -> None:
    """The break it catches: a database that cannot be reached letting a request past the
    consent check, or on to the plan."""
    client, reader = signed_in()
    answers.answer = psycopg.OperationalError("down")
    asked = stand(monkeypatch, {"state": "paying", "why": None})
    touched = Touched(monkeypatch)
    for method, path, body in requests_for():
        response = client.request(method, path, json=body, headers={CSRF_HEADER: reader.csrf})
        assert response.status_code == 503, path
    assert asked == [] and touched.seen == []


def test_a_gated_write_checks_the_csrf_token_before_consent(signed_in, answers) -> None:
    """The break it catches: a cross-site page learning a reader's answer from the refusal."""
    client, _reader = signed_in()
    answers.answer = said("withdrawn")
    for path in ("/api/reader/ask/stream", f"/api/books/{BOOK}/ask/stream"):
        response = client.post(path, json={"question": "Hi"})
        assert (response.status_code, response.json()) == (
            403, {"detail": "CSRF validation failed"})
    assert answers.asked == []


def test_the_session_carries_the_answer_against_the_version_asked_for(
        signed_in, monkeypatch, answers) -> None:
    """The break it catches: the app unable to tell at launch whether to ask (granted_version
    below required_version), a "no" reported as a yes, or a session that fails because the
    answer cannot be read."""
    client, _reader = signed_in(ai_consent_version=2)
    stand(monkeypatch, NEW)
    for answer, expected in (
            (None, {"required_version": 2, "granted_version": None, "decision": None}),
            (("granted", 1), {"required_version": 2, "granted_version": 1,
                              "decision": "granted"}),
            (("granted", 2), {"required_version": 2, "granted_version": 2,
                              "decision": "granted"}),
            (("withdrawn", 2), {"required_version": 2, "granted_version": None,
                                "decision": "withdrawn"})):
        answers.answer = said(*answer) if answer else consent.NONE
        body = client.get("/api/auth/session").json()
        assert body["ai_consent"] == expected
        assert (body["client_kind"], body["authenticated_at"]) == ("web", None)
    answers.answer = psycopg.OperationalError("down")
    response = client.get("/api/auth/session")
    assert response.status_code == 200 and response.json()["ai_consent"] is None
