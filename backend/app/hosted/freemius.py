"""Freemius hosted checkout and license synchronization for Mothli's web plan."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

import httpx
import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.hosted.auth.addresses import normalize_email
from app.hosted.auth.api import _NO_STORE, AuthenticatedSession
from app.hosted.billing import _raw_body
from app.hosted.subscribe import CheckoutIn, has_billing_commitment, read_plan
from app.hosted.tenant.api import _cookie_csrf_owner, _session
from app.hosted.tenant.models import OwnerId

router = APIRouter(prefix="/api/billing/freemius", tags=["hosted-billing"])
PRODUCT, PLAN, PRICING = "47921", "84416", "132962"
ID = re.compile(r"[1-9][0-9]{0,18}")
LICENSE_EVENTS = {
    "license.created", "license.updated", "license.extended", "license.shortened",
    "license.expired", "license.cancelled", "license.deleted", "license.plan.changed",
    "subscription.created", "subscription.cancelled", "subscription.renewal.failed",
    "subscription.renewal.failed.last",
}


def _dsn(settings):
    return settings.hosted_billing_dsn.get_secret_value()


def _secret(settings):
    return settings.freemius_secret_key.get_secret_value().encode()


def address_key(settings, email):
    address = normalize_email(email)
    if address:
        return hmac.digest(_secret(settings), b"mothli-checkout\0" + address.encode(), "sha256")
    return None


def checkout_url(settings, email, cycle):
    params = {"pricing_id": PRICING, "billing_cycle": "annual" if cycle == "yearly" else "monthly",
              "user_email": email, "readonly_user": "true", "hide_license_key": "true"}
    if settings.freemius_mode == "sandbox":
        timestamp = str(int(time.time()))
        source = timestamp.encode() + PRODUCT.encode() + _secret(settings)
        source += settings.freemius_public_key.encode() + b"checkout"
        # Freemius specifies MD5 for this sandbox-only checkout token.
        params.update(s_ctx_ts=timestamp, sandbox=hashlib.md5(source, usedforsecurity=False).hexdigest())
    return f"https://checkout.freemius.com/product/{PRODUCT}/plan/{PLAN}/?{urlencode(params)}"


def start(settings, owner, identity, cycle):
    if not settings.freemius_checkout_enabled:
        raise HTTPException(404, {"code": "plan_not_sold"})
    plan = read_plan(settings, owner)
    if has_billing_commitment(plan):
        raise HTTPException(409, {"code": "already_subscribed"})
    with psycopg.connect(_dsn(settings), connect_timeout=3) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        email = conn.execute("SELECT public.freemius_checkout_email(%s,%s)",
                             (owner, identity)).fetchone()[0]
        key = address_key(settings, email)
        if not key:
            raise HTTPException(409, {"code": "billing_email_required"})
        intent = conn.execute(
            "INSERT INTO public.reader_plans AS p(owner_id, fs_checkout_address, fs_checkout_since)"
            " VALUES (%s,%s,now()) ON CONFLICT(owner_id) DO UPDATE SET"
            " fs_checkout_since=CASE WHEN p.fs_checkout_address=EXCLUDED.fs_checkout_address"
            " AND p.fs_checkout_since > now()-interval '23 hours' THEN p.fs_checkout_since ELSE now() END, fs_checkout_address=EXCLUDED.fs_checkout_address,"
            " fs_cancel_owed=false"
            " WHERE p.refunded_at IS NULL OR p.paddle_status = 'canceled' RETURNING 1",
            (owner, key)).fetchone()
        if not intent:
            raise HTTPException(409, {"code": "cancellation_pending"})
    return checkout_url(settings, email, cycle)


@router.post("/checkout")
async def checkout(body: CheckoutIn, request: Request, owner: OwnerId = Depends(_cookie_csrf_owner),
                   session: AuthenticatedSession = Depends(_session)):
    try:
        url = await run_in_threadpool(start, request.app.state.settings, owner.value,
                                      session.principal.identity_id, body.plan)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, {"code": "billing_email_in_use"}) from None
    return JSONResponse({"url": url}, headers=_NO_STORE)


class Unavailable(Exception):
    """A provider response that must be retried instead of updating access."""


def api_call(settings, path, *, method="GET", missing_ok=False):
    try:
        response = httpx.request(method, f"https://api.freemius.com/v1/products/{PRODUCT}/{path}",
                                 headers={"Authorization": "Bearer " + settings.freemius_api_key.get_secret_value()},
                                 timeout=5)
        if missing_ok and response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or "error" in data:
            raise Unavailable
        return data
    except (httpx.HTTPError, ValueError):
        raise Unavailable from None


def catalog(settings):
    """Read the USD base amounts from Mothli's own pricing tier."""
    try:
        price = api_call(settings, f"plans/{PLAN}/pricing/{PRICING}.json")
        if (str(price.get("id")) != PRICING or str(price.get("plan_id")) != PLAN
                or str(price.get("currency")).upper() != "USD" or price.get("is_hidden")):
            return None
        result = {"currency": "USD"}
        for term, field in (("monthly", "monthly_price"), ("yearly", "annual_price")):
            minor = Decimal(str(price.get(field))) * 100
            if not minor.is_finite() or not 0 < minor < 10**12 or minor != int(minor):
                return None
            result[term] = str(int(minor))
        return result
    except (Unavailable, InvalidOperation):
        return None


