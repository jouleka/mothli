from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import psycopg
import pytest

from app.hosted.auth.api import CSRF_HEADER
from app.hosted.polar_api import PolarApi
from app.hosted.polar_check import check
from tests.hosted import test_polar_messages_postgres as messages
from tests.hosted.test_billing import CHECKOUT_URL, KEY, OPERATOR
from tests.hosted.test_companion_stream_postgres import (
    restore_caps,  # noqa: F401  (autouse: the hosted app sets this process's caps)
)
from tests.hosted.test_polar_messages_postgres import (
    MONTHLY,
    MYSIGNER,
    POLAR,
    YEARLY,
    YEARLY_NEW,
    message,
    polar_id,
    post,
    stamp_of,
    sub_id,
)
from tests.hosted.test_tenant_postgres import _become

pytestmark = pytest.mark.postgres

admin_dsn = messages.admin_dsn
database = messages.database
tenant_dsn = messages.tenant_dsn
readers = messages.readers
make_app = messages.make_app
billing_dsn = messages.billing_dsn

PRICES = frozenset({MONTHLY, YEARLY, YEARLY_NEW})
MYSIGNER_SUB = polar_id("sub_", "mysignerplan")
MYSIGNER_CUSTOMER = polar_id("ctm_", "mysignercustomer")
PORTAL_TOKEN = "portaltokenstandin" * 2


class StandInPolar:
    """Polar's API as far as Mothli uses it, in memory. ``fail`` makes every call answer as a
    slow (``timeout``), unreachable (``down``) or overloaded (``busy``) Polar, or refuse with
    an error code (``("refuse", status, code)``)."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, object, dict]] = []
        self.subscriptions: dict[str, dict] = {}
        self.transactions: dict[str, dict] = {}
        self.fail = None
        self.clock = datetime.now(UTC) + timedelta(minutes=1)
        # The owner's other product, in the same account.
        self.subscriptions[MYSIGNER_SUB] = self.entity(MYSIGNER_SUB, MYSIGNER_CUSTOMER,
                                                       price=MYSIGNER)

    def tick(self) -> str:
        self.clock += timedelta(minutes=1)
        return stamp_of(self.clock)

    def entity(self, sub: str, customer: str, *, price: str = MONTHLY, custom=None,
               status: str = "active") -> dict:
        data = message(sub, status, prices=(price,), customer=customer, custom=custom or {},
                       at=self.clock)["data"]
        data["modified_at"] = self.tick()
        return data

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body, dict(request.headers)))
        if self.fail == "timeout":
            raise httpx.ReadTimeout("stand-in: slow", request=request)
        if self.fail == "down":
            raise httpx.ConnectError("stand-in: unreachable", request=request)
        if self.fail == "busy":
            return httpx.Response(429, json={"error": {"type": "api_error",
                                                       "code": "too_many_requests"}})
        if isinstance(self.fail, tuple):
            _refuse, status, code = self.fail
            return httpx.Response(status, json={"error": {"type": "request_error", "code": code,
                                                          "detail": "stand-in refusal"}})
        parts = request.url.path.strip("/").split("/")[1:]
        if request.method == "POST" and parts == ["checkouts"]:
            url = f"https://sandbox.polar.sh/checkout/{uuid.uuid4()}"
            self.transactions[url] = body
            body.update(url=url, id=url.split("/")[-1], product_id=body["products"][0],
                        status="open", expires_at=stamp_of(self.clock + timedelta(hours=1)))
            return httpx.Response(201, json=body)
        if parts[0] == "checkouts":
            order = self.transactions[f"https://sandbox.polar.sh/checkout/{parts[1]}"]
            if request.method == "PATCH":
                order.update(body)
            return httpx.Response(200, json=order)
        if parts[0] == "subscriptions" and parts[1] in self.subscriptions:
            entity = self.subscriptions[parts[1]]
            if request.method == "PATCH":
                if body.get("revoke"):
                    entity.update(status="canceled", ended_at=self.tick())
                else:
                    cancel = body["cancel_at_period_end"]
                    entity.update(cancel_at_period_end=cancel,
                                  ends_at=entity["current_period_end"] if cancel else None)
                entity["modified_at"] = self.tick()
            return httpx.Response(200, json=entity)
        if parts == ["customer-sessions"]:
            customer = next(s["customer_id"] for s in self.subscriptions.values()
                            if s["metadata"].get("mothli_reader") == body["external_customer_id"])
            return httpx.Response(201, json={"customer_id": customer,
                "customer_portal_url": f"https://sandbox.polar.sh/portal?token={PORTAL_TOKEN}"})
        return httpx.Response(404)


@pytest.fixture()
def shop(make_app, billing_dsn, database):
    """The hosted app with Polar's messages and API on, Polar stood in: (client, tokens,
    stand-in). A message ``post`` sends naming a reader comes with that reader's checkout."""
    client, tokens, app = make_app(**POLAR, polar_api_key=KEY, polar_checkout_url=CHECKOUT_URL,
                                   polar_checkout_enabled=True, hosted_billing_dsn=billing_dsn, **OPERATOR)
    standin = StandInPolar()
    app.state.polar_api = PolarApi(KEY, "sandbox", transport=httpx.MockTransport(standin))
    client.checkouts_dsn = database
    return client, tokens, standin


