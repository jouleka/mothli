"""Durable PostgreSQL job leases (LIT-44) and the fenced publish of a chapter's story memory
(ADR 0042 part 2) into the edition of the reader's file (ADR 0044 step 3)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.hosted.audit import record_event
from app.hosted.passage_sets import PassageSetWrites
from app.hosted.tenant.grants import (
    ALL_TABLE_PRIVILEGES,
    WORKER_COLUMN_PRIVILEGES,
    WORKER_FUNCTION_PRIVILEGES,
    WORKER_TABLE_PRIVILEGES,
)

# ADR 0041 section 5: the companion's background kinds. At most one of an owner, kind and book
# waits (a unique index) and at most one runs (the claim); they wait while the platform's provider
# account is paused and while their owner is at a companion cap. ADR 0042 part 3 adds story memory.
# passage_index (ADR 0060) builds the passage index on this server's processor: it calls no AI
# company and spends nothing, so neither the reader's background guard nor a provider's pause
# holds it; whether Mothli works for the reader at all (``background_held``) does.
COMPANION_KINDS = frozenset({"chapter_notes", "recollect", "story_memory", "passage_index"})
UNPAID_KINDS = frozenset({"passage_index"})
PAUSABLE_PROVIDERS = frozenset({"typesafe", "openai-compatible", "anthropic"})
PAUSE_REASONS = frozenset({"no_credits", "unauthorized"})
# The failures of a story-memory run that the chapter itself causes (ADR 0042 section 2): two
# failed runs of the same chapter with one of these make the next run keep it unremembered.
CHAPTER_FAILURES = frozenset({"grounding_rejected", "invalid_model_output"})

_WORKER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_FAILURE_CODES = frozenset(
    {
        "attempts_exhausted",
        "budget_exceeded",
        "cancelled",
        "grounding_rejected",
        "internal_error",
        "invalid_model_output",
        "provider_rejected",
        "provider_unavailable",
        "source_integrity",
        "source_missing",
        "too_many_unremembered",
    }
)
# ADR 0042 part 5: this many chapters in a row kept unremembered stop a book's story memory (the
# model is likely failing every chapter, each paid for twice and kept empty).
UNREMEMBERED_IN_A_ROW = 3
# A short per-book fence for the gap between folding any waiting request and requeueing
# the original job. A concurrent page turn must see either the retry or the final failure.
MEMORY_QUEUE_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 62))"


class LostLeaseError(RuntimeError):
    pass


class ChapterAlreadyPublished(RuntimeError):
    """A chapter's story memory is already published: a second publish changes nothing."""


class StoryMemoryMoved(RuntimeError):
    """A book's story memory changed after its working copy was taken (a reader's correction):
    the chapter must be prepared again against the memory as it is now. Nothing was written."""


class ChapterTaken(RuntimeError):
    """Another story-memory run, of this reader or any other, holds this chapter of this edition
    (the build slot, migration 0033): this run spends nothing and comes back later."""


class FileUnknown(ValueError):
    """The reader's book has no fingerprint (an import from before ADR 0044 step 1): no edition
    can be its, so nothing is built. Content-free."""


# How long a run that found its chapter taken waits before its reader's next run (ADR 0044
# section 3: "a couple of minutes"): by then the chapter is published, or the other run's lease
# has lapsed and the next claim has freed the slot.
CHAPTER_TAKEN_WAIT = timedelta(minutes=2)


@dataclass(frozen=True, slots=True)
class Edition:
    """One edition (ADR 0044 section 2): the notes account's marked ``books`` row of one file."""

    owner_id: uuid.UUID
    book_id: uuid.UUID
    incarnation: uuid.UUID
    file_hash: str
    split_hash: str


# The live edition of a file: the notes account's one marked live book with both fingerprints
# (``ux_books_one_live_edition`` lets there be one at most).
_EDITION = """
SELECT edition.owner_id,edition.id,edition.incarnation,edition.file_hash,edition.split_hash
FROM public.books AS edition
JOIN public.notes_account AS notes ON notes.account_id=edition.owner_id
WHERE edition.edition_of IS NOT NULL AND edition.deleted_at IS NULL
  AND edition.file_hash=%s AND edition.split_hash=%s
"""

# The chapters of an edition with a live receipt, at or before a bound: what the worker may read
# of an edition before it knows anything else (``through`` is the reader's own target).
_EDITION_CHAPTERS = """
SELECT chapter.revealed_at,chapter.kind FROM public.chapters AS chapter
JOIN public.ingested_chapters AS receipt
  ON (receipt.owner_id,receipt.book_id,receipt.book_incarnation,receipt.chapter_id)
   =(chapter.owner_id,chapter.book_id,chapter.book_incarnation,chapter.id)
WHERE chapter.owner_id=%(owner)s AND chapter.book_id=%(book)s
  AND chapter.book_incarnation=%(incarnation)s AND chapter.retracted_at IS NULL
  AND receipt.retracted_at IS NULL
  AND chapter.revealed_at>=%(first)s AND chapter.revealed_at<=%(last)s
"""


# Where a reader stands, for their background work (ADR 0045 section 5): their state from
# ``reader_plan_state`` (the one function the session, the spend check and this all call), whether
# they signed up within the warm-up's days, what Mothli's background work for them has cost (the
# ledger and every reservation still open, of any age: before they first pay that is their chapter
# notes alone, recollections coming only from replies), and how many chapters their story-memory
# runs were the first to build, ever (their jobs that published; a job row is kept for the life of
# the account, so for a new reader this is the count over the whole time they have been new).
_STANDING = """
SELECT plan.state,
       COALESCE(person.created_at>now()-make_interval(days=>%(days)s::integer),false) AS warm,
       COALESCE((SELECT sum(entry.usd) FROM public.cost_ledger AS entry
                 WHERE entry.owner_id=%(owner)s AND entry.background),0)
       + COALESCE((SELECT sum(held.reserved_usd) FROM public.cost_reservations AS held
                   WHERE held.owner_id=%(owner)s AND held.background AND held.state='reserved'),0)
         AS notes_usd,
       (SELECT count(*) FROM public.jobs AS job
        WHERE job.owner_id=%(owner)s AND job.kind='story_memory'
          AND job.payload_metadata @> '{"published":true}'::jsonb) AS first_builds
FROM public.reader_plan_state(%(owner)s) AS plan
LEFT JOIN public.users AS person ON person.id=%(owner)s
"""


