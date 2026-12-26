"""Whether the AI accounts Mothli pays for still answer: the writer's and the checker's (TypeSafe).

One small real call to each, through the clients and the model readers' replies use, holding no
book text and nothing of any reader. The writer's free models endpoint (``LLMClient.probe``) is no
use here: it still answers when the account has no credit left. An account that says it has no
credit, or refuses the key, is reported at once; anything else is asked twice more first, so one
lost or garbled answer is not an email. The writer's answer is capped at 256 tokens. The calls are not in
the cost ledger, which books every call to a reader or a book.

Run in the web container from the server's crontab (``deploy/setup.sh cron``; runbook, step 6a):

    docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.ai_check

It prints one line, ``writer (openai-compatible): answers; checker (typesafe): answers``, and
stops with status 1 when either does not. With no AI key set there is nothing to check.
"""

from __future__ import annotations

import sys
import time

from openai import RateLimitError

from app.llm.client import ProviderUnavailable, _out_of_quota
from app.llm.factory import PlatformClientsUnavailable, build_platform_clients
from app.llm.jev import JevUnavailable

PAUSES = (20, 60)
ACCOUNT_REFUSED = {"no_credits": "no credit left", "unauthorized": "the key is refused"}


def _reason(exc: Exception) -> str:
    if isinstance(exc, JevUnavailable):
        return exc.reason
    if not isinstance(exc, ProviderUnavailable):
        return type(exc).__name__       # an answer the client could not read; never its text
    if isinstance(exc.__cause__, RateLimitError) and _out_of_quota(exc.__cause__):
        return "no_credits"
    return "unauthorized" if exc.kind == "authentication" else exc.kind


def problem(call, sleep=time.sleep) -> str | None:
    """What is wrong with the account ``call`` asks, in plain words, or None when it answers."""
    for pause in (*PAUSES, None):
        try:
            call()
            return None
        except Exception as exc:  # noqa: BLE001 - whatever went wrong, it did not answer
            reason = _reason(exc)
        if reason in ACCOUNT_REFUSED:
            return ACCOUNT_REFUSED[reason]
        if pause is None:
            return f"no usable answer ({reason})"
        sleep(pause)


def check(client, sleep=time.sleep) -> tuple[str, bool]:
    """The line to print, and whether both accounts answer."""
    accounts = {
        f"writer ({client.provider})": lambda: client.complete(
            "This is a connection test. Reply with exactly OK, with no other text.",
            "Check the connection.", tier="large", max_output_tokens=256),
        "checker (typesafe)": lambda: client.jev.evaluate(
            {"text": "OK"}, {"ok": {"type": "noul", "instructions": "Is `text` the word OK?",
                                    "criteria": {"true": "It is.", "false": "It is not."}}}),
    }
    found = {name: problem(call, sleep) for name, call in accounts.items()}
    return "; ".join(f"{name}: {wrong or 'answers'}" for name, wrong in found.items()), \
        not any(found.values())


def main() -> int:
    from app.config import Settings

    settings = Settings()
    if not (settings.openai_api_key or settings.anthropic_api_key):
        print("no AI key is set: nothing to check", flush=True)
        return 0
    try:
        client = build_platform_clients(settings)
    except PlatformClientsUnavailable as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    line, answers = check(client)
    print(line, flush=True)
    return 0 if answers else 1


if __name__ == "__main__":
    raise SystemExit(main())
