"""Ways to sign in, managed by the reader (ADR 0051).

The sign-in role's side of "Ways to sign in": list an account's identities, add one the reader
has just proved (held for their confirmation, then joined), remove one (never the last), list and
end sessions, sign out everywhere, the notices of each change kept until acknowledged, and the
account's setting for connecting new ways automatically. Mixed into ``PostgresAuthRepository``:
the sign-in role bypasses row-level security, so every statement here names the account.

One lock order wherever a way of signing in joins or leaves an account (ADR 0051):

1. the address lock of every usable address involved (``lock_address``), in ascending order;
2. the accounts' ``users`` rows, ``FOR UPDATE``, in ascending id order;
3. identities, sessions and pending rows.

Adding a way takes 1 and 2; removing one, changing the setting and signing out everywhere take 2.
A later step that links a new way by its address takes the same address lock first, so adding a
way and linking one for the same address can never put one identity in two accounts, and an
account's cap is checked under its row lock.
"""

from __future__ import annotations

import uuid
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import (
    connection_of,
    email_strength,
    is_private,
    method_of,
    normalize_email,
)
from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.probation import unconfirmed_for

PENDING_LINK_SECONDS = 15 * 60
# Ways of signing in one account may hold.
MAX_IDENTITIES = 5
# The notices a session shows at most (newest first); older ones wait their turn.
MAX_NOTICES = 20

# What preparing or confirming an addition came to.
LINK_PENDING = "pending"
LINK_ADDED = "added"
LINK_ALREADY = "already_linked"
LINK_IN_USE = "identity_in_use"
LINK_LIMIT = "identity_limit"
LINK_INACTIVE = "account_inactive"
LINK_EXPIRED = "link_expired"
LINK_METHOD_CLOSED = "method_closed"

AUTO_LINK_STATES = ("on", "off", "unasked")


def auto_link_view(settings, owner_id: uuid.UUID, state: str,
                   answered_at: datetime | None) -> dict:
    """The account's setting as the screens and later steps read it (ADR 0051):

    - ``state``: what the account holds (``on``, ``off``, ``unasked``);
    - ``effective``: what applies (``unasked`` follows AUTO_LINK_EXISTING: ``on`` there is on,
      ``ask`` and ``off`` are off), and always ``off`` where AUTO_LINK does not apply to the
      account; linking by address (a later step) acts on this alone;
    - ``offered``: whether the setting exists for this account (AUTO_LINK applies to it);
    - ``ask``: show the one-time question now (``ask``, unasked, not yet answered);
    - ``notice``: show the one-time notice now (``on``, unasked, not yet acknowledged).
    """
    offered = settings.auto_link_open_for(owner_id)
    if settings.link_ceremony != "on":
        # ADR 0057: no per-account setting and no question: linking applies to every account
        # it is open for, whatever the account holds.
        return {"state": state, "effective": "on" if offered else "off", "offered": offered,
                "ask": False, "notice": False}
    existing = settings.auto_link_existing
    effective = state if state in ("on", "off") else ("on" if existing == "on" else "off")
    unanswered = offered and state == "unasked" and answered_at is None
    return {
        "state": state,
        "effective": effective if offered else "off",
        "offered": offered,
        "ask": unanswered and existing == "ask",
        "notice": unanswered and existing == "on",
    }


async def lock_address(conn: psycopg.AsyncConnection, email: str | None) -> str | None:
    """Take the transaction's address lock for an address with a canonical form (lock 1); the
    form, or None when the address has none (then there is nothing to lock)."""
    normalized = normalize_email(email)
    if normalized is not None:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            ("mothli.address:" + normalized,),
        )
    return normalized


async def lock_owner(conn: psycopg.AsyncConnection, owner_id: uuid.UUID) -> str | None:
    """Lock the account's row (lock 2): its status, or None when there is no such account."""
    row = await (
        await conn.execute(
            "SELECT status FROM public.users WHERE id = %s FOR UPDATE", (owner_id,)
        )
    ).fetchone()
    return None if row is None else row[0]


def provider_of(subject: str) -> str:
    """The provider part of a subject (``apple``, ``google-oauth2``, ``email``)."""
    head, separator, _rest = subject.partition("|")
    return head if separator and head else "unknown"