def background_held(conn: psycopg.Connection, owner_id: uuid.UUID) -> bool:
    """Whether Mothli does no background work for this reader now (ADR 0045 section 5, ADR
    0046): a plan they had has stopped (``ended``), or they have never had a plan or a gift
    (``new``) and are past the warm-up: more than ``HOSTED_WARMUP_DAYS`` since sign-up,
    ``HOSTED_WARMUP_NOTES_USD`` of chapter notes, or ``HOSTED_WARMUP_NEW_CHAPTERS`` chapters of
    story memory their reading was the first to build. While they pay, never. Before any of
    that, their answer about AI consent (ADR 0047, ``consent.stops_background``): a "no" or a
    yes to an older version holds every companion job, and so does no answer at all once the web
    asks too. Read on the caller's
    connection (rows as dicts); it writes nothing and is told to no reader."""
    from app.hosted.companion.spend import spend_limits
    from app.hosted.consent import background_stopped_for

    if background_stopped_for(conn, owner_id):
        return True
    limits = spend_limits()
    row = conn.execute(_STANDING, {"owner": owner_id, "days": limits.warmup_days}).fetchone()
    if row["state"] == "ended":
        return True
    return row["state"] == "new" and (
        not row["warm"] or row["notes_usd"] >= limits.warmup_notes_usd
        or row["first_builds"] >= limits.warmup_new_chapters)


def _edition(row) -> Edition:
    return Edition(owner_id=row["owner_id"], book_id=row["id"], incarnation=row["incarnation"],
                   file_hash=row["file_hash"], split_hash=row["split_hash"])


class JobIdempotencyError(RuntimeError):
    pass


class WorkerConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class SanitizedFailure:
    code: str
    retryable: bool

    def __post_init__(self) -> None:
        if self.code not in _FAILURE_CODES:
            raise ValueError("failure code must use the reviewed content-free vocabulary")
        if not isinstance(self.retryable, bool):
            raise TypeError("retryable must be a boolean")

    def as_json(self) -> dict[str, str | bool]:
        return {"code": self.code, "retryable": self.retryable}


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    owner_id: uuid.UUID
    job_id: uuid.UUID
    book_id: uuid.UUID | None
    book_incarnation: uuid.UUID | None
    kind: str
    attempt_no: int
    worker_id: str
    lease_token: str = field(repr=False)
    gap_atom: int | None = None
    gap_epoch: int | None = None


def _seconds(value: timedelta, *, allow_zero: bool = False) -> float:
    seconds = value.total_seconds()
    if seconds < 0 or (seconds == 0 and not allow_zero) or seconds > 24 * 60 * 60:
        raise ValueError("job duration must be within the allowed positive bound")
    return seconds


def _token_digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


