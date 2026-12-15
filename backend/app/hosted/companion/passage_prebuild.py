"""The passage index of the free catalogue's most-read books, built ahead and kept (ADR 0062).

An operator's command, run by hand in a one-off container of the production image with the
worker's settings (runbook section 4q), never inside the running worker:

    python -m app.hosted.companion.passage_prebuild run [--limit 560] [--pause-seconds 10]
                                                        [--max-books N] [--max-minutes N]
                                                        [--recheck]
    python -m app.hosted.companion.passage_prebuild status [--limit 560]
    python -m app.hosted.companion.passage_prebuild unkeep (--all | --book NUMBER)

``run`` takes the catalogue's books most read first (``catalogue_order``: the rows on offer
under ``CLASSICS_MIN_YEARS_SINCE_DEATH``, in the catalogue's own most-downloaded order, those
with a genre, as the front page's "Most read right now" shelf takes them), the first ``--limit``
of them, and for each:

1. Without a download: a book whose kept set another run is building, or whose kept set failed
   within the day, waits for a later run; two complete kept sets of one book (a run stopped
   between finishing the new one and unmarking the old) are settled to the newer; a book whose
   kept sets are all complete is left alone; a book the command could not build lately
   (``passage_prebuild_skips``, for ``SKIP_FOR`` by reason) is not fetched again. ``--recheck``
   fetches every book again regardless, to find files Project Gutenberg has changed.
2. Otherwise it fetches the book's EPUB with the reader's add's own guarded fetch
   (``app.hosted.tenant.classics._download``: the mirror first, then the main site, HTTPS to
   Project Gutenberg's hosts only, the upload size limit read as it streams), one at a time and
   ``--pause-seconds`` apart, saying who it is in its User-Agent (``USER_AGENT``).
3. It works out the file's two fingerprints with ``segment_epub`` and ``epub_fingerprints``, the
   code every reader's import runs (``store_epub``), so the set's key is the one a reader's copy
   of the same file gets; a file a reader's add would refuse is skipped, and remembered.
4. It finds or makes that file's set, takes the build's hold on it, marks it kept for the
   catalogue book, and embeds every content chapter with ``store_chapters``, the code a
   reader's run uses: the same windows, model and batches, each chapter's row written with its
   last windows, so a chapter is whole or absent to every reader whenever the command stops.
   Once every chapter is in, the set is marked ready, and any other set kept for that book (its
   file before Project Gutenberg changed it) loses its mark, so the purge's 30 days apply to it.
5. The file and its text are dropped: nothing of the book is stored, only positions and numbers
   in the notes account's rows, as for every set.

It runs as the worker role (``HOSTED_WORKER_DSN``), one run at a time (a session advisory lock),
loads the configured model as the worker does (``embedder_for(settings, "index")``,
``PASSAGE_INDEX_THREADS``, the image's model files, ``ORT_DISABLE_TELEMETRY``), lowers its own
CPU priority, and refuses to start unless ``HOSTED_PASSAGE_INDEX`` and the free library are on.
Stopped (SIGTERM, Ctrl-C), it lets go of the set it was building and prints its summary; run
again, it goes on where it stopped. A book that fails unexpectedly is counted (its exception's
class only), remembered, and the run goes on; a database that cannot be reached ends the run.
One line per book, numbers only: no title, no text.

``status`` lists the kept sets and the remembered skips; ``unkeep`` takes the mark off (all, or
one book's), after which those sets are erased by the daily purge as any set would be (30 days
after no reader holds the file; at once if of another model). Neither needs the index's switch:
``unkeep`` is how the index is undone after it is turned off.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

import psycopg

from app.classics import ClassicTooLarge, ClassicUnavailable, find_classic, rows_on_offer, \
    source_tag
from app.content_scope import is_content
from app.hosted.companion.passage_index import WindowFailed, store_chapters
from app.hosted.companion.source import gated
from app.hosted.passage_sets import HoldLost
from app.retrieval_passages import PASSAGE_INDEX_VERSION

# Who is asking, honestly: no reader asked for this download, and it names no person.
USER_AGENT = "Mothli-index (catalogue passage index, one download at a time)"
LIMIT = 560
PAUSE_SECONDS = 10.0
# Added to the process's niceness, so the web and the worker come first for the processor.
NICENESS = 10
# How long a book the command could not build is left alone (not downloaded again) by reason;
# ``--recheck`` fetches it anyway. Short for what passes by itself (another run holding the set,
# a set failed within the day), a week for a source away or an unexpected failure, a month for
# what is a property of the file.
SKIP_FOR = {
    "busy": timedelta(days=1), "failed_window": timedelta(days=1),
    "unavailable": timedelta(days=7), "internal": timedelta(days=7),
    "too_large": timedelta(days=30), "drm": timedelta(days=30), "no_body": timedelta(days=30),
    "unreadable": timedelta(days=30), "gated": timedelta(days=30),
    "no_content": timedelta(days=30), "other_number": timedelta(days=30),
}


def _database_down(exc: BaseException) -> bool:
    """The database cannot be reached (refused, dropped, closed, shutting down): every later
    book would fail the same way, so the run ends rather than mark each one failed. Other
    operational errors (a lock or statement timeout, say) fail only the book."""
    if isinstance(exc, psycopg.InterfaceError):
        return True
    if not isinstance(exc, psycopg.OperationalError):
        return False
    state = exc.sqlstate
    return state is None or state.startswith("08") or state in ("57P01", "57P02", "57P03")


class Stopped(BaseException):
    """SIGTERM: the command stops where it is; the set it was building is let go."""


def catalogue_order(min_years_since_death: int = 0, limit: int = LIMIT) -> list[dict]:
    """The first ``limit`` catalogue books a reader is most likely to pick first: the rows on
    offer under the public-domain rule (``rows_on_offer``, the catalogue's most-downloaded
    order), keeping those with a genre, as the front page's "Most read right now" shelf does
    (reference works top the download counts and are left out), each as the reader's add sees
    it (``find_classic``)."""
    entries = []
    for row in rows_on_offer(min_years_since_death):
        if len(entries) >= limit:
            break
        if row.genres:
            entry = find_classic(str(row.pg), min_years_since_death=min_years_since_death)
            if entry is not None:
                entries.append(entry)
    return entries


@dataclass(frozen=True, slots=True)
class Outcome:
    kind: str                   # built, there, skipped, failed, partial
    reason: str = ""
    chapters: int = 0
    windows: int = 0
    code: str | None = None     # remembered under this reason (``SKIP_FOR``), so not refetched


class _Counting:
    """The model, counting the windows it embeds (for the progress line)."""

    def __init__(self, embedder) -> None:
        self._embedder, self.windows = embedder, 0
        self.identity = embedder.identity

    def embed_passage(self, title, passage):
        vector = self._embedder.embed_passage(title, passage)
        self.windows += 1
        return vector


def _segment(blob: bytes):
    """``(book_id, result, chapters)`` of the file, as a reader's import of it works them out
    (``segment_epub``), or the ``Outcome`` of a file a reader's add would refuse, or whose text
    would never be served."""
    from app.hosted.tenant.api import NoBodyChapters, segment_epub
    from app.ingest.segmentation.epub_segmenter import EpubDrmError

    book_id = str(uuid.uuid4())           # as an import's; it names nothing kept
    try:
        result, chapters = segment_epub(blob, book_id)
    except EpubDrmError:
        return Outcome("skipped", "DRM-protected", code="drm")
    except NoBodyChapters:
        return Outcome("skipped", "no body chapters", code="no_body")
    except Exception:  # noqa: BLE001 - a reader's add refuses it the same way
        return Outcome("skipped", "not a readable EPUB", code="unreadable")
    if gated(result):
        # A reader's copy of it would never be served (``HostedBookSource``), so neither is an
        # index of it.
        return Outcome("skipped", "its chapters cannot be checked against the file",
                       code="gated")
    return book_id, result, chapters


def _usable(found) -> bool:
    """A complete set not marked failed: one a reader's run leaves alone."""
    return found.ready_at is not None and found.failed_at is None


