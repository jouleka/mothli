"""The read-map, conversation, streamed chat and story memory routes in hosted mode, at the local
paths (ADR 0041 parts 1, 2, 5 and 7, section 8; ADR 0042 part 4): inside a book (``router``) and
across the reader's books (``reader_router``: the home chat, the profile, what Mothli remembers).

Each route runs the unchanged local modules (``app.read_map``, ``app.stream_conversation``,
``app.home_conversation``, ``app.recollections``) against a ``HostedCompanionCatalog``, a
``HostedBookSource`` and, for the chats, a ``HostedBookStore`` bound to the signed-in reader. The owner comes from the session only
(``_owner`` / ``_writer_owner``, which also apply CSRF to a cookie session and the per-owner
request limit; ADR 0047: a native bearer session needs no CSRF token). A book that
is not this reader's is unknown: the same 404 as a book that does not exist.

These are plain ``def`` routes: FastAPI runs them in its thread pool, and every adapter call is one
short synchronous transaction (ADR 0041 section 2), so a streamed reply holds no database
connection while a model answers. Only the streamed chat calls a model: the platform's, paid by
the owner of Mothli and held to the reader's caps by the catalog's spend methods (section 6).
Where the local routes start chapter notes (a finished chapter, a reply) or recollections (a
reply), these add a durable ``chapter_notes`` or ``recollect`` job for the worker instead (parts 6
and 7); none of them waits for it.

The gate (ADR 0045 step 5, ``app.hosted.companion.gate``): every route that serves what Mothli
wrote or knows (the two chats, the two stored conversations, the cast, a person's card, "Story so
far" and its progress) takes its reader through ``_mothli`` or ``_writer_mothli``, which answer a
reader who is not paying (``new`` or ``ended``, ADR 0046) ``402 mothli_plan`` before the route's
body runs. Reading is never gated: the read map, page reports (taken in every state, so the place is right when Mothli is used again), "I've
read this", clearing a conversation, the profile and what Mothli remembers (the reader's own data,
to read and to forget).

The free taste (ADR 0066), while ``HOSTED_FREE_TASTE`` is on: the cast, a card, "Story so far",
its progress and the reminder take their reader through ``_tasting`` or ``_writer_tasting``, which
also let a new reader in for the one book they chose, up to ``through``, its third chapter. What
they show is stored already: none of them calls a model or asks for background work.

AI consent (ADR 0047, ``app.hosted.consent``) is checked by the same dependencies, before the plan:
a reader refused for consent is answered ``403 ai_consent_required`` with the version to ask about,
never ``402``, so nobody is asked to pay before being asked whether Mothli may send their reading
to its AI companies. Asking for background work (``_going``) follows the consent rule for
background work too, which never depends on the device.
"""

from __future__ import annotations

import json
import uuid
from functools import partial
from typing import Literal, NamedTuple

import psycopg
from anyio import from_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.answer_passages import PassageRequest, SavedPassages, resolve, turn_passages
from app.chapter_notes import VERSION, text_hash
from app.history_web import with_shelf
from app.api.profile import reader_profile
from app.api.reading import ReadChapters, ReadPage
from app.ask import AskRequest
from app.home_conversation import HomeAsk, home_turns, read_maps, shelf_books, stream_home
from app.hosted import consent
from app.hosted.auth.api import AuthenticatedSession
from app.hosted.companion import CompanionDatabaseBusy, gate
from app.hosted.companion.history import HostedHistory, fit_history
from app.hosted.companion.jobs import ChapterNotesQueue, RecollectQueue, StoryMemoryQueue
from app.hosted.companion.memory import ContentSnapshot, HostedBookStore, StoryMemoryUnavailable
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.store import AtlasCatalog, HostedCompanionCatalog, ReplyCatalog
from app.hosted.tenant.api import (
    _owner,
    _probation_open_writer_owner,
    _session,
    _writer_owner,
    require_settled,
)
from app.hosted.tenant.models import OwnerId
from app.ingest.manifest import AtomSetMismatch
from app.memory_views import (
    character_payload,
    clamp,
    entities_payload,
    entity_roster,
    graph_payload,
    ingest_payload,
    notes_payload,
)
from app.reminder import reminder
from app.last_scene import lookup_scene
from app.read_frontier import ReadAnchor
from app.read_map import (
    chapter_fractions,
    mark_chapters,
    read_snapshot,
    record_page,
    sync_counter,
    turn_records,
    visible_turns,
)
from app.reader_place import content_numbers, skipped_before
from app.recollections import listed
from app.atlas import AtlasRequest, CompletedThrough, PersonalRequest, atlas
from app.story_index import (
    EncountersRequest,
    MentionsRequest,
    encounter_cast,
    lookup_encounters,
    lookup_mentions,
)
from app.stream_conversation import stream_read_prefix

router = APIRouter(prefix="/api/books/{book_id}", tags=["hosted-library"])

TASTE_CHAPTERS = 3          # ADR 0066: counted as the reader's footer counts them


def _recollector(request: Request, owner_id: OwnerId) -> RecollectQueue:
    """This reader's ``recollector``: ``ensure`` adds a durable ``recollect`` job (part 7). The
    chats call it only while recollections are on."""
    return RecollectQueue(request.app.state.companion_dsn, owner_id)


def _notes_wanted(settings) -> bool:
    """The local routes' condition for asking for chapter notes (``app/api/reading.py``)."""
    return bool(settings.reader_story_notes and settings.reader_conversation_jev)


def _notes_queue(request: Request, owner_id: OwnerId) -> ChapterNotesQueue:
    """This reader's ``notes_builder``: ``ensure`` adds a durable ``chapter_notes`` job."""
    return ChapterNotesQueue(request.app.state.companion_dsn, owner_id)


