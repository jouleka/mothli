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

1. If a complete set kept for that book, of this window version and model, is there (and no
   other kept set of it is still being built), it is left alone and nothing is fetched, unless
   ``--recheck`` asks for the file again to see whether Project Gutenberg changed it.
2. Otherwise it fetches the book's EPUB with the reader's add's own guarded fetch
   (``app.hosted.tenant.classics._download``: the mirror first, then the main site, HTTPS to
   Project Gutenberg's hosts only, the upload size limit read as it streams), one at a time and
   ``--pause-seconds`` apart, saying who it is in its User-Agent (``USER_AGENT``).
3. It works out the file's two fingerprints with ``segment_epub``, the code every reader's
   import runs (``store_epub``), so the set's key is the one a reader's copy of the same file
   gets; a file a reader's add would refuse is skipped.
4. It finds or makes that file's set, takes the build's hold on it, marks it kept for the
   catalogue book, and embeds every content chapter with ``store_chapters``, the code a
   reader's run uses: the same windows, model and batches, each chapter's row written with its
   last windows, so a chapter is whole or absent to every reader whenever the command stops.
   Once every chapter is in, the set is marked ready, and any other set kept for that book (its
   file before Project Gutenberg changed it) loses its mark, so the purge's 30 days apply to it.
5. The file and its text are dropped: nothing of the book is stored, only positions and numbers
   in the notes account's rows, as for every set.

It runs as the worker role (``HOSTED_WORKER_DSN``), loads the configured model as the worker
does (``embedder_for(settings, "index")``, ``PASSAGE_INDEX_THREADS``, the image's model files,
``ORT_DISABLE_TELEMETRY``), lowers its own CPU priority, and refuses to start unless
``HOSTED_PASSAGE_INDEX`` is on. Stopped (SIGTERM, Ctrl-C), it lets go of the set it was building
and prints its summary; run again, it goes on where it stopped. One line per book, numbers only:
no title, no text.

``status`` lists the kept sets; ``unkeep`` takes the mark off (all, or one book's), after which
those sets are erased by the daily purge as any set would be (30 days after no reader holds the
file; at once if of another model).
"""

from __future__ import annotations

import argparse
import os
import signal
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field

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
    """``(book_id, result, chapters, file_hash, split_hash)`` of the file, as a reader's import
    of it works them out (``segment_epub``), or the ``Outcome`` of a file a reader's add would
    refuse, or whose text would never be served."""
    from app.hosted.tenant.api import NoBodyChapters, segment_epub
    from app.ingest.segmentation.epub_segmenter import EpubDrmError

    book_id = str(uuid.uuid4())           # as an import's; it names nothing kept
    try:
        result, chapters, file_hash, split_hash = segment_epub(blob, book_id)
    except EpubDrmError:
        return Outcome("skipped", "DRM-protected")
    except NoBodyChapters:
        return Outcome("skipped", "no body chapters")
    except Exception:  # noqa: BLE001 - a reader's add refuses it the same way
        return Outcome("skipped", "not a readable EPUB")
    if gated(result):
        # A reader's copy of it would never be served (``HostedBookSource``), so neither is an
        # index of it.
        return Outcome("skipped", "its chapters cannot be checked against the file")
    return book_id, result, chapters, file_hash, split_hash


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
        """One download at a time, ``pause_seconds`` after the end of the last."""
        if self._last_download is not None:
            wait = self._last_download + self.pause_seconds - self.clock()
            if wait > 0:
                self.sleep(wait)

    def book(self, entry: dict) -> Outcome:
        tag = source_tag(entry)
        windows, identity = PASSAGE_INDEX_VERSION, self.model.identity
        kept = self.repository.kept_passage_sets(tag, windows=windows, model=identity)
        if kept and not self.recheck and all(found.ready_at is not None for found in kept):
            return Outcome("there", "kept")
        self._pace()
        try:
            blob = self.fetch(entry)
        except ClassicTooLarge:
            return Outcome("skipped", "larger than a reader may add")
        except ClassicUnavailable:
            return Outcome("failed", "could not be fetched")
        finally:
            self.downloads += 1
            self._last_download = self.clock()
        try:
            segmented = _segment(blob)
        finally:
            del blob                     # the file is not kept, nor held while windows embed
        if isinstance(segmented, Outcome):
            return segmented
        return self._build(tag, *segmented)

    def _build(self, tag, book_id, result, chapters, file_hash, split_hash) -> Outcome:
        from app.ingest.manifest import build_manifest

        manifest = build_manifest(book_id, result, chapters)
        content = [chapter for chapter in chapters
                   if is_content(manifest["atoms"][chapter["ordinal"] - 1])]
        if not content:
            return Outcome("skipped", "no chapters of the book proper")
        index_set, _made = self.repository.passage_set_for_file(
            file_hash, split_hash, windows=PASSAGE_INDEX_VERSION, model=self.model.identity,
            dimensions=self.model.dimensions, create=True)
        if index_set.ready_at is not None:
            # Complete already (readers built it all, or an earlier run did): kept from now.
            if self.repository.keep_passage_set(index_set, tag):
                self.repository.settle_kept_passage_sets(index_set, tag)
            return Outcome("there", "complete")
        if index_set.failed_recently:
            return Outcome("skipped", "a window failed within the day")
        embedder = _Counting(self.embedder)
        token = uuid.uuid4()
        try:
            if not self.repository.hold_passage_set(index_set, token):
                return Outcome("skipped", "another run is building it")
            kept = self.repository.keep_passage_set(index_set, tag)
            finished, _more = store_chapters(
                self.repository, index_set, token, content, embedder, hold=lambda: None,
                stop=self.out_of_time)
            ready = {chapter["ordinal"] for chapter in content} <= finished
            self.repository.release_passage_set(index_set, token, ready=ready)
        except HoldLost:
            return Outcome("skipped", "another run took it over")
        except WindowFailed:
            return Outcome("failed", "the model failed on a window (marked for a day)")
        except BaseException:
            self.repository.release_passage_set(index_set, token, ready=False)
            raise
        if not ready:
            return Outcome("partial", "stopped at the time limit", len(finished),
                           embedder.windows)
        if kept:
            self.repository.settle_kept_passage_sets(index_set, tag)
        return Outcome("built", "", len(finished), embedder.windows)


@dataclass
class Summary:
    counts: Counter = field(default_factory=Counter)
    reasons: Counter = field(default_factory=Counter)
    stopped: str = ""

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


def run(prebuild: Prebuild, entries: list[dict], *, out=print) -> Summary:
    """Each entry in order, one line each; stops at the deadline, after ``max_downloads``
    downloads, or on ``Stopped``/Ctrl-C, letting go of the set it was building."""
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
            outcome = prebuild.book(entry)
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
    wanted = {source_tag(entry) for entry in catalogue_order(
        settings.classics_min_years_since_death, limit)}
    ready = {row["kept_for"] for row in rows if row["ready"] and row["model"] == identity
             and row["windows"] == PASSAGE_INDEX_VERSION}
    print(f"kept sets {len(rows)}; of the first {len(wanted)} catalogue books, "
          f"{len(wanted & ready)} have a complete kept set for this model")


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
                       help="fetch books already kept again, to find files Project Gutenberg "
                            "changed")
    status = commands.add_parser("status", help="list the kept sets")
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
    if settings.deployment_mode != "hosted" or not settings.hosted_passage_index:
        parser.error("HOSTED_PASSAGE_INDEX is off")
    repository = _repository(parser)
    if args.command == "status":
        _status(repository, settings, args.limit)
        return 0
    if args.command == "unkeep":
        tag = None if args.all else source_tag({"pg": args.book})
        print(f"kept sets unmarked: {repository.unkeep_passage_sets(tag)}")
        return 0
    if not settings.classics_enabled:
        parser.error("the free library is off (CLASSICS_ENABLED), so no reader can add its books")
    return _run(args, settings, repository)


def _run(args, settings, repository) -> int:
    from app.hosted.tenant import classics as hosted_classics
    from app.passage_embedder import embedder_for
    from app.passage_models import passage_model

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
    signal.signal(signal.SIGTERM, _on_sigterm)
    summary = run(prebuild, entries)
    if summary.stopped == "asked to stop":
        return 143
    return 1 if summary.counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
