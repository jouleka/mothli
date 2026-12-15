"""The worker's writes to the passage index (ADR 0060 section 10, migration 0060).

A mixin of ``PostgresWorkerRepository``: the BYPASSRLS worker role finds or makes the set of the
claimed reader's file and writes it, a batch of windows per transaction, the chapter's row with
its last batch. It never reads a reader's file or read map (those go through the tenant role)
and never deletes (only the purge does).

A run holds a set while it builds: a random token and a time (``building_token``,
``building_until``), taken only when nobody else holds it or the other hold has run out, and
checked and renewed in the transaction that writes each batch. The token names no reader and no
job.

The catalogue's pre-built index (ADR 0062, migration 0061) writes through the same methods, as
the same role, finding its set by the file's two fingerprints instead of a reader's book, and
marks the sets it built as kept for their catalogue book (``kept_for``, ``kept_since``), which
the daily purge never marks or erases.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta


# How long a hold lasts without being renewed: a run renews it with every batch of windows, so a
# run that died is replaced after this long.
HOLD_FOR = timedelta(minutes=5)
# A set marked failed (a window could not be embedded) is skipped this long, then tried again.
FAILED_SKIP = timedelta(hours=24)
# The pre-build command's session lock (ADR 0062): one run at a time. Any fixed number no other
# lock uses (the migrations take 7_338_321_038).
PREBUILD_LOCK = 6_200_062_062


class FileUnknownForIndex(ValueError):
    """The claimed book has no fingerprint, so it has no set."""


class HoldLost(RuntimeError):
    """The run's hold on the set went to another run: nothing more is written by this one."""


@dataclass(frozen=True, slots=True)
class PassageSet:
    owner_id: uuid.UUID
    id: uuid.UUID
    file_hash: str
    split_hash: str
    dimensions: int
    ready_at: datetime | None
    failed_at: datetime | None
    failed_recently: bool
    held: bool = False          # a run's hold on it had not run out when it was read
    kept_for: str | None = None  # the catalogue book it is kept for (ADR 0062), or None


_SET = """
SELECT index_set.owner_id,index_set.id,index_set.file_hash,index_set.split_hash,
       index_set.dimensions,index_set.ready_at,index_set.failed_at,
       COALESCE(index_set.failed_at>now()-(%(skip)s*interval '1 second'),false) AS failed_recently,
       COALESCE(index_set.building_until>now(),false) AS held,index_set.kept_for
FROM public.passage_sets AS index_set
JOIN public.notes_account AS notes ON notes.account_id=index_set.owner_id
WHERE index_set.file_hash=%(file)s AND index_set.split_hash=%(split)s
  AND index_set.windows=%(windows)s AND index_set.model=%(model)s
"""


def _set(row) -> PassageSet:
    return PassageSet(row["owner_id"], row["id"], row["file_hash"], row["split_hash"],
                      row["dimensions"], row["ready_at"], row["failed_at"],
                      row["failed_recently"], row["held"], row["kept_for"])


def halfvec(vector) -> str:
    """A vector as pgvector's text form, for ``%s::halfvec``."""
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def _fingerprints(conn, claim) -> tuple[str, str]:
    """The claimed book's ``(file_hash, split_hash)``. Raises ``LookupError`` when it is not the
    reader's live book in that incarnation, ``FileUnknownForIndex`` when it has no fingerprint."""
    if claim.book_id is None or claim.book_incarnation is None:
        raise ValueError("only a book's job has a passage set")
    mine = conn.execute(
        """
        SELECT file_hash,split_hash FROM public.books
        WHERE owner_id=%s AND id=%s AND incarnation=%s AND deleted_at IS NULL
        """,
        (claim.owner_id, claim.book_id, claim.book_incarnation),
    ).fetchone()
    if mine is None:
        raise LookupError("unknown book")
    if mine["file_hash"] is None or mine["split_hash"] is None:
        raise FileUnknownForIndex("the book has no fingerprint")
    return mine["file_hash"], mine["split_hash"]


