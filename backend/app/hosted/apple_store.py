"""Asking Apple about an in-app purchase: the App Store Server API (ADR 0058).

Pages read (December 2026):

- Get Transaction Info, ``GET /inApps/v1/transactions/{transactionId}``:
  developer.apple.com/documentation/appstoreserverapi/get-transaction-info
- Get All Subscription Statuses, ``GET /inApps/v1/subscriptions/{transactionId}``:
  developer.apple.com/documentation/appstoreserverapi/get-all-subscription-statuses
- the status values (1 active, 2 expired, 3 billing retry, 4 Billing Grace Period, 5 revoked):
  developer.apple.com/documentation/appstoreserverapi/status
- TransactionIdNotFoundError (404, errorCode 4040010):
  developer.apple.com/documentation/appstoreserverapi/transactionidnotfounderror
- the App Store Server API's overview, "If you don't have environment information": production
  first, the sandbox on 4040010: developer.apple.com/documentation/appstoreserverapi
- JWSDecodedHeader (the ``x5c`` chain's three certificates and their order):
  developer.apple.com/documentation/appstoreserverapi/jwsdecodedheader
- JWSTransactionDecodedPayload and JWSRenewalInfoDecodedPayload (the fields read below)
- Generating JSON Web Tokens for API requests: ES256, ``kid``, ``typ`` JWT; ``iss`` the issuer
  id, ``iat``, ``exp`` at most 60 minutes later, ``aud`` ``appstoreconnect-v1``, ``bid``.

The hosts are ``api.storekit.apple.com`` and ``api.storekit-sandbox.apple.com``. A transaction is
looked up in production first, and in the sandbox when production answers 4040010: TestFlight,
App Review and sandbox testers buy in the sandbox, and App Review uses the production build, so
the production server must honour a sandbox purchase (ADR 0058).

The sandbox is also asked when production answers 401. Seen on 2026-12-06 with an app that had
never been on sale: the same token was accepted by the sandbox host and refused by the production
host, and an App Store engineer says the same of an unreleased app
(developer.apple.com/forums/thread/848852; no page of Apple's documentation states it). Stopping
at that 401 would fail every TestFlight and App Review purchase before the first release, the
very purchases App Review must see work. A 401 from production decides nothing by
itself: only a transaction the sandbox finds and signs is used. Whatever else the sandbox says
then (it does not know the id, it calls the id malformed, it is down), production was never asked,
so the answer is "could not ask": the app keeps the purchase and sends it again.

Every signed payload Apple returns (``signedTransactionInfo``, ``signedRenewalInfo``) is verified
here, not trusted because it came over TLS: a JWS compact serialization, ES256, whose ``x5c``
header carries three certificates; the last must be Apple Root CA - G3 exactly (bundled below,
SHA-256 fingerprint 63:34:3A:BF:...:91:79, the certificate Apple publishes at
apple.com/certificateauthority), the middle one is Apple's intermediate (it carries the marker
extension 1.2.840.113635.100.6.2.1 and is a CA), the first is the signing certificate (marker
1.2.840.113635.100.6.11.1); each is issued by the next and valid now, and the signature over
header and payload checks with the first one's key. That is what Apple's own App Store Server
Library does without its optional OCSP check; doing it with ``cryptography`` (already a
dependency) avoids a vendor SDK. Revocation of Apple's certificates is not checked (ADR 0058).
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)

from app.hosted.store_api import (
    ATTEMPTS,
    QUICK_TIMEOUT_SECONDS,
    TIMEOUT_SECONDS,
    PurchaseInvalid,
    PurchaseUnknown,
    StoreAnswer,
    StoreUnreachable,
    quiet_store_urls,
    token_of,
)

_LOG = logging.getLogger(__name__)

HOSTS = {"production": "https://api.storekit.apple.com",
         "sandbox": "https://api.storekit-sandbox.apple.com"}
NOT_FOUND = 4040010
# Apple's "try again" answers that are not a 5xx: AccountNotFoundRetryableError,
# AppNotFoundRetryableError, OriginalTransactionIdNotFoundRetryableError.
_RETRYABLE_404 = frozenset({4040002, 4040004, 4040006})
_STATUS = {1: "active", 2: "ended", 3: "retrying", 4: "grace", 5: "revoked"}
_LEAF_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.11.1")
_INTERMEDIATE_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.2.1")
_SUBSCRIPTION = "Auto-Renewable Subscription"
_JWT_SECONDS = 600

# Apple Root CA - G3, from Apple's PKI (apple.com/certificateauthority), as macOS ships it.
APPLE_ROOT_CA_G3 = b"""-----BEGIN CERTIFICATE-----
MIICQzCCAcmgAwIBAgIILcX8iNLFS5UwCgYIKoZIzj0EAwMwZzEbMBkGA1UEAwwS
QXBwbGUgUm9vdCBDQSAtIEczMSYwJAYDVQQLDB1BcHBsZSBDZXJ0aWZpY2F0aW9u
IEF1dGhvcml0eTETMBEGA1UECgwKQXBwbGUgSW5jLjELMAkGA1UEBhMCVVMwHhcN
MTQwNDMwMTgxOTA2WhcNMzkwNDMwMTgxOTA2WjBnMRswGQYDVQQDDBJBcHBsZSBS
b290IENBIC0gRzMxJjAkBgNVBAsMHUFwcGxlIENlcnRpZmljYXRpb24gQXV0aG9y
aXR5MRMwEQYDVQQKDApBcHBsZSBJbmMuMQswCQYDVQQGEwJVUzB2MBAGByqGSM49
AgEGBSuBBAAiA2IABJjpLz1AcqTtkyJygRMc3RCV8cWjTnHcFBbZDuWmBSp3ZHtf
TjjTuxxEtX/1H7YyYl3J6YRbTzBPEVoA/VhYDKX1DyxNB0cTddqXl5dvMVztK517
IDvYuVTZXpmkOlEKMaNCMEAwHQYDVR0OBBYEFLuw3qFYM4iapIqZ3r6966/ayySr
MA8GA1UdEwEB/wQFMAMBAf8wDgYDVR0PAQH/BAQDAgEGMAoGCCqGSM49BAMDA2gA
MGUCMQCD6cHEFl4aXTQY2e3v9GwOAEZLuN+yRhHFD/3meoyhpmvOwgPUnPWTxnS4
at+qIxUCMG1mihDK1A3UT82NQz60imOlM27jbdoXt2QfyFMm+YhidDkLF1vLUagM
6BgD56KyKA==
-----END CERTIFICATE-----
"""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def load_key(path: str) -> ec.EllipticCurvePrivateKey:
    """The In-App Purchase key (.p8, PKCS #8, P-256), or ValueError naming nothing secret."""
    try:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("APPLE_IAP_KEY_PATH is not a readable .p8 key file") from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError("APPLE_IAP_KEY_PATH is not an In-App Purchase key (EC P-256)")
    return key


def make_jwt(key: ec.EllipticCurvePrivateKey, *, issuer: str, key_id: str, bundle_id: str,
             now: float, seconds: int = _JWT_SECONDS) -> str:
    """The bearer token of one request, as "Generating JSON Web Tokens for API requests" says."""
    header = {"alg": "ES256", "kid": key_id, "typ": "JWT"}
    claims = {"iss": issuer, "iat": int(now), "exp": int(now) + seconds,
              "aud": "appstoreconnect-v1", "bid": bundle_id}
    signing_input = (_b64url(json.dumps(header, separators=(",", ":")).encode()) + "."
                     + _b64url(json.dumps(claims, separators=(",", ":")).encode()))
    r, s = decode_dss_signature(key.sign(signing_input.encode("ascii"),
                                         ec.ECDSA(hashes.SHA256())))
    return signing_input + "." + _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


class _Refused(StoreUnreachable):
    """Apple answered 401: it did not take Mothli's token at that host."""


def _production_refused() -> None:
    """The log line for a production 401 that the sandbox did not settle with a purchase."""
    _LOG.warning("the App Store's production address refused Mothli's credentials (its sandbox "
                 "did not): expected until the app's first release, otherwise check the "
                 "APPLE_IAP_ settings (runbook)")


class JwsVerifier:
    """Checks Apple's signed payloads against Apple's root (``root``: a certificate, the
    bundled Apple Root CA - G3 unless a test gives its own)."""

    def __init__(self, root: x509.Certificate | None = None, clock=None) -> None:
        self._root = root or x509.load_pem_x509_certificate(APPLE_ROOT_CA_G3)
        self._clock = clock or (lambda: datetime.now(UTC))

    def payload(self, jws: object) -> dict:
        """The verified payload, or StoreUnreachable: an answer that does not check is never
        used to decide anything (it is not the reader's fault, so it is not "invalid")."""
        try:
            return self._payload(jws)
        except (ValueError, TypeError, KeyError, InvalidSignature, UnicodeDecodeError) as exc:
            _LOG.warning("an App Store signed payload did not verify; nothing was decided")
            raise StoreUnreachable("unverified payload") from exc

    def _payload(self, jws: object) -> dict:
        if not isinstance(jws, str) or jws.count(".") != 2 or len(jws) > 64 * 1024:
            raise ValueError("not a compact JWS")
        head, body, signature = jws.split(".")
        header = json.loads(_unb64url(head))
        if not isinstance(header, dict) or header.get("alg") != "ES256":
            raise ValueError("not ES256")
        chain = header.get("x5c")
        if not isinstance(chain, list) or len(chain) != 3 \
                or not all(isinstance(item, str) for item in chain):
            raise ValueError("no chain of three")
        leaf, intermediate, root = (x509.load_der_x509_certificate(base64.b64decode(item))
                                    for item in chain)
        if root.public_bytes(serialization.Encoding.DER) != \
                self._root.public_bytes(serialization.Encoding.DER):
            raise ValueError("not Apple's root")
        now = self._clock()
        for certificate in (leaf, intermediate, root):
            if not certificate.not_valid_before_utc <= now <= certificate.not_valid_after_utc:
                raise ValueError("a certificate is not valid now")
        _marked(intermediate, _INTERMEDIATE_MARKER)
        _marked(leaf, _LEAF_MARKER)
        constraints = intermediate.extensions.get_extension_for_class(x509.BasicConstraints)
        if not constraints.value.ca:
            raise ValueError("the intermediate is not a CA")
        intermediate.verify_directly_issued_by(root)
        leaf.verify_directly_issued_by(intermediate)
        public = leaf.public_key()
        if not isinstance(public, ec.EllipticCurvePublicKey) or public.curve.name != "secp256r1":
            raise ValueError("not a P-256 signing key")
        raw = _unb64url(signature)
        if len(raw) != 64:
            raise ValueError("not an ES256 signature")
        public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"),
                                           int.from_bytes(raw[32:], "big")),
                      f"{head}.{body}".encode("ascii"), ec.ECDSA(hashes.SHA256()))
        payload = json.loads(_unb64url(body))
        if not isinstance(payload, dict):
            raise ValueError("the payload is not an object")
        return payload


