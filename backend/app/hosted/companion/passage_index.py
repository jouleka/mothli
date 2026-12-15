"""Building the passage index (ADR 0060 section 10): the ``passage_index`` job and its backfill.

A run reads the claimed reader's own copy of the book through the tenant role, checks it is the
file and split the set is for, and embeds the windows of the content chapters the set does not
have yet, in order, up to the reader's frontier: the furthest chapter in which they have read
anything, plus ``FRONTIER_AHEAD`` content chapters. The door can only ever hand out windows a
reader has read in full, so nothing is built far past where readers are. A chapter's windows are
stored in batches of ``RENEW_EVERY``, each in one transaction that checks and renews the run's
hold, and the chapter's row goes in with its last batch: readers are served a chapter only once
it is whole, and a run that stops mid-chapter leaves the next run to go on from the windows
already stored.

A run stores no new batch after ``RUN_SECONDS`` (it always stores one) and asks for its next run,
so many books take turns and one long chapter does not hold the worker. It holds the set while
it builds, so two readers of one file never build the same windows twice. It spends nothing: the
model runs on this server. A run whose set is already complete (every content chapter in, as
for a catalogue book built ahead, ADR 0062) ends at once: no file read, no model, no next run.

    python -m app.hosted.companion.passage_index backfill

asks for one run per live book with a page read, for readers Mothli does background work for,
run in the worker's container once, when ``HOSTED_PASSAGE_INDEX`` is turned on.
"""

from __future__ import annotations

import argparse
import time
import uuid
from datetime import timedelta

from app.content_scope import is_content
from app.hosted.companion.jobs import ChapterNotesQueue
from app.hosted.companion.source import HostedBookSource
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.jobs import ClaimedJob, PostgresWorkerRepository, SanitizedFailure
from app.hosted.passage_sets import FileUnknownForIndex, HoldLost
from app.hosted.tenant.models import OwnerId
from app.hosted.worker import HandledJobFailure
from app.ingest.extraction import chapter_text
from app.passage_embedder import PassageModelError, embedder_for
from app.passage_models import passage_model
from app.retrieval_passages import PASSAGE_INDEX_VERSION, normalize_source, passage_windows

# Below story memory and notes (COMPANION_PRIORITY 10), so it fills the gaps between them.
PASSAGE_INDEX_PRIORITY = 5
# Content chapters built past the furthest chapter the reader has read anything in.
FRONTIER_AHEAD = 2
# A run stores no new batch of windows after this long, inside a chapter or between two, and
# asks for its next run; it always stores at least one batch.
RUN_SECONDS = 60.0
# Windows per batch: each batch is embedded, then stored in one transaction that checks and
# renews the set's hold; the job's lease is renewed before each.
RENEW_EVERY = 20
# Another run holds the set: this reader's next run comes this much later.
BUSY_WAIT = timedelta(minutes=2)


class PassageIndexQueue(ChapterNotesQueue):
    """One hosted reader's passage-index queue: ``ensure`` asks for their book's file to be
    indexed as far as they have read, plus ``FRONTIER_AHEAD`` chapters. One waits at most."""

    __slots__ = ()
    KIND, KEY, PRIORITY = "passage_index", "passage-index", PASSAGE_INDEX_PRIORITY


def frontier(manifest, chapters, read_map) -> list[dict]:
    """The content chapters a run for this reader may build, in order: every content chapter up
    to the furthest chapter with anything in the reader's read map, and the next
    ``FRONTIER_AHEAD`` content chapters. None when nothing is read."""
    furthest = max((atom for atom, ranges in read_map.items() if ranges), default=0)
    if furthest < 1:
        return []
    content = [chapter for chapter in chapters
               if is_content(manifest["atoms"][chapter["ordinal"] - 1])]
    reached = [chapter for chapter in content if chapter["ordinal"] <= furthest]
    ahead = [chapter for chapter in content if chapter["ordinal"] > furthest][:FRONTIER_AHEAD]
    return reached + ahead


class WindowFailed(RuntimeError):
    """The model failed on a window: the set is marked failed and let go (``store_chapters``)."""


