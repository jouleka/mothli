"""A signed-in reader's plan through Paddle (ADR 0045 sections 6 and 7, step 4, the server half).

``GET /api/billing/plan`` says where the reader stands, for the account sheet, with ``manage``
(whether the four routes below exist here) and ``checkout`` (``checkout_setup``: what the plan
sheet's Paddle.js needs, public by design, or null where no checkout can open). Four routes act on
the reader's own plan, each signed in with the CSRF token, each only for the session's reader
(no route takes an account, a subscription or a customer id from the browser), and each writing
only through the billing role:

- ``POST /api/billing/checkout`` ``{"plan": "monthly" | "yearly"}``: keeps the digest of a fresh
  checkout token for the reader (``paddle_checkouts``; it binds until used, however old), then
  creates the Paddle
  transaction for the plan's current price (the first id in its setting) with custom data naming
  the reader and that token, and answers ``{"transaction_id": "txn_..."}`` for Paddle.js
  to open checkout with. Refused while the reader has a live Paddle plan, and, after a refund
  ended their plan, until Paddle has cancelled that subscription (asked first). A gifted reader may
  subscribe: the gift still wins while it lasts, and the plan pays from the day it starts.
- ``POST /api/billing/cancel``: schedules the cancel at the end of the period paid for.
- ``POST /api/billing/keep``: removes that scheduled cancel, and any cancel owed since the reader
  asked to delete their account.
- ``POST /api/billing/portal``: a customer portal session for the reader's own customer and
  subscription; answers ``{"url": ...}``. The link is never stored and never logged.

And two reads: ``GET /api/billing/payment-link`` (public): Paddle's environment and the public
client token, for Mothli's payment-link page, which a visitor may open signed out; and
``GET /api/billing/ending`` (signed in, open to a reader waiting to be erased too): whether the
reader's plan won't renew, and the day it is paid for until, for the waiting screen.

The same plan is also bought in the apps (ADR 0058, ``app/hosted/store_purchases.py``): the plan
says who pays (``paid_by``), lists every live paid source, and a store
subscription whose payment is being retried (``sources``), gives an app what its
store sells and the account's binding token (``store``), and offers the web no checkout while a
store plan is live; the checkout route refuses the same reader.

Asking to delete the account (ADR 0045 step 7, ``auth/account.py``) marks the cancel owed
(``owe_cancel``) and then asks for it through ``change``, the code "Cancel my plan" runs. The mark
is what guarantees it: whatever Paddle answers then, the regular check (``paddle_check.py``) asks
again every hour while the plan is live with no scheduled end, until Paddle's answer brings one.

Cancel and keep apply Paddle's answer at once, through the same code as a message
(``billing.apply_message``: newer only, Mothli's prices only), and answer the plan as ``GET``
does. Paddle unreachable, slow or failing answers 503 ``paddle_unavailable`` and nothing is
written; Paddle refusing a cancel within 30 minutes of the renewal (``subscription_locked_*``,
developer.paddle.com/errors/subscriptions/subscription_locked_renewal) answers 409
``try_again_soon``. Nothing a reader is answered holds an amount, a count or a countdown.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from app.config import _items
from app.hosted.auth.api import _NO_STORE, AuthenticatedSession, authenticated_session
from app.hosted.auth.tokens import new_token
from app.hosted.billing import Malformed, apply_message, checkout_digest, read_subscription
from app.hosted.limits import LimitExceededError
from app.hosted.paddle_api import PaddleApi, PaddleRefused, PaddleUnavailable
from app.hosted.store_purchases import (
    PLATFORM_STORE,
    EndingOut,
    PlanOut,
    account_token,
    products,
    refresh_stale,
    store_clients,
    store_guard,
    source_holds,
    source_pays,
    store_holds,
    store_plans,
    store_sources,
    why_not,
)
from app.hosted.tenant.api import (
    _cookie_csrf_owner,
    _limit_failure,
    _owner,
    _owner_input_guard,
    _session,
)
from app.hosted.tenant.models import OwnerId

_LOG = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])
plan_router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])
# ``GET /api/billing/ending``: mounted where Paddle's API or a store is on (ADR 0058).
ending_router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])

_LIVE = ("active", "trialing", "past_due")
_FOR_GOOD = date(9999, 12, 31)
# Written to a checkout's ``expires_at`` as a record only. Nothing decides by it: an unused token
# binds its reader however old it is (``billing._checkout_open``), so a payment made from Paddle's
# late reminder email is never lost.
CHECKOUT_DAYS = 7
# Checkouts one reader may start in a day: each is a call to Paddle, whose limit is per address.
CHECKOUTS_PER_DAY = 10

_UNAVAILABLE = ("paddle_unavailable",
                "I can’t reach our payment service just now, so nothing has changed. "
                "Please try again in a minute.")
_TRY_AGAIN_SOON = ("try_again_soon",
                   "Your plan is renewing right now. Please try again in a few minutes.")


def _refused(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"detail": {"code": code, "message": message}}, status_code=status,
                        headers=_NO_STORE)


def paddle_api(request: Request) -> PaddleApi:
    """The app's Paddle client, made once (tests put a stand-in in its place)."""
    return paddle_api_for(request.app.state)