def timestamp(raw):
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise Unavailable from None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def sync(settings, license_id, deleted=False):
    """Serialize reads per license. A duplicate or late event reads today's provider state."""
    with psycopg.connect(_dsn(settings), connect_timeout=3) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("freemius:" + license_id,))
        license = api_call(settings, f"licenses/{license_id}.json", missing_ok=deleted)
        owner = conn.execute("SELECT public.freemius_holder(%s,NULL,NULL)", (license_id,)).fetchone()[0]
        revoked = license is None
        if license is not None:
            env = "1" if settings.freemius_mode == "sandbox" else "0"
            if str(license.get("id")) != license_id or str(license.get("plugin_id")) != PRODUCT:
                raise Unavailable
            environment = str(license.get("environment"))
            if environment not in ("0", "1"):
                raise Unavailable
            if environment != env:
                return
            if license.get("is_cancelled") not in (True, False, 0, 1):
                raise Unavailable
            revoked = (bool(license["is_cancelled"]) or str(license.get("plan_id")) != PLAN
                       or str(license.get("pricing_id")) != PRICING)
        if revoked:
            if owner:
                conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
                conn.execute(
                    "UPDATE public.freemius_licenses SET expires_at=NULL,next_payment_at=NULL,"
                    " renews=false,checked_at=now() WHERE owner_id=%s AND license_id=%s",
                    (owner, license_id))
            return
        sub = api_call(settings, f"licenses/{license_id}/subscription.json")
        cycle = {"1": "monthly", "12": "yearly"}.get(str(sub.get("billing_cycle")))
        if not cycle or str(sub.get("license_id")) != license_id or str(sub.get("environment")) != env:
            raise Unavailable
        expires = timestamp(license.get("expiration"))
        renews = bool(sub.get("next_payment")) and not sub.get("canceled_at")
        if not owner:
            user_id = str(license.get("user_id"))
            if not ID.fullmatch(user_id):
                raise Unavailable
            user = api_call(settings, f"users/{user_id}.json")
            if str(user.get("id")) != user_id:
                raise Unavailable
            key = address_key(settings, user.get("email"))
            owner = conn.execute("SELECT public.freemius_holder(%s,%s,%s)",
                                 (license_id, key, timestamp(license.get("created")))).fetchone()[0]
        if not owner:
            return
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        owed = conn.execute("SELECT fs_cancel_owed FROM public.reader_plans WHERE owner_id=%s FOR UPDATE",
                            (owner,)).fetchone()
        if owed and owed[0] and renews:
            cancelled = api_call(settings, f"licenses/{license_id}/subscription.json", method="DELETE")
            if str(cancelled.get("license_id")) != license_id or not cancelled.get("canceled_at"):
                raise Unavailable
            renews = False
        conn.execute(
            "INSERT INTO public.freemius_licenses(owner_id,license_id,expires_at,cycle,renews,next_payment_at)"
            " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(license_id) DO UPDATE SET"
            " expires_at=EXCLUDED.expires_at,cycle=EXCLUDED.cycle,renews=EXCLUDED.renews,"
            " next_payment_at=EXCLUDED.next_payment_at,checked_at=now()",
            (owner, license_id, expires, cycle, renews, timestamp(sub["next_payment"]) if renews else None))
        conn.execute("UPDATE public.reader_plans SET first_paid_at=COALESCE(first_paid_at,now()),"
                     " updated_at=now() WHERE owner_id=%s", (owner,))


@router.post("/webhook")
async def webhook(request: Request):
    settings = request.app.state.settings
    raw = await _raw_body(request)
    if raw is None:
        raise HTTPException(413)
    signature = request.headers.get("x-signature", "")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", signature) or not hmac.compare_digest(
            hmac.digest(_secret(settings), raw, "sha256"), bytes.fromhex(signature)):
        raise HTTPException(401)
    try:
        event = json.loads(raw)
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError
        if event["type"] not in LICENSE_EVENTS or str(event.get("plugin_id", PRODUCT)) != PRODUCT:
            return Response(status_code=204)
        entity = (event.get("objects") or {}).get("license")
        license_id = str(entity.get("id") if isinstance(entity, dict)
                         else (event.get("data") or {}).get("license_id"))
        if not ID.fullmatch(license_id):
            raise ValueError
    except (ValueError, AttributeError, UnicodeError):
        raise HTTPException(400) from None
    try:
        await run_in_threadpool(sync, settings, license_id, event["type"] == "license.deleted")
    except (Unavailable, psycopg.Error):
        raise HTTPException(503, "Retry this notification") from None
    return Response(status_code=204)


def owe_cancel(settings, owner):
    """Record the request before deletion so a delayed purchase notification also honors it."""
    with psycopg.connect(_dsn(settings), connect_timeout=3) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        conn.execute(
            "INSERT INTO public.reader_plans AS p(owner_id,fs_cancel_owed) VALUES (%s,true)"
            " ON CONFLICT(owner_id) DO UPDATE SET fs_cancel_owed=true",
            (owner,))


def cancel_for_deletion(settings, owner):
    with psycopg.connect(_dsn(settings), connect_timeout=3) as conn:
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        licenses = conn.execute("SELECT license_id FROM public.freemius_licenses WHERE owner_id=%s AND renews",
                                (owner,)).fetchall()
    for (license_id,) in licenses:
        try:
            sync(settings, license_id, deleted=True)
        except (Unavailable, psycopg.Error):
            # The hourly billing check retries. An owed renewal holds the account purge.
            pass


def reconcile(settings, size, pause):
    with psycopg.connect(_dsn(settings), connect_timeout=3) as conn:
        ids = conn.execute("SELECT * FROM public.freemius_due(%s)", (size,)).fetchall()
    failures = 0
    for index, (license_id,) in enumerate(ids):
        if index:
            time.sleep(pause)
        try:
            sync(settings, license_id, deleted=True)
        except (Unavailable, psycopg.Error):
            failures += 1
    return len(ids), failures
