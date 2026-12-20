"""Ingestion status route (ADR 0007 D-A11): marker-validated progress plus the worker's in-process
status/flags (blocked gates and legacy partial state surface here — never silently)."""
from fastapi import APIRouter, Depends, HTTPException

from app.deps import book_lifecycle, get_catalog, get_settings, get_store, get_worker
from app.ingest.manifest import AtomSetMismatch, assert_matches_store, load_manifest
from app.memory_views import ingest_payload

router = APIRouter(prefix="/api/books/{book_id}", tags=["ingest"])


@router.post("/ingest/retry", dependencies=[Depends(book_lifecycle)])
def retry_ingest(book_id: str, catalog=Depends(get_catalog), worker=Depends(get_worker),
                 settings=Depends(get_settings)):
    state = catalog.get_state(book_id)
    if state is None:
        raise HTTPException(404, "unknown book")
    with worker.book_lifecycle(book_id):
        current = worker.status(book_id)
        if not settings.reader_memory_ingest or current["status"] == "blocked":
            return {"status": "unavailable"}
        if current["status"] == "running" or "retrying" in current.get("flags", []):
            return {"status": "running"}
        if current["status"] == "error" and "interrupted" not in current.get("flags", []):
            return {"status": "unavailable"}
        # A restart clears worker status. Validate even a cached parse against the actual file
        # and its import before allowing an idle retry.
        try:
            worker.verified_source(book_id, catalog.get_book(book_id))
        except (ValueError, AtomSetMismatch, OSError) as exc:
            raise HTTPException(409, "story memory unavailable") from exc
        worker.enqueue(book_id, state["bookmark"])
    return {"status": worker.status(book_id)["status"]}


@router.get("/ingest", dependencies=[Depends(book_lifecycle)])
def ingest_status(book_id: str, catalog=Depends(get_catalog), worker=Depends(get_worker),
                  store=Depends(get_store), settings=Depends(get_settings), details: bool = False):
    st = catalog.get_state(book_id)
    if st is None:
        raise HTTPException(404, "unknown book")
    w = worker.status(book_id)
    try:
        manifest = load_manifest(settings.data_dir, book_id)
        with store.book(book_id) as mem:
            assert_matches_store(manifest, mem)
            durable = mem.completion_frontier(manifest["atoms"])
    except AtomSetMismatch as e:
        raise HTTPException(409, "atom-set mismatch (re-import the book)") from e
    result = ingest_payload(st["ingest_progress"], durable, w)
    if details and result["ingest_progress"] < st["bookmark"]:
        status = w["status"]
        if not settings.reader_memory_ingest or status == "blocked":
            status = "unavailable"
        elif "retrying" in result["flags"]:
            status = "retrying"
        elif status == "idle" or (status == "error" and "interrupted" in result["flags"]):
            status = "interrupted"
        result["status"] = status
        result["message"] = {
            "running": "I’m gathering the story so far. You can keep reading.",
            "retrying": "I’ll try again shortly.",
            "interrupted": "I got stuck along the way.",
        }.get(status, "I can’t add more notes for this book right now.")
    return result
