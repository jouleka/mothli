"""The plan bought in the apps: Apple's in-app purchase and Google Play Billing (ADR 0058).

One plan. Bought on the web (Paddle), in the iPhone app (Apple) or in the Android app (Google),
it is the same plan and works everywhere the reader signs in (``reader_plan_state``, migration
0054). The stores sell it and keep the money's records; Mothli asks them what each purchase is
now (``app.hosted.store_api``) and keeps their answer in ``plan_subscriptions``, written only by
the billing role, for the account its transaction is set to.

The route, for the apps alone (a bearer session; the browser's cookie is told ``app_only``):

- ``POST /api/billing/store/purchases`` ``{"store": "apple" | "google", "product": "monthly" |
  "yearly" | null, "reference": "<Apple transaction id | Google purchase token>"}``, at most
  ``MAX_BODY`` bytes. The store is asked; the purchase belongs to the account whose binding token
  it carries (``GET /api/billing/plan``'s ``store.account_token``, which the app gives the store
  with the purchase). Which plan it is comes from the store's answer alone: ``product`` is what
  the app believes, may be null or left out (Play does not tell the app the base plan of a
  purchase it finds), and decides nothing.

  The app finishes a purchase with its store on three answers and keeps it, to send again, on
  any other; so only those three judge a purchase:

  - ``200`` with the plan, as ``GET /api/billing/plan`` answers it: the purchase is this
    account's and its row holds what the store says it is now (one that has expired or was
    refunded gives nothing, and the plan says so). Sent again, it is answered the same (each
    renewal is sent again);
  - ``409 purchase_other_account``: the purchase is another account's. Whose it is does not
    depend on whose session sends it (``_record``): the account that holds it already, else
    the living account whose binding token the store's answer carries, else (no token, or one
    naming no living account) the first account that sends it; and a holder whose row gives
    no access any more loses it to the other living account whose token a live answer
    carries (the subscription was bought again, for that account). When the token names
    another account, the purchase is recorded on that account by this very request (and
    acknowledged, for Google), so the reader who paid is on the plan although another
    reader's session delivered it;
  - ``422 purchase_invalid``: the store itself says it is not a purchase Mothli honours (not
    this app, not one of the two products, shared through Family Sharing, a Google purchase
    over for more than 60 days, a test purchase where STORE_TEST_PURCHASES is off), or the
    reference is not an Apple transaction id at all.

  Never final: ``502 store_unreachable`` (the store could not be asked, is not switched on
  here, does not know the reference (a purchase made a moment ago may not be known yet: Apple's
  "transaction id not found" in both environments, Google's 404), still waits for the payment
  (Google's pending purchase), or the purchase could not be written, as while its row is still
  that of an account being erased: nothing was written), ``422 request_invalid`` (a body that
  is not this route's, or a Google reference that is not printable text of a token's length:
  it judges no purchase; what a purchase token looks like is Google's to say), ``429
  purchase_rate_limited`` and ``503 store_busy`` with ``Retry-After`` (the bounds of
  ``app.hosted.store_guard``, on what one account and everyone together may have the stores
  asked) and every other answer. Money already taken is never refused for AI consent, and a
  reader waiting to be erased, or on probation, is answered as anyone
  (``_bearer_owner_any_state``): the purchase is recorded, and goes with the account if it is
  erased.

Kept true by asking again: the regular check (``app.hosted.store_check``, hourly), and the plan
sheet, which asks again, at most ``INLINE_CALLS`` times, about a subscription whose period has
passed or which was last asked about long ago (``refresh_stale``), so a renewal shows at once;
it backs off from a store that does not answer. No store notifications are received (ADR 0058).

Nothing logged holds a purchase token, a transaction id or an account.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.hosted.auth.api import _NO_STORE
from app.hosted.store_api import (
    ACCESS,
    PurchaseInvalid,
    ReferenceRefused,
    StoreAnswer,
    StoreClient,
    StoreUnreachable,
    google_original_id,
)
from app.hosted.store_guard import StoreGuard, digest_of
from app.hosted.tenant.api import _bearer_owner_any_state
from app.hosted.tenant.models import OwnerId

_LOG = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["hosted-billing"])

MAX_BODY = 4 * 1024
# How far past period_ends_at a subscription still gives access (reader_plan_state, migration
# 0054): the hourly check brings a renewal within it. Only one the store calls active or in its
# grace period gives access: one whose payment the store retries after that (Apple's billing
# retry, Google's account hold) gives none, as both stores say.
TOLERANCE = timedelta(hours=2)
# The same rule in SQL, for the reader's own rows.
LIVE_SQL = "(status IN ('active', 'grace') AND period_ends_at + interval '2 hours' > now())"
# One plan (ADR 0058): what keeps the web from selling a second. A subscription that gives access,
# and one that gives none while the store still retries its payment and it is set to renew: the
# store may yet charge for it, so the reader fixes the payment there. Once it no longer renews
# (the reader cancelled it) the web sells again; once the store gives up it is ``ended``.
#
# A retried payment is believed for RETRY_DAYS past the period's end and no longer: both stores
# stop trying within 60 days, so a row still ``retrying`` after that is one no store has been
# heard about since (a store switched off, or one that never answers), and it must not keep
# its reader from the web's checkout for ever. Nor does one of a store that is switched off
# here, which nobody can ask (``on``: the stores switched on; None where that is not looked at).
RETRY_DAYS = 60
RETRIED_SQL = (f"(status = 'retrying' AND period_ends_at + interval '{RETRY_DAYS} days' > now()"
               " AND (%s::text[] IS NULL OR provider = ANY(%s::text[])))")
HELD_SQL = f"({LIVE_SQL} OR ({RETRIED_SQL} AND auto_renews))"
# Subscriptions whose access ended within this many days are still asked about by the regular
# check: a reader may renew after a lapse, in the store, without opening the app.
RECENT_DAYS = 35
# The plan sheet asks the store again about at most this many subscriptions per request (one
# short call each, no retry), no second one once INLINE_BUDGET_SECONDS have gone, each not more
# often than every STALE_AFTER_SECONDS, and about a live one asked about more than CHECK_AFTER
# ago.
INLINE_CALLS = 2
INLINE_BUDGET_SECONDS = 3.0
STALE_AFTER_SECONDS = 60
CHECK_AFTER = timedelta(hours=12)
# Where each store's subscriptions are managed: the reader cancels there, never here.
# What a purchase is told to wait when every place for a conversation with a store is taken.
BUSY_SECONDS = 5
MANAGE_AT = {"apple": "app_store", "google": "google_play"}
PLATFORM_STORE = {"ios": "apple", "android": "google"}
_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 58))"


def gives_access(status: str, ends: datetime | None, now: datetime) -> bool:
    """Whether a stored subscription makes its reader paying now (as reader_plan_state)."""
    return status in ACCESS and ends is not None and ends + TOLERANCE > now


def retried(provider: str, status: str, ends: datetime | None, now: datetime,
            on=None) -> bool:
    """Whether a stored subscription is one whose payment its store still retries, as far as
    Mothli believes it (``RETRIED_SQL``): for RETRY_DAYS past its period, in a store switched
    on here."""
    return (status == "retrying" and ends is not None
            and ends + timedelta(days=RETRY_DAYS) > now and (on is None or provider in on))


class StoreConfigurationError(RuntimeError):
    """A store's key file cannot be used: startup stops, naming the setting, never a value."""


