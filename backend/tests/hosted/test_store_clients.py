"""The two store clients and the store settings (ADR 0058), without a database.

The break it catches: a request to Apple without a correctly made ES256 token; a signed payload
trusted without Apple's chain (another root, a missing marker, an expired certificate, a forged
signature, ``alg`` other than ES256); a purchase of another app or product, a family-shared copy,
a pending purchase or a revoked one taken as paid; a sandbox purchase looked for only in
production; a store that is down answered as "invalid" (the reader would lose a paid purchase);
a Google purchase token in any log line; a half-configured store accepted; a missing key file
accepted at startup.
"""

from __future__ import annotations

import base64
import json
import logging
import uuid
from pathlib import Path
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from app.config import Settings
from app.hosted.apple_store import AppleStore, JwsVerifier, load_key, make_jwt
from app.hosted.google_play import GooglePlay
from app.hosted.store_api import (
    ACCESS,
    PurchaseInvalid,
    PurchasePending,
    PurchaseUnknown,
    ReferenceRefused,
    StoreUnreachable,
    google_original_id,
)
from app.hosted.store_purchases import StoreConfigurationError, load_store_clients
from tests.hosted.store_fakes import (
    APPLE_MONTHLY,
    APPLE_YEARLY,
    BASE_YEARLY,
    BUNDLE,
    ISSUER,
    KEY_ID,
    AppleChain,
    AppleSubscription,
    FakeAppleServer,
    FakeGoogleServer,
    GoogleSubscription,
    store_settings,
)


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---- Apple: the request's token ------------------------------------------------------------------


def test_the_apple_token_is_es256_with_the_claims_apple_lists(tmp_path) -> None:
    values = store_settings(tmp_path, google=False)
    key = load_key(values["apple_iap_key_path"])
    token = make_jwt(key, issuer=ISSUER, key_id=KEY_ID, bundle_id=BUNDLE, now=1_800_000_000)
    head, body, signature = token.split(".")
    assert json.loads(_unb64(head)) == {"alg": "ES256", "kid": KEY_ID, "typ": "JWT"}
    claims = json.loads(_unb64(body))
    assert claims == {"iss": ISSUER, "iat": 1_800_000_000, "exp": 1_800_000_600,
                      "aud": "appstoreconnect-v1", "bid": BUNDLE}
    assert claims["exp"] - claims["iat"] <= 3600
    raw = _unb64(signature)
    assert len(raw) == 64
    key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"),
                                                 int.from_bytes(raw[32:], "big")),
                            f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))


def test_a_key_file_that_is_not_an_in_app_purchase_key_is_refused(tmp_path) -> None:
    missing = tmp_path / "nothing.p8"
    with pytest.raises(ValueError, match="APPLE_IAP_KEY_PATH"):
        load_key(str(missing))
    wrong = tmp_path / "wrong.p8"
    wrong.write_text("not a key")
    with pytest.raises(ValueError, match="APPLE_IAP_KEY_PATH"):
        load_key(str(wrong))


# ---- Apple: signed payloads -------------------------------------------------------------------


def test_a_payload_signed_through_the_chain_verifies() -> None:
    chain = AppleChain.make()
    assert JwsVerifier(chain.root).payload(chain.sign({"a": 1})) == {"a": 1}


@pytest.mark.parametrize("broken", ["other_root", "no_leaf_marker", "no_intermediate_marker",
                                    "intermediate_not_ca", "leaf_expired", "forged", "alg",
                                    "two_certificates", "not_jws"])
def test_a_payload_that_is_not_apples_is_never_used(broken) -> None:
    chain = AppleChain.make(leaf_marker=broken != "no_leaf_marker",
                            intermediate_marker=broken != "no_intermediate_marker",
                            intermediate_ca=broken != "intermediate_not_ca",
                            leaf_expired=broken == "leaf_expired")
    root = AppleChain.make().root if broken == "other_root" else chain.root
    if broken == "forged":
        jws = chain.sign({"a": 1}, key=ec.generate_private_key(ec.SECP256R1()))
    elif broken == "alg":
        jws = chain.sign({"a": 1}, alg="none")
    elif broken == "two_certificates":
        chain.certificates = chain.certificates[:2]
        jws = chain.sign({"a": 1})
    elif broken == "not_jws":
        jws = "plain text"
    else:
        jws = chain.sign({"a": 1})
    with pytest.raises(StoreUnreachable):
        JwsVerifier(root).payload(jws)


