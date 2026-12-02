"""AI consent (ADR 0047, migration 0046): whether a reader has agreed that their reading and their
questions may be sent to the AI companies that write and check Mothli's words.

One answer per account, kept as an append-only history in ``ai_consents``; the latest answer is
the one that holds. Each answer names the version of the text and of the list of companies the
reader saw (``AI_CONSENT_VERSION``); a yes counts only for the version the server asks for now, or
a later one, so raising the version asks every reader again.

Two rules decide what an answer allows, and both live here so the routes, the session, the
background queues and the worker cannot disagree. A reader's answer is in one of four states:
none (never answered), a current yes, a stale yes (a yes to a version older than the one asked
for now: the text or the companies have changed since), or a no (``declined`` or ``withdrawn``).

- ``refuses_mothli``, for a request to Mothli (the chats, the last scene, and every other route
  behind the plan gate): a no and a stale yes are refused on every client; no answer at all is
  refused for an app's request (a bearer session), and for the browser's only once
  ``AI_CONSENT_REQUIRED_ON_WEB`` is on. Checked before the plan, so a reader without either is
  told about consent (403) before being asked to pay (402).
- ``stops_background``, for work no request is waiting on (chapter notes, recollections, story
  memory): a no and a stale yes stop it; no answer stops it only once
  ``AI_CONSENT_REQUIRED_ON_WEB`` is on. It never depends on which device turned the page, so
  whether notes exist is the same on every device (consistency review C7).

A stale yes is treated as a refusal everywhere, flag or not: the reader answered, for a list of
companies that is no longer the list, and nothing of theirs may go to a company they were never
asked about. Only a reader who has never answered anywhere is left as before while the web does
not ask: until ``AI_CONSENT_REQUIRED_ON_WEB`` is on, nothing changes for them.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException

from app.hosted.audit import record_event
from app.hosted.companion import OwnerBoundAdapter

AI_CONSENT_REQUIRED = "ai_consent_required"
GRANTED, DECLINED, WITHDRAWN = "granted", "declined", "withdrawn"
DECISIONS = (GRANTED, DECLINED, WITHDRAWN)
NO = frozenset({DECLINED, WITHDRAWN})
CLIENT_KINDS = frozenset({"web", "ios", "android"})
# The audit trail's action for each answer (content-free: the client kind is the only detail).
_ACTIONS = {GRANTED: "consent.grant", DECLINED: "consent.decline", WITHDRAWN: "consent.withdraw"}
# The companion background jobs that send a reader's book text or words to the AI companies
# (``app.hosted.jobs.COMPANION_KINDS``): a "no" asks every one of them that waits or runs to stop.
_BACKGROUND_KINDS = ("chapter_notes", "recollect", "story_memory")

# The checker's name is fixed: Jev is TypeSafe's service (``app/llm/jev.py``). The writer is the
# company this server's chat uses (``app.hosted.site.writer``).
CHECKER = "TypeSafe"
_WRITER_DOES = "Its AI model writes Mothli’s replies and notes."
_CHECKER_DOES = ("Checks every sentence Mothli writes against what you have read, before you "
                 "see it.")

_LATEST = """
SELECT decision, consent_version, decided_at, client_kind
FROM public.ai_consents
WHERE owner_id=%s
ORDER BY seq DESC
LIMIT 1
"""


@dataclass(frozen=True, slots=True)
class Answer:
    """The reader's latest answer, or ``NONE`` (never asked, or never answered)."""

    decision: str | None
    version: int | None
    decided_at: datetime | None
    client_kind: str | None


NONE = Answer(None, None, None, None)


def _answer(row) -> Answer:
    if row is None:
        return NONE
    return Answer(row["decision"], row["consent_version"], row["decided_at"], row["client_kind"])


def latest_answer(conn, owner_id: uuid.UUID) -> Answer:
    """The latest answer, read on the caller's connection (rows as dicts). The worker's
    connection bypasses row-level security, so the owner is always named."""
    return _answer(conn.execute(_LATEST, (owner_id,)).fetchone())


def is_current(answer: Answer, required_version: int) -> bool:
    """A yes to the version asked for now, or to a later one."""
    return (answer.decision == GRANTED and answer.version is not None
            and answer.version >= required_version)


def refuses_mothli(answer: Answer, *, required_version: int, bearer: bool,
                   required_on_web: bool) -> bool:
    """Whether a request to Mothli is refused for consent (the module's first rule)."""
    if is_current(answer, required_version):
        return False
    if answer.decision is not None:                 # a no, or a stale yes
        return True
    return bearer or required_on_web


def stops_background(answer: Answer, *, required_version: int, required_on_web: bool) -> bool:
    """Whether Mothli's background work for this reader stops for consent (the second rule)."""
    if is_current(answer, required_version):
        return False
    if answer.decision is not None:                 # a no, or a stale yes
        return True
    return required_on_web


def refusal(required_version: int) -> HTTPException:
    """What a Mothli route answers a reader it refuses for consent: the version to ask about."""
    return HTTPException(403, {"code": AI_CONSENT_REQUIRED, "version": required_version})


