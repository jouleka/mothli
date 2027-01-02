"""New ways of signing in: probation, and confirming them (ADR 0052).

Two things are kept apart here.

**Unconfirmed.** Every way of signing in that joined an account after it was made (``linked_via``
other than ``created``: added by the reader, ADR 0051, or linked automatically by a later step)
is unconfirmed until "Yes, this was me" is said for it (``confirmed_at``): from a recent session
of an older, confirmed way that did not make the change. While a way is unconfirmed:

- its sessions are on probation (below);
- its notice asks "Yes, this was me" / "No, remove it" and cannot merely be acknowledged;
- no older way may be removed (``409 confirm_newer_first``).

A session taken within the ten minutes after a step-up could otherwise add its own way, use it
for everything, and remove the owner's; now the way it adds can only read until the owner says
yes from another session.

**Probation.** The sessions of an unconfirmed way are on probation:

- a way the reader added: until it is confirmed, with no time-out (the honest reader confirms it
  from another session of their older way, or after signing in with it again);
- a way linked automatically (``auto``, ``confirmed_code``): counted from the moment the reader
  accepted the link (``accepted_at``, set by the later linking step at "Yes, that's mine"), never
  from when it was made, while it was accepted less than ``AUTO_LINK_PROBATION_DAYS`` (7) ago,
  or a **settled** session of the account has been used since (then until the owner answers,
  however long that takes). A link not yet accepted is held with no end until the linking step
  settles it.

A settled session is one whose way is confirmed (or the account's first; one made before
sessions recorded their way counts as its Google one).

On probation a session may read, chat, add marks and keep its place; every other write is refused
with ``403 {"detail": {"code": "new_sign_in_method", "until": <ISO time> | null}}``
(``tenant/api.py``: refusal is the default; the open routes use ``_probation_open_writer_owner``).
"""

from __future__ import annotations

import uuid
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import connection_of, method_of

NEW_SIGN_IN_METHOD = "new_sign_in_method"


def automatic(alias: str) -> str:
    """SQL: the ``external_identities`` row ``alias`` joined automatically and is unconfirmed:
    its sessions may be on probation."""
    return f"{alias}.linked_via IN ('auto', 'confirmed_code') AND {alias}.confirmed_at IS NULL"


def unconfirmed(alias: str) -> str:
    """SQL: the ``external_identities`` row ``alias`` joined after its account was made and
    nobody has said "Yes, this was me" for it."""
    return f"{alias}.linked_via <> 'created' AND {alias}.confirmed_at IS NULL"


def unconfirmed_for(repository, alias: str) -> str:
    """``unconfirmed(alias)`` for a repository of the ceremony; ADR 0057: without it
    (``link_ceremony`` false) nothing is unconfirmed, a way left so from before included, so no
    reader is left with a question no client asks."""
    return unconfirmed(alias) if getattr(repository, "link_ceremony", True) else "false"


_PROBATION_SQL = f"""
SELECT e.accepted_at, e.subject, {automatic("e")},
       EXISTS (
         SELECT 1 FROM public.sessions AS o
         LEFT JOIN public.external_identities AS oi
           ON oi.owner_id = o.owner_id AND oi.id = o.identity_id
         WHERE o.owner_id = e.owner_id AND e.accepted_at IS NOT NULL
           AND o.last_seen_at > e.accepted_at
           AND (o.identity_id IS NULL OR (oi.id IS NOT NULL AND NOT ({unconfirmed("oi")})))
       )
FROM public.external_identities AS e
WHERE e.owner_id = %s AND e.id = %s AND {unconfirmed("e")}
"""


def probation_from(accepted_at: datetime | None, settled_since: bool, *, now: datetime,
                   days: int, linked: bool = True) -> tuple[bool, datetime | None]:
    """Whether an unconfirmed way's sessions are on probation, and until when (None: until
    answered). A way the reader added (``linked`` false) has no time-out: it is held until "Yes,
    this was me" from an older, confirmed way. A way linked automatically counts from its
    acceptance (none yet: held until the linking step settles it)."""
    if not linked or accepted_at is None or settled_since:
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
    on, until = probation_from(row[0], row[3], now=now, days=days, linked=row[2])
    return on, until, (method_of(row[1]) if on else None)


class ProbationRepository:
    """Answering a new way of signing in, mixed into the sign-in repository: "Yes, this was me"
    from a session of an older, confirmed way, and "This isn't my account" from the new way's
    own session."""

    __slots__ = ()

    async def _connect(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection]:  # pragma: no cover
        raise NotImplementedError

    async def confirm_identity(self, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                               session_id: uuid.UUID, by_identity: uuid.UUID | None,
                               now: datetime, stopped: frozenset[str]) -> str:
        """"Yes, this was me" for an unconfirmed way, said from session ``session_id`` of way
        ``by_identity`` (None: a session from before sessions recorded their way, the account's
        Google one). Only from an older way that is itself confirmed (or the account's first),
        and never from the session that made the change: whoever added a way cannot vouch for
        it. ``confirmed``; ``not_new`` (nothing to confirm); ``own_identity``; ``not_older``
        (the confirming way is newer, or unconfirmed itself); ``own_change``; ``unknown``;
        ``stopped`` when the way to confirm is of a stopped connection (``stopped``, ADR 0053):
        a way joined while its method may have been compromised never becomes permanent while
        the stop is on ("No, remove it" stays open)."""
        from app.hosted.auth.ways import lock_owner

        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return "unknown"
            target = await (await conn.execute(
                f"SELECT e.linked_at, {unconfirmed('e')}, e.subject"
                " FROM public.external_identities AS e"
                " WHERE e.owner_id = %s AND e.id = %s", (owner_id, identity_id))).fetchone()
            if target is None:
                return "unknown"
            if not target[1]:
                return "not_new"
            if connection_of(target[2]) in stopped:
                return "stopped"
            if by_identity == identity_id:
                return "own_identity"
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
                       session_id: uuid.UUID, client_kind: str, now: datetime) -> dict | str:
        """"This isn't my account", from the session a link made, while it waits for "Welcome
        back" (ADR 0054): only the way that just linked leaves the account, and only its
        sessions end; the account's setting, its other ways and its other sessions are not
        touched. The owner is told. The removed identity's claims, for "Create a new account",
        or why not: ``not_pending``, ``last_identity`` or ``unknown``."""
        from app.hosted.auth.linking import pending_link
        from app.hosted.auth.ways import _identity_count, _notice, email_hint, lock_owner

        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return "unknown"
            session = await (await conn.execute(
                "SELECT device_id FROM public.sessions WHERE owner_id = %s AND id = %s"
                " AND identity_id = %s AND entry_pending AND revoked_at IS NULL",
                (owner_id, session_id, identity_id))).fetchone()
            row = await (await conn.execute(
                f"SELECT e.issuer, e.subject, e.email, e.email_verified"
                f" FROM public.external_identities AS e WHERE e.owner_id = %s AND e.id = %s"
                f" AND {pending_link('e')}", (owner_id, identity_id))).fetchone()
            if session is None or row is None:
                return "not_pending"
            if await _identity_count(conn, owner_id, now) <= 1:
                return "last_identity"
            issuer, subject, email, verified = row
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
                          now=now, made_by_session=session_id, identity_id=identity_id,
                          reason="not_mine", email_hint=email_hint(email), automatic=True)
        return {"issuer": issuer, "subject": subject, "email": email, "email_verified": verified,
                "device_id": session[0]}