def _going(request: Request, catalog, owner_id: OwnerId) -> bool:
    """Whether to ask for this reader's background work at all (ADR 0045 section 5, ADR 0046):
    not once a plan they had has stopped (``ended``), and not while their answer about AI consent
    stops it (ADR 0047: a "no" or a yes to an older version; no answer at all only once the web
    asks too; never which device asked). A new reader is asked for as everyone is; the claim holds them to the warm-up. A
    database that cannot be reached asks for nothing, as a queue that cannot be reached adds
    nothing: the next page or question asks again. Nothing here is told to the reader."""
    settings = request.app.state.settings
    try:
        answer = consent.answer_of(request.app.state.companion_dsn, owner_id)
        if consent.stops_background(answer, required_version=settings.ai_consent_version,
                                    required_on_web=settings.ai_consent_required_on_web):
            return False
        return catalog.plan()["state"] != "ended"
    except (psycopg.Error, CompanionDatabaseBusy):
        return False


def _standing(request: Request, owner_id: OwnerId) -> dict:
    """Where the reader stands (``gate.standing``); a database that cannot be reached is the
    busy answer, so nothing is served without the gate's yes."""
    try:
        return gate.standing(request.app.state.companion_dsn, owner_id)
    except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc


def _consented(request: Request, owner_id: OwnerId, session: AuthenticatedSession) -> None:
    """AI consent, before the plan (ADR 0047): a reader refused by ``consent.refuses_mothli`` is
    answered ``403 ai_consent_required`` with the version to ask about. It reads the reader's
    own answer alone; one that cannot be read is the busy answer, so nothing is served without
    it."""
    settings = request.app.state.settings
    try:
        answer = consent.answer_of(request.app.state.companion_dsn, owner_id)
    except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc
    if consent.refuses_mothli(answer, required_version=settings.ai_consent_version,
                              bearer=session.via == "bearer",
                              required_on_web=settings.ai_consent_required_on_web):
        raise consent.refusal(settings.ai_consent_version)


def _gate(request: Request, owner_id: OwnerId, session: AuthenticatedSession) -> OwnerId:
    """The gate (ADR 0045 step 5, ADR 0046, ADR 0047): first AI consent (``_consented``), then
    the plan: a reader who is not paying, new or ended, is answered ``402 mothli_plan`` with
    why; a paying reader who has consented goes on exactly as before. It reads the reader's own
    answer and plan alone."""
    _consented(request, owner_id, session)
    standing = _standing(request, owner_id)
    if standing["state"] != "paying":
        raise gate.refusal(standing["why"])
    return owner_id


def _mothli(request: Request, owner_id: OwnerId = Depends(_owner),
            session: AuthenticatedSession = Depends(_session)) -> OwnerId:
    """The signed-in reader of a route that serves Mothli, through the gate. As a dependency it
    runs before the route's body, so nothing of the reader's is opened for a reader who has not
    consented or is not paying. (``_session`` is the one ``_owner`` already resolved: FastAPI
    resolves a dependency once per request.)"""
    return _gate(request, owner_id, session)


def _writer_mothli(request: Request, owner_id: OwnerId = Depends(_probation_open_writer_owner),
                   session: AuthenticatedSession = Depends(_session)) -> OwnerId:
    """As ``_mothli``, for a route that writes (a cookie session's CSRF token checked first).
    Its routes (asking Mothli, the last scene) are open on probation (ADR 0052)."""
    return _gate(request, owner_id, session)


def _personal_writer(request: Request, owner_id: OwnerId = Depends(_writer_owner),
                     session: AuthenticatedSession = Depends(_session)) -> OwnerId:
    """An overlay write may replace or delete private text. Closed on probation (ADR 0052)."""
    return _gate(request, owner_id, session)


class _Admitted(NamedTuple):
    """A reader let through to what the free taste also opens (ADR 0066): ``through`` is the last
    chapter their taste shows, None for a paying reader."""

    owner_id: OwnerId
    through: int | None


def _taste_gate(request: Request, owner_id: OwnerId, session: AuthenticatedSession) -> _Admitted:
    """``_gate``, and past it also a new reader in the book of their free taste."""
    _consented(request, owner_id, session)
    standing = _standing(request, owner_id)
    if standing["state"] == "paying":
        return _Admitted(owner_id, None)
    if standing["state"] == "new" and request.app.state.settings.hosted_free_taste:
        taste = _held_taste(request, owner_id)
        if taste["book_id"] == request.path_params["book_id"]:
            return _Admitted(owner_id, taste["through"])
    raise gate.refusal(standing["why"])


def _held_taste(request: Request, owner_id: OwnerId) -> dict:
    try:
        return gate.taste(request.app.state.companion_dsn, owner_id)
    except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc


def _tasting(request: Request, owner_id: OwnerId = Depends(_owner),
             session: AuthenticatedSession = Depends(_session)) -> _Admitted:
    """As ``_mothli``, for a route the free taste also opens."""
    return _taste_gate(request, owner_id, session)


def _writer_tasting(request: Request, owner_id: OwnerId = Depends(_probation_open_writer_owner),
                    session: AuthenticatedSession = Depends(_session)) -> _Admitted:
    """As ``_writer_mothli``, for a route the free taste also opens."""
    return _taste_gate(request, owner_id, session)


