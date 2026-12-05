"""What Mothli asks the app stores, and the shape of their answer (ADR 0058).

Two clients answer the same question, "what is this purchase now?", behind one small interface
(``StoreClient``), so the routes, the plan sheet and the regular check never know which store
they ask, and the tests stand a fake in for either:

- ``app.hosted.apple_store.AppleStore``: the App Store Server API;
- ``app.hosted.google_play.GooglePlay``: the Google Play Developer API.

Each answers a ``StoreAnswer`` for a purchase that is Mothli's (this app, one of Mothli's two
products, bought by the person and not shared), or raises ``PurchaseInvalid`` (not Mothli's, not
found, family-shared, unreadable) or ``StoreUnreachable`` (slow, down, refusing our own
credentials, answering what cannot be checked twice, a purchase whose payment the store still
waits for (``PurchasePending``), or a reference the app sent that the store does not know, which
a purchase made a moment ago may be: ``PurchaseUnknown``). The app finishes a purchase with its store on ``PurchaseInvalid``,
so it is raised only for what the store itself has judged. Nothing here logs a purchase token, a
transaction id or anything a store answered; and since both travel in a request's path, and httpx
writes every request's address to its own logger at INFO, a filter on that logger drops its lines
about the two stores' APIs (``_NoStoreUrls``).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

Provider = Literal["apple", "google"]
Status = Literal["active", "grace", "retrying", "ended", "revoked"]
# The statuses that give access while period_ends_at (plus the tolerance) is ahead.
ACCESS = frozenset({"active", "grace"})
# Seconds a store is given per call, and calls per question (one retry). A quick question (the
# plan sheet's, asked while a reader waits) gets one shorter call and no retry.
TIMEOUT_SECONDS = 4.0
ATTEMPTS = 2
QUICK_TIMEOUT_SECONDS = 2.5
# The hosts whose request paths hold a purchase token or a transaction id.
_STORE_HOSTS = ("androidpublisher.googleapis.com", "api.storekit.apple.com",
                "api.storekit-sandbox.apple.com")


class _NoStoreUrls(logging.Filter):
    """httpx logs each request's URL at INFO; a store API's URL holds a purchase token (Google)
    or a transaction id (Apple). Those lines are dropped; every other line passes."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
        except Exception:  # noqa: BLE001 - a record that cannot be rendered is dropped too
            return False
        return not any(host in text for host in _STORE_HOSTS)


def quiet_store_urls() -> None:
    """Put the filter on httpx's logger, once (both clients call this when they are made)."""
    logger = logging.getLogger("httpx")
    if not any(isinstance(item, _NoStoreUrls) for item in logger.filters):
        logger.addFilter(_NoStoreUrls())


class StoreUnreachable(Exception):
    """The store could not be asked, or its answer could not be trusted: nothing is decided."""


class PurchasePending(StoreUnreachable):
    """The store answered, and the purchase is not paid yet (Google's pending purchase: cash
    at a shop, a slow card). Nothing is decided: it may still be paid, so the app keeps it and
    sends it again."""


class PurchaseUnknown(StoreUnreachable):
    """The store does not know a reference the app sent: Apple's "transaction id not found" in
    both environments, Google's 404 or 400 about a well-formed token. Not a judgement of a
    purchase: one made a moment ago may not be known yet, and a wrong package name or bundle id
    in the settings answers the same for every real purchase. Nothing is decided, and the app
    keeps the purchase and sends it again. (About a subscription stored before, which the
    store answered for once, "not found" is ``PurchaseInvalid`` and ends it.)"""


class ReferenceRefused(StoreUnreachable):
    """A reference refused here, before any store was asked: too long, or not printable ASCII
    (Google's purchase token, whose alphabet Google does not promise). No store judged it, so
    it is never called an invalid purchase: the route answers ``request_invalid``, which
    finishes nothing in the app."""


class PurchaseInvalid(Exception):
    """The store answered, and the purchase is not one Mothli honours. ``reason`` is one word
    for the tests and the operator (``other_app``, ``other_product``, ``family_shared``,
    ``malformed``, ``test_purchase`` where test purchases are switched off; ``not_found`` only
    about a subscription stored before); it is never shown
    with an id. Final: the app is told ``purchase_invalid`` and finishes the purchase with its
    store, so never raised for what may yet change."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class StoreAnswer:
    """One store subscription as its store answered it now."""

    provider: Provider
    environment: Literal["production", "sandbox"]
    original_id: str
    product: Literal["monthly", "yearly"]
    reference: str
    status: Status
    period_ends_at: datetime | None
    auto_renews: bool
    # The binding token the purchase carries (Apple's appAccountToken, Google's
    # obfuscatedExternalAccountId), or None: bought outside the app, redeemed, or not a UUID.
    account_token: uuid.UUID | None
    # Google only: the store waits for the purchase to be acknowledged (three days, then it
    # refunds it).
    unacknowledged: bool = False
    # Google only: the purchase token this purchase replaces (linkedPurchaseToken: a change of
    # plan, or the same subscription bought again), whose row must not stay beside this one.
    linked_reference: str | None = None


class StoreClient(Protocol):
    provider: Provider

    def look_up(self, reference: str) -> StoreAnswer:
        """A purchase the app sends: Apple's transaction id, Google's purchase token."""

    def ask_again(self, reference: str, environment: str, original_id: str, *,
                  quick: bool = False) -> StoreAnswer:
        """A subscription stored before, in the environment it was found in. ``quick``: one
        short call and no retry (a reader is waiting for the plan sheet)."""

    def acknowledge(self, answer: StoreAnswer) -> bool:
        """Google: acknowledge the purchase (True when done). Apple: nothing to do."""

    def close(self) -> None:
        """Close the client's connections."""


def google_original_id(token: str) -> str:
    """The key a Google purchase is stored under: the SHA-256 of its token, in hex."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_of(value: object) -> uuid.UUID | None:
    """A binding token the store carried, or None when it carried none or not one of ours."""
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None
