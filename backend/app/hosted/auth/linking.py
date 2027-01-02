"""Connecting a new way of signing in to an account by a matching, proven address (ADR 0054).

``decide_link`` is the one decision for an identity Mothli does not know, used by the web's
return from the provider and by the apps' ``/api/auth/native/session``. It runs only when linking
applies to this sign-in: ``AUTO_LINK=on``, or ``preview`` and a preview account is among the
matches. Otherwise it answers ``not_applicable`` and the caller does exactly what it did before.

When it runs, the first matching row wins, under the address lock and the matching accounts'
row locks (ADR 0051's order), in one transaction that also makes the session:

| # | Condition | Outcome |
|---|---|---|
| 1 | the address has been linked 3 times in the last day | choice |
| 2 | no usable address (missing, unverified, private, no canonical form) | choice, no hint |
| 3 | no account matches | create, at once |
| 4 | more than one account matches | choice, with the hint |
| 5 | the one account's matching identity is weak | choice, with the hint |
| 6 | the account is waiting to be erased | refused ``account_deleting`` |
| 7 | its setting is not effectively on, it is suspended, or it holds 5 ways | choice, with the hint |
| 8 | its strong matching identity is an emailed-code one made less than 30 days ago | choice |
| 9 | the new address is weak | confirm by a fresh emailed code |
| 10 | the new address is strong | link, pending "Welcome back" |

An account matches when one of its identities recorded the same canonical address and it is
verified (strong or weak), through a way its account may still sign in with (never a stopped
way, nor one no longer open at all), and that identity is not a link
still waiting for "Welcome back". Accounts are never merged, and nothing links into an account
that is ambiguous, waiting to be erased or opted out. An emailed-code sign-in started in the apps
gets the choice screen instead of a link unless ``AUTO_LINK_NATIVE_EMAIL`` is on (rows 9 and 10).

A link is a **pending** identity (``accepted_at`` NULL) and a session in **pending entry**: for
15 minutes it may read itself, say "Yes, that's mine" (``accept_entry``) or "This isn't my
account" (``not_mine``), or sign out. A link nobody accepted in time is removed
(``remove_expired_links``), at the next sign-in through it, when the account's owner next loads
their session, and by the hourly sweep (``python -m app.hosted.identities sweep-pending``).

All of the above is the ceremony, kept only under ``LINK_CEREMONY=on``. By default (ADR 0057)
``_decide_plain`` decides instead: a verified, not private address of exactly one existing
account links at once, settled, with an ordinary session; anything else is a new account. The
locks, the caps, never merging, and the refusals for a suspended or deleting account stay.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import (
    STEP_UP_STATES,
    connection_of,
    email_strength,
    is_private,
    method_of,
    normalize_email,
)
from app.hosted.auth.models import IdentityClaims
from app.hosted.auth.ways import email_hint, lock_address, lock_owner

PENDING_ENTRY_SECONDS = 15 * 60
LINKS_PER_ADDRESS_PER_DAY = 3
MAX_IDENTITIES = 5
FRESH_EMAIL_DAYS = 30
# A link still waiting for "Welcome back": joined automatically, never accepted.
_PENDING_LINK = "{0}.linked_via IN ('auto', 'confirmed_code') AND {0}.accepted_at IS NULL"


def pending_link(alias: str) -> str:
    return _PENDING_LINK.format(alias)


def address_key(key: bytes, normalized: str) -> bytes:
    """The cap's digest of an address: keyed, since an address is guessable."""
    return hmac.new(key, b"mothli address link\n" + normalized.encode("utf-8"),
                    hashlib.sha256).digest()


@dataclass(frozen=True, slots=True)
class SessionSpec:
    """The session a sign-in makes, whatever the decision: made in the decision's transaction."""

    session_digest: bytes
    csrf_digest: bytes
    issuer: str
    client_kind: str
    expires_at: datetime
    old_session_digest: bytes | None = None
    device_id: uuid.UUID | None = None
    authenticated_at: datetime | None = None


@dataclass(slots=True)
class Outcome:
    # not_applicable, known, create, link (pending "Welcome back"), linked (settled, ADR 0057),
    # choice, confirm, deleting
    kind: str
    owner_id: uuid.UUID | None = None
    identity_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    hint: str | None = None
    erase_after: datetime | None = None
    extra: dict = field(default_factory=dict)