@dataclass(slots=True)
class PostgresWorkerRepository(PassageSetWrites):
    """Privileged cross-tenant scheduler boundary; every post-claim mutation carries owner + job."""

    _dsn: str = field(repr=False)

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._dsn, row_factory=dict_row)

    def check_runtime_role(self) -> None:
        required = {
            f"public.{table}": set(privileges)
            for table, privileges in WORKER_TABLE_PRIVILEGES.items()
        }
        all_privileges = set(ALL_TABLE_PRIVILEGES)
        with self._connect() as conn:
            role = conn.execute(
                """
                SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication,rolinherit,
                       EXISTS (SELECT 1 FROM pg_auth_members WHERE member=role_row.oid)
                         AS has_membership
                FROM pg_roles AS role_row WHERE rolname=current_user
                """
            ).fetchone()
            invalid = role is None or role["rolsuper"] or not role["rolbypassrls"] or any(
                role[name]
                for name in (
                    "rolcreatedb", "rolcreaterole", "rolreplication", "rolinherit", "has_membership"
                )
            )
            if invalid:
                raise WorkerConfigurationError(
                    "HOSTED_WORKER_DSN must use an isolated non-superuser BYPASSRLS role"
                )
            incorrect = []
            for table, expected in sorted(required.items()):
                for privilege in sorted(all_privileges):
                    held = bool(
                        conn.execute(
                            "SELECT has_table_privilege(current_user,%s,%s)",
                            (table, privilege),
                        ).fetchone()["has_table_privilege"]
                    )
                    if held != (privilege in expected):
                        incorrect.append(f"{table}:{privilege}")
            unexpected = conn.execute(
                """
                SELECT table_name FROM information_schema.tables
                WHERE table_schema='public' AND table_type='BASE TABLE'
                  AND table_name<>ALL(%s)
                  AND has_table_privilege(
                    current_user,quote_ident(table_schema)||'.'||quote_ident(table_name),
                    'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                ORDER BY table_name
                """,
                ([name.removeprefix("public.") for name in required],),
            ).fetchall()
            # ADR 0045 step 6: SELECT on the listed columns of a table and on no other column
            # of it, and nothing else on any of its columns but what the table-wide list gives
            # (ADR 0060: INSERT on passages); and EXECUTE on its one function.
            for table, allowed in sorted(WORKER_COLUMN_PRIVILEGES.items()):
                whole = WORKER_TABLE_PRIVILEGES.get(table, frozenset())
                for column in conn.execute(
                    """
                    SELECT attname FROM pg_attribute
                    WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped
                    ORDER BY attnum
                    """,
                    (f"public.{table}",),
                ).fetchall():
                    for privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
                        held = conn.execute(
                            "SELECT has_column_privilege(current_user,%s,%s,%s) AS held",
                            (f"public.{table}", column["attname"], privilege),
                        ).fetchone()["held"]
                        if held != (privilege in whole or (
                                privilege == "SELECT" and column["attname"] in allowed)):
                            incorrect.append(f"{table}.{column['attname']}:{privilege}")
            for function in sorted(WORKER_FUNCTION_PRIVILEGES):
                if not conn.execute(
                    "SELECT has_function_privilege(current_user,%s,'EXECUTE') AS held",
                    (f"public.{function}",),
                ).fetchone()["held"]:
                    incorrect.append(f"{function}:EXECUTE")
        if incorrect or unexpected:
            raise WorkerConfigurationError(
                "worker runtime role privileges are not the reviewed repository allow-list"
            )

    @staticmethod
    def _validate_worker_id(worker_id: str) -> None:
        if not isinstance(worker_id, str) or _WORKER_ID_RE.fullmatch(worker_id) is None:
            raise ValueError("worker id must use the bounded content-free identifier format")

    @staticmethod
    def _fold_memory_request(conn, owner_id, job_id, book_id, failure=None):
        """The retry rereads the whole target. A page turn during a failed attempt must
        not replace that attempt with a fresh budget and no backoff (ADR 0061)."""
        conn.execute(MEMORY_QUEUE_LOCK, (book_id,))
        conn.execute(
            """
            UPDATE public.jobs AS waiting
            SET state='cancelled',completed_at=now(),updated_at=now(),
                sanitized_error=%s::jsonb
            FROM public.jobs AS active
            WHERE active.owner_id=%s AND active.id=%s AND active.kind='story_memory'
              AND (waiting.owner_id,waiting.book_id,waiting.book_incarnation,waiting.kind)
                = (active.owner_id,active.book_id,active.book_incarnation,active.kind)
              AND waiting.state='pending'
            """, (Jsonb(failure.as_json()) if failure else None, owner_id, job_id))

    @staticmethod
    def _requeue(
        conn: psycopg.Connection,
        *,
        owner_id: uuid.UUID,
        job_id: uuid.UUID,
        kind: str,
        retry_seconds: float,
        failure: SanitizedFailure | None = None,
    ) -> None:
        """Put a job back to wait. A companion job whose owner, kind and book already has a job
        waiting is cancelled instead: the waiting one does the same work from the rows as they
        are then (ADR 0041 section 5), and only one may wait."""
        error = None if failure is None else psycopg.types.json.Jsonb(failure.as_json())
        pending = (
            """
            UPDATE public.jobs
            SET state='pending',run_after=now()+(%s*interval '1 second'),updated_at=now(),
                sanitized_error=COALESCE(%s::jsonb,sanitized_error)
            WHERE owner_id=%s AND id=%s
            """,
            (retry_seconds, error, owner_id, job_id),
        )
        if kind not in COMPANION_KINDS:
            conn.execute(*pending)
            return
        try:
            with conn.transaction():
                conn.execute(*pending)
            return
        except psycopg.errors.UniqueViolation:
            pass
        conn.execute(
            """
            UPDATE public.jobs
            SET state='cancelled',completed_at=now(),updated_at=now(),
                sanitized_error=COALESCE(%s::jsonb,sanitized_error)
            WHERE owner_id=%s AND id=%s
            """,
            (error, owner_id, job_id),
        )

    @classmethod
    def _recover_expired(cls, conn: psycopg.Connection) -> None:
        rows = conn.execute(
            """
            SELECT attempt.owner_id,attempt.job_id,attempt.attempt_no,job.kind,job.book_id,
                   job.attempt_count,job.max_attempts,job.cancellation_requested_at
            FROM public.job_attempts AS attempt
            JOIN public.jobs AS job
              ON (job.owner_id,job.id)=(attempt.owner_id,attempt.job_id)
            WHERE attempt.finished_at IS NULL AND attempt.lease_expires_at<=now()
              AND job.state IN ('leased','running')
            ORDER BY attempt.lease_expires_at,attempt.owner_id,attempt.job_id
            FOR UPDATE OF attempt,job SKIP LOCKED
            """
        ).fetchall()
        for row in rows:
            conn.execute(
                """
                UPDATE public.job_attempts
                SET finished_at=now(),outcome='expired'
                WHERE owner_id=%s AND job_id=%s AND attempt_no=%s AND finished_at IS NULL
                """,
                (row["owner_id"], row["job_id"], row["attempt_no"]),
            )
            if row["kind"] == "story_memory" and row["cancellation_requested_at"] is None:
                cls._fold_memory_request(conn, row["owner_id"], row["job_id"], row["book_id"])
            if row["cancellation_requested_at"] is not None:
                conn.execute(
                    """
                    UPDATE public.jobs
                    SET state='cancelled',completed_at=now(),updated_at=now()
                    WHERE owner_id=%s AND id=%s
                    """,
                    (row["owner_id"], row["job_id"]),
                )
            elif row["attempt_count"] >= row["max_attempts"]:
                conn.execute(
                    """
                    UPDATE public.jobs
                    SET state='failed',completed_at=now(),updated_at=now(),
                        sanitized_error='{"code":"attempts_exhausted","retryable":false}'::jsonb
                    WHERE owner_id=%s AND id=%s
                    """,
                    (row["owner_id"], row["job_id"]),
                )
            else:
                cls._requeue(
                    conn,
                    owner_id=row["owner_id"],
                    job_id=row["job_id"],
                    kind=row["kind"],
                    retry_seconds=0,
                )

    @staticmethod
    def _companion_capped(conn: psycopg.Connection, owner_id: uuid.UUID) -> bool:
        """Whether the companion's ``reserve_cost`` would refuse this owner's next background call
        for their background guard (Mothli's cost, never their own allowance: ADR 0041 section
        6, amended): the same SQL and the same comparison (``background_guard_reached``), read
        under the owner's spend lock, so the claim and the first paid call cannot disagree."""
        from app.hosted.companion.spend import background_guard_reached

        return background_guard_reached(conn, owner_id) is not None

    def claim_next(
        self,
        *,
        worker_id: str,
        lease_for: timedelta,
        kinds: frozenset[str] | None = None,
        gap_notes: bool = False,
    ) -> ClaimedJob | None:
        """Lease the next job, of ``kinds`` only when given (the kinds this worker can run).

        A companion job is skipped while another of the same owner, kind and book is leased or
        running, while any platform provider pause is in force, and while its owner is past
        their background guard; such an owner's job is moved to the start of the next UTC day.
        No companion job is held for its owner's own allowance, which counts only their
        conversation (ADR 0041 section 6, amended). A ``story_memory`` job is never held here:
        its spend is the notes account's (ADR 0044 section 5); the run itself applies the
        chapter guards and the notes ceiling, and waits for the next UTC day past either.

        Then where the owner stands with their plan (ADR 0045 section 5, ``background_held``): a
        companion job of any kind whose owner is ended, or new and past the warm-up, is finished
        here without work and without spending, as a cancelled job is, and the next job is
        looked for. A job already claimed or running is not touched: work that began is
        finished, as a reply under way is.
        """
        self._validate_worker_id(worker_id)
        lease_seconds = _seconds(lease_for)
        wanted = None if kinds is None else sorted(kinds)
        with self._connect() as conn, conn.transaction():
            self._recover_expired(conn)
            blocked_owners: list[uuid.UUID] = []
            capped_owners: list[uuid.UUID] = []
            while True:
                row = conn.execute(
                    """
                    SELECT job.owner_id,job.id,job.book_id,job.book_incarnation,
                           job.kind,job.attempt_count,job.payload_metadata
                    FROM public.jobs AS job
                    WHERE job.state='pending' AND job.run_after<=now()
                      AND job.cancellation_requested_at IS NULL
                      AND job.attempt_count<job.max_attempts
                      AND NOT (job.owner_id=ANY(%(blocked)s::uuid[]))
                      AND (%(kinds)s::text[] IS NULL OR job.kind=ANY(%(kinds)s::text[])
                           OR (%(gaps)s AND job.kind='chapter_notes'
                               AND job.payload_metadata ? 'gap_atom'))
                      AND (job.kind<>ALL(%(companion)s::text[]) OR (
                        (job.kind IN ('story_memory','passage_index')
                         OR NOT (job.owner_id=ANY(%(capped)s::uuid[])))
                        AND (job.kind='passage_index'
                             OR NOT EXISTS (SELECT 1 FROM public.provider_pauses AS pause
                                            WHERE pause.paused_until>now()))
                        AND NOT EXISTS (SELECT 1 FROM public.jobs AS active
                                        WHERE active.owner_id=job.owner_id
                                          AND active.kind=job.kind
                                          AND active.book_id IS NOT DISTINCT FROM job.book_id
                                          AND active.state IN ('leased','running'))))
                    ORDER BY job.priority DESC,job.run_after,job.created_at,job.id
                    FOR UPDATE OF job SKIP LOCKED
                    LIMIT 1
                    """,
                    {"blocked": blocked_owners, "kinds": wanted, "capped": capped_owners,
                     "gaps": gap_notes,
                     "companion": sorted(COMPANION_KINDS)},
                ).fetchone()
                if row is None:
                    return None
                lock = conn.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtextextended(%s::text,47)) AS acquired",
                    (row["owner_id"],),
                ).fetchone()
                if not lock["acquired"]:
                    blocked_owners.append(row["owner_id"])
                    continue
                if row["kind"] in COMPANION_KINDS - {"story_memory"} - UNPAID_KINDS and (
                        self._companion_capped(conn, row["owner_id"])):
                    # No background work of theirs is paid for before the next UTC day; their
                    # chat is not affected.
                    conn.execute(
                        """
                        UPDATE public.jobs
                        SET run_after=(date_trunc('day', now() AT TIME ZONE 'UTC')
                                       + interval '1 day') AT TIME ZONE 'UTC',
                            updated_at=now()
                        WHERE owner_id=%s AND id=%s AND state='pending'
                        """,
                        (row["owner_id"], row["id"]),
                    )
                    capped_owners.append(row["owner_id"])
                    continue
                if row["kind"] in COMPANION_KINDS and background_held(conn, row["owner_id"]):
                    # ADR 0045 section 5: no background work for this reader now (ended, or new
                    # and past the warm-up). Finished without work and without spending, as a
                    # cancelled job is: no attempt, no call, nothing read. Nothing is said to
                    # anyone; their next question asks for the work again.
                    conn.execute(
                        """
                        UPDATE public.jobs
                        SET state='cancelled',completed_at=now(),updated_at=now()
                        WHERE owner_id=%s AND id=%s AND state='pending'
                        """,
                        (row["owner_id"], row["id"]),
                    )
                    continue
                concurrency = conn.execute(
                    """
                    SELECT limits.max_provider_concurrency,
                           (SELECT count(*) FROM public.jobs AS active
                            WHERE active.owner_id=limits.owner_id
                              AND active.state IN ('leased','running')) AS active
                    FROM public.owner_limits AS limits WHERE limits.owner_id=%s
                    """,
                    (row["owner_id"],),
                ).fetchone()
                if concurrency is None:
                    raise WorkerConfigurationError("owner limit policy is unavailable")
                if concurrency["active"] < concurrency["max_provider_concurrency"]:
                    break
                blocked_owners.append(row["owner_id"])
            token = secrets.token_urlsafe(32)
            attempt_no = row["attempt_count"] + 1
            # A story-memory job put back to wait keeps the chapter it last worked on, but not
            # its build slot: the edition is taken out here, so the next attempt holds no slot
            # until it names one under its own lease (``begin_story_memory_chapter``).
            conn.execute(
                """
                UPDATE public.jobs
                SET state='leased',attempt_count=%s,updated_at=now(),
                    payload_metadata=payload_metadata-'edition'
                WHERE owner_id=%s AND id=%s AND state='pending'
                """,
                (attempt_no, row["owner_id"], row["id"]),
            )
            conn.execute(
                """
                INSERT INTO public.job_attempts
                  (owner_id,job_id,attempt_no,worker_id,lease_token_digest,leased_at,
                   lease_expires_at,heartbeat_at)
                VALUES (%s,%s,%s,%s,%s,now(),now()+(%s*interval '1 second'),now())
                """,
                (
                    row["owner_id"],
                    row["id"],
                    attempt_no,
                    worker_id,
                    _token_digest(token),
                    lease_seconds,
                ),
            )
            record_event(
                conn,
                owner_id=row["owner_id"],
                actor_kind="worker",
                action="job.claim",
                target_kind="job",
                target_id=row["id"],
                result="succeeded",
            )
        return ClaimedJob(
            owner_id=row["owner_id"],
            job_id=row["id"],
            book_id=row["book_id"],
            book_incarnation=row["book_incarnation"],
            kind=row["kind"],
            attempt_no=attempt_no,
            worker_id=worker_id,
            lease_token=token,
            gap_atom=row["payload_metadata"].get("gap_atom"),
            gap_epoch=row["payload_metadata"].get("gap_epoch"),
        )

    @staticmethod
    def _locked_lease(conn: psycopg.Connection, claim: ClaimedJob) -> dict:
        row = conn.execute(
            """
            SELECT job.state,job.kind,job.cancellation_requested_at,job.attempt_count,
                   job.max_attempts,attempt.lease_expires_at>now() AS lease_live
            FROM public.jobs AS job
            JOIN public.job_attempts AS attempt
              ON (attempt.owner_id,attempt.job_id)=(job.owner_id,job.id)
            WHERE job.owner_id=%s AND job.id=%s AND attempt.attempt_no=%s
              AND attempt.worker_id=%s AND attempt.lease_token_digest=%s
              AND attempt.finished_at IS NULL
            FOR UPDATE OF job,attempt
            """,
            (
                claim.owner_id,
                claim.job_id,
                claim.attempt_no,
                claim.worker_id,
                _token_digest(claim.lease_token),
            ),
        ).fetchone()
        if row is None or not row["lease_live"]:
            raise LostLeaseError("job lease is missing or expired")
        return row

    @staticmethod
    def _cancel_locked(conn: psycopg.Connection, claim: ClaimedJob) -> None:
        conn.execute(
            """
            UPDATE public.job_attempts
            SET finished_at=now(),outcome='cancelled'
            WHERE owner_id=%s AND job_id=%s AND attempt_no=%s AND finished_at IS NULL
            """,
            (claim.owner_id, claim.job_id, claim.attempt_no),
        )
        conn.execute(
            """
            UPDATE public.jobs
            SET state='cancelled',completed_at=now(),updated_at=now()
            WHERE owner_id=%s AND id=%s
            """,
            (claim.owner_id, claim.job_id),
        )

    def start(self, claim: ClaimedJob) -> bool:
        with self._connect() as conn, conn.transaction():
            row = self._locked_lease(conn, claim)
            if row["cancellation_requested_at"] is not None:
                self._cancel_locked(conn, claim)
                return False
            if row["state"] != "leased":
                raise LostLeaseError("job is not in leased state")
            conn.execute(
                "UPDATE public.jobs SET state='running',updated_at=now() "
                "WHERE owner_id=%s AND id=%s",
                (claim.owner_id, claim.job_id),
            )
            conn.execute(
                """
                UPDATE public.job_attempts SET started_at=now(),heartbeat_at=now()
                WHERE owner_id=%s AND job_id=%s AND attempt_no=%s
                """,
                (claim.owner_id, claim.job_id, claim.attempt_no),
            )
            record_event(
                conn,
                owner_id=claim.owner_id,
                actor_kind="worker",
                action="job.start",
                target_kind="job",
                target_id=claim.job_id,
                result="succeeded",
            )
        return True

    def heartbeat(self, claim: ClaimedJob, *, lease_for: timedelta) -> bool:
        lease_seconds = _seconds(lease_for)
        with self._connect() as conn, conn.transaction():
            row = self._locked_lease(conn, claim)
            if row["state"] not in {"leased", "running"}:
                raise LostLeaseError("job is not active")
            conn.execute(
                """
                UPDATE public.job_attempts
                SET heartbeat_at=now(),lease_expires_at=now()+(%s*interval '1 second')
                WHERE owner_id=%s AND job_id=%s AND attempt_no=%s
                """,
                (lease_seconds, claim.owner_id, claim.job_id, claim.attempt_no),
            )
            return row["cancellation_requested_at"] is not None

    def pause_provider(
        self, claim: ClaimedJob, *, provider: str, reason: str, pause_for: timedelta
    ) -> None:
        """Record that the platform's account at ``provider`` was refused while running ``claim``.

        The account is the platform's, so the pause is platform-wide: no companion job of any
        owner is claimed until it ends (ADR 0041 section 5). One row per provider: a later
        refusal extends the pause and never adds a second one.
        """
        if provider not in PAUSABLE_PROVIDERS or reason not in PAUSE_REASONS:
            raise ValueError("provider pause must use the reviewed provider and reason")
        pause_seconds = _seconds(pause_for)
        with self._connect() as conn, conn.transaction():
            conn.execute(
                """
                INSERT INTO public.provider_pauses (provider,reason,paused_until)
                VALUES (%s,%s,now()+(%s*interval '1 second'))
                ON CONFLICT (provider) DO UPDATE
                SET reason=EXCLUDED.reason,
                    paused_until=GREATEST(public.provider_pauses.paused_until,
                                          EXCLUDED.paused_until),
                    updated_at=now()
                """,
                (provider, reason, pause_seconds),
            )
            record_event(
                conn,
                owner_id=claim.owner_id,
                actor_kind="worker",
                action="provider.pause",
                target_kind="job",
                target_id=claim.job_id,
                result="failed",
                reason_code=reason,
            )

    # ---- the edition of the reader's file (ADR 0044 step 3) -------------------------------------

    def edition_of(self, claim: ClaimedJob, *, create: bool = False) -> Edition | None:
        """The live edition of the claimed reader's file: the notes account's marked book with the
        same ``file_hash`` and ``split_hash`` as the claimed book. None when there is none; with
        ``create``, it is made now, as one ``books`` row of the notes account holding the two
        fingerprints, the content language and book type (both read from the file, so equal for
        every copy), a neutral title (``edition`` and the first 12 hex of the file's fingerprint),
        no author, no source and no file. Two runs making it at once make one: the unique index
        on live marked rows lets one insert through, the other inserts nothing and reads the
        winner's row.

        Raises ``LookupError`` when the claimed book is not the reader's live book in that
        incarnation, and ``FileUnknown`` when it has no fingerprint."""
        if claim.book_id is None or claim.book_incarnation is None:
            raise ValueError("only a book's job has an edition")
        with self._connect() as conn:
            mine = conn.execute(
                """
                SELECT file_hash,split_hash,content_language,book_type FROM public.books
                WHERE owner_id=%s AND id=%s AND incarnation=%s AND deleted_at IS NULL
                """,
                (claim.owner_id, claim.book_id, claim.book_incarnation),
            ).fetchone()
            if mine is None:
                raise LookupError("unknown book")
            if mine["file_hash"] is None or mine["split_hash"] is None:
                raise FileUnknown("the book has no fingerprint")
            found = conn.execute(_EDITION, (mine["file_hash"], mine["split_hash"])).fetchone()
            if found is None and create:
                conn.execute(
                    """
                    INSERT INTO public.books
                      (owner_id,title,author,source_kind,source_id,file_hash,split_hash,
                       schema_version,content_language,book_type,edition_of)
                    SELECT notes.account_id,%s,NULL,NULL,NULL,%s,%s,1,%s,%s,notes.account_id
                    FROM public.notes_account AS notes
                    ON CONFLICT (owner_id,file_hash,split_hash)
                      WHERE edition_of IS NOT NULL AND deleted_at IS NULL
                    DO NOTHING
                    """,
                    (f"edition {mine['file_hash'][:12]}", mine["file_hash"], mine["split_hash"],
                     mine["content_language"], mine["book_type"]),
                )
                conn.commit()
                # Read committed: the winner's row, if another run made it meanwhile.
                found = conn.execute(_EDITION, (mine["file_hash"], mine["split_hash"])).fetchone()
                if found is None:
                    raise WorkerConfigurationError("the notes account is missing")
        return None if found is None else _edition(found)

    def next_chapter(self, edition: Edition, *, through: int) -> int:
        """The edition's first chapter without published story memory among 1 to ``through``, or
        ``through + 1`` when every one of them has it. Reads nothing of a chapter past
        ``through`` (the reader's own target)."""
        if not isinstance(through, int) or isinstance(through, bool) or through < 0:
            raise ValueError("a chapter bound is a non-negative integer")
        with self._connect() as conn:
            built = {row["revealed_at"] for row in conn.execute(
                _EDITION_CHAPTERS,
                {"owner": edition.owner_id, "book": edition.book_id,
                 "incarnation": edition.incarnation, "first": 1, "last": through},
            ).fetchall()}
        ordinal = 1
        while ordinal in built:
            ordinal += 1
        return ordinal

    def chapter_published(self, edition: Edition, ordinal: int) -> bool:
        """Whether chapter ``ordinal`` of the edition has published story memory (a live chapter
        with a live receipt). Reads that one chapter and nothing else."""
        with self._connect() as conn:
            return conn.execute(
                _EDITION_CHAPTERS,
                {"owner": edition.owner_id, "book": edition.book_id,
                 "incarnation": edition.incarnation, "first": ordinal, "last": ordinal},
            ).fetchone() is not None

    def read_edition(self, edition: Edition, *, before: int):
        """What a working copy for chapter ``before`` is built from (``story_memory.COPY_SQL``):
        the edition's rows stamped before that chapter, and nothing of it or of any later one (an
        end at a later chapter is read as no end). The bound is in the statement."""
        from app.hosted.companion.story_memory import COPY_SQL

        if not isinstance(before, int) or isinstance(before, bool) or before < 1:
            raise ValueError("a chapter ordinal is a positive integer")
        with self._connect() as conn:
            return conn.execute(
                COPY_SQL,
                {"owner": edition.owner_id, "book": edition.book_id,
                 "incarnation": edition.incarnation, "before": before},
            ).fetchone()

    def begin_story_memory_chapter(self, claim: ClaimedJob, edition: Edition,
                                   ordinal: int) -> int:
        """Take the build slot of chapter ``ordinal`` of ``edition`` for this running
        ``story_memory`` job: name the edition and the chapter on the job (its
        ``payload_metadata``, ``{"chapter": n, "edition": "<id>"}``), which the unique index of
        migration 0033 lets one leased or running job hold at a time, across every reader.
        Raises ``ChapterTaken`` when another job holds it (nothing is changed). Returns how many
        runs of any reader failed on that chapter of that edition for a reason the chapter causes
        (``CHAPTER_FAILURES``). Fenced by the job's lease, like every post-claim mutation."""
        if claim.kind != "story_memory" or claim.book_id is None:
            raise ValueError("only a story-memory job names a chapter")
        if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
            raise ValueError("a chapter ordinal is a positive integer")
        with self._connect() as conn, conn.transaction():
            lease = self._locked_lease(conn, claim)
            if lease["state"] != "running":
                raise LostLeaseError("job is not running")
            try:
                with conn.transaction():
                    conn.execute(
                        """
                        UPDATE public.jobs
                        SET payload_metadata=payload_metadata
                              ||jsonb_build_object('chapter',%s::integer,'edition',%s::text),
                            updated_at=now()
                        WHERE owner_id=%s AND id=%s
                        """,
                        (ordinal, str(edition.book_id), claim.owner_id, claim.job_id),
                    )
            except psycopg.errors.UniqueViolation:
                raise ChapterTaken("another run holds this chapter") from None
            return conn.execute(
                """
                SELECT count(*) AS failed FROM public.jobs
                WHERE kind='story_memory' AND state='failed'
                  AND sanitized_error->>'code'=ANY(%s)
                  AND payload_metadata->>'edition'=%s
                  AND payload_metadata->'chapter'=to_jsonb(%s::integer)
                """,
                (sorted(CHAPTER_FAILURES), str(edition.book_id), ordinal),
            ).fetchone()["failed"]

    def chapter_spend(self, edition: Edition, ordinal: int) -> Decimal:
        """What chapter ``ordinal`` of the edition has cost so far, by every run of every reader,
        whatever became of the job that made the calls: the calls in the ledger, and the calls
        still held (a run that died left them). A call that failed at the provider is left out
        (``-failed-reserved``: its reservation is booked, but an account out of credit or an
        outage bills nothing, and neither is the chapter's doing). Read from the money itself,
        so no way a run can end hides it."""
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT COALESCE((SELECT sum(usd) FROM public.cost_ledger
                                 WHERE owner_id=%(o)s AND book_id=%(b)s AND chapter_ordinal=%(c)s
                                   AND COALESCE(purpose,'') NOT LIKE '%%-failed-reserved'),0)
                     + COALESCE((SELECT sum(reserved_usd) FROM public.cost_reservations
                                 WHERE owner_id=%(o)s AND book_id=%(b)s AND chapter_ordinal=%(c)s
                                   AND state='reserved'),0) AS usd
                """,
                {"o": edition.owner_id, "b": edition.book_id, "c": ordinal},
            ).fetchone()["usd"]

    def first_builds(self, owner_id: uuid.UUID) -> dict[str, int]:
        """How many chapters this owner's own ``story_memory`` runs were the first to build (their
        jobs that published, ``commit_chapter_memory``): ``day`` and ``month`` since the start of
        the UTC day and month, and ``files``, how many of this month's were a chapter 1, the
        first chapter of a new edition. Read from the owner's jobs only, so erasing the reader
        erases the count, and a chapter another reader built never counts (ADR 0044 section 5).
        A job's time is when it ended; one that has not ended yet is not counted."""
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT count(*) FILTER (WHERE completed_at>=(date_trunc('day',
                         now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')) AS day,
                       count(*) AS month,
                       count(*) FILTER (WHERE payload_metadata->'chapter'='1'::jsonb) AS files
                FROM public.jobs
                WHERE owner_id=%s AND kind='story_memory'
                  AND payload_metadata @> '{"published":true}'::jsonb
                  AND completed_at>=(date_trunc('month', now() AT TIME ZONE 'UTC')
                                     AT TIME ZONE 'UTC')
                """,
                (owner_id,),
            ).fetchone()

    def held_back(self, owner_id: uuid.UUID) -> bool:
        """``background_held`` for this owner, on a connection of its own: what a story-memory
        run asks again just before it would be the first to build a chapter (ADR 0045 section 5,
        the warm-up's chapters). Reads nothing of any edition."""
        with self._connect() as conn:
            return background_held(conn, owner_id)

    def unremembered_before(self, edition: Edition, ordinal: int) -> int:
        """How many chapters in a row, ending just before ``ordinal``, the edition keeps as
        unremembered (``chapters.kind``), counted up to ``UNREMEMBERED_IN_A_ROW``. Reads only the
        chapters just before ``ordinal``."""
        if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
            raise ValueError("a chapter ordinal is a positive integer")
        with self._connect() as conn:
            kinds = {
                row["revealed_at"]: row["kind"]
                for row in conn.execute(
                    _EDITION_CHAPTERS,
                    {"owner": edition.owner_id, "book": edition.book_id,
                     "incarnation": edition.incarnation,
                     "first": ordinal - UNREMEMBERED_IN_A_ROW, "last": ordinal - 1},
                ).fetchall()
            }
        streak = 0
        while kinds.get(ordinal - 1 - streak) == "unremembered":
            streak += 1
        return streak

    def succeed(self, claim: ClaimedJob) -> bool:
        with self._connect() as conn, conn.transaction():
            row = self._locked_lease(conn, claim)
            if row["cancellation_requested_at"] is not None:
                self._cancel_locked(conn, claim)
                return False
            if row["state"] != "running":
                raise LostLeaseError("job is not running")
            conn.execute(
                """
                UPDATE public.job_attempts
                SET finished_at=now(),outcome='succeeded'
                WHERE owner_id=%s AND job_id=%s AND attempt_no=%s
                """,
                (claim.owner_id, claim.job_id, claim.attempt_no),
            )
            conn.execute(
                """
                UPDATE public.jobs
                SET state='succeeded',completed_at=now(),updated_at=now(),sanitized_error=NULL
                WHERE owner_id=%s AND id=%s
                """,
                (claim.owner_id, claim.job_id),
            )
            record_event(
                conn,
                owner_id=claim.owner_id,
                actor_kind="worker",
                action="job.succeed",
                target_kind="job",
                target_id=claim.job_id,
                result="succeeded",
            )
        return True

    def fail(
        self,
        claim: ClaimedJob,
        *,
        failure: SanitizedFailure,
        retry_after: timedelta,
    ) -> None:
        if not isinstance(failure, SanitizedFailure):
            raise TypeError("worker failures must use SanitizedFailure")
        retry_seconds = _seconds(retry_after, allow_zero=True)
        with self._connect() as conn, conn.transaction():
            row = self._locked_lease(conn, claim)
            conn.execute(
                """
                UPDATE public.job_attempts
                SET finished_at=now(),outcome='failed',sanitized_error=%s::jsonb
                WHERE owner_id=%s AND job_id=%s AND attempt_no=%s
                """,
                (
                    psycopg.types.json.Jsonb(failure.as_json()),
                    claim.owner_id,
                    claim.job_id,
                    claim.attempt_no,
                ),
            )
            if row["cancellation_requested_at"] is not None:
                conn.execute(
                    """
                    UPDATE public.jobs SET state='cancelled',completed_at=now(),updated_at=now()
                    WHERE owner_id=%s AND id=%s
                    """,
                    (claim.owner_id, claim.job_id),
                )
            elif failure.retryable and row["attempt_count"] < row["max_attempts"]:
                if row["kind"] == "story_memory":
                    self._fold_memory_request(conn, claim.owner_id, claim.job_id, claim.book_id, failure)
                    retry_seconds *= 2 ** min(row["attempt_count"] - 1, 4)
                self._requeue(
                    conn,
                    owner_id=claim.owner_id,
                    job_id=claim.job_id,
                    kind=row["kind"],
                    retry_seconds=retry_seconds,
                    failure=failure,
                )
            else:
                if row["kind"] == "story_memory" and failure.retryable:
                    self._fold_memory_request(conn, claim.owner_id, claim.job_id, claim.book_id, failure)
                conn.execute(
                    """
                    UPDATE public.jobs
                    SET state='failed',completed_at=now(),updated_at=now(),sanitized_error=%s::jsonb
                    WHERE owner_id=%s AND id=%s
                    """,
                    (
                        psycopg.types.json.Jsonb(failure.as_json()),
                        claim.owner_id,
                        claim.job_id,
                    ),
                )
            record_event(
                conn,
                owner_id=claim.owner_id,
                actor_kind="worker",
                action="job.fail",
                target_kind="job",
                target_id=claim.job_id,
                result="failed",
                reason_code=failure.code,
            )

    def commit_chapter_memory(
        self,
        claim: ClaimedJob,
        *,
        edition: Edition,
        copied: str,
        chapter: dict,
        receipt: dict,
        rows: dict,
    ) -> uuid.UUID:
        """Publish what one chapter added to an edition's story memory, in one transaction fenced
        by the job's lease (ADR 0042 section 1), the completion receipt last. Returns the
        chapter's id.

        The edition must be the live edition of the claimed reader's live book: the same two
        fingerprints, checked here, in this transaction; anything else raises
        ``JobIdempotencyError`` and writes nothing. The chapter's key is the reader's
        (``<their book id>:<file part>``) and is published as the edition's
        (``<edition id>:<file part>``), the key the door rewrites back for each reader; nothing
        else published may name the reader's account, book or incarnation (refused whole).

        ``copied`` is the digest of the memory the chapter was extracted against
        (``story_memory.copy_digest`` of ``read_edition(edition, before=ordinal)``); if the
        edition now reads differently below the chapter nothing is written and
        ``StoryMemoryMoved`` is raised. A chapter already published raises
        ``ChapterAlreadyPublished`` and writes nothing. Every row must be stamped with the
        chapter's own ordinal: anything else is refused. Raw text, passages and vectors are never
        written here. The words of each name the chapter adds are written beside it
        (``name_words``, for the later-name check, ADR 0044 step 10). The edition's lock is held first, so two publishes into one edition never
        interleave.
        """
        from app.hosted.companion.later_names import name_words_row
        from app.hosted.companion.story_memory import COPY_SQL, copy_digest

        ordinal = chapter["ordinal"]
        stamped = [row["revealed_at"] for name in (
            "summaries", "entities", "aliases", "states", "edges", "events", "participants",
            "themes") for row in rows[name]]
        stamped += [row["invalid_at"] for row in rows["closed_states"]]
        if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1 or any(
                value != ordinal for value in stamped):
            raise ValueError("every published row must carry the chapter's own ordinal")
        mine = f"{claim.book_id}:"
        if not isinstance(chapter.get("key"), str) or not chapter["key"].startswith(mine):
            raise JobIdempotencyError("chapter memory does not match the claimed book")
        chapter = {**chapter, "key": f"{edition.book_id}:{chapter['key'][len(mine):]}"}
        published_text = json.dumps([chapter, receipt, rows], default=str)
        reader = (claim.owner_id, claim.book_id, claim.book_incarnation)
        if any(str(name) in published_text for name in reader):
            raise JobIdempotencyError("chapter memory names the reader")
        scope = (edition.owner_id, edition.book_id, edition.incarnation)
        with self._connect() as conn, conn.transaction():
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s::text || ':' || %s::text, 48))",
                (edition.owner_id, edition.book_id),
            )
            lease = self._locked_lease(conn, claim)
            if lease["state"] != "running" or lease["cancellation_requested_at"] is not None:
                raise LostLeaseError("job is not eligible to publish")
            matches = conn.execute(
                """
                SELECT 1 FROM public.books AS mine
                JOIN public.books AS edition
                  ON edition.file_hash=mine.file_hash AND edition.split_hash=mine.split_hash
                JOIN public.notes_account AS notes ON notes.account_id=edition.owner_id
                WHERE mine.owner_id=%s AND mine.id=%s AND mine.incarnation=%s
                  AND mine.deleted_at IS NULL
                  AND edition.owner_id=%s AND edition.id=%s AND edition.incarnation=%s
                  AND edition.edition_of IS NOT NULL AND edition.deleted_at IS NULL
                """,
                (claim.owner_id, claim.book_id, claim.book_incarnation, *scope),
            ).fetchone()
            if matches is None:
                raise JobIdempotencyError("chapter memory does not match the claimed book")
            published = conn.execute(
                """
                SELECT 1 FROM public.chapters AS chapter
                JOIN public.ingested_chapters AS receipt
                  ON (receipt.owner_id,receipt.book_id,receipt.book_incarnation,receipt.chapter_id)
                   =(chapter.owner_id,chapter.book_id,chapter.book_incarnation,chapter.id)
                WHERE chapter.owner_id=%s AND chapter.book_id=%s AND chapter.book_incarnation=%s
                  AND (chapter.chapter_key=%s OR chapter.revealed_at=%s)
                  AND chapter.retracted_at IS NULL
                """,
                (*scope, chapter["key"], ordinal),
            ).fetchone()
            if published is not None:
                raise ChapterAlreadyPublished("this chapter's story memory is already published")
            now = conn.execute(
                COPY_SQL, {"owner": edition.owner_id, "book": edition.book_id,
                           "incarnation": edition.incarnation, "before": ordinal}
            ).fetchone()
            if copy_digest(now) != copied:
                raise StoryMemoryMoved("the story memory changed after it was copied")

            # Rows first revealed at one chapter are read back in the order they were recorded:
            # give each its own moment, in the order the chapter wrote them.
            order = iter(range(1, 1_000_000_000))

            def insert(table: str, values: dict) -> None:
                columns = ["owner_id", "book_id", "book_incarnation", *values, "recorded_at"]
                conn.execute(
                    sql.SQL(
                        "INSERT INTO public.{} ({}) VALUES ({}, now()+(%s*interval '1 microsecond'))"
                    ).format(
                        sql.Identifier(table),
                        sql.SQL(",").join(sql.Identifier(name) for name in columns),
                        sql.SQL(",").join(sql.Placeholder() for _ in range(len(columns) - 1)),
                    ),
                    (*scope, *values.values(), next(order)),
                )

            chapter_id = uuid.uuid4()
            insert("chapters", {
                "id": chapter_id, "chapter_key": chapter["key"], "revealed_at": ordinal,
                "href": chapter["href"], "fragment": chapter["fragment"],
                "title": chapter["title"], "part_label": chapter["part_label"],
                "kind": chapter["kind"], "content_hash": chapter["content_hash"],
                "extractor_version": chapter["extractor_version"]})
            source = {"source_chapter_id": chapter_id}
            for row in rows["summaries"]:
                insert("chapter_summaries", {**source, **row})
            # Each name's words for the later-name check (ADR 0044 step 10, migration 0035), made
            # here by the functions the check uses, from the very text published beside them.
            named = []
            for row in rows["entities"]:
                insert("entities", {**source, **row})
                named.append(("entity", row["id"], row["canonical_name"]))
            for row in rows["aliases"]:
                alias_id = uuid.uuid4()
                insert("aliases", {**source, "id": alias_id, **row})
                named.append(("alias", alias_id, row["surface_form"]))
            for row in rows["states"]:
                insert("entity_state", {**source, **row, "status": Jsonb(row["status"])})
            for row in rows["closed_states"]:
                closed = conn.execute(
                    """
                    UPDATE public.entity_state SET invalid_at=%s
                    WHERE owner_id=%s AND book_id=%s AND book_incarnation=%s AND id=%s
                      AND invalid_at IS NULL AND revealed_at<%s
                    """,
                    (ordinal, *scope, row["id"], ordinal),
                )
                if closed.rowcount != 1:
                    raise StoryMemoryMoved("a state the chapter replaces is no longer open")
            for row in rows["edges"]:
                insert("edges", {**source, **row})
            for row in rows["events"]:
                insert("events", {**source, **row})
            for row in rows["participants"]:
                insert("event_participants", {**source, **row})
            for row in rows["themes"]:
                theme_id = uuid.uuid4()
                insert("themes", {**source, "id": theme_id, **row})
                named.append(("theme", theme_id, row["name"]))
            for kind, source_id, text in named:
                insert("name_words", {**source, **name_words_row(kind, source_id, text)})
            # The receipt is last; every row above refers to it through a deferred foreign key.
            conn.execute(
                """
                INSERT INTO public.ingested_chapters
                  (owner_id,book_id,book_incarnation,chapter_id,content_hash,extractor_model,
                   input_tokens,output_tokens,usd,completed_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
                """,
                (*scope, chapter_id, chapter["content_hash"], receipt["extractor_model"],
                 receipt["input_tokens"], receipt["output_tokens"],
                 None if receipt["usd"] is None else Decimal(str(receipt["usd"]))),
            )
            # This reader's run is the first to build the chapter: its job says so, in the same
            # transaction, for the chapter guards (``first_builds``, ADR 0044 section 5).
            conn.execute(
                """
                UPDATE public.jobs
                SET payload_metadata=payload_metadata||'{"published":true}'::jsonb,updated_at=now()
                WHERE owner_id=%s AND id=%s
                """,
                (claim.owner_id, claim.job_id),
            )
            record_event(
                conn,
                owner_id=claim.owner_id,
                actor_kind="worker",
                action="memory.publish",
                target_kind="chapter",
                target_id=chapter_id,
                result="succeeded",
            )
        return chapter_id
