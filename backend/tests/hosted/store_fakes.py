"""Stand-ins for the app stores (ADR 0058), shared by the store tests.

Everything is made here: key files, Apple's certificate chain (a test root, an intermediate and a
signing certificate carrying Apple's marker extensions), the signed payloads, and in-memory
stores behind ``httpx.MockTransport``. Nothing calls Apple or Google. Every id is invented.
"""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.x509.oid import NameOID

from app.hosted.store_api import (
    PurchaseInvalid,
    PurchaseUnknown,
    StoreAnswer,
    StoreUnreachable,
)

BUNDLE = "example.invented.reader"
APPLE_MONTHLY = "invented.reader.monthly"
APPLE_YEARLY = "invented.reader.yearly"
PACKAGE = "example.invented.reader"
SUBSCRIPTION = "invented_plan"
BASE_MONTHLY = "monthly"
BASE_YEARLY = "yearly"
ISSUER = "11111111-2222-4333-8444-555555555555"
KEY_ID = "ABCDE12345"
LEAF_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.11.1")
INTERMEDIATE_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.2.1")


def store_settings(folder: Path, *, apple: bool = True, google: bool = True) -> dict:
    """Settings that switch the stores on, with stand-in key files written to ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    values: dict = {}
    if apple:
        key = ec.generate_private_key(ec.SECP256R1())
        path = folder / "apple.p8"
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
        values.update(apple_iap_issuer_id=ISSUER, apple_iap_key_id=KEY_ID,
                      apple_iap_key_path=str(path), apple_bundle_id=BUNDLE,
                      apple_product_monthly=APPLE_MONTHLY, apple_product_yearly=APPLE_YEARLY)
    if google:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        path = folder / "google.json"
        path.write_text(json.dumps({
            "type": "service_account", "client_email": "reader-check@invented.example",
            "private_key": key.private_bytes(serialization.Encoding.PEM,
                                             serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()).decode("ascii"),
            "token_uri": "https://oauth2.googleapis.com/token"}), encoding="utf-8")
        values.update(google_play_credentials_path=str(path), google_play_package=PACKAGE,
                      google_play_subscription=SUBSCRIPTION,
                      google_play_base_monthly=BASE_MONTHLY, google_play_base_yearly=BASE_YEARLY)
    return values


# ---- Apple's certificate chain, made up ---------------------------------------------------------


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _certificate(subject: str, key, issuer: str, issuer_key, *, ca: bool, marker=None,
                 not_before=None, not_after=None) -> x509.Certificate:
    now = datetime.now(UTC)
    builder = (x509.CertificateBuilder().subject_name(_name(subject)).issuer_name(_name(issuer))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(not_before or now - timedelta(days=1))
               .not_valid_after(not_after or now + timedelta(days=365))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if marker is not None:
        builder = builder.add_extension(x509.UnrecognizedExtension(marker, b"\x05\x00"),
                                        critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


@dataclass
class AppleChain:
    """A root, an intermediate and a signing certificate in the shape of Apple's."""

    root: x509.Certificate
    certificates: list[x509.Certificate]
    signing_key: ec.EllipticCurvePrivateKey

    @classmethod
    def make(cls, *, leaf_marker=True, intermediate_marker=True, intermediate_ca=True,
             leaf_expired=False) -> AppleChain:
        root_key = ec.generate_private_key(ec.SECP384R1())
        root = _certificate("Invented Root", root_key, "Invented Root", root_key, ca=True)
        middle_key = ec.generate_private_key(ec.SECP384R1())
        middle = _certificate("Invented Intermediate", middle_key, "Invented Root", root_key,
                              ca=intermediate_ca,
                              marker=INTERMEDIATE_MARKER if intermediate_marker else None)
        leaf_key = ec.generate_private_key(ec.SECP256R1())
        past = datetime.now(UTC) - timedelta(days=30)
        leaf = _certificate("Invented Signing", leaf_key, "Invented Intermediate", middle_key,
                            ca=False, marker=LEAF_MARKER if leaf_marker else None,
                            not_before=past - timedelta(days=1) if leaf_expired else None,
                            not_after=past if leaf_expired else None)
        return cls(root, [leaf, middle, root], leaf_key)

    def sign(self, payload: dict, *, alg: str = "ES256", key=None) -> str:
        header = {"alg": alg, "x5c": [base64.b64encode(item.public_bytes(
            serialization.Encoding.DER)).decode("ascii") for item in self.certificates]}

        def part(value: dict) -> str:
            return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

        signing_input = f"{part(header)}.{part(payload)}"
        r, s = decode_dss_signature((key or self.signing_key).sign(
            signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256())))
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return signing_input + "." + base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def millis(when: datetime) -> int:
    return int(when.timestamp() * 1000)


