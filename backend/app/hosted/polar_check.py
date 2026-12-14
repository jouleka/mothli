"""Reconcile stored Polar subscriptions hourly and retry pending cancellations.

Run python -m app.hosted.polar_check inside the web container. Output is aggregate counts.
"""
from __future__ import annotations

import argparse
import sys
import time

import psycopg

from app.hosted.billing import Malformed, apply_message, read_subscription
from app.hosted.polar_api import PolarApi, PolarRefused, PolarUnavailable
from app.hosted.subscribe import cancel_owed, cancel_refunded, owes_cancel, refund_cancel_due


def plans_to_check(dsn: str, size: int) -> list[tuple]:
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        return conn.execute("SELECT reader, subscription FROM public.polar_plans_to_check(%s)",
                            (size,)).fetchall()


def check(dsn: str, api: PolarApi, prices: frozenset[str], *, size: int, pause: float,
          sleep=time.sleep) -> tuple[int, int, int]:
    """Fetch and apply up to ``size`` stored subscriptions; (checked, changed, failed)."""
    checked = changed = failed = 0
    for index, (reader, subscription) in enumerate(plans_to_check(dsn, size)):
        if index:
            sleep(pause)
        try:
            entity = api.subscription(subscription)
        except PolarUnavailable:
            failed += 1
            break
        except PolarRefused:
            failed += 1
            continue
        checked += 1
        if entity.get("id") != subscription:
            failed += 1
            continue
        try:
            message = read_subscription(entity, prices)
        except Malformed:
            failed += 1
            continue
        if message is not None and apply_message(dsn, message) == "applied":
            changed += 1
        # The cancel owed to a reader who asked to delete their account, until Polar's answer
        # brings the scheduled end (ADR 0045 step 7).
        if owes_cancel(dsn, reader):
            sleep(pause)
            outcome = cancel_owed(dsn, api, prices, reader)
            if outcome == "unavailable":
                failed += 1
                break
            if outcome == "locked":
                failed += 1
            elif outcome == "done":
                changed += 1
        # The immediate cancel of a plan a refund or a chargeback ended, until Polar's answer
        # says cancelled (migration 0044).
        if refund_cancel_due(dsn, reader) is not None:
            sleep(pause)
            outcome = cancel_refunded(dsn, api, prices, reader)
            if outcome == "unavailable":
                failed += 1
                break
            if outcome in ("locked", "refused"):
                failed += 1
            elif outcome == "done":
                changed += 1
    return checked, changed, failed


def main(argv: list[str] | None = None) -> int:
    from app.config import Settings

    parser = argparse.ArgumentParser(description="Check readers' Polar plans against Polar")
    parser.add_argument("--size", type=int, default=100,
                        help="at most this many plans in one run (default 100)")
    parser.add_argument("--pause", type=float, default=1.0,
                        help="seconds between two calls to Polar (default 1)")
    args = parser.parse_args(argv)
    if not 1 <= args.size <= 1000 or not 0.25 <= args.pause <= 60:
        parser.error("--size is 1 to 1000 and --pause 0.25 to 60 seconds")
    settings = Settings()
    if settings.polar_api_key is None or settings.hosted_billing_dsn is None:
        print("POLAR_API_KEY and HOSTED_BILLING_DSN are required", file=sys.stderr)
        return 2
    api = PolarApi(settings.polar_api_key.get_secret_value(), settings.polar_environment)
    try:
        checked, changed, failed = check(settings.hosted_billing_dsn.get_secret_value(), api,
                                         settings.polar_prices(), size=args.size,
                                         pause=args.pause)
    finally:
        api.close()
    print(f"checked {checked}, changed {changed}, failed {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
