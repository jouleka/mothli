"""Content-free hosted security audit events and operator retention tooling."""

from __future__ import annotations

import argparse
import os
import re
import uuid
from datetime import UTC, datetime

import psycopg
from psycopg.rows import dict_row

_ACTOR_KINDS = frozenset({"owner", "worker", "system"})
_RESULTS = frozenset({"succeeded", "denied", "failed"})
_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,31}$")
_TARGET_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# Any new application log site is a security-policy change and must update the static gate. Runtime
# events use this fixed vocabulary; request bodies, headers, exception strings, filenames, prompts,
# model payloads, and source text are never logging arguments.
APPROVED_SECURITY_LOG_MESSAGES = frozenset(
    {
        "hosted runtime shutdown timed out with %d active operations",
        # ADR 0045 step 8: the public pages' HTML (app/hosted/public_pages.py).
        "public pages not written out: the built file is missing or not as expected",
        "public pages show no prices: the server's figures disagree with the app's",
        "source object compensation failed after metadata transaction error",
        # ADR 0045 step 3: a message to Paddle's route refused (app/hosted/billing.py).
        "paddle message refused: signature",
        "paddle message refused: malformed",
        # ADR 0045 step 4: a call to Paddle's API that failed (app/hosted/paddle_api.py).
        "paddle call failed: timeout",
        "paddle call failed: unreachable",
        "paddle call failed: server",
        "paddle call failed: unreadable",
        "paddle call refused",
        # Paddle refused PADDLE_CHECKOUT_URL: its domain is not approved yet.
        "paddle refused the checkout address: approve the domain of PADDLE_CHECKOUT_URL in "
        "Paddle under Website approval",
        # ADR 0045 step 7: the cancel owed to a reader who asked to delete their account
        # (app/hosted/subscribe.py), and an account the purge holds while its plan still renews
        # (app/hosted/purge.py). Neither names anyone.
        "an owed cancel could not be applied: the regular check tries again",
        "paddle refused an owed cancel while a renewal is under way: the regular check tries "
        "again; if that renewal was charged, refund it (runbook)",
        "purge held an account whose Paddle plan still renews: it is not erased until Paddle "
        "confirms the cancel (the regular check asks for it hourly); see the runbook, "
        "'Deleting an account while paying'",
        # Migration 0044: the immediate cancel at Paddle of a plan a refund or a chargeback ended
        # (app/hosted/billing.py, app/hosted/subscribe.py). None names anyone.
        "a refunded plan could not be cancelled at Paddle: no PADDLE_API_KEY; cancel it in "
        "Paddle (runbook)",
        "a refunded plan could not be cancelled at Paddle: the regular check tries again",
        "paddle refused to cancel a refunded plan while a renewal is under way: the regular check "
        "tries again; if that renewal was charged, refund it (runbook)",
        "paddle refused to cancel a refunded plan: the regular check tries again",
        # ADR 0058: the plan bought in the apps (app/hosted/apple_store.py, google_play.py,
        # store_purchases.py). For the operator: never a purchase token, a transaction id, an
        # account or anything a store answered.
        "an App Store signed payload did not verify; nothing was decided",
        "the App Store refused Mothli's own credentials: check the APPLE_IAP_ settings (runbook)",
        "the App Store's production address refused Mothli's credentials (its sandbox did not): "
        "expected until the app's first release, otherwise check the APPLE_IAP_ settings (runbook)",
        "Google refused Mothli's service account: check GOOGLE_PLAY_CREDENTIALS_PATH (runbook)",
        "the Play Developer API refused Mothli's service account: check its permissions in "
        "Play Console (runbook)",
        "a store subscription could not be asked about again; the plan is answered from what "
        "is stored",
        "a store purchase could not be recorded; the app sends it again",
        # A return from the sign-in service that could not become a session
        # (app/hosted/auth/api.py ``_RETURN_FAILED``): the stage only, never who or which values.
        "sign-in return failed: no state or cookie",
        "sign-in return failed: attempt missing or expired",
        "sign-in return failed: provider said error access_denied",
        "sign-in return failed: provider said error login_required",
        "sign-in return failed: provider said error consent_required",
        "sign-in return failed: provider said error interaction_required",
        "sign-in return failed: provider said error server_error",
        "sign-in return failed: provider said error temporarily_unavailable",
        "sign-in return failed: provider said error other",
        "sign-in return failed: no code",
        "sign-in return failed: exchange or validation failed",
        "sign-in return failed: account inactive",
        # ADR 0050: a way of signing in this server does not accept (yet).
        "sign-in return failed: method closed",
        # ADR 0051: a fresh sign-in or an added way returned to another session or account.
        "sign-in return failed: session changed",
        "sign-in return failed: step-up for another account",
        "sign-in start refused: adding a way to sign in not allowed",
        # The sign-in service could not be reached to start a sign-in (the same table).
        "sign-in start failed: provider unreachable",
        # A refused native sign-in (app/hosted/auth/native.py ``_NATIVE_FAILED``, ADR 0047): the
        # stage only, never a token, nonce, attempt, ticket, subject or address.
        "native sign-in refused: client header",
        "native sign-in refused: request body",
        "native sign-in refused: attempt",
        "native sign-in refused: id token",
        "native sign-in refused: nonce already used",
        "native sign-in refused: create ticket",
        "native sign-in refused: account inactive",
        "native sign-in refused: method closed",
        # ADR 0051: a way of signing in an app proved that could not be held for confirmation
        # (app/hosted/auth/identities.py ``_VERIFY_FAILED``): the stage only.
        "adding a way to sign in refused: attempt",
        "adding a way to sign in refused: id token",
        "adding a way to sign in refused: nonce already used",
    }
)


