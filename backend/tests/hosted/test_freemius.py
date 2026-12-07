"""A Freemius checkout pays for its verified Mothli account on every device."""

import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.hosted import freemius as fs
from app.hosted.migrations import apply_migrations
from app.hosted.subscribe import read_plan
from tests.hosted import test_migrations as migrations
from tests.hosted.test_store_purchases_postgres import role_dsn as role_dsn

admin_dsn = migrations.admin_dsn
database = migrations.database


def settings(dsn):
    return SimpleNamespace(hosted_billing_dsn=SecretStr(dsn), hosted_tenant_dsn=SecretStr(dsn),
                           freemius_mode="sandbox", freemius_checkout_enabled=True, freemius_secret_key=SecretStr("test secret"),
                           freemius_sandbox_context="1234567890", freemius_sandbox_token=SecretStr("a" * 32), freemius_api_key=SecretStr("test token"),
                           paddle_price_monthly="", paddle_price_yearly="", stores_on=lambda: ())


def test_prices_are_mothlis_current_tier(monkeypatch):
    price = {"id": fs.PRICING, "plan_id": fs.PLAN, "currency": "usd",
             "annual_price": 79.99, "monthly_price": 12.99}
    monkeypatch.setattr(fs, "api_call", lambda *args: price)
    assert fs.catalog(None) == {"currency": "USD", "monthly": "1299", "yearly": "7999"}
    price.update(id="999")
    assert fs.catalog(None) is None


def test_sandbox_parameters_are_confined_to_sandbox_checkout():
    config = settings("unused")
    email = "reader@example.test"
    sandbox = parse_qs(urlsplit(fs.checkout_url(config, email, "monthly")).query)
    assert sandbox["sandbox"] == [config.freemius_sandbox_token.get_secret_value()]
    assert sandbox["s_ctx_ts"] == [config.freemius_sandbox_context]
    config.freemius_mode = "production"
    live = parse_qs(urlsplit(fs.checkout_url(config, email, "monthly")).query)
    assert live == {k: v for k, v in sandbox.items() if k not in {"sandbox", "s_ctx_ts"}}


@pytest.mark.postgres
def test_checkout_and_signed_license_lifecycle(database, role_dsn, monkeypatch):
    apply_migrations(database)
    config = settings(database)
    config.hosted_billing_dsn = SecretStr(role_dsn("billing"))
    config.hosted_tenant_dsn = SecretStr(role_dsn("tenant"))
    reader, other, identity = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    email = "reader@example.test"
    with psycopg.connect(database) as conn:
        for owner in (reader, other):
            conn.execute("INSERT INTO users(id,display_name) VALUES(%s,'Reader')", (owner,))
        conn.execute("INSERT INTO external_identities(owner_id,id,issuer,subject,email_verified,email_normalized)"
                     " VALUES(%s,%s,'issuer','subject',true,%s)", (reader, identity, email))
    with pytest.raises(HTTPException) as denied:
        fs.start(config, other, identity, "yearly")
    assert denied.value.status_code == 409
    url = urlsplit(fs.start(config, reader, identity, "yearly"))
    query = parse_qs(url.query)
    assert url.hostname == "checkout.freemius.com"
    assert query["billing_cycle"] == ["annual"] and query["user_email"] == [email]
    assert "sandbox" in query and "s_ctx_ts" in query
    assert "test secret" not in url.geturl()
    assert read_plan(config, reader)["state"] == "new"

    now = datetime.now(UTC)
    license = {"id": "543", "plan_id": fs.PLAN, "pricing_id": fs.PRICING, "plugin_id": fs.PRODUCT,
               "environment": 1, "created": now.isoformat(), "expiration": (now + timedelta(days=365)).isoformat(),
               "is_cancelled": False, "user_id": "321"}
    sub = {"id": "765", "license_id": "543", "environment": 1, "billing_cycle": 12,
           "next_payment": license["expiration"], "canceled_at": None}
    user = {"id": "321", "email": email}
    def provider(settings, path, *, method="GET", missing_ok=False):
        if method == "DELETE":
            assert path == "licenses/543/subscription.json"
            sub.update(next_payment=None, canceled_at=now.isoformat())
        return {"licenses/543.json": license, "licenses/543/subscription.json": sub,
                "users/321.json": user}[path]

    monkeypatch.setattr(fs, "api_call", provider)
    app = FastAPI()
    app.state.settings = config
    app.include_router(fs.router)
    client = TestClient(app)
    raw = json.dumps({"type": "license.created", "plugin_id": fs.PRODUCT,
                      "objects": {"license": {"id": "543"}}}).encode()
    signature = hmac.digest(b"test secret", raw, "sha256").hex()
    def send(signature):
        return client.post("/api/billing/freemius/webhook", content=raw, headers={"x-signature": signature})
    assert send("bad").status_code == 401
    config.freemius_mode = "production"
    assert send(signature).status_code == 204
    assert read_plan(config, reader)["state"] == "new"
    config.freemius_mode = "sandbox"
    user["email"] = "wrong@example.test"
    assert send(signature).status_code == 204
    assert read_plan(config, reader)["state"] == "new"
    user["email"] = email
    assert send(signature).status_code == send(signature).status_code == 204
    plan = read_plan(config, reader)
    assert (plan["state"], plan["paid_by"], plan["plan"]) == ("paying", "freemius", "yearly")
    assert read_plan(config, other)["state"] == "new"
    with pytest.raises(HTTPException) as denied:
        fs.start(config, reader, identity, "monthly")
    assert denied.value.status_code == 409
    license["expiration"] = (now + timedelta(days=730)).isoformat()
    assert send(signature).status_code == 204
    assert read_plan(config, reader)["next_date"] == sub["next_payment"]
    fs.owe_cancel(config, reader)
    fs.cancel_for_deletion(config, reader)
    assert read_plan(config, reader)["sources"][0]["renews"] is False
    assert read_plan(config, reader)["next_date"] == license["expiration"]
    license["is_cancelled"] = True
    assert send(signature).status_code == 204
    assert read_plan(config, reader)["state"] == "ended"

    # A refunded Paddle subscription can still renew until its cancellation arrives.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE reader_plans SET refunded_at=now(),ends_at=now(),paddle_status='active',"
                     " paddle_subscription_id=%s,paddle_occurred_at=now() WHERE owner_id=%s",
                     ("sub_" + "a" * 26, reader))
    with pytest.raises(HTTPException) as pending:
        fs.start(config, reader, identity, "monthly")
    assert pending.value.detail == {"code": "cancellation_pending"}
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE reader_plans SET paddle_status='canceled' WHERE owner_id=%s", (reader,))
    assert "billing_cycle=monthly" in fs.start(config, reader, identity, "monthly")
