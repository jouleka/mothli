"""The operator's commands for ways of signing in (ADR 0055; runbook 4l).

Run as the ``identity_ops`` role, in its own one-shot container (it bypasses row-level security to
see every account's links, and holds nothing else; ``HOSTED_IDENTITY_OPS_DSN``):

    docker compose -f deploy/compose.yaml run --rm identity-ops \\
        python -m app.hosted.identities auto-links --since 2026-12-20T00:00Z \\
        [--connection email|apple] [--client web|ios|android] [--include-confirmed] [--revoke]
    ... python -m app.hosted.identities sweep-pending        (hourly, from the crontab)
    ... python -m app.hosted.identities last-sweep

``auto-links`` lists the ways of signing in linked automatically since a time, oldest first, one
JSON object a line: owner id, identity id, connection, client, when, and state (``pending``:
waiting for "Welcome back"; ``young``: accepted, not yet confirmed; ``confirmed``). Never an
address. With ``--revoke`` each one listed is removed: its sessions end (their holders are told
``link_revoked``), ``identity.unlink`` with ``operator`` pairs with its ``identity.link`` by the
identity's id, and the owner is told in the app. Confirmed ones are listed, and removed, only with
``--include-confirmed``.

``sweep-pending`` removes every link nobody accepted within its 15 minutes exactly as a sign-in or
the owner's session load would (ADR 0054), deletes the per-address cap's records older than a
day, and records when it ran and what it did; it prints ``removed N, pruned N``. ``last-sweep``
prints that record.

Run in the web container, with the web process's own roles and settings, so they do exactly what
the reader's own routes do (``app/hosted/auth/challenges.py``):

    docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.identities \\
        request-deletion --owner ID --challenge
    docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.identities \\
        request-deletion --owner ID --confirm --authserv-id mx.google.com < reply.eml
    ... restore --owner ID --challenge | --confirm --authserv-id ... < reply.eml
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import psycopg

from app.hosted.audit import record_event_async
from app.hosted.auth.addresses import METHOD_CONNECTIONS, method_of

# ADR 0055: exactly what the identity_ops role holds (scripts/hosted_roles.py grants these and
# its verify step runs ``check_runtime_role``). Beyond the design's list: SELECT on
# identity_notices and UPDATE of when one was answered, to answer the notice that asked about a
# way it removes; SELECT and DELETE on the cap's records, to delete day-old ones; its own record
# of the sweep. UPDATE on sessions and notices is of the columns it writes only, so it can end a
# session but never bring one back or change what it is.
IDENTITY_OPS_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "external_identities": frozenset({"SELECT", "DELETE"}),
    "sessions": frozenset({"SELECT"}),
    "users": frozenset({"SELECT"}),
    "audit_events": frozenset({"INSERT"}),
    "identity_notices": frozenset({"SELECT", "INSERT"}),
    "address_link_events": frozenset({"SELECT", "DELETE"}),
    "identity_sweep": frozenset({"SELECT", "INSERT", "UPDATE"}),
}
IDENTITY_OPS_COLUMN_UPDATES: dict[str, frozenset[str]] = {
    "sessions": frozenset({"revoked_at", "ended_reason"}),
    "identity_notices": frozenset({"acknowledged_at"}),
}
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
CLIENTS = ("web", "ios", "android")
LINK_CONNECTIONS = ("email", "apple", "google")


class IdentityOpsConfigurationError(RuntimeError):
    pass


def _state(accepted_at, confirmed_at) -> str:
    if confirmed_at is not None:
        return "confirmed"
    return "pending" if accepted_at is None else "young"


class IdentityOps:
    """The ``identity_ops`` role's work: listing and removing automatic links, and the sweep."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    async def _connect(self) -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(self._dsn)

    def check_runtime_role(self) -> None:
        """A non-superuser that bypasses row security (it works across accounts), inherits
        nothing, and holds exactly its privileges, on no other table."""
        with psycopg.connect(self._dsn) as conn:
            role = conn.execute(
                """
                SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication,
                       rolinherit,
                       EXISTS (SELECT 1 FROM pg_auth_members WHERE member = role_row.oid)
                FROM pg_roles AS role_row WHERE rolname = current_user
                """).fetchone()
            if role is None or role[0] or not role[1] or any(role[2:]):
                raise IdentityOpsConfigurationError(
                    "HOSTED_IDENTITY_OPS_DSN must use an isolated non-superuser BYPASSRLS role")
            held = conn.execute(
                """
                SELECT table_class.relname,
                       ARRAY(SELECT privilege FROM unnest(%s::text[]) AS privilege
                             WHERE has_table_privilege(current_user, table_class.oid, privilege))
                FROM pg_class AS table_class
                JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
                WHERE namespace.nspname = 'public' AND table_class.relkind IN ('r', 'p')
                """, (list(_ALL),)).fetchall()
            updatable = conn.execute(
                """
                SELECT table_class.relname, attribute.attname
                FROM pg_attribute AS attribute
                JOIN pg_class AS table_class ON table_class.oid = attribute.attrelid
                JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
                WHERE namespace.nspname = 'public' AND table_class.relkind IN ('r', 'p')
                  AND attribute.attnum > 0 AND NOT attribute.attisdropped
                  AND has_column_privilege(current_user, attribute.attrelid, attribute.attnum,
                                           'UPDATE')
                """).fetchall()
        actual = {table: frozenset(privileges) for table, privileges in held if privileges}
        columns: dict[str, frozenset[str]] = {}
        for table, column in updatable:
            columns[table] = columns.get(table, frozenset()) | {column}
        # Its own sweep record it updates whole (a table-wide UPDATE shows on every column).
        columns.pop("identity_sweep", None)
        if actual != IDENTITY_OPS_TABLE_PRIVILEGES or columns != IDENTITY_OPS_COLUMN_UPDATES:
            raise IdentityOpsConfigurationError(
                "the identity_ops role's privileges are not exactly its reviewed list")

    # ---- automatic links -------------------------------------------------------------------

    async def auto_links(self, *, since: datetime, connection: str | None = None,
                         client: str | None = None,
                         include_confirmed: bool = False) -> list[dict]:
        """The ways of signing in linked automatically (or by a fresh code) since ``since``,
        oldest first; never an address. ``client`` is the kind of the first session made
        through the way, which is the link's own."""
        clauses = ["e.linked_via IN ('auto', 'confirmed_code')", "e.linked_at >= %s"]
        values: list = [since]
        if connection is not None:
            clauses.append("split_part(e.subject, '|', 1) = %s")
            values.append(METHOD_CONNECTIONS[connection])
        if not include_confirmed:
            # ADR 0057: a link settled at once (no ceremony: confirmed in the very moment it was
            # made, which the ceremony's own "Yes, this was me" never is) was confirmed by
            # nobody, so it is listed as an unconfirmed one is.
            clauses.append("(e.confirmed_at IS NULL OR e.confirmed_at = e.linked_at)")
        async with await self._connect() as conn:
            rows = await (await conn.execute(
                "SELECT e.owner_id, e.id, e.subject, e.linked_at, e.accepted_at, e.confirmed_at,"
                " (SELECT s.client_kind FROM public.sessions AS s WHERE s.owner_id = e.owner_id"
                "   AND s.identity_id = e.id ORDER BY s.created_at, s.id LIMIT 1)"
                " FROM public.external_identities AS e WHERE " + " AND ".join(clauses)
                + " ORDER BY e.linked_at, e.id", values)).fetchall()
        found = [{"owner_id": str(row[0]), "identity_id": str(row[1]),
                  "connection": method_of(row[2]) or "other", "client": row[6],
                  "linked_at": row[3].astimezone(UTC).isoformat(),
                  "state": _state(row[4], row[5])} for row in rows]
        return [item for item in found if client is None or item["client"] == client]

    async def revoke(self, *, owner_id: uuid.UUID, identity_id: uuid.UUID,
                     now: datetime) -> dict | None:
        """Remove one automatic link in an incident: the identity goes, its sessions end with
        ``link_revoked``, the notice that asked about it is answered, ``identity.unlink`` with
        ``operator``, and the owner is told. None when it is already gone. Whether the account
        is left with no way of signing in at all (support then helps its reader)."""
        from app.hosted.auth.ways import _notice, email_hint

        async with await self._connect() as conn:
            row = await (await conn.execute(
                "DELETE FROM public.external_identities WHERE owner_id = %s AND id = %s"
                " AND linked_via IN ('auto', 'confirmed_code') RETURNING subject, email",
                (owner_id, identity_id))).fetchone()
            if row is None:
                return None
            subject, email = row
            ended = (await conn.execute(
                "UPDATE public.sessions SET revoked_at = %s, ended_reason = 'link_revoked'"
                " WHERE owner_id = %s AND identity_id = %s AND revoked_at IS NULL",
                (now, owner_id, identity_id))).rowcount
            await conn.execute(
                "UPDATE public.identity_notices SET acknowledged_at = %s WHERE owner_id = %s"
                " AND identity_id = %s AND acknowledged_at IS NULL", (now, owner_id, identity_id))
            await record_event_async(
                conn, owner_id=owner_id, actor_kind="system", action="identity.unlink",
                target_kind="identity", target_id=identity_id, result="succeeded",
                reason_code="operator")
            await _notice(conn, owner_id=owner_id, kind="identity_removed",
                          provider=method_of(subject) or "other", client_kind=None, now=now,
                          made_by_session=None, identity_id=identity_id, reason="operator",
                          email_hint=email_hint(email))
            left = (await (await conn.execute(
                "SELECT count(*) FROM public.external_identities WHERE owner_id = %s",
                (owner_id,))).fetchone())[0]
        return {"sessions_ended": ended, "left_without_a_way": left == 0}

    # ---- the hourly sweep ----------------------------------------------------------------------

    async def sweep(self, *, now: datetime) -> tuple[int, int]:
        """Links nobody accepted in time removed, day-old cap records deleted, and the run
        recorded; (removed, pruned)."""
        from app.hosted.auth.linking import remove_expired

        async with await self._connect() as conn:
            removed = await remove_expired(conn, now=now, lock=False)
            pruned = (await conn.execute(
                "DELETE FROM public.address_link_events WHERE linked_at <= %s",
                (now - timedelta(days=1),))).rowcount
            await conn.execute(
                "INSERT INTO public.identity_sweep (singleton, last_ran_at, removed, pruned)"
                " VALUES (true, %s, %s, %s) ON CONFLICT (singleton) DO UPDATE SET"
                " last_ran_at = excluded.last_ran_at, removed = excluded.removed,"
                " pruned = excluded.pruned", (now, removed, pruned))
        return removed, pruned

    async def last_sweep(self) -> dict | None:
        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT last_ran_at, removed, pruned FROM public.identity_sweep")).fetchone()
        return None if row is None else {
            "last_ran_at": row[0].astimezone(UTC).isoformat(), "removed": row[1],
            "pruned": row[2]}


