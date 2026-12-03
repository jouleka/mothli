"""New ways of signing in: probation, and confirming them (ADR 0052).

Two things are kept apart here.

**Unconfirmed.** Every way of signing in that joined an account after it was made (``linked_via``
other than ``created``: added by the reader, ADR 0051, or linked automatically by a later step)
is unconfirmed until "Yes, this was me" is said for it from a session of an older, confirmed way
that did not make the change (``confirmed_at``). While a way is unconfirmed:

- its notice asks "Yes, this was me" / "No, remove it" and cannot merely be acknowledged;
- no older way may be removed (``409 confirm_newer_first``). A session taken within the ten
  minutes after a step-up could otherwise add its own way and then remove the owner's, and keep
  the account to itself; it can do neither now, since it cannot confirm what it added.

**Probation.** Only a way joined automatically (``linked_via`` ``auto`` or ``confirmed_code``)
puts its sessions on probation; a way the reader added was proved twice by a recent session of
the account and the reader's own confirmation from it. Probation counts from the moment the
reader accepted the link (``accepted_at``, set by the later linking step at "Yes, that's mine"),
never from when it was made, and lasts while either holds:

- it was accepted less than ``AUTO_LINK_PROBATION_DAYS`` (7) ago; or
- a **settled** session of the account has been used since it was accepted: then until the owner
  answers, however long that takes. Only if the older ways have gone quiet does the time-out end
  it.

A settled session is one whose way is not on probation (one made before sessions recorded their
way counts as the account's Google one). A link not yet accepted is pending, which the later
linking step handles itself; until it does, its sessions are held on probation with no end.

On probation a session may read, chat, add marks and keep its place; every other write is refused
with ``403 {"detail": {"code": "new_sign_in_method", "until": <ISO time> | null}}``
(``tenant/api.py``: refusal is the default; the open routes use ``_probation_open_writer_owner``).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import method_of

NEW_SIGN_IN_METHOD = "new_sign_in_method"
# How long after joining "This isn't my account" stays open to the new way's own session.
NOT_MINE_SECONDS = 15 * 60


def automatic(alias: str) -> str:
    """SQL: the ``external_identities`` row ``alias`` joined automatically and is unconfirmed:
    its sessions may be on probation."""
    return f"{alias}.linked_via IN ('auto', 'confirmed_code') AND {alias}.confirmed_at IS NULL"


def unconfirmed(alias: str) -> str:
    """SQL: the ``external_identities`` row ``alias`` joined after its account was made and
    nobody has said "Yes, this was me" for it."""
    return f"{alias}.linked_via <> 'created' AND {alias}.confirmed_at IS NULL"


_PROBATION_SQL = f"""
SELECT e.accepted_at, e.subject,
       EXISTS (
         SELECT 1 FROM public.sessions AS o
         LEFT JOIN public.external_identities AS oi
           ON oi.owner_id = o.owner_id AND oi.id = o.identity_id
         WHERE o.owner_id = e.owner_id AND e.accepted_at IS NOT NULL
           AND o.last_seen_at > e.accepted_at
           AND (o.identity_id IS NULL OR (oi.id IS NOT NULL AND NOT ({automatic("oi")})))
       )