def ask(client, tokens, label: str, route: str, body: dict | None = None):
    csrf = _become(client, tokens, label)
    return client.post(f"/api/billing/{route}", json=body, headers={CSRF_HEADER: csrf})


def plan(client, tokens, label: str) -> dict:
    _become(client, tokens, label)
    response = client.get("/api/billing/plan")
    assert response.status_code == 200, response.text
    return response.json()


def subscribe(client, tokens, standin: StandInPolar, label: str, owner, sub: str, *,
              which: str = "monthly", status: str = "active") -> dict:
    """The whole way in: the reader's checkout, then Polar's message about the subscription
    that payment made, carrying the transaction's custom data as Polar copies it."""
    response = ask(client, tokens, label, "checkout", {"plan": which})
    assert response.status_code == 200, response.text
    custom = standin.transactions[response.json()["url"]]["metadata"]
    price = MONTHLY if which == "monthly" else YEARLY_NEW
    customer = polar_id("ctm_", f"c{str(owner)[:8]}")
    entity = standin.entity(sub, customer, price=price, custom=custom, status=status)
    standin.subscriptions[sub] = entity
    payload = message(sub, status, prices=(price,), customer=customer, custom=custom,
                      event_type="subscription.created", at=datetime.now(UTC))
    payload["data"] = json.loads(json.dumps(entity))           # the subscription Polar holds
    assert post(client, payload, seed=False).status_code == 200
    return custom


def row(dsn: str, owner) -> dict | None:
    with psycopg.connect(dsn) as conn:
        found = conn.execute("SELECT to_jsonb(plan) - 'updated_at' FROM reader_plans AS plan"
                             " WHERE owner_id=%s", (owner,)).fetchone()
    return None if found is None else found[0]


def checkouts(dsn: str, owner=None) -> list[tuple]:
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            "SELECT owner_id, token_digest, used_at IS NOT NULL,"
            " round(extract(epoch FROM expires_at - created_at) / 86400)"
            " FROM polar_checkouts WHERE %s::uuid IS NULL OR owner_id = %s ORDER BY created_at",
            (owner, owner)).fetchall()


def allowed(standin, stored):
    for method, path, body, headers in standin.requests:
        assert headers["authorization"] == f"Bearer {KEY}"
        if path.startswith("/v1/subscriptions/"):
            assert path.split("/")[-1] in stored
        elif path == "/v1/checkouts/":
            assert body["products"][0] in PRICES
        else:
            assert path == "/v1/customer-sessions/" and body["external_customer_id"]


