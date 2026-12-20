"""The ingestion WORKER (ADR 0007 D-A3 + LIT-7): turns a bookmark advance into
per-chapter Module C ingestion, off the request path, serialized per book, with the LLM strictly
OUTSIDE the per-book lock:

    (1) read inputs under the lock  ->  (2) release + LLM/embedding work  ->  (3) short commit under
    the lock. ``_engaged``/the lock are never held across IO.

The preparation phase computes model identity, the RAG chunk vector, and layer-4 resolution through a
per-chapter ``_MemoEmbed`` outside the lock. The commit API then accepts prepared values only: no model,
embedding, resolver, or catalog callback is reachable while ``Store.book()`` is held.

GATES (fail closed, surfaced via GET /ingest — never silently skipped):
  * a segmentation flag of the COVERAGE-GAP / ANCHOR-RESOLUTION-FAILURE class BLOCKS ingestion
    (facts stamped against a wrong atom could leak a later chapter's prose — the ADR-routed gate);
  * the fresh segmentation of the stored source.epub must MATCH the import-time manifest by
    ``(ordinal, key, char_len)`` (the worker-side D-A10 atom-set check) — drift blocks.

Crash-resume (LIT-7): every chapter's memory rows and append-once marker commit in one transaction.
A re-run skips fully committed chapters and retries an interrupted chapter from zero derived rows.
Malformed structured output is schema-validated before any write, retried once after bounded backoff,
then surfaced as an error; the next enqueue resumes at the same chapter.

Concurrency: single-flight per book — one running task per book_id; a new enqueue only raises the
target the running task re-checks each loop. Different books ingest in parallel (the executor pool).
"""

import hashlib
import os
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.llm.client import ProviderUnavailable
from app.cost import usd_of
from app.ingest.chapter_extraction import ChapterExtraction
# Names moved to ``chapter_extraction`` and still imported from here by callers and tests.
from app.ingest.chapter_extraction import (  # noqa: F401
    _GROUNDING_REPAIR_INSTRUCTION,
    _MemoEmbed,
    _REPAIR_FEEDBACK_END,
    _REPAIR_FEEDBACK_START,
)
from app.ingest.extraction.chapter_text import segment_for_ingest
from app.ingest.manifest import load_manifest, position_length, source_epub_path

_GATING = ("coverage gap", "anchor resolution")
_RETRY_AFTER = 30


def _transient(exc):
    # A review failure can wrap the underlying provider exception.
    while exc is not None:
        if isinstance(exc, ProviderUnavailable):
            return exc.kind in ("network", "service", "rate_limit")
        exc = exc.__cause__
    return False


class _IngestStopping(RuntimeError):
    """Internal cooperative exit between provider calls; never a failed chapter receipt."""


class _LifecycleLockEntry:
    """A per-book lifecycle lock plus references held by both holders and blocked waiters."""

    def __init__(self):
        self.lock = threading.RLock()
        self.refcount = 0


def _usd_of(model, usage):
    """Compatibility seam retained for callers/tests; LIT-21 owns the pricing table."""
    return usd_of(model, usage)



