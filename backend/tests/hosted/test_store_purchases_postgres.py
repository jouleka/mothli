"""The plan bought in the apps (ADR 0058, migration 0054), on real PostgreSQL.

Through the hosted HTTP app: each reader is signed in on the web (the cookie and its CSRF token),
in the iPhone app and in the Android app (bearer tokens) through a stand-in sign-in service, so
one account is seen from all three. The tenant role, the billing role, the worker's and the
operator's are granted exactly what the deployment's role script grants them. The stores are
stood in at the client interface (``FakeStore``), and once behind the real clients
(``httpx.MockTransport``): nothing calls Apple, Google, Paddle or a model, and every id is
invented.

The breaks it catches: a purchase that does not make its reader paying everywhere; one taken by
an account it was not bought for; a purchase of another app or product, a family-shared copy, a
pending or a refunded one taken as paid; a paid purchase lost because a store was down, the
reader had not answered about AI, was waiting to be erased, or used an old build; access kept
after an expiry or a refund, or lost during a grace period or a payment retry; a renewal not
seen until the next hour; a browser handed the binding token or sold a second plan; a reader's
row, a purchase token or a transaction id read by a role that should not, or written to a log.
"""

from __future__ import annotations

import dataclasses
import io
import json
import logging
import uuid
import zipfile
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient
from psycopg import conninfo, sql
from psycopg.rows import dict_row

from app.hosted import store_check, store_purchases
from app.hosted.apple_store import AppleStore, JwsVerifier
from app.hosted.auth.api import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.hosted.auth.models import Principal
from app.hosted.auth.tokens import digest_token, new_token
from app.hosted.google_play import GooglePlay
from app.hosted.purge import PostgresAccountPurge, purge_due_accounts
from app.hosted.store_api import (
    PurchaseInvalid,
    PurchasePending,
    PurchaseUnknown,
    StoreAnswer,
    StoreUnreachable,
    google_original_id,
)
from app.hosted.store_purchases import EndingOut, PlanOut
from app.main import create_app
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted import test_delete_while_paying_postgres as deleting
from tests.hosted import test_paddle_messages_postgres as messages
from tests.hosted.store_fakes import (
    APPLE_MONTHLY,
    APPLE_YEARLY,
    BASE_MONTHLY,
    BASE_YEARLY,
    BUNDLE,
    ISSUER,
    KEY_ID,
    PACKAGE,
    SUBSCRIPTION,
    AppleChain,
    AppleSubscription,
    FakeAppleServer,
    FakeGoogleServer,
    FakeStore,
    GoogleSubscription,
)
from tests.hosted.test_background_by_state_postgres import pay
from tests.hosted.test_billing import OPERATOR
from tests.hosted.test_companion_stream_postgres import (
    CHAT,
    restore_caps,  # noqa: F401  (autouse: the hosted app sets this process's caps)
)
from tests.hosted.test_credential_policy import NATIVE, STORES
from tests.hosted.test_deploy import load_roles
from tests.hosted.test_mothli_gate_postgres import gate_of
from tests.hosted.test_paddle_messages_postgres import PADDLE
from tests.hosted.test_paddle_subscribe_postgres import CHECKOUT_URL, KEY
from tests.hosted.test_tenant_postgres import UnusedOIDCClient

pytestmark = pytest.mark.postgres

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
# New readers: a purchase is what makes them paying here.
readers = read_map_gate.new_readers
billing_dsn = messages.billing_dsn
purge_dsn = deleting.purge_dsn

NOW = datetime(2026, 7, 16, 12, tzinfo=UTC)          # the sign-in service's clock only
CLIENT = {"ios": "platform=ios; version=1.0.0; build=1",
          "android": "platform=android; version=1.0.0; build=1"}
APPLE_SET = {name: value for name, value in STORES.items() if name.startswith("apple_")}
GOOGLE_SET = {name: value for name, value in STORES.items() if name.startswith("google_")}
PURCHASES = "/api/billing/store/purchases"
PLAN_KEYS = {"state", "why", "plan", "next_date", "subscribed", "cancel_scheduled",
             "payment_retrying", "paid_by", "sources", "manage", "checkout", "store"}
SOURCE_KEYS = {"provider", "plan", "renews", "next_date", "retrying", "manage_at"}
# Invented references: Apple's transaction ids are digits, Google's purchase tokens are opaque.
TXN = "2000000000004411"
TXN_NEXT = "2000000000004999"
TOKEN = "invented-purchase-token." + "Qz7_-" * 24
PRODUCTS = {"apple": {"monthly": STORES["apple_product_monthly"],
                      "yearly": STORES["apple_product_yearly"]},
            "google": {"subscription": STORES["google_play_subscription"],
                       "monthly": STORES["google_play_base_monthly"],
                       "yearly": STORES["google_play_base_yearly"]}}


def soon(**delta) -> datetime:
    return datetime.now(UTC) + timedelta(**(delta or {"days": 30}))


def iso(when: datetime) -> str:
    return when.astimezone(UTC).isoformat()


def bought(store: str, *, product: str = "monthly", reference: str | None = None,
           original: str | None = None, status: str = "active", ends: datetime | None = None,
           token: uuid.UUID | None = None, environment: str = "production",
           renews: bool = True, unacknowledged: bool = False) -> StoreAnswer:
    """A purchase as its store answers for it."""
    reference = reference or (TXN if store == "apple" else TOKEN)
    if original is None:
        original = reference if store == "apple" else google_original_id(reference)
    return StoreAnswer(provider=store, environment=environment, original_id=original,
                       product=product, reference=reference, status=status,
                       period_ends_at=ends or soon(), auto_renews=renews, account_token=token,
                       unacknowledged=unacknowledged)


class Sessions:
    """A stand-in sign-in service: each reader has a web, an iPhone and an Android session,
    found only for the kinds asked for, as the real repository finds them."""

    def __init__(self, owners: dict) -> None:
        self.rows: dict[bytes, Principal] = {}
        self.tokens: dict[str, dict[str, str]] = {}
        for label, owner in owners.items():
            csrf = new_token()
            self.tokens[label] = {"csrf": csrf}
            for kind in ("web", "ios", "android"):
                token = self.tokens[label][kind] = new_token()
                self.rows[digest_token(token)] = Principal(
                    owner_id=owner, session_id=uuid.uuid4(), display_name=f"Reader {label}",
                    email=None, csrf_digest=digest_token(csrf),
                    expires_at=NOW + timedelta(days=1), client_kind=kind,
                    authenticated_at=None if kind == "web" else NOW - timedelta(minutes=1))

    def waiting_to_be_erased(self, owner: uuid.UUID, erase_after: datetime) -> None:
        for digest, principal in list(self.rows.items()):
            if principal.owner_id == owner:
                self.rows[digest] = dataclasses.replace(principal, erase_after=erase_after)

    async def check_runtime_role(self) -> None:
        return None

    async def auto_link(self, *, owner_id):
        return "unasked", None

    async def notices(self, *, owner_id, session_id=None, identity_id=None):
        return []

    async def account_methods(self, *, owner_id, methods=frozenset()):
        return ["google"]

    async def remove_expired_links(self, **_unused):
        return 0

    async def session_ended_reason(self, **_unused):
        return None

    async def authenticate_session(self, *, session_digest, now, idle_ttl, client_kinds=("web",)):
        principal = self.rows.get(session_digest)
        return principal if principal is not None and principal.client_kind in client_kinds \
            else None

    async def account_joined(self, *, owner_id):
        return datetime(2026, 7, 1, 9, tzinfo=UTC)


class Person:
    """One reader: in the browser, and in either app (which never sends a cookie)."""

    def __init__(self, app, sessions: Sessions, label: str, owner: uuid.UUID) -> None:
        self.owner, self._tokens = owner, sessions.tokens[label]
        self.csrf = self._tokens["csrf"]
        self.browser = TestClient(app, base_url="https://reader.example")
        self.browser.cookies.set(SESSION_COOKIE, self._tokens["web"], domain="reader.example",
                                 path="/")
        self.browser.cookies.set(CSRF_COOKIE, self.csrf, domain="reader.example", path="/")
        self.phone = TestClient(app, base_url="https://reader.example")

    def web(self, method: str, path: str, body=None):
        return self.browser.request(method, path, json=body, headers={CSRF_HEADER: self.csrf})

    def app(self, method: str, path: str, body=None, *, on: str = "ios"):
        return self.phone.request(method, path, json=body, headers={
            "Authorization": "Bearer mth_" + self._tokens[on], "X-Mothli-Client": CLIENT[on]})

    def plan(self, on: str = "ios") -> dict:
        response = self.web("GET", "/api/billing/plan") if on == "web" else self.app(
            "GET", "/api/billing/plan", on=on)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "private, no-store"
        found = response.json()
        assert set(found) == PLAN_KEYS
        PlanOut.model_validate(found)
        for source in found["sources"]:
            assert set(source) == SOURCE_KEYS
        return found

    def token(self, on: str = "ios") -> uuid.UUID:
        """The account's binding token, as the app reads it before a purchase."""
        return uuid.UUID(self.plan(on)["store"]["account_token"])

    def send(self, store: str, product: str | None, reference: str, *,
             on: str | None = None):
        on = on or ("ios" if store == "apple" else "android")
        return self.app("POST", PURCHASES, {"store": store, "product": product,
                                            "reference": reference}, on=on)

    def says_yes_to_ai(self) -> None:
        response = self.app("PUT", "/api/consent/ai", {"version": 1, "decision": "granted"})
        assert response.status_code == 200, response.text