@dataclass
class Prebuild:
    """One run of the command over a list of catalogue entries. ``fetch(entry) -> bytes`` is the
    guarded fetch (tests give a fake); ``embedder`` the configured model; ``model`` its registry
    entry. ``deadline`` (on ``clock``) ends the run between two batches of windows; a book cut
    short is ``partial`` and goes on at the next run."""

    repository: object
    fetch: object
    embedder: object
    model: object
    pause_seconds: float = PAUSE_SECONDS
    recheck: bool = False
    deadline: float | None = None
    max_downloads: int | None = None
    clock: object = time.monotonic
    sleep: object = time.sleep
    downloads: int = 0
    _last_download: float | None = field(default=None, repr=False)

    def out_of_time(self) -> bool:
        return self.deadline is not None and self.clock() >= self.deadline

    def _pace(self) -> None:
        """One download at a time, ``pause_seconds`` after the end of the last (whether it
        succeeded or not)."""
        if self._last_download is not None:
            wait = self._last_download + self.pause_seconds - self.clock()
            if wait > 0:
                self.sleep(wait)

    def book(self, entry: dict) -> Outcome:
        tag = source_tag(entry)
        kept = self.repository.kept_passage_sets(tag, windows=PASSAGE_INDEX_VERSION,
                                                 model=self.model.identity)
        if any(found.held for found in kept):
            return Outcome("skipped", "another run is building it")
        if any(found.failed_recently for found in kept):
            return Outcome("skipped", "a window failed within the day")
        usable = [found for found in kept if _usable(found)]
        if len(usable) > 1:
            # A run stopped between finishing a new file's set and unmarking the old one: the
            # newer (kept last) stays kept, the other goes to the purge's ordinary rules.
            self.repository.settle_kept_passage_sets(usable[-1], tag)
            kept = [usable[-1]] + [found for found in kept if not _usable(found)]
        if kept and not self.recheck and all(_usable(found) for found in kept):
            return Outcome("there", "kept")
        if not self.recheck:
            skipped = self.repository.prebuild_skip(tag)
            if skipped is not None and skipped[0] in SKIP_FOR \
                    and skipped[1] < SKIP_FOR[skipped[0]].total_seconds():
                return Outcome("skipped", f"not fetched again: {skipped[0]}")
        self._pace()
        try:
            blob = self.fetch(entry)
        except ClassicTooLarge:
            return Outcome("skipped", "larger than a reader may add", code="too_large")
        except ClassicUnavailable:
            return Outcome("failed", "could not be fetched", code="unavailable")
        finally:
            self.downloads += 1
            self._last_download = self.clock()
        from app.hosted.tenant.api import epub_fingerprints

        try:
            segmented = _segment(blob)
            if isinstance(segmented, Outcome):
                return segmented
            book_id, result, chapters = segmented
            file_hash, split_hash = epub_fingerprints(blob, chapters, book_id)
        finally:
            del blob                     # the file is not kept, nor held while windows embed
        return self._build(tag, book_id, result, chapters, file_hash, split_hash)

    def _build(self, tag, book_id, result, chapters, file_hash, split_hash) -> Outcome:
        from app.ingest.manifest import build_manifest

        manifest = build_manifest(book_id, result, chapters)
        content = [chapter for chapter in chapters
                   if is_content(manifest["atoms"][chapter["ordinal"] - 1])]
        if not content:
            return Outcome("skipped", "no chapters of the book proper", code="no_content")
        index_set, _made = self.repository.passage_set_for_file(
            file_hash, split_hash, windows=PASSAGE_INDEX_VERSION, model=self.model.identity,
            dimensions=self.model.dimensions, create=True)
        if _usable(index_set):
            # Complete already (readers built it all, or an earlier run did): kept from now.
            if not self.repository.keep_passage_set(index_set, tag):
                # The same file under another catalogue number, which keeps it.
                return Outcome("skipped", "the same file is kept for another number",
                               code="other_number")
            self.repository.settle_kept_passage_sets(index_set, tag)
            return Outcome("there", "complete")
        if index_set.failed_recently:
            return Outcome("skipped", "a window failed within the day", code="failed_window")
        embedder = _Counting(self.embedder)
        token = uuid.uuid4()
        try:
            if not self.repository.hold_passage_set(index_set, token):
                return Outcome("skipped", "another run is building it", code="busy")
            kept = self.repository.keep_passage_set(index_set, tag)
            finished, _more = store_chapters(
                self.repository, index_set, token, content, embedder, hold=lambda: None,
                stop=self.out_of_time)
            ready = {chapter["ordinal"] for chapter in content} <= finished
            self.repository.release_passage_set(index_set, token, ready=ready)
        except HoldLost:
            return Outcome("skipped", "another run took it over", code="busy")
        except WindowFailed:
            return Outcome("failed", "the model failed on a window (marked for a day)",
                           code="failed_window")
        except BaseException:
            self.repository.release_passage_set(index_set, token, ready=False)
            raise
        if not ready:
            return Outcome("partial", "stopped at the time limit", len(finished),
                           embedder.windows)
        if not kept:
            return Outcome("skipped", "the same file is kept for another number",
                           code="other_number")
        self.repository.settle_kept_passage_sets(index_set, tag)
        return Outcome("built", "", len(finished), embedder.windows)

    def remember(self, entry: dict, outcome: Outcome) -> None:
        """A book that could not be built is remembered, so later runs do not download it
        again for a while; one built or found complete is forgotten."""
        tag = source_tag(entry)
        if outcome.code is not None:
            self.repository.record_prebuild_skip(tag, outcome.code)
        elif outcome.kind in ("built", "there"):
            self.repository.forget_prebuild_skip(tag)