class IngestWorker:
    def __init__(self, store, catalog, client, settings, executor=None, sleep=None):
        from app.content_scope import ContentStore
        self._store = ContentStore(store, settings.data_dir) if store is not None else None
        self._catalog = catalog
        self._client = client
        self._settings = settings
        self._own_executor = executor is None
        self._executor = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix="ingest")
        self._sleep = sleep or time.sleep
        self._mu = threading.Lock()                  # guards _state/_running (not the per-book lock)
        self._state = {}                             # book_id -> {status, error, flags, target, generation}
        self._running = set()
        self._retries = {}
        self._verified = {}                          # book_id -> (incarnation, generation, validated ordinal)
        self._lifecycle_locks = {}                   # book_id -> lifecycle lock entry
        self._segcache_max = getattr(settings, "segmentation_cache_max_entries", 8)
        self._segcache = OrderedDict()                # (book_id, incarnation) -> (result, chapters)
        self._segcache_mu = threading.Lock()
        self._stopping = threading.Event()

    # ---- public ------------------------------------------------------------
    def enqueue(self, book_id, target_ordinal):
        """Called by PUT /position to validate/ingest through the bookmark. Single-flight: raises the
        target of a running task instead of stacking a second one."""
        if self._stopping.is_set():
            return False
        submit = False
        with self.book_lifecycle(book_id):
            book = self._catalog.get_book(book_id) if self._catalog is not None else None
            incarnation = book["incarnation"] if book is not None else None
            with self._mu:
                if self._stopping.is_set():
                    return False
                st = self._state.setdefault(book_id, {"status": "idle", "error": None,
                                                      "flags": [], "target": 0, "generation": 0,
                                                      "incarnation": incarnation})
                if st["incarnation"] != incarnation:
                    st = {"status": "idle", "error": None, "flags": [], "target": 0,
                          "generation": 0, "incarnation": incarnation}
                    self._state[book_id] = st
                    self.invalidate_book(book_id)
                target_ordinal = int(target_ordinal)
                # A previous failed attempt may have targeted a now-rewound bookmark.
                if st["flags"] == ["interrupted"]:
                    st["target"] = target_ordinal
                else:
                    st["target"] = max(st["target"], target_ordinal)
                if book_id in self._retries:
                    if st["flags"] in (["retrying"], ["retried"]):
                        # The timer already owns the next attempt at this incarnation.
                        return
                    self._retries.pop(book_id).cancel()
                st["generation"] += 1
                self._verified[book_id] = (incarnation, st["generation"], 0)
                st["error"] = None
                st["flags"] = []
                st["status"] = "running"
                if book_id not in self._running:
                    self._running.add(book_id)
                    submit = True
                generation, incarnation = st["generation"], st["incarnation"]
        if submit:
            self._submit(book_id, generation, incarnation)

    def _submit(self, book_id, generation, incarnation):
        while True:
            try:
                self._executor.submit(self._run, book_id)
                return
            except Exception as e:
                successor = self._after_failure(
                    book_id, generation, incarnation, f"submit failed: {type(e).__name__}: {e}"
                )
                if successor is None:
                    return
                generation, incarnation = successor

    def _after_failure(self, book_id, generation, incarnation, error, *, transient=False):
        with self._mu:
            st = self._state[book_id]
            self._running.discard(book_id)
            if self._stopping.is_set():
                st["status"], st["error"] = "idle", None
                return None
            if st["incarnation"] != incarnation or st["generation"] > generation:
                st["status"], st["error"] = "running", None
                self._running.add(book_id)
                return st["generation"], st["incarnation"]
            st["status"], st["error"] = "error", error
            if transient and "retried" not in st["flags"]:
                # A single delayed retry, outside the two extraction threads. Only an explicit
                # enqueue (a new generation) can start a new retry budget.
                timer = threading.Timer(_RETRY_AFTER, self._resume, (book_id, generation, incarnation))
                timer.daemon = True
                self._retries[book_id] = timer
                st["flags"] = ["retrying"]
                timer.start()
            elif transient:
                st["flags"] = ["interrupted"]
            else:
                st["flags"] = []
            return None

    def _resume(self, book_id, generation, incarnation):
        with self.book_lifecycle(book_id):
            with self._mu:
                st = self._state[book_id]
                if self._retries.get(book_id) is not threading.current_thread():
                    return
                if self._stopping.is_set() or st["generation"] != generation:
                    del self._retries[book_id]
                    return
                st.update(status="running", flags=["retried"], error=None)
                self._running.add(book_id)
        try:
            self._submit(book_id, generation, incarnation)
        finally:
            with self._mu:
                if self._retries.get(book_id) is threading.current_thread():
                    del self._retries[book_id]

    def status(self, book_id):
        book = self._catalog.get_book(book_id) if self._catalog is not None else None
        incarnation = book["incarnation"] if book is not None else None
        with self._mu:
            st = dict(self._state.get(book_id) or {"status": "idle", "error": None, "flags": []})
        if st.get("incarnation") != incarnation:
            return {"status": "idle", "error": None, "flags": []}
        st.pop("target", None)
        st.pop("generation", None)
        st.pop("incarnation", None)
        return st

    def validated_frontier(self, book_id):
        """Highest contiguous marker-validated ordinal for this catalog incarnation."""
        book = self._catalog.get_book(book_id)
        if book is None:
            return 0
        with self._mu:
            cached = self._verified.get(book_id)
            state = self._state.get(book_id)
            if (cached is None or state is None or cached[0] != book["incarnation"]
                    or cached[1] != state["generation"]):
                return 0
            return cached[2]

    def _require_incarnation(self, book_id, incarnation):
        if self._catalog is None:
            return
        book = self._catalog.get_book(book_id)
        if book is None or book["incarnation"] != incarnation:
            raise RuntimeError(f"stale catalog incarnation for book {book_id!r}")
        self._require_worker_incarnation(book_id, incarnation)

    def _require_worker_incarnation(self, book_id, incarnation):
        with self._mu:
            if self._state[book_id]["incarnation"] != incarnation:
                raise RuntimeError(f"stale worker incarnation for book {book_id!r}")

    def _publish_validated(self, book_id, incarnation, generation, ordinal):
        self._require_incarnation(book_id, incarnation)
        with self._mu:
            state = self._state[book_id]
            if state["incarnation"] != incarnation or state["generation"] != generation:
                raise RuntimeError(f"stale worker generation for book {book_id!r}")
            self._verified[book_id] = (incarnation, generation, ordinal)

    @contextmanager
    def book_lifecycle(self, book_id):
        """Order enqueue/worker commit against deletion without nesting either database lock."""
        with self._mu:
            entry = self._lifecycle_locks.get(book_id)
            if entry is None:
                entry = self._lifecycle_locks[book_id] = _LifecycleLockEntry()
            entry.refcount += 1
        try:
            with entry.lock:
                yield
        finally:
            with self._mu:
                entry.refcount -= 1
                if entry.refcount == 0 and self._lifecycle_locks.get(book_id) is entry:
                    del self._lifecycle_locks[book_id]

    def shutdown(self):
        self._stopping.set()
        with self._mu:
            timers = list(self._retries.values())
            for book_id, timer in self._retries.items():
                timer.cancel()
                self._state[book_id].update(status="idle", flags=[], error=None)
            self._retries.clear()
        # A timer already past its cancellation point might still be submitting work.
        for timer in timers:
            timer.join()
        if self._own_executor:
            self._executor.shutdown(wait=True, cancel_futures=True)
        with self._mu:
            for book_id in self._running:
                self._state[book_id]["status"] = "idle"
            self._running.clear()

    def _check_stopping(self):
        if self._stopping.is_set():
            raise _IngestStopping()

    def invalidate_book(self, book_id):
        """Drop segmentation results for every incarnation of one book (delete/re-import hook)."""
        with self._segcache_mu:
            for key in [candidate for candidate in self._segcache if candidate[0] == book_id]:
                del self._segcache[key]

    def segmentation_cache_size(self):
        with self._segcache_mu:
            return len(self._segcache)

    # ---- the worker task -----------------------------------------------------
    def _run(self, book_id):
        """The exit decision and the ``_running`` discard are ONE ``_mu`` critical section (review
        pass-1 HIGH — the lost wakeup): an ``enqueue`` that raises the target either lands before the
        section (the loop re-checks and continues) or after it (the book is no longer in ``_running``,
        so the enqueue submits a fresh task). There is no window in which a raised target is dropped
        with ``status='done'``. If a newer enqueue generation arrives during a failing call, it is
        resubmitted exactly once; the same failed generation is never blindly retried."""
        generation = -1
        incarnation = None
        try:
            while True:
                self._check_stopping()
                with self._mu:
                    target = self._state[book_id]["target"]
                    generation = self._state[book_id]["generation"]
                    incarnation = self._state[book_id]["incarnation"]
                    resumed = "retried" in self._state[book_id]["flags"]
                if resumed and self._catalog is not None:
                    # A rewind during backoff may not enqueue. Recheck the saved target
                    # before paying again, as the hosted worker rechecks the read map.
                    current = self._catalog.get_state(book_id)
                    if current is None or not self._settings.reader_memory_ingest:
                        raise _IngestStopping()
                    self._require_incarnation(book_id, incarnation)
                    self.verified_source(book_id, self._catalog.get_book(book_id))
                    with self._mu:
                        state = self._state[book_id]
                        if state["generation"] != generation or state["incarnation"] != incarnation:
                            continue
                        target = state["target"] = min(state["target"], current["bookmark"])
                validated = self._ingest_upto(book_id, target, incarnation, generation)
                with self._mu:
                    state = self._state[book_id]
                    if state["incarnation"] != incarnation or state["generation"] != generation:
                        continue
                    if validated is None:                         # blocked (status already set)
                        self._running.discard(book_id)
                        return
                    if self._state[book_id]["target"] <= validated:
                        self._state[book_id]["status"] = "done"
                        self._state[book_id]["flags"] = []
                        self._state[book_id]["error"] = None      # a successful run clears stale errors
                        self._running.discard(book_id)
                        break
        except _IngestStopping:
            with self._mu:
                self._running.discard(book_id)
                if book_id in self._state:
                    self._state[book_id]["status"] = "idle"
                    self._state[book_id]["error"] = None
        except Exception as e:                       # surface, never crash the pool silently
            successor = self._after_failure(
                book_id, generation, incarnation, f"{type(e).__name__}: {e}", transient=_transient(e)
            )
            if successor is not None:
                self._submit(book_id, *successor)

    def _segmented(self, book_id, incarnation=None):
        if incarnation is None and self._catalog is not None:
            book = self._catalog.get_book(book_id)
            incarnation = book["incarnation"] if book is not None else None
        cache_key = (book_id, incarnation)
        with self._segcache_mu:
            cached = self._segcache.get(cache_key)
            if cached is not None:
                self._segcache.move_to_end(cache_key)
                return cached
        src = os.path.join(self._settings.data_dir, "books", book_id, "source.epub")
        segmented = segment_for_ingest(src, book_id)       # expensive parse stays outside cache lock
        with self._segcache_mu:
            cached = self._segcache.get(cache_key)
            if cached is not None:
                self._segcache.move_to_end(cache_key)
                return cached
            self._segcache[cache_key] = segmented
            while len(self._segcache) > self._segcache_max:
                self._segcache.popitem(last=False)
            return segmented

    def verified_source(self, book_id, book):
        """(manifest, chapters) of a book whose stored EPUB still matches its import.

        ``book`` is the catalog's row; its ``book_id`` names the storage, never the route.
        """
        storage_id = book["book_id"]
        manifest = load_manifest(self._settings.data_dir, book_id)
        # A cached parse must never keep authorizing text after its source has changed on disk.
        try:
            books_root = (Path(self._settings.data_dir) / "books").resolve()
            # The catalog owns storage identity. Never derive a filesystem path directly
            # from the route parameter, even after separately checking its manifest.
            source_path = Path(source_epub_path(self._settings.data_dir, storage_id)).resolve()
            source_path.relative_to(books_root)
            with source_path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
        except (OSError, ValueError) as exc:
            raise ValueError("source is unavailable") from exc
        if book.get("file_hash") and digest != book["file_hash"]:
            raise ValueError("source no longer matches its import")
        chapters = self.source_chapters(book_id)
        return manifest, chapters

    def source_chapters(self, book_id):
        """Exact canonical source, shared bounded parse cache; callers MUST apply a read boundary."""
        result, chapters = self._segmented(book_id)
        if self._gate(book_id, result, chapters):
            raise ValueError("source no longer matches its import manifest")
        from app.ingest.manifest import assert_matches_store
        with self._store.book(book_id) as mem:
            assert_matches_store(load_manifest(self._settings.data_dir, book_id), mem)
        return chapters

    def _gate(self, book_id, result, chapters):
        """The fail-closed pre-ingest gates. Returns the blocking reason or None."""
        gating = [str(f) for f in result.flags if any(g in str(f).lower() for g in _GATING)]
        if gating:
            return gating
        manifest = load_manifest(self._settings.data_dir, book_id)
        if (result.content_language != manifest["content_language"]
                and manifest["_content_language_recorded"]):
            return ["ATOM-SET MISMATCH: the stored source.epub declares a different content "
                    "language than the import-time manifest (D-A10) — re-import the book"]
        fresh = [(c["ordinal"], c["key"], position_length(c.get("text"))) for c in chapters]
        want = [(a["ordinal"], a["key"], a["char_len"]) for a in manifest["atoms"]]
        if fresh != want:
            return ["ATOM-SET MISMATCH: the stored source.epub segments differently than the "
                    "import-time manifest (D-A10) — re-import the book"]
        return None

    def _chapter_extraction(self):
        """The shared per-chapter extraction, over this worker's catalog, client and settings."""
        return ChapterExtraction(self._catalog, self._client, self._settings,
                                 self._check_stopping, self._sleep)

    def _complete_extraction(self, *args, **kwargs):
        """Forward to the moved extraction; kept for callers and tests that reach it here."""
        return self._chapter_extraction()._complete_extraction(*args, **kwargs)

    def _ingest_upto(self, book_id, target, incarnation=None, generation=None):
        """Validate/ingest chapters through ``target`` per D-A3. Returns the validated frontier reached
        in this call—not potentially stale catalog progress—or None when blocked."""
        if incarnation is None:
            incarnation = self._catalog.get_book(book_id)["incarnation"]
        if generation is None:
            with self._mu:
                generation = self._state[book_id]["generation"]
        self._require_incarnation(book_id, incarnation)
        self._publish_validated(book_id, incarnation, generation, 0)
        result, chapters = self._segmented(book_id, incarnation)
        blocked = self._gate(book_id, result, chapters)
        self._require_incarnation(book_id, incarnation)
        highest = max((ch["ordinal"] for ch in chapters), default=0)
        if target > highest:
            raise ValueError(f"ingest target {target} exceeds final chapter ordinal {highest}")
        if blocked:
            with self._mu:
                state = self._state[book_id]
                if state["incarnation"] == incarnation and state["generation"] == generation:
                    state["status"] = "blocked"
                    state["flags"] = blocked
            return None
        validated = self._chapter_extraction().ingest_through(
            book_id, chapters, target, store=self._store, incarnation=incarnation,
            generation=generation, require_incarnation=self._require_incarnation,
            require_worker_incarnation=self._require_worker_incarnation,
            publish_validated=self._publish_validated, book_lifecycle=self.book_lifecycle,
        )
        self._require_incarnation(book_id, incarnation)
        return validated