def _marked(certificate: x509.Certificate, marker: x509.ObjectIdentifier) -> None:
    try:
        certificate.extensions.get_extension_for_oid(marker)
    except x509.ExtensionNotFound as exc:
        raise ValueError("a certificate is not Apple's") from exc


def _transaction_id(text: str) -> bool:
    """Apple's transaction ids are decimal digits (ASCII ones: the id goes into a path)."""
    return text.isascii() and text.isdigit() and 1 <= len(text) <= 40


def _when(milliseconds: object) -> datetime | None:
    if isinstance(milliseconds, bool) or not isinstance(milliseconds, int) or milliseconds <= 0:
        return None
    return datetime.fromtimestamp(milliseconds / 1000, UTC)


class AppleStore:
    """The App Store Server API for Mothli's app and its two products."""

    provider = "apple"

    def __init__(self, *, issuer: str, key_id: str, key: ec.EllipticCurvePrivateKey,
                 bundle_id: str, products: dict[str, str], test_purchases: bool = True,
                 transport=None, verifier: JwsVerifier | None = None,
                 clock=time.time) -> None:
        self._issuer, self._key_id, self._key = issuer, key_id, key
        # Whether a purchase made in Apple's sandbox is honoured (STORE_TEST_PURCHASES).
        self._test_purchases = test_purchases
        self._bundle_id = bundle_id
        # Apple's product id -> Mothli's key.
        self._products = {apple_id: plan for plan, apple_id in products.items()}
        self._verifier = verifier or JwsVerifier()
        self._clock = clock
        quiet_store_urls()
        self._http = httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport,
                                  follow_redirects=False)
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings, **kwargs) -> AppleStore:
        return cls(issuer=settings.apple_iap_issuer_id, key_id=settings.apple_iap_key_id,
                   key=load_key(settings.apple_iap_key_path), bundle_id=settings.apple_bundle_id,
                   products={"monthly": settings.apple_product_monthly,
                             "yearly": settings.apple_product_yearly},
                   test_purchases=settings.store_test_purchases == "on", **kwargs)

    def close(self) -> None:
        self._http.close()

    def _bearer(self) -> str:
        with self._lock:
            now = self._clock()
            if self._token is None or self._token[1] - 60 < now:
                self._token = (make_jwt(self._key, issuer=self._issuer, key_id=self._key_id,
                                        bundle_id=self._bundle_id, now=now), now + _JWT_SECONDS)
            return self._token[0]

    def _get(self, environment: str, path: str, *, stored: bool = False,
             quick: bool = False, refusal_is_callers: bool = False) -> dict | None:
        """Apple's JSON answer, None for "transaction id not found" there, or StoreUnreachable.
        One retry after a failure Apple calls retryable (a timeout, 429, 5xx, its retryable
        404s). A 400 says the id the app sent is not one (PurchaseInvalid); about an id stored
        before (``stored``), which Apple answered for once, it decides nothing. A 401 is
        ``_Refused`` (a StoreUnreachable), logged here unless the caller says it will decide
        what the refusal means (``refusal_is_callers``)."""
        attempts = 1 if quick else ATTEMPTS
        for attempt in range(attempts):
            try:
                response = self._http.get(
                    HOSTS[environment] + path,
                    headers={"Authorization": f"Bearer {self._bearer()}"},
                    timeout=QUICK_TIMEOUT_SECONDS if quick else TIMEOUT_SECONDS)
            except httpx.HTTPError:
                if attempt + 1 < attempts:
                    continue
                raise StoreUnreachable("apple unreachable") from None
            if response.status_code == 200:
                try:
                    found = response.json()
                except ValueError:
                    raise StoreUnreachable("apple answered no JSON") from None
                if not isinstance(found, dict):
                    raise StoreUnreachable("apple answered no object")
                return found
            code = _error_code(response)
            if response.status_code == 404 and code == NOT_FOUND:
                return None
            if response.status_code == 400 and not stored:
                raise PurchaseInvalid("malformed")
            retryable = response.status_code in (429, 500, 502, 503, 504) or (
                response.status_code == 404 and code in _RETRYABLE_404)
            if retryable and attempt + 1 < attempts:
                continue
            if response.status_code == 401:
                if not refusal_is_callers:
                    _LOG.warning("the App Store refused Mothli's own credentials: check the "
                                 "APPLE_IAP_ settings (runbook)")
                raise _Refused("apple answered 401")
            raise StoreUnreachable(f"apple answered {response.status_code}")
        raise StoreUnreachable("apple unreachable")

    def look_up(self, reference: str) -> StoreAnswer:
        if not _transaction_id(reference):
            raise PurchaseInvalid("malformed")
        production_refused = False
        for environment in ("production", "sandbox"):
            try:
                found = self._get(environment, f"/inApps/v1/transactions/{reference}",
                                  refusal_is_callers=environment == "production")
            except _Refused:
                if environment == "sandbox":
                    raise                    # both refuse: the credentials (logged in _get)
                # Production refuses the token of an app that was never on sale, while the
                # sandbox accepts it (module docstring): ask the sandbox before deciding.
                production_refused = True
                continue
            except PurchaseInvalid:
                if not production_refused:
                    raise
                # The sandbox calls the id malformed, and production, which might know it,
                # was never asked: not a verdict the app may finish a purchase on.
                _production_refused()
                raise StoreUnreachable("apple answered 401 in production") from None
            except StoreUnreachable:
                if production_refused:
                    _production_refused()
                raise
            if found is not None:
                transaction = self._verifier.payload(found.get("signedTransactionInfo"))
                self._ours(transaction, environment)
                if environment == "sandbox" and not self._test_purchases:
                    # Apple itself says it is a sandbox purchase (no money was taken), and
                    # they are switched off here: final, so the app finishes it.
                    raise PurchaseInvalid("test_purchase")
                return self._status(reference, environment,
                                    str(transaction.get("originalTransactionId", "")))
        if production_refused:
            # The sandbox took the token and does not know the id; production was never asked.
            # Nothing is decided: the app keeps the purchase and sends it again.
            _production_refused()
            raise StoreUnreachable("apple answered 401 in production")
        # Neither environment knows the id. A transaction made a moment ago may not be known
        # yet, so this is no verdict: the app keeps the purchase and sends it again.
        raise PurchaseUnknown("apple finds no such transaction")

    def ask_again(self, reference: str, environment: str, original_id: str, *,
                  quick: bool = False) -> StoreAnswer:
        if environment not in HOSTS or not _transaction_id(reference):
            raise PurchaseInvalid("malformed")
        if environment == "sandbox" and not self._test_purchases:
            # Stored while test purchases were honoured: it ends at this check.
            raise PurchaseInvalid("test_purchase")
        return self._status(reference, environment, original_id, stored=True, quick=quick)

    def acknowledge(self, answer: StoreAnswer) -> bool:
        return True

    def _ours(self, transaction: dict, environment: str) -> str:
        """Mothli's key for a verified transaction, or PurchaseInvalid: another app, another
        product, not a subscription, shared through Family Sharing; or StoreUnreachable when the
        payload names another environment than the one asked."""
        if str(transaction.get("environment", "")).lower() != environment:
            raise StoreUnreachable("apple answered for another environment")
        if transaction.get("bundleId") != self._bundle_id:
            raise PurchaseInvalid("other_app")
        plan = self._products.get(transaction.get("productId"))
        if plan is None or transaction.get("type") != _SUBSCRIPTION:
            raise PurchaseInvalid("other_product")
        if transaction.get("inAppOwnershipType") != "PURCHASED":
            raise PurchaseInvalid("family_shared")
        return plan

    def _status(self, reference: str, environment: str, original: str, *,
                stored: bool = False, quick: bool = False) -> StoreAnswer:
        """The subscription's status now, from Get All Subscription Statuses: the entry whose
        original transaction is ``original`` (the one ``reference`` belongs to). Not found:
        about a subscription stored before, it is over (PurchaseInvalid); about a transaction
        the app just sent, nothing is decided (PurchaseUnknown)."""
        found = self._get(environment, f"/inApps/v1/subscriptions/{reference}", stored=stored,
                          quick=quick)
        if found is None:
            if not stored:
                raise PurchaseUnknown("apple finds no status for the transaction")
            raise PurchaseInvalid("not_found")
        if found.get("bundleId") not in (None, self._bundle_id):
            raise PurchaseInvalid("other_app")
        for group in found.get("data") or ():
            for item in (group or {}).get("lastTransactions") or ():
                if not isinstance(item, dict) or str(item.get("originalTransactionId")) != original:
                    continue
                transaction = self._verifier.payload(item.get("signedTransactionInfo"))
                if str(transaction.get("originalTransactionId")) != original:
                    raise StoreUnreachable("apple's signed entry names another subscription")
                plan = self._ours(transaction, environment)
                renewal = self._verifier.payload(item.get("signedRenewalInfo")) \
                    if item.get("signedRenewalInfo") else {}
                return self._answer(reference, environment, plan, item.get("status"),
                                    transaction, renewal)
        if not stored:
            raise PurchaseUnknown("apple lists no status for the transaction")
        raise PurchaseInvalid("not_found")

    def _answer(self, reference: str, environment: str, plan: str, status: object,
                transaction: dict, renewal: dict) -> StoreAnswer:
        original = transaction.get("originalTransactionId")
        if not isinstance(original, str) or not _transaction_id(original):
            raise StoreUnreachable("apple answered no original transaction id")
        if isinstance(status, bool) or status not in _STATUS:
            raise StoreUnreachable("apple answered an unknown status")
        mapped = _STATUS[status]
        if _when(transaction.get("revocationDate")) is not None:
            mapped = "revoked"
        ends = _when(transaction.get("expiresDate"))
        if mapped == "grace":
            ends = _when(renewal.get("gracePeriodExpiresDate")) or ends
        token = token_of(transaction.get("appAccountToken")) or token_of(
            renewal.get("appAccountToken"))
        return StoreAnswer(
            provider="apple", environment=environment, original_id=original, product=plan,
            reference=reference, status=mapped, period_ends_at=ends,
            auto_renews=renewal.get("autoRenewStatus") == 1 and mapped != "revoked",
            account_token=token)


def _error_code(response: httpx.Response) -> int | None:
    try:
        code = response.json().get("errorCode")
    except (ValueError, AttributeError):
        return None
    return code if isinstance(code, int) else None