@dataclass
class Summary:
    counts: Counter = field(default_factory=Counter)
    reasons: Counter = field(default_factory=Counter)
    stopped: str = ""
    broken: bool = False        # ended by a database it could not reach

    def add(self, outcome: Outcome) -> None:
        self.counts[outcome.kind] += 1
        if outcome.kind in ("skipped", "failed"):
            self.reasons[(outcome.kind, outcome.reason)] += 1

    def line(self) -> str:
        def why(kind):
            listed = [f"{reason} {count}" for (which, reason), count in
                      sorted(self.reasons.items()) if which == kind]
            return f" ({', '.join(listed)})" if listed else ""
        return (f"built {self.counts['built']}, already there {self.counts['there']}, "
                f"partly built {self.counts['partial']}, "
                f"skipped {self.counts['skipped']}{why('skipped')}, "
                f"failed {self.counts['failed']}{why('failed')}"
                + (f"; stopped: {self.stopped}" if self.stopped else ""))

    def exit_code(self) -> int:
        """143 when asked to stop; 1 when a book failed or the database could not be reached;
        else 0."""
        if self.stopped == "asked to stop":
            return 143
        return 1 if self.broken or self.counts["failed"] else 0


def run(prebuild: Prebuild, entries: list[dict], *, out=print) -> Summary:
    """Each entry in order, one line each; stops at the deadline, after ``max_downloads``
    downloads, on ``Stopped``/Ctrl-C (letting go of the set it was building), or when the
    database cannot be reached. Any other exception fails that book only (its class is printed,
    never its message), which is remembered, and the run goes on."""
    summary = Summary()
    started = prebuild.clock()
    current = None                       # (number, entry) of the book being built
    try:
        for number, entry in enumerate(entries, 1):
            if prebuild.out_of_time():
                summary.stopped = "the time limit"
                break
            if prebuild.max_downloads is not None \
                    and prebuild.downloads >= prebuild.max_downloads:
                summary.stopped = "the most books for one run"
                break
            began, current = prebuild.clock(), (number, entry)
            try:
                try:
                    outcome = prebuild.book(entry)
                except Exception as exc:  # noqa: BLE001 - one book's failure, counted
                    if _database_down(exc):
                        raise
                    outcome = Outcome("failed", f"internal ({type(exc).__name__})",
                                      code="internal")
                prebuild.remember(entry, outcome)
            except Exception as exc:  # noqa: BLE001 - only a database that is down ends it
                if not _database_down(exc):
                    raise
                summary.stopped = f"the database could not be reached ({type(exc).__name__})"
                summary.broken = True
                out(f"{number}/{len(entries)} {source_tag(entry)}: not finished; "
                    "the database could not be reached")
                break
            current = None
            summary.add(outcome)
            detail = outcome.reason
            if outcome.kind in ("built", "partial"):
                detail = (f"{outcome.chapters} chapters, {outcome.windows} windows embedded"
                          + (f", {outcome.reason}" if outcome.reason else ""))
            out(f"{number}/{len(entries)} {source_tag(entry)}: {outcome.kind}"
                + (f" ({detail})" if detail else "")
                + f" in {prebuild.clock() - began:.0f} s")
            if outcome.kind == "partial":
                summary.stopped = "the time limit"
                break
    except (Stopped, KeyboardInterrupt):
        # ``book`` has let go of the set it held, if any.
        summary.stopped = "asked to stop"
        if current is not None:
            out(f"{current[0]}/{len(entries)} {source_tag(current[1])}: stopped; "
                "the next run goes on")
    out(summary.line() + f"; {prebuild.downloads} downloads in "
        f"{(prebuild.clock() - started) / 60:.1f} min")
    return summary