class StorePurchaseIn(BaseModel):
    """A purchase the app made, for the server to ask the store about. ``product`` is the
    app's belief and decides nothing (the store says which plan was bought); null or absent for
    a purchase whose plan the app cannot know."""

    model_config = ConfigDict(extra="forbid")
    store: Literal["apple", "google"]
    product: Literal["monthly", "yearly"] | None = None
    reference: str = Field(min_length=1, max_length=2048)


class PlanSourceOut(BaseModel):
    """One source of the reader's plan: something that pays for it now, or a store
    subscription whose payment the store is still retrying after its period ended (``retrying``
    true, ``next_date`` null), which pays for nothing: it can be listed while ``state`` is not
    ``paying``, so the app can say the last payment did not go through."""

    provider: Literal["gift", "paddle", "freemius", "apple", "google"]
    plan: Literal["monthly", "yearly", "gift"] | None
    renews: bool
    next_date: str | None
    retrying: bool
    manage_at: Literal["web", "app_store", "google_play"] | None


class AppleProductsOut(BaseModel):
    monthly: str
    yearly: str


class GoogleProductsOut(BaseModel):
    subscription: str
    monthly: str
    yearly: str


class StoreProductsOut(BaseModel):
    apple: AppleProductsOut | None
    google: GoogleProductsOut | None


class StoreOut(BaseModel):
    """For the apps alone: what their store sells, the account's binding token, and whether
    the reader may buy now (and why not)."""

    products: StoreProductsOut
    account_token: str
    can_buy: bool
    why_not: Literal["paying", "ai_consent", "deleting"] | None


