"""Series routes (ADR 0065): the reader's lists of books that belong together, and inside a volume
what they met in the ones before it. The bodies are ``app.series``, which hosted mode calls too."""
from fastapi import APIRouter, Depends, HTTPException

from app.deps import book_lifecycle, get_catalog, get_settings, get_worker
from app.deps import get_content_store as get_store
from app.ingest.manifest import AtomSetMismatch, load_manifest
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

router = APIRouter(prefix="/api/series", tags=["series"])
book_router = APIRouter(prefix="/api/books/{book_id}", tags=["series"], dependencies=[Depends(book_lifecycle)])


def _shelf(catalog, settings):
    outlines = {}
    for one in catalog.list_series():
        for book in one["books"]:
            book_id = book["book_id"]
            record = catalog.get_book(book_id)
            place = catalog.get_read_position(book_id, incarnation=record["incarnation"])
            try:
                manifest = load_manifest(settings.data_dir, book_id)
            except (AtomSetMismatch, OSError):
                continue
            outlines[book_id] = manifest, catalog.get_state(book_id)["bookmark"], place[0] if place else 0
    return shelf_payload(catalog, outlines)


@router.get("")
def list_series(catalog=Depends(get_catalog), settings=Depends(get_settings)):
    return _shelf(catalog, settings)


def _saved(catalog, settings, series_id, body):
    try:
        catalog.save_series(series_id, name=body.name, revision=body.revision,
                            books=[(book.book_id, book.number) for book in body.books])
    except ValueError as exc:
        raise HTTPException(409, "the series changed; look at it again") from exc
    return _shelf(catalog, settings)


@router.post("", status_code=201)
def create_series(body: SeriesEdit, catalog=Depends(get_catalog), settings=Depends(get_settings)):
    return _saved(catalog, settings, None, body)


@router.put("/{series_id}")
def edit_series(series_id: str, body: SeriesEdit, catalog=Depends(get_catalog), settings=Depends(get_settings)):
    return _saved(catalog, settings, series_id, body)


@router.delete("/{series_id}", status_code=204)
def dissolve_series(series_id: str, catalog=Depends(get_catalog)):
    if not catalog.delete_series(series_id):
        raise HTTPException(404, "unknown series")


@router.post("/not-together", status_code=204)
def not_together(body: NotTogether, catalog=Depends(get_catalog)):
    """The reader says no to a suggestion: their files are not asked again."""
    catalog.clear_series_hints(body.book_ids)


def _desk(catalog=Depends(get_catalog), settings=Depends(get_settings), worker=Depends(get_worker),
          store=Depends(get_store)):
    if not (settings.reader_page_context and settings.reader_read_map):
        raise HTTPException(404, "the read map is not enabled")
    return catalog, settings, worker, store, None


def _answer(body, *args):
    try:
        return body(*args)
    except LookupError as exc:
        raise HTTPException(404, "not in a series") from exc
    except (AtomSetMismatch, ValueError, RuntimeError) as exc:
        raise HTTPException(409, "reading context changed; refresh before continuing") from exc


@book_router.get("/earlier")
def earlier(book_id: str, desk=Depends(_desk)):
    return _answer(earlier_payload, desk, book_id)


@book_router.get("/refresher")
def refresher(book_id: str, desk=Depends(_desk)):
    return _answer(refresher_payload, desk, book_id)


@book_router.post("/earlier/{entity_id}")
def history(book_id: str, entity_id: str, body: HistoryRequest, desk=Depends(_desk)):
    return _answer(history_payload, desk, book_id, entity_id, body.together)


@book_router.put("/earlier/{entity_id}", status_code=204)
def same_person(book_id: str, entity_id: str, body: SamePerson, desk=Depends(_desk)):
    _answer(decide, desk, book_id, entity_id, body)