@pytest.fixture()
def open_shop(tenant_dsn: str, billing_dsn: str, database: str, readers: dict, tmp_path):
    """The hosted app with the stores given switched on and stood in: ``open_shop()`` answers
    the app, the two stand-in stores, the two readers, and the addresses of the database."""
    with ExitStack() as stack:
        def make(*, stores=("apple", "google"), clients=None, **overrides):
            sessions = Sessions(readers)
            fakes = clients if clients is not None else {name: FakeStore(name)
                                                         for name in stores}
            settings = {**CHAT, **NATIVE, "hosted_billing_dsn": billing_dsn}
            for name in stores:
                settings.update(APPLE_SET if name == "apple" else GOOGLE_SET)
            app = create_app(
                read_map_gate.hosted_settings(tenant_dsn, tmp_path / "objects",
                                              **{**settings, **overrides}),
                auth_repository=sessions, oidc_client=UnusedOIDCClient(),
                auth_clock=lambda: NOW, store_clients=fakes if stores else None)
            stack.enter_context(TestClient(app, base_url="https://reader.example"))
            return SimpleNamespace(
                app=app, sessions=sessions, stores=fakes, apple=fakes.get("apple"),
                google=fakes.get("google"), database=database, billing=billing_dsn,
                a=Person(app, sessions, "a", readers["a"]),
                b=Person(app, sessions, "b", readers["b"]))

        yield make


@pytest.fixture()
def shop(open_shop):
    return open_shop()


def held(dsn: str, owner: uuid.UUID | None = None) -> list[dict]:
    """The stored subscriptions (read past row-level security), oldest first."""
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT * FROM plan_subscriptions WHERE %s::uuid IS NULL OR owner_id = %s"
            " ORDER BY created_at, provider, original_id", (owner, owner)).fetchall()


def standing(dsn: str, owner: uuid.UUID) -> tuple:
    with psycopg.connect(dsn) as conn:
        return conn.execute("SELECT state, why, paid_by FROM reader_plan_state(%s)",
                            (owner,)).fetchone()


def change_row(dsn: str, text: str, *values) -> None:
    """Move a stored row's clock, as time passing would (written past row-level security)."""
    with psycopg.connect(dsn) as conn:
        conn.execute(f"UPDATE plan_subscriptions SET {text}", values)


def run_check(shop, **options) -> tuple[int, int, int]:
    return store_check.check(shop.billing, shop.stores, size=options.pop("size", 50),
                             pause=0.5, sleep=lambda _seconds: None, **options)


def buy(shop, person: Person, store: str = "apple", *, product: str = "monthly", on=None,
        **answer) -> StoreAnswer:
    """The whole way in: the app reads the account's binding token, the store sells the plan
    carrying it, and the app sends the purchase."""
    on = on or ("ios" if store == "apple" else "android")
    purchase = shop.stores[store].put(
        bought(store, product=product, token=person.token(on), **answer))
    response = person.send(store, product, purchase.reference, on=on)
    assert response.status_code == 200, response.text
    return purchase


# ---- a purchase makes its reader paying, everywhere ---------------------------------------------


@pytest.mark.parametrize(("store", "product"), [("apple", "monthly"), ("apple", "yearly"),
                                                ("google", "monthly"), ("google", "yearly")])
def test_a_purchase_in_an_app_is_the_plan_everywhere_the_reader_signs_in(shop, store,
                                                                         product) -> None:
    a, b = shop.a, shop.b
    on = "ios" if store == "apple" else "android"
    assert standing(shop.database, a.owner) == ("new", None, None)
    assert a.web("GET", "/api/reader/conversation").json() == gate_of(None)
    purchase = shop.stores[store].put(bought(store, product=product, token=a.token(on)))

    response = a.send(store, product, purchase.reference)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    answered = response.json()
    assert set(answered) == PLAN_KEYS
    PlanOut.model_validate(answered)
    source = {"provider": store, "plan": product, "renews": True,
              "next_date": iso(purchase.period_ends_at), "retrying": False,
              "manage_at": "app_store" if store == "apple" else "google_play"}
    assert {key: answered[key] for key in PLAN_KEYS - {"store"}} == {
        "state": "paying", "why": None, "plan": product,
        "next_date": iso(purchase.period_ends_at), "subscribed": False,
        "cancel_scheduled": False, "payment_retrying": False, "paid_by": store,
        "sources": [source], "manage": False, "checkout": None}
    assert answered["store"]["can_buy"] is False and answered["store"]["why_not"] == "paying"

    # One answer for every gate: the function, the web's gated route, each client's plan.
    assert standing(shop.database, a.owner) == ("paying", None, store)
    assert a.web("GET", "/api/reader/conversation").status_code == 200
    for where in ("web", "ios", "android"):
        seen = a.plan(where)
        assert (seen["state"], seen["paid_by"], seen["plan"], seen["sources"]) == (
            "paying", store, product, [source]), where
    # One row, for this reader, holding what the store said and nothing else's.
    (row,) = held(shop.database)
    assert (row["owner_id"], row["provider"], row["environment"], row["original_id"],
            row["product"], row["reference"], row["status"], row["period_ends_at"],
            row["auto_renews"]) == (
        a.owner, store, "production", purchase.original_id, product, purchase.reference,
        "active", purchase.period_ends_at, True)
    assert row["first_paid_at"] is not None and row["checked_at"] is not None
    # The other reader is where they were.
    assert standing(shop.database, b.owner) == ("new", None, None)
    assert b.web("GET", "/api/reader/conversation").json() == gate_of(None)
    assert b.plan("web")["sources"] == []


def test_sending_the_same_purchase_again_is_answered_the_same_and_stores_one_row(shop) -> None:
    a = shop.a
    purchase = buy(shop, a)
    first = a.plan()
    before = held(shop.database)
    for _ in range(2):
        again = a.send("apple", "monthly", purchase.reference)
        assert again.status_code == 200 and again.json() == first
    after = held(shop.database)
    assert len(after) == 1
    assert {k: v for k, v in after[0].items() if k != "checked_at"} == {
        k: v for k, v in before[0].items() if k != "checked_at"}
    # A later transaction of the same subscription (a renewal the app sends) is the same row,
    # asked about from then on with the newer id.
    shop.apple.put(bought("apple", reference=TXN_NEXT, original=TXN, token=a.token(),
                          ends=soon(days=60)))
    assert a.send("apple", "monthly", TXN_NEXT).status_code == 200
    (row,) = held(shop.database)
    assert (row["original_id"], row["reference"]) == (TXN, TXN_NEXT)
    assert row["first_paid_at"] == before[0]["first_paid_at"]


def test_the_binding_token_is_one_per_account_never_its_id_and_never_the_browsers(shop) -> None:
    a, b = shop.a, shop.b
    assert a.token() == a.token("android") == a.token()          # stable, on either app
    assert a.token() != b.token()
    assert a.token() not in (a.owner, b.owner) and a.token().version == 4
    with psycopg.connect(shop.database) as conn:
        assert dict(conn.execute("SELECT owner_id, store_account_token FROM reader_plans"
                                 ).fetchall()) == {a.owner: a.token(), b.owner: b.token()}
    # The browser is told nothing of the stores: no token, no products.
    seen = a.plan("web")
    assert seen["store"] is None
    assert str(a.token()) not in a.web("GET", "/api/billing/plan").text
    assert str(a.token()) not in a.web("GET", "/api/auth/session").text
    # What an app is told, whichever app asks: what each store sells here (both stores'
    # products on either phone), and a token that is a UUID as the stores require.
    for where in ("ios", "android"):
        store = a.plan(where)["store"]
        assert store["products"] == PRODUCTS, where
        assert str(uuid.UUID(store["account_token"])) == store["account_token"], where


# ---- whose purchase it is ----------------------------------------------------------------------