class PlanOut(BaseModel):
    """What ``GET /api/billing/plan`` and a recorded store purchase answer. Documentation only:
    the routes build the answer, and a test checks it against this model."""

    state: Literal["new", "paying", "ended"]
    why: Literal["plan"] | None
    plan: Literal["monthly", "yearly", "gift"] | None
    next_date: str | None
    subscribed: bool
    cancel_scheduled: bool
    payment_retrying: bool
    paid_by: Literal["gift", "paddle", "freemius", "apple", "google"] | None
    sources: list[PlanSourceOut]
    manage: bool
    checkout: dict | None
    freemius_checkout: bool | None = None
    store: StoreOut | None


class EndingOut(BaseModel):
    """What ``GET /api/billing/ending`` answers: whether the Paddle plan won't renew and the
    day it is paid for until, and ``sources``: the reader's store subscriptions, live or with a payment
    being retried, in the shape of the plan's ``sources`` (a store plan keeps renewing until the reader cancels it in
    the store; Mothli cannot)."""

    wont_renew: bool
    ends: str | None
    sources: list[PlanSourceOut] = Field(default_factory=list)


def _refusal_schema(title: str, codes: tuple[str, ...]) -> dict:
    return {"title": title, "type": "object", "required": ["detail"], "properties": {"detail": {
        "type": "object", "required": ["code"],
        "properties": {"code": {"enum": list(codes), "type": "string"}}}}}


PURCHASE_RESPONSES = {
    200: {"model": PlanOut, "description": "Recorded (or recorded before): the plan. Final: "
                                            "the app finishes the purchase with its store"},
    403: {"description": "app_only (the browser's cookie), entry_pending"},
    409: {"description": "The purchase belongs to another account. Final", "content": {
        "application/json": {"schema": _refusal_schema("StorePurchaseOtherAccount",
                                                       ("purchase_other_account",))}}},
    413: {"description": "The body is larger than 4 KiB"},
    422: {"description": "purchase_invalid: the store says it is not a purchase Mothli honours, "
                         "or the reference is not an Apple transaction id at all (final). "
                         "request_invalid: the body is not this route's, or the reference is "
                         "not text a store can be asked about (judges no purchase: the app "
                         "keeps it)", "content": {
        "application/json": {"schema": _refusal_schema("StorePurchaseInvalid",
                                                       ("purchase_invalid",
                                                        "request_invalid"))}}},
    429: {"description": "Too many purchases sent by this account for now (20 requests in 10 "
                         "minutes, or 10 different references no store has vouched for in an "
                         "hour); Retry-After says when. Nothing was judged: the app keeps the "
                         "purchase and sends it again", "content": {
        "application/json": {"schema": _refusal_schema("StorePurchaseRateLimited",
                                                       ("purchase_rate_limited",))}}},
    503: {"description": "The server is asking the stores as much as it lets itself; "
                         "Retry-After says when. Nothing was judged: the app keeps the "
                         "purchase and sends it again", "content": {
        "application/json": {"schema": _refusal_schema("StoreBusy", ("store_busy",))}}},
    502: {"description": "The store could not be asked, is not switched on here, does not know "
                         "the reference (yet), or still waits for the payment; nothing was "
                         "recorded and the app sends the purchase again", "content": {
        "application/json": {"schema": _refusal_schema("StoreUnreachable",
                                                       ("store_unreachable",))}}},
}


# ---- the clients ---------------------------------------------------------------------------------


def load_store_clients(settings) -> dict[str, StoreClient]:
    """The clients of the stores switched on, their key files read now: what the web process
    and the regular check use. StoreConfigurationError names a setting that cannot be used."""
    from app.hosted.apple_store import AppleStore
    from app.hosted.google_play import GooglePlay

    clients: dict[str, StoreClient] = {}
    if settings.stores_on() and settings.hosted_billing_dsn is None:
        raise StoreConfigurationError("store purchases require HOSTED_BILLING_DSN")
    try:
        if settings.store_on("apple"):
            clients["apple"] = AppleStore.from_settings(settings)
        if settings.store_on("google"):
            clients["google"] = GooglePlay.from_settings(settings)
    except ValueError as exc:
        raise StoreConfigurationError(str(exc)) from None
    return clients


def store_clients(state) -> dict[str, StoreClient]:
    """The app's store clients (tests put stand-ins in their place)."""
    clients = getattr(state, "store_clients", None)
    if clients is None:
        clients = state.store_clients = load_store_clients(state.settings)
    return clients


def store_guard(state) -> StoreGuard:
    """The app's bounds on what is asked of the stores (``StoreGuard``), one per app."""
    guard = getattr(state, "store_guard", None)
    if guard is None:
        guard = state.store_guard = StoreGuard()
    return guard


# ---- writing what a store answered --------------------------------------------------------------