def email_hint(email: str | None) -> str | None:
    """An address as the screens show it: the first character of the local part, three dots and
    the domain (``j•••@gmail.com``). Never the whole address."""
    if not email or "@" not in email:
        return None
    local, _at, domain = email.rpartition("@")
    if not local or not domain:
        return None
    return f"{local[:1]}•••@{domain}"


async def _notice(conn, *, owner_id: uuid.UUID, kind: str, provider: str | None,
                  client_kind: str | None, now: datetime, made_by_session: uuid.UUID | None,
                  identity_id: uuid.UUID | None = None, reason: str | None = None,
                  email_hint: str | None = None, automatic: bool = False) -> None:
    """A notice for every device: which session made the change, and which way of signing in
    it is about, if one. Neither that session nor one of that way may clear it. ADR 0054: why a
    way was removed (``removed``, ``not_mine``, ``not_accepted``) and the masked address it was
    used with, for "Someone signed in with Apple using j•••@gmail.com and didn't continue"."""
    await conn.execute(
        "INSERT INTO public.identity_notices"
        " (owner_id, kind, provider, client_kind, created_at, made_by_session, identity_id,"
        "  reason, email_hint, automatic)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (owner_id, kind, provider, client_kind, now, made_by_session, identity_id, reason,
         email_hint, automatic),
    )


async def _purge_expired(conn, now: datetime) -> None:
    """Held ways of signing in past their 15 minutes keep an address and a name: gone."""
    await conn.execute("DELETE FROM public.pending_identities WHERE expires_at <= %s", (now,))


async def _confirmed_before(conn, owner_id: uuid.UUID, session_id: uuid.UUID,
                            now: datetime) -> str:
    """A confirmation with nothing held: ``already_linked`` when this session's own confirmation
    succeeded in the last 15 minutes (a retry), else ``link_expired``."""
    row = await (await conn.execute(
        "SELECT 1 FROM public.identity_notices WHERE owner_id = %s AND made_by_session = %s"
        " AND kind = 'identity_added' AND created_at > %s",
        (owner_id, session_id, now - timedelta(seconds=PENDING_LINK_SECONDS)))).fetchone()
    return LINK_ALREADY if row is not None else LINK_EXPIRED


async def _identity_count(conn, owner_id: uuid.UUID, now: datetime) -> int:
    """The account's ways of signing in; a link nobody accepted within its 15 minutes counts
    as absent (ADR 0054), as it does everywhere until it is removed."""
    from app.hosted.auth.linking import count_ways

    return await count_ways(conn, owner_id, now)


def _identity(row) -> dict:
    return {
        "id": row[0],
        "provider": provider_of(row[1]),
        "email_hint": email_hint(row[2]),
        "linked_at": row[3],
        "last_login_at": row[4],
        "linked_via": row[5],
        "confirmed_at": row[6],
    }


_IDENTITY_COLUMNS = "id, subject, email, linked_at, last_login_at, linked_via, confirmed_at"


