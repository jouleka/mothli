"""Asking Google about a Play Billing purchase: the Google Play Developer API (ADR 0058).

Pages read (December 2026):

- purchases.subscriptionsv2.get, ``GET https://androidpublisher.googleapis.com/androidpublisher/
  v3/applications/{packageName}/purchases/subscriptionsv2/tokens/{token}``, scope
  ``https://www.googleapis.com/auth/androidpublisher``:
  developers.google.com/android-publisher/api-ref/rest/v3/purchases.subscriptionsv2/get
- SubscriptionPurchaseV2 (``subscriptionState``, ``acknowledgementState``, ``lineItems[]`` with
  ``productId``, ``expiryTime``, ``offerDetails.basePlanId``, ``autoRenewingPlan.
  autoRenewEnabled``; ``externalAccountIdentifiers.obfuscatedExternalAccountId``; ``testPurchase``
  present for a license tester's purchase):
  developers.google.com/android-publisher/api-ref/rest/v3/purchases.subscriptionsv2
- purchases.subscriptions.acknowledge, ``POST .../purchases/subscriptions/{subscriptionId}/
  tokens/{token}:acknowledge``:
  developers.google.com/android-publisher/api-ref/rest/v3/purchases.subscriptions/acknowledge
- the lifecycle of a subscription (grace, account hold, cancellation, revocation, the three
  days to acknowledge, a token valid until 60 days after expiry):
  developer.android.com/google/play/billing/lifecycle/subscriptions
- the service account's OAuth 2.0 flow (a JWT signed RS256 with the account's key, exchanged at
  ``https://oauth2.googleapis.com/token``): developers.google.com/identity/protocols/oauth2/
  service-account

Real-time developer notifications are not used (ADR 0058): what a subscription is now is
learned by asking again, hourly and on demand.

The purchase token is a secret-like value: it travels in the request's path, so httpx's own
request lines for the Play API are dropped (``store_api.quiet_store_urls``; httpx logs every URL
at INFO). No line Mothli writes holds a token.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.hosted.store_api import (
    ATTEMPTS,
    QUICK_TIMEOUT_SECONDS,
    TIMEOUT_SECONDS,
    PurchaseInvalid,
    PurchasePending,
    PurchaseUnknown,
    ReferenceRefused,
    StoreAnswer,
    StoreUnreachable,
    google_original_id,
    quiet_store_urls,
    token_of,
)

_LOG = logging.getLogger(__name__)

API = "https://androidpublisher.googleapis.com/androidpublisher/v3/applications"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/androidpublisher"
# subscriptionState -> Mothli's status. CANCELED keeps access until the paid period ends (the
# reader turned renewal off). ON_HOLD (account hold) is Google retrying a payment after the
# grace, its expiryTime already in the past: Mothli's ``retrying``, which gives no access, as
# Google says to block access on hold, and is listed so the apps can say the payment did not
# go through. PAUSED gives none either. A revoked purchase (a refund that takes the plan back,
# a chargeback) is answered EXPIRED.
_STATES = {
    "SUBSCRIPTION_STATE_ACTIVE": "active",
    "SUBSCRIPTION_STATE_IN_GRACE_PERIOD": "grace",
    "SUBSCRIPTION_STATE_CANCELED": "active",
    "SUBSCRIPTION_STATE_ON_HOLD": "retrying",
    "SUBSCRIPTION_STATE_PAUSED": "ended",
    "SUBSCRIPTION_STATE_EXPIRED": "ended",
    "SUBSCRIPTION_STATE_PENDING_PURCHASE_CANCELED": "ended",
}
_PENDING = "SUBSCRIPTION_STATE_PENDING"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def load_credentials(path: str) -> tuple[str, rsa.RSAPrivateKey]:
    """The service account's address and key from its JSON key file, or ValueError naming
    nothing secret."""
    try:
        found = json.loads(Path(path).read_text(encoding="utf-8"))
        email = found["client_email"]
        key = serialization.load_pem_private_key(found["private_key"].encode("utf-8"),
                                                 password=None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("GOOGLE_PLAY_CREDENTIALS_PATH is not a readable service account key "
                         "file (JSON)") from exc
    if found.get("type") != "service_account" or not isinstance(email, str) or "@" not in email \
            or not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("GOOGLE_PLAY_CREDENTIALS_PATH is not a service account key file")
    return email, key


def _when(text: object) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    # RFC 3339 with up to nine digits of fraction: Python reads six.
    head, _dot, rest = text.partition(".")
    if rest:
        digits = rest.rstrip("Z")
        text = f"{head}.{digits[:6]}Z"
    try:
        found = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def valid_token(token: str) -> bool:
    """Whether a purchase token may be put to Google at all: its length bounded, and printable
    ASCII (it travels in a URL's path, percent-encoded). Google does not promise an alphabet,
    so none is assumed: Google judges the rest."""
    return 1 <= len(token) <= 2048 and all(32 <= ord(char) <= 126 for char in token)


class GooglePlay:
    """The Play Developer API for Mothli's app, its one subscription and two base plans."""

    provider = "google"

    def __init__(self, *, email: str, key: rsa.RSAPrivateKey, package: str, subscription: str,
                 base_plans: dict[str, str], test_purchases: bool = True, transport=None,
                 clock=time.time) -> None:
        self._email, self._key = email, key
        # Whether a licence tester's purchase (``testPurchase``) is honoured
        # (STORE_TEST_PURCHASES).
        self._test_purchases = test_purchases
        self._package, self._subscription = package, subscription
        # Play's base plan id -> Mothli's key.
        self._plans = {base: plan for plan, base in base_plans.items()}
        self._clock = clock
        quiet_store_urls()
        self._http = httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport,
                                  follow_redirects=False)
        self._access: tuple[str, float] | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings, **kwargs) -> GooglePlay:
        email, key = load_credentials(settings.google_play_credentials_path)
        return cls(email=email, key=key, package=settings.google_play_package,
                   subscription=settings.google_play_subscription,
                   base_plans={"monthly": settings.google_play_base_monthly,
                               "yearly": settings.google_play_base_yearly},
                   test_purchases=settings.store_test_purchases == "on", **kwargs)

    def close(self) -> None:
        self._http.close()

    # ---- OAuth -------------------------------------------------------------------------------

    def _assertion(self, now: float) -> str:
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {"iss": self._email, "scope": SCOPE, "aud": TOKEN_URL,
                  "iat": int(now), "exp": int(now) + 3600}
        signing_input = (_b64url(json.dumps(header, separators=(",", ":")).encode()) + "."
                         + _b64url(json.dumps(claims, separators=(",", ":")).encode()))
        signature = self._key.sign(signing_input.encode("ascii"), padding.PKCS1v15(),
                                   hashes.SHA256())
        return signing_input + "." + _b64url(signature)

    def _bearer(self) -> str:
        with self._lock:
            now = self._clock()
            if self._access is not None and self._access[1] > now:
                return self._access[0]
            try:
                response = self._http.post(TOKEN_URL, data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": self._assertion(now)})
            except httpx.HTTPError:
                raise StoreUnreachable("google's sign-in unreachable") from None
            if response.status_code != 200:
                _LOG.warning("Google refused Mothli's service account: check "
                             "GOOGLE_PLAY_CREDENTIALS_PATH (runbook)")
                raise StoreUnreachable("google refused our credentials")
            try:
                found = response.json()
                token, seconds = found["access_token"], int(found.get("expires_in", 3600))
            except (ValueError, KeyError, TypeError):
                raise StoreUnreachable("google's sign-in answered no token") from None
            if not isinstance(token, str) or not token:
                raise StoreUnreachable("google's sign-in answered no token")
            self._access = (token, now + max(seconds - 120, 30))
            return token

    def _call(self, method: str, url: str, *, quick: bool = False) -> httpx.Response:
        """One call with one retry on a timeout, 429, 5xx or a refused access token (401);
        StoreUnreachable after a second timeout."""
        attempts = 1 if quick else ATTEMPTS
        for attempt in range(attempts):
            try:
                response = self._http.request(
                    method, url, headers={"Authorization": f"Bearer {self._bearer()}"},
                    timeout=QUICK_TIMEOUT_SECONDS if quick else TIMEOUT_SECONDS)
            except httpx.HTTPError:
                if attempt + 1 < attempts:
                    continue
                raise StoreUnreachable("google unreachable") from None
            if response.status_code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                continue
            if response.status_code == 401:
                # The access token was refused: it is dropped, and a new one is asked for once.
                with self._lock:
                    self._access = None
                if attempt + 1 < attempts:
                    continue
            return response
        raise StoreUnreachable("google unreachable")

    # ---- the purchase --------------------------------------------------------------------------

    def look_up(self, reference: str) -> StoreAnswer:
        return self._look_up(reference, stored=False)

    def _look_up(self, reference: str, *, stored: bool, quick: bool = False) -> StoreAnswer:
        """Google's answer about one token. 410 (no longer valid: more than 60 days after it
        expired) is PurchaseInvalid for any token. 404, and 400 ("no such token"), about a
        token the app sends are PurchaseUnknown, which decides nothing: Google answers them
        for a purchase it does not know yet and for every real purchase when the package name
        in the settings is wrong, and the app does not acknowledge a purchase called invalid,
        so Google would refund it. About a token stored before, which Google answered for
        once, 404 ends it (PurchaseInvalid) and 400 decides nothing."""
        if not valid_token(reference):
            # Refused here, not by Google: never a judgement of a purchase.
            raise ReferenceRefused("not a purchase token Google can be asked about")
        url = (f"{API}/{quote(self._package, safe='')}/purchases/subscriptionsv2/tokens/"
               f"{quote(reference, safe='')}")
        response = self._call("GET", url, quick=quick)
        if response.status_code == 410 or (response.status_code == 404 and stored):
            raise PurchaseInvalid("not_found")
        if response.status_code in (400, 404) and not stored:
            raise PurchaseUnknown("google finds no such purchase")
        if response.status_code != 200:
            if response.status_code in (401, 403):
                _LOG.warning("the Play Developer API refused Mothli's service account: check its "
                             "permissions in Play Console (runbook)")
            raise StoreUnreachable(f"google answered {response.status_code}")
        try:
            found = response.json()
        except ValueError:
            raise StoreUnreachable("google answered no JSON") from None
        if not isinstance(found, dict):
            raise StoreUnreachable("google answered no object")
        return self._answer(reference, found)

    def ask_again(self, reference: str, environment: str, original_id: str, *,
                  quick: bool = False) -> StoreAnswer:
        answer = self._look_up(reference, stored=True, quick=quick)
        if answer.original_id != original_id:
            raise StoreUnreachable("another purchase answered")
        return answer

    def acknowledge(self, answer: StoreAnswer) -> bool:
        """Acknowledge a purchase Google still waits on, so it is never refunded for want of
        it (the app acknowledges too; whichever is first, the other is harmless)."""
        if not answer.unacknowledged:
            return True
        url = (f"{API}/{quote(self._package, safe='')}/purchases/subscriptions/"
               f"{quote(self._subscription, safe='')}/tokens/"
               f"{quote(answer.reference, safe='')}:acknowledge")
        try:
            response = self._call("POST", url)
        except StoreUnreachable:
            return False
        return response.status_code in (200, 204)

    def _answer(self, reference: str, found: dict) -> StoreAnswer:
        state = found.get("subscriptionState")
        if state == _PENDING:
            # Not paid yet, and it may be: nothing final is said about it.
            raise PurchasePending("google still waits for the payment")
        if state not in _STATES:
            raise StoreUnreachable("google answered an unknown state")
        if "testPurchase" in found and not self._test_purchases:
            # A licence tester's purchase, where they are switched off (Google's own word for
            # it, so final; one stored before ends at the next check).
            raise PurchaseInvalid("test_purchase")
        item, plan = None, None
        for line in found.get("lineItems") or ():
            if not isinstance(line, dict) or line.get("productId") != self._subscription:
                continue
            base = (line.get("offerDetails") or {}).get("basePlanId")
            if base in self._plans:
                item, plan = line, self._plans[base]
                break
        if item is None:
            ours = any(isinstance(line, dict) and line.get("productId") == self._subscription
                       for line in found.get("lineItems") or ())
            raise PurchaseInvalid("other_product" if ours or found.get("lineItems")
                                  else "malformed")
        renewing = item.get("autoRenewingPlan")
        auto = isinstance(renewing, dict) and renewing.get("autoRenewEnabled") is True \
            and state in ("SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD",
                          "SUBSCRIPTION_STATE_ON_HOLD")
        status = _STATES[state]
        ends = _when(item.get("expiryTime"))
        identifiers = found.get("externalAccountIdentifiers") or {}
        linked = found.get("linkedPurchaseToken")
        return StoreAnswer(
            provider="google",
            environment="sandbox" if "testPurchase" in found else "production",
            original_id=google_original_id(reference), product=plan, reference=reference,
            status=status, period_ends_at=ends, auto_renews=auto,
            account_token=token_of(identifiers.get("obfuscatedExternalAccountId")
                                   if isinstance(identifiers, dict) else None),
            unacknowledged=found.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_PENDING",
            linked_reference=linked if isinstance(linked, str) and valid_token(linked)
            and linked != reference else None)