def _status(answer: StoreAnswer, now: datetime) -> str:
    """The status kept. One that gives access is kept as the store said it while its period,
    with the tolerance, lasts (``reader_plan_state`` counts the time); past that it is ended
    (Google's cancelled subscription past its expiry, say), so it is not asked about for ever."""
    if answer.status in ACCESS and (answer.period_ends_at is None
                                    or answer.period_ends_at + TOLERANCE <= now):
        return "ended"
    return answer.status


def _set_owner(conn, owner: uuid.UUID) -> None:
    conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))


_KEPT = "status, period_ends_at, auto_renews, product"
_ROW = "owner_id=%s AND provider=%s AND original_id=%s"


def _changed(before, status: str, answer: StoreAnswer) -> bool:
    """Whether anything a reader would notice changed (status, end, renewing, product)."""
    return before is None or tuple(before) != (status, answer.period_ends_at,
                                               answer.auto_renews, answer.product)


def _insert(conn, owner: uuid.UUID, answer: StoreAnswer, now: datetime) -> bool:
    """Insert the reader's row for ``answer``, or bring their own up to date. A row another
    account holds is not this reader's to see or change (row-level security refuses it)."""
    status = _status(answer, now)
    before = conn.execute(
        f"SELECT {_KEPT} FROM public.plan_subscriptions WHERE {_ROW}",
        (owner, answer.provider, answer.original_id)).fetchone()
    conn.execute(
        "INSERT INTO public.plan_subscriptions AS held (owner_id, provider, environment,"
        " original_id, product, reference, status, period_ends_at, auto_renews, unacknowledged,"
        " checked_at, first_paid_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(),"
        " CASE WHEN %s THEN now() END)"
        " ON CONFLICT (provider, original_id) DO UPDATE SET environment=EXCLUDED.environment,"
        " product=EXCLUDED.product, reference=EXCLUDED.reference, status=EXCLUDED.status,"
        " period_ends_at=EXCLUDED.period_ends_at, auto_renews=EXCLUDED.auto_renews,"
        " unacknowledged=EXCLUDED.unacknowledged, checked_at=now(),"
        " first_paid_at=COALESCE(held.first_paid_at, EXCLUDED.first_paid_at)",
        (owner, answer.provider, answer.environment, answer.original_id, answer.product,
         answer.reference, status, answer.period_ends_at, answer.auto_renews,
         answer.unacknowledged, status in ACCESS))
    return _changed(before, status, answer)


def _record(conn, sender: uuid.UUID, answer: StoreAnswer) -> tuple[uuid.UUID | None, bool]:
    """Write what the store answered for the account the purchase belongs to: that account
    (None when nothing could be written) and whether anything a reader would notice changed.
    The caller holds the subscription's lock. Whose it is:

    - no living account holds it: the living account whose binding token the store's own
      answer carries, else (no token: bought outside the app, redeemed; or a token naming no
      living account) the sender;
    - an account holds it: that account keeps it while its row gives access, and whenever the
      answer carries no token, its own, or one naming no living account, or is not of a
      subscription that gives access now;
    - but a holder whose row gives no access any more loses it to the other living account
      whose token a live answer carries: the store says the subscription was bought again, for
      that account. (Apple keeps one original transaction id for an Apple ID's subscriptions
      in a group through every lapse and new purchase: a phone that changed hands between two
      accounts pays for the one signed in when it paid.) There is one row per subscription, so
      the old holder's goes and the new one is made, in this transaction.

    None: the row is still that of an account being erased (no longer a living account, its
    rows not yet gone), which row-level security lets nobody else write."""
    now = conn.execute("SELECT now()").fetchone()[0]
    holder, named = conn.execute(
        "SELECT holder, named FROM public.store_purchase_holders(%s, %s, %s)",
        (answer.provider, answer.original_id, answer.account_token)).fetchone()
    whose = holder or named or sender
    try:
        with conn.transaction():
            moved = False
            if holder is not None and named is not None and named != holder \
                    and _status(answer, now) in ACCESS:
                _set_owner(conn, holder)
                moved = conn.execute(
                    f"DELETE FROM public.plan_subscriptions WHERE {_ROW}"
                    f" AND {LIVE_SQL} IS NOT TRUE RETURNING 1",
                    (holder, answer.provider, answer.original_id)).fetchone() is not None
                if moved:
                    whose = named
            _set_owner(conn, whose)
            # The reader's plan row, so every account with a store subscription has one (the
            # measure command lists readers by it), marked for good as one that had a store
            # plan: the row below may leave this account one day, and its reader is then one
            # whose plan ended, not a new reader (reader_plan_state).
            conn.execute("INSERT INTO public.reader_plans AS kept (owner_id, had_store_plan)"
                         " VALUES (%s, true) ON CONFLICT (owner_id) DO UPDATE"
                         " SET had_store_plan=true WHERE NOT kept.had_store_plan", (whose,))
            changed = _insert(conn, whose, answer, now)
    except psycopg.errors.InsufficientPrivilege:
        return None, False
    return whose, changed or moved