def test_the_bundled_root_is_apple_root_ca_g3() -> None:
    from cryptography import x509

    from app.hosted.apple_store import APPLE_ROOT_CA_G3

    root = x509.load_pem_x509_certificate(APPLE_ROOT_CA_G3)
    assert root.fingerprint(hashes.SHA256()).hex(":").upper() == (
        "63:34:3A:BF:B8:9A:6A:03:EB:B5:7E:9B:3F:5F:A7:BE:7C:4F:5C:75:6F:30:17:B3:A8:C4:88:C3:"
        "65:3E:91:79")
    # A chain under it from anyone else fails: the made-up chain is refused by default.
    with pytest.raises(StoreUnreachable):
        JwsVerifier().payload(AppleChain.make().sign({"a": 1}))


# ---- Apple: asking about a purchase ------------------------------------------------------------


def apple(tmp_path, server: FakeAppleServer) -> AppleStore:
    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                        **store_settings(tmp_path, google=False))
    return AppleStore.from_settings(settings, transport=httpx.MockTransport(server),
                                    verifier=JwsVerifier(server.chain.root))


def _hosted() -> dict:
    return dict(hosted_auth_dsn="postgresql://unused.invalid/a",
                hosted_tenant_dsn="postgresql://unused.invalid/t",
                hosted_billing_dsn="postgresql://unused.invalid/b",
                oidc_issuer="https://idp.example/", oidc_client_id="web",
                oidc_client_secret="not-a-secret",
                oidc_redirect_uri="https://reader.example/api/auth/callback",
                trusted_hosts="reader.example",
                hosted_storage_filesystem_key=base64.b64encode(b"k" * 32).decode("ascii"),
                hosted_storage_filesystem_root="/nonexistent")


@pytest.fixture()
def apple_server() -> FakeAppleServer:
    return FakeAppleServer(AppleChain.make())


def test_a_production_purchase_is_read_with_its_status_and_token(tmp_path, apple_server) -> None:
    token = uuid.uuid4()
    held = apple_server.add(AppleSubscription("2000000000000001", token=token,
                                              product=APPLE_YEARLY))
    answer = apple(tmp_path, apple_server).look_up("2000000000000001")
    assert (answer.provider, answer.environment, answer.original_id, answer.product,
            answer.status, answer.auto_renews, answer.account_token) == (
        "apple", "production", "2000000000000001", "yearly", "active", True, token)
    assert abs(answer.period_ends_at - held.expires) < timedelta(seconds=1)
    hosts = [host for host, _path, _headers in apple_server.requests]
    assert hosts == ["api.storekit.apple.com"] * 2
    assert [path for _h, path, _ in apple_server.requests] == [
        "/inApps/v1/transactions/2000000000000001", "/inApps/v1/subscriptions/2000000000000001"]
    assert all(headers["authorization"].startswith("Bearer ey")
               for _h, _p, headers in apple_server.requests)


def test_a_sandbox_purchase_is_found_after_productions_not_found(tmp_path, apple_server) -> None:
    apple_server.add(AppleSubscription("3000000000000001", environment="sandbox"))
    answer = apple(tmp_path, apple_server).look_up("3000000000000001")
    assert answer.environment == "sandbox" and answer.status == "active"
    assert [host for host, _p, _h in apple_server.requests] == [
        "api.storekit.apple.com", "api.storekit-sandbox.apple.com",
        "api.storekit-sandbox.apple.com"]


def test_a_sandbox_purchase_is_found_while_production_refuses_an_unreleased_app(
        tmp_path, apple_server, caplog) -> None:
    """The break it catches: until an app's first release Apple's production address answers
    401 to the token its sandbox accepts. Stopping there failed every TestFlight and App Review
    purchase with "store unreachable", so the first version could never pass review."""
    caplog.set_level(logging.WARNING)
    apple_server.refuses = {"production"}
    token = uuid.uuid4()
    apple_server.add(AppleSubscription("3000000000000002", environment="sandbox", token=token))
    client = apple(tmp_path, apple_server)
    answer = client.look_up("3000000000000002")
    assert (answer.environment, answer.status, answer.account_token) == (
        "sandbox", "active", token)
    assert [host for host, _p, _h in apple_server.requests] == [
        "api.storekit.apple.com", "api.storekit-sandbox.apple.com",
        "api.storekit-sandbox.apple.com"]
    assert caplog.text == ""                 # a purchase that verified: nothing to report
    # Asked again later (the hourly check), it is the sandbox alone that is asked.
    assert client.ask_again("3000000000000002", "sandbox", "3000000000000002").status == "active"