def _on_sigterm(_signum, _frame) -> None:
    # Once only: a second signal while the set is being let go must not interrupt that.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Stopped


def _repository(parser):
    from app.hosted.jobs import PostgresWorkerRepository

    dsn = os.environ.get("HOSTED_WORKER_DSN")
    if not dsn:
        parser.error("HOSTED_WORKER_DSN is not set")
    repository = PostgresWorkerRepository(dsn)
    repository.check_runtime_role()
    return repository


def _status(repository, settings, limit: int) -> None:
    from app.passage_models import passage_model

    identity = passage_model(settings.passage_model).identity
    rows = repository.kept_passage_summary()
    for row in rows:
        state = ("failed" if row["failed"] else "ready" if row["ready"]
                 else "building" if row["held"] else "partly built")
        current = "" if (row["windows"], row["model"]) == (PASSAGE_INDEX_VERSION, identity) \
            else " (another model or window version)"
        print(f"{row['kept_for']}: {state}, {row['chapters']} chapters, "
              f"{row['windows_stored']} windows, kept since "
              f"{row['kept_since']:%Y-%m-%d}{current}")
    skips = repository.prebuild_skips()
    for row in skips:
        print(f"{row['kept_for']}: not built ({row['reason']}), last tried "
              f"{row['checked_at']:%Y-%m-%d}")
    wanted = {source_tag(entry) for entry in catalogue_order(
        settings.classics_min_years_since_death, limit)}
    ready = {row["kept_for"] for row in rows if row["ready"] and not row["failed"]
             and row["model"] == identity and row["windows"] == PASSAGE_INDEX_VERSION}
    print(f"kept sets {len(rows)}; not built {len(skips)}; of the first {len(wanted)} "
          f"catalogue books, {len(wanted & ready)} have a complete kept set for this model")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build ahead, and keep, the passage index of the free catalogue's most-read "
                    "books (ADR 0062)")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("run", help="build the next books' indexes")
    build.add_argument("--limit", type=int, default=LIMIT,
                       help="how many of the most-read catalogue books (default %(default)s)")
    build.add_argument("--pause-seconds", type=float, default=PAUSE_SECONDS,
                       help="seconds between two downloads (default %(default)s)")
    build.add_argument("--max-books", type=int, default=None,
                       help="stop after this many downloads in this run")
    build.add_argument("--max-minutes", type=float, default=None,
                       help="stop after this many minutes, between two batches of windows")
    build.add_argument("--recheck", action="store_true",
                       help="fetch every book again, kept or remembered as not built, to find "
                            "files Project Gutenberg changed")
    status = commands.add_parser("status", help="list the kept sets and the books not built")
    status.add_argument("--limit", type=int, default=LIMIT)
    unkeep = commands.add_parser("unkeep", help="take the kept mark off (the undo)")
    which = unkeep.add_mutually_exclusive_group(required=True)
    which.add_argument("--all", action="store_true")
    which.add_argument("--book", type=int, help="a catalogue number, e.g. 1342")
    args = parser.parse_args(argv)
    if args.command in ("run", "status") and args.limit < 1:
        parser.error("--limit must be positive")
    if args.command == "run" and (
            args.pause_seconds < 0
            or (args.max_books is not None and args.max_books < 1)
            or (args.max_minutes is not None and args.max_minutes <= 0)):
        parser.error("--max-books and --max-minutes must be positive, --pause-seconds not "
                     "negative")
    if args.command == "unkeep" and args.book is not None and args.book < 1:
        parser.error("--book is a catalogue number")
    from app.config import Settings

    settings = Settings()
    if args.command == "run":
        # Only building needs the index on; ``status`` and ``unkeep`` are how it is looked at
        # and undone after it is turned off.
        if settings.deployment_mode != "hosted" or not settings.hosted_passage_index:
            parser.error("HOSTED_PASSAGE_INDEX is off")
        if not settings.classics_enabled:
            parser.error("the free library is off (CLASSICS_ENABLED), so no reader can add its "
                         "books")
    elif settings.deployment_mode != "hosted":
        parser.error("this command is for hosted mode")
    repository = _repository(parser)
    if args.command == "status":
        _status(repository, settings, args.limit)
        return 0
    if args.command == "unkeep":
        tag = None if args.all else source_tag({"pg": args.book})
        print(f"kept sets unmarked: {repository.unkeep_passage_sets(tag)}")
        return 0
    return _run(args, settings, repository)


def _run(args, settings, repository) -> int:
    from app.hosted.tenant import classics as hosted_classics
    from app.passage_embedder import embedder_for
    from app.passage_models import passage_model

    with repository.prebuild_lock() as mine:
        if not mine:
            print("another run of this command is under way; nothing was done", file=sys.stderr)
            return 1
        try:
            os.nice(NICENESS)
        except OSError:
            pass
        model = passage_model(settings.passage_model)
        embedder = embedder_for(settings, "index")
        if embedder.identity != model.identity:
            raise SystemExit("the loaded model is not the configured one")
        entries = catalogue_order(settings.classics_min_years_since_death, args.limit)

        def fetch(entry):
            return hosted_classics._download(entry, settings.epub_max_upload_bytes,
                                             user_agent=USER_AGENT)

        clock = time.monotonic
        prebuild = Prebuild(
            repository, fetch, embedder, model, pause_seconds=args.pause_seconds,
            recheck=args.recheck, max_downloads=args.max_books, clock=clock,
            deadline=None if args.max_minutes is None else clock() + args.max_minutes * 60)
        previous = signal.signal(signal.SIGTERM, _on_sigterm)
        try:
            return run(prebuild, entries).exit_code()
        finally:
            signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