async def insert_session(conn, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                         spec: SessionSpec, now: datetime, created: bool = False,
                         entry_pending: bool = False,
                         expires_by: datetime | None = None) -> uuid.UUID | None:
    """Make a session in the caller's transaction (ADR 0054: a link's or a create's session is
    made with it, so an account that turns "deleting" meanwhile never gets one). The session
    presented with the sign-in, of the same kind, is ended first (for an app, only the same
    account's). None when the account is not active or deleting."""
    session_id = uuid.uuid4()
    if spec.old_session_digest is not None:
        await conn.execute(
            "UPDATE public.sessions SET revoked_at = %s WHERE session_digest = %s "
            "AND revoked_at IS NULL AND client_kind = %s "
            "AND (client_kind = 'web' OR owner_id = %s)",
            (now, spec.old_session_digest, spec.client_kind, owner_id),
        )
    expires_at = (now + timedelta(seconds=PENDING_ENTRY_SECONDS)) if entry_pending \
        else spec.expires_at
    if expires_by is not None:
        # A session resumed for a waiting link ends with the link's own 15 minutes.
        expires_at = min(expires_at, expires_by)
    row = await (await conn.execute(
        """
        INSERT INTO public.sessions
          (owner_id, id, session_digest, csrf_digest, oidc_issuer, created_at, last_seen_at,
           expires_at, client_kind, device_id, identity_id, authenticated_at, entry_pending)
        SELECT id, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        FROM public.users
        WHERE id = %s AND status IN ('active', 'deleting') AND deleted_at IS NULL
        RETURNING id
        """,
        (session_id, spec.session_digest, spec.csrf_digest, spec.issuer, now, now, expires_at,
         spec.client_kind, spec.device_id, identity_id, spec.authenticated_at, entry_pending,
         owner_id),
    )).fetchone()
    if row is None:
        return None
    await record_event_async(
        conn, owner_id=owner_id, actor_kind="owner", action="session.login",
        target_kind="session", target_id=session_id, result="succeeded",
        reason_code=(None if spec.client_kind == "web"
                     else f"{spec.client_kind}_created" if created else spec.client_kind),
    )
    return session_id


def candidates(settings, rows):
    """ADR 0053: the matching identities that may be link candidates, each through a way its
    own account may still sign in with (open, closed to new readers, or preview for a preview
    account): never a stopped way's, nor a way no longer open at all. ``rows`` are
    ``(owner_id, subject, ...)``."""
    return [row for row in rows
            if settings.method_state(method_of(row[1]), row[0]) in STEP_UP_STATES]


def link_applies(settings, owner_ids) -> bool:
    """Whether linking applies to a sign-in whose matching accounts are ``owner_ids``: always
    with ``AUTO_LINK=on``; with ``preview`` only when a preview account is among them."""
    if settings.auto_link == "on":
        return True
    if settings.auto_link == "preview":
        previews = settings.sign_in_preview_owner_values()
        return any(owner in previews for owner in owner_ids)
    return False


_CANDIDATES_SQL = f"""
    SELECT e.owner_id, e.subject, e.email_strength, e.linked_at
    FROM public.external_identities AS e
    JOIN public.users AS u ON u.id = e.owner_id
    WHERE e.email_normalized = %s AND e.email_strength IN ('strong', 'weak')
      AND e.email_checked_at IS NOT NULL AND u.deleted_at IS NULL
      AND u.status IN ('active', 'deleting', 'suspended')
      AND NOT ({pending_link('e')})
    ORDER BY e.owner_id
"""


async def _matches(conn, settings, normalized: str) -> list:
    """The identities that make an account a candidate for ``normalized`` (module docstring)."""
    return candidates(settings, await (await conn.execute(_CANDIDATES_SQL,
                                                          (normalized,))).fetchall())


async def count_ways(conn, owner_id: uuid.UUID, now: datetime,
                     besides: uuid.UUID | None = None) -> int:
    """The account's ways of signing in toward the five (ADR 0054): a link nobody accepted
    within its 15 minutes counts as absent, as it does everywhere, until it is removed."""
    row = await (await conn.execute(
        f"SELECT count(*) FROM public.external_identities AS e WHERE e.owner_id = %s"
        f" AND e.id IS DISTINCT FROM %s::uuid"
        f" AND NOT ({pending_link('e')} AND e.linked_at <= %s)",
        (owner_id, besides, now - timedelta(seconds=PENDING_ENTRY_SECONDS)))).fetchone()
    return row[0]