def test_productions_refusal_alone_decides_nothing(tmp_path, apple_server, caplog) -> None:
    """The breaks it catches: a production 401 read as "no such purchase" (PurchaseUnknown is
    a verdict about both environments, and production was never asked), read as invalid (the
    app would finish a purchase the reader paid for), or a production purchase taken from
    anything but a production answer."""
    caplog.set_level(logging.WARNING)
    apple_server.refuses = {"production"}
    apple_server.add(AppleSubscription("2000000000000009"))          # held in production
    client = apple(tmp_path, apple_server)
    with pytest.raises(StoreUnreachable) as raised:
        client.look_up("2000000000000009")
    assert not isinstance(raised.value, (PurchaseUnknown, PurchaseInvalid))
    assert [host for host, _p, _h in apple_server.requests] == [
        "api.storekit.apple.com", "api.storekit-sandbox.apple.com"]
    assert "production address refused" in caplog.text
    assert "2000000000000009" not in caplog.text
    # A stored production subscription is asked in production only: refused there, it is
    # "could not ask" and the plain credentials line, never a verdict.
    caplog.clear()
    with pytest.raises(StoreUnreachable) as again:
        client.ask_again("2000000000000009", "production", "2000000000000009")
    assert not isinstance(again.value, PurchaseInvalid)
    assert "refused Mothli's own credentials" in caplog.text


@pytest.mark.parametrize("sandbox", [
    httpx.Response(400, json={"errorCode": 4000006}), httpx.Response(503), httpx.Response(403)])
def test_nothing_the_sandbox_says_after_productions_refusal_is_final(tmp_path, caplog,
                                                                     sandbox) -> None:
    """The break it catches: the sandbox calling an id malformed (a 400) taken as "invalid"
    while production, which might hold that purchase, was never asked: the app would finish a
    purchase the reader paid for. And a production refusal that leaves no line in the log."""
    caplog.set_level(logging.WARNING)

    def scripted(request: httpx.Request) -> httpx.Response:
        return sandbox if "sandbox" in request.url.host else httpx.Response(401)

    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                        **store_settings(tmp_path, google=False))
    client = AppleStore.from_settings(settings, transport=httpx.MockTransport(scripted),
                                      verifier=JwsVerifier(AppleChain.make().root))
    with pytest.raises(StoreUnreachable) as raised:
        client.look_up("2000000000000010")
    assert not isinstance(raised.value, (PurchaseUnknown, PurchaseInvalid))
    assert "production address refused" in caplog.text
    assert "2000000000000010" not in caplog.text


def test_both_addresses_refusing_is_a_credentials_fault(tmp_path, apple_server, caplog) -> None:
    caplog.set_level(logging.WARNING)
    apple_server.refuses = {"production", "sandbox"}
    apple_server.add(AppleSubscription("3000000000000003", environment="sandbox"))
    with pytest.raises(StoreUnreachable) as raised:
        apple(tmp_path, apple_server).look_up("3000000000000003")
    assert not isinstance(raised.value, (PurchaseUnknown, PurchaseInvalid))
    assert len(apple_server.requests) == 2
    assert "refused Mothli's own credentials" in caplog.text
    assert "production address" not in caplog.text


def test_test_purchases_off_still_ends_a_sandbox_purchase_when_production_refuses(
        tmp_path, apple_server) -> None:
    apple_server.refuses = {"production"}
    apple_server.add(AppleSubscription("3000000000000004", environment="sandbox"))
    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                        **store_settings(tmp_path, google=False), store_test_purchases="off")
    client = AppleStore.from_settings(settings, transport=httpx.MockTransport(apple_server),
                                      verifier=JwsVerifier(apple_server.chain.root))
    with pytest.raises(PurchaseInvalid) as raised:
        client.look_up("3000000000000004")
    assert raised.value.reason == "test_purchase"


@pytest.mark.parametrize(("change", "reason"), [
    ({"bundle": "example.other.app"}, "other_app"),
    ({"product": "example.other.product"}, "other_product"),
    ({"ownership": "FAMILY_SHARED"}, "family_shared"),
])
def test_another_apps_product_or_a_family_shared_copy_is_invalid(tmp_path, apple_server, change,
                                                                  reason) -> None:
    apple_server.add(AppleSubscription("2000000000000002", **change))
    with pytest.raises(PurchaseInvalid) as raised:
        apple(tmp_path, apple_server).look_up("2000000000000002")
    assert raised.value.reason == reason


def test_an_id_apple_does_not_know_decides_nothing_and_a_malformed_one_is_invalid(
        tmp_path, apple_server) -> None:
    """The break it catches: a transaction made a moment ago, which Apple's servers do not
    know yet in either environment, called invalid: the app would finish it and the reader
    would have paid for nothing. Only what is not a transaction id at all is invalid."""
    client = apple(tmp_path, apple_server)
    with pytest.raises(PurchaseUnknown):
        client.look_up("9999")
    assert len(apple_server.requests) == 2           # production, then the sandbox
    assert issubclass(PurchaseUnknown, StoreUnreachable)
    assert not issubclass(PurchaseUnknown, PurchaseInvalid)
    with pytest.raises(PurchaseInvalid):
        client.look_up("12ab")
    assert len(apple_server.requests) == 2           # the bad one was never sent