def _end_linked(dsn: str, answer: StoreAnswer) -> None:
    """Google: a purchase that replaces another (``linkedPurchaseToken``: a change of plan, the
    same subscription bought again) is the one that counts from now on, as Google says; the
    replaced token's row, whoever holds it, goes, so one payment is never two live rows. It is
    removed rather than marked ended: the regular check asks about ended rows for a while, and
    whatever Google still answered for the old token would bring it back."""
    if answer.provider != "google" or not answer.linked_reference:
        return
    old = google_original_id(answer.linked_reference)
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute(_LOCK, (f"google:{old}",))
        holder = conn.execute(
            "SELECT holder FROM public.store_purchase_holders('google', %s, NULL)",
            (old,)).fetchone()[0]
        if holder is not None:
            _set_owner(conn, holder)
            conn.execute(f"DELETE FROM public.plan_subscriptions WHERE {_ROW}",
                         (holder, "google", old))


def _acknowledge(dsn: str, client: StoreClient, whose: uuid.UUID, answer: StoreAnswer) -> None:
    """Acknowledge a paid purchase Google still waits on, and note that it is done. Google
    refunds one nobody acknowledged within three days, and the app does not acknowledge a
    purchase answered 409: so it is done here, for whichever account it was recorded on. A
    failure leaves the row marked, and the regular check takes marked rows first."""
    if not (answer.unacknowledged and answer.status in ACCESS):
        return
    if client.acknowledge(answer):
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
            _set_owner(conn, whose)
            conn.execute(f"UPDATE public.plan_subscriptions SET unacknowledged=false WHERE {_ROW}",
                         (whose, answer.provider, answer.original_id))


def asking_at(dsn: str) -> datetime:
    """The database's own clock, read before a store is asked about a purchase to record: what
    ``claim`` compares rows' ``checked_at`` with (the same clock on both sides)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        return conn.execute("SELECT clock_timestamp()").fetchone()[0]


def _written_since(conn, answer: StoreAnswer, asked_at: datetime) -> bool:
    """Whether the subscription's row was written in a transaction begun after ``asked_at``
    (its ``checked_at``): by another claim or a check, whose answer the store gave later than
    the one in hand. The caller holds the subscription's lock."""
    holder = conn.execute(
        "SELECT holder FROM public.store_purchase_holders(%s, %s, NULL)",
        (answer.provider, answer.original_id)).fetchone()[0]
    if holder is None:
        return False
    _set_owner(conn, holder)
    found = conn.execute(
        f"SELECT checked_at FROM public.plan_subscriptions WHERE {_ROW} FOR UPDATE",
        (holder, answer.provider, answer.original_id)).fetchone()
    return found is not None and found[0] >= asked_at


