"""Server-side management of existing Paddle subscriptions and their customer portals."""
from __future__ import annotations

import logging
import re

import httpx

_LOG = logging.getLogger(__name__)
# httpx logs every request's address at INFO, and these addresses hold a subscription or customer
# id. The server's logs show warnings and above only; this keeps it so wherever logging is set up.
for _name in ("httpx", "httpcore"):
    if logging.getLogger(_name).level < logging.WARNING:
        logging.getLogger(_name).setLevel(logging.WARNING)

BASE_URLS = {"sandbox": "https://sandbox-api.paddle.com", "production": "https://api.paddle.com"}
TIMEOUT = httpx.Timeout(10.0, connect=3.0)
_SUBSCRIPTION = re.compile(r"sub_[a-z0-9]{26}")
_CUSTOMER = re.compile(r"ctm_[a-z0-9]{26}")
_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,99}")


class PaddleUnavailable(Exception):
    """Paddle did not answer, answered too slowly, was overloaded or answered something
    unreadable. Nothing is known to have changed at Paddle; nothing is written here."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class PaddleRefused(Exception):
    """Paddle answered and refused the request (a 4xx other than too many requests). ``code`` is
    Paddle's error code, for example ``subscription_locked_renewal``."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _checked(value: str, pattern: re.Pattern) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("not a Paddle id of the expected kind")
    return value


class PaddleApi:
    def __init__(self, key: str, environment: str, *,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            base_url=BASE_URLS[environment], timeout=TIMEOUT, transport=transport,
            follow_redirects=False,
            headers={"Authorization": f"Bearer {key}", "Paddle-Version": "1",
                     "Accept": "application/json"})

    def close(self) -> None:
        self._client.close()

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            response = self._client.request(method, path, json=body)
        except httpx.TimeoutException:
            _LOG.warning("paddle call failed: timeout")
            raise PaddleUnavailable("timeout") from None
        except httpx.HTTPError:
            _LOG.warning("paddle call failed: unreachable")
            raise PaddleUnavailable("unreachable") from None
        if response.status_code == 429 or response.status_code >= 500:
            _LOG.warning("paddle call failed: server")
            raise PaddleUnavailable("server")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if 400 <= response.status_code < 500:
            error = payload.get("error") if isinstance(payload, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            _LOG.warning("paddle call refused")
            raise PaddleRefused(response.status_code, code if isinstance(code, str)
                                and _ERROR_CODE.fullmatch(code) else "unknown")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not 200 <= response.status_code < 300 or not isinstance(data, dict):
            _LOG.warning("paddle call failed: unreadable")
            raise PaddleUnavailable("unreadable")
        return data

    def subscription(self, subscription_id: str) -> dict:
        return self._call("GET", f"/subscriptions/{_checked(subscription_id, _SUBSCRIPTION)}")

    def cancel(self, subscription_id: str) -> dict:
        """Cancel at the end of the period paid for; the subscription as Paddle now has it."""
        return self._call("POST", f"/subscriptions/{_checked(subscription_id, _SUBSCRIPTION)}"
                                  "/cancel", {"effective_from": "next_billing_period"})

    def cancel_now(self, subscription_id: str) -> dict:
        """Cancel at once, for a plan a refund or a chargeback ended (``effective_from:
        immediately``: the status is ``canceled`` right away and it never renews); the
        subscription as Paddle now has it."""
        return self._call("POST", f"/subscriptions/{_checked(subscription_id, _SUBSCRIPTION)}"
                                  "/cancel", {"effective_from": "immediately"})

    def remove_scheduled_change(self, subscription_id: str) -> dict:
        """Undo a scheduled cancel; the subscription as Paddle now has it."""
        return self._call("PATCH", f"/subscriptions/{_checked(subscription_id, _SUBSCRIPTION)}",
                          {"scheduled_change": None})

    def portal(self, customer_id: str, subscription_id: str) -> dict:
        """A customer portal session for one customer and one of their subscriptions: its
        ``urls``. The links carry a temporary token: never stored, never logged."""
        data = self._call("POST", f"/customers/{_checked(customer_id, _CUSTOMER)}/portal-sessions",
                          {"subscription_ids": [_checked(subscription_id, _SUBSCRIPTION)]})
        urls = data.get("urls")
        if not isinstance(urls, dict):
            _LOG.warning("paddle call failed: unreadable")
            raise PaddleUnavailable("unreadable")
        return urls