@pytest.mark.parametrize(("status", "expected"), [(1, "active"), (2, "ended"), (3, "retrying"),
                                                  (4, "grace"), (5, "revoked")])
def test_apples_statuses_are_mapped(tmp_path, apple_server, status, expected) -> None:
    grace = datetime.now(UTC) + timedelta(days=6)
    apple_server.add(AppleSubscription("2000000000000003", status=status,
                                       grace_until=grace if status == 4 else None,
                                       revoked=datetime.now(UTC) if status == 5 else None))
    answer = apple(tmp_path, apple_server).look_up("2000000000000003")
    assert answer.status == expected
    if status == 4:
        assert abs(answer.period_ends_at - grace) < timedelta(seconds=1)
    if status == 5:
        assert not answer.auto_renews and answer.status not in ACCESS


def test_a_refund_marks_the_transaction_revoked_whatever_the_status(tmp_path,
                                                                    apple_server) -> None:
    apple_server.add(AppleSubscription("2000000000000004", revoked=datetime.now(UTC)))
    assert apple(tmp_path, apple_server).look_up("2000000000000004").status == "revoked"


@pytest.mark.parametrize("fail", ["down", "timeout", "busy"])
def test_apple_down_is_unreachable_after_one_retry(tmp_path, apple_server, fail) -> None:
    apple_server.add(AppleSubscription("2000000000000005"))
    apple_server.fail = fail
    with pytest.raises(StoreUnreachable):
        apple(tmp_path, apple_server).look_up("2000000000000005")
    assert len(apple_server.requests) == 2


def test_asking_again_reads_the_status_of_the_stored_subscription(tmp_path, apple_server) -> None:
    held = apple_server.add(AppleSubscription("2000000000000006",
                                              transactions=["2000000000000006",
                                                            "2000000000000107"]))
    held.expires = datetime.now(UTC) + timedelta(days=60)
    answer = apple(tmp_path, apple_server).ask_again("2000000000000006", "production",
                                                     "2000000000000006")
    assert answer.status == "active"
    assert abs(answer.period_ends_at - held.expires) < timedelta(seconds=1)
    assert [path for _h, path, _ in apple_server.requests] == [
        "/inApps/v1/subscriptions/2000000000000006"]


# ---- Google -------------------------------------------------------------------------------------


def google(tmp_path, server: FakeGoogleServer) -> GooglePlay:
    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                        **store_settings(tmp_path, apple=False))
    return GooglePlay.from_settings(settings, transport=httpx.MockTransport(server))


TOKEN = "invented-purchase-token." + "Ab9_-" * 20


@pytest.mark.parametrize(("state", "expected"), [
    ("SUBSCRIPTION_STATE_ACTIVE", "active"), ("SUBSCRIPTION_STATE_IN_GRACE_PERIOD", "grace"),
    ("SUBSCRIPTION_STATE_CANCELED", "active"), ("SUBSCRIPTION_STATE_ON_HOLD", "retrying"),
    ("SUBSCRIPTION_STATE_PAUSED", "ended"), ("SUBSCRIPTION_STATE_EXPIRED", "ended")])
def test_googles_states_are_mapped(tmp_path, state, expected) -> None:
    server = FakeGoogleServer()
    account = str(uuid.uuid4())
    server.add(GoogleSubscription(TOKEN, state=state, base=BASE_YEARLY, account=account))
    answer = google(tmp_path, server).look_up(TOKEN)
    assert (answer.provider, answer.status, answer.product, answer.environment,
            str(answer.account_token), answer.original_id) == (
        "google", expected, "yearly", "production", account, google_original_id(TOKEN))
    # A cancelled plan keeps access to its end, and does not renew; one on hold still does
    # (Google goes on retrying the payment).
    assert answer.auto_renews is (state in ("SUBSCRIPTION_STATE_ACTIVE",
                                            "SUBSCRIPTION_STATE_IN_GRACE_PERIOD",
                                            "SUBSCRIPTION_STATE_ON_HOLD"))


def test_a_pending_purchase_decides_nothing_and_is_never_invalid(tmp_path) -> None:
    """The break it catches: a purchase Google still waits to be paid for (cash at a shop)
    called invalid, which the app takes as final and drops; or taken as paid. Sent by the app
    or asked about again, it is "not decided": the app keeps it, a stored row is not ended."""
    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN, state="SUBSCRIPTION_STATE_PENDING"))
    client = google(tmp_path, server)
    with pytest.raises(PurchasePending):
        client.look_up(TOKEN)
    with pytest.raises(StoreUnreachable):
        client.ask_again(TOKEN, "production", google_original_id(TOKEN))
    assert issubclass(PurchasePending, StoreUnreachable)
    assert not issubclass(PurchasePending, PurchaseInvalid)
    assert server.acknowledged == []


