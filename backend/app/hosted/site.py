"""Public site details and cached live prices for the two Polar products."""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.config import _items
from app.hosted.auth.api import _NO_STORE
from app.hosted.polar_api import PolarApi, PolarRefused, PolarUnavailable
from app.hosted.subscribe import polar_api
from app.llm.client import _OPENAI_DEFAULT_BASE as OPENAI_DEFAULT_BASE
from app.llm.client import detect_provider

router = APIRouter(prefix="/api", tags=["hosted-site"])

FRESH_SECONDS = 600.0
FAILED_SECONDS = 60.0
_AMOUNT = re.compile(r"[1-9][0-9]{0,14}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_HOST = re.compile(r"[a-z0-9.-]{1,100}")


def operator(settings) -> dict | None:
    """Who runs Mothli, as the terms name them, or None while any detail is missing."""
    if not settings.operator_published():
        return None
    return {"legal_name": settings.operator_legal_name, "country": settings.operator_country,
            "contact_email": settings.operator_contact_email}


def writer(settings) -> str | None:
    """The AI company this server's chat sends readers' passages and questions to, by name, as
    the privacy page says it; None where the chat is not open here. Read from the same settings,
    by the same rule, that choose the model client (``LLMClient`` over ``Settings.llm_env``,
    ``app.llm.client.detect_provider``): an Anthropic key wins; otherwise an OpenAI key goes to
    OpenAI, unless ``OPENAI_BASE_URL`` points elsewhere, when the service is named by its host.
    A name only: never a key, a model or a full address."""
    if settings.deployment_mode != "hosted" or not settings.companion_chat():
        return None
    provider = detect_provider(settings.llm_env())
    if provider == "anthropic":
        return "Anthropic"
    if provider != "openai-compatible":
        return None
    base = (settings.openai_base_url or "").strip()
    if not base or base.rstrip("/") == OPENAI_DEFAULT_BASE:
        return "OpenAI"
    host = urlsplit(base).hostname
    return host if host and _HOST.fullmatch(host) else None


def sold_prices(settings) -> tuple[str, str] | None:
    """The monthly and yearly price ids sold now, or None where no figure can be read."""
    monthly = _items(settings.polar_price_monthly)
    yearly = _items(settings.polar_price_yearly)
    if settings.polar_api_key is None or not monthly or not yearly:
        return None
    return monthly[0], yearly[0]


def _price(entity: dict, price_id: str, interval: str) -> tuple[str, str] | None:
    """A price's amount (in the currency's smallest unit) and currency, if it is the price asked
    for, active, and billed once every ``interval``."""
    if (entity.get("id") != price_id or entity.get("is_archived") is not False
            or entity.get("recurring_interval") != interval
            or entity.get("recurring_interval_count") != 1):
        return None
    prices = [p for p in entity.get("prices") or [] if isinstance(p, dict)
              and not p.get("is_archived") and p.get("amount_type") == "fixed"]
    if len(prices) != 1:
        return None
    amount = str(prices[0].get("price_amount"))
    currency = str(prices[0].get("price_currency")).upper()
    if not _AMOUNT.fullmatch(amount) or not _CURRENCY.fullmatch(currency):
        return None
    return amount, currency


def read_plan(api: PolarApi, monthly_id: str, yearly_id: str) -> dict | None:
    """The two prices from Polar, or None if either cannot be read or they do not agree."""
    try:
        monthly = _price(api.price(monthly_id), monthly_id, "month")
        yearly = _price(api.price(yearly_id), yearly_id, "year")
    except (PolarUnavailable, PolarRefused, ValueError):
        return None
    if monthly is None or yearly is None or monthly[1] != yearly[1]:
        return None
    return {"currency": monthly[1], "monthly": monthly[0], "yearly": yearly[0]}


class PlanFigures:
    """The prices read from Polar, kept for a while (see the module's note)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._value: dict | None = None
        self._until = float("-inf")

    def get(self, ids: tuple[str, str], api: Callable[[], PolarApi]) -> dict | None:
        if self._clock() < self._until:
            return self._value
        if not self._lock.acquire(blocking=False):
            # Another visitor's read is under way: answer from what is kept, if still good.
            return self._value if self._clock() < self._until else None
        try:
            if self._clock() >= self._until:
                value = read_plan(api(), *ids)
                self._value = value
                self._until = self._clock() + (FRESH_SECONDS if value else FAILED_SECONDS)
            return self._value
        finally:
            self._lock.release()


async def site_answer(request: Request) -> dict:
    """The operator's details, the plan's two prices and the chat's AI company, each or None, and
    the ways of signing in open here: what ``GET /api/site`` answers and what the public pages' HTML is filled with
    (``public_pages``), from the same prices kept."""
    settings = request.app.state.settings
    plan = None
    ids = sold_prices(settings)
    if ids is not None:
        figures = getattr(request.app.state, "plan_figures", None)
        if figures is None:
            figures = request.app.state.plan_figures = PlanFigures()
        plan = await run_in_threadpool(figures.get, ids, lambda: polar_api(request))
    return {"operator": operator(settings), "plan": plan, "writer": writer(settings),
            # ADR 0050: the ways of signing in open here, in the order the screens show them.
            "sign_in_methods": list(settings.sign_in_method_values()),
            # ADR 0053: ways kept for the readers who already use them ("More ways to sign in").
            "sign_in_methods_existing": list(settings.sign_in_existing_values())}


@router.get("/site")
async def site(request: Request) -> JSONResponse:
    """Public, no session: the operator's details, the plan's two prices and the chat's AI
    company, each or null."""
    return JSONResponse(await site_answer(request), headers=_NO_STORE)
