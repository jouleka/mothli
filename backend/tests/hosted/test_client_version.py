"""ADR 0047, R4: the X-Mothli-Client header, the 426 gate for old builds, and the apps' launch
configuration; and the settings that switch native clients on.

The break it catches: a browser request (which never sends the header) refused or changed by the
gate; an old build let through, or refused on a route it needs to delete its account; a header
parsed loosely; or native sign-in switched on half configured. No database.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.datastructures import Headers

from app.config import Settings
from app.hosted.auth.client import ClientInfo, parse_client_header, parse_client_value
from app.main import API_COMPAT, _ClientVersionGate, create_app
from tests.hosted.test_credential_policy import (
    NATIVE,
    NOWHERE,
    POLICY,
    PUBLIC,
    STORES,
    Sessions,
    Tenant,
    _path,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
HOSTED = dict(
    _env_file=None, deployment_mode="hosted", hosted_auth_dsn=NOWHERE, hosted_tenant_dsn=NOWHERE,
    oidc_issuer="https://idp.example/", oidc_client_id="made-up-web-client",
    oidc_client_secret="not-a-real-secret",
    oidc_redirect_uri="https://reader.example/api/auth/callback", trusted_hosts="reader.example",
    classics_enabled=False)


# ---- the header ------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "expected"), [
    ("platform=ios; version=1.4.0; build=57",
     ClientInfo("ios", "1.4.0", 57)),
    ("platform=android;version=2.0;build=3;update=embedded;runtime=abc.123",
     ClientInfo("android", "2.0", 3, "embedded", "abc.123")),
    ("platform=ios; version=1.4.0; build=57; update=2c1f0e4a-0000-4000-8000-000000000000; "
     "future_key=anything",
     ClientInfo("ios", "1.4.0", 57, "2c1f0e4a-0000-4000-8000-000000000000")),
])
def test_a_header_in_the_grammar_is_read_and_unknown_keys_are_ignored(value, expected) -> None:
    assert parse_client_value(value) == expected


@pytest.mark.parametrize("value", [
    "",
    "platform=web; version=1.0; build=1",          # only the two apps send it
    "platform=ios; version=1.0",                   # build is required
    "platform=ios; build=1",                       # version is required
    "platform=ios; version=1.0; build=-1",
    "platform=ios; version=1.0; build=1.5",
    "platform=ios; version=one; build=1",
    "platform=ios; version=1.0; build=1; build=2",  # each key once
    "platform=ios; version=1.0; build=1;",          # nothing after the last separator
    "platform=ios; version=1.0; build=1; update=bad id",
    "platform=ios, version=1.0, build=1",
    "Platform=ios; version=1.0; build=1",
    "platform=ios; version=1.0; build=1; note=" + "x" * 300,   # over 256 bytes
    "platform=ios; version=1.0; build=1\r\nX-Other: 1",
])
def test_anything_else_is_not_a_header(value) -> None:
    assert parse_client_value(value) is None


def test_two_headers_are_none() -> None:
    headers = Headers(raw=[(b"x-mothli-client", b"platform=ios; version=1; build=1")] * 2)
    assert parse_client_header(headers) is None


# ---- the gate --------------------------------------------------------------------------------


def _app(**settings):
    sessions = Sessions()
    app = create_app(Settings(**{**HOSTED, **NATIVE, **settings}), auth_repository=sessions,
                     tenant_repository=Tenant(), oidc_client=object(), auth_clock=lambda: NOW,
                     object_storage=SimpleNamespace(close=lambda: None), store_clients={})
    return app, sessions


def _client(app) -> TestClient:
    return TestClient(app, base_url="https://reader.example", raise_server_exceptions=False)


OLD_IOS = "platform=ios; version=1.0.0; build=9; update=embedded"
GATED = {"mobile_min_build_ios": 10, "mobile_min_build_android": 20,
         "mobile_blocked_updates": "bad-update-1,bad-update-2"}
EXEMPT = ["/api/health/live", "/api/health/ready", "/api/client/config", "/api/auth/session",
          "/api/auth/logout", "/api/account/export", "/api/account/delete", "/api/account/keep",
          "/api/billing/plan", "/api/billing/ending", "/api/billing/store/purchases",
          "/api/auth/native/start", "/api/auth/native/session", "/api/consent/ai"]


def test_a_request_without_the_header_is_never_refused_by_the_gate() -> None:
    """Every browser request today: every route answers exactly as with the gate set to refuse
    nothing, whatever the minimums say."""
    strict, _ = _app(**GATED)
    open_app, _ = _app()
    with _client(strict) as gated, _client(open_app) as plain:
        for (method, template) in sorted(POLICY):
            if template.startswith("/api/billing/") and template != "/api/billing/plan":
                continue  # Paddle is off in this app
            path = _path(template)
            one, two = gated.request(method, path), plain.request(method, path)
            assert one.status_code != 426, (method, path)
            if template == "/api/client/config":  # it states the minimums, so differs by them
                assert one.status_code == two.status_code == 200
                continue
            assert (one.status_code, one.content) == (two.status_code, two.content), (method, path)


def test_an_old_build_is_told_to_update_before_anything_else_runs() -> None:
    app, sessions = _app(**GATED)
    with _client(app) as client:
        for path in ("/api/books", "/api/auth/native/create", "/api/limits"):
            refused = client.post(path, headers={"X-Mothli-Client": OLD_IOS}) \
                if path.endswith("create") else client.get(path, headers={"X-Mothli-Client": OLD_IOS})
            assert refused.status_code == 426, path
            assert refused.json() == {"detail": {"code": "client_update_required",
                                                 "platform": "ios", "min_build": 10,
                                                 "reason": "build"}}
            assert "no-store" in refused.headers["cache-control"]
        android = client.get("/api/books", headers={
            "X-Mothli-Client": "platform=android; version=3.0; build=19"})
        assert android.json()["detail"]["min_build"] == 20
        # At the minimum: through to authentication like any request.
        current = client.get("/api/books", headers={
            "X-Mothli-Client": "platform=ios; version=1.1; build=10"})
        assert current.status_code == 401


def test_a_blocked_update_is_told_to_update_whatever_its_build() -> None:
    app, _ = _app(**GATED)
    with _client(app) as client:
        refused = client.get("/api/books", headers={
            "X-Mothli-Client": "platform=ios; version=9.0; build=999; update=bad-update-2"})
        assert refused.status_code == 426
        assert refused.json()["detail"]["reason"] == "update"
        assert client.get("/api/books", headers={
            "X-Mothli-Client": "platform=ios; version=9.0; build=999; update=good-update"
        }).status_code == 401


@pytest.mark.parametrize("path", EXEMPT)
def test_an_old_build_can_still_reach_what_it_needs_to_leave(path) -> None:
    """SEC N10, App Store 5.1.1(v): deleting the account, keeping it, the copy of one's data,
    the session, signing out and the plan's ending answer an old build as any other; and so does
    signing in (S4), which deleting from the app needs (a fresh sign-in)."""
    app, _ = _app(**GATED)
    with _client(app) as client:
        method = "POST" if path in ("/api/auth/logout", "/api/account/delete",
                                    "/api/account/keep", "/api/auth/native/start",
                                    "/api/auth/native/session",
                                    "/api/billing/store/purchases") else "GET"
        assert client.request(method, path, headers={"X-Mothli-Client": OLD_IOS}
                              ).status_code != 426


def test_an_old_build_can_still_record_a_purchase_and_read_its_plan() -> None:
    """ADR 0058: money already taken is never refused. A purchase an old build made gets past
    the gate and the credential check (here to "not this route's body": none was sent), and so
    do the plan and its ending, which tell the reader what they pay for and where to cancel;
    everything else still tells the old build to update."""
    app, sessions = _app(**GATED, **STORES, hosted_billing_dsn=NOWHERE)
    with _client(app) as client:
        headers = {"X-Mothli-Client": OLD_IOS, "Authorization": "Bearer mth_" + sessions.add("ios")}
        recorded = client.post("/api/billing/store/purchases", headers=headers)
        assert (recorded.status_code, recorded.json()) == (
            422, {"detail": {"code": "request_invalid"}})
        for path in ("/api/billing/plan", "/api/billing/ending"):
            assert client.get(path, headers=headers).status_code != 426, path
            assert client.get(path, headers={"X-Mothli-Client": OLD_IOS}).status_code == 401, path
        assert client.get("/api/books", headers=headers).status_code == 426


def test_an_old_build_can_still_withdraw_ai_consent() -> None:
    """Withdrawing consent must be as easy as giving it: an old build reads and answers
    /api/consent/ai, both methods, without being told to update first."""
    app, _ = _app(**GATED)
    with _client(app) as client:
        for method in ("GET", "PUT"):
            response = client.request(method, "/api/consent/ai", headers={
                "X-Mothli-Client": OLD_IOS}, json={"version": 1, "decision": "withdrawn"})
            assert response.status_code != 426, method
        # The next route over is still gated.
        assert client.get("/api/books", headers={"X-Mothli-Client": OLD_IOS}).status_code == 426


def test_a_header_outside_the_grammar_is_not_refused_by_the_gate_but_cannot_use_a_token() -> None:
    app, sessions = _app(**GATED)
    token = sessions.add("ios")
    with _client(app) as client:
        response = client.get("/api/auth/session", headers={
            "X-Mothli-Client": "platform=ios; build=1", "Authorization": "Bearer mth_" + token})
        assert response.status_code == 401
        assert client.get("/api/limits", headers={"X-Mothli-Client": "nonsense"}
                          ).status_code == 401


def test_the_gate_refuses_nothing_by_default() -> None:
    app, _ = _app()
    with _client(app) as client:
        assert client.get("/api/books", headers={
            "X-Mothli-Client": "platform=ios; version=0.0.1; build=0; update=x"}).status_code == 401


def test_the_launch_configuration_says_builds_store_addresses_and_the_upload_limit() -> None:
    app, _ = _app(mobile_min_build_ios=10, mobile_latest_build_ios=14,
                  mobile_store_url_ios="https://apps.apple.com/app/id0000000000",
                  mobile_min_build_android=20, epub_max_upload_bytes=128 * 1024 * 1024)
    with _client(app) as client:
        response = client.get("/api/client/config", headers={"X-Mothli-Client": OLD_IOS})
    assert response.status_code == 200
    assert response.json() == {
        "ios": {"min_build": 10, "latest_build": 14,
                "store_url": "https://apps.apple.com/app/id0000000000"},
        "android": {"min_build": 20, "latest_build": 0, "store_url": None},
        "api_compat": API_COMPAT,
        "sign_in_methods": ["google"],
        "sign_in_methods_existing": [],
        # The edge's limit is the smaller one, less the multipart envelope around the file.
        "max_upload_bytes": 100_000_000 - 64 * 1024,
    }
    # Like every /api/ answer: never stored by a cache (SEC N2).
    assert response.headers["cache-control"] == "private, no-store"


# ---- the settings ----------------------------------------------------------------------------


def test_native_clients_are_off_by_default() -> None:
    settings = Settings(**HOSTED)
    assert not settings.native_sign_in()
    assert settings.oidc_native_client_id is None and settings.native_attempt_key is None
    assert (settings.mobile_min_build_ios, settings.mobile_min_build_android) == (0, 0)
    assert settings.mobile_blocked_update_values() == frozenset()
    assert settings.native_session_absolute_ttl_seconds == 30 * 24 * 3600
    assert settings.native_session_idle_ttl_seconds == 14 * 24 * 3600
    assert settings.recent_auth_seconds == 600


SECRET = "made-up-but-must-never-be-printed"


@pytest.mark.parametrize(("overrides", "message"), [
    ({"oidc_native_client_id": "native"}, "requires NATIVE_ATTEMPT_KEY"),
    ({"oidc_native_client_id": "native", "native_attempt_key": SECRET},
     "NATIVE_ATTEMPT_KEY must be 32 random bytes"),
    ({"oidc_native_client_id": "native",
      "native_attempt_key": base64.b64encode(b"k" * 16).decode()},
     "NATIVE_ATTEMPT_KEY must be 32 random bytes"),
    ({"oidc_native_client_id": "made-up-web-client", **{k: v for k, v in NATIVE.items()
                                                        if k == "native_attempt_key"}},
     "must differ from OIDC_CLIENT_ID"),
    ({"native_session_absolute_ttl_seconds": 3600, "native_session_idle_ttl_seconds": 7200},
     "NATIVE_SESSION_IDLE_TTL_SECONDS may not exceed"),
    ({"mobile_store_url_ios": "http://apps.example/app"}, "MOBILE_STORE_URL_IOS"),
    ({"mobile_blocked_updates": "ok-1, not ok"}, "MOBILE_BLOCKED_UPDATES"),
])
def test_native_settings_are_refused_by_name_never_by_value(overrides, message) -> None:
    with pytest.raises(ValidationError, match=message) as refused:
        Settings(**{**HOSTED, **overrides})
    assert SECRET not in str(refused.value)


def test_native_sign_in_is_on_with_its_client_and_key() -> None:
    settings = Settings(**{**HOSTED, **NATIVE})
    assert settings.native_sign_in()
    assert settings.native_attempt_key_bytes() == b"k" * 32
    assert "k" * 8 not in repr(settings)


def test_the_header_is_public_routes_policy_too() -> None:
    """The gate's exemptions are all routes that exist (a typo would exempt nothing)."""
    mounted = {path for _method, path in POLICY}
    assert set(EXEMPT) <= mounted
    # And every exact path the gate lets through is one this file tries with an old build.
    assert _ClientVersionGate.EXEMPT_PATHS <= set(EXEMPT)
    assert ("GET", "/api/client/config") in POLICY and POLICY[("GET", "/api/client/config")] \
        == PUBLIC


def test_the_edge_rate_limit_rule_covers_the_native_sign_in_routes() -> None:
    """SEC N8, auth-and-api.md 3.7: the unauthenticated native routes are limited per address at
    the edge by the same single rule as the web's sign-in (the app itself writes nothing for
    them and asks the provider nothing for a forged attempt: test_native_auth_postgres.py)."""
    from pathlib import Path

    runbook = (Path(__file__).parents[3] / "docs" / "runbooks" / "hosted-deployment.md").read_text(
        encoding="utf-8")
    rule = next(line for line in runbook.splitlines()
                if 'http.request.uri.path eq "/api/auth/login"' in line)
    assert 'starts_with(http.request.uri.path, "/api/auth/native/")' in rule
    assert '"/api/auth/callback"' in rule and "/api/auth/session" not in rule