async def remove_link(conn, *, owner: uuid.UUID, identity: uuid.UUID, subject: str,
                      email: str | None, now: datetime) -> bool:
    """Remove one link nobody accepted (ADR 0054): the identity goes (only while it is still
    an unaccepted link: an acceptance that landed first wins), its sessions end,
    ``identity.unlink`` with ``not_accepted``, and the owner is told ("Someone signed in with
    Apple using j•••@gmail.com and didn't continue")."""
    from app.hosted.auth.ways import _notice

    deleted = await (await conn.execute(
        f"DELETE FROM public.external_identities AS e WHERE e.owner_id = %s"
        f" AND e.id = %s AND {pending_link('e')} RETURNING e.id",
        (owner, identity))).fetchone()
    if deleted is None:
        return False
    await conn.execute(
        "UPDATE public.sessions SET revoked_at = %s WHERE owner_id = %s"
        " AND identity_id = %s AND revoked_at IS NULL", (now, owner, identity))
    await conn.execute(
        "UPDATE public.identity_notices SET acknowledged_at = %s WHERE owner_id = %s"
        " AND identity_id = %s AND acknowledged_at IS NULL", (now, owner, identity))
    await record_event_async(
        conn, owner_id=owner, actor_kind="system", action="identity.unlink",
        target_kind="identity", target_id=identity, result="succeeded",
        reason_code="not_accepted")
    await _notice(conn, owner_id=owner, kind="identity_removed",
                  provider=method_of(subject) or "other", client_kind=None, now=now,
                  made_by_session=None, identity_id=identity, reason="not_accepted",
                  email_hint=email_hint(email), automatic=True)
    return True


async def remove_expired(conn, *, now: datetime, owner_id: uuid.UUID | None = None,
                         issuer: str | None = None, subject: str | None = None,
                         lock: bool = True) -> int:
    """Remove links nobody accepted within their 15 minutes: for one account, or one identity
    (a sign-in through it), or every account. How many went."""
    cutoff = now - timedelta(seconds=PENDING_ENTRY_SECONDS)
    clauses, values = [pending_link("e"), "e.linked_at <= %s"], [cutoff]
    if owner_id is not None:
        clauses.append("e.owner_id = %s")
        values.append(owner_id)
    if issuer is not None:
        clauses.append("e.issuer = %s AND e.subject = %s")
        values += [issuer, subject]
    removed = 0
    rows = await (await conn.execute(
        "SELECT e.owner_id, e.id, e.subject, e.email FROM public.external_identities"
        " AS e WHERE " + " AND ".join(clauses) + " ORDER BY e.owner_id",
        values)).fetchall()
    for owner, identity, found_subject, email in rows:
        if lock and await lock_owner(conn, owner) is None:
            continue
        if await remove_link(conn, owner=owner, identity=identity, subject=found_subject,
                             email=email, now=now):
            removed += 1
    return removed


async def link_stands(conn, settings, *, owner: uuid.UUID, identity: uuid.UUID, subject: str,
                      email: str | None, now: datetime) -> bool:
    """Whether a link still waiting for "Welcome back" may still be entered, decided again
    under the caller's locks (the address's, then the account's): its way still open; linking
    still applies to the account; the account still active, still effectively "on", the one
    account matching, through a strong identity that is not a fresh emailed-code one; and the
    account, this link aside, still under its five ways. Anything that changed during the wait
    (deletion asked, suspension, linking or the account's setting turned off, the matching way
    removed or stopped, the account out of preview, another account now matching) makes it
    False: the link is then removed and the sign-in decided afresh. The per-address cap is not
    asked again: it limits making links, and this one is already counted."""
    from app.hosted.auth.ways import auto_link_view

    normalized = normalize_email(email)
    if settings.auto_link == "off" or normalized is None \
            or settings.method_state(method_of(subject)) != "open":
        return False
    rows = await _matches(conn, settings, normalized)
    owners = sorted({row[0] for row in rows})
    if owners != [owner] or not link_applies(settings, owners):
        return False
    strong = [row for row in rows if row[2] == "strong"]
    fresh = now - timedelta(days=FRESH_EMAIL_DAYS)
    if not strong or any(connection_of(row[1]) == "email" and row[3] > fresh for row in strong):
        return False
    state = await (await conn.execute(
        "SELECT status, auto_link, auto_link_answered_at FROM public.users WHERE id = %s",
        (owner,))).fetchone()
    if state is None or state[0] != "active" \
            or auto_link_view(settings, owner, state[1], state[2])["effective"] != "on":
        return False
    return await count_ways(conn, owner, now, besides=identity) < MAX_IDENTITIES


