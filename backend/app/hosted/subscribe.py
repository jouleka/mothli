"""Web checkout and subscription controls. Native purchases stay in the device store."""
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
from app.hosted.polar_api import PolarApi, PolarRefused, PolarUnavailable
from app.hosted.store_purchases import (
    PLATFORM_STORE,
    EndingOut,
    PlanOut,
    account_token,
    products,
    refresh_stale,
    source_holds,
    source_pays,
    store_clients,
    store_guard,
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
# ``GET /api/billing/ending``: mounted where Polar's API or a store is on (ADR 0058).
ending_router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])

_LIVE = ("active", "trialing", "past_due")
_FOR_GOOD = date(9999, 12, 31)
# Checkouts one reader may start in a day: each is a call to Polar, whose limit is per address.
CHECKOUTS_PER_DAY = 10

_UNAVAILABLE = ("polar_unavailable",
                "I can’t reach our payment service just now, so nothing has changed. "
                "Please try again in a minute.")
_TRY_AGAIN_SOON = ("try_again_soon",
                   "Your plan is renewing right now. Please try again in a few minutes.")


def _refused(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"detail": {"code": code, "message": message}}, status_code=status,
                        headers=_NO_STORE)


def polar_api(request: Request) -> PolarApi:
    """The app's Polar client, made once (tests put a stand-in in its place)."""
    return polar_api_for(request.app.state)


def polar_api_for(state) -> PolarApi:
    """The Polar client kept on ``state`` (the app's, or an operator command's), made once."""
    api = getattr(state, "polar_api", None)
    if api is None:
        settings = state.settings
        api = state.polar_api = PolarApi(
            settings.polar_api_key.get_secret_value(), settings.polar_environment)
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
    """The reader's own stored Polar plan, read on the billing role set to them."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute(
            "SELECT polar_subscription_id, polar_customer_id,"
            " COALESCE(polar_status IN ('active', 'trialing', 'past_due')"
            " AND (ends_at IS NULL OR now() < ends_at), false), ends_at"
            " FROM public.reader_plans WHERE owner_id=%s", (owner,)).fetchone()
    return Stored(None, None, False, None) if row is None else Stored(*row)


# A plan that will renew: live, with no scheduled end. With ``cancel_owed_since`` set, the
# cancel at the period's end is owed to the reader (migration 0041).
_RENEWS = "polar_status IN ('active', 'trialing', 'past_due') AND ends_at IS NULL"


def owe_cancel(dsn: str, owner: uuid.UUID) -> None:
    """The reader asked to delete their account: from now on the cancel of their plan at the end
    of the period paid for is owed to them (a row is made if they have none, so a plan a late
    payment brings is owed it too). No call to Polar; ``change`` makes that."""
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
    """For the waiting screen: whether the reader's live Polar plan won't renew (cancelled, or
    its cancel owed), and the end of the period paid for (``ends``, None when not known)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute(
            "SELECT COALESCE(ends_at, period_ends_at) FROM public.reader_plans WHERE owner_id=%s"
            " AND polar_status IN ('active', 'trialing', 'past_due')"
            " AND (ends_at IS NULL OR now() < ends_at)"
            " AND (ends_at IS NOT NULL OR cancel_owed_since IS NOT NULL)", (owner,)).fetchone()
    if row is None:
        return {"wont_renew": False, "ends": None}
    return {"wont_renew": True,
            "ends": None if row[0] is None else row[0].astimezone(UTC).isoformat()}