@pytest.mark.parametrize("store", ["apple", "google"])
def test_a_purchase_is_its_payers_whoever_sends_it_and_never_the_senders(shop, store) -> None:
    """The break it catches: reader A pays, the claim fails, A signs out, reader B signs in on
    the same phone and the app sends A's purchase under B's session. B must get nothing, and A
    must be on the plan from that request alone (the app finishes the purchase on the 409, so
    A is never asked to claim it again), with Google's purchase acknowledged so it is not
    refunded after three days."""
    a, b = shop.a, shop.b
    fake = shop.stores[store]
    purchase = fake.put(bought(store, token=a.token(), unacknowledged=True))
    fake.down = True                                    # A's own claim never got through
    assert a.send(store, "monthly", purchase.reference).status_code == 502
    fake.down = False
    assert held(shop.database) == [] and fake.acknowledged == []

    refused = b.send(store, "monthly", purchase.reference)     # B's session delivers it
    assert (refused.status_code, refused.json()) == (
        409, {"detail": {"code": "purchase_other_account"}})
    assert refused.headers["cache-control"] == "private, no-store"
    (row,) = held(shop.database)
    assert (row["owner_id"], row["status"], row["reference"]) == (
        a.owner, "active", purchase.reference)
    assert row["first_paid_at"] is not None
    assert fake.acknowledged == [purchase.reference]
    # A is on the plan at once, everywhere; B is where they were, on every client.
    assert standing(shop.database, a.owner) == ("paying", None, store)
    assert (a.plan("web")["state"], a.plan("web")["paid_by"]) == ("paying", store)
    assert a.web("GET", "/api/reader/conversation").status_code == 200
    assert standing(shop.database, b.owner) == ("new", None, None)
    for where in ("web", "ios", "android"):
        assert (b.plan(where)["state"], b.plan(where)["sources"]) == ("new", []), where
    assert b.web("GET", "/api/reader/conversation").json() == gate_of(None)
    assert held(shop.database, b.owner) == []

    # Sent by its payer afterwards, it is answered as any purchase of theirs: one row.
    assert a.send(store, "monthly", purchase.reference).status_code == 200
    assert [row["owner_id"] for row in held(shop.database)] == [a.owner]
    # And once held, another account cannot take it whatever token it comes to carry: the
    # holder keeps it, and what the store says now is kept on the holder's row.
    fake.change(purchase.reference, account_token=b.token(), period_ends_at=soon(days=45))
    assert b.send(store, "monthly", purchase.reference).status_code == 409
    fake.change(purchase.reference, account_token=None)
    assert b.send(store, "monthly", purchase.reference).status_code == 409
    (row,) = held(shop.database)
    assert (row["owner_id"], row["period_ends_at"]) == (
        a.owner, fake.purchases[purchase.reference].period_ends_at)
    assert standing(shop.database, b.owner) == ("new", None, None)


def test_a_purchase_naming_a_reader_waiting_to_be_erased_is_still_theirs(shop) -> None:
    """A reader who asked to be erased is still an account until the purge: a purchase carrying
    their token is recorded on them, not given to whoever sends it."""
    a, b = shop.a, shop.b
    purchase = shop.apple.put(bought("apple", token=a.token()))
    with psycopg.connect(shop.database) as conn:
        conn.execute("UPDATE users SET status='deleting', erase_after=now() + interval"
                     " '30 days' WHERE id=%s", (a.owner,))
    assert b.send("apple", "monthly", purchase.reference).status_code == 409
    assert [row["owner_id"] for row in held(shop.database)] == [a.owner]
    assert standing(shop.database, b.owner) == ("new", None, None)


@pytest.mark.parametrize("token", [None, uuid.UUID("5d3a2c1e-0000-4000-8000-00000000abcd")])
def test_a_purchase_naming_no_living_account_is_the_first_senders_once(shop, token) -> None:
    """Bought outside the app, or redeemed (no token), or carrying a token no living account
    has: the signed-in account that sends it first holds it; a second account is refused."""
    a, b = shop.a, shop.b
    purchase = shop.apple.put(bought("apple", token=token))
    assert b.send("apple", "monthly", purchase.reference).status_code == 200
    assert standing(shop.database, b.owner) == ("paying", None, "apple")
    refused = a.send("apple", "monthly", purchase.reference)
    assert (refused.status_code, refused.json()) == (
        409, {"detail": {"code": "purchase_other_account"}})
    assert [row["owner_id"] for row in held(shop.database)] == [b.owner]
    assert standing(shop.database, a.owner) == ("new", None, None)


# ---- what is not a purchase Mothli honours -----------------------------------------------------


@pytest.mark.parametrize("why", ["other_product", "other_app", "family_shared", "malformed"])
def test_what_the_store_says_is_no_purchase_of_mothlis_is_invalid_and_nothing_is_stored(
        shop, why) -> None:
    """The one final refusal: the store itself does not vouch for the reference."""
    a = shop.a
    a.token()
    shop.apple.purchases[TXN] = PurchaseInvalid(why)               # as the client reads it
    refused = a.send("apple", "monthly", TXN)
    assert (refused.status_code, refused.json()) == (
        422, {"detail": {"code": "purchase_invalid"}})
    assert refused.headers["cache-control"] == "private, no-store"
    assert held(shop.database) == []
    assert standing(shop.database, a.owner) == ("new", None, None)