def _event_values(
    *,
    owner_id: uuid.UUID,
    actor_kind: str,
    action: str,
    target_kind: str,
    target_id: uuid.UUID | None,
    result: str,
    reason_code: str | None = None,
    request_id: uuid.UUID | None = None,
) -> tuple:
    if not isinstance(owner_id, uuid.UUID):
        raise TypeError("audit owner must be a UUID")
    if actor_kind not in _ACTOR_KINDS:
        raise ValueError("audit actor kind is not reviewed")
    if _ACTION_RE.fullmatch(action) is None:
        raise ValueError("audit action must use the reviewed content-free format")
    if _TARGET_RE.fullmatch(target_kind) is None:
        raise ValueError("audit target kind must use the reviewed content-free format")
    if target_id is not None and not isinstance(target_id, uuid.UUID):
        raise TypeError("audit target id must be a UUID")
    if result not in _RESULTS:
        raise ValueError("audit result is not reviewed")
    if reason_code is not None and _REASON_RE.fullmatch(reason_code) is None:
        raise ValueError("audit reason code is not reviewed")
    if request_id is not None and not isinstance(request_id, uuid.UUID):
        raise TypeError("audit request id must be a UUID")
    metadata = {} if reason_code is None else {"reason_code": reason_code}
    return (
        owner_id,
        uuid.uuid4(),
        actor_kind,
        action,
        target_kind,
        target_id,
        result,
        request_id,
        psycopg.types.json.Jsonb(metadata),
    )


async def record_event_async(conn, **values) -> None:
    await conn.execute(
        """
        INSERT INTO public.audit_events
          (owner_id,id,actor_kind,action,target_kind,target_id,result,request_id,metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        _event_values(**values),
    )


def record_event(conn, **values) -> None:
    conn.execute(
        """
        INSERT INTO public.audit_events
          (owner_id,id,actor_kind,action,target_kind,target_id,result,request_id,metadata)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """,
        _event_values(**values),
    )


def inspect_events(
    dsn: str,
    *,
    owner_id: uuid.UUID | None = None,
    since: datetime | None = None,
    limit: int = 100,
) -> list[dict]:
    """Return opaque identifiers and closed audit vocabulary; never content or credentials."""
    if limit < 1 or limit > 1_000:
        raise ValueError("audit inspection limit must be between 1 and 1000")
    clauses: list[str] = []
    parameters: list[object] = []
    if owner_id is not None:
        clauses.append("owner_id=%s")
        parameters.append(owner_id)
    if since is not None:
        if since.tzinfo is None:
            raise ValueError("audit inspection timestamp must be timezone-aware")
        clauses.append("occurred_at>=%s")
        parameters.append(since)
    predicate = " WHERE " + " AND ".join(clauses) if clauses else ""
    parameters.append(limit)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        rows = conn.execute(
            """
            SELECT owner_id,id,actor_kind,action,target_kind,target_id,result,
                   metadata->>'reason_code' AS reason_code,occurred_at
            FROM public.audit_events
            """
            + predicate
            + " ORDER BY occurred_at DESC,owner_id,id LIMIT %s",
            parameters,
        ).fetchall()
    return [
        {
            key: value.isoformat() if hasattr(value, "isoformat") else str(value)
            if isinstance(value, uuid.UUID)
            else value
            for key, value in row.items()
        }
        for row in rows
    ]


def purge_events(dsn: str, *, before: datetime) -> int:
    if before.tzinfo is None:
        raise ValueError("audit retention timestamp must be timezone-aware")
    with psycopg.connect(dsn) as conn:
        cursor = conn.execute("DELETE FROM public.audit_events WHERE occurred_at < %s", (before,))
        return cursor.rowcount


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("timestamp must include a timezone")
    return parsed.astimezone(UTC)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect or expire content-free security audit events")
    parser.add_argument("--dsn-env", default="HOSTED_AUDIT_DSN")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show")
    show.add_argument("--owner", type=uuid.UUID)
    show.add_argument("--since", type=_timestamp)
    show.add_argument("--limit", type=int, default=100)
    purge = commands.add_parser("purge")
    purge.add_argument("--before", type=_timestamp, required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get(args.dsn_env)
    if not dsn:
        parser.error(f"environment variable {args.dsn_env!r} is not set")
    if args.command == "show":
        import json

        print(json.dumps(inspect_events(dsn, owner_id=args.owner, since=args.since, limit=args.limit)))
    else:
        print(purge_events(dsn, before=args.before))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