def plan_payload(row: dict, monthly: frozenset[str], yearly: frozenset[str],
                 store_rows=(), stores_on=None) -> dict:
    """What the account sheet is told, from the reader's ``reader_plan_state`` and stored price.

    ``state`` and ``why`` as ``reader_plan_state`` answers them; ``plan``: what makes the reader
    paying (``gift`` while a gift lasts, else ``monthly`` or ``yearly`` for a live Polar plan,
    else None); ``next_date``: the gift's last moment (None for a gift for good), the scheduled
    end of a cancelled plan, or the renewal of a live one; and three
    yes-or-no answers: ``subscribed`` (a live Polar plan the reader can cancel, keep or manage,
    even under a gift), ``cancel_scheduled``, ``payment_retrying``. No amount, no count.

    ADR 0058: ``paid_by`` (``gift``, ``polar``, ``apple``, ``google`` or None, in that order of
    precedence, as ``reader_plan_state`` answers it) and ``sources``: every live paid source (and a
    store subscription whose payment is retried after its period, which pays for nothing,
    listed for 60 days past that period and while its store is switched on here),
    each with its kind, whether it renews, its next date, whether a payment is being retried and
    where it is managed (``web``, ``app_store``, ``google_play``; None for a gift). ``plan`` and
    ``next_date`` describe a store plan when it is what pays; the three yes-or-no answers stay
    Polar's alone (a store plan is cancelled, kept and managed in its store)."""
    now = datetime.now(UTC)
    live = row["polar_status"] in _LIVE and (
        row["plan_ends_at"] is None or now < row["plan_ends_at"])
    plan, next_date = None, None
    polar_plan = None
    price = row.get("polar_price_id")
    if price is not None:
        polar_plan = "monthly" if price in monthly else "yearly" if price in yearly else None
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
        sources.append({"provider": "polar", "plan": polar_plan,
                        "renews": row["plan_ends_at"] is None,
                        "next_date": None if ends is None else ends.astimezone(UTC).isoformat(),
                        "retrying": row["polar_status"] == "past_due", "manage_at": "web"})
    sources.extend(stores)
    if row["paid_by"] == "gift":
        plan = "gift"
        if row["gift_until"] != _FOR_GOOD:
            next_date = datetime.combine(row["gift_until"], time.max, UTC)
    elif row["paid_by"] == "polar":
        plan = polar_plan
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
        "payment_retrying": live and row["polar_status"] == "past_due",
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
            " state.polar_status, state.period_ends_at, state.plan_ends_at,"
            " (SELECT kept.polar_price_id FROM public.reader_plans AS kept"
            "  WHERE kept.owner_id = %s) AS polar_price_id"
            " FROM public.reader_plan_state(%s::uuid) AS state",
            (owner, owner))
        names = [column.name for column in cursor.description]
        row = dict(zip(names, cursor.fetchone(), strict=True))
        # ADR 0058: the reader's store subscriptions (row-level security: their own only).
        store_rows = conn.execute(
            "SELECT provider, product, status, period_ends_at, auto_renews"
            " FROM public.plan_subscriptions WHERE owner_id=%s"
            " ORDER BY period_ends_at DESC NULLS LAST, provider", (owner,)).fetchall()
    return plan_payload(row, frozenset(_items(settings.polar_price_monthly)),
                        frozenset(_items(settings.polar_price_yearly)), store_rows,
                        settings.stores_on())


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
    bearer = session is not None and session.via == "bearer"
    if refresh and settings.polar_api_key and not bearer:
        await run_in_threadpool(_recover_purchase, _billing_dsn(request), polar_api(request),
                                owner.value, settings.polar_prices())
    payload = await run_in_threadpool(read_plan, settings, owner.value)
    store_held = any(source_holds(item) for item in payload["sources"])
    store = None
    if session is not None:
        store = await run_in_threadpool(_store_section, request, owner, session, payload)
    # Shipped iOS/Android builds use this legacy wire value to mean "managed on web".
    # Never expose web checkout or web management to bearer sessions.
    if bearer:
        if payload["paid_by"] == "polar":
            payload["paid_by"] = "paddle"
        for source in payload["sources"]:
            if source["provider"] == "polar":
                source["provider"] = "paddle"
    offer = settings.polar_checkout_enabled and not bearer and not store_held and not payload["subscribed"]
    return JSONResponse({**payload, "manage": settings.polar_api_key is not None and not bearer,
                         "checkout": {"provider": "polar"} if offer else None,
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


@router.get("/payment-link", deprecated=True)
async def retired_link() -> JSONResponse:
    """Retired public URL retained for the unversioned API contract."""
    return _refused(410, "link_retired", "Open your plan in Mothli to start checkout.")


def _recover_purchase(dsn: str, api: PolarApi, owner: uuid.UUID, products: frozenset[str]) -> None:
    """Recover a missing first webhook. Throttle polling across tabs and processes.
    Only a matching subscription read directly from Polar can activate the plan.
    """
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        pending = conn.execute(
            """UPDATE public.polar_checkouts SET checked_at = now()
               WHERE owner_id=%s AND used_at IS NULL AND checkout_id = (
                 SELECT checkout_id FROM public.polar_checkouts WHERE owner_id=%s
                 ORDER BY created_at DESC LIMIT 1)
               AND created_at > now() - interval '1 day'
               AND COALESCE(checked_at, created_at) < now() - interval '20 seconds'
               RETURNING checkout_id""", (owner, owner)).fetchone()
    if not pending:
        return
    try:
        data = api.resume(str(pending[0]), str(owner))
        if data.get("status") != "succeeded" or not data.get("subscription_id"):
            return
        entity = api.subscription(data["subscription_id"])
        if entity.get("id") == data["subscription_id"] and entity.get("checkout_id") == data["id"]:
            apply_answer(dsn, products, entity)
    except (PolarUnavailable, PolarRefused, ValueError):
        # A delayed webhook can still arrive. Keep serving the reader's current plan.
        return


def _open_checkout(dsn: str, api: PolarApi, owner: uuid.UUID, products: list[str],
                   home: str) -> JSONResponse:
    # Serialize only this reader's starts. Reuse the open checkout even when the reader
    # switches plans, so an old browser tab never contains a second payable session.
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s::text, 49))",
                            (owner,)).fetchone()[0]:
            return _refused(409, "checkout_busy", "A checkout is already opening.")
        if conn.execute("SELECT 1 FROM public.reader_plans WHERE owner_id=%s AND "
                        "polar_status IN ('active','trialing','past_due') "
                        "AND (ends_at IS NULL OR now() < ends_at)", (owner,)).fetchone():
            return _refused(409, "already_subscribed", "You’re already on the plan!")
        prior = conn.execute(
            "SELECT checkout_id FROM public.polar_checkouts WHERE owner_id=%s "
            "AND used_at IS NULL AND checkout_id IS NOT NULL AND expires_at > now() "
            "ORDER BY created_at DESC LIMIT 1", (owner,)).fetchone()
        if prior:
            data = api.resume(str(prior[0]), str(owner), products[0])
            if data.get("status") not in ("expired", "failed"):
                url = api.checkout_link(data, str(owner), products[0])
                return JSONResponse({"url": url}, headers=_NO_STORE)
        count = conn.execute("SELECT count(*) FROM public.polar_checkouts WHERE owner_id=%s"
                             " AND created_at > now() - interval '1 day'", (owner,)).fetchone()[0]
        if count >= CHECKOUTS_PER_DAY:
            return _refused(429, "checkout_busy", "Please try again later.")
        token = new_token()
        data = api.checkout(products, {"mothli_reader": str(owner), "mothli_checkout": token}, home)
        url = api.checkout_link(data, str(owner), products[0])
        # The transaction commits before the URL reaches the browser.
        conn.execute("INSERT INTO public.polar_checkouts "
                     "(owner_id, token_digest, checkout_id, expires_at) VALUES (%s, %s, %s, %s)",
                     (owner, checkout_digest(token), data.get("id"), data.get("expires_at")))
        conn.execute("UPDATE public.reader_plans SET cancel_owed_since = NULL"
                     " WHERE owner_id=%s AND cancel_owed_since IS NOT NULL", (owner,))
        return JSONResponse({"url": url}, headers=_NO_STORE)