def claim(dsn: str, owner: uuid.UUID, answer: StoreAnswer, client: StoreClient | None = None,
          asked_at: datetime | None = None) -> Literal["claimed", "theirs", "later"]:
    """Record a purchase the store answered, for the account it belongs to (``_record``),
    which is not simply the one whose session sent it (a phone's store account outlives a
    sign-out: the app may send one reader's unfinished purchase under the next reader's
    session, and finishes it on the answer, so the payer is never credited by a later claim).

    ``claimed``: it is the sender's. ``theirs``: it is another account's, and was recorded
    there. ``later``: its row is still that of an account being erased, and nothing was
    written; once the purge has removed that account's rows it is the sender's, so nothing
    final is said meanwhile. Under one lock per subscription, in one transaction on the
    billing role; then a purchase it replaces is removed and, with ``client``, Google's
    purchase is acknowledged (the store is never asked inside a transaction).

    The store was asked before any of this, so the row may have been written meanwhile (another
    claim, a check) from an answer the store gave later. With ``asked_at`` (``asking_at``, read
    before the store was asked) the answer in hand is then dropped, as ``refresh`` drops its
    own, and nothing is written: ``later``, for whose it is and what it is now were not
    decided from this answer, and the app sends the purchase again."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        conn.execute(_LOCK, (f"{answer.provider}:{answer.original_id}",))
        if asked_at is not None and _written_since(conn, answer, asked_at):
            return "later"
        whose, _ = _record(conn, owner, answer)
    if whose is None:
        return "later"
    _end_linked(dsn, answer)
    if client is not None:
        _acknowledge(dsn, client, whose, answer)
    return "claimed" if whose == owner else "theirs"


def refresh(dsn: str, client: StoreClient, owner: uuid.UUID, provider: str,
            original_id: str, *, quick: bool = False) -> bool:
    """Ask the store again about one stored subscription of ``owner`` and keep its answer;
    whether anything changed. A store that no longer finds it, or no longer vouches for it
    (``PurchaseInvalid``), ends it: Apple's advice for a transaction id it stops finding is to
    unlock nothing. Raises StoreUnreachable, with nothing written.

    The store is never asked inside a database transaction, so the row may change while it
    answers (a claim, another check): the answer is written only if the row is still as it was
    read (its ``checked_at``, under the subscription's lock), and dropped otherwise, for what
    was written meanwhile is newer. Whose the subscription is follows the answer as for a claim
    (``_record``): a lapsed one the store says was bought again for another account moves to
    it, here too, rather than coming back to life for its old holder."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        found = conn.execute(
            f"SELECT reference, environment, checked_at FROM public.plan_subscriptions"
            f" WHERE {_ROW}", (owner, provider, original_id)).fetchone()
    if found is None:
        return False
    reference, environment, read_at = found

    def unchanged(conn) -> bool:
        conn.execute(_LOCK, (f"{provider}:{original_id}",))
        _set_owner(conn, owner)
        now = conn.execute(
            f"SELECT checked_at FROM public.plan_subscriptions WHERE {_ROW} FOR UPDATE",
            (owner, provider, original_id)).fetchone()
        return now is not None and now[0] == read_at

    try:
        answer = client.ask_again(reference, environment, original_id, quick=quick)
    except PurchaseInvalid:
        with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
            if not unchanged(conn):
                return False
            ended = conn.execute(
                f"UPDATE public.plan_subscriptions SET status='ended', auto_renews=false"
                f" WHERE {_ROW} AND status NOT IN ('ended', 'revoked') RETURNING 1",
                (owner, provider, original_id)).fetchone()
            conn.execute(f"UPDATE public.plan_subscriptions SET checked_at=now() WHERE {_ROW}",
                         (owner, provider, original_id))
        return ended is not None
    if answer.original_id != original_id or answer.provider != provider:
        raise StoreUnreachable("the store answered about another subscription")
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        if not unchanged(conn):
            return False
        whose, changed = _record(conn, owner, answer)
    if whose is None:
        return False
    _end_linked(dsn, answer)
    _acknowledge(dsn, client, whose, answer)
    return changed


def note_asked(dsn: str, owner: uuid.UUID, provider: str, original_id: str) -> None:
    """A store was asked about this subscription and could not answer: only ``checked_at``
    moves. For the regular check, the subscription goes to the back of its queue, so one the
    store cannot answer for never keeps the others waiting; for the plan sheet, it is not asked
    about again for STALE_AFTER_SECONDS. Nothing a reader sees changes."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        conn.execute(f"UPDATE public.plan_subscriptions SET checked_at=now() WHERE {_ROW}",
                     (owner, provider, original_id))


def stale(dsn: str, owner: uuid.UUID, providers) -> list[tuple[str, str]]:
    """The reader's subscriptions the plan sheet asks the store about again: in a store switched
    on here, not asked about in the last minute, and either live with its period passed or not
    asked about for CHECK_AFTER, or ended within RECENT_DAYS (a renewal after a lapse)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        return [tuple(row) for row in conn.execute(
            "SELECT provider, original_id FROM public.plan_subscriptions"
            " WHERE owner_id=%s AND provider = ANY(%s)"
            " AND checked_at < now() - make_interval(secs => %s)"
            " AND ((status IN ('active', 'grace', 'retrying')"
            "       AND (period_ends_at IS NULL OR period_ends_at <= now()"
            "            OR checked_at < now() - make_interval(secs => %s)))"
            "      OR (status IN ('ended', 'revoked')"
            "          AND period_ends_at > now() - make_interval(days => %s)))"
            " ORDER BY checked_at LIMIT %s",
            (owner, list(providers), STALE_AFTER_SECONDS, int(CHECK_AFTER.total_seconds()),
             RECENT_DAYS, INLINE_CALLS)).fetchall()]