class IdentityRepository:
    """The reader's ways of signing in, sessions, notices and setting (see the module)."""

    __slots__ = ()

    async def _connect(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection]:  # pragma: no cover
        raise NotImplementedError

    # ---- ways of signing in --------------------------------------------------------------

    async def list_identities(self, *, owner_id: uuid.UUID, now: datetime) -> list[dict]:
        async with await self._connect() as conn:
            await _purge_expired(conn, now)
            rows = await (
                await conn.execute(
                    f"SELECT {_IDENTITY_COLUMNS} FROM public.external_identities"
                    " WHERE owner_id = %s ORDER BY linked_at, id",
                    (owner_id,),
                )
            ).fetchall()
        return [_identity(row) for row in rows]

    async def account_methods(self, *, owner_id: uuid.UUID,
                              methods: frozenset[str] = frozenset()) -> list[str]:
        """ADR 0053: the methods of the account's own ways of signing in that a step-up may use
        (deleting the account offers only these): only those of ``methods``, the ones a step-up
        accepts for this account now (open, closed to new readers, or preview for a preview
        account: never a stopped one, nor one no longer open at all, such as a former preview
        way), and never an unconfirmed one (its sessions are on probation, ADR 0052). In the
        screens' order, each once."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        async with await self._connect() as conn:
            rows = await (await conn.execute(
                f"SELECT e.subject FROM public.external_identities AS e WHERE e.owner_id = %s"
                f" AND NOT ({unconfirmed_for(self, 'e')})", (owner_id,))).fetchall()
        named = {method_of(row[0]) for row in rows} & methods
        return [method for method in METHOD_CONNECTIONS if method in named]

    async def prepare_link(
        self,
        *,
        owner_id: uuid.UUID,
        session_id: uuid.UUID,
        claims: IdentityClaims,
        digest: bytes,
        now: datetime,
    ) -> str:
        """Hold an identity the reader has just proved, for them to confirm from the same session
        within 15 minutes (a ``link`` pending row; it replaces this session's earlier one). Not
        when it already belongs to this account or another, or the account holds as many ways as
        it may, or the account is not active."""
        async with await self._connect() as conn:
            await lock_address(conn, claims.email)
            if await lock_owner(conn, owner_id) != "active":
                return LINK_INACTIVE
            row = await (
                await conn.execute(
                    "SELECT owner_id FROM public.external_identities"
                    " WHERE issuer = %s AND subject = %s",
                    (claims.issuer, claims.subject),
                )
            ).fetchone()
            if row is not None:
                return LINK_ALREADY if row[0] == owner_id else LINK_IN_USE
            if await _identity_count(conn, owner_id, now) >= MAX_IDENTITIES:
                return LINK_LIMIT
            await conn.execute(
                "DELETE FROM public.pending_identities WHERE expires_at <= %s"
                " OR (kind = 'link' AND target_session = %s)",
                (now, session_id),
            )
            await conn.execute(
                """
                INSERT INTO public.pending_identities
                  (digest, kind, issuer, subject, email, email_verified, display_name,
                   target_owner, target_session, created_at, expires_at)
                VALUES (%s, 'link', %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    digest, claims.issuer, claims.subject, claims.email, claims.email_verified,
                    claims.display_name, owner_id, session_id, now,
                    now + timedelta(seconds=PENDING_LINK_SECONDS),
                ),
            )
        return LINK_PENDING

    async def pending_link(
        self, *, owner_id: uuid.UUID, session_id: uuid.UUID, now: datetime
    ) -> dict | None:
        """What the confirmation shows for the identity this session is adding, or None: the
        account (its name, and the provider and address hint of its earliest way of signing in)
        and the new way (provider and address hint)."""
        async with await self._connect() as conn:
            await _purge_expired(conn, now)
            row = await (
                await conn.execute(
                    "SELECT subject, email, expires_at FROM public.pending_identities"
                    " WHERE kind = 'link' AND target_owner = %s AND target_session = %s"
                    " AND expires_at > %s",
                    (owner_id, session_id, now),
                )
            ).fetchone()
            if row is None:
                return None
            account = await (
                await conn.execute(
                    "SELECT u.display_name, e.subject, e.email FROM public.users AS u"
                    " LEFT JOIN public.external_identities AS e ON e.owner_id = u.id"
                    " WHERE u.id = %s ORDER BY e.linked_at, e.id LIMIT 1",
                    (owner_id,),
                )
            ).fetchone()
        name, first_subject, first_email = account or (None, None, None)
        return {
            "account": {
                "name": name,
                "provider": provider_of(first_subject) if first_subject else None,
                "email_hint": email_hint(first_email),
            },
            "new_identity": {"provider": provider_of(row[0]), "email_hint": email_hint(row[1])},
            "expires_at": row[2],
        }

    async def cancel_link(self, *, owner_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        async with await self._connect() as conn:
            cursor = await conn.execute(
                "DELETE FROM public.pending_identities WHERE kind = 'link'"
                " AND target_owner = %s AND target_session = %s",
                (owner_id, session_id),
            )
            return cursor.rowcount > 0

    async def confirm_link(
        self,
        *,
        owner_id: uuid.UUID,
        session_id: uuid.UUID,
        client_kind: str,
        methods: tuple[str, ...],
        now: datetime,
    ) -> tuple[str, dict | None]:
        """Join the identity this session proved and the reader has now confirmed: inserted with
        ``linked_via`` ``added``, an ``identity.link`` audit record and a notice for every device;
        the pending row is spent. Everything is checked again under the locks, so a change made
        meanwhile (the identity joined elsewhere, the cap reached, deletion asked, its way of
        signing in no longer among ``methods``, the ones open to this account) wins; the
        pending row is spent whatever the outcome."""
        async with await self._connect() as conn:
            pending = await (
                await conn.execute(
                    "SELECT email FROM public.pending_identities WHERE kind = 'link'"
                    " AND target_owner = %s AND target_session = %s AND expires_at > %s",
                    (owner_id, session_id, now),
                )
            ).fetchone()
            if pending is None:
                return await _confirmed_before(conn, owner_id, session_id, now), None
            normalized = await lock_address(conn, pending[0])
            status = await lock_owner(conn, owner_id)
            spent = await (
                await conn.execute(
                    "DELETE FROM public.pending_identities WHERE kind = 'link'"
                    " AND target_owner = %s AND target_session = %s AND expires_at > %s"
                    " RETURNING issuer, subject, email, email_verified",
                    (owner_id, session_id, now),
                )
            ).fetchone()
            if spent is None:
                return await _confirmed_before(conn, owner_id, session_id, now), None
            issuer, subject, email, verified = spent
            if normalize_email(email) != normalized:  # pragma: no cover - replaced meanwhile
                return LINK_EXPIRED, None
            if status != "active":
                return LINK_INACTIVE, None
            if method_of(subject) not in methods:
                return LINK_METHOD_CLOSED, None
            found = await (
                await conn.execute(
                    "SELECT owner_id FROM public.external_identities"
                    " WHERE issuer = %s AND subject = %s",
                    (issuer, subject),
                )
            ).fetchone()
            if found is not None:
                return (LINK_ALREADY if found[0] == owner_id else LINK_IN_USE), None
            if await _identity_count(conn, owner_id, now) >= MAX_IDENTITIES:
                return LINK_LIMIT, None
            strength = email_strength(
                subject, normalized, verified=verified, private=is_private(email, None)
            )
            # ADR 0057: without the ceremony a way the reader adds is settled at once (never
            # unconfirmed, so never on probation).
            confirmed_at = None if getattr(self, "link_ceremony", True) else now
            row = await (
                await conn.execute(
                    f"""
                    INSERT INTO public.external_identities
                      (owner_id, issuer, subject, email, email_verified, linked_at, linked_via,
                       email_normalized, email_strength, email_checked_at, confirmed_at)
                    VALUES (%s, %s, %s, %s, %s, %s, 'added', %s, %s, %s, %s)
                    ON CONFLICT (issuer, subject) DO NOTHING
                    RETURNING {_IDENTITY_COLUMNS}
                    """,
                    (owner_id, issuer, subject, email, verified, now, normalized, strength, now,
                     confirmed_at),
                )
            ).fetchone()
            if row is None:
                # A sign-in created this identity in the same moment (it takes no address lock).
                found = await (await conn.execute(
                    "SELECT owner_id FROM public.external_identities"
                    " WHERE issuer = %s AND subject = %s", (issuer, subject))).fetchone()
                return (LINK_ALREADY if found and found[0] == owner_id else LINK_IN_USE), None
            method = method_of(subject) or "other"
            await record_event_async(
                conn,
                owner_id=owner_id,
                actor_kind="owner",
                action="identity.link",
                target_kind="identity",
                target_id=row[0],
                result="succeeded",
                reason_code=f"added_{method}_{client_kind}",
            )
            await _notice(conn, owner_id=owner_id, kind="identity_added", provider=method,
                          client_kind=client_kind, now=now, made_by_session=session_id,
                          identity_id=row[0])
        return LINK_ADDED, _identity(row)

    async def remove_identity(
        self, *, owner_id: uuid.UUID, identity_id: uuid.UUID, session_id: uuid.UUID,
        client_kind: str, now: datetime, recent: bool, unconfirmed_only: bool = False,
    ) -> str:
        """Remove one way of signing in, never the account's last; every session it signed in
        ends, the caller's included when it is one (and, for the Google way, the sessions made
        before sessions recorded their way, all of which are Google ones). ``removed``,
        ``last_identity``, ``confirm_newer_first`` (a newer way is not confirmed yet, ADR 0052),
        ``reauth_required`` (a confirmed way, and the caller's sign-in is not ``recent``; an
        unconfirmed way needs none), ``confirmed`` (with ``unconfirmed_only``: where Ways to sign
        in is closed, only "No, remove it" for an unconfirmed way is answered) or ``unknown``."""
        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return "unknown"
            row = await (
                await conn.execute(
                    f"SELECT e.subject, e.linked_at, {unconfirmed_for(self, 'e')}"
                    " FROM public.external_identities AS e WHERE e.owner_id = %s AND e.id = %s",
                    (owner_id, identity_id),
                )
            ).fetchone()
            if row is None:
                return "unknown"
            if unconfirmed_only and not row[2]:
                return "confirmed"
            if await _identity_count(conn, owner_id, now) <= 1:
                return "last_identity"
            if not row[2] and not recent:
                return "reauth_required"
            # ADR 0052: no older way leaves while a newer one is unconfirmed, so a session that
            # added a way cannot then remove the owner's and keep the account to itself.
            # (A link nobody accepted within its 15 minutes counts as absent, ADR 0054.)
            from app.hosted.auth.linking import PENDING_ENTRY_SECONDS, pending_link

            newer = await (await conn.execute(
                "SELECT 1 FROM public.external_identities AS e"
                " WHERE e.owner_id = %s AND e.id <> %s AND e.linked_at > %s"
                f" AND {unconfirmed_for(self, 'e')}"
                f" AND NOT ({pending_link('e')} AND e.linked_at <= %s) LIMIT 1",
                (owner_id, identity_id, row[1],
                 now - timedelta(seconds=PENDING_ENTRY_SECONDS)))).fetchone()
            if newer is not None:
                return "confirm_newer_first"
            await conn.execute(
                "DELETE FROM public.external_identities WHERE owner_id = %s AND id = %s",
                (owner_id, identity_id),
            )
            await conn.execute(
                "UPDATE public.sessions SET revoked_at = %s, ended_reason = 'identity_removed'"
                " WHERE owner_id = %s AND revoked_at IS NULL"
                " AND (identity_id = %s OR (identity_id IS NULL AND %s))",
                (now, owner_id, identity_id, connection_of(row[0]) == "google-oauth2"),
            )
            method = method_of(row[0]) or "other"
            await record_event_async(
                conn,
                owner_id=owner_id,
                actor_kind="owner",
                action="identity.unlink",
                target_kind="identity",
                target_id=identity_id,
                result="succeeded",
                reason_code="removed",
            )
            # A notice that asked about this way is answered by its removal ("No, remove it").
            await conn.execute(
                "UPDATE public.identity_notices SET acknowledged_at = %s WHERE owner_id = %s"
                " AND identity_id = %s AND acknowledged_at IS NULL", (now, owner_id, identity_id))
            await _notice(conn, owner_id=owner_id, kind="identity_removed", provider=method,
                          client_kind=client_kind, now=now, made_by_session=session_id,
                          identity_id=identity_id, reason="removed")
        return "removed"

    # ---- sessions ------------------------------------------------------------------------

    async def list_sessions(self, *, owner_id: uuid.UUID, now: datetime) -> list[dict]:
        """The account's live sessions, most recently used first (no address, no network
        detail: what kind of client, and when)."""
        async with await self._connect() as conn:
            rows = await (
                await conn.execute(
                    "SELECT id, client_kind, created_at, last_seen_at FROM public.sessions"
                    " WHERE owner_id = %s AND revoked_at IS NULL AND expires_at > %s"
                    " ORDER BY last_seen_at DESC, id",
                    (owner_id, now),
                )
            ).fetchall()
        return [
            {"id": row[0], "kind": row[1], "created_at": row[2], "last_seen_at": row[3]}
            for row in rows
        ]

    async def end_session(
        self, *, owner_id: uuid.UUID, session_id: uuid.UUID, now: datetime
    ) -> bool:
        """End one of the account's sessions (any kind)."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "UPDATE public.sessions SET revoked_at = %s,"
                    " ended_reason = 'signed_out_remotely'"
                    " WHERE owner_id = %s AND id = %s AND revoked_at IS NULL RETURNING id",
                    (now, owner_id, session_id),
                )
            ).fetchone()
            if row is not None:
                await record_event_async(
                    conn,
                    owner_id=owner_id,
                    actor_kind="owner",
                    action="session.revoke",
                    target_kind="session",
                    target_id=session_id,
                    result="succeeded",
                )
        return row is not None

    async def sign_out_everywhere(
        self, *, owner_id: uuid.UUID, client_kind: str, now: datetime,
        session_id: uuid.UUID | None = None, connection: str | None = None,
    ) -> int:
        """End every session of the account, web and apps, the caller's included. Ways of
        signing in, pending additions excepted, stay; a notice says what happened on the next
        sign-in anywhere. How many sessions ended.

        With ``connection`` (``apple``, ``email``, ``google-oauth2``: for an operator closing a
        way, or a later step), only the sessions made through that connection's identities end;
        sessions that record no identity (made before identities were recorded on web sessions,
        all through Google) are ended only with ``google-oauth2``."""
        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return 0
            if connection is None:
                cursor = await conn.execute(
                    "UPDATE public.sessions SET revoked_at = %s,"
                    " ended_reason = 'signed_out_everywhere'"
                    " WHERE owner_id = %s AND revoked_at IS NULL",
                    (now, owner_id),
                )
            else:
                cursor = await conn.execute(
                    """
                    UPDATE public.sessions AS s SET revoked_at = %s
                    WHERE s.owner_id = %s AND s.revoked_at IS NULL AND (
                      EXISTS (SELECT 1 FROM public.external_identities AS i
                              WHERE i.owner_id = s.owner_id AND i.id = s.identity_id
                                AND split_part(i.subject, '|', 1) = %s)
                      OR (s.identity_id IS NULL AND %s = 'google-oauth2'))
                    """,
                    (now, owner_id, connection, connection),
                )
            ended = cursor.rowcount
            await conn.execute(
                "DELETE FROM public.pending_identities WHERE kind = 'link' AND target_owner = %s",
                (owner_id,),
            )
            await record_event_async(
                conn,
                owner_id=owner_id,
                actor_kind="owner",
                action="session.revoke_all",
                target_kind="account",
                target_id=None,
                result="succeeded",
            )
            await _notice(conn, owner_id=owner_id, kind="signed_out_everywhere", provider=None,
                          client_kind=client_kind, now=now, made_by_session=session_id)
        return ended

    # ---- notices -------------------------------------------------------------------------

    async def notices(self, *, owner_id: uuid.UUID, session_id: uuid.UUID | None = None,
                      identity_id: uuid.UUID | None = None) -> list[dict]:
        """The account's notices not yet acknowledged, newest first; for a session, not those
        it made nor those about the way it signed in with (it may not clear them). ``answer``:
        the notice is about a way of signing in not yet confirmed (ADR 0052), so it asks "Yes,
        this was me" or "No, remove it" rather than being acknowledged."""
        async with await self._connect() as conn:
            rows = await (
                await conn.execute(
                    "SELECT n.id, n.kind, n.provider, n.client_kind, n.automatic, n.created_at,"
                    " n.identity_id, n.kind = 'identity_added' AND e.id IS NOT NULL"
                    f" AND {unconfirmed_for(self, 'e')}, n.reason, n.email_hint"
                    " FROM public.identity_notices AS n"
                    " LEFT JOIN public.external_identities AS e"
                    "   ON e.owner_id = n.owner_id AND e.id = n.identity_id"
                    " WHERE n.owner_id = %s AND n.acknowledged_at IS NULL"
                    # ADR 0057: without the ceremony, never a notice whose words point to the
                    # setting readers no longer have (a link left from before, not accepted or
                    # disowned).
                    + ("" if getattr(self, "link_ceremony", True) else
                       " AND (n.reason IS NULL OR n.reason NOT IN ('not_accepted', 'not_mine'))")
                    + " AND n.made_by_session IS DISTINCT FROM %s::uuid"
                    " AND (n.identity_id IS NULL OR n.identity_id IS DISTINCT FROM %s::uuid)"
                    " ORDER BY n.created_at DESC, n.id LIMIT %s",
                    (owner_id, session_id, identity_id, MAX_NOTICES),
                )
            ).fetchall()
        return [
            {"id": row[0], "kind": row[1], "provider": row[2], "client_kind": row[3],
             "automatic": row[4], "created_at": row[5], "identity_id": row[6],
             "answer": bool(row[7]), "reason": row[8], "email_hint": row[9]}
            for row in rows
        ]

    async def acknowledge_notice(
        self, *, owner_id: uuid.UUID, notice_id: uuid.UUID, session_id: uuid.UUID,
        identity_id: uuid.UUID | None, now: datetime,
    ) -> str:
        """``acknowledged``, ``unknown``; ``own_change``: the session that made the change, or
        one made through the way of signing in it is about, never clears it from every device
        (whoever made a change may not be the owner); ``answer_required`` for a notice about a
        way not yet confirmed (ADR 0052), which only "Yes, this was me" or "No, remove it"
        answers."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT n.made_by_session, n.identity_id,"
                    " n.kind = 'identity_added' AND e.id IS NOT NULL"
                    f" AND {unconfirmed_for(self, 'e')} FROM public.identity_notices AS n"
                    " LEFT JOIN public.external_identities AS e"
                    "   ON e.owner_id = n.owner_id AND e.id = n.identity_id"
                    " WHERE n.owner_id = %s AND n.id = %s AND n.acknowledged_at IS NULL",
                    (owner_id, notice_id),
                )
            ).fetchone()
            if row is None:
                return "unknown"
            if row[0] == session_id or (row[1] is not None and row[1] == identity_id):
                return "own_change"
            if row[2]:
                return "answer_required"
            await conn.execute(
                "UPDATE public.identity_notices SET acknowledged_at = %s"
                " WHERE owner_id = %s AND id = %s", (now, owner_id, notice_id))
        return "acknowledged"

    # ---- connecting new ways automatically -------------------------------------------------

    async def auto_link(self, *, owner_id: uuid.UUID) -> tuple[str, datetime | None]:
        """The account's setting (``on``, ``off`` or ``unasked``) and when the reader answered
        the question or acknowledged the notice about it (None: not yet)."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT auto_link, auto_link_answered_at FROM public.users WHERE id = %s",
                    (owner_id,),
                )
            ).fetchone()
        return ("unasked", None) if row is None else (row[0], row[1])

    async def set_auto_link(self, *, owner_id: uuid.UUID, state: str, now: datetime) -> bool:
        """The reader's choice: connect new ways automatically (``on``) or never (``off``)."""
        if state not in ("on", "off"):
            raise ValueError("the reader sets auto_link on or off")
        async with await self._connect() as conn:
            if await lock_owner(conn, owner_id) is None:
                return False
            await conn.execute(
                "UPDATE public.users SET auto_link = %s, auto_link_answered_at = %s,"
                " updated_at = %s WHERE id = %s",
                (state, now, now, owner_id),
            )
            await record_event_async(
                conn,
                owner_id=owner_id,
                actor_kind="owner",
                action="account.auto_link",
                target_kind="account",
                target_id=None,
                result="succeeded",
                reason_code=state,
            )
        return True

    async def acknowledge_auto_link(self, *, owner_id: uuid.UUID, now: datetime) -> bool:
        """The reader acknowledged the one-time notice shown while ``AUTO_LINK_EXISTING`` is
        ``on``: the setting stays ``unasked`` (so it follows that setting) and the notice is not
        shown again. (The one-time question is answered with ``set_auto_link``: "Not now" is
        ``off``.)"""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "UPDATE public.users SET auto_link_answered_at = %s WHERE id = %s"
                    " AND auto_link = 'unasked' AND auto_link_answered_at IS NULL RETURNING id",
                    (now, owner_id),
                )
            ).fetchone()
        return row is not None