@router.post("/checkout")
async def checkout(body: CheckoutIn, request: Request,
                   owner: OwnerId = Depends(_cookie_csrf_owner)) -> JSONResponse:
    settings = request.app.state.settings
    if not settings.polar_checkout_enabled:
        return _refused(404, "no_checkout", "Checkout is unavailable right now.")
    prices = _items(settings.polar_price_monthly if body.plan == "monthly"
                    else settings.polar_price_yearly)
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
    # A subscription a refund ended is cancelled at Polar before a new one can start: once the
    # new one is stored, Mothli no longer knows the old one, and it could renew.
    if await run_in_threadpool(refund_cancel_due, dsn, owner.value) is not None:
        outcome = await run_in_threadpool(cancel_refunded, dsn, polar_api(request),
                                          settings.polar_prices(), owner.value)
        if outcome != "done":
            return _refused(503, *_UNAVAILABLE)
    other = _items(settings.polar_price_yearly if body.plan == "monthly"
                   else settings.polar_price_monthly)
    try:
        return await run_in_threadpool(_open_checkout, dsn, polar_api(request), owner.value,
                                       [prices[0], *other[:1]], settings.polar_checkout_url)
    except (PolarUnavailable, PolarRefused, psycopg.Error):
        return _refused(503, *_UNAVAILABLE)


def apply_answer(dsn: str, prices: frozenset[str], entity: dict) -> None:
    """Apply Polar's answer about the reader's own subscription, as a message would be."""
    try:
        message = read_subscription(entity, prices)
    except Malformed:
        return
    if message is not None:
        apply_message(dsn, message)