def refresh_stale(dsn: str, clients: dict[str, StoreClient], owner: uuid.UUID,
                  clock=time.monotonic, guard: StoreGuard | None = None) -> None:
    """The plan sheet's bounded re-ask: never raises; at most INLINE_CALLS subscriptions, one
    short call each; no second one once INLINE_BUDGET_SECONDS have gone; none while every place
    for a conversation with a store is taken (``StoreGuard``); and it stops at the first store
    that cannot be reached, which then backs off: that subscription is not asked about again
    for STALE_AFTER_SECONDS (``note_asked``) and no plan sheet asks that store for the guard's
    pause, so during a store's outage the plan is answered at once from what is stored (the
    hourly check goes on asking)."""
    started = clock()
    try:
        for provider, original_id in stale(dsn, owner, clients):
            if clock() - started > INLINE_BUDGET_SECONDS:
                return
            if guard is not None and (guard.paused(provider) or not guard.enter()):
                continue
            try:
                refresh(dsn, clients[provider], owner, provider, original_id, quick=True)
            except StoreUnreachable:
                if guard is not None:
                    guard.pause(provider)
                note_asked(dsn, owner, provider, original_id)
                return
            finally:
                if guard is not None:
                    guard.leave()
    except Exception:  # noqa: BLE001 - the plan is answered from what is stored
        _LOG.warning("a store subscription could not be asked about again; the plan is answered "
                     "from what is stored")