def _find_or_make(conn, file_hash: str, split_hash: str, *, windows: str, model: str,
                  dimensions: int, create: bool, job) -> tuple[PassageSet | None, bool]:
    """The set of one file for a window version and model, made now with ``create`` if there is
    none (two callers making it at once make one), and whether this call made it. ``job``: the
    claim whose job is stamped with when it made the set, in the same transaction, or None."""
    key = {"file": file_hash, "split": split_hash, "windows": windows, "model": model,
           "skip": FAILED_SKIP.total_seconds()}
    found = conn.execute(_SET, key).fetchone()
    made = False
    if found is None and create:
        with conn.transaction():
            made = conn.execute(
                """
                INSERT INTO public.passage_sets
                  (owner_id,file_hash,split_hash,windows,model,dimensions)
                SELECT notes.account_id,%s,%s,%s,%s,%s FROM public.notes_account AS notes
                ON CONFLICT (owner_id,file_hash,split_hash,windows,model) DO NOTHING
                RETURNING id
                """,
                (file_hash, split_hash, windows, model, dimensions),
            ).fetchone() is not None
            if made and job is not None:
                conn.execute(
                    """
                    UPDATE public.jobs
                    SET payload_metadata=payload_metadata
                                         ||jsonb_build_object('new_set_at',now()),
                        updated_at=now()
                    WHERE owner_id=%s AND id=%s
                    """,
                    (job.owner_id, job.job_id),
                )
        conn.commit()
        # Read committed: the winner's row, if another run made it meanwhile.
        found = conn.execute(_SET, key).fetchone()
        if found is None:
            raise RuntimeError("the notes account is missing")
    return (None if found is None else _set(found)), made