def change(dsn: str, api: PolarApi, prices: frozenset[str], owner: uuid.UUID, *,
           cancel: bool) -> str:
    """Cancel the reader's own plan at the end of the period paid for, or keep it (removing a
    scheduled cancel, and any cancel owed). The one way either is asked of Polar: from the
    account sheet, from asking to delete the account, and from the regular check. Answers
    ``done``, ``no_plan``, ``unavailable`` or ``locked`` (a renewal in progress);
    only ``done`` changed anything. Polar is called at most once, and only with the subscription
    id stored for ``owner``."""
    stored = stored_plan(dsn, owner)
    if not stored.live:
        return "no_plan"
    if not cancel:
        forgive_cancel(dsn, owner)
    # Already as asked: nothing to send.
    if (stored.ends_at is not None) == cancel:
        return "done"
    try:
        entity = api.set_renewal(stored.subscription_id, cancel=cancel)
    except PolarUnavailable:
        return "unavailable"
    except PolarRefused as refused:
        return "locked" if refused.status == 409 else "unavailable"
    if entity.get("id") != stored.subscription_id or entity.get("cancel_at_period_end") != cancel:
        return "unavailable"
    apply_answer(dsn, prices, entity)
    return "done" if (stored_plan(dsn, owner).ends_at is not None) == cancel else "unavailable"


def cancel_owed(dsn: str, api: PolarApi, prices: frozenset[str], owner: uuid.UUID) -> str:
    """Ask Polar for the cancel owed to a reader who asked to delete their account
    (``change``), and never raise: the owed mark stays until Polar's answer brings the scheduled
    end, and the regular check asks again. A renewal that came first is told to the operator."""
    try:
        outcome = change(dsn, api, prices, owner, cancel=True)
    except Exception:  # noqa: BLE001 - the mark is kept; the regular check asks again
        _LOG.warning("an owed cancel could not be applied: the regular check tries again")
        return "unavailable"
    if outcome == "locked":
        _LOG.warning("polar refused an owed cancel while a renewal is under way: the regular "
                     "check tries again; if that renewal was charged, refund it (runbook)")
    return outcome


def refund_cancel_due(dsn: str, owner: uuid.UUID) -> str | None:
    """The reader's stored subscription when a full refund ended their plan and
    Polar's last word on it is not yet cancelled (migration 0044); None otherwise."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        row = conn.execute("SELECT polar_subscription_id FROM public.reader_plans"
                           " WHERE owner_id=%s AND refunded_at IS NOT NULL"
                           " AND polar_status <> 'canceled'", (owner,)).fetchone()
    return None if row is None else row[0]


def cancel_refunded(dsn: str, api: PolarApi, prices: frozenset[str], owner: uuid.UUID) -> str:
    """Cancel at once, at Polar, the subscription of a plan a full refund ended, so
    it never renews, and apply Polar's answer as a message would be. Called after the refund's
    message is answered, and by the regular check while Polar has not cancelled it. Polar is
    called at most once, and only with the subscription id stored for ``owner``. Answers
    ``done``, ``no_plan`` (nothing owed), ``locked`` (a renewal in progress),
    ``refused`` or ``unavailable``, and never raises."""
    try:
        subscription = refund_cancel_due(dsn, owner)
        if subscription is None:
            return "no_plan"
        try:
            entity = api.cancel_now(subscription)
        except PolarUnavailable:
            return "unavailable"
        except PolarRefused as refused:
            if refused.status == 409:
                _LOG.warning("polar refused to cancel a refunded plan while a renewal is under "
                             "way: the regular check tries again; if that renewal was charged, "
                             "refund it (runbook)")
                return "locked"
            # Perhaps already cancelled at Polar (in its dashboard, say): its own word decides.
            try:
                entity = api.subscription(subscription)
            except (PolarUnavailable, PolarRefused):
                return "unavailable"
            if entity.get("id") == subscription:
                apply_answer(dsn, prices, entity)
                if entity.get("status") == "canceled":
                    return "done"
            _LOG.warning("polar refused to cancel a refunded plan: the regular check tries again")
            return "refused"
        if entity.get("id") != subscription:
            return "unavailable"
        apply_answer(dsn, prices, entity)
        return "done" if refund_cancel_due(dsn, owner) is None else "unavailable"
    except Exception:  # noqa: BLE001 - the plan has ended already; the regular check asks again
        _LOG.warning("a refunded plan could not be cancelled at Polar: the regular check tries "
                     "again")
        return "unavailable"


async def _change(request: Request, owner: OwnerId, *, cancel: bool) -> JSONResponse:
    outcome = await run_in_threadpool(
        change, _billing_dsn(request), polar_api(request),
        request.app.state.settings.polar_prices(), owner.value, cancel=cancel)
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
        link = await run_in_threadpool(polar_api(request).portal, str(owner.value),
                                       stored.customer_id)
    except (PolarUnavailable, PolarRefused):
        return _refused(503, *_UNAVAILABLE)
    return JSONResponse({"url": link}, headers=_NO_STORE)