def _story_memory(request: Request, owner_id: OwnerId, book: str) -> None:
    """Ask for the book's story memory (ADR 0044 section 3), for every hosted reader's book,
    whichever way the file came, while story memory is on; and, at the same moments, for its
    passage index while that is on (ADR 0060 section 10). Not waited for: each run decides how
    far to build, and builds nothing before the reader has read a page."""
    settings = request.app.state.settings
    if settings.hosted_story_memory:
        StoryMemoryQueue(request.app.state.companion_dsn, owner_id).ensure(book)
    if settings.hosted_passage_index:
        # Imported here: with the switch off, nothing of the passage index is loaded.
        from app.hosted.companion.passage_index import PassageIndexQueue

        PassageIndexQueue(request.app.state.companion_dsn, owner_id).ensure(book)


def _passages(request: Request, owner_id: OwnerId, book: str):
    """The in-book reply's passage-index lookup for this reader's book while
    ``HOSTED_PASSAGE_SEARCH`` is on (ADR 0060 section 7), else None: the reply is today's."""
    settings = request.app.state.settings
    if not settings.hosted_passage_search:
        return None
    # Imported here: with the switch off, nothing of the passage index is loaded.
    from app.hosted.companion.passage_search import reply_passages

    return reply_passages(request.app.state.companion_dsn, owner_id, book, settings=settings,
                          embedder=getattr(request.app.state, "passage_embedder", None))


def _finished(request: Request, owner_id: OwnerId, book: str) -> None:
    """A chapter was finished: ask for its notes and for the book's story memory (ADR 0042
    section 2, ADR 0044 section 3). Neither is waited for."""
    if _notes_wanted(request.app.state.settings):
        _notes_queue(request, owner_id).ensure(book)
    _story_memory(request, owner_id, book)


def _bound(request: Request, owner_id: OwnerId, catalog_type=HostedCompanionCatalog, store=None):
    """(catalog, source, settings) for this reader, or 404 while the read map is off. With the
    reader's story memory (``store``), the source is checked against it too."""
    settings = request.app.state.settings
    if not (settings.reader_page_context and settings.reader_read_map):
        raise HTTPException(404, "the read map is not enabled")
    catalog = catalog_type(request.app.state.companion_dsn, owner_id)
    source = HostedBookSource(request.app.state.object_storage, catalog,
                              request.app.state.companion_sources, store)
    return catalog, source, settings


def _busy(exc: CompanionDatabaseBusy) -> HTTPException:
    return HTTPException(503, "the reading service is busy; try again shortly")


@router.get("/read-map")
def get_read_map(book_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_owner)):
    """How much of each chapter the reader has read, as a fraction of its text."""
    catalog, source, settings = _bound(request, owner_id)
    try:
        return {"chapters": chapter_fractions(str(book_id), catalog, settings, source)}
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except ValueError as exc:
        raise HTTPException(409, "read map could not be verified against the source") from exc


@router.put("/read-page")
def put_read_page(book_id: uuid.UUID, body: ReadPage, request: Request,
                  owner_id: OwnerId = Depends(_probation_open_writer_owner)):
    """The reader has read one page: both ends are checked against the source before it counts.

    A skimmed page is checked the same way and only remembered. A page in no chapter (a cover,
    Project Gutenberg's own page) is accepted and adds nothing. A page that finishes a chapter
    asks for that chapter's notes, as locally (a durable job here), and for the book's story
    memory; so does the first page of the book read and not skimmed (ADR 0044 section 3: the
    first chapter's notes are made when a reader first reads a page, not when the file is added).
    """
    catalog, source, settings = _bound(request, owner_id)
    book = str(book_id)
    try:
        asks = settings.hosted_story_memory or settings.hosted_passage_index
        held = catalog.get_book(book) if asks and not body.skimmed else None
        first = held is not None and not catalog.has_read_page(book,
                                                               incarnation=held["incarnation"])
        finished = record_page(book, body.start, body.end, catalog, settings, source,
                               skimmed=body.skimmed)
        if body.skimmed or finished is None:          # skimmed, or a page in no chapter
            return sync_counter(book, catalog, settings, source)
        point, place = sync_counter(book, catalog, settings, source, with_place=True)
        # If chapters before this page were gone past, the app may ask once whether they were read.
        point = {**point, "skipped": skipped_before(place)}
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except RuntimeError as exc:
        raise HTTPException(409, "reading pass changed; reload before continuing") from exc
    except ValueError as exc:
        raise HTTPException(422, "page could not be verified against the source") from exc
    # The page is recorded above in every state; only asking for Mothli's background work
    # follows where the reader stands (ADR 0045 section 5).
    if (finished or first) and _going(request, catalog, owner_id):
        if finished:
            _finished(request, owner_id, book)
        else:
            _story_memory(request, owner_id, book)
    return point