def test_checkout_to_renewal_and_portal(shop, database, readers):
    client, tokens, api = shop
    sub = sub_id("a")
    subscribe(*shop, "a", readers["a"], sub, which="yearly")
    order = next(iter(api.transactions.values()))
    assert order["products"] == [YEARLY_NEW, MONTHLY]
    assert order["external_customer_id"] == str(readers["a"])
    assert order["success_url"] == CHECKOUT_URL
    assert checkouts(database)[0][2]
    assert plan(client, tokens, "a")["plan"] == "yearly"
    assert ask(client, tokens, "a", "checkout", {"plan":"monthly"}).status_code == 409
    assert ask(client, tokens, "b", "portal").status_code == 409
    assert ask(client, tokens, "b", "cancel").status_code == 409
    assert PORTAL_TOKEN in ask(client, tokens, "a", "portal").json()["url"]
    assert ask(client, tokens, "a", "cancel").json()["cancel_scheduled"]
    assert not ask(client, tokens, "a", "keep").json()["cancel_scheduled"]
    allowed(api, {sub: row(database, readers["a"])["polar_customer_id"]})


def test_refund_and_retry(shop, readers, billing_dsn, database):
    client, tokens, api = shop
    sub = sub_id("a")
    subscribe(*shop, "a", readers["a"], sub)
    data = dict(api.subscriptions[sub], subscription_id=sub, total_amount=1299, refunded_amount=500)
    def refund():
        return post(client, dict(event_id=str(uuid.uuid4()), type="order.refunded",
                                 timestamp=api.tick(), data=data), seed=False)
    assert refund().status_code == 200
    assert plan(client,tokens,"a")["subscribed"]
    data.update(refunded_amount=1299, status="refunded")
    api.fail = "timeout"
    assert refund().status_code == 200
    assert not plan(client,tokens,"a")["subscribed"]
    api.fail = None
    check(billing_dsn, PolarApi(KEY, "sandbox", transport=httpx.MockTransport(api)),
          PRICES, size=50, pause=0)
    assert api.subscriptions[sub]["status"] == "canceled"
    assert not plan(client,tokens,"a")["subscribed"]


@pytest.mark.parametrize("failure", ["down", "busy", "timeout", ("refuse", 401, "invalid")])
def test_failure_does_not_unlock_plan(shop, failure):
    client, tokens, api = shop
    api.fail = failure
    assert ask(client,tokens,"a","checkout",{"plan":"monthly"}).status_code == 503
    assert not plan(client,tokens,"a")["subscribed"]

def test_repeat_checkout_reuses_one_session_across_intervals(shop, readers, database):
    client, tokens, api = shop
    urls = [ask(client, tokens, "a", "checkout", {"plan": plan}).json()["url"]
            for plan in ("monthly", "monthly", "yearly")]
    assert len(set(urls)) == len(api.transactions) == len(checkouts(database)) == 1
    assert api.transactions[urls[0]]["product_id"] == YEARLY_NEW
    assert plan(client, tokens, "a")["subscribed"] is False
    assert client.get("/api/billing/payment-link").status_code == 410

def test_missing_initial_webhook_recovers_from_provider_only(shop, readers, database):
    client, tokens, api = shop
    session = ask(client, tokens, "a", "checkout", {"plan": "monthly"})
    order = api.transactions[session.json()["url"]]
    assert not plan(client, tokens, "a")["subscribed"]
    sub = sub_id("a")
    order.update(status="succeeded", subscription_id=sub)
    api.subscriptions[sub] = dict(api.entity(sub, polar_id("customer", "a"),
                                              custom=order["metadata"]), checkout_id=order["id"])
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE polar_checkouts SET created_at = now() - interval '1 minute'")
    assert not plan(client, tokens, "b")["subscribed"]
    assert plan(client, tokens, "a")["subscribed"]
    assert checkouts(database)[0][2]