@dataclass
class AppleSubscription:
    """One subscription as Apple holds it, in one environment."""

    original: str
    environment: str = "production"
    product: str = APPLE_MONTHLY
    status: int = 1
    expires: datetime = field(default_factory=lambda: datetime.now(UTC) + timedelta(days=30))
    grace_until: datetime | None = None
    token: uuid.UUID | None = None
    ownership: str = "PURCHASED"
    bundle: str = BUNDLE
    auto_renew: int = 1
    revoked: datetime | None = None
    # transaction ids that belong to it (the first is the original's)
    transactions: list[str] = field(default_factory=list)

    def transaction(self, transaction_id: str) -> dict:
        found = {"transactionId": transaction_id, "originalTransactionId": self.original,
                 "bundleId": self.bundle, "productId": self.product,
                 "type": "Auto-Renewable Subscription", "inAppOwnershipType": self.ownership,
                 "environment": "Production" if self.environment == "production" else "Sandbox",
                 "expiresDate": millis(self.expires),
                 "purchaseDate": millis(self.expires - timedelta(days=30)),
                 "signedDate": millis(datetime.now(UTC))}
        if self.token is not None:
            found["appAccountToken"] = str(self.token)
        if self.revoked is not None:
            found["revocationDate"] = millis(self.revoked)
        return found

    def renewal(self) -> dict:
        found = {"originalTransactionId": self.original, "autoRenewStatus": self.auto_renew,
                 "autoRenewProductId": self.product, "signedDate": millis(datetime.now(UTC))}
        if self.grace_until is not None:
            found["gracePeriodExpiresDate"] = millis(self.grace_until)
        return found


class FakeAppleServer:
    """The App Store Server API in memory: both environments, Get Transaction Info and Get All
    Subscription Statuses, signing with a made-up chain. ``fail`` answers as Apple down
    (``down``), slow (``timeout``) or overloaded (``busy``). ``refuses`` holds the
    environments that answer 401 to every call, as production does for an app that was never
    on sale."""

    def __init__(self, chain: AppleChain) -> None:
        self.chain = chain
        self.subscriptions: list[AppleSubscription] = []
        self.requests: list[tuple[str, str, dict]] = []
        self.fail: str | None = None
        self.refuses: set[str] = set()

    def add(self, subscription: AppleSubscription) -> AppleSubscription:
        if not subscription.transactions:
            subscription.transactions = [subscription.original]
        self.subscriptions.append(subscription)
        return subscription

    def _find(self, environment: str, transaction_id: str) -> AppleSubscription | None:
        for item in self.subscriptions:
            if item.environment == environment and transaction_id in item.transactions:
                return item
        return None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.url.host, request.url.path, dict(request.headers)))
        if self.fail == "down":
            raise httpx.ConnectError("stand-in: unreachable", request=request)
        if self.fail == "timeout":
            raise httpx.ReadTimeout("stand-in: slow", request=request)
        if self.fail == "busy":
            return httpx.Response(503, json={"errorCode": 5000001})
        environment = "sandbox" if "sandbox" in request.url.host else "production"
        if environment in self.refuses:
            return httpx.Response(401)
        parts = request.url.path.strip("/").split("/")
        if parts[:2] != ["inApps", "v1"] or len(parts) != 4:
            return httpx.Response(404)
        found = self._find(environment, parts[3])
        if found is None:
            return httpx.Response(404, json={"errorCode": 4040010,
                                             "errorMessage": "Transaction id not found."})
        if parts[2] == "transactions":
            return httpx.Response(200, json={
                "signedTransactionInfo": self.chain.sign(found.transaction(parts[3]))})
        latest = found.transactions[-1]
        return httpx.Response(200, json={
            "environment": "Production" if environment == "production" else "Sandbox",
            "bundleId": found.bundle,
            "data": [{"subscriptionGroupIdentifier": "20000001", "lastTransactions": [{
                "originalTransactionId": found.original, "status": found.status,
                "signedTransactionInfo": self.chain.sign(found.transaction(latest)),
                "signedRenewalInfo": self.chain.sign(found.renewal())}]}]})


@dataclass
class GoogleSubscription:
    token: str
    state: str = "SUBSCRIPTION_STATE_ACTIVE"
    base: str = BASE_MONTHLY
    product: str = SUBSCRIPTION
    expires: datetime = field(default_factory=lambda: datetime.now(UTC) + timedelta(days=30))
    account: str | None = None
    acknowledged: bool = False
    test: bool = False
    auto_renew: bool = True
    linked: str | None = None

    def resource(self) -> dict:
        found = {
            "kind": "androidpublisher#subscriptionPurchaseV2", "regionCode": "ZZ",
            "subscriptionState": self.state, "startTime": "2026-11-01T10:00:00.123Z",
            "acknowledgementState": "ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED" if self.acknowledged
            else "ACKNOWLEDGEMENT_STATE_PENDING",
            "lineItems": [{"productId": self.product,
                           "expiryTime": self.expires.strftime("%Y-%m-%dT%H:%M:%S.123456789Z"),
                           "autoRenewingPlan": {"autoRenewEnabled": self.auto_renew},
                           "offerDetails": {"basePlanId": self.base}}]}
        if self.account is not None:
            found["externalAccountIdentifiers"] = {"obfuscatedExternalAccountId": self.account}
        if self.test:
            found["testPurchase"] = {}
        if self.linked is not None:
            found["linkedPurchaseToken"] = self.linked
        return found


