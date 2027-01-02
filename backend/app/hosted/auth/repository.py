"""Narrow PostgreSQL repository for pre-owner authentication bootstrap.

The configured login role must be non-superuser ``BYPASSRLS`` and have DML privileges on only the
authentication tables plus INSERT-only access to the content-free audit sink. Ordinary hosted
repositories use the transaction-local owner policy; this deliberately separate role exists because
session/identity lookup happens before an owner is known.

Native clients (ADR 0047) use the same sessions table, marked by ``client_kind``; a session is
only ever found for the kinds the caller names, so a browser cookie never authenticates a native
token and a bearer header never authenticates a browser session.
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol, TypedDict

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import (
    connection_of,
    email_strength,
    is_private,
    method_of,
    normalize_email,
)
from app.hosted.auth.models import IdentityClaims, LoginAttempt, Principal
from app.hosted.auth.challenges import ChallengeRepository
from app.hosted.auth.linking import LinkingRepository, SessionSpec, insert_session
from app.hosted.auth.probation import ProbationRepository, probation_of
from app.hosted.auth.ways import IdentityRepository, lock_address, lock_owner
from app.hosted.connections import request_connection


class AuthConfigurationError(RuntimeError):
    pass


class InactiveUserError(RuntimeError):
    pass


class IdentityKnownError(RuntimeError):
    """A create ticket's identity belongs to an account by now: the ticket makes nothing."""


WEB = ("web",)
NATIVE_KINDS = frozenset({"ios", "android"})

# Native sign-in's privileges for the sign-in role (ADR 0047, migration 0045): its nonces and its
# pending identities, nothing more (managing identities, and their notices, come with the code
# that does it). Always permitted, and the deployment always grants them (scripts/hosted_roles.py,
# whose ``verify`` requires them); the web process requires them at startup only once native
# sign-in is configured, since without it nothing reads or writes them.
NATIVE_SIGN_IN_PRIVILEGES = frozenset({
    ("public.native_attempt_nonces", "SELECT"),
    ("public.native_attempt_nonces", "INSERT"),
    ("public.native_attempt_nonces", "DELETE"),
    ("public.pending_identities", "SELECT"),
    ("public.pending_identities", "INSERT"),
    ("public.pending_identities", "DELETE"),
})


class PendingCreate(TypedDict):
    """A verified identity waiting for "create a new account" (``pending_identities``)."""

    issuer: str
    subject: str
    email: str | None
    email_verified: bool
    display_name: str
    # The platform and install it was issued to; only they may use it.
    platform: str | None
    device_id: uuid.UUID | None


class AuthRepository(Protocol):
    async def check_runtime_role(self) -> None: ...

    async def create_login_attempt(
        self,
        *,
        state_digest: bytes,
        browser_digest: bytes,
        issuer: str,
        code_verifier: str,
        nonce: str,
        return_to: str,
        now: datetime,
        expires_at: datetime,
    ) -> None: ...

    async def consume_login_attempt(
        self, *, state_digest: bytes, browser_digest: bytes, issuer: str, now: datetime
    ) -> LoginAttempt | None: ...

    async def resolve_identity(
        self, claims: IdentityClaims, *, now: datetime
    ) -> tuple[uuid.UUID, uuid.UUID]: ...

    async def create_session(
        self,
        *,
        owner_id: uuid.UUID,
        session_digest: bytes,
        csrf_digest: bytes,
        issuer: str,
        old_session_digest: bytes | None,
        now: datetime,
        expires_at: datetime,
        identity_id: uuid.UUID,
    ) -> uuid.UUID: ...

    async def authenticate_session(
        self,
        *,
        session_digest: bytes,
        now: datetime,
        idle_ttl: timedelta,
        client_kinds: tuple[str, ...] = WEB,
    ) -> Principal | None: ...

    async def session_ended_reason(
        self, *, session_digest: bytes, now: datetime, idle_ttl: timedelta,
        client_kinds: tuple[str, ...] = WEB,
    ) -> str | None: ...

    async def revoke_session(
        self, *, session_digest: bytes, now: datetime, client_kinds: tuple[str, ...] = WEB
    ) -> bool: ...

    async def request_deletion(self, *, owner_id: uuid.UUID, now: datetime,
                               operator: bool = False) -> datetime | None: ...

    async def restore_account(self, *, owner_id: uuid.UUID, operator: bool = False) -> bool: ...

    async def account_joined(self, *, owner_id: uuid.UUID) -> datetime | None: ...