# ---- in the web container: deleting or restoring at the reader's emailed request ---------------


def web_state(settings=None):
    """The web process's settings and repositories, as its routes have them."""
    from types import SimpleNamespace

    from app.config import Settings
    from app.hosted.auth.repository import PostgresAuthRepository
    from app.hosted.tenant.repository import PostgresTenantRepository

    settings = settings or Settings()
    return SimpleNamespace(
        settings=settings,
        auth_repository=PostgresAuthRepository(
            settings.hosted_auth_dsn.get_secret_value(),
            # ADR 0057: in the mode the web runs in.
            link_ceremony=settings.link_ceremony == "on"),
        tenant_repository=PostgresTenantRepository(settings.hosted_tenant_dsn.get_secret_value()),
    )


async def send_challenge(state, mailer, *, owner_id: uuid.UUID, purpose: str,
                         now: datetime) -> tuple[str, list[str], datetime | None]:
    """Email a code for ``purpose`` (``delete``, ``restore``) to the account's addresses.
    (outcome, the masked addresses it went to, when it expires): ``sent``, or ``no_account``,
    ``not_active`` / ``not_deleting`` (nothing to do for that purpose), ``no_address``,
    ``no_reply_to`` (OPERATOR_CONTACT_EMAIL unset), ``not_sent`` (the mail failed: nothing is
    kept)."""
    from app.hosted.auth.challenges import address_digest, challenge_mail, code_digest, new_code
    from app.hosted.auth.ways import email_hint
    from app.hosted.mail import MailUnavailable

    repository = state.auth_repository
    account = await repository.account_state(owner_id=owner_id)
    if account is None:
        return "no_account", [], None
    if purpose == "delete" and account[0] != "active":
        return "not_active", [], None
    if purpose == "restore" and account[0] != "deleting":
        return "not_deleting", [], None
    reply_to = state.settings.operator_contact_email
    if not reply_to:
        return "no_reply_to", [], None
    addresses, more = await repository.deliverable_addresses(
        owner_id=owner_id, stopped=state.settings.stopped_connections())
    if not addresses:
        return "no_address", [], None
    code = new_code()
    expires_at = now + timedelta(hours=72)
    sent: list[str] = []
    for address in addresses:
        try:
            mailer.send(challenge_mail(purpose, to=address, code=code, expires_at=expires_at,
                                       reply_to=reply_to))
        except MailUnavailable:
            continue
        sent.append(address)
    if not sent:
        return "not_sent", [], None
    expires_at = await repository.store_challenge(
        owner_id=owner_id, purpose=purpose, digest=code_digest(code),
        sent_to=[address_digest(address) for address in sent], now=now)
    hints = [email_hint(address) for address in sent]
    if more:
        hints.append(f"and {more} more not mailed (ten at most)")
    return "sent", hints, expires_at