def account_token(dsn: str, owner: uuid.UUID) -> uuid.UUID:
    """The account's binding token, made the first time it is asked for (never the owner id)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        conn.execute("INSERT INTO public.reader_plans (owner_id) VALUES (%s)"
                     " ON CONFLICT (owner_id) DO NOTHING", (owner,))
        conn.execute("UPDATE public.reader_plans SET store_account_token=%s, updated_at=now()"
                     " WHERE owner_id=%s AND store_account_token IS NULL", (uuid.uuid4(), owner))
        return conn.execute("SELECT store_account_token FROM public.reader_plans"
                            " WHERE owner_id=%s", (owner,)).fetchone()[0]


def store_holds(dsn: str, owner: uuid.UUID, on=None) -> bool:
    """Whether the web sells this reader no plan because of a store subscription: one that
    gives access now (as reader_plan_state counts it), or one whose payment the store still
    retries after its period while it is set to renew, for RETRY_DAYS at most and in a store
    switched on (``on``; ``HELD_SQL``; ``source_holds`` says the same of a listed source)."""
    stores = None if on is None else list(on)
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        return conn.execute(
            f"SELECT 1 FROM public.plan_subscriptions WHERE owner_id=%s AND {HELD_SQL}",
            (owner, stores, stores)).fetchone() is not None


def store_plans(dsn: str, owner: uuid.UUID, on=None) -> list[dict]:
    """For ``GET /api/billing/ending``: the reader's store subscriptions as ``sources``
    (``store_sources``) lists them: each that pays for the plan now, and one whose payment the
    store still retries. Mothli cannot stop a store's renewal; the reader does that in the
    store (ADR 0058)."""
    with psycopg.connect(dsn, connect_timeout=3) as conn, conn.transaction():
        _set_owner(conn, owner)
        rows = conn.execute(
            "SELECT provider, product, status, period_ends_at, auto_renews"
            " FROM public.plan_subscriptions WHERE owner_id=%s"
            " ORDER BY period_ends_at DESC NULLS LAST, provider", (owner,)).fetchall()
    return store_sources(rows, datetime.now(UTC), on)


# ---- what the plan sheet is told ----------------------------------------------------------------


def store_sources(rows, now: datetime, on=None) -> list[dict]:
    """The store sources of the plan, from the reader's rows (provider, product, status,
    period_ends_at, auto_renews), as ``GET /api/billing/plan``'s ``sources`` lists them.

    One that pays for the plan: ``next_date`` is the end of the paid period (the renewal, or
    the plan's last day when ``renews`` is false), or the end of the store's grace while it
    retries a payment within it (``retrying`` true). And one that pays for nothing: a
    subscription whose period is over while the store still retries its payment (Apple's
    billing retry, Google's account hold) is listed with ``retrying`` true and ``next_date``
    null, so the clients can say the last payment did not go through; it does not make the
    reader paying (``source_pays``). It is listed for RETRY_DAYS past its period and while its
    store is switched on here (``retried``; ``on``: the stores switched on, None for all):
    after that no store retries it, whatever the row still says, and the clients hold nothing
    back for it."""
    found = []
    for provider, product, status, ends, renews in rows:
        pays = gives_access(status, ends, now)
        if not pays and not retried(provider, status, ends, now, on):
            continue
        found.append({"provider": provider, "plan": product, "renews": bool(renews),
                      "next_date": ends.astimezone(UTC).isoformat() if pays else None,
                      "retrying": status in ("grace", "retrying"),
                      "manage_at": MANAGE_AT[provider]})
    return found


def source_pays(source: dict) -> bool:
    """Whether a listed source pays for the plan now. Every one does but a store subscription
    listed only because its payment is being retried after its period ended (no next date)."""
    return not (source["provider"] in MANAGE_AT and source["retrying"]
                and source["next_date"] is None)


def source_holds(source: dict) -> bool:
    """Whether a listed source keeps the web from selling a plan (``HELD_SQL``): a store's
    subscription that pays, or one whose payment is retried while it still renews."""
    return source["provider"] in MANAGE_AT and (
        source_pays(source) or (source["retrying"] and source["renews"]))


def products(settings) -> dict:
    return {
        "apple": {"monthly": settings.apple_product_monthly,
                  "yearly": settings.apple_product_yearly} if settings.store_on("apple") else None,
        "google": {"subscription": settings.google_play_subscription,
                   "monthly": settings.google_play_base_monthly,
                   "yearly": settings.google_play_base_yearly}
        if settings.store_on("google") else None,
    }


def why_not(*, deleting: bool, paying_elsewhere: bool, consent_refused: bool) -> str | None:
    if deleting:
        return "deleting"
    if paying_elsewhere:
        return "paying"
    if consent_refused:
        return "ai_consent"
    return None


# ---- the route ----------------------------------------------------------------------------------


def _refused(status: int, code: str, wait: int | None = None) -> JSONResponse:
    headers = dict(_NO_STORE)
    if wait is not None:
        headers["Retry-After"] = str(wait)
    return JSONResponse({"detail": {"code": code}}, status_code=status, headers=headers)


async def _capped(request: Request) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY):
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None
    return bytes(body)


# The body's schema for the API document, without the model's docstring (a maintainer's words:
# editing them is no API change). The route reads the body itself, to cap it before parsing.
_BODY_SCHEMA = {key: value for key, value in StorePurchaseIn.model_json_schema().items()
                if key != "description"}


@router.post("/store/purchases", responses=PURCHASE_RESPONSES,
             openapi_extra={"requestBody": {"required": True, "content": {
                 "application/json": {"schema": _BODY_SCHEMA}}}})
async def store_purchase(request: Request,
                         owner: OwnerId = Depends(_bearer_owner_any_state)) -> JSONResponse:
    from app.hosted.subscribe import plan_response

    raw = await _capped(request)
    if raw is None:
        return JSONResponse({"detail": "Request body too large"}, status_code=413,
                            headers=_NO_STORE)
    guard = store_guard(request.app.state)
    wait = guard.claim(owner.value)
    if wait is not None:
        return _refused(429, "purchase_rate_limited", wait)
    try:
        body = StorePurchaseIn.model_validate_json(raw)
    except ValidationError:
        # Not this route's body: no purchase was judged, so not one of the final answers.
        return _refused(422, "request_invalid")
    client = store_clients(request.app.state).get(body.store)
    if client is None:
        # That store is not switched on here: nothing it sold can be checked, and nothing is
        # decided about money that may have been taken.
        return _refused(502, "store_unreachable")
    digest = digest_of(body.store, body.reference)
    wait = guard.reference(owner.value, digest)
    if wait is not None:
        return _refused(429, "purchase_rate_limited", wait)
    wait = guard.look_up()
    if wait is not None:
        return _refused(503, "store_busy", wait)
    if not guard.enter():
        return _refused(503, "store_busy", BUSY_SECONDS)
    dsn = request.app.state.settings.hosted_billing_dsn.get_secret_value()
    try:
        try:
            # Before the store is asked: a row written after this is newer than its answer.
            asked_at = await run_in_threadpool(asking_at, dsn)
        except psycopg.Error:
            _LOG.warning("a store purchase could not be recorded; the app sends it again")
            return _refused(502, "store_unreachable")
        try:
            # body.product is not read: the store's answer names the plan.
            answer = await run_in_threadpool(client.look_up, body.reference)
        except PurchaseInvalid:
            return _refused(422, "purchase_invalid")
        except ReferenceRefused:
            # Refused here for its shape, before any store was asked: no purchase was judged.
            return _refused(422, "request_invalid")
        except StoreUnreachable:
            return _refused(502, "store_unreachable")
        guard.verified(owner.value, digest)
        try:
            # Whatever the store says the purchase is now is recorded (one that has expired or
            # was refunded gives its account nothing, and the plan answered says so): only the
            # store's own "not a purchase of ours" is refused as invalid. A purchase Google
            # still waits to have acknowledged is acknowledged, for whichever account it was
            # recorded on (``_acknowledge``).
            outcome = await run_in_threadpool(claim, dsn, owner.value, answer, client,
                                              asked_at)
        except psycopg.Error:
            _LOG.warning("a store purchase could not be recorded; the app sends it again")
            return _refused(502, "store_unreachable")
    finally:
        guard.leave()
    if outcome == "later":
        return _refused(502, "store_unreachable")
    if outcome != "claimed":
        return _refused(409, "purchase_other_account")
    return await plan_response(request, owner, getattr(request.state, "mothli_session", None),
                               refresh=False)
