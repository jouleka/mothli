"""The worker's writes to the passage index (ADR 0060 section 10, migration 0059).

A mixin of ``PostgresWorkerRepository``: the BYPASSRLS worker role finds or makes the set of the
claimed reader's file and writes it, one chapter per transaction. It never reads a reader's file
or read map (those go through the tenant role) and never deletes (only the purge does).

A run holds a set while it builds: a random token and a time (``building_token``,
``building_until``), taken only when nobody else holds it or the other hold has run out, renewed
as the run goes, and checked again in the transaction that writes each chapter. The token names
no reader and no job.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg.types.json

# How long a hold lasts without being renewed: a run renews it every few windows, so a run that
# died is replaced after this long.
HOLD_FOR = timedelta(minutes=5)
# A set marked failed (its model could not run) is skipped this long, then tried again.
FAILED_SKIP = timedelta(hours=24)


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


_SET = """
SELECT index_set.owner_id,index_set.id,index_set.file_hash,index_set.split_hash,
       index_set.dimensions,index_set.ready_at,index_set.failed_at,
       COALESCE(index_set.failed_at>now()-(%(skip)s*interval '1 second'),false) AS failed_recently
FROM public.passage_sets AS index_set
JOIN public.notes_account AS notes ON notes.account_id=index_set.owner_id
WHERE index_set.file_hash=%(file)s AND index_set.split_hash=%(split)s
  AND index_set.windows=%(windows)s AND index_set.model=%(model)s
"""


def _set(row) -> PassageSet:
    return PassageSet(row["owner_id"], row["id"], row["file_hash"], row["split_hash"],
                      row["dimensions"], row["ready_at"], row["failed_at"],
                      row["failed_recently"])


def _halfvec(vector) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


class PassageSetWrites:
    """Mixed into ``PostgresWorkerRepository``, which supplies ``_connect``."""

    __slots__ = ()

    def book_fingerprints(self, claim) -> tuple[str, str]:
        """The claimed book's ``(file_hash, split_hash)``, which key its set. Raises
        ``LookupError`` when it is not the reader's live book in that incarnation, and
        ``FileUnknownForIndex`` when it has no fingerprint."""
        if claim.book_id is None or claim.book_incarnation is None:
            raise ValueError("only a book's job has a passage set")
        with self._connect() as conn:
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

    def passage_set(self, claim, *, windows: str, model: str, dimensions: int,
                    create: bool = False) -> tuple[PassageSet | None, bool]:
        """The set of the claimed book's file for this window version and model, and whether this
        call made it. With ``create`` it is made now if there is none; the job is marked
        (``payload_metadata.new_set``) in the same transaction, for the reader's day guard
        (``new_passage_sets_today``). Two runs making it at once make one.

        Raises ``LookupError`` when the claimed book is not the reader's live book in that
        incarnation, and ``FileUnknownForIndex`` when it has no fingerprint."""
        if claim.book_id is None or claim.book_incarnation is None:
            raise ValueError("only a book's job has a passage set")
        skip = FAILED_SKIP.total_seconds()
        with self._connect() as conn:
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
            key = {"file": mine["file_hash"], "split": mine["split_hash"], "windows": windows,
                   "model": model, "skip": skip}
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
                        (mine["file_hash"], mine["split_hash"], windows, model, dimensions),
                    ).fetchone() is not None
                    if made:
                        conn.execute(
                            """
                            UPDATE public.jobs
                            SET payload_metadata=payload_metadata||%s,updated_at=now()
                            WHERE owner_id=%s AND id=%s
                            """,
                            (psycopg.types.json.Jsonb({"new_set": True}), claim.owner_id,
                             claim.job_id),
                        )
                conn.commit()
                # Read committed: the winner's row, if another run made it meanwhile.
                found = conn.execute(_SET, key).fetchone()
                if found is None:
                    raise RuntimeError("the notes account is missing")
        return (None if found is None else _set(found)), made

    def new_passage_sets_today(self, owner_id: uuid.UUID) -> int:
        """How many sets this owner's own ``passage_index`` runs made since the start of the UTC
        day. Read from the owner's jobs only, so erasing the reader erases the count."""
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT count(*) AS made FROM public.jobs
                WHERE owner_id=%s AND kind='passage_index'
                  AND payload_metadata @> '{"new_set":true}'::jsonb
                  AND updated_at>=(date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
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

    def store_passage_chapter(self, index_set: PassageSet, token: uuid.UUID, *, atom: int,
                              length: int, windows) -> None:
        """Write one chapter and all its windows ``[(start, end, numbers), ...]`` in one
        transaction, only while the hold is still this run's (``HoldLost`` otherwise). A chapter
        is therefore whole or absent to every reader."""
        rows = [(index_set.owner_id, index_set.id, atom, start, end, _halfvec(vector))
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
            conn.execute(
                "INSERT INTO public.passage_chapters (owner_id,set_id,atom,length)"
                " VALUES (%s,%s,%s,%s)",
                (index_set.owner_id, index_set.id, atom, length),
            )
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO public.passages"
                    " (owner_id,set_id,atom,start_offset,end_offset,meaning)"
                    " VALUES (%s,%s,%s,%s,%s,%s::halfvec)",
                    rows,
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
        """Mark the set failed (its model could not run) and let go: the door and the shelf
        skip it, and runs leave it alone for ``FAILED_SKIP``."""
        with self._connect() as conn, conn.transaction():
            conn.execute(
                """
                UPDATE public.passage_sets
                SET building_token=NULL,building_until=NULL,failed_at=now()
                WHERE owner_id=%s AND id=%s AND building_token=%s
                """,
                (index_set.owner_id, index_set.id, token),
            )