@router.put("/read-chapters")
def put_read_chapters(book_id: uuid.UUID, body: ReadChapters, request: Request,
                      owner_id: OwnerId = Depends(_probation_open_writer_owner),
                      session: AuthenticatedSession = Depends(_session)):
    """The reader's own word: "I've read this" or "I haven't read this" for whole chapters. On
    probation (ADR 0052) only the first: "I haven't read this" undoes the owner's reading."""
    if not body.read:
        require_settled(session)
    catalog, source, settings = _bound(request, owner_id)
    book = str(book_id)
    try:
        mark_chapters(book, body.atoms, read=body.read, source=body.source, catalog=catalog,
                      settings=settings, worker=source)
        point = sync_counter(book, catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except ValueError as exc:
        raise HTTPException(422, "chapters could not be verified against the source") from exc
    if body.read and _going(request, catalog, owner_id):
        _finished(request, owner_id, book)
    return point


@router.get("/read-frontier")
def get_read_frontier(book_id: uuid.UUID, request: Request,
                      owner_id: OwnerId = Depends(_owner)):
    """Where the reader is in the read map; also brings the chapter counter in line with it."""
    catalog, source, settings = _bound(request, owner_id)
    try:
        return sync_counter(str(book_id), catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except ValueError as exc:
        raise HTTPException(409, "read boundary could not be verified against the source") from exc


@router.put("/read-frontier")
def put_read_frontier(book_id: uuid.UUID, body: ReadAnchor, request: Request,
                      owner_id: OwnerId = Depends(_probation_open_writer_owner)):
    """With the read map a page counts when it is read, not when it is reached: the anchor moves
    nothing, and the answer is the map's point, as locally."""
    catalog, source, settings = _bound(request, owner_id)
    try:
        return sync_counter(str(book_id), catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except RuntimeError as exc:
        raise HTTPException(409, "reading pass changed; reload before continuing") from exc
    except ValueError as exc:
        raise HTTPException(422, "page anchor could not be verified against the source") from exc


@router.post("/ask/stream")
def ask_the_book_stream(book_id: uuid.UUID, body: AskRequest, request: Request,
                        owner_id: OwnerId = Depends(_writer_mothli)):
    """Server-sent events: one ``sentence`` per checked sentence, then ``done`` or ``error``.

    The local route's body over the hosted adapters: the unchanged ``stream_read_prefix`` with this
    reader's catalog, story memory and source, and the platform's clients. A book that is not this
    reader's is refused with 404 while the read position is taken, before any model is called or
    anything is reserved. Behind the gate.
    """
    settings = request.app.state.settings
    # The condition the session reports as ``chat`` (``Settings.companion_chat``).
    if not settings.companion_chat():
        raise HTTPException(404, "streamed replies are not enabled")
    if body.read_frontier is None:
        raise HTTPException(422, "a streamed reply needs the confirmed read position")
    # One reply: once its first call is admitted under the caps, the rest of it finishes.
    catalog, source, settings = _bound(request, owner_id, ReplyCatalog)
    # One story memory per request: every sentence's check of this reply reads the same snapshot.
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    try:
        # ADR 0045 section 5: past the gate the reader is paying, so the question asks for the
        # book's story memory, and a reader who has become paying again has it built up to their
        # place as the read map gives it; their chapter notes are asked for after the reply, as
        # always.
        _story_memory(request, owner_id, str(book_id))
        events = stream_read_prefix(str(book_id), body, catalog, store, settings,
                                    request.app.state.platform_client, source,
                                    notes_builder=_notes_queue(request, owner_id),
                                    recollector=_recollector(request, owner_id),
                                    passages=_passages(request, owner_id, str(book_id)))
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    return StreamingResponse(
        ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/conversation")
def stored_conversation(book_id: uuid.UUID, request: Request,
                        owner_id: OwnerId = Depends(_mothli)):
    """What was said and shown in this book and may be shown again, oldest first: the local
    route's body over the hosted adapters, through the shared ``visible_turns`` (ADR 0041
    part 2). A turn is shown only while everything it was written from is still read. Behind
    the gate: an ended reader's chat panel holds the invitation in its place, and the turns are
    kept and shown through the same filter when they return (ADR 0045 sections 6 and 9); the
    copy of their data holds them meanwhile."""
    catalog, source, settings = _bound(request, owner_id)
    book = str(book_id)
    try:
        point, _chapters, _state, _manifest, record, read_map = read_snapshot(
            book, catalog, settings, source, include_text=False)
        turns = visible_turns(book, record, read_map, catalog, point=point, limit=80)
        points = turn_records(book, record, read_map, catalog, point, turns)[1]
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, "reading context changed; refresh before continuing") from exc
    # The local response, field for field: no turn id, which orders the conversation and is
    # never handed to the reader.
    return {"read_frontier": point, "turns": [
        {"role": turn["role"], "content": turn["content"], "atom": turn["atom"],
         "reaction": bool(turn["reaction"]), "created_at": turn["created_at"],
         **turn_passages(turn, points)} for turn in turns]}


@router.delete("/conversation", status_code=204)
def clear_conversation(book_id: uuid.UUID, request: Request,
                       owner_id: OwnerId = Depends(_writer_owner)):
    """Forget this book's conversation and how far it was looked at for recollections. Locally,
    with recollections on, what the reader said and nobody has looked at yet is distilled first;
    hosted clearing just deletes (ADR 0041 section 5): keeping it for a job would mean storing
    cleared text. Notes already kept stay."""
    catalog, _source, _settings = _bound(request, owner_id)
    book = str(book_id)
    try:
        if catalog.get_book(book) is None:
            raise HTTPException(404, "unknown book")
        catalog.clear_turns(book)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc


# ---- the story memory screens: the cast, a person's card, the story so far, progress (ADR 0042
# part 4). The bodies are the local ones (``app.memory_views``), over this reader's story memory.
# Each is behind the gate.

_BOOKMARK = Query(default=None, ge=0, description="explicit bookmark; clamped to the reader's place")


def _place(state) -> int:
    """The last chapter the views may show of this reader's book: the read map's
    ``finished_through``, and never past the chapter counter, which is ``memory_through``
    (ADR 0042 part 5): only the map writes it, and the door reads it as the place."""
    return min(state["bookmark"], state["finished_through"])


def _remembered(request: Request, owner_id: OwnerId, book: str, *, details=False, through=None):
    """The local views' route-boundary prologue (``_effective``) over the hosted adapters: a book
    of this reader's, its source checked against its story memory, then the place, how much
    memory is complete and how building it goes. ``(state, memory, place, durable, job)``.

    A book that is not this reader's is the same 404 as one that does not exist. Every book of
    theirs has story memory in principle (ADR 0044): before their first finished chapter it is
    the same empty one, whether or not an edition of their file exists, as locally for a book
    nothing was extracted from. How building goes (``job``) is told only while the reader has
    finished chapters the door does not hand them yet: that is the only time it can matter to
    them, and at any other time it would differ between the first reader of a file and a later
    one (the first's run is building the next chapter, a later one's has nothing to build).

    ``through`` is the last chapter a free taste shows (ADR 0066): the place and the memory both
    end there, and stopped work, which only a paying reader may resume, is ``unavailable``."""
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    catalog, source, settings = _bound(request, owner_id, store=store)
    try:
        _point, _read, state, manifest, _book, _held = read_snapshot(
            book, catalog, settings, source, include_text=False)
        with store.book(book) as mem:
            durable = mem.completion_frontier(manifest["atoms"])
        place = _place(state)
        if through is not None:
            place, durable = min(place, through), min(durable, through)
        state["incarnation"] = _book["incarnation"]
        state["numbers"] = content_numbers(manifest)
        job = store.memory_job(book, details=details) if durable < place else None
        if details and durable < place:
            if not settings.hosted_story_memory:
                job = "unavailable"
            elif not catalog.has_read_page(book, incarnation=_book["incarnation"]):
                job = "open"
            elif job is None:
                job = "interrupted"
            if through is not None and job in ("interrupted", "paused"):
                job = "unavailable"
    except (CompanionDatabaseBusy, StoryMemoryUnavailable) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except AtomSetMismatch as exc:
        raise HTTPException(409, "atom-set mismatch (re-import the book)") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, "story memory could not be verified against the source") from exc
    return state, ContentSnapshot(mem, manifest), place, durable, job


@router.get("/graph")
def story_graph(book_id: uuid.UUID, request: Request, bookmark: int | None = _BOOKMARK,
                owner_id: OwnerId = Depends(_mothli)):
    """The people met so far, and how they are tied: the local ``/graph``."""
    _state, memory, place, durable, _job = _remembered(request, owner_id, str(book_id))
    return graph_payload(memory, clamp(bookmark, place, durable))


@router.get("/character/{entity_id}")
def story_character(book_id: uuid.UUID, entity_id: str, request: Request,
                    bookmark: int | None = _BOOKMARK, reader: _Admitted = Depends(_tasting)):
    """One person's card: the local ``/character/{id}``. A person not met yet, a malformed id
    and an id of no one are the same 404."""
    _state, memory, place, durable, _job = _remembered(request, reader.owner_id, str(book_id),
                                                       through=reader.through)
    try:
        person = str(uuid.UUID(entity_id))
    except ValueError:
        person = None
    eff = clamp(bookmark, place, durable)
    card = person and character_payload(memory, eff, person)
    if not card:
        raise HTTPException(404, "unknown character")
    if eff < clamp(bookmark, place, place) or memory.view(eff).unremembered():
        card["partial"] = True
    return card


@router.post("/reminder")
def book_reminder(book_id: uuid.UUID, body: ReadAnchor | CompletedThrough, request: Request,
                  response: Response, reader: _Admitted = Depends(_writer_tasting)):
    response.headers["Cache-Control"] = "private, no-store"
    owner_id, through = reader
    if through is not None and through < (
            body.atom if isinstance(body, ReadAnchor) else body.bookmark):
        body = CompletedThrough(position_epoch=body.position_epoch, bookmark=through)
    book = str(book_id)
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    catalog, source, settings = _bound(request, owner_id, AtlasCatalog, store=store)

    def recover(window, gaps):
        state = {"incarnation": window.incarnation, "position_epoch": window.epoch}
        return _gap_notes(request, owner_id, book, state, gaps)
    try:
        return reminder(book, body, catalog, settings, source, store, present=ContentSnapshot,
                        recover=recover)
    except (CompanionDatabaseBusy, StoryMemoryUnavailable) as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except (AtomSetMismatch, ValueError, RuntimeError) as exc:
        raise HTTPException(409, "reading position could not be verified") from exc


@router.post("/answer-passage")
def answer_passage(book_id: uuid.UUID, body: PassageRequest | SavedPassages, request: Request, response: Response,
                   owner_id: OwnerId = Depends(_writer_mothli)):
    catalog, source, settings = _home(request, owner_id)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return resolve(str(book_id), body, catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except (LookupError, ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(404, "unknown passage") from exc


@router.post("/character/{entity_id}/last-scene")
def story_character_last_scene(book_id: uuid.UUID, entity_id: str, body: ReadAnchor, request: Request,
                               owner_id: OwnerId = Depends(_writer_mothli)):
    book = str(book_id)
    _state, memory, place, durable, _job = _remembered(request, owner_id, book)
    roster = entity_roster(memory, clamp(body.atom, place, durable))
    catalog, source, settings = _bound(request, owner_id)
    try:
        return lookup_scene(book, body, roster, entity_id, catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown character") from exc
    except ValueError as exc:
        raise HTTPException(409, "reading position could not be verified") from exc


def _atlas(book_id, body, request, owner_id, *, person=None):
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    catalog, worker, settings = _bound(request, owner_id, AtlasCatalog, store=store)
    try:
        return atlas(str(book_id), body, catalog, settings, worker, store,
                     present=ContentSnapshot, person=person)
    except (CompanionDatabaseBusy, StoryMemoryUnavailable) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown atlas entry") from exc
    except (AtomSetMismatch, ValueError, RuntimeError) as exc:
        raise HTTPException(409, "reading position or entry changed") from exc


@router.post("/atlas")
def story_atlas(book_id: uuid.UUID, body: AtlasRequest, request: Request,
                owner_id: OwnerId = Depends(_writer_mothli)):
    return _atlas(book_id, body, request, owner_id)


@router.post("/atlas/personal")
def personal_atlas(book_id: uuid.UUID, body: PersonalRequest, request: Request,
                   owner_id: OwnerId = Depends(_personal_writer)):
    return _atlas(book_id, body, request, owner_id)


@router.get("/entities")
def story_entities(book_id: uuid.UUID, request: Request, bookmark: int | None = _BOOKMARK,
                   reader: _Admitted = Depends(_tasting)):
    """The people, places, groups and things met so far: the local ``/entities``."""
    _state, memory, place, durable, _job = _remembered(request, reader.owner_id, str(book_id),
                                                       through=reader.through)
    eff = clamp(bookmark, place, durable)
    result = entities_payload(memory, eff)
    if memory.view(eff).unremembered():
        result["gaps"] = True
    return result


def _entity(value):
    """A path or body id as the door hands ids, or the given text (no one's id)."""
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(value)


@router.post("/character/{entity_id}/encounters")
def story_character_encounters(book_id: uuid.UUID, entity_id: str, body: EncountersRequest,
                               request: Request, owner_id: OwnerId = Depends(_writer_mothli)):
    """Where the pages read name someone or something, chapter by chapter: the local
    ``/encounters``."""
    if body.atlas or body.bookmark is not None:
        return _atlas(book_id, body, request, owner_id, person=entity_id)
    book = str(book_id)
    _state, memory, place, durable, _job = _remembered(request, owner_id, book)
    catalog, source, settings = _bound(request, owner_id)
    try:
        together = None if body.together is None else _entity(body.together)
        cast = encounter_cast(memory, clamp(body.anchor.atom, place, durable),
                              _entity(entity_id), together)
        return lookup_encounters(book, body, cast, catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown character") from exc
    except ValueError as exc:
        raise HTTPException(409, "reading position could not be verified") from exc


@router.post("/mentions")
def story_mentions(book_id: uuid.UUID, body: MentionsRequest, request: Request,
                   owner_id: OwnerId = Depends(_writer_mothli)):
    """Where the pages read name a name that has no card: the local ``/mentions``. Only the
    book's text the reader has read is looked at; story memory is not."""
    catalog, source, settings = _bound(request, owner_id)
    try:
        return lookup_mentions(str(book_id), body, catalog, settings, source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except LookupError as exc:
        raise HTTPException(404, "unknown book") from exc
    except ValueError as exc:
        raise HTTPException(409, "reading position could not be verified") from exc


def _gap_notes(request, owner_id, book, state, gaps, *, resume=None):
    """Only verified, full-chapter notes of this reader and reading pass can fill in
    the displayed synopsis. The edition, its gap and its cast are never modified."""
    result = {atom: {"recovery": "unavailable"} for atom in gaps}
    if not gaps:
        return result
    catalog, source, settings = _bound(request, owner_id)
    if not settings.hosted_story_memory or not settings.reader_conversation_jev:
        return result
    try:
        _, chapters, current, _, live, held = read_snapshot(book, catalog, settings, source)
        incarnation, epoch = state["incarnation"], state["position_epoch"]
        if (live["incarnation"] != incarnation or current["position_epoch"] != epoch
                or _place(current) < max(gaps)):
            raise HTTPException(409, "reading pass changed")
        eligible = [ch for ch in chapters if ch["ordinal"] in gaps and ch["whole"]]
        if not eligible:
            return result
        scope = (incarnation, epoch, max(ch["ordinal"] for ch in eligible), held)
        checked = {n["atom"]: n for n in catalog.get_chapter_notes(book, gap_scope=scope)
                   if n["version"] == VERSION}
        missing = set()
        for ch in eligible:
            atom = ch["ordinal"]
            note = checked.get(atom)
            if not note or note["source_hash"] != text_hash(ch["text"]):
                missing.add(atom)
            elif summary := " ".join(note["sentences"]).strip():
                result[atom] = {"recovery": "recovered", "recovered_summary": summary}
        if missing and catalog.has_read_page(book, incarnation=incarnation):
            if resume is not None and not _going(request, catalog, owner_id):
                return result
            states = _notes_queue(request, owner_id).gap_states(
                book, incarnation, epoch, missing, automatic=_notes_wanted(settings),
                held=held, request=resume)
            for atom, status in states.items():
                result[atom]["recovery"] = status
    except (psycopg.Error, CompanionDatabaseBusy) as exc:
        if resume is not None:
            raise _busy(exc) from exc
        return {atom: {"recovery": "unavailable"} for atom in gaps}
    except (LookupError, ValueError, RuntimeError):
        # The shared notes have already been verified. An unavailable supplement
        # must not take them down or offer a retry against an unverified source.
        return {atom: {"recovery": "unavailable"} for atom in gaps}
    return result


@router.get("/notes")
def story_notes(book_id: uuid.UUID, request: Request, bookmark: int | None = _BOOKMARK,
                reader: _Admitted = Depends(_tasting)):
    """The story so far, chapter by chapter: the local ``/notes``. A chapter Mothli could not
    make notes on (ADR 0042 section 2) is marked ``unremembered``, so the panel says so in
    place of its empty summary; local mode never keeps such a chapter."""
    _state, memory, place, durable, _job = _remembered(request, reader.owner_id, str(book_id),
                                                       through=reader.through)
    eff = clamp(bookmark, place, durable)
    notes = notes_payload(memory, eff)
    unremembered = set(memory.view(eff).unremembered())
    supplements = _gap_notes(request, reader.owner_id, str(book_id), _state, unremembered)
    for chapter in notes["chapters"]:
        if chapter["revealed_at"] in unremembered:
            chapter["unremembered"] = True
            chapter.update(supplements[chapter["revealed_at"]])
            if reader.through is not None and chapter["recovery"] == "available":
                chapter["recovery"] = "unavailable"    # asking for a recap is paid for (ADR 0066)
    return notes


@router.get("/ingest")
def story_progress(book_id: uuid.UUID, request: Request, reader: _Admitted = Depends(_tasting),
                   details: bool = False):
    """How many chapters' story memory is complete, and whether more is on its way (``running``)
    or waits for the next UTC day (``waiting``), told only while the reader has finished chapters
    whose notes they are not handed yet (``_remembered``): the local ``/ingest``."""
    state, _, _, durable, job = _remembered(request, reader.owner_id, str(book_id),
                                               details=details, through=reader.through)
    progress = ingest_payload(state["ingest_progress"], durable,
                              {"status": job or "idle", "flags": [], "error": None})
    if details and job:
        progress["message"] = {
            "queued": "I’ll pick up where I left off shortly.",
            "running": "I’m gathering the story so far. You can keep reading.",
            "retrying": "I’ll try again shortly.",
            "waiting": "I’ll pick up these notes again later.",
            "open": "Read a page of this book to start my notes.",
            "interrupted": "I got stuck along the way.",
            "paused": "I couldn’t finish my notes. You can try again in a few minutes.",
            "unavailable": "I can’t add more notes for this book right now.",
        }[job]
    return progress


class Taste(BaseModel):
    """The free taste in this book (ADR 0066): ``open`` when it is running here or there is
    something to show, ``read`` before a first chapter is read, ``waiting`` while the notes are
    being made, ``unavailable`` when there are none and none are coming. ``book_id`` and
    ``through`` are None until the reader has chosen."""

    status: Literal["open", "read", "waiting", "unavailable"]
    book_id: str | None
    through: int | None


def _warm_up_over(request: Request, owner_id: OwnerId) -> bool:
    """``gate.warm_up_over``. Only the sign-in role reads when a reader signed up; its repository
    is asynchronous, and the routes here run in a worker thread."""
    account_joined = request.app.state.auth_repository.account_joined
    try:
        joined = from_thread.run(partial(account_joined, owner_id=owner_id.value))
        return gate.warm_up_over(request.app.state.companion_dsn, owner_id, joined)
    except (CompanionDatabaseBusy, psycopg.Error) as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc


def _taste(request: Request, owner_id: OwnerId, session: AuthenticatedSession, book: str,
           *, start=False) -> dict:
    """Whether the reader may have their free taste in this book, and, with ``start``, choosing
    it while the answer is ``open``: a book with nothing to show never uses the taste up, nor,
    once no more notes will be made for this reader, one whose notes do not reach the last
    chapter of the taste. That is known only once they have finished it: that notes exist past a
    reader's place, from another reader of the file, is never told (ADR 0044)."""
    if not request.app.state.settings.hosted_free_taste:
        raise HTTPException(404, "the free taste is not enabled")
    _consented(request, owner_id, session)
    standing = _standing(request, owner_id)
    if standing["state"] == "paying":
        raise HTTPException(404, "the free taste is for readers without a plan")
    held = _held_taste(request, owner_id)
    if standing["state"] != "new" or held["book_id"] not in (None, book):
        raise gate.refusal(standing["why"])
    if held["book_id"] is not None:
        return {"status": "open", **held}
    state, memory, place, durable, job = _remembered(request, owner_id, book, details=True)
    counted = list(state["numbers"])[:TASTE_CHAPTERS]
    shown = min(place, durable)
    something = {n for n in counted if n <= shown} - set(memory.view(shown).unremembered())
    no_more = (not request.app.state.settings.hosted_story_memory or job == "unavailable"
               or _warm_up_over(request, owner_id))
    if something and (not no_more or shown >= counted[-1]):
        status = "open"
    elif no_more:
        status = "unavailable"
    elif counted and (counted[0] > place or job == "open"):
        status = "read"
    elif job in ("queued", "running", "retrying", "waiting"):
        status = "waiting"
    else:
        status = "unavailable"
    if start and status == "open":
        try:
            held = gate.start_taste(request.app.state.companion_dsn, owner_id, book, counted[-1])
        except (CompanionDatabaseBusy, psycopg.OperationalError) as exc:
            raise HTTPException(503, "the reading service is busy; try again shortly") from exc
        if held["book_id"] != book:            # another device chose another book first
            raise gate.refusal(standing["why"])
    return {"status": status, **held}


@router.get("/taste", response_model=Taste)
def free_taste(book_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_owner),
               session: AuthenticatedSession = Depends(_session)):
    return _taste(request, owner_id, session, str(book_id))


@router.post("/taste", response_model=Taste)
def start_free_taste(book_id: uuid.UUID, request: Request,
                     owner_id: OwnerId = Depends(_writer_owner),
                     session: AuthenticatedSession = Depends(_session)):
    """The reader's own word that this is the book. It cannot be moved. Closed on probation."""
    return _taste(request, owner_id, session, str(book_id), start=True)


@router.post("/ingest/retry")
def retry_story_memory(book_id: uuid.UUID, request: Request,
                       owner_id: OwnerId = Depends(_writer_mothli),
                       gap_atom: int | None = Query(default=None, ge=1, le=2147483647)):
    """Resume interrupted work or request a private synopsis of one published gap.
    Neither operation revises the edition. The worker rechecks the live reading map,
    edition, lease and spend limits."""
    book = str(book_id)
    state, memory, place, durable, work = _remembered(request, owner_id, book, details=True)
    if gap_atom is not None:
        if gap_atom not in memory.view(min(place, durable)).unremembered():
            raise HTTPException(404, "unknown chapter")
        gap = _gap_notes(request, owner_id, book, state, {gap_atom}, resume=gap_atom)
        return {"status": gap[gap_atom]["recovery"]}
    if work != "interrupted":
        return {"status": work or "idle"}
    catalog, _, _ = _bound(request, owner_id)
    if not _going(request, catalog, owner_id):
        raise HTTPException(409, "story memory unavailable")
    queue = StoryMemoryQueue(request.app.state.companion_dsn, owner_id)
    if not queue.ensure(book, manual=True):
        raise HTTPException(409, "could not resume story memory")
    return {"status": "queued"}


# ---- the reader across their books: the home chat, the profile, what Mothli remembers (part 7) ----

# Tagged as every tenant route, so the inventory gate counts it (test_tenant_postgres.py).
reader_router = APIRouter(prefix="/api/reader", tags=["hosted-library"])


class _NoHistory:
    """No reading history from other apps: what the home chat and the profile are given while
    ``HOSTED_HISTORY_IMPORT`` is off, so rows kept from an earlier "on" never reach a model."""

    __slots__ = ()

    def list(self, limit):
        return 0, []


def _history(request: Request, owner_id: OwnerId):
    """The reader's history from other apps (ADR 0059 part 8), or none while the feature is off."""
    if not request.app.state.settings.history_import():
        return _NoHistory()
    return HostedHistory(request.app.state.companion_dsn, owner_id)


def _home(request: Request, owner_id: OwnerId, catalog_type=HostedCompanionCatalog):
    """(catalog, source, settings) for the home conversation, or 404 while it is off (the local
    route's condition)."""
    if not request.app.state.settings.companion_chat():
        raise HTTPException(404, "the home conversation is not enabled")
    return _bound(request, owner_id, catalog_type)


def _remembering(request: Request, owner_id: OwnerId) -> HostedCompanionCatalog:
    """This reader's catalog for what Mothli remembers, or 404 while recollections are off."""
    settings = request.app.state.settings
    if not (settings.reader_recollections and settings.reader_read_map
            and settings.reader_page_context):
        raise HTTPException(404, "recollections are not enabled")
    return HostedCompanionCatalog(request.app.state.companion_dsn, owner_id)


@reader_router.post("/ask/stream")
def ask_home(body: HomeAsk, request: Request, owner_id: OwnerId = Depends(_writer_mothli)):
    """Server-sent events, as for a book: one ``sentence`` per checked sentence, then ``done`` or
    ``error``. The local route's body over the hosted adapters: the unchanged ``stream_home`` with
    this reader's shelf, story memory and sources, and the platform's clients. A reply that names
    a book from the free library carries it in ``suggested``, which the app offers to add through
    the hosted free library (part 11), as locally."""
    # One reply: once its first call is admitted under the caps, the rest of it finishes.
    catalog, source, settings = _home(request, owner_id, ReplyCatalog)
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    try:
        # As the local route, then capped for the prompt; suggestions still skip every one.
        _total, entries = _history(request, owner_id).list(limit=500)
        elsewhere = [entry for entry in with_shelf(entries, catalog, settings)
                     if not entry["book_id"]]
        events = stream_home(body, catalog, store, settings, request.app.state.platform_client,
                             source, fit_history(elsewhere),
                             recollector=_recollector(request, owner_id), known=elsewhere)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    return StreamingResponse(
        ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@reader_router.get("/conversation")
def home_conversation(request: Request, owner_id: OwnerId = Depends(_mothli)):
    """What was said on the home screen and may be shown again: see ``home_turns``. Behind the
    gate, as a book's stored conversation is."""
    catalog, source, settings = _home(request, owner_id)
    try:
        books = shelf_books(catalog, settings, source, include_text=False)
        points = {item["book"]["book_id"]: item["point"] for item in books}
        turns = home_turns(catalog, read_maps(books), points=points, limit=80)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    return {"turns": [{"role": turn["role"], "content": turn["content"], **turn_passages(turn, points),
                       "created_at": turn["created_at"]} for turn in turns]}


@reader_router.delete("/conversation", status_code=204)
def clear_home_conversation(request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    """Forget the home conversation, as for a book's: it is deleted, nothing of it is distilled
    afterwards, and notes already kept stay."""
    catalog, _source, _settings = _home(request, owner_id)
    try:
        catalog.clear_turns(None)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc


@reader_router.get("/profile")
def profile(request: Request, owner_id: OwnerId = Depends(_owner)):
    """The reader across their books, from the read map, and what they read in other apps while
    history import is on: the unchanged ``reader_profile``."""
    catalog, source, settings = _bound(request, owner_id)
    try:
        return reader_profile(catalog, settings, _history(request, owner_id), source)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc


@reader_router.get("/recollections")
def recollections(request: Request, owner_id: OwnerId = Depends(_owner)):
    """What Mothli remembers about the reader, newest first: the unchanged ``listed``. Each note's
    id is its public id; a note about pages no longer read is counted in ``hidden``."""
    catalog = _remembering(request, owner_id)
    try:
        return listed(catalog)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc


@reader_router.delete("/recollections/{public_id}", status_code=204)
def forget_recollection(public_id: str, request: Request,
                        owner_id: OwnerId = Depends(_writer_owner)):
    """Forget one note. Another reader's note, a missing one and a malformed id are the same 404."""
    catalog = _remembering(request, owner_id)
    try:
        forgotten = catalog.delete_recollection(public_id)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    if not forgotten:
        raise HTTPException(404, "unknown recollection")


@reader_router.delete("/recollections", status_code=204)
def forget_recollections(request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    """Forget every note, shown or held back, and everything said so far that might become one."""
    catalog = _remembering(request, owner_id)
    try:
        catalog.clear_recollections()
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