def test_another_product_is_invalid_and_a_token_google_does_not_know_decides_nothing(
        tmp_path) -> None:
    """The break it catches: Google's 404 about a token the app sends (a purchase it does not
    know yet, or a wrong package name in the settings) called invalid: the app would not
    acknowledge the purchase and Google would refund it."""
    server = FakeGoogleServer()
    client = google(tmp_path, server)
    server.add(GoogleSubscription(TOKEN, product="another_product"))
    with pytest.raises(PurchaseInvalid):
        client.look_up(TOKEN)
    server.add(GoogleSubscription(TOKEN, base="another-base"))
    with pytest.raises(PurchaseInvalid):
        client.look_up(TOKEN)
    with pytest.raises(PurchaseUnknown):
        client.look_up("unknown-" + TOKEN)


def test_what_a_purchase_token_looks_like_is_googles_to_say(tmp_path) -> None:
    """The break it catches: a token refused here, finally, for a character this server did
    not expect (Google promises no alphabet): the app would finish a real purchase unrecorded
    and, unacknowledged, Google would refund it. Any printable text of a token's length is put
    to Google, whose answer decides; what cannot be a token at all is refused without a call,
    and never as an invalid purchase."""
    server = FakeGoogleServer()
    client = google(tmp_path, server)
    odd = "AO-J1Oz~x:y+z=has spaces(and)*more!" + "k" * 40
    server.add(GoogleSubscription(odd, account=str(uuid.uuid4())))
    assert client.look_up(odd).status == "active"
    with pytest.raises(PurchaseUnknown):
        client.look_up("short")
    with pytest.raises(PurchaseUnknown):
        client.look_up("another one with spaces " + "k" * 2000)
    asked = len(server.requests)
    for never in ("", "k" * 2049, "caf\u00e9-" + TOKEN, "line\nbreak-" + TOKEN,
                  "nul\x00-" + TOKEN, "tab\t-" + TOKEN):
        with pytest.raises(ReferenceRefused):
            client.look_up(never)
        with pytest.raises(ReferenceRefused):
            client.ask_again(never, "production", google_original_id(never))
    assert len(server.requests) == asked
    assert issubclass(ReferenceRefused, StoreUnreachable)
    assert not issubclass(ReferenceRefused, PurchaseInvalid)


def test_a_purchase_that_replaces_another_names_the_token_it_replaces(tmp_path) -> None:
    server = FakeGoogleServer()
    client = google(tmp_path, server)
    server.add(GoogleSubscription(TOKEN))
    server.add(GoogleSubscription(TOKEN + "new", linked=TOKEN))
    assert client.look_up(TOKEN).linked_reference is None
    assert client.look_up(TOKEN + "new").linked_reference == TOKEN
    # Never itself, and never what could not be a token.
    for linked in (TOKEN + "x", "caf\u00e9", ""):
        server.add(GoogleSubscription(TOKEN + "x", linked=linked))
        assert client.look_up(TOKEN + "x").linked_reference is None


def test_test_purchases_can_be_switched_off_for_both_stores(tmp_path, apple_server) -> None:
    """STORE_TEST_PURCHASES=off: Apple's sandbox and Google's licence testers are refused as
    the stores' own word that no money was taken, sent by the app or stored before, and
    production purchases are untouched. On (the default) they are honoured: App Review buys
    in the sandbox against the production server."""
    assert Settings(_env_file=None).store_test_purchases == "on"
    off = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                   **store_settings(tmp_path), store_test_purchases="off")
    apple_off = AppleStore.from_settings(off, transport=httpx.MockTransport(apple_server),
                                         verifier=JwsVerifier(apple_server.chain.root))
    apple_server.add(AppleSubscription("3000000000000007", environment="sandbox"))
    apple_server.add(AppleSubscription("2000000000000007"))
    with pytest.raises(PurchaseInvalid) as raised:
        apple_off.look_up("3000000000000007")
    assert raised.value.reason == "test_purchase"
    assert apple_off.look_up("2000000000000007").environment == "production"
    asked = len(apple_server.requests)
    with pytest.raises(PurchaseInvalid) as raised:
        apple_off.ask_again("3000000000000007", "sandbox", "3000000000000007")
    assert raised.value.reason == "test_purchase" and len(apple_server.requests) == asked
    # An id neither environment knows is still no verdict.
    with pytest.raises(PurchaseUnknown):
        apple_off.look_up("3000000000000999")
    assert apple(tmp_path, apple_server).look_up("3000000000000007").environment == "sandbox"

    server = FakeGoogleServer()
    google_off = GooglePlay.from_settings(off, transport=httpx.MockTransport(server))
    server.add(GoogleSubscription(TOKEN, test=True))
    server.add(GoogleSubscription(TOKEN + "real"))
    for ask in (lambda: google_off.look_up(TOKEN),
                lambda: google_off.ask_again(TOKEN, "sandbox", google_original_id(TOKEN))):
        with pytest.raises(PurchaseInvalid) as raised:
            ask()
        assert raised.value.reason == "test_purchase"
    assert google_off.look_up(TOKEN + "real").environment == "production"
    assert google(tmp_path, server).look_up(TOKEN).environment == "sandbox"
    with pytest.raises(ValueError, match="store_test_purchases|STORE_TEST_PURCHASES"):
        Settings(_env_file=None, store_test_purchases="sometimes")