def paddle_api_for(state) -> PaddleApi:
    """The Paddle client kept on ``state`` (the app's, or an operator command's), made once."""
    api = getattr(state, "paddle_api", None)
    if api is None:
        settings = state.settings
        api = state.paddle_api = PaddleApi(
            settings.paddle_api_key.get_secret_value(), settings.paddle_environment)
    return api


def _billing_dsn(request: Request) -> str:
    return request.app.state.settings.hosted_billing_dsn.get_secret_value()


@dataclass(frozen=True)
class Stored:
    subscription_id: str | None
    customer_id: str | None
    live: bool
    ends_at: datetime | None


def stored_plan(dsn: str, owner: uuid.UUID) -> Stored:
    """The reader's own stored Paddle plan, read on the billing role set to them."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute(
            "SELECT paddle_subscription_id, paddle_customer_id,"
            " COALESCE(paddle_status IN ('active', 'trialing', 'past_due')"
            " AND (ends_at IS NULL OR now() < ends_at), false), ends_at"
            " FROM public.reader_plans WHERE owner_id=%s", (owner,)).fetchone()
    return Stored(None, None, False, None) if row is None else Stored(*row)


# A plan that will renew: live, with no scheduled end. With ``cancel_owed_since`` set, the
# cancel at the period's end is owed to the reader (migration 0041).
_RENEWS = "paddle_status IN ('active', 'trialing', 'past_due') AND ends_at IS NULL"


def owe_cancel(dsn: str, owner: uuid.UUID) -> None:
    """The reader asked to delete their account: from now on the cancel of their plan at the end
    of the period paid for is owed to them (a row is made if they have none, so a plan a late
    payment brings is owed it too). No call to Paddle; ``change`` makes that."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        conn.execute("INSERT INTO public.reader_plans AS plan (owner_id, cancel_owed_since)"
                     " VALUES (%s, now()) ON CONFLICT (owner_id) DO UPDATE"
                     " SET cancel_owed_since = now(), updated_at = now()", (owner,))


def forgive_cancel(dsn: str, owner: uuid.UUID) -> None:
    """No cancel is owed any more: the reader chose "Keep my plan"."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        conn.execute("UPDATE public.reader_plans SET cancel_owed_since = NULL, updated_at = now()"
                     " WHERE owner_id=%s AND cancel_owed_since IS NOT NULL", (owner,))


def owes_cancel(dsn: str, owner: uuid.UUID) -> bool:
    """Whether the reader's stored plan would renew though its cancel is owed to them."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return conn.execute("SELECT 1 FROM public.reader_plans WHERE owner_id=%s"
                            f" AND cancel_owed_since IS NOT NULL AND {_RENEWS}",
                            (owner,)).fetchone() is not None


