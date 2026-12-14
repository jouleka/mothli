"""Polar Standard Webhooks. A first subscription requires a server-issued checkout token.
Subsequent updates resolve by stored subscription. Event and plan changes commit together.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime

import psycopg
from fastapi import APIRouter, Request, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

_LOG = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])

# A subscription message is a few kilobytes; nothing larger is read.
_MAX_BODY = 256 * 1024
_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_EVENT_TYPE = re.compile(r"subscription\.[a-z_]{1,32}")
_PAID = frozenset({"active", "past_due"})
_PLAN_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 49))"
# The checkout token the server puts in a transaction's custom data (``subscribe.py``): 32 random
# bytes, URL-safe base64 without padding.
_CHECKOUT_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class Malformed(ValueError):
    """A Mothli message, correctly signed, that cannot be read: refused, nothing written."""


@dataclass(frozen=True)
class SubscriptionMessage:
    """A subscription about Mothli's prices, as a message brought it, or as Polar's API answered
    it (then ``event_id`` and ``event_type`` are None and ``occurred_at`` is the subscription's
    ``updated_at``)."""
    event_id: str | None
    event_type: str | None
    occurred_at: datetime
    subscription_id: str
    customer_id: str
    status: str
    period_ends_at: datetime | None
    ends_at: datetime | None
    named_reader: uuid.UUID | None
    price_id: str
    checkout: str | None = None


@dataclass(frozen=True)
class AdjustmentMessage:
    """An adjustment (a full or partial refund) about some subscription, as a message
    brought it; Mothli's only if the subscription and customer are ones Mothli stored."""
    event_id: str
    event_type: str
    occurred_at: datetime
    subscription_id: str
    customer_id: str
    ends_plan: bool


def checkout_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


def verify_signature(headers, body: bytes, secret: str, now: float) -> bool:
    """Standard Webhooks, for endpoints created since September 2026."""
    stamp = headers.get("webhook-timestamp", "")
    event = headers.get("webhook-id", "")
    if not re.fullmatch(r"[0-9]{1,12}", stamp) or abs(int(stamp) - now) > 300:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", event):
        return False
    try:
        key = base64.b64decode(secret.removeprefix("whsec_") + "==", altchars=b"-_")
    except ValueError:
        return False
    if len(key) < 16:
        return False
    digest = hmac.digest(key, f"{event}.{stamp}.".encode() + body, "sha256")
    expected = b"v1," + base64.b64encode(digest)
    return any(hmac.compare_digest(part.encode(), expected)
               for part in headers.get("webhook-signature", "").split())


def _time(value, *, optional: bool = False) -> datetime | None:
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise Malformed("a time is missing")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise Malformed("a time is not RFC 3339") from exc
    if parsed.tzinfo is None:
        raise Malformed("a time has no zone")
    return parsed


def _id(value, pattern: re.Pattern) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Malformed("an id is malformed")
    return value


def _named(custom_data) -> tuple[uuid.UUID | None, str | None]:
    """The reader and the checkout token the custom data names, each None when absent."""
    if not isinstance(custom_data, dict):
        return None, None
    try:
        reader = uuid.UUID(str(custom_data.get("mothli_reader")))
    except ValueError:
        reader = None
    token = custom_data.get("mothli_checkout")
    if not isinstance(token, str) or not _CHECKOUT_TOKEN.fullmatch(token):
        token = None
    return reader, token


def read_subscription(data: dict, prices: frozenset[str], *, event_id=None,
                      event_type=None) -> SubscriptionMessage | None:
    """Order by Polar's resource clock so a late delivery cannot undo a newer API read."""
    product = data.get("product_id")
    if not isinstance(product, str) or product not in prices:
        return None
    status = data.get("status")
    if status in ("incomplete", "incomplete_expired"):
        return None
    if status in ("unpaid", "trial_ended") or data.get("ended_at"):
        status = "canceled"
    if status not in ("active", "trialing", "past_due", "paused", "canceled"):
        raise Malformed("unexpected status")
    end = _time(data.get("current_period_end"), optional=status in ("canceled", "paused"))
    scheduled = _time(data.get("ends_at"), optional=True)
    if data.get("cancel_at_period_end") or data.get("pause_at_period_end"):
        scheduled = scheduled or end
    reader, token = _named(data.get("metadata"))
    return SubscriptionMessage(
        event_id, event_type, _time(data.get("modified_at") or data.get("created_at")),
        _id(data.get("id"), _ID), _id(data.get("customer_id"), _ID),
        status, end, scheduled, reader, product, token)


def read_refund(data: dict, event_id: str, stamp, products: frozenset[str]):
    if data.get("product_id") not in products or not data.get("subscription_id"):
        return None
    total, refunded = data.get("total_amount"), data.get("refunded_amount")
    if type(total) is not int or type(refunded) is not int:
        raise Malformed("missing refund totals")
    return AdjustmentMessage(event_id, "order.refunded", _time(stamp),
                             _id(data["subscription_id"], _ID), _id(data.get("customer_id"), _ID),
                             data.get("status") == "refunded" or refunded >= total > 0)