def test_a_license_testers_purchase_is_sandbox(tmp_path) -> None:
    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN, test=True))
    assert google(tmp_path, server).look_up(TOKEN).environment == "sandbox"


def test_an_unacknowledged_purchase_is_acknowledged_by_the_server(tmp_path) -> None:
    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN))
    client = google(tmp_path, server)
    answer = client.look_up(TOKEN)
    assert answer.unacknowledged
    assert client.acknowledge(answer)
    assert server.acknowledged == [TOKEN]
    assert not client.look_up(TOKEN).unacknowledged


def test_google_down_is_unreachable(tmp_path) -> None:
    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN))
    server.fail = "down"
    with pytest.raises(StoreUnreachable):
        google(tmp_path, server).look_up(TOKEN)


def test_no_log_line_ever_holds_a_google_purchase_token(tmp_path, caplog, monkeypatch) -> None:
    """httpx logs every request's URL at INFO; a Play URL carries the token in its path."""
    caplog.set_level(logging.DEBUG)
    # Whatever an earlier test left of httpx's own logger: here it logs everything it can.
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", False)
    caplog.set_level(logging.DEBUG, logger="httpx")
    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN))
    client = google(tmp_path, server)
    client.acknowledge(client.look_up(TOKEN))
    server.fail = "busy"
    with pytest.raises(StoreUnreachable):
        client.look_up(TOKEN)
    assert any(TOKEN in url for _method, url in server.requests)        # it was sent
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in text and google_original_id(TOKEN) not in text
    logged_hosts = {urlsplit(word).hostname for word in text.split()}
    assert any(host == "oauth2.googleapis.com" for host in logged_hosts)   # httpx did log


def test_no_log_line_holds_an_apple_transaction_id_either(tmp_path, apple_server, caplog,
                                                         monkeypatch) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", False)
    caplog.set_level(logging.DEBUG, logger="httpx")
    apple_server.add(AppleSubscription("3000000000000077", environment="sandbox"))
    client = apple(tmp_path, apple_server)
    client.look_up("3000000000000077")
    with pytest.raises(PurchaseUnknown):
        client.look_up("3000000000000078")
    # A line httpx writes about any other host still passes the filter.
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200))) as h:
        h.get("https://other.example/path-that-is-logged")
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "3000000000000077" not in text and "3000000000000078" not in text
    assert "storekit" not in text and "path-that-is-logged" in text


# ---- the plan sheet's quick question, and what a stored reference's refusal decides -----------


def test_a_quick_question_is_one_short_call_with_no_retry(tmp_path, apple_server) -> None:
    """The plan sheet asks while a reader waits: one call, a shorter timeout, no second try."""
    apple_server.add(AppleSubscription("2000000000000008"))
    client = apple(tmp_path, apple_server)
    assert client.ask_again("2000000000000008", "production", "2000000000000008",
                            quick=True).status == "active"
    apple_server.requests.clear()
    apple_server.fail = "busy"
    with pytest.raises(StoreUnreachable):
        client.ask_again("2000000000000008", "production", "2000000000000008", quick=True)
    assert len(apple_server.requests) == 1
    apple_server.requests.clear()
    with pytest.raises(StoreUnreachable):
        client.ask_again("2000000000000008", "production", "2000000000000008")
    assert len(apple_server.requests) == 2                  # the regular check tries twice

    server = FakeGoogleServer()
    server.add(GoogleSubscription(TOKEN))
    play = google(tmp_path / "g", server)
    assert play.ask_again(TOKEN, "production", google_original_id(TOKEN),
                          quick=True).status == "active"
    server.fail = "busy"
    server.requests.clear()
    with pytest.raises(StoreUnreachable):
        play.ask_again(TOKEN, "production", google_original_id(TOKEN), quick=True)
    assert len(server.requests) == 1