class PassageSetWrites:
    """Mixed into ``PostgresWorkerRepository``, which supplies ``_connect``."""

    __slots__ = ()

    def book_fingerprints(self, claim) -> tuple[str, str]:
        """The claimed book's ``(file_hash, split_hash)``, which key its set. Raises
        ``LookupError`` when it is not the reader's live book in that incarnation, and
        ``FileUnknownForIndex`` when it has no fingerprint."""
        with self._connect() as conn:
            return _fingerprints(conn, claim)

    def passage_set(self, claim, *, windows: str, model: str, dimensions: int,
                    create: bool = False) -> tuple[PassageSet | None, bool]:
        """The set of the claimed book's file for this window version and model, and whether this
        call made it. With ``create`` it is made now if there is none; the job is marked with
        the time (``payload_metadata.new_set_at``) in the same transaction, for the reader's day
        guard (``new_passage_sets_today``). Two runs making it at once make one.

        Raises ``LookupError`` when the claimed book is not the reader's live book in that
        incarnation, and ``FileUnknownForIndex`` when it has no fingerprint."""
        with self._connect() as conn:
            file_hash, split_hash = _fingerprints(conn, claim)
            return _find_or_make(conn, file_hash, split_hash, windows=windows, model=model,
                                 dimensions=dimensions, create=create, job=claim)

    def passage_set_for_file(self, file_hash: str, split_hash: str, *, windows: str, model: str,
                             dimensions: int, create: bool = False
                             ) -> tuple[PassageSet | None, bool]:
        """As ``passage_set``, for a file known by its two fingerprints rather than a reader's
        book: the catalogue's pre-built index (ADR 0062), which no reader's job asks for, so no
        day guard counts it."""
        with self._connect() as conn:
            return _find_or_make(conn, file_hash, split_hash, windows=windows, model=model,
                                 dimensions=dimensions, create=create, job=None)

    def new_passage_sets_today(self, owner_id: uuid.UUID) -> int:
        """How many sets this owner's own ``passage_index`` runs made since the start of the UTC
        day, by when each was made (a job's ``updated_at`` moves when it ends or is retried).
        Read from the owner's jobs only, so erasing the reader erases the count."""
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT count(*) AS made FROM public.jobs
                WHERE owner_id=%s AND kind='passage_index' AND payload_metadata ? 'new_set_at'
                  AND (payload_metadata->>'new_set_at')::timestamptz
                      >=(date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
                """,
                (owner_id,),
            ).fetchone()["made"]

    def hold_passage_set(self, index_set: PassageSet, token: uuid.UUID) -> bool:
        """Take or renew this run's hold on the set. True when the run holds it now: nobody held
        it, the other hold ran out, or the hold is already this run's. A set marked failed more
        than ``FAILED_SKIP`` ago is cleared of the mark as it is taken; one marked since is not
        taken."""
        with self._connect() as conn, conn.transaction():
            return conn.execute(
                """
                UPDATE public.passage_sets
                SET building_token=%(token)s,
                    building_until=now()+(%(hold)s*interval '1 second'),
                    failed_at=NULL
                WHERE owner_id=%(owner)s AND id=%(id)s
                  AND (failed_at IS NULL OR failed_at<=now()-(%(skip)s*interval '1 second'))
                  AND (building_token IS NULL OR building_token=%(token)s
                       OR building_until<now())
                RETURNING id
                """,
                {"token": token, "hold": HOLD_FOR.total_seconds(), "owner": index_set.owner_id,
                 "id": index_set.id, "skip": FAILED_SKIP.total_seconds()},
            ).fetchone() is not None

    def finished_passage_chapters(self, index_set: PassageSet) -> frozenset[int]:
        with self._connect() as conn:
            return frozenset(row["atom"] for row in conn.execute(
                "SELECT atom FROM public.passage_chapters WHERE owner_id=%s AND set_id=%s",
                (index_set.owner_id, index_set.id)).fetchall())

    def stored_passage_starts(self, index_set: PassageSet, atom: int) -> frozenset[int]:
        """Where the windows of a chapter already stored start: a chapter not yet finished may
        have some, from a run that stopped between its batches."""
        with self._connect() as conn:
            return frozenset(row["start_offset"] for row in conn.execute(
                "SELECT start_offset FROM public.passages"
                " WHERE owner_id=%s AND set_id=%s AND atom=%s",
                (index_set.owner_id, index_set.id, atom)).fetchall())

    def store_passage_windows(self, index_set: PassageSet, token: uuid.UUID, *, atom: int,
                              windows, length: int | None = None) -> None:
        """Write a batch of a chapter's windows ``[(start, end, numbers), ...]`` in one
        transaction that first checks the hold is still this run's and renews it (``HoldLost``
        otherwise, and nothing is written). With ``length``, the batch is the chapter's last and
        its ``passage_chapters`` row is written with it: the door and the shelf serve only
        chapters with that row, so a chapter is whole or absent to every reader."""
        rows = [(index_set.owner_id, index_set.id, atom, start, end, halfvec(vector))
                for start, end, vector in windows]
        if any(len(vector) != index_set.dimensions for _start, _end, vector in windows):
            raise ValueError("numbers of another size than the set's")
        with self._connect() as conn, conn.transaction():
            held = conn.execute(
                """
                UPDATE public.passage_sets
                SET building_until=now()+(%s*interval '1 second')
                WHERE owner_id=%s AND id=%s AND building_token=%s AND failed_at IS NULL
                RETURNING id
                """,
                (HOLD_FOR.total_seconds(), index_set.owner_id, index_set.id, token),
            ).fetchone()
            if held is None:
                raise HoldLost("the set is held by another run")
            if rows:
                with conn.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO public.passages"
                        " (owner_id,set_id,atom,start_offset,end_offset,meaning)"
                        " VALUES (%s,%s,%s,%s,%s,%s::halfvec)",
                        rows,
                    )
            if length is not None:
                conn.execute(
                    "INSERT INTO public.passage_chapters (owner_id,set_id,atom,length)"
                    " VALUES (%s,%s,%s,%s)",
                    (index_set.owner_id, index_set.id, atom, length),
                )

    def release_passage_set(self, index_set: PassageSet, token: uuid.UUID, *,
                            ready: bool) -> None:
        """Let go of the set; with ``ready``, mark it ready (every content chapter is in)."""
        with self._connect() as conn, conn.transaction():
            conn.execute(
                """
                UPDATE public.passage_sets
                SET building_token=NULL,building_until=NULL,
                    ready_at=CASE WHEN %s THEN COALESCE(ready_at,now()) ELSE ready_at END
                WHERE owner_id=%s AND id=%s AND building_token=%s
                """,
                (ready, index_set.owner_id, index_set.id, token),
            )

    def fail_passage_set(self, index_set: PassageSet, token: uuid.UUID) -> None:
        """Mark the set failed (a window could not be embedded) and let go: the door and the
        shelf skip it, and runs leave it alone for ``FAILED_SKIP``."""
        with self._connect() as conn, conn.transaction():
            conn.execute(
                """
                UPDATE public.passage_sets
                SET building_token=NULL,building_until=NULL,failed_at=now()
                WHERE owner_id=%s AND id=%s AND building_token=%s
                """,
                (index_set.owner_id, index_set.id, token),
            )

    # ---- the catalogue's kept sets (ADR 0062, migration 0061) -----------------------------------

    def kept_passage_sets(self, kept_for: str, *, windows: str, model: str) -> list[PassageSet]:
        """The sets kept for one catalogue book (``gutenberg:<number>``) of this window version
        and model: usually one; two while a changed file's new set is being built."""
        with self._connect() as conn:
            return [_set(row) for row in conn.execute(
                """
                SELECT index_set.owner_id,index_set.id,index_set.file_hash,index_set.split_hash,
                       index_set.dimensions,index_set.ready_at,index_set.failed_at,
                       COALESCE(index_set.failed_at>now()-(%(skip)s*interval '1 second'),false)
                         AS failed_recently,
                       COALESCE(index_set.building_until>now(),false) AS held,
                       index_set.kept_for
                FROM public.passage_sets AS index_set
                JOIN public.notes_account AS notes ON notes.account_id=index_set.owner_id
                WHERE index_set.kept_for=%(kept)s AND index_set.windows=%(windows)s
                  AND index_set.model=%(model)s
                ORDER BY index_set.kept_since,index_set.id
                """,
                {"kept": kept_for, "windows": windows, "model": model,
                 "skip": FAILED_SKIP.total_seconds()}).fetchall()]

    def keep_passage_set(self, index_set: PassageSet, kept_for: str) -> bool:
        """Mark the set kept for this catalogue book, from now (or from when it was first kept
        for it), and clear any "no holder since" mark the purge gave it before: the purge never
        marks or erases a kept set. A set already kept for another catalogue book (the same file
        under two numbers) stays that book's. True when the set is kept for this book now."""
        with self._connect() as conn, conn.transaction():
            return conn.execute(
                """
                UPDATE public.passage_sets
                SET kept_since=CASE WHEN kept_for=%(kept)s THEN kept_since ELSE now() END,
                    kept_for=%(kept)s,no_holder_since=NULL
                WHERE owner_id=%(owner)s AND id=%(id)s
                  AND (kept_for IS NULL OR kept_for=%(kept)s)
                RETURNING id
                """,
                {"kept": kept_for, "owner": index_set.owner_id, "id": index_set.id},
            ).fetchone() is not None

    def settle_kept_passage_sets(self, index_set: PassageSet, kept_for: str) -> int:
        """Once ``index_set`` is complete and kept for this catalogue book, every other set kept
        for it (an earlier file of the book, another model or window version) loses its mark, so
        the purge treats it as any set from its next run: erased at once if of another model or
        window version, else 30 days after no reader holds its file. How many lost it."""
        with self._connect() as conn, conn.transaction():
            return len(conn.execute(
                """
                UPDATE public.passage_sets SET kept_for=NULL,kept_since=NULL
                WHERE kept_for=%s AND NOT (owner_id=%s AND id=%s)
                RETURNING id
                """,
                (kept_for, index_set.owner_id, index_set.id)).fetchall())

    def unkeep_passage_sets(self, kept_for: str | None = None) -> int:
        """The operator's undo: every kept set (or those of one catalogue book) loses its mark,
        and is from then on a set like any other. How many lost it."""
        with self._connect() as conn, conn.transaction():
            return len(conn.execute(
                """
                UPDATE public.passage_sets SET kept_for=NULL,kept_since=NULL
                WHERE kept_for IS NOT NULL AND (%(kept)s::text IS NULL OR kept_for=%(kept)s)
                RETURNING id
                """,
                {"kept": kept_for}).fetchall())

    def kept_passage_summary(self) -> list[dict]:
        """For the operator: each kept set's book, model, chapters, windows and state. Numbers,
        positions' counts and catalogue numbers only."""
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT index_set.kept_for,index_set.windows,index_set.model,
                       index_set.kept_since,index_set.ready_at IS NOT NULL AS ready,
                       index_set.failed_at IS NOT NULL AS failed,
                       COALESCE(index_set.building_until>now(),false) AS held,
                       (SELECT count(*) FROM public.passage_chapters AS chapter
                        WHERE (chapter.owner_id,chapter.set_id)=(index_set.owner_id,index_set.id))
                         AS chapters,
                       (SELECT count(*) FROM public.passages AS window_row
                        WHERE (window_row.owner_id,window_row.set_id)
                              =(index_set.owner_id,index_set.id)) AS windows_stored
                FROM public.passage_sets AS index_set
                WHERE index_set.kept_for IS NOT NULL
                ORDER BY index_set.kept_since,index_set.kept_for,index_set.id
                """).fetchall()

    # ---- the pre-build command's own bookkeeping (ADR 0062) -------------------------------------

    @contextmanager
    def prebuild_lock(self):
        """Yields whether this process holds the pre-build's lock (a session advisory lock on
        its own connection, held until the block ends): a second run finds it taken."""
        conn = self._connect()
        try:
            conn.autocommit = True
            yield bool(conn.execute("SELECT pg_try_advisory_lock(%s) AS got",
                                    (PREBUILD_LOCK,)).fetchone()["got"])
        finally:
            conn.close()

    def prebuild_skip(self, kept_for: str) -> tuple[str, float] | None:
        """The reason the command could not build this catalogue book, and how many seconds ago
        it found it, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT reason, extract(epoch FROM now()-checked_at)::float8 AS age"
                " FROM public.passage_prebuild_skips WHERE kept_for=%s", (kept_for,)).fetchone()
        return None if row is None else (row["reason"], row["age"])

    def record_prebuild_skip(self, kept_for: str, reason: str) -> None:
        with self._connect() as conn, conn.transaction():
            conn.execute(
                """
                INSERT INTO public.passage_prebuild_skips (kept_for,reason) VALUES (%s,%s)
                ON CONFLICT (kept_for) DO UPDATE SET reason=excluded.reason,checked_at=now()
                """, (kept_for, reason))

    def forget_prebuild_skip(self, kept_for: str) -> None:
        with self._connect() as conn, conn.transaction():
            conn.execute("DELETE FROM public.passage_prebuild_skips WHERE kept_for=%s",
                         (kept_for,))

    def prebuild_skips(self) -> list[dict]:
        """For the operator: every remembered skip, oldest first."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT kept_for,reason,checked_at FROM public.passage_prebuild_skips"
                " ORDER BY checked_at,kept_for").fetchall()