class _Repeat(Exception):
    """The message's id is already recorded: everything this transaction did is undone."""


def _outcome(row, message: SubscriptionMessage) -> str:
    """What to do with a message for an account whose plan row is ``row`` (or None)."""
    if row is None or row[0] is None:
        return "applied"
    stored, _status, applied_at, stored_live = row
    if message.occurred_at <= applied_at:
        return "older"
    if stored == message.subscription_id:
        return "applied"
    # Another subscription naming the same reader takes the place of theirs only once theirs is
    # no longer live (a new plan after a cancel, or after its scheduled end). While their own plan
    # is live, any other subscription, live or not, is recorded and changes nothing: one made by
    # someone else naming them cannot displace it, and cancelling that one cannot end theirs.
    if not stored_live:
        return "applied"
    return "other_subscription"


def _checkout_open(conn, reader: uuid.UUID, token: str | None) -> bool:
    """Whether ``token`` is a checkout the server made for ``reader`` and unused, however old (the
    transaction is set to ``reader``, so row-level security shows only theirs). ``expires_at`` is
    kept as a record and decides nothing: a payment made from Polar's late reminder email must
    still make its reader paying, and the token is unguessable, one reader's and used once."""
    if token is None:
        return False
    return conn.execute(
        "SELECT 1 FROM public.polar_checkouts WHERE owner_id=%s AND token_digest=%s"
        " AND used_at IS NULL FOR UPDATE",
        (reader, checkout_digest(token))).fetchone() is not None


def _apply(conn, message: SubscriptionMessage) -> tuple[str, uuid.UUID | None]:
    """Apply one subscription in the open transaction: the outcome and the account, or None."""
    reader = conn.execute("SELECT public.polar_reader(%s, %s::uuid)",
                          (message.subscription_id, message.named_reader)).fetchone()[0]
    if reader is None:
        return "no_account", None
    conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(reader),))
    conn.execute(_PLAN_LOCK, (reader,))
    row = conn.execute(
        "SELECT polar_subscription_id, polar_status, polar_occurred_at,"
        " polar_status IN ('active', 'trialing', 'past_due')"
        " AND (ends_at IS NULL OR now() < ends_at)"
        " FROM public.reader_plans WHERE owner_id=%s", (reader,)).fetchone()
    stored = row is not None and row[0] == message.subscription_id
    # A subscription Mothli has not stored is the named reader's only with their own checkout.
    if not stored and not _checkout_open(conn, reader, message.checkout):
        return "no_account", None
    outcome = _outcome(row, message)
    if outcome == "applied":
        conn.execute(
            """INSERT INTO public.reader_plans AS plan
                 (owner_id, polar_customer_id, polar_subscription_id, polar_status,
                  period_ends_at, ends_at, polar_occurred_at, first_paid_at, polar_price_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END, %s)
               ON CONFLICT (owner_id) DO UPDATE SET
                 polar_customer_id = EXCLUDED.polar_customer_id,
                 polar_subscription_id = EXCLUDED.polar_subscription_id,
                 polar_status = EXCLUDED.polar_status,
                 period_ends_at = EXCLUDED.period_ends_at,
                 -- A subscription refunded or charged back stays ended from that moment, whatever
                 -- Polar says of it later (migration 0044); a new subscription starts afresh.
                 ends_at = CASE WHEN plan.polar_subscription_id = EXCLUDED.polar_subscription_id
                                THEN LEAST(EXCLUDED.ends_at, plan.refunded_at)
                                ELSE EXCLUDED.ends_at END,
                 refunded_at = CASE
                   WHEN plan.polar_subscription_id = EXCLUDED.polar_subscription_id
                   THEN plan.refunded_at END,
                 polar_occurred_at = EXCLUDED.polar_occurred_at,
                 first_paid_at = COALESCE(plan.first_paid_at, EXCLUDED.first_paid_at),
                 polar_price_id = EXCLUDED.polar_price_id,
                 updated_at = now()""",
            (reader, message.customer_id, message.subscription_id, message.status,
             message.period_ends_at, message.ends_at, message.occurred_at,
             message.status in _PAID, message.price_id))
        if not stored:
            conn.execute("UPDATE public.polar_checkouts SET used_at = now()"
                         " WHERE owner_id=%s AND token_digest=%s",
                         (reader, checkout_digest(message.checkout)))
    return outcome, reader


def apply_message(dsn: str, message: SubscriptionMessage) -> str:
    """Apply one Mothli subscription on the billing role; the outcome. A message is recorded by
    its id ("repeat" when its id was already recorded: nothing is written then); a subscription
    read from Polar's API has no id and is applied the same way, unrecorded."""
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
            outcome, reader = _apply(conn, message)
            if message.event_id is not None:
                recorded = conn.execute(
                    """INSERT INTO public.polar_events
                         (event_id, event_type, occurred_at, owner_id, outcome)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT (event_id) DO NOTHING""",
                    (message.event_id, message.event_type, message.occurred_at, reader, outcome))
                if recorded.rowcount != 1:
                    raise _Repeat
    except _Repeat:
        return "repeat"
    return outcome