FROM public.external_identities AS e
WHERE e.owner_id = %s AND e.id = %s AND {automatic("e")}
"""


def probation_from(accepted_at: datetime | None, settled_since: bool, *, now: datetime,
                   days: int) -> tuple[bool, datetime | None]:
    """Whether an automatically joined way's sessions are on probation, and until when (None:
    until answered, or, not yet accepted, until the linking step settles it)."""
    if accepted_at is None or settled_since:
        return True, None
    until = accepted_at + timedelta(days=days)
    return (True, until) if now < until else (False, None)


async def probation_of(conn: psycopg.AsyncConnection, *, owner_id: uuid.UUID,
                       identity_id: uuid.UUID | None, now: datetime,
                       days: int) -> tuple[bool, datetime | None, str | None]:
    """The probation of the sessions made through ``identity_id``: on probation, until when,
    and the method (``apple``, ``email``…). Never for a session that records no way."""
    if identity_id is None:
        return False, None, None
    row = await (await conn.execute(_PROBATION_SQL, (owner_id, identity_id))).fetchone()
    if row is None:
        return False, None, None
    on, until = probation_from(row[0], row[2], now=now, days=days)
    return on, until, (method_of(row[1]) if on else None)


class ProbationRepository:
    """Answering a new way of signing in, mixed into the sign-in repository: "Yes, this was me"
    from a session of an older, confirmed way, and "This isn't my account" from the new way's
    own session."""

    __slots__ = ()

    async def _connect(self) -> psycopg.AsyncConnection:  # pragma: no cover - provided by the host
        raise NotImplementedError

    async def confirm_identity(self, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                               session_id: uuid.UUID, by_identity: uuid.UUID | None,
                               now: datetime) -> str:
        """"Yes, this was me" for an unconfirmed way, said from session ``session_id`` of way
        ``by_identity`` (None: a session from before sessions recorded their way, the account's
        Google one). Only from an older way that is itself confirmed (or the account's first),
        and never from the session that made the change: whoever added a way cannot vouch for
        it. ``confirmed``; ``not_new`` (nothing to confirm); ``own_identity``; ``not_older``
        (the confirming way is newer, or unconfirmed itself); ``own_change``; ``unknown``."""
        from app.hosted.auth.ways import lock_owner

        if by_identity == identity_id:
            return "own_identity"
        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return "unknown"
            target = await (await conn.execute(
                f"SELECT e.linked_at, {unconfirmed('e')} FROM public.external_identities AS e"
                " WHERE e.owner_id = %s AND e.id = %s", (owner_id, identity_id))).fetchone()
            if target is None:
                return "unknown"
            if not target[1]:
                return "not_new"
            if by_identity is None:
                voucher = await (await conn.execute(
                    "SELECT linked_at, false FROM public.external_identities"
                    " WHERE owner_id = %s AND linked_via = 'created'"
                    " ORDER BY linked_at, id LIMIT 1", (owner_id,))).fetchone()
            else:
                voucher = await (await conn.execute(
                    f"SELECT e.linked_at, {unconfirmed('e')} FROM public.external_identities"
                    " AS e WHERE e.owner_id = %s AND e.id = %s",
                    (owner_id, by_identity))).fetchone()
            if voucher is None or voucher[1] or voucher[0] >= target[0]:
                return "not_older"
            made_here = await (await conn.execute(
                "SELECT 1 FROM public.identity_notices WHERE owner_id = %s AND identity_id = %s"
                " AND kind = 'identity_added' AND made_by_session = %s",
                (owner_id, identity_id, session_id))).fetchone()
            if made_here is not None:
                return "own_change"
            await conn.execute(
                "UPDATE public.external_identities SET confirmed_at = %s"
                " WHERE owner_id = %s AND id = %s", (now, owner_id, identity_id))
            await conn.execute(
                "UPDATE public.identity_notices SET acknowledged_at = %s WHERE owner_id = %s"
                " AND identity_id = %s AND acknowledged_at IS NULL", (now, owner_id, identity_id))
            await record_event_async(
                conn, owner_id=owner_id, actor_kind="owner", action="identity.confirm",
                target_kind="identity", target_id=identity_id, result="succeeded")
        return "confirmed"

    async def not_mine(self, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                       session_id: uuid.UUID, client_kind: str, now: datetime) -> str:
        """"This isn't my account", from the way's own session within 15 minutes of its joining,
        for a way joined automatically: the way leaves the account and its sessions end (this
        one included; a way that has left must not keep a session); the owner is told on every
        device. ``removed``, ``not_new``, ``too_late``, ``last_identity`` or ``unknown``."""
        from app.hosted.auth.ways import _identity_count, _notice, lock_owner

        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return "unknown"
            row = await (await conn.execute(
                f"SELECT e.subject, e.linked_at, {automatic('e')}"
                " FROM public.external_identities AS e WHERE e.owner_id = %s AND e.id = %s",
                (owner_id, identity_id))).fetchone()
            if row is None:
                return "unknown"
            subject, linked_at, new = row
            if not new:
                return "not_new"
            if now - linked_at > timedelta(seconds=NOT_MINE_SECONDS):
                return "too_late"
            if await _identity_count(conn, owner_id) <= 1:
                return "last_identity"
            await conn.execute("DELETE FROM public.external_identities"
                               " WHERE owner_id = %s AND id = %s", (owner_id, identity_id))
            await conn.execute(
                "UPDATE public.sessions SET revoked_at = %s"
                " WHERE owner_id = %s AND identity_id = %s AND revoked_at IS NULL",
                (now, owner_id, identity_id))
            await conn.execute(
                "UPDATE public.identity_notices SET acknowledged_at = %s WHERE owner_id = %s"
                " AND identity_id = %s AND acknowledged_at IS NULL", (now, owner_id, identity_id))
            await record_event_async(
                conn, owner_id=owner_id, actor_kind="owner", action="identity.unlink",
                target_kind="identity", target_id=identity_id, result="succeeded",
                reason_code="not_mine")
            await _notice(conn, owner_id=owner_id, kind="identity_removed",
                          provider=method_of(subject) or "other", client_kind=client_kind,
                          now=now, made_by_session=session_id, identity_id=identity_id)
        return "removed"