def test_a_store_that_stops_finding_a_stored_purchase_says_invalid_a_bad_request_nothing(
        tmp_path) -> None:
    """A stored reference was answered for once. "Not found" now is the store's word (the
    plan ends); "bad request" now is a fault of ours or theirs, and decides nothing."""
    answers: list[httpx.Response] = []

    def scripted(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29.stand-in",
                                             "expires_in": 3599})
        return answers.pop(0)

    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                        **store_settings(tmp_path))
    transport = httpx.MockTransport(scripted)
    store = AppleStore.from_settings(settings, transport=transport,
                                     verifier=JwsVerifier(AppleChain.make().root))
    play = GooglePlay.from_settings(settings, transport=transport)
    not_found = {"errorCode": 4040010, "errorMessage": "Transaction id not found."}
    answers[:] = [httpx.Response(404, json=not_found)]
    with pytest.raises(PurchaseInvalid, match="not_found"):
        store.ask_again("2000000000000009", "production", "2000000000000009")
    answers[:] = [httpx.Response(400, json={"errorCode": 4000006})]
    with pytest.raises(StoreUnreachable):
        store.ask_again("2000000000000009", "production", "2000000000000009")
    # The same 400 about an id the app has just sent is the app's mistake: invalid.
    answers[:] = [httpx.Response(400, json={"errorCode": 4000006})]
    with pytest.raises(PurchaseInvalid, match="malformed"):
        store.look_up("2000000000000009")
    # Apple's "try again" 404s are tried again, once, and are never "not found".
    retryable = {"errorCode": 4040002, "errorMessage": "Account not found. Please try again."}
    answers[:] = [httpx.Response(404, json=retryable), httpx.Response(404, json=retryable)]
    with pytest.raises(StoreUnreachable):
        store.look_up("2000000000000009")
    assert answers == []
    # Apple refusing Mothli's own token is never the reader's fault. (Production's refusal
    # sends the question to the sandbox; here that refuses too.)
    answers[:] = [httpx.Response(401), httpx.Response(401)]
    with pytest.raises(StoreUnreachable):
        store.look_up("2000000000000009")
    assert answers == []
    # Google: gone (410) or unknown (404) ends it; a 400 about a stored token decides nothing;
    # a refused access token is asked for again once; a refusal of the account is ours.
    for status in (404, 410):
        answers[:] = [httpx.Response(status)]
        with pytest.raises(PurchaseInvalid, match="not_found"):
            play.ask_again(TOKEN, "production", google_original_id(TOKEN))
    answers[:] = [httpx.Response(400)]
    with pytest.raises(StoreUnreachable):
        play.ask_again(TOKEN, "production", google_original_id(TOKEN))
    # About a token the app has just sent, 404 and 400 decide nothing (the app keeps the
    # purchase); only 410, a purchase over for more than 60 days, is invalid.
    for status in (400, 404):
        answers[:] = [httpx.Response(status)]
        with pytest.raises(PurchaseUnknown):
            play.look_up(TOKEN)
    answers[:] = [httpx.Response(410)]
    with pytest.raises(PurchaseInvalid, match="not_found"):
        play.look_up(TOKEN)
    # Apple: not found in production and in the sandbox, about an id the app has just sent.
    answers[:] = [httpx.Response(404, json=not_found), httpx.Response(404, json=not_found)]
    with pytest.raises(PurchaseUnknown):
        store.look_up("2000000000000009")
    assert answers == []
    answers[:] = [httpx.Response(401), httpx.Response(200, json=GoogleSubscription(
        TOKEN).resource())]
    assert play.look_up(TOKEN).status == "active" and answers == []
    answers[:] = [httpx.Response(403)]
    with pytest.raises(StoreUnreachable):
        play.look_up(TOKEN)
    answers[:] = [httpx.Response(200, json={"subscriptionState":
                                            "SUBSCRIPTION_STATE_UNSPECIFIED"})]
    with pytest.raises(StoreUnreachable):
        play.look_up(TOKEN)


def test_only_ascii_digits_are_an_apple_transaction_id(tmp_path, apple_server) -> None:
    client = apple(tmp_path, apple_server)
    for reference in ("٢٠٠٠٠٠٠٠٠٠", "²²²²", "20000000000000 1", "2" * 41, ""):
        with pytest.raises(PurchaseInvalid, match="malformed"):
            client.look_up(reference)
    assert apple_server.requests == []


# ---- settings ----------------------------------------------------------------------------------


def test_a_half_configured_store_is_refused_by_name(tmp_path) -> None:
    values = store_settings(tmp_path)
    for missing in ("apple_iap_key_id", "google_play_base_yearly"):
        broken = {**values, missing: ""}
        with pytest.raises(ValueError, match=missing.upper()):
            Settings(_env_file=None, deployment_mode="hosted", **_hosted(), **broken)
    with pytest.raises(ValueError, match="APPLE_IAP_ISSUER_ID must be"):
        Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                 **{**values, "apple_iap_issuer_id": "not-an-issuer"})
    with pytest.raises(ValueError, match="the same"):
        Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                 **{**values, "apple_product_yearly": APPLE_MONTHLY})