def store_chapters(repository: PostgresWorkerRepository, index_set, token: uuid.UUID, todo,
                   embedder, *, hold, stop) -> tuple[frozenset[int], bool]:
    """Embed and store the windows of the chapters ``todo`` (in order) that the set does not
    have yet, under this run's hold ``token``: the one way a set is written, for a reader's run
    and for the catalogue's pre-built index (ADR 0062) alike. Each chapter's windows are
    ``passage_windows`` of its text with spaces collapsed, each embedded as
    ``embedding_text(title, window)`` by ``embedder.embed_passage``, one at a time; they are
    stored ``RENEW_EVERY`` at a time, each batch in one transaction that checks and renews the
    hold, the chapter's row with its last batch, so a chapter is whole or absent to every
    reader. Windows a stopped run already stored are not embedded again.

    ``hold`` is called before each batch (a job renews its lease there); ``stop`` is asked
    before each batch but the first, and when it answers yes nothing more is stored. Returns the
    set's finished chapters and whether it stopped before the end of ``todo``. Raises
    ``HoldLost`` when the hold went to another run (nothing more written), and ``WindowFailed``
    after marking the set failed when the model fails on a window."""
    batches, more = 0, False
    finished = repository.finished_passage_chapters(index_set)
    for chapter in todo:
        if chapter["ordinal"] in finished:
            continue
        text = normalize_source(chapter["text"])
        stored = repository.stored_passage_starts(index_set, chapter["ordinal"])
        left = [window for window in passage_windows(text) if window[0] not in stored]
        # One batch at least, so a chapter with every window stored (or none at all) still
        # gets its row.
        for first in range(0, max(len(left), 1), RENEW_EVERY):
            if batches and stop():
                more = True
                break
            hold()
            rows = []
            for start, end, window in left[first:first + RENEW_EVERY]:
                try:
                    rows.append((start, end, embedder.embed_passage(chapter["title"], window)))
                except Exception:
                    repository.fail_passage_set(index_set, token)
                    raise WindowFailed("the model failed on a window") from None
            last = first + RENEW_EVERY >= len(left)
            repository.store_passage_windows(index_set, token, atom=chapter["ordinal"],
                                             windows=rows, length=len(text) if last else None)
            batches += 1
        if more:
            break
        finished = finished | {chapter["ordinal"]}
    return finished, more


def build_passage_index(claim: ClaimedJob, repository: PostgresWorkerRepository, *, hold,
                        tenant_dsn: str, settings, storage, sources, embedder=None,
                        clock=time.monotonic) -> None:
    """One run of a ``passage_index`` job (ADR 0060 section 10). ``hold`` renews the job's
    lease (``_Lease.hold``); ``embedder`` is the model (loaded once per process when None).

    Ends without a failure and without asking for a next run when the book is gone, nothing is
    read, or nothing is missing up to the frontier; asks for this reader's next run when the
    time ran out before the frontier, another run holds the set (found before the book is read),
    or the reader's day guard is reached (the next UTC day). Fails ``source_missing`` or
    ``source_integrity`` before any write when the copy cannot be read or is not the set's file.
    A model that cannot be loaded, or is not the configured one, fails ``internal_error`` to be
    retried by the queue, before any set is made or held: the set is the file's, not the
    model's. Only a window the model fails on marks the set failed (``internal_error``, not
    retried), so it is skipped a day."""
    owner = OwnerId(claim.owner_id)
    catalog = HostedCompanionCatalog(tenant_dsn, owner)
    queue = PassageIndexQueue(tenant_dsn, owner)
    book_id = str(claim.book_id)
    book = catalog.get_book(book_id)
    if book is None or book["incarnation"] != str(claim.book_incarnation):
        return                  # deleted, or uploaded again since: nothing of this job is left
    model = passage_model(settings.passage_model)
    try:
        file_hash, split_hash = repository.book_fingerprints(claim)
        index_set, _made = repository.passage_set(
            claim, windows=PASSAGE_INDEX_VERSION, model=model.identity,
            dimensions=model.dimensions)
    except LookupError:
        return
    except FileUnknownForIndex:
        raise HandledJobFailure(SanitizedFailure("source_integrity", retryable=False)) from None
    if index_set is not None and index_set.failed_recently:
        return                  # a window failed within the day: nothing is tried before then
    if index_set is not None and index_set.ready_at is not None and index_set.failed_at is None:
        # Every content chapter is in (built by readers' runs, or ahead for the catalogue, ADR
        # 0062): nothing is missing below any frontier, so the book is not even read, the model
        # is not loaded, and no next run is asked for. A set also marked failed goes on below,
        # as before.
        return
    if index_set is not None and index_set.held:
        # Another run is building it: the book is not even read; this reader's next run comes a
        # little later, when that run has gone on or its hold has run out.
        queue.ensure(book_id, after=BUSY_WAIT)
        return
    try:
        manifest, chapters = HostedBookSource(storage, catalog, sources).verified_source(
            book_id, book)
    except LookupError:
        return
    except ValueError as exc:
        code = "source_missing" if "unavailable" in str(exc) else "source_integrity"
        raise HandledJobFailure(SanitizedFailure(code, retryable=code == "source_missing")) \
            from None
    # The copy must be the file the set is for, split as the set's chapters are numbered:
    # checked on the copy itself, before anything is written, so a copy split another way (or
    # a row whose fingerprints do not match its file) fails closed.
    if (book.get("file_hash") != file_hash
            or chapter_text.split_hash_of(chapters, book_id) != split_hash):
        raise HandledJobFailure(SanitizedFailure("source_integrity", retryable=False))
    wanted = frontier(manifest, chapters,
                      catalog.get_read_map(book_id, incarnation=book["incarnation"]))
    if not wanted:
        return                  # nothing read yet: nothing to build
    finished = frozenset() if index_set is None else repository.finished_passage_chapters(
        index_set)
    every = [chapter["ordinal"] for chapter in chapters
             if is_content(manifest["atoms"][chapter["ordinal"] - 1])]
    todo = [chapter for chapter in wanted if chapter["ordinal"] not in finished]
    if not todo and not set(every) <= finished:
        return                  # nothing missing up to the frontier: nothing to do or spend
    # The model before any set is made or held: one that cannot be loaded (files missing or
    # altered, a PASSAGE_MODEL the image was not built with) says nothing about this file, so
    # it neither makes a set nor marks one. The queue tries again after its wait, a few times;
    # the next reading event asks again after that.
    try:
        embedder = embedder or embedder_for(settings, "index")
        if embedder.identity != model.identity:
            raise PassageModelError("the loaded model is not the configured one")
    except Exception:
        raise HandledJobFailure(SanitizedFailure("internal_error", retryable=True)) from None
    if index_set is None:
        if repository.new_passage_sets_today(claim.owner_id) >= \
                settings.hosted_passage_new_files_per_day:
            queue.ensure(book_id, tomorrow=True)
            return
        try:
            index_set, _made = repository.passage_set(
                claim, windows=PASSAGE_INDEX_VERSION, model=model.identity,
                dimensions=model.dimensions, create=True)
        except LookupError:
            return
    if (index_set.file_hash, index_set.split_hash) != (file_hash, split_hash):
        raise HandledJobFailure(SanitizedFailure("source_integrity", retryable=False))
    token = uuid.uuid4()
    if not repository.hold_passage_set(index_set, token):
        # Another run holds it (or a window failed just now, which the next run sees and stops
        # at): nothing is spent here; this reader's next run comes a little later.
        queue.ensure(book_id, after=BUSY_WAIT)
        return
    started = clock()
    try:
        try:
            finished, more = store_chapters(
                repository, index_set, token, todo, embedder, hold=hold,
                stop=lambda: clock() - started >= RUN_SECONDS)
        except WindowFailed:
            raise HandledJobFailure(SanitizedFailure("internal_error", retryable=False)) from None
        repository.release_passage_set(index_set, token, ready=set(every) <= finished)
    except HoldLost:
        queue.ensure(book_id, after=BUSY_WAIT)
        return
    except BaseException:
        repository.release_passage_set(index_set, token, ready=False)
        raise
    if more:
        queue.ensure(book_id)       # the rest waits its turn behind the work already waiting