def session_view(answer: Answer, required_version: int) -> dict:
    """``ai_consent`` in ``GET /api/auth/session``: what the app compares at launch."""
    return {"required_version": required_version,
            "granted_version": answer.version if answer.decision == GRANTED else None,
            "decision": answer.decision}


def current_view(answer: Answer) -> dict | None:
    """The latest answer as the consent routes give it, or None."""
    if answer.decision is None:
        return None
    return {"decision": answer.decision, "version": answer.version,
            "decided_at": answer.decided_at.astimezone(UTC).isoformat(),
            "client_kind": answer.client_kind}


def processors(settings) -> list[dict]:
    """Who receives the reader's reading and questions on this server, by name and what each
    does: the writer and the checker, or nobody where the chat is not open here. From the same
    settings the privacy page names the writer from, so the two cannot differ."""
    from app.hosted.site import writer

    name = writer(settings)
    if name is None:
        return []
    return [{"name": name, "role": "writer", "does": _WRITER_DOES},
            {"name": CHECKER, "role": "checker", "does": _CHECKER_DOES}]


def answer_of(dsn: str, owner_id) -> Answer:
    """The reader's latest answer, through the tenant role: what the gate, the session and the
    background queues read (one seam, as ``gate.standing`` is for the plan)."""
    return ConsentStore(dsn, owner_id).latest()


class ConsentStore(OwnerBoundAdapter):
    """One reader's answers, through the RLS-enforced tenant role. Every call is one short
    transaction, as for every companion adapter (ADR 0041 section 2)."""

    __slots__ = ()

    def latest(self) -> Answer:
        with self._transaction() as conn:
            return latest_answer(conn, self._owner.value)

    def record(self, *, decision: str, version: int, client_kind: str) -> tuple[Answer, bool]:
        """Add the reader's answer, unless it is the answer that already holds (an answer given
        twice is one row and one audit line). A "no" also asks every companion background job of
        theirs that waits or runs to stop, in the same transaction: a waiting one ends now, a
        running one stops at its next paid call (its lease is checked before each). Returns the
        answer that holds now and whether anything was written."""
        if decision not in DECISIONS or client_kind not in CLIENT_KINDS:
            raise ValueError("not a consent answer")
        with self._transaction() as conn:
            # One answer at a time per reader, so the latest seq is the latest answer given
            # (the order never depends on the clock: decided_at only says when).
            self._lock_book(conn, "ai-consent")
            held = latest_answer(conn, self._owner.value)
            if (held.decision, held.version) == (decision, version):
                return held, False
            conn.execute(
                "INSERT INTO public.ai_consents"
                " (owner_id, consent_version, decision, decided_at, client_kind)"
                " VALUES (%s, %s, %s, clock_timestamp(), %s)",
                (self._owner.value, version, decision, client_kind))
            record_event(conn, owner_id=self._owner.value, actor_kind="owner",
                         action=_ACTIONS[decision], target_kind="ai_consent", target_id=None,
                         result="succeeded", reason_code=client_kind)
            if decision in NO:
                conn.execute(
                    """
                    UPDATE public.jobs
                    SET cancellation_requested_at=COALESCE(cancellation_requested_at,now()),
                        state=CASE WHEN state='pending' THEN 'cancelled' ELSE state END,
                        completed_at=CASE WHEN state='pending' THEN now() ELSE completed_at END,
                        updated_at=now()
                    WHERE owner_id=%s AND kind=ANY(%s::text[])
                      AND state IN ('pending','leased','running')
                    """,
                    (self._owner.value, list(_BACKGROUND_KINDS)))
            return latest_answer(conn, self._owner.value), True


# ---- the worker's copy of the rule's settings --------------------------------------------------
# The web reads them from its settings on every request; the worker has no request, so its
# process sets them once at startup (``CompanionJobs.from_environment``), as it does its caps.


@dataclass(frozen=True, slots=True)
class ConsentPolicy:
    required_version: int = 1
    required_on_web: bool = False


_policy_guard = threading.Lock()
_policy = ConsentPolicy()


def set_consent_policy(*, required_version: int, required_on_web: bool) -> None:
    """This process's consent settings (startup only)."""
    global _policy
    if (not isinstance(required_version, int) or isinstance(required_version, bool)
            or required_version < 1 or not isinstance(required_on_web, bool)):
        raise ValueError("the consent version is a positive whole number")
    with _policy_guard:
        _policy = ConsentPolicy(required_version, required_on_web)


def consent_policy() -> ConsentPolicy:
    return _policy


def background_stopped_for(conn, owner_id: uuid.UUID) -> bool:
    """``stops_background`` for this reader by this process's settings, on the caller's
    connection: the worker's claim, before it starts any companion job."""
    policy = consent_policy()
    return stops_background(latest_answer(conn, owner_id),
                            required_version=policy.required_version,
                            required_on_web=policy.required_on_web)