class LinkingRepository:
    """The decision and pending entry, mixed into the sign-in repository."""

    __slots__ = ()

    async def _connect(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection]:  # pragma: no cover
        raise NotImplementedError

    # ---- the decision ------------------------------------------------------------------------

    async def decide_link(self, claims: IdentityClaims, *, settings, spec: SessionSpec,
                          now: datetime) -> Outcome:
        """The decision for an identity Mothli does not know (module docstring). ``link`` and
        ``create`` come with their session made; the other outcomes make nothing (the caller
        holds the identity for "create" or "confirm by code" as the outcome says)."""
        from app.hosted.auth.ways import auto_link_view

        if settings.auto_link == "off":
            return Outcome("not_applicable")
        # ADR 0053: only a way open to new readers makes a new link (the entry points refuse
        # any other before this; this keeps it so whoever calls).
        if settings.method_state(method_of(claims.subject)) != "open":
            return Outcome("not_applicable")
        if settings.link_ceremony != "on":
            return await self._decide_plain(claims, settings=settings, spec=spec, now=now)
        normalized = normalize_email(claims.email)
        private = claims.is_private_email or is_private(claims.email, None)
        strength = email_strength(claims.subject, normalized, verified=claims.email_verified,
                                  private=private)
        usable = normalized is not None and strength != "none"
        async with await self._connect() as conn:
            await lock_address(conn, claims.email if usable else None)
            known = await (await conn.execute(
                "SELECT owner_id, id FROM public.external_identities"
                " WHERE issuer = %s AND subject = %s", (claims.issuer, claims.subject))).fetchone()
            if known is not None:
                return Outcome("known", owner_id=known[0], identity_id=known[1])
            rows = await _matches(conn, settings, normalized) if usable else []
            owners = sorted({row[0] for row in rows})
            if not (link_applies(settings, owners) or (not usable and settings.auto_link == "on")):
                return Outcome("not_applicable")
            hint = email_hint(claims.email) if usable else None
            # Row 1: the cap of links per address per day.
            if usable:
                key = address_key(settings.link_address_key_bytes(), normalized)
                await conn.execute("DELETE FROM public.address_link_events WHERE linked_at <= %s",
                                   (now - timedelta(days=1),))
                count = (await (await conn.execute(
                    "SELECT count(*) FROM public.address_link_events WHERE address_key = %s"
                    " AND linked_at > %s", (key, now - timedelta(days=1)))).fetchone())[0]
                if count >= LINKS_PER_ADDRESS_PER_DAY:
                    return Outcome("choice", hint=hint)
            # Row 2: no usable address.
            if not usable:
                return Outcome("choice")
            # Row 3: no account matches: an account at once, with its session.
            if not owners:
                return await self._create_in(conn, claims, normalized, strength, spec, now)
            # Row 4: more than one account matches.
            if len(owners) > 1:
                return Outcome("choice", hint=hint)
            owner = owners[0]
            status = await lock_owner(conn, owner)
            # Under the account's lock, the match read again: a Remove of the matching way (which
            # takes the account's lock only) that committed meanwhile is seen. Anything but the
            # same one account is the choice screen, never a link.
            rows = await _matches(conn, settings, normalized)
            if sorted({row[0] for row in rows}) != [owner]:
                return Outcome("choice", hint=hint)
            matching = [row for row in rows if row[0] == owner]
            strong = [row for row in matching if row[2] == "strong"]
            # Row 5: the account's matching identity is weak.
            if not strong:
                return Outcome("choice", hint=hint)
            # Row 6: waiting to be erased.
            if status == "deleting":
                erase_after = (await (await conn.execute(
                    "SELECT erase_after FROM public.users WHERE id = %s",
                    (owner,))).fetchone())[0]
                return Outcome("deleting", owner_id=owner, hint=hint, erase_after=erase_after)
            # Row 7: not effectively on, suspended, or at the cap of ways.
            state, answered_at = (await (await conn.execute(
                "SELECT auto_link, auto_link_answered_at FROM public.users WHERE id = %s",
                (owner,))).fetchone())
            effective = auto_link_view(settings, owner, state, answered_at)["effective"]
            ways = await count_ways(conn, owner, now)
            if status != "active" or effective != "on" or ways >= MAX_IDENTITIES:
                return Outcome("choice", hint=hint)
            # Row 8: a strong matching identity that is a fresh emailed-code one.
            fresh = now - timedelta(days=FRESH_EMAIL_DAYS)
            if any(connection_of(row[1]) == "email" and row[3] > fresh for row in strong):
                return Outcome("choice", hint=hint)
            native_email = (connection_of(claims.subject) == "email"
                            and spec.client_kind != "web" and not settings.auto_link_native_email)
            # Row 9: the new address is weak: a fresh emailed code first (the apps' emailed
            # codes wait for AUTO_LINK_NATIVE_EMAIL, as their links do).
            if strength != "strong":
                if spec.client_kind != "web" and not settings.auto_link_native_email:
                    return Outcome("choice", hint=hint)
                return Outcome("confirm", owner_id=owner, hint=hint,
                               extra={"email": claims.email})
            # Row 10: link.
            if native_email:
                return Outcome("choice", hint=hint)
            return await self._link_in(conn, claims, owner, normalized, strength, "auto", spec,
                                       settings, now)

    async def _decide_plain(self, claims: IdentityClaims, *, settings, spec: SessionSpec,
                            now: datetime) -> Outcome:
        """ADR 0057, the decision without the ceremony (``LINK_CEREMONY=off``): the same account
        if and only if the provider states the address verified (not Apple's relay) and it is,
        in canonical form, the address of a verified identity of exactly one existing account;
        then the identity joins that account at once, settled, with an ordinary session
        (``linked``). Otherwise a new account with its session (``create``). Kept from the
        ceremony, as protections rather than ceremony: the address lock, the per-address cap
        and the cap of ways (``choice``), never merging (more than one account matches:
        ``choice``), never a suspended account (``choice``) and an account waiting to be erased
        (``deleting``)."""
        normalized = normalize_email(claims.email)
        private = claims.is_private_email or is_private(claims.email, None)
        strength = email_strength(claims.subject, normalized, verified=claims.email_verified,
                                  private=private)
        usable = normalized is not None and strength != "none"
        async with await self._connect() as conn:
            await lock_address(conn, claims.email if usable else None)
            known = await (await conn.execute(
                "SELECT owner_id, id FROM public.external_identities"
                " WHERE issuer = %s AND subject = %s", (claims.issuer, claims.subject))).fetchone()
            if known is not None:
                return Outcome("known", owner_id=known[0], identity_id=known[1])
            rows = await _matches(conn, settings, normalized) if usable else []
            owners = sorted({row[0] for row in rows})
            if not link_applies(settings, owners):
                return Outcome("not_applicable")
            if not owners:
                return await self._create_in(conn, claims, normalized, strength, spec, now)
            hint = email_hint(claims.email)
            key = address_key(settings.link_address_key_bytes(), normalized)
            await conn.execute("DELETE FROM public.address_link_events WHERE linked_at <= %s",
                               (now - timedelta(days=1),))
            count = (await (await conn.execute(
                "SELECT count(*) FROM public.address_link_events WHERE address_key = %s"
                " AND linked_at > %s", (key, now - timedelta(days=1)))).fetchone())[0]
            if count >= LINKS_PER_ADDRESS_PER_DAY or len(owners) > 1:
                return Outcome("choice", hint=hint)
            owner = owners[0]
            status = await lock_owner(conn, owner)
            # Read again under the account's lock (a removal of the matching way that committed
            # meanwhile is seen): anything but the same one account links nowhere.
            if sorted({row[0] for row in await _matches(conn, settings, normalized)}) != [owner]:
                return Outcome("choice", hint=hint)
            if status == "deleting":
                erase_after = (await (await conn.execute(
                    "SELECT erase_after FROM public.users WHERE id = %s",
                    (owner,))).fetchone())[0]
                return Outcome("deleting", owner_id=owner, hint=hint, erase_after=erase_after)
            if status != "active" or await count_ways(conn, owner, now) >= MAX_IDENTITIES:
                return Outcome("choice", hint=hint)
            return await self._link_in(conn, claims, owner, normalized, strength, "auto", spec,
                                       settings, now, settled=True)

    async def _create_in(self, conn, claims, normalized, strength, spec, now) -> Outcome:
        """Row 3: an ordinary new account for the identity, with its session, in this
        transaction (the address lock is held)."""
        owner = uuid.uuid4()
        await conn.execute(
            "INSERT INTO public.users (id, display_name, email, created_at, updated_at,"
            " auto_link) VALUES (%s, %s, %s, %s, %s, %s)",
            (owner, claims.display_name, claims.email, now, now, self.new_accounts_auto_link))
        identity = (await (await conn.execute(
            """
            INSERT INTO public.external_identities
              (owner_id, issuer, subject, email, email_verified, linked_at, last_login_at,
               email_normalized, email_strength, email_checked_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (owner, claims.issuer, claims.subject, claims.email, claims.email_verified, now, now,
             normalized, strength, now))).fetchone())[0]
        session = await insert_session(conn, owner_id=owner, identity_id=identity, spec=spec,
                                       now=now, created=True)
        return Outcome("create", owner_id=owner, identity_id=identity, session_id=session)

    async def _link_in(self, conn, claims, owner, normalized, strength, how, spec, settings,
                       now, *, settled: bool = False) -> Outcome:
        """Rows 9 (after the code) and 10: the identity joins ``owner`` pending "Welcome back",
        with the cap's record, the audit, the owner's notice and the pending session, in this
        transaction (the address and account locks are held). ``settled`` (ADR 0057, no
        ceremony): accepted and confirmed at once, with an ordinary session (``linked``); the
        owner's notice is then for information only (and its courtesy email, when the notices
        mail account is set)."""
        settled_at = now if settled else None
        row = await (await conn.execute(
            """
            INSERT INTO public.external_identities
              (owner_id, issuer, subject, email, email_verified, linked_at, last_login_at,
               linked_via, email_normalized, email_strength, email_checked_at, accepted_at,
               confirmed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (issuer, subject) DO NOTHING
            RETURNING id
            """,
            (owner, claims.issuer, claims.subject, claims.email, claims.email_verified, now, now,
             how, normalized, strength, now, settled_at, settled_at))).fetchone()
        if row is None:
            found = await (await conn.execute(
                "SELECT owner_id, id FROM public.external_identities"
                " WHERE issuer = %s AND subject = %s",
                (claims.issuer, claims.subject))).fetchone()
            return Outcome("known", owner_id=found[0], identity_id=found[1])
        identity = row[0]
        await conn.execute(
            "INSERT INTO public.address_link_events (address_key, linked_at) VALUES (%s, %s)",
            (address_key(settings.link_address_key_bytes(), normalized), now))
        method = method_of(claims.subject) or "other"
        session = await insert_session(conn, owner_id=owner, identity_id=identity, spec=spec,
                                       now=now, entry_pending=not settled)
        await record_event_async(
            conn, owner_id=owner, actor_kind="owner", action="identity.link",
            target_kind="identity", target_id=identity, result="succeeded",
            reason_code=f"{how}_{method}_{spec.client_kind}")
        await conn.execute(
            "INSERT INTO public.identity_notices (owner_id, kind, provider, client_kind,"
            " automatic, created_at, made_by_session, identity_id, email_hint)"
            " VALUES (%s, 'identity_added', %s, %s, true, %s, %s, %s, %s)",
            (owner, method, spec.client_kind, now, session, identity,
             email_hint(claims.email)))
        return Outcome("linked" if settled else "link", owner_id=owner, identity_id=identity,
                       session_id=session)

    # ---- confirm by a fresh emailed code ------------------------------------------------------

    async def hold_identity(self, *, kind: str, digest: bytes, claims: IdentityClaims,
                            now: datetime, platform: str | None = None,
                            device_id: uuid.UUID | None = None,
                            target_owner: uuid.UUID | None = None) -> None:
        """Hold a verified identity for 15 minutes: ``create`` ("Create a new account"; bound to
        the install for the apps, to the browser's cookie on the web) or ``confirm`` (a fresh
        emailed code to the same address, then the link into ``target_owner``)."""
        if kind not in ("create", "confirm"):
            raise ValueError("unknown hold")
        async with await self._connect() as conn:
            await conn.execute("DELETE FROM public.pending_identities WHERE expires_at <= %s",
                               (now,))
            await conn.execute(
                """
                INSERT INTO public.pending_identities
                  (digest, kind, issuer, subject, email, email_verified, display_name,
                   platform, device_id, target_owner, created_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (digest, kind, claims.issuer, claims.subject, claims.email,
                 claims.email_verified, claims.display_name, platform, device_id, target_owner,
                 now, now + timedelta(seconds=PENDING_ENTRY_SECONDS)))

    async def take_confirm(self, *, digest: bytes, issuer: str, now: datetime) -> dict | None:
        """Take a ``confirm`` ticket once (whatever happens next)."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                """
                DELETE FROM public.pending_identities
                WHERE digest = %s AND kind = 'confirm' AND issuer = %s AND expires_at > %s
                RETURNING issuer, subject, email, email_verified, display_name, platform,
                          device_id, target_owner
                """, (digest, issuer, now))).fetchone()
        if row is None:
            return None
        return {"claims": IdentityClaims(issuer=row[0], subject=row[1], email=row[2],
                                         email_verified=row[3], display_name=row[4]),
                "platform": row[5], "device_id": row[6], "target_owner": row[7]}

    async def complete_confirm(self, *, ticket: dict, proof: IdentityClaims, settings,
                               spec: SessionSpec, now: datetime) -> Outcome:
        """The fresh code arrived: ``proof`` is an emailed-code identity. It completes the
        ticket only when its address is the held identity's and strong; then rows 4 to 8 are
        decided again for the target, under the locks, and the held identity (never the proof,
        which is not kept) links with ``linked_via`` ``confirmed_code``. ``mismatch`` when the
        proof is not that: the caller goes on with it as an ordinary sign-in."""
        from app.hosted.auth.ways import auto_link_view

        held: IdentityClaims = ticket["claims"]
        # Linking switched off (or its key gone, or the ceremony, ADR 0057) while the code was on
        # its way: nothing links, and nothing here needs the key.
        if settings.auto_link == "off" or settings.link_address_key_bytes() is None \
                or settings.link_ceremony != "on":
            return Outcome("mismatch")
        address = normalize_email(held.email)
        proof_address = normalize_email(proof.email)
        proof_strength = email_strength(proof.subject, proof_address,
                                        verified=proof.email_verified, private=False)
        if (connection_of(proof.subject) != "email" or address is None
                or proof_address != address or proof_strength != "strong"):
            return Outcome("mismatch")
        # ADR 0053: neither the proof's way nor the held one may be stopped or closed: a ticket
        # completes only a new link, and only ways open to new readers make those.
        if settings.method_state("email") != "open" \
                or settings.method_state(method_of(held.subject)) != "open":
            return Outcome("mismatch")
        owner = ticket["target_owner"]
        hint = email_hint(held.email)
        async with await self._connect() as conn:
            await lock_address(conn, held.email)
            known = await (await conn.execute(
                "SELECT owner_id, id FROM public.external_identities"
                " WHERE issuer = %s AND subject = %s", (held.issuer, held.subject))).fetchone()
            if known is not None:
                return Outcome("known", owner_id=known[0], identity_id=known[1])
            rows = await _matches(conn, settings, address)
            owners = sorted({row[0] for row in rows})
            key = address_key(settings.link_address_key_bytes(), address)
            count = (await (await conn.execute(
                "SELECT count(*) FROM public.address_link_events WHERE address_key = %s"
                " AND linked_at > %s", (key, now - timedelta(days=1)))).fetchone())[0]
            if owners != [owner] or count >= LINKS_PER_ADDRESS_PER_DAY \
                    or not link_applies(settings, owners):
                return Outcome("choice", hint=hint)
            status = await lock_owner(conn, owner)
            strong = [row for row in rows if row[2] == "strong"]
            if not strong:
                return Outcome("choice", hint=hint)
            if status == "deleting":
                erase_after = (await (await conn.execute(
                    "SELECT erase_after FROM public.users WHERE id = %s",
                    (owner,))).fetchone())[0]
                return Outcome("deleting", owner_id=owner, hint=hint, erase_after=erase_after)
            state, answered_at = (await (await conn.execute(
                "SELECT auto_link, auto_link_answered_at FROM public.users WHERE id = %s",
                (owner,))).fetchone())
            effective = auto_link_view(settings, owner, state, answered_at)["effective"]
            ways = await count_ways(conn, owner, now)
            fresh = now - timedelta(days=FRESH_EMAIL_DAYS)
            if status != "active" or effective != "on" or ways >= MAX_IDENTITIES \
                    or any(connection_of(r[1]) == "email" and r[3] > fresh for r in strong):
                return Outcome("choice", hint=hint)
            strength = email_strength(held.subject, address, verified=held.email_verified,
                                      private=is_private(held.email, None))
            return await self._link_in(conn, held, owner, address, strength, "confirmed_code",
                                       spec, settings, now)

    # ---- pending entry ------------------------------------------------------------------------

    async def resume_pending(self, claims: IdentityClaims, *, spec: SessionSpec, now: datetime,
                             settings) -> Outcome | None:
        """A sign-in through a link still waiting for "Welcome back" (within its 15 minutes)
        gets another session waiting for it, never an ordinary one, and never beyond the link's
        own 15 minutes. When anything changed during the wait (``link_stands``), the link is
        removed instead: ``removed``, and the caller decides the sign-in afresh (for an account
        now waiting to be erased, ``account_deleting``). None for any other identity."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                f"SELECT e.owner_id, e.id, e.subject, e.email, e.linked_at"
                f" FROM public.external_identities AS e"
                f" WHERE e.issuer = %s AND e.subject = %s AND {pending_link('e')}",
                (claims.issuer, claims.subject))).fetchone()
            if row is None:
                return None
            owner, identity, subject, email, linked_at = row
            await lock_address(conn, email)
            await lock_owner(conn, owner)
            deadline = linked_at + timedelta(seconds=PENDING_ENTRY_SECONDS)
            if deadline <= now or not await link_stands(
                    conn, settings, owner=owner, identity=identity, subject=subject, email=email,
                    now=now):
                await remove_link(conn, owner=owner, identity=identity, subject=subject,
                                  email=email, now=now)
                return Outcome("removed", owner_id=owner, identity_id=identity)
            session = await insert_session(conn, owner_id=owner, identity_id=identity, spec=spec,
                                           now=now, entry_pending=True, expires_by=deadline)
            if session is None:
                await remove_link(conn, owner=owner, identity=identity, subject=subject,
                                  email=email, now=now)
                return Outcome("removed", owner_id=owner, identity_id=identity)
        return Outcome("link", owner_id=owner, identity_id=identity, session_id=session,
                       extra={"expires_at": min(now + timedelta(seconds=PENDING_ENTRY_SECONDS),
                                                deadline)})

    async def accept_entry(self, *, owner_id: uuid.UUID, session_id: uuid.UUID,
                           identity_id: uuid.UUID, expires_at: datetime, now: datetime,
                           settings) -> str:
        """"Yes, that's mine": the pending link is accepted (``accepted_at``, from which its
        probation counts) and this session is entered, with its ordinary lifetime. Only within
        the link's own 15 minutes, and only while the link still stands (``link_stands``);
        otherwise the link is removed and ``not_pending`` (the person signs in again). Also
        ``not_pending`` from any other session; or, when the way that linked is no longer open
        to new readers (ADR 0053), its state's reason (``stopped``, ``existing_only``,
        ``not_open``) and nothing changes."""
        async with await self._connect() as conn:
            way = await (await conn.execute(
                f"SELECT e.subject, e.email, e.linked_at FROM public.external_identities AS e"
                f" WHERE e.owner_id = %s AND e.id = %s AND {pending_link('e')}",
                (owner_id, identity_id))).fetchone()
            if way is None:
                return "not_pending"
            subject, email, linked_at = way
            state = settings.method_state(method_of(subject))
            if state != "open":
                return state
            await lock_address(conn, email)
            if await lock_owner(conn, owner_id) is None:
                return "not_pending"
            pending = await (await conn.execute(
                "SELECT 1 FROM public.sessions WHERE owner_id = %s AND id = %s"
                " AND identity_id = %s AND entry_pending AND revoked_at IS NULL"
                " AND expires_at > %s", (owner_id, session_id, identity_id, now))).fetchone()
            if pending is None:
                return "not_pending"
            if linked_at + timedelta(seconds=PENDING_ENTRY_SECONDS) <= now or not await link_stands(
                    conn, settings, owner=owner_id, identity=identity_id, subject=subject,
                    email=email, now=now):
                await remove_link(conn, owner=owner_id, identity=identity_id, subject=subject,
                                  email=email, now=now)
                return "not_pending"
            await conn.execute(
                "UPDATE public.sessions SET entry_pending = false, expires_at = %s"
                " WHERE owner_id = %s AND id = %s", (expires_at, owner_id, session_id))
            accepted = await (await conn.execute(
                f"UPDATE public.external_identities AS e SET accepted_at = %s"
                f" WHERE e.owner_id = %s AND e.id = %s AND {pending_link('e')} RETURNING e.id",
                (now, owner_id, identity_id))).fetchone()
            if accepted is None:
                raise RuntimeError("the link went while its account was locked")
            await record_event_async(
                conn, owner_id=owner_id, actor_kind="owner", action="identity.accept",
                target_kind="identity", target_id=identity_id, result="succeeded")
        return "accepted"

    async def remove_expired_links(self, *, now: datetime, owner_id: uuid.UUID | None = None,
                                   issuer: str | None = None,
                                   subject: str | None = None) -> int:
        """Remove links nobody accepted within their 15 minutes (``remove_expired``): for one
        account, or one identity (a sign-in through it), or every account."""
        async with await self._connect() as conn:
            return await remove_expired(conn, now=now, owner_id=owner_id, issuer=issuer,
                                        subject=subject)

    async def welcome_back(self, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                           now: datetime) -> dict:
        """What "Welcome back" shows before anything of the account is entered (the counts of
        books and conversations come from the tenant side): the way that linked, the address it
        matched, when the account was started, its other ways by name only, and how many
        devices are signed in to it."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        async with await self._connect() as conn:
            created = (await (await conn.execute(
                "SELECT created_at FROM public.users WHERE id = %s", (owner_id,))).fetchone())
            this = await (await conn.execute(
                "SELECT subject, email FROM public.external_identities"
                " WHERE owner_id = %s AND id = %s", (owner_id, identity_id))).fetchone()
            others = await (await conn.execute(
                f"SELECT e.subject FROM public.external_identities AS e WHERE e.owner_id = %s"
                f" AND e.id <> %s AND NOT ({pending_link('e')})",
                (owner_id, identity_id))).fetchall()
            devices = (await (await conn.execute(
                "SELECT count(*) FROM public.sessions WHERE owner_id = %s AND revoked_at IS NULL"
                " AND expires_at > %s AND NOT entry_pending", (owner_id, now))).fetchone())[0]
        named = {method_of(row[0]) for row in others}
        return {
            "identity_id": str(identity_id),
            "method": method_of(this[0]) if this else None,
            "email_hint": email_hint(this[1]) if this else None,
            "account_created_at": created[0] if created else None,
            "other_methods": [m for m in METHOD_CONNECTIONS if m in named],
            "devices": devices,
        }
