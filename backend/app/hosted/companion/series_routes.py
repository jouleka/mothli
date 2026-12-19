"""Series routes in hosted mode, at the local paths (ADR 0065): the unchanged ``app.series`` over the
owner-bound adapters. Keeping books together is the reader's own shelf work and is never behind the
gate; what Mothli remembers of earlier volumes is, like every screen of story memory."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request

from app.hosted.companion import CompanionDatabaseBusy
from app.hosted.companion.memory import ContentSnapshot, HostedBookStore, StoryMemoryUnavailable
from app.hosted.companion.routes import _bound, _busy, _mothli, _personal_writer, _writer_mothli
from app.hosted.companion.store import AtlasCatalog, HostedCompanionCatalog
from app.hosted.tenant.api import _owner, _writer_owner
from app.hosted.tenant.models import OwnerId
from app.ingest.manifest import AtomSetMismatch
from app.series import (
    HistoryRequest,
    NotTogether,
    SamePerson,
    SeriesEdit,
    decide,
    earlier_payload,
    history_payload,
    refresher_payload,
    shelf_payload,
)

# Tagged as every tenant route, so the inventory gate counts it (test_tenant_postgres.py).
router = APIRouter(prefix="/api/series", tags=["hosted-library"])
book_router = APIRouter(prefix="/api/books/{book_id}", tags=["hosted-library"])


def _catalog(request: Request, owner_id: OwnerId) -> HostedCompanionCatalog:
    return HostedCompanionCatalog(request.app.state.companion_dsn, owner_id)


def _answer(body, *args):
    """One body, with the companion routes' answers for what can go wrong."""
    try:
        return body(*args)
    except CompanionDatabaseBusy as exc:
        raise _busy(exc) from exc
    except StoryMemoryUnavailable as exc:
        raise HTTPException(503, "the reading service is busy; try again shortly") from exc
    except LookupError as exc:
        raise HTTPException(404, "not in a series") from exc
    except (AtomSetMismatch, ValueError, RuntimeError) as exc:
        raise HTTPException(409, "reading context changed; refresh before continuing") from exc


def _shelf(catalog):
    return shelf_payload(catalog, catalog.series_outlines())


@router.get("")
def list_series(request: Request, owner_id: OwnerId = Depends(_owner)):
    return _answer(_shelf, _catalog(request, owner_id))


def _save(request, owner_id, series_id, body):
    catalog = _catalog(request, owner_id)
    _answer(lambda: catalog.save_series(
        series_id, name=body.name, revision=body.revision,
        books=[(book.book_id, book.number) for book in body.books]))
    return _answer(_shelf, catalog)


@router.post("", status_code=201)
def create_series(body: SeriesEdit, request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    return _save(request, owner_id, None, body)


@router.post("/not-together", status_code=204)
def not_together(body: NotTogether, request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    _answer(_catalog(request, owner_id).clear_series_hints, body.book_ids)


@router.put("/{series_id}")
def edit_series(series_id: uuid.UUID, body: SeriesEdit, request: Request,
                owner_id: OwnerId = Depends(_writer_owner)):
    return _save(request, owner_id, str(series_id), body)


@router.delete("/{series_id}", status_code=204)
def dissolve_series(series_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_writer_owner)):
    if not _answer(_catalog(request, owner_id).delete_series, str(series_id)):
        raise HTTPException(404, "unknown series")


def _desk(request: Request, owner_id: OwnerId):
    store = HostedBookStore(request.app.state.companion_dsn, owner_id)
    catalog, source, settings = _bound(request, owner_id, AtlasCatalog, store=store)
    return catalog, settings, source, store, ContentSnapshot


@book_router.get("/earlier")
def earlier(book_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_mothli)):
    return _answer(earlier_payload, _desk(request, owner_id), str(book_id))


@book_router.get("/refresher")
def refresher(book_id: uuid.UUID, request: Request, owner_id: OwnerId = Depends(_mothli)):
    return _answer(refresher_payload, _desk(request, owner_id), str(book_id))


@book_router.post("/earlier/{entity_id}")
def history(book_id: uuid.UUID, entity_id: uuid.UUID, body: HistoryRequest, request: Request,
            owner_id: OwnerId = Depends(_writer_mothli)):
    return _answer(history_payload, _desk(request, owner_id), str(book_id), str(entity_id), body.together)


@book_router.put("/earlier/{entity_id}", status_code=204)
def same_person(book_id: uuid.UUID, entity_id: uuid.UUID, body: SamePerson, request: Request,
                owner_id: OwnerId = Depends(_personal_writer)):
    _answer(decide, _desk(request, owner_id), str(book_id), str(entity_id), body)
