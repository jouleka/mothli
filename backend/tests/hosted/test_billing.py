"""Polar's messages without a database (ADR 0045 step 3): the signature check, which messages
are Mothli's, and the settings. Messages are built and signed here; nothing calls Polar."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.hosted.billing import (
    verify_signature,
)
from app.hosted.polar_api import PolarApi, PolarUnavailable
from tests.hosted.test_polar_messages_postgres import (
    MONTHLY,
    SECRET,
    YEARLY,
    YEARLY_NEW,
)

PRICES = frozenset({MONTHLY, YEARLY, YEARLY_NEW})
NOW = 1_800_000_000


def polar_settings(**values) -> Settings:
    base = dict(
        _env_file=None, deployment_mode="hosted", hosted_auth_dsn="postgresql://unused.invalid/a",
        hosted_tenant_dsn="postgresql://unused.invalid/t", oidc_issuer="https://idp.example",
        oidc_client_id="mothli", oidc_client_secret="stand-in",
        oidc_redirect_uri="https://reader.example/api/auth/callback",
        trusted_hosts="reader.example", hosted_storage_backend="filesystem",
        hosted_storage_filesystem_root="/tmp/books",
        hosted_storage_filesystem_key=base64.b64encode(b"k" * 32).decode("ascii"))
    return Settings(**{**base, **values})


def test_back_on_names_a_day_begun_nowhere_before_the_moment() -> None:
    """The break it catches: Mothli naming a day it is back that has already begun somewhere on
    Earth before it is (a reader in UTC+14 would ask and be stopped), or one later than needed
    when the moment is a midnight there."""
    from datetime import UTC, date, datetime, timedelta

    from app.hosted.companion.spend import back_on, first_month_line

    for moment, day in ((datetime(2026, 12, 20, 14, tzinfo=UTC), date(2026, 12, 22)),
                        (datetime(2026, 12, 20, 9, tzinfo=UTC), date(2026, 12, 21)),
                        (datetime(2026, 12, 20, 10, tzinfo=UTC), date(2026, 12, 21)),
                        (datetime(2026, 12, 31, 12, tzinfo=UTC), date(2027, 1, 2))):
        assert back_on(moment) == day, moment
        begins_first = datetime.combine(day, datetime.min.time(), UTC) - timedelta(hours=14)
        assert begins_first >= moment
        assert begins_first - timedelta(days=1) < moment     # and no later than needed
    line = first_month_line(date(2026, 12, 21))
    assert line == ("We’ve talked our way through your first month together already! I’ll be "
                    "back on 21 December. Your book and your place are right here.")
    assert "unlimited" not in line.casefold() and "question" not in line.casefold()


def test_the_first_paid_month_is_the_owners_number_and_reaches_the_spend_check() -> None:
    """The break it catches: the first paid month's ceiling not the owner's $6.30 (about 300
    replies at 2.1 cents), not passed to the spend check, or accepting a negative amount."""
    from decimal import Decimal

    from app.hosted.companion.spend import SpendLimits, set_spend_limits, spend_limits

    assert polar_settings().hosted_first_paid_month_usd == 6.30
    assert SpendLimits().first_paid_month_usd == Decimal("6.30")
    assert round(Decimal("6.30") / Decimal("0.021")) == 300
    before = spend_limits()
    try:
        set_spend_limits(reader_usd_per_day=1, reader_usd_per_month=4, platform_usd_per_day=15,
                         first_paid_month_usd=Decimal("7.5"))
        assert spend_limits().first_paid_month_usd == Decimal("7.5")
        with pytest.raises(ValueError):
            set_spend_limits(reader_usd_per_day=1, reader_usd_per_month=4,
                             platform_usd_per_day=15, first_paid_month_usd=-1)
    finally:
        set_spend_limits(**{name: getattr(before, name) for name in (
            "reader_usd_per_day", "reader_usd_per_month", "platform_usd_per_day",
            "notes_usd_per_day", "background_usd_per_day", "reader_background_usd_per_day",
            "reader_background_usd_per_month", "first_paid_month_usd")})
    with pytest.raises(ValidationError):
        polar_settings(hosted_first_paid_month_usd=-0.01)


# ---- step 4: Polar's API, without a database ----------------------------------------------------

# A stand-in in the shape of a sandbox API key, built in pieces: not a key.
KEY = "_".join(("polar", "oat", "teststandin" * 4))
LIVE_KEY = "_".join(("pdl", "live", "apikey", "teststandin" * 4))
LIVE = {"polar_environment": "production"}
# Mothli's own page for Polar's payment links, on the test app's host.
CHECKOUT_URL = "https://reader.example/"
# Who runs this stand-in Mothli (ADR 0045 step 8): required with the API key.
OPERATOR = {"operator_legal_name": "Example Reading Ltd", "operator_country": "Ireland",
            "operator_contact_email": "hello@reader.example"}


class Recorder:
    """Polar stood in: every request kept, each answered by ``answer``."""

    def __init__(self, answer) -> None:
        self.requests: list[httpx.Request] = []
        self.answer = answer

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer(request)


def api_with(answer, environment: str = "sandbox") -> tuple[PolarApi, Recorder]:
    recorder = Recorder(answer)
    return PolarApi(KEY, environment, transport=httpx.MockTransport(recorder)), recorder


def plan_row(**values) -> dict:
    row = dict(state="new", why=None, paid_by=None, gift_until=None,
               polar_status=None, period_ends_at=None, plan_ends_at=None, polar_price_id=None)
    row.update(values)
    return row


def test_the_plan_the_account_sheet_reads() -> None:
    """The break it catches: a gift shown with the renewal of a Polar plan under it, a plan
    shown as monthly when it is yearly (or an old yearly price not recognised), a cancel or a
    retried payment not said, a plan past its scheduled end still offered to cancel, or an
    amount, a count or a countdown in the answer."""
    from datetime import UTC, date, datetime, timedelta

    from app.hosted.subscribe import plan_payload

    monthly, yearly = frozenset({MONTHLY}), frozenset({YEARLY_NEW, YEARLY})
    later = datetime.now(UTC) + timedelta(days=20)
    earlier = datetime.now(UTC) - timedelta(days=1)
    cases = [
        (plan_row(), (None, None, False, False, False)),
        (plan_row(state="paying", paid_by="polar", polar_status="active",
                  period_ends_at=later, polar_price_id=YEARLY), ("yearly", later, True, False,
                                                                  False)),
        (plan_row(state="paying", paid_by="polar", polar_status="active", period_ends_at=later,
                  plan_ends_at=later, polar_price_id=MONTHLY),
         ("monthly", later, True, True, False)),
        (plan_row(state="paying", paid_by="polar", polar_status="past_due",
                  period_ends_at=later, polar_price_id=MONTHLY),
         ("monthly", later, True, False, True)),
        (plan_row(state="ended", why="plan", polar_status="active", period_ends_at=later,
                  plan_ends_at=earlier, polar_price_id=MONTHLY),
         (None, None, False, False, False)),
        (plan_row(state="paying", paid_by="gift", gift_until=date(9999, 12, 31),
                  polar_status="active", period_ends_at=later, polar_price_id=MONTHLY),
         ("gift", None, True, False, False)),
    ]
    for row, (kind, when, subscribed, cancel, retrying) in cases:
        seen = plan_payload(row, monthly, yearly)
        assert (seen["plan"], seen["subscribed"], seen["cancel_scheduled"],
                seen["payment_retrying"]) == (kind, subscribed, cancel, retrying), row
        assert seen["next_date"] == (None if when is None else when.isoformat())
        assert set(seen) == {"state", "why", "plan", "next_date", "subscribed",
                             "cancel_scheduled", "payment_retrying", "paid_by", "sources"}
        assert seen["paid_by"] == row["paid_by"]
    gift = plan_payload(plan_row(state="paying", paid_by="gift", gift_until=date(2027, 6, 30)),
                        monthly, yearly)
    assert gift["next_date"].startswith("2027-06-30T23:59:59")


def test_nothing_a_reader_is_told_names_a_number_a_countdown_or_unlimited() -> None:
    from app.hosted import subscribe

    lines = [subscribe._UNAVAILABLE[1], subscribe._TRY_AGAIN_SOON[1]]
    source = Path(subscribe.__file__).read_text(encoding="utf-8")
    lines += re.findall(r'_refused\(\d+, "[a-z_]+",\s*"([^"]+)"', source)
    lines += re.findall(r'"([^"]*’[^"]*)"', source)
    assert len(lines) >= 6
    for line in lines:
        assert not any(character.isdigit() for character in line), line
        for word in ("unlimited", "question", "left", "remaining", "$"):
            assert word not in line.casefold(), line



def test_standard_signature_is_bound_to_time_id_and_raw_body():
    from tests.hosted.test_polar_messages_postgres import signature
    headers = signature(b"data", ts=NOW)
    assert verify_signature(headers, b"data", SECRET, NOW)
    assert not verify_signature(headers, b"data ", SECRET, NOW)
    assert not verify_signature({**headers, "webhook-id": "wrong"}, b"data", SECRET, NOW)
    for skew in (-301, 301):
        assert not verify_signature(headers, b"data", SECRET, NOW + skew)


def test_checkout_must_not_redirect_to_another_origin():
    api, _ = api_with(lambda r: httpx.Response(201, json={"url": "https://polar.sh.evil.example/"}))
    with pytest.raises(PolarUnavailable):
        api.checkout_link({"status": "open", "external_customer_id": "reader",
                           "product_id": MONTHLY, "url": "https://polar.sh.evil.example/"},
                          "reader", MONTHLY)


def test_polar_requires_valid_credentials_and_a_trusted_home():
    settings = dict(polar_webhook_secret=SECRET, polar_price_monthly=MONTHLY,
                    hosted_billing_dsn="postgresql://unused.invalid/b", polar_api_key=KEY,
                    polar_checkout_url=CHECKOUT_URL, **OPERATOR)
    assert not polar_settings(**settings).polar_checkout_enabled
    for changes in (dict(polar_api_key="invalid"), dict(polar_webhook_secret=None),
                    dict(polar_checkout_url="https://evil.example/"), dict(polar_price_yearly=MONTHLY),
                    dict(polar_api_key=None, polar_checkout_enabled=True)):
        with pytest.raises(ValidationError):
            polar_settings(**{**settings, **changes})