def test_each_store_is_on_alone_and_nothing_is_on_by_default(tmp_path) -> None:
    assert Settings(_env_file=None, deployment_mode="hosted", **_hosted()).stores_on() == ()
    apple_only = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                          **store_settings(tmp_path, google=False))
    assert apple_only.stores_on() == ("apple",)


def test_a_missing_key_file_or_no_billing_role_stops_startup(tmp_path) -> None:
    values = store_settings(tmp_path)
    good = Settings(_env_file=None, deployment_mode="hosted", **_hosted(), **values)
    assert set(load_store_clients(good)) == {"apple", "google"}
    (tmp_path / "google.json").unlink()
    with pytest.raises(StoreConfigurationError, match="GOOGLE_PLAY_CREDENTIALS_PATH"):
        load_store_clients(good)
    no_billing = Settings(_env_file=None, deployment_mode="hosted",
                          **{**_hosted(), "hosted_billing_dsn": None}, **values)
    with pytest.raises(StoreConfigurationError, match="HOSTED_BILLING_DSN"):
        load_store_clients(no_billing)


def test_the_key_check_says_ok_or_refused_for_each_store_and_nothing_of_a_key(
        tmp_path, capsys, monkeypatch) -> None:
    """``python -m app.hosted.store_check --keys``, which ``deploy/setup.sh check`` runs in a
    one-off web container before the web is restarted. The break it catches: a key file that
    is missing, unreadable or not a key found only when the web process starts, which stops
    the site; or a line that shows a path, a file's content or the service account."""
    from app.hosted import store_check

    made = store_settings(tmp_path)
    settings = Settings(_env_file=None, deployment_mode="hosted", **_hosted(), **made)
    assert store_check.keys(settings) == 0
    assert capsys.readouterr().out.splitlines() == [
        "ok APPLE_IAP_KEY_PATH", "ok GOOGLE_PLAY_CREDENTIALS_PATH"]
    # No store is asked: nothing here could answer.
    apple_file, google_file = (Path(made[name]) for name in (
        "apple_iap_key_path", "google_play_credentials_path"))
    secret = google_file.read_text(encoding="utf-8")
    google_file.write_text('{"type": "service_account", "client_email": "a@b.example",'
                           ' "private_key": "not a key at all"}', encoding="utf-8")
    assert store_check.keys(settings) == 2
    printed = capsys.readouterr().out
    assert printed.splitlines() == [
        "ok APPLE_IAP_KEY_PATH",
        "refused GOOGLE_PLAY_CREDENTIALS_PATH: GOOGLE_PLAY_CREDENTIALS_PATH is not a readable"
        " service account key file (JSON)"]
    google_file.write_text(secret, encoding="utf-8")
    apple_file.unlink()                      # missing, or not readable by the web's user
    assert store_check.keys(settings) == 2
    printed += capsys.readouterr().out
    assert "refused APPLE_IAP_KEY_PATH: APPLE_IAP_KEY_PATH is not a readable .p8 key file" \
        in printed and "ok GOOGLE_PLAY_CREDENTIALS_PATH" in printed
    for never in (str(tmp_path), "not a key at all", "a@b.example", "invented.example",
                  "PRIVATE KEY"):
        assert never not in printed
    # One store on: the other is not spoken of. None on: nothing to check.
    only = Settings(_env_file=None, deployment_mode="hosted", **_hosted(),
                    **store_settings(tmp_path / "one", apple=False))
    assert store_check.keys(only) == 0
    assert capsys.readouterr().out.splitlines() == ["ok GOOGLE_PLAY_CREDENTIALS_PATH"]
    none = Settings(_env_file=None, deployment_mode="hosted", **_hosted())
    assert store_check.keys(none) == 0 and capsys.readouterr().out == ""
    # The command: the same, and settings that do not load are said so without their reason.
    import app.config

    monkeypatch.setattr(app.config, "Settings", lambda: only)
    assert store_check.main(["--keys"]) == 0
    assert capsys.readouterr().out.splitlines() == ["ok GOOGLE_PLAY_CREDENTIALS_PATH"]

    def refuses():
        raise ValueError("APPLE_IAP_KEY_ID must be 10 letters: got a-secret-looking-value")

    monkeypatch.setattr(app.config, "Settings", refuses)
    assert store_check.main(["--keys"]) == 2
    said = capsys.readouterr()
    assert said.out.splitlines() == ["refused SETTINGS: the settings do not load"]
    assert "secret-looking" not in said.out + said.err