@dataclass(frozen=True)
class AdjustmentOutcome:
    """What an adjustment did: ``outcome`` (``not_ours``: nothing was recorded; ``repeat``,
    ``applied`` or ``unchanged``), the reader it was for, and whether the subscription is still
    to be cancelled at Polar (the plan ended by a refund, and Polar not yet saying cancelled)."""
    outcome: str
    reader: uuid.UUID | None = None
    cancel_due: bool = False


def _end_by_refund(conn, message: AdjustmentMessage) -> AdjustmentOutcome:
    """Apply one adjustment in the open transaction. It is Mothli's only when its subscription
    is the one stored for a reader, with the same customer; nothing is written otherwise."""
    reader = conn.execute("SELECT public.polar_reader(%s, NULL::uuid)",
                          (message.subscription_id,)).fetchone()[0]
    if reader is None:
        return AdjustmentOutcome("not_ours")
    conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(reader),))
    conn.execute(_PLAN_LOCK, (reader,))
    row = conn.execute(
        "SELECT polar_subscription_id, polar_customer_id, polar_status, refunded_at"
        " FROM public.reader_plans WHERE owner_id=%s", (reader,)).fetchone()
    if row is None or row[0] != message.subscription_id or row[1] != message.customer_id:
        return AdjustmentOutcome("not_ours")
    _sub, _customer, status, refunded_at = row
    outcome = "unchanged"
    if message.ends_plan and refunded_at is None:
        conn.execute("UPDATE public.reader_plans SET refunded_at = now(),"
                     " ends_at = LEAST(ends_at, now()), updated_at = now() WHERE owner_id=%s",
                     (reader,))
        outcome = "applied"
    ended = message.ends_plan or refunded_at is not None
    return AdjustmentOutcome(outcome, reader, ended and status != "canceled")


def apply_adjustment(dsn: str, message: AdjustmentMessage) -> AdjustmentOutcome:
    """Apply one adjustment on the billing role, recorded once by its id when it is Mothli's."""
    try:
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
            done = _end_by_refund(conn, message)
            if done.outcome == "not_ours":
                return done
            recorded = conn.execute(
                """INSERT INTO public.polar_events
                     (event_id, event_type, occurred_at, owner_id, outcome)
                   VALUES (%s, %s, %s, %s, %s) ON CONFLICT (event_id) DO NOTHING""",
                (message.event_id, message.event_type, message.occurred_at, done.reader,
                 done.outcome))
            if recorded.rowcount != 1:
                raise _Repeat
    except _Repeat:
        return AdjustmentOutcome("repeat")
    return done


def _cancel_refunded(request: Request, reader: uuid.UUID) -> BackgroundTask | None:
    """The cancel at Polar of a plan a refund ended, run after the answer is sent (Polar waits
    five seconds at most). Without an API key it cannot be made here: the operator is told."""
    settings = request.app.state.settings
    if settings.polar_api_key is None:
        _LOG.warning("a refunded plan could not be cancelled at Polar: no POLAR_API_KEY; "
                     "cancel it in Polar (runbook)")
        return None
    from app.hosted.subscribe import cancel_refunded, polar_api

    return BackgroundTask(cancel_refunded,
                          settings.hosted_billing_dsn.get_secret_value(), polar_api(request),
                          settings.polar_prices(), reader)


async def _raw_body(request: Request) -> bytes | None:
    """The body exactly as sent, or None past ``_MAX_BODY``."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY:
            return None
    return bytes(body)


@router.post("/polar", include_in_schema=False)
async def polar_message(request: Request) -> Response:
    settings = request.app.state.settings
    body = await _raw_body(request)
    if body is None:
        return Response(status_code=413)
    if not verify_signature(request.headers, body, settings.polar_webhook_secret.get_secret_value(),
                            time.time()):
        _LOG.warning("polar message refused: signature")
        return Response(status_code=403)
    event_id = request.headers["webhook-id"]
    prices = settings.polar_prices()
    dsn = settings.hosted_billing_dsn.get_secret_value()
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise Malformed("expected object")
        kind, data = payload.get("type"), payload["data"]
        if kind == "order.refunded":
            adjustment = read_refund(data, event_id, payload.get("timestamp"), prices)
            if adjustment is not None:
                done = await run_in_threadpool(apply_adjustment, dsn, adjustment)
                if done.outcome == "not_ours":
                    # A refund can arrive before the first subscription event. Ask for a retry.
                    return Response(status_code=503)
                task = _cancel_refunded(request, done.reader) if done.cancel_due else None
                return Response(status_code=200, background=task)
        elif isinstance(kind, str) and _EVENT_TYPE.fullmatch(kind):
            message = read_subscription(data, prices, event_id=event_id, event_type=kind)
            if message is not None:
                await run_in_threadpool(apply_message, dsn, message)
    except (TypeError, ValueError, RecursionError):
        _LOG.warning("polar message refused: malformed")
        return Response(status_code=400)
    return Response(status_code=200)