def plan_ending(dsn: str, owner: uuid.UUID) -> dict:
    """For the waiting screen: whether the reader's live Paddle plan won't renew (cancelled, or
    its cancel owed), and the end of the period paid for (``ends``, None when not known)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute(
            "SELECT COALESCE(ends_at, period_ends_at) FROM public.reader_plans WHERE owner_id=%s"
            " AND paddle_status IN ('active', 'trialing', 'past_due')"
            " AND (ends_at IS NULL OR now() < ends_at)"
            " AND (ends_at IS NOT NULL OR cancel_owed_since IS NOT NULL)"
            " UNION ALL SELECT f.expires_at FROM public.freemius_licenses f JOIN public.reader_plans p USING(owner_id) WHERE f.owner_id=%s"
            " AND f.expires_at>now() AND (p.fs_cancel_owed OR NOT f.renews) LIMIT 1",
            (owner, owner)).fetchone()
    if row is None:
        return {"wont_renew": False, "ends": None}
    return {"wont_renew": True,
            "ends": None if row[0] is None else row[0].astimezone(UTC).isoformat()}


def plan_payload(row: dict, monthly: frozenset[str], yearly: frozenset[str],
                 store_rows=(), stores_on=None, fs_rows=()) -> dict:
    """What the account sheet is told, from the reader's ``reader_plan_state`` and stored price.

    ``state`` and ``why`` as ``reader_plan_state`` answers them; ``plan``: what makes the reader
    paying (``gift`` while a gift lasts, else ``monthly`` or ``yearly`` for a live Paddle plan,
    else None); ``next_date``: the gift's last moment (None for a gift for good), the scheduled
    end of a cancelled plan, or the renewal of a live one; and three
    yes-or-no answers: ``subscribed`` (a live Paddle plan the reader can cancel, keep or manage,
    even under a gift), ``cancel_scheduled``, ``payment_retrying``. No amount, no count.

    ADR 0058: ``paid_by`` (``gift``, ``paddle``, ``apple``, ``google`` or None, in that order of
    precedence, as ``reader_plan_state`` answers it) and ``sources``: every live paid source (and a
    store subscription whose payment is retried after its period, which pays for nothing,
    listed for 60 days past that period and while its store is switched on here),
    each with its kind, whether it renews, its next date, whether a payment is being retried and
    where it is managed (``web``, ``app_store``, ``google_play``; None for a gift). ``plan`` and
    ``next_date`` describe a store plan when it is what pays; the three yes-or-no answers stay
    Paddle's alone (a store plan is cancelled, kept and managed in its store)."""
    now = datetime.now(UTC)
    live = row["paddle_status"] in _LIVE and (
        row["plan_ends_at"] is None or now < row["plan_ends_at"])
    plan, next_date = None, None
    paddle_plan = None
    price = row.get("paddle_price_id")
    if price is not None:
        paddle_plan = "monthly" if price in monthly else "yearly" if price in yearly else None
    stores = store_sources(store_rows, now, stores_on)
    sources = []
    if row["gift_until"] is not None and row["gift_until"] >= now.date():
        gift_end = None if row["gift_until"] == _FOR_GOOD else datetime.combine(
            row["gift_until"], time.max, UTC)
        sources.append({"provider": "gift", "plan": "gift", "renews": False,
                        "next_date": None if gift_end is None else gift_end.isoformat(),
                        "retrying": False, "manage_at": None})
    if live:
        ends = row["plan_ends_at"] or row["period_ends_at"]
        sources.append({"provider": "paddle", "plan": paddle_plan,
                        "renews": row["plan_ends_at"] is None,
                        "next_date": None if ends is None else ends.astimezone(UTC).isoformat(),
                        "retrying": row["paddle_status"] == "past_due", "manage_at": "web"})
    for cycle, expires, renews, charge_at in fs_rows:
        paying = expires is not None and expires > now
        if paying or renews:
            date = charge_at if renews else expires
            sources.append({"provider": "freemius", "plan": cycle, "renews": renews,
                            "next_date": date.isoformat() if paying and date else None,
                            "retrying": not paying, "manage_at": "web"})
    sources.extend(stores)
    if row["paid_by"] == "gift":
        plan = "gift"
        if row["gift_until"] != _FOR_GOOD:
            next_date = datetime.combine(row["gift_until"], time.max, UTC)
    elif row["paid_by"] == "freemius":
        if fs_rows:
            plan, expires, renews, charge_at = fs_rows[0]
            next_date = charge_at if renews else expires
    elif row["paid_by"] == "paddle":
        plan = paddle_plan
        next_date = row["plan_ends_at"] or row["period_ends_at"]
    elif row["paid_by"] in ("apple", "google"):
        # The store plan that pays (the first of that store's, as reader_plan_state picks it).
        first = next((item for item in stores if item["provider"] == row["paid_by"]
                      and source_pays(item)), None)
        if first is not None:
            plan = first["plan"]
            if first["next_date"] is not None:
                next_date = datetime.fromisoformat(first["next_date"])
    return {
        "state": row["state"],
        "why": row["why"],
        "plan": plan,
        "next_date": None if next_date is None else next_date.astimezone(UTC).isoformat(),
        "subscribed": live,
        "cancel_scheduled": live and row["plan_ends_at"] is not None,
        "payment_retrying": live and row["paddle_status"] == "past_due",
        "paid_by": row["paid_by"],
        "sources": sources,
    }


