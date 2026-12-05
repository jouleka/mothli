"""The regular check of readers' store subscriptions against the stores (ADR 0058).

No store notifications are received: what an App Store or Google Play subscription is now (a
renewal, an expiry, a grace period, a payment being retried, a refund) is learned by asking the
store again. Every hour this asks about up to ``--size`` stored subscriptions
(``store_subscriptions_to_check``, migration 0054: every live one, and every one whose access
ended within ``store_purchases.RECENT_DAYS`` days, since a reader may renew after a lapse; first
a paid purchase Google still waits to have acknowledged, then those whose period is over or
about to be, then the least recently asked), one at a time with a pause between, and keeps each
answer through the code the purchase route and the plan sheet use (``store_purchases.refresh``).
A Google purchase the store reports unacknowledged is acknowledged here too, so it is never
refunded for want of it. A store that fails ``GIVE_UP_AFTER`` times in a row is not asked again in that run
(it is down, or refuses Mothli's own credentials); one subscription the store cannot answer for
never stops the others.

Run in the web container, which holds the key files, the billing role's address and the store
settings, from the server's crontab (``deploy/setup.sh cron``; the runbook, step 4m):

    docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.store_check

It prints one line, ``checked N, changed N, failed N``, and nothing about any reader, purchase
or token. With no store switched on it checks nothing and says so in that same line.

``--keys`` asks no store and touches no database: it says whether each store's key file loads
(``keys``), for ``deploy/setup.sh check`` to ask before the web is restarted.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid

import psycopg

from app.hosted.store_api import StoreClient, StoreUnreachable
from app.hosted.store_purchases import RECENT_DAYS, note_asked, refresh


def to_check(dsn: str, size: int) -> list[tuple[uuid.UUID, str, str]]:
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        return conn.execute(
            "SELECT reader, provider, original_id FROM public.store_subscriptions_to_check(%s, %s)",
            (size, RECENT_DAYS)).fetchall()


# A store is left alone for the rest of a run after this many failures in a row.
GIVE_UP_AFTER = 3


def check(dsn: str, clients: dict[str, StoreClient], *, size: int, pause: float,
          sleep=time.sleep) -> tuple[int, int, int]:
    """Ask again about up to ``size`` stored subscriptions; (checked, changed, failed). A
    failure changes nothing a reader sees: only when the subscription was last asked about."""
    checked = changed = failed = 0
    in_a_row: dict[str, int] = {}
    asked = False
    for reader, provider, original_id in to_check(dsn, size):
        client = clients.get(provider)
        if client is None or in_a_row.get(provider, 0) >= GIVE_UP_AFTER:
            # A store switched off here, or down in this run: asked next time.
            continue
        if asked:
            sleep(pause)
        asked = True
        try:
            if refresh(dsn, client, reader, provider, original_id):
                changed += 1
            checked += 1
            in_a_row[provider] = 0
        except StoreUnreachable:
            failed += 1
            in_a_row[provider] = in_a_row.get(provider, 0) + 1
            # To the back of the queue: the next run starts with the others.
            try:
                note_asked(dsn, reader, provider, original_id)
            except psycopg.Error:
                pass
        except psycopg.Error:
            failed += 1
    return checked, changed, failed


def keys(settings, out=None) -> int:
    """``--keys``: whether the web process would start with the stores as they are set, asked
    before it is restarted (``deploy/setup.sh check`` runs this in a one-off web container, so
    as the user the web runs as, with the key folder mounted as the web has it). Each store
    switched on gets its client made as at startup: the key file is read and parsed, and no
    store is called. One line a store, ``ok NAME`` or ``refused NAME: why``, NAME being the
    setting of its key file's path; nothing of a key, a path or a file is printed. 0 when
    every one is ok (or no store is on), 2 otherwise."""
    from app.hosted.apple_store import AppleStore
    from app.hosted.google_play import GooglePlay

    out = out or sys.stdout
    refused = 0
    for store, make, name in (("apple", AppleStore.from_settings, "APPLE_IAP_KEY_PATH"),
                              ("google", GooglePlay.from_settings,
                               "GOOGLE_PLAY_CREDENTIALS_PATH")):
        if not settings.store_on(store):
            continue
        try:
            make(settings).close()
        except ValueError as exc:
            # The loaders' own words: they name the setting and what the file is not.
            print(f"refused {name}: {exc}", file=out, flush=True)
            refused += 1
        except Exception:  # noqa: BLE001 - never the exception's text: it may hold the file's
            print(f"refused {name}: the key file could not be used", file=out, flush=True)
            refused += 1
        else:
            print(f"ok {name}", file=out, flush=True)
    if settings.stores_on() and settings.hosted_billing_dsn is None:
        print("refused HOSTED_BILLING_DSN: store purchases require HOSTED_BILLING_DSN",
              file=out, flush=True)
        refused += 1
    return 2 if refused else 0


def main(argv: list[str] | None = None) -> int:
    from app.config import Settings
    from app.hosted.store_purchases import StoreConfigurationError, load_store_clients

    parser = argparse.ArgumentParser(description="Check readers' store subscriptions")
    parser.add_argument("--keys", action="store_true",
                        help="only check that each store's key file loads; ask no store")
    parser.add_argument("--size", type=int, default=500,
                        help="at most this many subscriptions in one run (default 500)")
    parser.add_argument("--pause", type=float, default=0.2,
                        help="seconds between two calls to a store (default 0.2)")
    args = parser.parse_args(argv)
    if not 1 <= args.size <= 1000 or not 0.1 <= args.pause <= 60:
        parser.error("--size is 1 to 1000 and --pause 0.1 to 60 seconds")
    if args.keys:
        try:
            settings = Settings()
        except ValueError:
            # Never the error's text (it names values' shapes; setup.sh check lists them).
            print("refused SETTINGS: the settings do not load", flush=True)
            return 2
        return keys(settings)
    settings = Settings()
    if not settings.stores_on():
        print("checked 0, changed 0, failed 0 (no store is switched on)", flush=True)
        return 0
    try:
        clients = load_store_clients(settings)
    except StoreConfigurationError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        checked, changed, failed = check(settings.hosted_billing_dsn.get_secret_value(),
                                         clients, size=args.size, pause=args.pause)
    finally:
        for client in clients.values():
            client.close()
    print(f"checked {checked}, changed {changed}, failed {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