# The reader asked to delete their account: kept at least 30 days, then erased by the daily purge
# (app/hosted/purge.py). The moment is the start of a UTC day, and the reader is told the day
# before it (frontend SignIn.tsx ``erasureDay``): wherever they live, the erasure then never comes
# before the day they were told, whatever hour the purge runs.
ERASE_AFTER_SQL = (
    "(date_trunc('day', now() AT TIME ZONE 'UTC') + interval '32 days') AT TIME ZONE 'UTC'"
)


@dataclass(slots=True)
class PostgresAuthRepository(IdentityRepository, ProbationRepository, LinkingRepository,
                             ChallengeRepository):
    _dsn: str = field(repr=False)
    # Whether native sign-in (OIDC_NATIVE_CLIENT_ID) is configured, so its tables' privileges
    # are required at startup (``NATIVE_SIGN_IN_PRIVILEGES``).
    native_sign_in: bool = False
    # ADR 0051: the setting a new account starts with ("on" while AUTO_LINK is on).
    new_accounts_auto_link: str = "unasked"
    # ADR 0052: AUTO_LINK_PROBATION_DAYS.
    probation_days: int = 7
    # ADR 0056: AUTO_LINK=on, so the database's own conditions for it are checked at startup.
    linking_on: bool = False
    # ADR 0053: the provider connections of the stopped methods (SIGN_IN_STOPPED): a session
    # made through one is refused on every request, cookie and bearer alike.
    stopped_connections: frozenset[str] = frozenset()
    # ADR 0057: LINK_CEREMONY=on. The app passes the setting (off by default); a repository made
    # without it keeps the ceremony, as the code that predates the setting expects.
    link_ceremony: bool = True
    # The app's limit on connections held at once (``app.hosted.connections``); none alone.
    connections: asyncio.Semaphore | None = field(default=None, repr=False, compare=False)

    async def _connect(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection]:
        return request_connection(self._dsn, self.connections)

    async def check_runtime_role(self) -> None:
        required = {
            "public.users": "SELECT,INSERT,UPDATE,DELETE",
            # ADR 0051: removing a way of signing in, and the notices of each change.
            "public.external_identities": "SELECT,INSERT,UPDATE,DELETE",
            "public.identity_notices": "SELECT,INSERT,UPDATE",
            "public.sessions": "SELECT,INSERT,UPDATE",
            "public.oidc_login_attempts": "SELECT,INSERT,DELETE",
            "public.audit_events": "INSERT",
            "public.native_attempt_nonces": "SELECT,INSERT,DELETE",
            "public.pending_identities": "SELECT,INSERT,DELETE",
            # ADR 0054: the per-address cap on automatic links.
            "public.address_link_events": "SELECT,INSERT,DELETE",
            # ADR 0055: the operator's emailed challenge before deleting or restoring an account.
            "public.account_challenges": "SELECT,INSERT,UPDATE,DELETE",
            # ADR 0056: whether the hourly sweep has run, for AUTO_LINK=on.
            "public.identity_sweep": "SELECT",
        }
        async with await self._connect() as conn:
            role = await (
                await conn.execute(
                    """
                    SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,
                           rolreplication, rolinherit,
                           EXISTS (SELECT 1 FROM pg_auth_members WHERE member = role_row.oid)
                    FROM pg_roles AS role_row WHERE rolname = current_user
                    """
                )
            ).fetchone()
            if role is None or role[0] or not role[1] or any(role[2:]):
                raise AuthConfigurationError(
                    "HOSTED_AUTH_DSN must use an isolated non-superuser BYPASSRLS authentication role"
                )
            missing = []
            for table, privileges in sorted(required.items()):
                for privilege in privileges.split(","):
                    if (table, privilege) in NATIVE_SIGN_IN_PRIVILEGES and not self.native_sign_in:
                        continue
                    row = await (
                        await conn.execute(
                            "SELECT has_table_privilege(current_user, %s, %s)",
                            (table, privilege),
                        )
                    ).fetchone()
                    if row is None or not row[0]:
                        missing.append(f"{table}:{privilege}")
            unexpected = await (
                await conn.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_type = 'BASE TABLE'
                      AND table_name <> ALL(%s)
                      AND has_table_privilege(
                            current_user, quote_ident(table_schema) || '.' || quote_ident(table_name),
                            'SELECT,INSERT,UPDATE,DELETE'
                          )
                    ORDER BY table_name
                    """,
                    ([name.removeprefix("public.") for name in required],),
                )
            ).fetchall()
        if missing or unexpected:
            raise AuthConfigurationError(
                "authentication role privileges are not restricted to the authentication tables"
            )
        if self.linking_on:
            await self.check_linking_ready()

    async def check_linking_ready(self) -> None:
        """ADR 0056: AUTO_LINK=on only once every session must record its way of signing in
        (the session-identities check, found by its name whatever migration made it, and
        validated) and the hourly sweep of links nobody accepted has run at least once."""
        async with await self._connect() as conn:
            check = await (await conn.execute(
                "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_sessions_identity'"
                " AND conrelid = 'public.sessions'::regclass")).fetchone()
            swept = await (await conn.execute(
                "SELECT last_ran_at FROM public.identity_sweep")).fetchone()
        if check is None or not check[0]:
            raise AuthConfigurationError(
                "AUTO_LINK=on needs every session to record its way of signing in: deploy the "
                "session-identities migration first (runbook 4j)")
        if swept is None:
            raise AuthConfigurationError(
                "AUTO_LINK=on needs the hourly sweep of unaccepted links: install it with "
                "deploy/setup.sh cron and let it run once (runbook 4l)")

    async def create_login_attempt(
        self,
        *,
        state_digest: bytes,
        browser_digest: bytes,
        issuer: str,
        code_verifier: str,
        nonce: str,
        return_to: str,
        now: datetime,
        expires_at: datetime,
        intent: str = "sign_in",
        session_id: uuid.UUID | None = None,
    ) -> None:
        async with await self._connect() as conn:
            await conn.execute(
                "DELETE FROM public.oidc_login_attempts WHERE expires_at <= %s", (now,)
            )
            await conn.execute(
                """
                INSERT INTO public.oidc_login_attempts
                  (state_digest, browser_digest, issuer, code_verifier, nonce, return_to,
                   created_at, expires_at, intent, session_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    state_digest,
                    browser_digest,
                    issuer,
                    code_verifier,
                    nonce,
                    return_to,
                    now,
                    expires_at,
                    intent,
                    session_id,
                ),
            )

    async def consume_login_attempt(
        self, *, state_digest: bytes, browser_digest: bytes, issuer: str, now: datetime
    ) -> LoginAttempt | None:
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    """
                    DELETE FROM public.oidc_login_attempts
                    WHERE state_digest = %s AND browser_digest = %s
                      AND issuer = %s AND expires_at > %s
                    RETURNING issuer, code_verifier, nonce, return_to, intent, session_id,
                              created_at
                    """,
                    (state_digest, browser_digest, issuer, now),
                )
            ).fetchone()
        return LoginAttempt(*row) if row else None

    async def resolve_identity(
        self, claims: IdentityClaims, *, now: datetime
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """The web's sign-in: the owner and external identity of ``(issuer, subject)``, the
        account made for it if Mothli does not know it. The identity is the one the session is
        made through (ADR 0050: every new session carries it)."""
        async with await self._connect() as conn:
            owner_id, identity_id = await self._resolve(conn, claims, now=now, create=True)
        if owner_id is None or identity_id is None:
            # The identity went between its insert and its update: an erasure raced this
            # sign-in. Refused as an inactive account is, never a session without its identity.
            raise InactiveUserError("identity no longer exists")
        return owner_id, identity_id

    async def owner_of_identity(self, *, issuer: str, subject: str,
                                settled_only: bool = False) -> uuid.UUID | None:
        """The account an identity belongs to, read only (nothing is recorded or refreshed).
        With ``settled_only``, not when the identity is a link still waiting for "Welcome back"
        (ADR 0054)."""
        from app.hosted.auth.linking import pending_link

        extra = f" AND NOT ({pending_link('e')})" if settled_only else ""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT e.owner_id FROM public.external_identities AS e "
                    "WHERE e.issuer = %s AND e.subject = %s" + extra, (issuer, subject))
            ).fetchone()
        return None if row is None else row[0]

    async def find_identity(
        self, claims: IdentityClaims, *, now: datetime
    ) -> tuple[uuid.UUID, uuid.UUID] | None:
        """Native sign-in (ADR 0047): the owner and external identity of ``(issuer, subject)``,
        with the profile updated exactly as the web sign-in updates it, or None for an identity
        Mothli does not know; unlike ``resolve_identity`` this never creates an account."""
        async with await self._connect() as conn:
            owner_id, identity_id = await self._resolve(conn, claims, now=now, create=False)
        if owner_id is None or identity_id is None:
            return None
        return owner_id, identity_id

    async def create_identity_account(
        self, claims: IdentityClaims, *, now: datetime
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """"Create a new account" for a verified identity held by a create ticket, exactly as the
        web's first sign-in creates one, and nothing else: an account is made, or
        ``IdentityKnownError`` when the identity belongs to an account by now (made by another
        request, or linked, waiting for "Welcome back" or not). A ticket never enters an
        existing account (ADR 0054)."""
        async with await self._connect() as conn:
            # The address's lock first, as every identity insert takes it (R5).
            await lock_address(conn, claims.email)
            known = await (await conn.execute(
                "SELECT 1 FROM public.external_identities WHERE issuer = %s AND subject = %s",
                (claims.issuer, claims.subject))).fetchone()
            if known is not None:
                raise IdentityKnownError("the identity belongs to an account")
            owner_id, identity_id = await self._resolve(conn, claims, now=now, create=True,
                                                        only_new=True)
        if owner_id is None or identity_id is None:
            raise IdentityKnownError("the identity belongs to an account")
        return owner_id, identity_id

    async def _resolve(
        self, conn: psycopg.AsyncConnection, claims: IdentityClaims, *, now: datetime,
        create: bool, only_new: bool = False,
    ) -> tuple[uuid.UUID | None, uuid.UUID | None]:
        from app.hosted.auth.linking import pending_link

        candidate = uuid.uuid4()
        normalized = normalize_email(claims.email)
        row = await (
            await conn.execute(
                f"SELECT e.owner_id, e.email_normalized, {pending_link('e')}"
                " FROM public.external_identities AS e WHERE e.issuer = %s AND e.subject = %s",
                (claims.issuer, claims.subject),
            )
        ).fetchone()
        if row and row[2]:
            # ADR 0054: a link still waiting for "Welcome back" is entered only by accepting
            # it; never resolved into an ordinary session here (the callers refuse, or treat it
            # as unknown).
            return None, None
        if row:
            owner_id = row[0]
            # ADR 0054: a known identity whose address changed takes the locks of both
            # addresses (in one order) and its account's row, as every link does.
            if row[1] != normalized:
                for address in sorted(a for a in {row[1], normalized} if a is not None):
                    await lock_address(conn, address)
                await lock_owner(conn, owner_id)
        elif not create:
            return None, None
        else:
            # ADR 0054: every identity insert takes its address's lock first (R5).
            await lock_address(conn, claims.email)
            await conn.execute(
                "INSERT INTO public.users (id, display_name, email, created_at, updated_at,"
                " auto_link) VALUES (%s, %s, %s, %s, %s, %s)",
                (candidate, claims.display_name, claims.email, now, now,
                 self.new_accounts_auto_link),
            )
            row = await (
                await conn.execute(
                    """
                    INSERT INTO public.external_identities
                      (owner_id, issuer, subject, email, email_verified, linked_at, last_login_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (issuer, subject) DO UPDATE SET
                      email = EXCLUDED.email,
                      email_verified = EXCLUDED.email_verified,
                      last_login_at = EXCLUDED.last_login_at
                    RETURNING owner_id
                    """,
                    (
                        candidate,
                        claims.issuer,
                        claims.subject,
                        claims.email,
                        claims.email_verified,
                        now,
                        now,
                    ),
                )
            ).fetchone()
            assert row is not None
            owner_id = row[0]
            if owner_id != candidate:
                await conn.execute("DELETE FROM public.users WHERE id = %s", (candidate,))
                if only_new:
                    # Another request made it meanwhile: a create ticket makes an account or
                    # nothing.
                    return None, None

        # ADR 0050: what this identity's address is worth, recorded at every sign-in.
        strength = email_strength(
            claims.subject, normalized, verified=claims.email_verified,
            private=claims.is_private_email or is_private(claims.email, None))
        identity = await (
            await conn.execute(
                """
                UPDATE public.external_identities
                SET email = %s, email_verified = %s, last_login_at = %s,
                    email_normalized = %s, email_strength = %s, email_checked_at = %s
                WHERE owner_id = %s AND issuer = %s AND subject = %s
                RETURNING id, linked_at
                """,
                (
                    claims.email,
                    claims.email_verified,
                    now,
                    normalized,
                    strength,
                    now,
                    owner_id,
                    claims.issuer,
                    claims.subject,
                ),
            )
        ).fetchone()
        if identity is not None:
            # ADR 0050, the profile rule: the account shows the name and email of its earliest
            # identity only, so a later way of signing in (an Apple relay address, say) never
            # flips them; and a name only when the token carries one (Apple sends it once, on
            # the first authorization), so a later sign-in never replaces it with "Reader".
            await conn.execute(
                """
                UPDATE public.users
                SET display_name = CASE WHEN %s THEN %s ELSE display_name END,
                    email = %s, updated_at = %s
                WHERE id = %s AND NOT EXISTS (
                  SELECT 1 FROM public.external_identities AS older
                  WHERE older.owner_id = %s AND (older.linked_at, older.id) < (%s, %s))
                """,
                (claims.name_given, claims.display_name, claims.email, now, owner_id,
                 owner_id, identity[1], identity[0]),
            )
        return owner_id, None if identity is None else identity[0]

    async def create_session(
        self,
        *,
        owner_id: uuid.UUID,
        session_digest: bytes,
        csrf_digest: bytes,
        issuer: str,
        old_session_digest: bytes | None,
        now: datetime,
        expires_at: datetime,
        identity_id: uuid.UUID,
        client_kind: str = "web",
        device_id: uuid.UUID | None = None,
        authenticated_at: datetime | None = None,
        created: bool = False,
    ) -> uuid.UUID:
        """A new session of ``client_kind``. The session presented with the sign-in, if any, is
        revoked first, but only when it is of the same kind (a sign-in never ends a session of
        another client), and, for an app, only when it is the same account's: an app's token is
        sent by the app's own code, so one presented with a sign-in to another account is ignored,
        never ended. The browser's cookie is always that browser's own session and is replaced in
        the same answer, so it is ended whoever signs in (no session is left alive that no browser
        holds)."""
        if client_kind != "web" and client_kind not in NATIVE_KINDS:
            raise ValueError("unknown session client kind")
        spec = SessionSpec(session_digest=session_digest, csrf_digest=csrf_digest, issuer=issuer,
                           client_kind=client_kind, expires_at=expires_at,
                           old_session_digest=old_session_digest, device_id=device_id,
                           authenticated_at=authenticated_at)
        async with await self._connect() as conn:
            session_id = await insert_session(conn, owner_id=owner_id, identity_id=identity_id,
                                              spec=spec, now=now, created=created)
        if session_id is None:
            raise InactiveUserError("account is not active")
        return session_id

    async def authenticate_session(
        self,
        *,
        session_digest: bytes,
        now: datetime,
        idle_ttl: timedelta,
        client_kinds: tuple[str, ...] = WEB,
    ) -> Principal | None:
        """The session whose digest this is, if it is of one of ``client_kinds`` (the browser
        cookie asks for ``web`` only, a bearer token for its own platform only) and still good."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    """
                    SELECT s.owner_id, s.id, u.display_name, u.email, s.csrf_digest,
                           s.expires_at, s.last_seen_at, s.revoked_at, u.status, u.deleted_at,
                           u.erase_after, s.client_kind, s.identity_id, s.authenticated_at,
                           i.subject, s.entry_pending
                    FROM public.sessions AS s
                    JOIN public.users AS u ON u.id = s.owner_id
                    LEFT JOIN public.external_identities AS i
                      ON i.owner_id = s.owner_id AND i.id = s.identity_id
                    WHERE s.session_digest = %s AND s.client_kind = ANY(%s)
                    """,
                    (session_digest, list(client_kinds)),
                )
            ).fetchone()
            if row is None:
                return None
            invalid = (
                row[7] is not None
                or row[5] <= now
                or row[6] <= now - idle_ttl
                # A reader whose deletion is pending still signs in, to keep the account or leave;
                # every other route refuses them (tenant/api.py ``_session``).
                or row[8] not in ("active", "deleting")
                or row[9] is not None
                # ADR 0055: a session whose way of signing in is gone (removed while the session
                # was being made) is no session: it would otherwise count as settled.
                or (row[12] is not None and row[14] is None)
            )
            # ADR 0053: a session made through a stopped method is refused on every request
            # (one that records no way of signing in was made through Google, before sessions
            # recorded it). Not revoked here: the runbook ends them, so a lifted stop revives
            # nothing an attacker may hold only once that is done.
            connection = "google-oauth2" if row[12] is None else connection_of(row[14] or "")
            if not invalid and connection in self.stopped_connections:
                return None
            if invalid:
                if row[7] is None:
                    await conn.execute(
                        "UPDATE public.sessions SET revoked_at = %s "
                        "WHERE owner_id = %s AND id = %s",
                        (now, row[0], row[1]),
                    )
                return None
            await conn.execute(
                "UPDATE public.sessions SET last_seen_at = %s WHERE owner_id = %s AND id = %s",
                (now, row[0], row[1]),
            )
            # ADR 0052: a session made through a new way of signing in may be on probation;
            # ADR 0057: never without the ceremony (a way joined before it was switched off
            # included).
            probation, probation_until, probation_method = (await probation_of(
                conn, owner_id=row[0], identity_id=row[12], now=now, days=self.probation_days)
                if self.link_ceremony else (False, None, None))
        return Principal(
            owner_id=row[0],
            session_id=row[1],
            display_name=row[2],
            email=row[3],
            csrf_digest=bytes(row[4]),
            expires_at=row[5],
            erase_after=row[10] if row[8] == "deleting" else None,
            client_kind=row[11],
            identity_id=row[12],
            authenticated_at=row[13],
            probation=probation,
            probation_until=probation_until,
            probation_method=probation_method,
            entry_pending=row[15],
        )

    async def session_ended_reason(
        self, *, session_digest: bytes, now: datetime, idle_ttl: timedelta,
        client_kinds: tuple[str, ...] = WEB,
    ) -> str | None:
        """ADR 0055: why the session whose digest this is no longer signs in, for its holder
        only (nobody without its token can name the digest): the cause recorded when it was
        ended (``signed_out_everywhere``, ``identity_removed``, ``link_revoked``,
        ``signed_out_remotely``, ``method_stopped``), if it was ended before it would have
        expired or idled out; ``method_stopped`` while its way of signing in is stopped; None
        for anything else (expiry, signing out, a deleted account, an unknown token)."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    """
                    SELECT s.revoked_at, s.ended_reason, s.expires_at, s.last_seen_at,
                           s.identity_id, i.subject, u.status, u.deleted_at
                    FROM public.sessions AS s
                    JOIN public.users AS u ON u.id = s.owner_id
                    LEFT JOIN public.external_identities AS i
                      ON i.owner_id = s.owner_id AND i.id = s.identity_id
                    WHERE s.session_digest = %s AND s.client_kind = ANY(%s)
                    """,
                    (session_digest, list(client_kinds)),
                )
            ).fetchone()
        if row is None:
            return None
        revoked_at, reason, expires_at, last_seen_at, identity_id, subject, status, deleted = row
        if revoked_at is not None:
            if reason is None or revoked_at >= expires_at \
                    or revoked_at >= last_seen_at + idle_ttl:
                return None
            return reason
        if expires_at <= now or last_seen_at <= now - idle_ttl \
                or status not in ("active", "deleting") or deleted is not None:
            return None
        connection = "google-oauth2" if identity_id is None else connection_of(subject or "")
        return "method_stopped" if connection in self.stopped_connections else None

    async def revoke_session(
        self, *, session_digest: bytes, now: datetime, client_kinds: tuple[str, ...] = WEB
    ) -> bool:
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                "UPDATE public.sessions SET revoked_at = %s WHERE session_digest = %s "
                "AND revoked_at IS NULL AND client_kind = ANY(%s) RETURNING owner_id,id",
                (now, session_digest, list(client_kinds)),
                )
            ).fetchone()
            if row is not None:
                await record_event_async(
                    conn,
                    owner_id=row[0],
                    actor_kind="owner",
                    action="session.logout",
                    target_kind="session",
                    target_id=row[1],
                    result="succeeded",
                )
            return row is not None

    async def record_native_nonce(
        self, *, nonce_digest: bytes, expires_at: datetime, now: datetime
    ) -> bool:
        """Record a native attempt's nonce as used (ADR 0047). False when it was used before: a
        replay. Called only after an ID token carrying the nonce has been verified, so rows exist
        only for real sign-ins; expired rows go in the same transaction."""
        async with await self._connect() as conn:
            await conn.execute(
                "DELETE FROM public.native_attempt_nonces WHERE expires_at <= %s", (now,)
            )
            row = await (
                await conn.execute(
                    "INSERT INTO public.native_attempt_nonces (nonce_digest, expires_at) "
                    "VALUES (%s, %s) ON CONFLICT (nonce_digest) DO NOTHING RETURNING 1",
                    (nonce_digest, expires_at),
                )
            ).fetchone()
        return row is not None

    async def create_pending_identity(
        self, *, digest: bytes, claims: IdentityClaims, now: datetime, expires_at: datetime,
        platform: str, device_id: uuid.UUID,
    ) -> None:
        """Hold a verified identity Mothli does not know for "create a new account" (kind
        ``create``; ADR 0047), bound to the platform and install that signed in. Expired rows go
        in the same transaction."""
        async with await self._connect() as conn:
            await conn.execute(
                "DELETE FROM public.pending_identities WHERE expires_at <= %s", (now,)
            )
            await conn.execute(
                """
                INSERT INTO public.pending_identities
                  (digest, kind, issuer, subject, email, email_verified, display_name,
                   platform, device_id, created_at, expires_at)
                VALUES (%s, 'create', %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    digest,
                    claims.issuer,
                    claims.subject,
                    claims.email,
                    claims.email_verified,
                    claims.display_name,
                    platform,
                    device_id,
                    now,
                    expires_at,
                ),
            )

    async def peek_confirm(self, *, digest: bytes, issuer: str, now: datetime) -> str | None:
        """The address a ``confirm`` ticket waits for a code to (ADR 0054), not taken."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT email FROM public.pending_identities WHERE digest = %s"
                " AND kind = 'confirm' AND issuer = %s AND expires_at > %s",
                (digest, issuer, now))).fetchone()
        return None if row is None else row[0]

    async def pending_sign_in(self, *, digest: bytes, kind: str, issuer: str,
                              now: datetime) -> dict | None:
        """What a held ``create`` or ``confirm`` ticket shows the web (its way and masked
        address), not taken."""
        from app.hosted.auth.ways import email_hint

        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT subject, email FROM public.pending_identities WHERE digest = %s"
                " AND kind = %s AND issuer = %s AND expires_at > %s",
                (digest, kind, issuer, now))).fetchone()
        if row is None:
            return None
        return {"method": method_of(row[0]), "email_hint": email_hint(row[1])}

    async def drop_held(self, *, digests: list[bytes]) -> None:
        async with await self._connect() as conn:
            await conn.execute("DELETE FROM public.pending_identities WHERE digest = ANY(%s)",
                               (digests,))

    async def consume_pending_create(
        self, *, digest: bytes, issuer: str, now: datetime
    ) -> PendingCreate | None:
        """Take a ``create`` row once: one atomic DELETE, so a ticket is never used twice. The
        caller compares the platform and install it returns with the request's."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    """
                    DELETE FROM public.pending_identities
                    WHERE digest = %s AND kind = 'create' AND issuer = %s AND expires_at > %s
                    RETURNING issuer, subject, email, email_verified, display_name, platform,
                              device_id
                    """,
                    (digest, issuer, now),
                )
            ).fetchone()
        if row is None:
            return None
        return PendingCreate(issuer=row[0], subject=row[1], email=row[2],
                             email_verified=row[3], display_name=row[4], platform=row[5],
                             device_id=row[6])

    async def request_deletion(self, *, owner_id: uuid.UUID, now: datetime,
                               operator: bool = False) -> datetime | None:
        """Mark an active account to be erased and sign it out on every device, in one
        transaction. The moment it will be erased, or None when it was not active. ``operator``:
        done by the operator at the reader's emailed request (ADR 0055), audited as such."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "UPDATE public.users SET status = 'deleting', erase_after = "
                    + ERASE_AFTER_SQL
                    + ", updated_at = %s "
                    "WHERE id = %s AND status = 'active' AND deleted_at IS NULL "
                    "RETURNING erase_after",
                    (now, owner_id),
                )
            ).fetchone()
            if row is None:
                return None
            await conn.execute(
                "UPDATE public.sessions SET revoked_at = %s "
                "WHERE owner_id = %s AND revoked_at IS NULL",
                (now, owner_id),
            )
            await record_event_async(
                conn,
                owner_id=owner_id,
                actor_kind="system" if operator else "owner",
                action="account.delete",
                target_kind="account",
                target_id=None,
                result="succeeded",
                reason_code="operator" if operator else None,
            )
        return row[0]

    async def account_profile(self, *, owner_id: uuid.UUID) -> tuple[str, str | None] | None:
        """The account's own name and address, as ``/api/auth/session`` shows them (ADR 0050:
        kept from its earliest way of signing in, not from whichever token signed in last)."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT display_name, email FROM public.users WHERE id = %s", (owner_id,)
                )
            ).fetchone()
        return None if row is None else (row[0], row[1])

    async def account_joined(self, *, owner_id: uuid.UUID) -> datetime | None:
        """When this reader's account was made, for their copy of their data; None once it is
        being erased."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT created_at FROM public.users WHERE id = %s AND deleted_at IS NULL",
                    (owner_id,),
                )
            ).fetchone()
        return None if row is None else row[0]

    async def restore_account(self, *, owner_id: uuid.UUID, operator: bool = False) -> bool:
        """Undo a pending deletion: an ordinary account again, everything as it was. False when
        there was nothing pending (or the erasure has already begun). ``operator``: done by the
        operator at the reader's emailed request (ADR 0055), audited as such."""
        async with await self._connect() as conn:
            row = await (
                await conn.execute(
                    "UPDATE public.users SET status = 'active', erase_after = NULL, "
                    "updated_at = now() "
                    "WHERE id = %s AND status = 'deleting' AND deleted_at IS NULL RETURNING id",
                    (owner_id,),
                )
            ).fetchone()
            if row is not None:
                await record_event_async(
                    conn,
                    owner_id=owner_id,
                    actor_kind="system" if operator else "owner",
                    action="account.restore",
                    target_kind="account",
                    target_id=None,
                    result="succeeded",
                    reason_code="operator" if operator else None,
                )
        return row is not None