async def confirm_challenge(state, *, owner_id: uuid.UUID, purpose: str, raw: bytes,
                            authserv_id: str, now: datetime) -> tuple[str, list[str], object]:
    """Check the saved reply and, when it proves the request, do it through the reader's own
    code path. (outcome, problems, erase_after or None): ``deleted`` / ``restored``; or
    ``refused`` with the reply's problems, ``none``, ``expired``, ``sender``, ``code``;
    ``not_active`` / ``not_deleting`` / ``busy`` (nothing happened, the code still holds)."""
    from app.hosted.auth.account import AccountBusy, delete_owner_account
    from app.hosted.auth.challenges import read_reply
    from app.hosted.tenant.models import OwnerId

    repository = state.auth_repository
    reply = read_reply(raw, authserv_id=authserv_id)
    outcome = await repository.check_challenge(owner_id=owner_id, purpose=purpose, reply=reply,
                                               now=now)
    if outcome != "ok":
        return ("refused" if outcome == "reply" else outcome), list(reply.problems), None
    if purpose == "delete":
        try:
            erase_after = await delete_owner_account(state, OwnerId(owner_id), now=now,
                                                     operator=True)
        except AccountBusy:
            return "busy", [], None
        if erase_after is None:
            return "not_active", [], None
        await repository.spend_challenge(owner_id=owner_id, purpose=purpose)
        return "deleted", [], erase_after
    if not await repository.restore_account(owner_id=owner_id, operator=True):
        return "not_deleting", [], None
    await repository.spend_challenge(owner_id=owner_id, purpose=purpose)
    return "restored", [], None


