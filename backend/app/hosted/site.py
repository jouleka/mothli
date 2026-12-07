"""Public operator details and cached web subscription prices."""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.hosted.auth.api import _NO_STORE
from app.llm.client import _OPENAI_DEFAULT_BASE as OPENAI_DEFAULT_BASE
from app.llm.client import detect_provider

router = APIRouter(prefix="/api", tags=["hosted-site"])

FRESH_SECONDS = 600.0
FAILED_SECONDS = 60.0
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


class PlanFigures:
    """Cache provider prices briefly and avoid concurrent requests."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._value: dict | None = None
        self._until = float("-inf")

    def cached(self, load: Callable[[], dict | None]) -> dict | None:
        if self._clock() < self._until:
            return self._value
        if not self._lock.acquire(blocking=False):
            # Another visitor's read is under way: answer from what is kept, if still good.
            return self._value if self._clock() < self._until else None
        try:
            if self._clock() >= self._until:
                value = load()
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
    if settings.freemius_mode != "off":
        from app.hosted.freemius import catalog
        figures = getattr(request.app.state, "freemius_figures", None)
        if figures is None:
            figures = request.app.state.freemius_figures = PlanFigures()
        plan = await run_in_threadpool(figures.cached, lambda: catalog(settings))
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
