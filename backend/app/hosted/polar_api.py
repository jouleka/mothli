"""Polar 2026-10. Hosted checkout and customer portal links stay short lived and private."""
from urllib.parse import urlsplit
import logging
import re

import httpx

_LOG = logging.getLogger(__name__)
# httpx logs every request's address at INFO, and these addresses hold a subscription or customer
# id. The server's logs show warnings and above only; this keeps it so wherever logging is set up.
for _name in ("httpx", "httpcore"):
    if logging.getLogger(_name).level < logging.WARNING:
        logging.getLogger(_name).setLevel(logging.WARNING)

BASE_URLS = {"sandbox": "https://sandbox-api.polar.sh", "production": "https://api.polar.sh"}
TIMEOUT = httpx.Timeout(10.0, connect=3.0)
_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,99}")


class PolarUnavailable(Exception):
    """Polar did not answer, answered too slowly, was overloaded or answered something
    unreadable. Nothing is known to have changed at Polar; nothing is written here."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


class PolarRefused(Exception):
    """Polar answered and refused the request (a 4xx other than too many requests). ``code`` is
    Polar's error code, for example ``subscription_locked_renewal``."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _checked(value: str, pattern: re.Pattern) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("not a Polar id of the expected kind")
    return value


class PolarApi:
    def __init__(self, key: str, environment: str, *,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._host = "polar.sh" if environment == "production" else "sandbox.polar.sh"
        self._client = httpx.Client(
            base_url=BASE_URLS[environment], timeout=TIMEOUT, transport=transport,
            follow_redirects=False,
            headers={"Authorization": f"Bearer {key}", "Polar-Version": "2026-10",
                     "User-Agent": "Mothli billing/1.0 (https://mothli.com)",
                     "Accept": "application/json"})

    def close(self) -> None:
        self._client.close()

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            response = self._client.request(method, path, json=body)
        except httpx.TimeoutException:
            _LOG.warning("polar call failed: timeout")
            raise PolarUnavailable("timeout") from None
        except httpx.HTTPError:
            _LOG.warning("polar call failed: unreachable")
            raise PolarUnavailable("unreachable") from None
        if response.status_code == 429 or response.status_code >= 500:
            _LOG.warning("polar call failed: server")
            raise PolarUnavailable("server")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if 400 <= response.status_code < 500:
            error = payload.get("error") if isinstance(payload, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            _LOG.warning("polar call refused")
            raise PolarRefused(response.status_code, code if isinstance(code, str)
                                and _ERROR_CODE.fullmatch(code) else "unknown")
        data = payload
        if not 200 <= response.status_code < 300 or not isinstance(data, dict):
            _LOG.warning("polar call failed: unreadable")
            raise PolarUnavailable("unreadable")
        return data

    def _link(self, url: str) -> str:
        if not isinstance(url, str) or urlsplit(url).netloc != self._host or not url.startswith("https://"):
            raise PolarUnavailable("invalid link")
        return url

    def checkout(self, products: list[str], metadata: dict[str, str], home: str) -> dict:
        body = {"products": [_checked(product, _ID) for product in products], "metadata": metadata,
                "external_customer_id": metadata["mothli_reader"],
                "allow_discount_codes": False, "allow_trial": False,
                "success_url": home, "return_url": home}
        return self._call("POST", "/v1/checkouts/", body)

    def resume(self, checkout: str, owner: str, product: str) -> dict:
        path = "/v1/checkouts/" + _checked(checkout, _ID)
        data = self._call("GET", path)
        if data.get("external_customer_id") != owner or data.get("id") != checkout:
            raise PolarUnavailable("different checkout")
        if data.get("status") == "open" and data.get("product_id") != product:
            return self._call("PATCH", path, {"product_id": _checked(product, _ID)})
        return data

    def checkout_link(self, data: dict, owner: str, product: str) -> str:
        if (data.get("external_customer_id") != owner or data.get("product_id") != product
                or data.get("status") != "open"):
            raise PolarUnavailable("invalid checkout")
        return self._link(data.get("url"))

    def price(self, product: str) -> dict:
        return self._call("GET", "/v1/products/" + _checked(product, _ID))

    def subscription(self, subscription: str) -> dict:
        return self._call("GET", "/v1/subscriptions/" + _checked(subscription, _ID))

    def set_renewal(self, subscription: str, *, cancel: bool) -> dict:
        return self._call("PATCH", "/v1/subscriptions/" + _checked(subscription, _ID),
                          {"cancel_at_period_end": cancel})

    def cancel_now(self, subscription: str) -> dict:
        return self._call("PATCH", "/v1/subscriptions/" + _checked(subscription, _ID),
                          {"revoke": True})

    def portal(self, reader: str, customer: str) -> str:
        session = self._call("POST", "/v1/customer-sessions/",
                             {"external_customer_id": _checked(reader, _ID)})
        if session.get("customer_id") != customer:
            raise PolarUnavailable("wrong customer")
        return self._link(session.get("customer_portal_url"))