# ---- the command line -------------------------------------------------------------------------

_SAID = {
    "no_account": "no such account",
    "not_active": "the account is not an ordinary one (already waiting to be deleted, or "
                  "suspended): nothing to delete",
    "not_deleting": "the account is not waiting to be deleted: nothing to restore",
    "no_reply_to": "OPERATOR_CONTACT_EMAIL is not set: the reader would have nowhere to reply",
    "no_address": "none of the account's ways of signing in has an address that may decide "
                  "for it (a strong address of a confirmed way whose method is not stopped): "
                  "nothing was sent; see runbook 4l, \"No address may decide\"",
    "not_sent": "the email could not be sent (is the notices mail account set? "
                "IDENTITY_MAIL_FROM, IDENTITY_MAIL_API_KEY); nothing was kept",
    "none": "no code is waiting for this account (send one with --challenge)",
    "expired": "the code has expired: send a new one with --challenge",
    "sender": "the reply is not from an address the code was sent to",
    "code": "the reply does not quote the code that was sent",
    "busy": "the database was busy and nothing happened: run it again",
}


def _since(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("give the time with its zone, e.g. 2026-12-20T00:00Z")
    return parsed


def _dsn(parser, name: str = "HOSTED_IDENTITY_OPS_DSN") -> str:
    dsn = os.environ.get(name)
    if not dsn:
        parser.error(f"environment variable {name!r} is not set (run it in the identity-ops "
                     "container)")
    return dsn


def main(argv: list[str] | None = None, *, mailer=None, state=None, now=None,
         stdin=None) -> int:
    parser = argparse.ArgumentParser(description="Ways of signing in: the operator's commands")
    commands = parser.add_subparsers(dest="command", required=True)
    links = commands.add_parser("auto-links", help="list (and remove) automatic links")
    links.add_argument("--since", type=_since, required=True)
    links.add_argument("--connection", choices=LINK_CONNECTIONS)
    links.add_argument("--client", choices=CLIENTS)
    links.add_argument("--include-confirmed", action="store_true")
    links.add_argument("--revoke", action="store_true")
    commands.add_parser("sweep-pending", help="remove links nobody accepted (hourly)")
    commands.add_parser("last-sweep", help="when the sweep last ran")
    for name in ("request-deletion", "restore"):
        command = commands.add_parser(name)
        command.add_argument("--owner", type=uuid.UUID, required=True)
        step = command.add_mutually_exclusive_group(required=True)
        step.add_argument("--challenge", action="store_true")
        step.add_argument("--confirm", action="store_true")
        command.add_argument("--authserv-id",
                             help="with --confirm: the name your own mail provider writes first "
                                  "in Authentication-Results (runbook 4l)")
        command.add_argument("--reply", default="-",
                             help="with --confirm: the saved reply, whole (default: stdin)")
    args = parser.parse_args(argv)
    now = now or datetime.now(UTC)

    if args.command in ("auto-links", "sweep-pending", "last-sweep"):
        ops = IdentityOps(_dsn(parser))
        try:
            ops.check_runtime_role()
        except IdentityOpsConfigurationError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        if args.command == "sweep-pending":
            removed, pruned = asyncio.run(ops.sweep(now=now))
            print(f"removed {removed}, pruned {pruned}", flush=True)
            return 0
        if args.command == "last-sweep":
            last = asyncio.run(ops.last_sweep())
            print(json.dumps(last) if last else "the sweep has never run", flush=True)
            return 0
        found = asyncio.run(ops.auto_links(since=args.since, connection=args.connection,
                                           client=args.client,
                                           include_confirmed=args.include_confirmed))
        revoked = 0
        for item in found:
            if args.revoke:
                done = asyncio.run(ops.revoke(owner_id=uuid.UUID(item["owner_id"]),
                                              identity_id=uuid.UUID(item["identity_id"]),
                                              now=now))
                item["revoked"] = done is not None
                if done is not None:
                    revoked += 1
                    item.update(done)
            print(json.dumps(item), flush=True)
        print(f"listed {len(found)}" + (f", revoked {revoked}" if args.revoke else ""),
              flush=True)
        return 0

    purpose = "delete" if args.command == "request-deletion" else "restore"
    state = state or web_state()
    if args.challenge:
        if mailer is None:
            from app.hosted.mail import notice_mailer

            mailer = notice_mailer(state.settings)
        outcome, hints, expires_at = asyncio.run(send_challenge(
            state, mailer, owner_id=args.owner, purpose=purpose, now=now))
        if outcome != "sent":
            print(f"refused: {_SAID[outcome]}", file=sys.stderr)
            return 2
        print(f"code sent to: {', '.join(hints)}; it works until "
              f"{expires_at.astimezone(UTC).isoformat()}", flush=True)
        return 0
    if not args.authserv_id:
        parser.error("--confirm needs --authserv-id (runbook 4l)")
    if args.reply == "-":
        raw = (stdin or sys.stdin.buffer).read()
    else:
        with open(args.reply, "rb") as handle:
            raw = handle.read()
    outcome, problems, erase_after = asyncio.run(confirm_challenge(
        state, owner_id=args.owner, purpose=purpose, raw=raw, authserv_id=args.authserv_id,
        now=now))
    if outcome == "deleted":
        print(f"deleted: the account will be erased after "
              f"{erase_after.astimezone(UTC).isoformat()}", flush=True)
        return 0
    if outcome == "restored":
        print("restored: an ordinary account again", flush=True)
        return 0
    if outcome == "refused":
        for problem in problems:
            print(f"refused: {problem}", file=sys.stderr)
    else:
        print(f"refused: {_SAID[outcome]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