_BACKFILL = """
SELECT book.owner_id,book.id,book.incarnation
FROM public.books AS book
WHERE book.deleted_at IS NULL AND book.file_hash IS NOT NULL AND book.split_hash IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM public.notes_account AS notes
                  WHERE notes.account_id=book.owner_id)
ORDER BY book.owner_id,book.id
"""


def backfill(worker_dsn: str, tenant_dsn: str) -> dict[str, int]:
    """Ask for one ``passage_index`` run per live book with anything read, for every reader
    ``background_held`` does not hold. Each run builds only as far as its own reader has read,
    plus ``FRONTIER_AHEAD`` chapters. Asking twice adds nothing while a run waits. The books are
    listed with the worker role; each reader's read map is read through the tenant role, set to
    that reader, as a run reads it."""
    import psycopg
    from psycopg.rows import dict_row

    from app.hosted.jobs import background_held

    with psycopg.connect(worker_dsn, row_factory=dict_row) as conn:
        books = conn.execute(_BACKFILL).fetchall()
        holding = {owner for owner in {row["owner_id"] for row in books}
                   if background_held(conn, owner)}
    read = asked = held = 0
    for row in books:
        owner = OwnerId(row["owner_id"])
        if not HostedCompanionCatalog(tenant_dsn, owner).get_read_map(
                str(row["id"]), incarnation=str(row["incarnation"])):
            continue
        read += 1
        if row["owner_id"] in holding:
            held += 1
        elif PassageIndexQueue(tenant_dsn, owner).ensure(str(row["id"])):
            asked += 1
    return {"books": read, "asked": asked, "held": held}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The passage index's one-off commands")
    parser.add_argument("command", choices=["backfill"])
    args = parser.parse_args(argv)
    from app.config import Settings

    settings = Settings()
    if settings.deployment_mode != "hosted" or not settings.hosted_passage_index:
        parser.error("HOSTED_PASSAGE_INDEX is off")
    import os

    worker_dsn = os.environ.get("HOSTED_WORKER_DSN")
    if not worker_dsn:
        parser.error("HOSTED_WORKER_DSN is not set")
    if settings.hosted_tenant_dsn is None:
        parser.error("HOSTED_TENANT_DSN is not set")
    if args.command == "backfill":
        counts = backfill(worker_dsn, settings.hosted_tenant_dsn.get_secret_value())
        print(f"books with a page read: {counts['books']}, runs asked for: {counts['asked']}, "
              f"held back: {counts['held']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