@pytest.mark.parametrize("store", ["apple", "google"])
def test_a_purchase_the_store_does_not_know_yet_is_kept_by_the_app(shop, store) -> None:
    """The break it catches: a purchase made a moment ago, which the store's servers do not
    answer for yet, told ``purchase_invalid``: the iPhone app finishes the transaction and the
    reader has paid for nothing; the Android app does not acknowledge and Google refunds."""
    a = shop.a
    on = "ios" if store == "apple" else "android"
    token = a.token(on)
    reference = TXN if store == "apple" else TOKEN
    unknown = a.send(store, "monthly", reference)                 # the store: no such purchase
    assert (unknown.status_code, unknown.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    assert isinstance(PurchaseUnknown("x"), StoreUnreachable)
    assert held(shop.database) == [] and shop.stores[store].acknowledged == []
    assert standing(shop.database, a.owner) == ("new", None, None)
    shop.stores[store].put(bought(store, token=token, unacknowledged=True))   # now it knows
    assert a.send(store, "monthly", reference).status_code == 200
    assert standing(shop.database, a.owner) == ("paying", None, store)


def test_a_purchase_google_still_waits_to_be_paid_for_is_kept_by_the_app(shop) -> None:
    """The break it catches: a pending purchase answered with a final 422, so the app drops it
    and the reader who then pays in cash at a shop gets nothing."""
    a = shop.a
    token = a.token("android")
    shop.google.purchases[TOKEN] = PurchasePending("stand-in: not paid yet")
    waiting = a.send("google", "monthly", TOKEN)
    assert (waiting.status_code, waiting.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    assert held(shop.database) == [] and shop.google.acknowledged == []
    assert standing(shop.database, a.owner) == ("new", None, None)
    shop.google.put(bought("google", token=token, unacknowledged=True))        # paid
    assert a.send("google", "monthly", TOKEN).status_code == 200
    assert standing(shop.database, a.owner) == ("paying", None, "google")
    assert shop.google.acknowledged == [TOKEN]


@pytest.mark.parametrize("store", ["apple", "google"])
@pytest.mark.parametrize("sent", ["null", "absent", "the other plan"])
def test_the_plan_bought_is_the_one_the_store_names_whatever_the_app_says(shop, store,
                                                                         sent) -> None:
    """The break it catches: a paid purchase refused, or recorded as the wrong plan, because
    the app named none (Play does not tell it the base plan of a purchase it finds) or the
    wrong one (Play hands back an owned purchase under whichever plan was just tapped)."""
    a = shop.a
    on = "ios" if store == "apple" else "android"
    purchase = shop.stores[store].put(bought(store, product="yearly", token=a.token(on),
                                             unacknowledged=True))
    body = {"store": store, "reference": purchase.reference}
    if sent != "absent":
        body["product"] = None if sent == "null" else "monthly"
    response = a.app("POST", PURCHASES, body, on=on)
    assert response.status_code == 200, response.text
    assert (response.json()["state"], response.json()["plan"]) == ("paying", "yearly")
    (row,) = held(shop.database)
    assert (row["owner_id"], row["product"]) == (a.owner, "yearly")
    assert shop.stores[store].acknowledged == [purchase.reference]


@pytest.mark.parametrize(("status", "ends"), [("ended", {"days": -1}), ("revoked", {"days": 20})])
def test_a_real_purchase_that_gives_nothing_now_is_answered_with_the_plan_as_it_is(
        shop, status, ends) -> None:
    """Expired or refunded, it is still a purchase of Mothli's: not "invalid". It is recorded
    as what it is, on its account, gives nothing, and is not acknowledged."""
    a = shop.a
    shop.google.put(bought("google", token=a.token("android"), status=status, ends=soon(**ends),
                           renews=False, unacknowledged=True))
    response = a.send("google", None, TOKEN)
    assert response.status_code == 200, response.text
    answered = response.json()
    assert set(answered) == PLAN_KEYS
    assert answered["state"] != "paying"
    assert (answered["paid_by"], answered["plan"], answered["sources"]) == (None, None, [])
    (row,) = held(shop.database)
    assert (row["owner_id"], row["status"], row["first_paid_at"]) == (a.owner, status, None)
    assert standing(shop.database, a.owner)[0] != "paying"
    assert a.web("GET", "/api/reader/conversation").json()["detail"]["code"] == "mothli_plan"
    assert shop.google.acknowledged == []


@pytest.mark.parametrize("body", [
    {}, {"store": "apple", "product": "monthly"},
    {"store": "amazon", "product": "monthly", "reference": TXN},
    {"store": "apple", "product": "weekly", "reference": TXN},
    {"store": "apple", "product": "monthly", "reference": ""},
    {"store": "apple", "product": "monthly", "reference": TXN, "owner_id": "x"},
    {"store": "apple", "product": "monthly", "reference": "9" * 2049},
])
def test_a_body_that_is_not_this_routes_asks_no_store_and_judges_no_purchase(shop,
                                                                            body) -> None:
    """Never ``purchase_invalid``: the app would finish, with its store, a purchase nobody
    looked at."""
    shop.apple.put(bought("apple", token=shop.a.token()))
    refused = shop.a.app("POST", PURCHASES, body)
    assert (refused.status_code, refused.json()) == (
        422, {"detail": {"code": "request_invalid"}})
    assert shop.apple.calls == [] and held(shop.database) == []


def test_a_body_over_four_kibibytes_is_refused_unread(shop) -> None:
    headers = {"Authorization": "Bearer mth_" + shop.a._tokens["ios"],
               "X-Mothli-Client": CLIENT["ios"], "Content-Type": "application/json"}
    large = shop.a.phone.post(PURCHASES, content=b'{"store": "apple", "pad": "'
                              + b"x" * store_purchases.MAX_BODY + b'"}', headers=headers)
    assert large.status_code == 413
    assert shop.apple.calls == [] and held(shop.database) == []


def test_the_real_clients_behind_the_route_refuse_what_is_not_mothlis(open_shop) -> None:
    """The same refusals with nothing stood in but the stores' own servers: Apple's signed
    payloads are verified against the chain, Google's resource is read as it is sent."""
    chain = AppleChain.make()
    apple_server, google_server = FakeAppleServer(chain), FakeGoogleServer()
    clients = {
        "apple": AppleStore(
            issuer=ISSUER, key_id=KEY_ID, key=ec.generate_private_key(ec.SECP256R1()),
            bundle_id=BUNDLE, products={"monthly": APPLE_MONTHLY, "yearly": APPLE_YEARLY},
            transport=httpx.MockTransport(apple_server), verifier=JwsVerifier(chain.root)),
        "google": GooglePlay(
            email="reader-check@invented.example",
            key=rsa.generate_private_key(public_exponent=65537, key_size=2048),
            package=PACKAGE, subscription=SUBSCRIPTION,
            base_plans={"monthly": BASE_MONTHLY, "yearly": BASE_YEARLY},
            transport=httpx.MockTransport(google_server))}
    shop = open_shop(clients=clients)
    a = shop.a
    token = a.token()
    ids = iter(range(2000000000007001, 2000000000007099))

    def apple(**change) -> str:
        reference = str(next(ids))
        apple_server.add(AppleSubscription(reference, token=token, **change))
        return reference

    invalid = {"detail": {"code": "purchase_invalid"}}
    for reference in (apple(bundle="example.other.app"), apple(product="example.other.plan"),
                      apple(ownership="FAMILY_SHARED"), "not-a-number"):
        refused = a.send("apple", "monthly", reference)
        assert (refused.status_code, refused.json()) == (422, invalid), reference
    # An id or a token the store does not know is no verdict: the app keeps the purchase.
    later = {"detail": {"code": "store_unreachable"}}
    for store, reference in (("apple", "2000000000007999"), ("google", TOKEN + "unknown")):
        unknown = a.send(store, "monthly", reference)
        assert (unknown.status_code, unknown.json()) == (502, later), store
    for index, change in enumerate(({"product": "another_plan"}, {"base": "another-base"})):
        reference = f"{TOKEN}{index}"
        google_server.add(GoogleSubscription(reference, account=str(token), **change))
        refused = a.send("google", "monthly", reference)
        assert (refused.status_code, refused.json()) == (422, invalid), change
    assert a.send("google", None, "not a token").status_code == 422
    # Google still waits for the payment: nothing final, the app keeps the purchase.
    google_server.add(GoogleSubscription(TOKEN + "p", account=str(token),
                                         state="SUBSCRIPTION_STATE_PENDING"))
    waiting = a.send("google", None, TOKEN + "p")
    assert (waiting.status_code, waiting.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    assert held(shop.database) == [] and google_server.acknowledged == []
    # A real purchase of Mothli's that gives nothing now (refunded, expired) is not "invalid":
    # recorded as what it is, the plan answered as it stands, nothing acknowledged.
    for reference, store in ((apple(revoked=datetime.now(UTC)), "apple"),
                             (apple(status=2, expires=soon(days=-2)), "apple"),
                             (TOKEN + "x", "google")):
        if store == "google":
            google_server.add(GoogleSubscription(reference, account=str(token),
                                                 state="SUBSCRIPTION_STATE_EXPIRED",
                                                 expires=soon(days=-2)))
        over = a.send(store, "monthly", reference)
        assert over.status_code == 200 and over.json()["state"] != "paying", reference
    assert sorted((row["provider"], row["status"]) for row in held(shop.database)) == [
        ("apple", "ended"), ("apple", "revoked"), ("google", "ended")]
    assert standing(shop.database, a.owner)[0] != "paying"
    assert google_server.acknowledged == []
    with psycopg.connect(shop.database) as conn:
        conn.execute("DELETE FROM plan_subscriptions")
    # A payload signed by anyone but Apple decides nothing: not "invalid", the app keeps it.
    other = AppleChain.make()
    reference = apple()
    apple_server.chain = other
    forged = a.send("apple", "monthly", reference)
    assert (forged.status_code, forged.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    apple_server.chain = chain
    # And what is Mothli's is taken: a sandbox purchase from Apple, a tester's from Google.
    apple_server.add(AppleSubscription("3000000000007001", environment="sandbox", token=token,
                                       product=APPLE_YEARLY))
    assert a.send("apple", "yearly", "3000000000007001").status_code == 200
    google_server.add(GoogleSubscription(TOKEN, account=str(token), test=True))
    assert a.send("google", "monthly", TOKEN).status_code == 200
    assert [(row["provider"], row["environment"], row["product"], row["status"])
            for row in held(shop.database)] == [("apple", "sandbox", "yearly", "active"),
                                                ("google", "sandbox", "monthly", "active")]
    assert google_server.acknowledged == [TOKEN]       # so Google never refunds it unasked


@pytest.mark.parametrize("store", ["apple", "google"])
def test_a_store_that_cannot_be_reached_is_502_and_the_purchase_is_taken_later(shop,
                                                                              store) -> None:
    a = shop.a
    purchase = shop.stores[store].put(bought(store, token=a.token("android")))
    shop.stores[store].down = True
    refused = a.send(store, "monthly", purchase.reference)
    assert (refused.status_code, refused.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    assert held(shop.database) == []
    assert standing(shop.database, a.owner) == ("new", None, None)
    shop.stores[store].down = False
    assert a.send(store, "monthly", purchase.reference).status_code == 200      # the retry
    assert standing(shop.database, a.owner) == ("paying", None, store)


def test_money_taken_is_never_refused_for_the_answer_about_ai(shop) -> None:
    """Before buying, the app is told to ask first (``why_not``); a purchase that was made
    anyway is recorded, and the consent gate goes on asking where it always did."""
    a = shop.a
    assert (a.plan()["store"]["can_buy"], a.plan()["store"]["why_not"]) == (False, "ai_consent")
    purchase = shop.apple.put(bought("apple", token=a.token()))
    assert a.send("apple", "monthly", purchase.reference).status_code == 200
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    assert a.app("GET", "/api/reader/conversation").json()["detail"]["code"] == \
        "ai_consent_required"
    a.says_yes_to_ai()
    assert a.app("GET", "/api/reader/conversation").status_code == 200


def test_whether_an_app_may_sell_the_plan_and_why_not(shop) -> None:
    a, b = shop.a, shop.b
    a.says_yes_to_ai()
    b.says_yes_to_ai()
    assert a.plan()["store"] == {"products": PRODUCTS, "account_token": str(a.token()),
                                 "can_buy": True, "why_not": None}
    # A gift does not stop a purchase (as on the web); a Paddle plan or a store plan does.
    pay(shop.database, a.owner, "gift")
    assert (a.plan()["paid_by"], a.plan()["store"]["can_buy"]) == ("gift", True)
    pay(shop.database, b.owner, "paddle")
    assert (b.plan()["store"]["can_buy"], b.plan()["store"]["why_not"]) == (False, "paying")
    buy(shop, a)
    assert (a.plan("android")["store"]["can_buy"], a.plan("android")["store"]["why_not"]) == (
        False, "paying")


# ---- the browser ---------------------------------------------------------------------------------


def test_the_browser_can_never_record_a_purchase(shop) -> None:
    a = shop.a
    shop.apple.put(bought("apple", token=a.token()))
    refused = a.web("POST", PURCHASES, {"store": "apple", "product": "monthly",
                                        "reference": TXN})
    assert (refused.status_code, refused.json()) == (403, {"detail": {"code": "app_only"}})
    assert a.browser.post(PURCHASES, json={"store": "apple", "product": "monthly",
                                           "reference": TXN}).status_code == 403
    assert TestClient(shop.app, base_url="https://reader.example").post(
        PURCHASES, json={}).status_code == 401
    assert shop.apple.calls == [] and held(shop.database) == []


def test_the_web_sells_no_second_plan_to_a_reader_paying_in_a_store(open_shop) -> None:
    shop = open_shop(**PADDLE, **OPERATOR, paddle_api_key=KEY, paddle_checkout_url=CHECKOUT_URL,
                     paddle_client_token="test_" + "standin" * 4)
    a, b = shop.a, shop.b
    before = a.plan("web")
    assert before["manage"] is True and before["checkout"]["prices"]["monthly"]
    buy(shop, a)
    seen = a.plan("web")
    assert (seen["state"], seen["paid_by"], seen["checkout"], seen["store"]) == (
        "paying", "apple", None, None)
    assert seen["manage"] is True and seen["subscribed"] is False       # nothing of Paddle's
    refused = a.web("POST", "/api/billing/checkout", {"plan": "yearly"})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "already_subscribed"
    with psycopg.connect(shop.database) as conn:
        assert conn.execute("SELECT count(*) FROM paddle_checkouts").fetchone()[0] == 0
    # Another reader's sheet still opens a checkout; and once the store plan has ended, so
    # does this reader's.
    assert b.plan("web")["checkout"] is not None
    shop.apple.change(TXN, status="ended", period_ends_at=soon(days=-1), auto_renews=False)
    assert run_check(shop) == (1, 1, 0)
    assert a.plan("web")["checkout"] is not None


# ---- the shapes the clients are built against --------------------------------------------------


def test_the_plan_as_each_kind_of_reader_sees_it_on_each_client(shop) -> None:
    a, b = shop.a, shop.b
    a.says_yes_to_ai()
    free = {"state": "new", "why": None, "plan": None, "next_date": None, "subscribed": False,
            "cancel_scheduled": False, "payment_retrying": False, "paid_by": None,
            "sources": [], "manage": False, "checkout": None}
    # A reader who never paid, on a phone and on the web.
    assert a.plan() == {**free, "store": {"products": PRODUCTS,
                                          "account_token": str(a.token()), "can_buy": True,
                                          "why_not": None}}
    assert a.plan("web") == {**free, "store": None}
    # A Paddle payer on a phone: paying, nothing to manage or buy there.
    pay(shop.database, b.owner, "paddle")
    paddle = b.plan()
    assert (paddle["state"], paddle["paid_by"], paddle["subscribed"], paddle["manage"],
            paddle["checkout"]) == ("paying", "paddle", True, False, None)
    (source,) = paddle["sources"]
    assert (source["provider"], source["manage_at"], source["renews"], source["retrying"]) == (
        "paddle", "web", True, False)
    assert paddle["store"]["why_not"] == "paying"
    # An Apple payer on a phone, and the same reader on the web.
    purchase = buy(shop, a, product="yearly")
    apple = {"provider": "apple", "plan": "yearly", "renews": True,
             "next_date": iso(purchase.period_ends_at), "retrying": False,
             "manage_at": "app_store"}
    paying = {**free, "state": "paying", "plan": "yearly", "paid_by": "apple",
              "next_date": iso(purchase.period_ends_at), "sources": [apple]}
    assert a.plan() == {**paying, "store": {"products": PRODUCTS,
                                            "account_token": str(a.token()), "can_buy": False,
                                            "why_not": "paying"}}
    assert a.plan("web") == {**paying, "store": None}
    # A gift wins the label, and the store plan stays listed under it; a Paddle plan wins too.
    pay(shop.database, a.owner, "gift")
    gifted = a.plan()
    assert (gifted["paid_by"], gifted["plan"], gifted["next_date"]) == ("gift", "gift", None)
    assert gifted["sources"] == [
        {"provider": "gift", "plan": "gift", "renews": False, "next_date": None,
         "retrying": False, "manage_at": None}, apple]
    with psycopg.connect(shop.database) as conn:                 # the gift is over
        assert conn.execute("SELECT set_gift(%s, '2020-01-31'::date)", (a.owner,)).fetchone()[0]
    assert a.plan()["paid_by"] == "apple"
    buy(shop, b, "google")
    both = b.plan()
    assert both["paid_by"] == "paddle"
    assert [item["provider"] for item in both["sources"]] == ["paddle", "google"]
    assert standing(shop.database, b.owner) == ("paying", None, "paddle")


def test_with_one_store_on_the_other_apps_sheet_has_no_store_and_its_purchases_wait(
        open_shop) -> None:
    """A purchase from a store not switched on here cannot be checked: nothing is decided
    about it (never the final "invalid": money may have been taken), and the app keeps it."""
    shop = open_shop(stores=("apple",))
    a = shop.a
    assert a.plan()["store"]["products"] == {"apple": PRODUCTS["apple"], "google": None}
    assert a.plan("android")["store"] is None
    kept = a.send("google", "monthly", TOKEN)
    assert (kept.status_code, kept.json()) == (502, {"detail": {"code": "store_unreachable"}})
    assert held(shop.database) == []


def test_with_no_store_switched_on_nothing_of_this_exists(open_shop) -> None:
    """Everything is off until configured: no route, no token made, no store ever asked."""
    shop = open_shop(stores=())
    a = shop.a
    assert a.send("apple", "monthly", TXN).status_code == 404
    assert a.app("GET", "/api/billing/ending").status_code == 404        # as before: no Paddle
    for where in ("ios", "android", "web"):
        seen = a.plan(where)
        assert (seen["state"], seen["paid_by"], seen["sources"], seen["store"]) == (
            "new", None, [], None)
    with psycopg.connect(shop.database) as conn:
        assert conn.execute("SELECT count(*) FROM reader_plans").fetchone()[0] == 0
    assert not hasattr(shop.app.state, "store_clients")


# ---- kept true by asking again ------------------------------------------------------------------


@pytest.mark.parametrize("store", ["apple", "google"])
def test_an_expiry_ends_the_plan_and_a_renewal_after_the_lapse_brings_it_back(shop,
                                                                             store) -> None:
    a = shop.a
    purchase = buy(shop, a, store)
    fake = shop.stores[store]
    assert run_check(shop) == (1, 0, 0)                      # nothing new: nothing changed
    fake.change(purchase.reference, status="ended", period_ends_at=soon(hours=-3),
                auto_renews=False)
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    assert a.web("GET", "/api/reader/conversation").json() == gate_of("plan")
    ended = a.plan("web")
    assert (ended["state"], ended["why"], ended["plan"], ended["sources"]) == (
        "ended", "plan", None, [])
    assert held(shop.database)[0]["status"] == "ended"
    # The reader renews in the store without opening the app: the next check brings it back.
    renewed = fake.change(purchase.reference, status="active", period_ends_at=soon(days=30),
                          auto_renews=True)
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("paying", None, store)
    assert a.plan("web")["next_date"] == iso(renewed.period_ends_at)
    assert a.web("GET", "/api/reader/conversation").status_code == 200


def test_the_plan_sheet_asks_the_store_again_so_a_renewal_shows_at_once(shop) -> None:
    a = shop.a
    purchase = buy(shop, a)
    calls = lambda: [call for call in shop.apple.calls if call[0] == "ask_again"]  # noqa: E731
    # Just asked about, and its period ahead: the sheet asks nothing.
    a.plan()
    assert calls() == []
    # The period passes (three hours ago, past the tolerance) with nothing heard: ended.
    change_row(shop.database, "period_ends_at = now() - interval '3 hours',"
               " checked_at = now() - interval '5 minutes'")
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    # The store renewed it meanwhile: opening the sheet, on any client, shows it.
    renewed = shop.apple.change(purchase.reference, period_ends_at=soon(days=30))
    seen = a.plan("web")
    assert (seen["state"], seen["paid_by"], seen["next_date"]) == (
        "paying", "apple", iso(renewed.period_ends_at))
    assert len(calls()) == 1
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    # Asked a moment ago: not again within the minute, whatever the row says.
    change_row(shop.database, "period_ends_at = now() - interval '3 hours'")
    a.plan()
    assert len(calls()) == 1
    # An ended one is asked about too (a renewal after a lapse), and a live one not asked
    # about for half a day; one whose access ended long ago is left alone.
    change_row(shop.database, "status = 'ended', checked_at = now() - interval '2 minutes'")
    assert a.plan()["state"] == "paying" and len(calls()) == 2
    change_row(shop.database, "checked_at = now() - interval '13 hours'")
    a.plan()
    assert len(calls()) == 3
    change_row(shop.database, "status = 'ended', period_ends_at = now() - interval '40 days',"
               " checked_at = now() - interval '2 days'")
    assert a.plan()["state"] == "ended" and len(calls()) == 3


def test_the_sheets_asking_is_bounded_and_never_fails_the_plan(shop) -> None:
    a = shop.a
    token = a.token()
    for index in range(4):
        reference = f"20000000000055{index:02d}"
        shop.apple.put(bought("apple", reference=reference, token=token))
        assert a.send("apple", "monthly", reference).status_code == 200
    change_row(shop.database, "checked_at = now() - interval '13 hours'")
    shop.apple.calls.clear()
    a.plan()
    assert len(shop.apple.calls) == store_purchases.INLINE_CALLS == 2
    assert all(call[0] == "ask_again" for call in shop.apple.calls)
    # The store is down: the sheet answers from what is stored, after one try.
    change_row(shop.database, "checked_at = now() - interval '13 hours'")
    shop.apple.calls.clear()
    shop.apple.down = True
    assert a.plan()["state"] == "paying"
    assert len(shop.apple.calls) == 1
    # The time allowed is spent after the first: no second store is kept waiting.
    shop.apple.down = False
    shop.apple.calls.clear()
    ticks = iter([0.0, 0.1, 9.0, 9.0, 9.0])
    store_purchases.refresh_stale(shop.billing, shop.stores, a.owner, clock=lambda: next(ticks))
    assert len(shop.apple.calls) == 1


def test_a_grace_period_keeps_the_plan_and_a_payment_retried_after_it_does_not(shop) -> None:
    """The break it catches: a reader kept on the plan for weeks after their paid time and the
    store's grace ran out, because the store goes on retrying the card (Apple's billing retry,
    Google's account hold): both stores say that state gives no access. In the grace the reader
    stays paying; after it they are not, the web may sell them a plan again, and the clients
    are still told a payment did not go through (a source with ``retrying``)."""
    a = shop.a
    a.says_yes_to_ai()
    purchase = buy(shop, a)
    grace = shop.apple.change(purchase.reference, status="grace", period_ends_at=soon(days=6))
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    seen = a.plan()
    assert seen["sources"] == [{"provider": "apple", "plan": "monthly", "renews": True,
                                "next_date": iso(grace.period_ends_at), "retrying": True,
                                "manage_at": "app_store"}]
    assert seen["payment_retrying"] is False                    # that one is Paddle's alone
    assert (seen["store"]["can_buy"], seen["store"]["why_not"]) == (False, "paying")
    # The grace is over and the store still retries: the period ended two days ago.
    shop.apple.change(purchase.reference, status="retrying", period_ends_at=soon(days=-2))
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    listed = [{"provider": "apple", "plan": "monthly", "renews": True, "next_date": None,
               "retrying": True, "manage_at": "app_store"}]
    for where in ("web", "ios"):
        seen = a.plan(where)
        assert (seen["state"], seen["why"], seen["plan"], seen["next_date"],
                seen["paid_by"]) == ("ended", "plan", None, None, None), where
        assert seen["sources"] == listed, where
    assert a.web("GET", "/api/reader/conversation").json()["detail"]["code"] == "mothli_plan"
    assert (a.plan()["store"]["can_buy"], a.plan()["store"]["why_not"]) == (True, None)
    assert store_purchases.store_live(shop.billing, a.owner) is False     # the web may sell
    assert a.app("GET", "/api/billing/ending").json()["sources"] == listed
    # The payment goes through: the plan is as it was. Or the store gives up: it ends.
    shop.apple.change(purchase.reference, status="active", period_ends_at=soon(days=28))
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    assert a.plan()["sources"][0]["retrying"] is False
    shop.apple.change(purchase.reference, status="ended", period_ends_at=soon(days=-62),
                      auto_renews=False)
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    assert a.plan()["sources"] == []


def test_the_clock_alone_ends_what_no_check_reached(shop) -> None:
    """Two hours past the period's end for a live plan (the hourly check brings a renewal
    within that): then it is over, checked or not. A payment being retried after the period
    gives nothing however lately the period ended."""
    a = shop.a
    buy(shop, a)
    for text, expected in (("period_ends_at = now() - interval '1 hour'", "paying"),
                           ("period_ends_at = now() - interval '121 minutes'", "ended"),
                           ("status = 'grace', period_ends_at = now() + interval '1 day'",
                            "paying"),
                           ("status = 'grace', period_ends_at = now() - interval '3 hours'",
                            "ended"),
                           ("status = 'retrying', period_ends_at = now() - interval '1 hour'",
                            "ended"),
                           ("status = 'retrying', period_ends_at = now() + interval '9 days'",
                            "ended"),
                           ("status = 'revoked', period_ends_at = now() + interval '9 days'",
                            "ended"),
                           ("status = 'ended', period_ends_at = now() + interval '9 days'",
                            "ended")):
        change_row(shop.database, text + ", checked_at = now()")
        assert standing(shop.database, a.owner)[0] == expected, text
        seen = a.plan("web")
        assert (seen["state"], seen["paid_by"]) == (
            expected, "apple" if expected == "paying" else None), text
        assert [item["retrying"] for item in seen["sources"]] == (
            [False] if expected == "paying" and "grace" not in text
            else [True] if expected == "paying" or "retrying" in text else []), text
        assert store_purchases.store_live(shop.billing, a.owner) is (expected == "paying")


@pytest.mark.parametrize("store", ["apple", "google"])
def test_a_refund_ends_the_plan_at_the_next_check(shop, store) -> None:
    """Apple answers revoked; Google answers expired once it has taken the purchase back. The
    plan the refund paid for ends at the check, though its period had weeks to run."""
    a = shop.a
    purchase = buy(shop, a, store)
    if store == "apple":
        shop.apple.change(purchase.reference, status="revoked", auto_renews=False)
    else:
        shop.google.change(purchase.reference, status="ended", auto_renews=False,
                           period_ends_at=soon(hours=-3))
    assert standing(shop.database, a.owner) == ("paying", None, store)      # until asked
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    assert a.web("GET", "/api/reader/conversation").json() == gate_of("plan")
    (row,) = held(shop.database)
    assert (row["status"], row["auto_renews"]) == (
        "revoked" if store == "apple" else "ended", False)
    assert a.plan()["sources"] == [] and a.plan()["store"]["why_not"] != "paying"


def test_a_subscription_the_store_no_longer_finds_ends(shop) -> None:
    a = shop.a
    purchase = buy(shop, a)
    shop.apple.purchases[purchase.reference] = PurchaseInvalid("not_found")
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    assert run_check(shop) == (1, 0, 0)                          # still asked; nothing new
    assert held(shop.database)[0]["status"] == "ended"


def test_a_sandbox_purchase_is_honoured_with_its_own_expiry(shop) -> None:
    """TestFlight, App Review and the stores' testers buy in the sandbox, against this server:
    the purchase is the plan until its own short period ends, and is marked as a test."""
    a = shop.a
    purchase = buy(shop, a, environment="sandbox", ends=soon(minutes=5))
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    (row,) = held(shop.database)
    assert (row["environment"], row["period_ends_at"]) == ("sandbox", purchase.period_ends_at)
    assert a.plan()["next_date"] == iso(purchase.period_ends_at)
    shop.apple.change(purchase.reference, status="ended", period_ends_at=soon(hours=-3),
                      auto_renews=False)
    assert run_check(shop) == (1, 1, 0)
    assert standing(shop.database, a.owner) == ("ended", "plan", None)
    assert held(shop.database)[0]["environment"] == "sandbox"


# ---- the regular check --------------------------------------------------------------------------


def test_the_check_asks_about_live_and_lately_ended_plans_and_acknowledges_googles(shop) -> None:
    a, b = shop.a, shop.b
    buy(shop, a)
    google = buy(shop, b, "google", unacknowledged=True)
    assert shop.google.acknowledged == [TOKEN]                   # at the claim
    shop.google.acknowledged.clear()
    shop.apple.calls.clear()
    shop.google.calls.clear()
    assert run_check(shop) == (2, 0, 0)
    assert shop.apple.calls == [("ask_again", TXN)]
    assert shop.google.calls == [("ask_again", TOKEN)]
    assert shop.google.acknowledged == [TOKEN]                   # still unacknowledged: again
    shop.google.change(google.reference, unacknowledged=False)
    shop.google.acknowledged.clear()
    assert run_check(shop) == (2, 0, 0) and shop.google.acknowledged == []
    # Ended within the last 35 days: still asked. Longer ago: left alone. Of an erased
    # account: never.
    shop.apple.change(TXN, status="ended", period_ends_at=soon(days=-34), auto_renews=False)
    assert run_check(shop) == (2, 1, 0)
    assert run_check(shop) == (2, 0, 0)
    change_row(shop.database, "period_ends_at = now() - interval '36 days'"
               " WHERE provider = 'apple'")
    assert run_check(shop) == (1, 0, 0)
    with psycopg.connect(shop.database) as conn:
        conn.execute("UPDATE users SET status = 'deleted', deleted_at = now(),"
                     " erase_after = now() WHERE id = %s", (b.owner,))
    assert run_check(shop) == (0, 0, 0)


def test_the_check_takes_a_page_the_due_first_and_then_the_longest_unasked(shop) -> None:
    a = shop.a
    token = a.token()
    references = [f"20000000000066{index:02d}" for index in range(5)]
    for index, reference in enumerate(references):
        shop.apple.put(bought("apple", reference=reference, token=token))
        assert a.send("apple", "monthly", reference).status_code == 200
        change_row(shop.database, "checked_at = now() - make_interval(mins => %s)"
                   " WHERE original_id = %s", 50 - index * 10, reference)
    # The last one's period is nearly over: it is due, so it comes first.
    due = shop.apple.change(references[4], period_ends_at=soon(minutes=30))
    change_row(shop.database, "period_ends_at = %s WHERE original_id = %s",
               due.period_ends_at, references[4])
    shop.apple.calls.clear()
    assert run_check(shop, size=3) == (3, 0, 0)
    assert [reference for _kind, reference in shop.apple.calls] == [
        references[4], references[0], references[1]]
    shop.apple.calls.clear()
    assert run_check(shop, size=2) == (2, 0, 0)
    assert [reference for _kind, reference in shop.apple.calls] == [
        references[4], references[2]]


def test_a_store_that_is_down_fails_the_run_and_changes_nothing_a_reader_sees(shop) -> None:
    a, b = shop.a, shop.b
    token = a.token()
    for index in range(5):
        reference = f"20000000000077{index:02d}"
        shop.apple.put(bought("apple", reference=reference, token=token))
        assert a.send("apple", "monthly", reference).status_code == 200
    buy(shop, b, "google")
    before = [{k: v for k, v in row.items() if k != "checked_at"}
              for row in held(shop.database)]
    shop.apple.down = True
    shop.apple.calls.clear()
    # Apple is asked three times and then left alone for this run; Google is still asked.
    assert run_check(shop) == (1, 0, 3)
    assert len(shop.apple.calls) == store_check.GIVE_UP_AFTER == 3
    assert [{k: v for k, v in row.items() if k != "checked_at"}
            for row in held(shop.database)] == before
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    # One subscription the store cannot answer for never keeps the others waiting: the rest
    # are asked in the same run, and it does not stay at the front of the queue for the next.
    shop.apple.down = False
    poison = "2000000000007700"
    shop.apple.purchases[poison] = StoreUnreachable("stand-in: this one only")
    shop.apple.calls.clear()
    assert run_check(shop) == (5, 0, 1)
    assert len(shop.apple.calls) == 5
    change_row(shop.database, "checked_at = now() - interval '1 day' WHERE original_id = %s",
               poison)
    shop.apple.calls.clear()
    shop.google.calls.clear()
    assert run_check(shop, size=2) == (1, 0, 1)
    assert shop.apple.calls[0] == ("ask_again", poison)
    shop.apple.calls.clear()
    assert run_check(shop, size=2) == (2, 0, 0)
    assert ("ask_again", poison) not in shop.apple.calls


def test_the_command_prints_one_count_line_and_nothing_of_any_reader(shop, monkeypatch,
                                                                     capsys, caplog) -> None:
    a = shop.a
    purchase = buy(shop, a, "google")
    caplog.set_level(logging.DEBUG)
    settings = shop.app.state.settings
    monkeypatch.setattr("app.config.Settings", lambda: settings)
    monkeypatch.setattr(store_purchases, "load_store_clients", lambda _settings: shop.stores)
    assert store_check.main(["--size", "10", "--pause", "0.1"]) == 0
    assert capsys.readouterr().out == "checked 1, changed 0, failed 0\n"
    shop.google.down = True
    assert store_check.main(["--pause", "0.1"]) == 1
    printed = capsys.readouterr()
    assert printed.out == "checked 0, changed 0, failed 1\n" and printed.err == ""
    for secret in (purchase.reference, purchase.original_id, str(a.owner), str(a.token())):
        assert secret not in caplog.text and secret not in printed.out
    # With no store switched on it says so and asks nothing.
    monkeypatch.setattr("app.config.Settings", lambda: SimpleNamespace(stores_on=lambda: ()))
    assert store_check.main([]) == 0
    assert capsys.readouterr().out == "checked 0, changed 0, failed 0 (no store is switched on)\n"


def test_nothing_logged_holds_a_reference_a_token_or_an_account(shop, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    a, b = shop.a, shop.b
    purchase = buy(shop, a, "google", unacknowledged=True)
    apple = buy(shop, a)
    assert b.send("google", "monthly", purchase.reference).status_code == 409
    assert b.send("google", "yearly", TOKEN + "unknown").status_code == 502
    shop.google.purchases[TOKEN + "other"] = PurchaseInvalid("other_product")
    assert b.send("google", "yearly", TOKEN + "other").status_code == 422
    assert b.app("POST", PURCHASES, {"store": "google", "token": purchase.reference}
                 ).status_code == 422
    shop.google.down = shop.apple.down = True
    assert b.send("google", "monthly", TOKEN + "x").status_code == 502
    change_row(shop.database, "checked_at = now() - interval '13 hours'")
    a.plan()
    run_check(shop)
    shop.google.down = shop.apple.down = False
    shop.google.purchases[purchase.reference] = PurchaseInvalid("not_found")
    run_check(shop)
    assert a.app("GET", "/api/billing/ending").status_code == 200
    for secret in (purchase.reference, purchase.original_id, apple.reference,
                   str(a.owner), str(b.owner), str(a.token())):
        assert secret not in caplog.text, secret


# ---- deleting the account ------------------------------------------------------------------------


def test_deleting_an_account_with_a_store_plan(shop, purge_dsn) -> None:
    """Mothli cannot end a store's subscription. The waiting screen is told which store
    renews and when; a purchase already paid for is still recorded; the purge never waits for
    the store; and once the account is erased its purchase is nobody's here."""
    a, b = shop.a, shop.b
    a.says_yes_to_ai()
    purchase = buy(shop, a)
    source = {"provider": "apple", "plan": "monthly", "renews": True,
              "next_date": iso(purchase.period_ends_at), "retrying": False,
              "manage_at": "app_store"}
    ending = a.app("GET", "/api/billing/ending")
    assert ending.status_code == 200
    assert ending.json() == {"wont_renew": False, "ends": None, "sources": [source]}
    EndingOut.model_validate(ending.json())
    assert b.web("GET", "/api/billing/ending").json() == {
        "wont_renew": False, "ends": None, "sources": []}

    # The reader asks to delete: waiting to be erased, refused everywhere but a few routes.
    with psycopg.connect(shop.database) as conn:
        erase_after = conn.execute(
            "UPDATE users SET status = 'deleting', erase_after = now() + interval '30 days'"
            " WHERE id = %s RETURNING erase_after", (a.owner,)).fetchone()[0]
    shop.sessions.waiting_to_be_erased(a.owner, erase_after)
    assert a.app("GET", "/api/billing/plan").json()["detail"]["code"] == \
        "account_pending_deletion"
    for seen in (a.app("GET", "/api/billing/ending"), a.web("GET", "/api/billing/ending")):
        assert seen.status_code == 200 and seen.json()["sources"] == [source]
    # A renewal the app sends meanwhile is recorded all the same, and the answer tells the
    # app it sells nothing to this account now.
    shop.apple.put(bought("apple", reference=TXN_NEXT, original=TXN, token=None,
                          ends=soon(days=60)))
    recorded = a.send("apple", "monthly", TXN_NEXT)
    assert recorded.status_code == 200
    assert (recorded.json()["store"]["can_buy"], recorded.json()["store"]["why_not"]) == (
        False, "deleting")
    # While it waits, the purchase is still this account's: another account cannot take it.
    assert b.send("apple", "monthly", TXN).status_code == 409

    # The 30 days pass. The store plan still renews; the purge erases the account anyway.
    deleting.due_now(shop.database, a.owner)
    assert standing(shop.database, a.owner) == ("paying", None, "apple")
    result = purge_due_accounts(PostgresAccountPurge(purge_dsn), shop.app.state.object_storage)
    assert (result.erased, result.unfinished, result.held) == (1, 0, 0)
    assert held(shop.database) == []
    with psycopg.connect(shop.database) as conn:
        assert conn.execute("SELECT count(*) FROM reader_plans WHERE owner_id = %s",
                            (a.owner,)).fetchone()[0] == 0
    assert run_check(shop) == (0, 0, 0)                          # nothing left to ask about
    # The same person signs up again: their app sends the purchase, which names an account
    # that no longer lives, and the new account holds it.
    assert b.send("apple", "monthly", TXN_NEXT).status_code == 200
    assert [row["owner_id"] for row in held(shop.database)] == [b.owner]


def test_a_purchase_held_by_an_account_being_erased_is_not_taken_until_its_rows_are_gone(
        shop) -> None:
    """While the purge is at work the row is still the erased account's: nobody takes it, and
    nothing final is said (the app would finish the purchase and never send it again); once the
    rows are gone, the account that sends it holds it."""
    a, b = shop.a, shop.b
    buy(shop, a)
    with psycopg.connect(shop.database) as conn:
        conn.execute("UPDATE users SET status = 'deleted', deleted_at = now(),"
                     " erase_after = now() WHERE id = %s", (a.owner,))
    waiting = b.send("apple", "monthly", TXN)
    assert (waiting.status_code, waiting.json()) == (
        502, {"detail": {"code": "store_unreachable"}})
    assert [row["owner_id"] for row in held(shop.database)] == [a.owner]
    assert standing(shop.database, b.owner) == ("new", None, None)
    with psycopg.connect(shop.database) as conn:                 # the purge reaches the rows
        conn.execute("DELETE FROM plan_subscriptions WHERE owner_id = %s", (a.owner,))
        conn.execute("DELETE FROM reader_plans WHERE owner_id = %s", (a.owner,))
    assert b.send("apple", "monthly", TXN).status_code == 200
    assert [row["owner_id"] for row in held(shop.database)] == [b.owner]


def test_the_readers_copy_holds_their_store_plan_and_never_what_asks_the_store(shop) -> None:
    a, b = shop.a, shop.b
    google = buy(shop, a, "google", product="yearly", environment="sandbox")
    apple = buy(shop, b)
    token = a.token()
    copy = a.web("GET", "/api/account/export")
    assert copy.status_code == 200, copy.text
    archive = zipfile.ZipFile(io.BytesIO(copy.content))
    (stored,) = held(shop.database, a.owner)
    (listed,) = json.loads(archive.read("your plan.json"))["bought_in_an_app"]
    assert {key: listed[key] for key in ("store", "kind", "status_at_the_store",
                                         "a_test_purchase", "renews")} == {
        "store": "Google Play", "kind": "yearly", "status_at_the_store": "active",
        "a_test_purchase": True, "renews": True}
    assert set(listed) == {"store", "kind", "status_at_the_store", "a_test_purchase", "renews",
                           "this_period_ends", "first_paid", "recorded", "sold_by"}
    assert listed["this_period_ends"] and listed["first_paid"] and listed["recorded"]
    everything = b"\n".join(archive.read(name) for name in archive.namelist()).decode(
        "utf-8", "replace")
    for secret in (google.reference, google.original_id, stored["reference"], str(token),
                   apple.reference, str(b.owner)):
        assert secret not in everything, secret
    assert "bought in the iPhone or Android app" in everything          # the copy's own guide


# ---- the roles -----------------------------------------------------------------------------------


@pytest.fixture()
def role_dsn(database: str, admin_dsn: str):
    """Login roles holding exactly what ``scripts/hosted_roles.py`` grants each:
    ``role_dsn(key)``."""
    roles = load_roles()
    made: list[sql.Identifier] = []

    def make(key: str) -> str:
        role = next(item for item in roles.RUNTIME_ROLES if item.key == key)
        prefix = f"store{uuid.uuid4().hex[:12]}"
        name = sql.Identifier(roles.role_name(prefix, role))
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOINHERIT {}").format(
                name, sql.SQL("BYPASSRLS" if role.bypass_rls else "NOBYPASSRLS")))
        made.append(name)
        with psycopg.connect(database, autocommit=True) as conn:
            for statement in roles.grant_statements(prefix, role):
                conn.execute(statement)
        return conninfo.make_conninfo(database, user=roles.role_name(prefix, role))

    try:
        yield make
    finally:
        for name in made:
            with psycopg.connect(database, autocommit=True) as conn:
                conn.execute(sql.SQL("DROP OWNED BY {}").format(name))
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP ROLE {}").format(name))


def _as(dsn: str, owner: uuid.UUID | None, statement: str, *values):
    with psycopg.connect(dsn) as conn:
        if owner is not None:
            conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return conn.execute(statement, values).fetchall()


def test_each_role_reads_and_writes_of_a_store_plan_only_what_it_must(shop, tenant_dsn,
                                                                      role_dsn) -> None:
    a, b = shop.a, shop.b
    buy(shop, a)
    buy(shop, b, "google")
    everything = "SELECT owner_id, provider FROM public.plan_subscriptions ORDER BY provider"
    # The reader's own session (the tenant role): their own rows, read only, no look across.
    assert _as(tenant_dsn, a.owner, everything) == [(a.owner, "apple")]
    assert _as(tenant_dsn, b.owner, everything) == [(b.owner, "google")]
    assert _as(tenant_dsn, None, everything) == []
    for statement in (
            "UPDATE public.plan_subscriptions SET status = 'active'",
            "DELETE FROM public.plan_subscriptions",
            "INSERT INTO public.plan_subscriptions (owner_id, provider, environment,"
            " original_id, product, reference, status) VALUES"
            " (app_current_owner_id(), 'apple', 'production', '77', 'yearly', '77', 'active')",
            "SELECT * FROM public.store_purchase_holders('apple', '1', NULL)",
            "SELECT * FROM public.store_subscriptions_to_check(10, 35)",
            "UPDATE public.reader_plans SET store_account_token = gen_random_uuid()"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            _as(tenant_dsn, a.owner, statement)
    # The billing role writes a row only for the reader its transaction is set to, never
    # deletes one, and sees another reader's only as two ids through the one look-up.
    billing = shop.billing
    assert _as(billing, a.owner, everything) == [(a.owner, "apple")]
    assert _as(billing, None, everything) == []
    assert _as(billing, a.owner, "UPDATE public.plan_subscriptions SET status = 'ended'"
               " WHERE provider = 'google' RETURNING 1") == []
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _as(billing, a.owner, "INSERT INTO public.plan_subscriptions (owner_id, provider,"
            " environment, original_id, product, reference, status) VALUES (%s, 'apple',"
            " 'production', '78', 'yearly', '78', 'active')", b.owner)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _as(billing, a.owner, "DELETE FROM public.plan_subscriptions")
    assert _as(billing, None, "SELECT holder, named FROM public.store_purchase_holders("
               "'google', %s, %s)", google_original_id(TOKEN), a.token()) == [
        (b.owner, a.owner)]
    assert _as(billing, None, "SELECT reader, provider FROM"
               " public.store_subscriptions_to_check(10, 35) ORDER BY provider") == [
        (a.owner, "apple"), (b.owner, "google")]
    # The worker and the operator learn where a reader stands, and never a reference, an id
    # or a date they do not need.
    for key in ("worker", "operator"):
        dsn = role_dsn(key)
        assert _as(dsn, None, "SELECT state, paid_by FROM public.reader_plan_state(%s)",
                   a.owner) == [("paying", "apple")]
        assert _as(dsn, None, "SELECT owner_id, provider, status FROM public.plan_subscriptions"
                   " ORDER BY provider") == [(a.owner, "apple", "active"),
                                              (b.owner, "google", "active")]
        for column in ("reference", "original_id", "product", "environment", "auto_renews"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                _as(dsn, None, f"SELECT {column} FROM public.plan_subscriptions")
        for statement in ("UPDATE public.plan_subscriptions SET status = 'active'",
                          "DELETE FROM public.plan_subscriptions",
                          "SELECT * FROM public.store_purchase_holders('apple', '1', NULL)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                _as(dsn, None, statement)