def read_plan(settings, owner: uuid.UUID) -> dict:
    """The reader's plan, read as the reader on the tenant role (row-level security)."""
    with psycopg.connect(settings.hosted_tenant_dsn.get_secret_value(),
                         connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        cursor = conn.execute(
            "SELECT state.state, state.why, state.paid_by, state.gift_until,"
            " state.paddle_status, state.period_ends_at, state.plan_ends_at,"
            " kept.paddle_price_id"
            " FROM public.reader_plan_state(%s::uuid) AS state"
            " LEFT JOIN public.reader_plans AS kept ON kept.owner_id=%s",
            (owner, owner))
        names = [column.name for column in cursor.description]
        row = dict(zip(names, cursor.fetchone(), strict=True))
        # ADR 0058: the reader's store subscriptions (row-level security: their own only).
        store_rows = conn.execute(
            "SELECT provider, product, status, period_ends_at, auto_renews"
            " FROM public.plan_subscriptions WHERE owner_id=%s"
            " ORDER BY period_ends_at DESC NULLS LAST, provider", (owner,)).fetchall()
        fs_rows = conn.execute("SELECT cycle,expires_at,renews,next_payment_at FROM public.freemius_licenses WHERE owner_id=%s"
                               " ORDER BY expires_at DESC NULLS LAST,license_id", (owner,)).fetchall()
    return plan_payload(row, frozenset(_items(settings.paddle_price_monthly)),
                        frozenset(_items(settings.paddle_price_yearly)), store_rows,
                        settings.stores_on(), fs_rows)


def checkout_setup(settings) -> dict | None:
    """What Paddle.js in the reader's browser needs for the plan sheet, or None where this server
    cannot open a checkout (no API key, so no checkout route, or no client token): Paddle's
    environment, the public client token, and the price sold for each plan (the first id in its
    setting; None for a plan not on offer). Never a secret."""
    monthly = _items(settings.paddle_price_monthly)
    yearly = _items(settings.paddle_price_yearly)
    if settings.paddle_api_key is None or not settings.paddle_client_token \
            or not (monthly or yearly):
        return None
    return {"environment": settings.paddle_environment,
            "client_token": settings.paddle_client_token,
            "prices": {"monthly": monthly[0] if monthly else None,
                       "yearly": yearly[0] if yearly else None}}


def _store_section(request: Request, owner: OwnerId, session: AuthenticatedSession,
                   payload: dict) -> dict | None:
    """ADR 0058: for an app's session, where its platform's store is on here: the products the
    store sells, the account's binding token, and whether the reader may buy now. None for the
    web, and where the app's store is off."""
    from app.hosted import consent

    settings = request.app.state.settings
    store = PLATFORM_STORE.get(session.principal.client_kind)
    if session.via != "bearer" or store is None or not settings.store_on(store):
        return None
    token = account_token(settings.hosted_billing_dsn.get_secret_value(), owner.value)
    answer = consent.answer_of(request.app.state.companion_dsn, owner)
    refused = consent.refuses_mothli(answer, required_version=settings.ai_consent_version,
                                     bearer=True,
                                     required_on_web=settings.ai_consent_required_on_web)
    paying_elsewhere = any(item["provider"] != "gift" and source_pays(item)
                           for item in payload["sources"])
    reason = why_not(deleting=session.principal.erase_after is not None,
                     paying_elsewhere=paying_elsewhere, consent_refused=refused)
    return {"products": products(settings), "account_token": str(token),
            "can_buy": reason is None, "why_not": reason}


async def plan_response(request: Request, owner: OwnerId,
                        session: AuthenticatedSession | None, *,
                        refresh: bool = True) -> JSONResponse:
    """The plan as ``session`` sees it. The browser: ``manage`` (whether this server has the
    cancel, keep and portal routes) and ``checkout`` (null while a store plan is live, and while
    a store still retries the payment of one set to renew, so the web never sells a second
    plan). An app: ``manage`` false and ``checkout`` null (the apps sell only
    through their store, ADR 0047), and ``store`` (ADR 0058). Before reading, a store
    subscription whose period has passed or that was asked about long ago is asked about again
    (``store_purchases.refresh_stale``, bounded), so a renewal shows at once."""
    settings = request.app.state.settings
    if refresh and settings.stores_on() and settings.hosted_billing_dsn is not None:
        await run_in_threadpool(refresh_stale, settings.hosted_billing_dsn.get_secret_value(),
                                store_clients(request.app.state), owner.value,
                                guard=store_guard(request.app.state))
    payload = await run_in_threadpool(read_plan, settings, owner.value)
    bearer = session is not None and session.via == "bearer"
    store_held = any(source_holds(item) for item in payload["sources"])
    store = None
    if session is not None:
        store = await run_in_threadpool(_store_section, request, owner, session, payload)
    freemius = settings.freemius_mode != "off"
    fs_held = any(source["provider"] == "freemius" for source in payload["sources"])
    extra = {}
    if (freemius and settings.freemius_checkout_enabled and not bearer
            and not store_held and not fs_held and not payload["subscribed"]):
        extra["freemius_checkout"] = True
    return JSONResponse({**payload, **extra, "manage": settings.paddle_api_key is not None and not bearer,
                         "checkout": None if bearer or store_held or freemius or fs_held else checkout_setup(settings),
                         "store": store}, headers=_NO_STORE)


async def _plan_response(request: Request, owner: OwnerId) -> JSONResponse:
    return await plan_response(request, owner, None, refresh=False)


@plan_router.get("/plan", responses={200: {"model": PlanOut}})
async def plan(request: Request, owner: OwnerId = Depends(_owner),
               session: AuthenticatedSession = Depends(_session)) -> JSONResponse:
    return await plan_response(request, owner, session)


class CheckoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Literal["monthly", "yearly"]


def _record_checkout(dsn: str, owner: uuid.UUID, token: str) -> None:
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        conn.execute("INSERT INTO public.paddle_checkouts (owner_id, token_digest, expires_at)"
                     " VALUES (%s, %s, now() + make_interval(days => %s))",
                     (owner, checkout_digest(token), CHECKOUT_DAYS))
        # A new plan of the reader's own, after the old one ended: not the plan whose cancel was
        # owed to them when they asked to delete their account and then came back.
        conn.execute("UPDATE public.reader_plans SET cancel_owed_since = NULL"
                     " WHERE owner_id=%s AND cancel_owed_since IS NOT NULL", (owner,))


def _checkouts_today(dsn: str, owner: uuid.UUID) -> int:
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return conn.execute("SELECT count(*) FROM public.paddle_checkouts WHERE owner_id=%s"
                            " AND created_at > now() - interval '1 day'", (owner,)).fetchone()[0]


@router.get("/payment-link")
async def payment_link(request: Request) -> JSONResponse:
    """What Paddle.js needs on Mothli's payment-link page (``PADDLE_CHECKOUT_URL`` with
    ``_ptxn``), where the visitor may not be signed in on that device: Paddle's environment and
    the public client token, those two values and nothing else. 404 where no checkout opens."""
    setup = checkout_setup(request.app.state.settings)
    if setup is None:
        return _refused(404, "no_checkout", "The checkout isn’t open here just now.")
    return JSONResponse({"environment": setup["environment"],
                         "client_token": setup["client_token"]}, headers=_NO_STORE)


@router.post("/checkout")
async def checkout(body: CheckoutIn, request: Request,
                   owner: OwnerId = Depends(_cookie_csrf_owner)) -> JSONResponse:
    settings = request.app.state.settings
    if settings.freemius_mode != "off":
        return _refused(409, "checkout_changed", "Open the plans again to start checkout.")
    prices = _items(settings.paddle_price_monthly if body.plan == "monthly"
                    else settings.paddle_price_yearly)
    if not prices:
        return _refused(404, "plan_not_sold", "That plan isn’t on offer right now.")
    dsn = _billing_dsn(request)
    stored = await run_in_threadpool(stored_plan, dsn, owner.value)
    if stored.live:
        return _refused(409, "already_subscribed", "You’re already on the plan!")
    # ADR 0058: one plan. A reader paying through an app's store is never sold a second one
    # here, nor one whose store still retries the payment of a plan set to renew.
    if await run_in_threadpool(store_holds, dsn, owner.value, settings.stores_on()):
        return _refused(409, "already_subscribed",
                        "You already have a plan from the Mothli app’s store.")
    # A subscription a refund ended is cancelled at Paddle before a new one can start: once the
    # new one is stored, Mothli no longer knows the old one, and it could renew.
    if await run_in_threadpool(refund_cancel_due, dsn, owner.value) is not None:
        outcome = await run_in_threadpool(cancel_refunded, dsn, paddle_api(request),
                                          settings.paddle_prices(), owner.value)
        if outcome != "done":
            return _refused(503, *_UNAVAILABLE)
    if await run_in_threadpool(_checkouts_today, dsn, owner.value) >= CHECKOUTS_PER_DAY:
        return _refused(429, "checkout_busy",
                        "Let’s take a little break from checkouts. Please try again later.")
    # The token is kept before Paddle hears of it: a checkout whose token Mothli never stored
    # could be paid for and bind to no one. If Paddle then fails, the row is never used and
    # binds nothing, since no transaction carries it (it still counts toward the day's checkouts).
    token = new_token()
    try:
        await run_in_threadpool(_record_checkout, dsn, owner.value, token)
    except psycopg.Error:
        return _refused(503, *_UNAVAILABLE)
    try:
        transaction = await run_in_threadpool(
            paddle_api(request).create_transaction, prices[0],
            {"mothli_reader": str(owner.value), "mothli_checkout": token},
            settings.paddle_checkout_url)
    except (PaddleUnavailable, PaddleRefused):
        return _refused(503, *_UNAVAILABLE)
    return JSONResponse({"transaction_id": transaction}, headers=_NO_STORE)


def apply_answer(dsn: str, prices: frozenset[str], entity: dict) -> None:
    """Apply Paddle's answer about the reader's own subscription, as a message would be."""
    try:
        message = read_subscription(entity, prices)
    except Malformed:
        return
    if message is not None:
        apply_message(dsn, message)


def change(dsn: str, api: PaddleApi, prices: frozenset[str], owner: uuid.UUID, *,
           cancel: bool) -> str:
    """Cancel the reader's own plan at the end of the period paid for, or keep it (removing a
    scheduled cancel, and any cancel owed). The one way either is asked of Paddle: from the
    account sheet, from asking to delete the account, and from the regular check. Answers
    ``done``, ``no_plan``, ``unavailable`` or ``locked`` (Paddle's 30 minutes before a renewal);
    only ``done`` changed anything. Paddle is called at most once, and only with the subscription
    id stored for ``owner``."""
    stored = stored_plan(dsn, owner)
    if not stored.live:
        return "no_plan"
    if not cancel:
        forgive_cancel(dsn, owner)
    # Already as asked: nothing to send.
    if (stored.ends_at is not None) == cancel:
        return "done"
    call = api.cancel if cancel else api.remove_scheduled_change
    try:
        entity = call(stored.subscription_id)
    except PaddleUnavailable:
        return "unavailable"
    except PaddleRefused as refused:
        return "locked" if refused.code.startswith("subscription_locked") else "unavailable"
    if entity.get("id") == stored.subscription_id:
        apply_answer(dsn, prices, entity)
    return "done"


def cancel_owed(dsn: str, api: PaddleApi, prices: frozenset[str], owner: uuid.UUID) -> str:
    """Ask Paddle for the cancel owed to a reader who asked to delete their account
    (``change``), and never raise: the owed mark stays until Paddle's answer brings the scheduled
    end, and the regular check asks again. A renewal that came first is told to the operator."""
    try:
        outcome = change(dsn, api, prices, owner, cancel=True)
    except Exception:  # noqa: BLE001 - the mark is kept; the regular check asks again
        _LOG.warning("an owed cancel could not be applied: the regular check tries again")
        return "unavailable"
    if outcome == "locked":
        _LOG.warning("paddle refused an owed cancel while a renewal is under way: the regular "
                     "check tries again; if that renewal was charged, refund it (runbook)")
    return outcome


def refund_cancel_due(dsn: str, owner: uuid.UUID) -> str | None:
    """The reader's stored subscription when a refund or a chargeback ended their plan and
    Paddle's last word on it is not yet cancelled (migration 0044); None otherwise."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute("SELECT paddle_subscription_id FROM public.reader_plans"
                           " WHERE owner_id=%s AND refunded_at IS NOT NULL"
                           " AND paddle_status <> 'canceled'", (owner,)).fetchone()
    return None if row is None else row[0]


def cancel_refunded(dsn: str, api: PaddleApi, prices: frozenset[str], owner: uuid.UUID) -> str:
    """Cancel at once, at Paddle, the subscription of a plan a refund or a chargeback ended, so
    it never renews, and apply Paddle's answer as a message would be. Called after the refund's
    message is answered, and by the regular check while Paddle has not cancelled it. Paddle is
    called at most once, and only with the subscription id stored for ``owner``. Answers
    ``done``, ``no_plan`` (nothing owed), ``locked`` (Paddle's 30 minutes before a renewal),
    ``refused`` or ``unavailable``, and never raises."""
    try:
        subscription = refund_cancel_due(dsn, owner)
        if subscription is None:
            return "no_plan"
        try:
            entity = api.cancel_now(subscription)
        except PaddleUnavailable:
            return "unavailable"
        except PaddleRefused as refused:
            if refused.code.startswith("subscription_locked"):
                _LOG.warning("paddle refused to cancel a refunded plan while a renewal is under "
                             "way: the regular check tries again; if that renewal was charged, "
                             "refund it (runbook)")
                return "locked"
            # Perhaps already cancelled at Paddle (in its dashboard, say): its own word decides.
            try:
                entity = api.subscription(subscription)
            except (PaddleUnavailable, PaddleRefused):
                return "unavailable"
            if entity.get("id") == subscription:
                apply_answer(dsn, prices, entity)
                if entity.get("status") == "canceled":
                    return "done"
            _LOG.warning("paddle refused to cancel a refunded plan: the regular check tries again")
            return "refused"
        if entity.get("id") == subscription:
            apply_answer(dsn, prices, entity)
        return "done"
    except Exception:  # noqa: BLE001 - the plan has ended already; the regular check asks again
        _LOG.warning("a refunded plan could not be cancelled at Paddle: the regular check tries "
                     "again")
        return "unavailable"


async def _change(request: Request, owner: OwnerId, *, cancel: bool) -> JSONResponse:
    outcome = await run_in_threadpool(
        change, _billing_dsn(request), paddle_api(request),
        request.app.state.settings.paddle_prices(), owner.value, cancel=cancel)
    if outcome == "no_plan":
        return _refused(409, "no_plan", "There’s no plan here to change.")
    if outcome == "locked":
        return _refused(409, *_TRY_AGAIN_SOON)
    if outcome == "unavailable":
        return _refused(503, *_UNAVAILABLE)
    return await _plan_response(request, owner)


@router.post("/cancel")
async def cancel(request: Request, owner: OwnerId = Depends(_cookie_csrf_owner)) -> JSONResponse:
    return await _change(request, owner, cancel=True)


@router.post("/keep")
async def keep(request: Request, owner: OwnerId = Depends(_cookie_csrf_owner)) -> JSONResponse:
    return await _change(request, owner, cancel=False)


@ending_router.get("/ending", responses={200: {"model": EndingOut}})
async def ending(request: Request, _guard: None = Depends(_owner_input_guard)) -> JSONResponse:
    """Whether the reader's plan won't renew, and the day it is paid for until: for the waiting
    screen of a reader who asked to delete their account, so signed in in any state (as
    ``/api/account/export`` is), and counted against the request limit. No amount, no id.
    ADR 0058: and ``sources``, each store subscription that makes the reader paying now, in
    the shape of the plan's ``sources``: Mothli cannot stop a store's renewal, so the screen
    tells the reader to cancel it in the store (``manage_at``)."""
    authenticated = await authenticated_session(request)
    if authenticated is None:
        raise HTTPException(401, "Authentication required")
    owner = OwnerId(authenticated.principal.owner_id)
    try:
        await request.app.state.tenant_repository.consume_request_limit(owner)
    except LimitExceededError as exc:
        raise _limit_failure(exc) from exc
    try:
        found = await run_in_threadpool(plan_ending, _billing_dsn(request), owner.value)
        found["sources"] = await run_in_threadpool(
            store_plans, _billing_dsn(request), owner.value,
            request.app.state.settings.stores_on())
    except psycopg.Error:
        return _refused(503, *_UNAVAILABLE)
    return JSONResponse(found, headers=_NO_STORE)


@router.post("/portal")
async def portal(request: Request, owner: OwnerId = Depends(_cookie_csrf_owner)) -> JSONResponse:
    stored = await run_in_threadpool(stored_plan, _billing_dsn(request), owner.value)
    if stored.customer_id is None or stored.subscription_id is None:
        return _refused(409, "no_plan", "There’s no plan here to manage.")
    try:
        urls = await run_in_threadpool(paddle_api(request).portal, stored.customer_id,
                                       stored.subscription_id)
    except (PaddleUnavailable, PaddleRefused):
        return _refused(503, *_UNAVAILABLE)
    link = None
    for item in urls.get("subscriptions") or ():
        if isinstance(item, dict) and item.get("id") == stored.subscription_id and stored.live:
            link = item.get("update_subscription_payment_method")
    if link is None:
        general = urls.get("general")
        link = general.get("overview") if isinstance(general, dict) else None
    if not isinstance(link, str) or not link.startswith("https://"):
        return _refused(503, *_UNAVAILABLE)
    return JSONResponse({"url": link}, headers=_NO_STORE)