class FakeGoogleServer:
    """Google's OAuth token endpoint and the Play Developer API's subscriptionsv2.get and
    subscriptions.acknowledge, in memory."""

    def __init__(self) -> None:
        self.subscriptions: dict[str, GoogleSubscription] = {}
        self.requests: list[tuple[str, str]] = []
        self.fail: str | None = None
        self.acknowledged: list[str] = []

    def add(self, subscription: GoogleSubscription) -> GoogleSubscription:
        self.subscriptions[subscription.token] = subscription
        return subscription

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, str(request.url)))
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29.stand-in", "expires_in": 3599,
                                             "token_type": "Bearer"})
        if self.fail == "down":
            raise httpx.ConnectError("stand-in: unreachable", request=request)
        if self.fail == "busy":
            return httpx.Response(503)
        assert request.headers["authorization"] == "Bearer ya29.stand-in"
        path = request.url.path
        prefix = f"/androidpublisher/v3/applications/{PACKAGE}/purchases/"
        if not path.startswith(prefix):
            return httpx.Response(404)
        rest = path[len(prefix):]
        if request.method == "GET" and rest.startswith("subscriptionsv2/tokens/"):
            found = self.subscriptions.get(rest.split("/", 2)[2])
            if found is None:        # a token Google does not know (410 is "over for 60 days")
                return httpx.Response(404, json={"error": {"code": 404}})
            return httpx.Response(200, json=found.resource())
        if request.method == "POST" and rest.startswith(f"subscriptions/{SUBSCRIPTION}/tokens/") \
                and rest.endswith(":acknowledge"):
            token = rest.split("/", 3)[3].removesuffix(":acknowledge")
            if token in self.subscriptions:
                self.subscriptions[token].acknowledged = True
                self.acknowledged.append(token)
                return httpx.Response(204)
        return httpx.Response(404)


# ---- a store client stood in at the interface -------------------------------------------------


class FakeStore:
    """A ``StoreClient`` in memory, for the route and check tests: ``purchases`` maps a
    reference to its answer, or to an exception class to raise."""

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.purchases: dict[str, StoreAnswer | Exception] = {}
        self.down = False
        self.calls: list[tuple[str, str]] = []
        # Whether each ask_again was a quick one (the plan sheet's) or the regular check's.
        self.quick: list[bool] = []
        self.acknowledged: list[str] = []
        # Whether Google takes an acknowledgement (False: its API fails, nothing is done).
        self.acknowledges = True
        # Called once, after the store has made up its answer to the next ask_again and
        # before the asker has it: what happens meanwhile (a claim, another check).
        self.while_asked = None

    def put(self, answer: StoreAnswer) -> StoreAnswer:
        self.purchases[answer.reference] = answer
        return answer

    def change(self, reference: str, **values) -> StoreAnswer:
        answer = replace(self.purchases[reference], **values)
        self.purchases[reference] = answer
        return answer

    def _answer(self, reference: str, *, stored: bool = False) -> StoreAnswer:
        if self.down:
            raise StoreUnreachable("stand-in down")
        found = self.purchases.get(reference)
        if found is None:
            # As the real clients: unknown is no verdict on what the app sends, and the end
            # of a subscription stored before.
            if stored:
                raise PurchaseInvalid("not_found")
            raise PurchaseUnknown("stand-in: no such purchase")
        if isinstance(found, Exception):
            raise found
        return found

    def look_up(self, reference: str) -> StoreAnswer:
        self.calls.append(("look_up", reference))
        return self._answer(reference)

    def ask_again(self, reference: str, environment: str, original_id: str, *,
                  quick: bool = False) -> StoreAnswer:
        self.calls.append(("ask_again", reference))
        self.quick.append(quick)
        try:
            return self._answer(reference, stored=True)
        finally:
            if self.while_asked is not None:
                meanwhile, self.while_asked = self.while_asked, None
                meanwhile()

    def acknowledge(self, answer: StoreAnswer) -> bool:
        if not self.acknowledges:
            return False
        self.acknowledged.append(answer.reference)
        found = self.purchases.get(answer.reference)
        if isinstance(found, StoreAnswer):      # as Google: it no longer waits for it
            self.purchases[answer.reference] = replace(found, unacknowledged=False)
        return True

    def close(self) -> None:
        return None
