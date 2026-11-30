"""ADR 0047, R1: one OIDC client verifies web and native ID tokens, each against its own audience,
under the one configured issuer, and asks the provider for its keys again at most once a minute.

A signed stand-in provider; made-up identities. No database.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import RSAKey

from app.hosted.auth.oidc import JWKS_REFETCH_SECONDS, OIDCClient, OIDCError

TENANT = "https://tenant.example.auth0.test/"
CUSTOM = "https://login.example.test/"
WEB_ID = "web-client"
NATIVE_ID = "native-client"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
NONCE = "n" * 43
ATTEMPT_IAT = int(NOW.timestamp()) - 120


class Provider:
    """Discovery, a JWKS and a token endpoint for one issuer; counts every JWKS fetch."""

    def __init__(self, issuer: str = TENANT) -> None:
        self.issuer = issuer
        self.key = RSAKey.generate_key(auto_kid=True)
        self.jwks_fetches = 0
        self.discovery_fetches = 0
        # Set to an HTTP status to make that endpoint fail (an outage, or rate limiting).
        self.jwks_failure: int | None = None
        self.discovery_failure: int | None = None
        self.token_claims: dict = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            self.discovery_fetches += 1
            if self.discovery_failure:
                return httpx.Response(self.discovery_failure)
            base = str(request.url).split("/.well-known")[0]
            return httpx.Response(200, json={
                "issuer": self.issuer,
                "authorization_endpoint": base + "/authorize",
                "token_endpoint": base + "/oauth/token",
                "jwks_uri": base + "/.well-known/jwks.json",
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic"],
                "id_token_signing_alg_values_supported": ["RS256"],
            })
        if path == "/.well-known/jwks.json":
            self.jwks_fetches += 1
            if self.jwks_failure:
                return httpx.Response(self.jwks_failure)
            return httpx.Response(200, json={"keys": [self.key.as_dict()]})
        if path == "/oauth/token":
            return httpx.Response(200, json={"id_token": self.token(**self.token_claims),
                                             "token_type": "Bearer"})
        return httpx.Response(404)

    def token(self, key: RSAKey | None = None, **overrides) -> str:
        now = int(NOW.timestamp())
        claims = {"iss": self.issuer, "sub": "apple|made-up-1", "aud": NATIVE_ID,
                  "exp": now + 300, "iat": now - 10, "nonce": NONCE, "name": "Made Up"}
        claims.update(overrides)
        claims = {name: value for name, value in claims.items() if value is not None}
        signer = key or self.key
        return jwt.encode({"alg": "RS256", "kid": signer.kid}, claims, signer)


class Ticks:
    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value


def _client(provider: Provider, *, issuer: str = TENANT, ticks: Ticks | None = None) -> OIDCClient:
    return OIDCClient(
        issuer=issuer, client_id=WEB_ID, client_secret="not-a-real-secret",
        redirect_uri="https://reader.example/api/auth/callback", scopes="openid profile email",
        signing_algorithms=("RS256",), clock_skew_seconds=60, timeout_seconds=5,
        transport=httpx.MockTransport(provider.handle), monotonic=ticks or Ticks(),
    )


def _native(client: OIDCClient, token: str, *, audience: str = NATIVE_ID, nonce: str = NONCE,
            not_before: float = ATTEMPT_IAT, fresh: bool = False):
    return client.validate_id_token(token, audience=audience, nonce=nonce, now=NOW,
                                    not_before=not_before, fresh=fresh)


def test_a_native_token_is_verified_against_the_native_audience_and_the_web_issuer() -> None:
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            return await _native(client, provider.token(auth_time=int(NOW.timestamp()) - 30))
        finally:
            await client.close()

    claims = asyncio.run(run())
    assert (claims.issuer, claims.subject) == (TENANT, "apple|made-up-1")
    assert claims.authenticated_at == int(NOW.timestamp()) - 30


def test_without_auth_time_when_the_person_authenticated_is_unknown() -> None:
    """S1: Auth0 sends auth_time only when asked (max_age, prompt=login). A token without it
    proves nothing about when the person last authenticated; its iat (minted as freshly by a
    silent sign-in) never stands in."""
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            return [await _native(client, provider.token(auth_time=value))
                    for value in (None, "yesterday", True, int(NOW.timestamp()) + 3600)]
        finally:
            await client.close()

    assert [claims.authenticated_at for claims in asyncio.run(run())] == [None] * 4


@pytest.mark.parametrize(("auth_time", "accepted"), [
    (None, False),                          # no auth_time at all: refused, never iat
    (ATTEMPT_IAT - 3600, False),            # a silent sign-in: the old authentication
    (ATTEMPT_IAT - 61, False),              # just before the attempt, past the skew
    (ATTEMPT_IAT - 30, True),               # within the skew
    (ATTEMPT_IAT + 60, True),               # during the attempt
])
def test_a_step_up_needs_an_auth_time_from_within_the_attempt(auth_time, accepted) -> None:
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            return await _native(client, provider.token(auth_time=auth_time), fresh=True)
        finally:
            await client.close()

    if accepted:
        assert asyncio.run(run()).authenticated_at == auth_time
    else:
        with pytest.raises(OIDCError):
            asyncio.run(run())


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": WEB_ID},                      # a web token posted to the native sign-in
        {"aud": [NATIVE_ID, WEB_ID]},         # several audiences need azp = the native client
        {"aud": [NATIVE_ID, WEB_ID], "azp": WEB_ID},
        {"azp": WEB_ID},
        {"nonce": "m" * 43},                  # another attempt's nonce
        {"nonce": None},
        {"iat": ATTEMPT_IAT - 61},            # issued before the attempt began, past the skew
        {"iss": CUSTOM},                      # the other spelling of the same tenant
        {"iss": TENANT.rstrip("/")},
        {"exp": int(NOW.timestamp()) - 61},
        {"sub": None},
    ],
)
def test_a_native_token_that_fails_any_check_is_refused(overrides: dict) -> None:
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            await _native(client, provider.token(**overrides))
        finally:
            await client.close()

    with pytest.raises(OIDCError):
        asyncio.run(run())


def test_several_audiences_pass_with_azp_naming_the_native_client() -> None:
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            return await _native(client, provider.token(aud=[NATIVE_ID, "other"], azp=NATIVE_ID))
        finally:
            await client.close()

    assert asyncio.run(run()).subject == "apple|made-up-1"


def test_a_native_token_is_refused_at_the_web_callback() -> None:
    """The other direction: the web's code exchange checks the web client id, so a token issued
    to the native client cannot become a web session."""
    provider = Provider()
    provider.token_claims = {"aud": NATIVE_ID}

    async def run():
        client = _client(provider)
        try:
            return await client.exchange_and_validate(
                code="made-up-code", code_verifier="v" * 43, nonce=NONCE, now=NOW)
        finally:
            await client.close()

    with pytest.raises(OIDCError):
        asyncio.run(run())
    provider.token_claims = {"aud": WEB_ID}  # the web's own token still passes
    assert asyncio.run(run()).subject == "apple|made-up-1"


def test_a_custom_domain_issuer_is_refused_when_the_web_uses_the_tenant_domain() -> None:
    """SEC B8: there is one issuer string. A native app pointed at the other domain of the same
    Auth0 tenant gets tokens whose iss differs, and they are refused, never resolved to new
    identities under a second issuer."""
    provider = Provider(issuer=TENANT)

    async def run():
        client = _client(provider, issuer=TENANT)
        try:
            await _native(client, provider.token(iss=CUSTOM))
        finally:
            await client.close()

    with pytest.raises(OIDCError):
        asyncio.run(run())


def test_a_bad_signature_is_refused() -> None:
    provider = Provider()
    forged = provider.token()
    forged = forged[:-2] + ("AA" if not forged.endswith("AA") else "BB")

    async def run():
        client = _client(provider)
        try:
            await _native(client, forged)
        finally:
            await client.close()

    with pytest.raises(OIDCError):
        asyncio.run(run())


def test_unknown_keys_fetch_the_jwks_again_at_most_once_a_minute() -> None:
    """T10: a flood of tokens signed by keys the provider never published costs one JWKS fetch
    per minute, not one per token; a real rotation is still picked up after the minute."""
    provider = Provider()
    ticks = Ticks()
    stranger = RSAKey.generate_key(auto_kid=True)

    async def run():
        client = _client(provider, ticks=ticks)
        try:
            assert (await _native(client, provider.token())).subject  # first fetch
            assert provider.jwks_fetches == 1
            for _ in range(50):
                with pytest.raises(OIDCError):
                    await _native(client, provider.token(key=stranger))
            # Inside the first minute after the first fetch: no refetch at all.
            assert provider.jwks_fetches == 1
            ticks.value += JWKS_REFETCH_SECONDS
            for _ in range(50):
                with pytest.raises(OIDCError):
                    await _native(client, provider.token(key=stranger))
            assert provider.jwks_fetches == 2
            # The provider rotates to a new key: picked up once the window has passed.
            provider.key = RSAKey.generate_key(auto_kid=True)
            with pytest.raises(OIDCError):
                await _native(client, provider.token())
            ticks.value += JWKS_REFETCH_SECONDS
            assert (await _native(client, provider.token())).subject
            assert provider.jwks_fetches == 3
        finally:
            await client.close()

    asyncio.run(run())


def test_an_empty_audience_or_oversized_token_is_refused_before_any_request() -> None:
    provider = Provider()

    async def run():
        client = _client(provider)
        try:
            for token, audience in (("x" * (64 * 1024 + 1), NATIVE_ID), (provider.token(), "")):
                with pytest.raises(OIDCError):
                    await _native(client, token, audience=audience)
        finally:
            await client.close()

    asyncio.run(run())
    assert provider.jwks_fetches == 0


def test_a_failing_jwks_endpoint_is_asked_at_most_once_a_minute() -> None:
    """S2: while the provider's JWKS answer fails (an outage, or rate limiting), forged tokens
    are refused without asking it again; the window starts at every attempt, not only at a
    successful one."""
    provider = Provider()
    ticks = Ticks()
    stranger = RSAKey.generate_key(auto_kid=True)

    async def run():
        client = _client(provider, ticks=ticks)
        try:
            assert (await _native(client, provider.token())).subject   # fetch 1, healthy
            provider.jwks_failure = 429
            ticks.value += JWKS_REFETCH_SECONDS
            for _ in range(50):
                with pytest.raises(OIDCError):
                    await _native(client, provider.token(key=stranger))
            assert provider.jwks_fetches == 2                            # one failed refetch
            # A real token still verifies against the set held meanwhile.
            assert (await _native(client, provider.token())).subject
            assert provider.jwks_fetches == 2
        finally:
            await client.close()

    asyncio.run(run())


def test_with_no_keys_yet_a_failing_provider_is_asked_once_per_window() -> None:
    provider = Provider()
    provider.jwks_failure = 503
    ticks = Ticks()

    async def run():
        client = _client(provider, ticks=ticks)
        try:
            for _ in range(50):
                with pytest.raises(OIDCError):
                    await _native(client, provider.token())
            assert provider.jwks_fetches == 1
            ticks.value += JWKS_REFETCH_SECONDS
            provider.jwks_failure = None
            assert (await _native(client, provider.token())).subject
            assert provider.jwks_fetches == 2
        finally:
            await client.close()

    asyncio.run(run())


def test_a_failing_discovery_document_is_asked_once_per_window() -> None:
    provider = Provider()
    provider.discovery_failure = 500
    ticks = Ticks()

    async def run():
        client = _client(provider, ticks=ticks)
        try:
            for _ in range(50):
                with pytest.raises(OIDCError):
                    await _native(client, provider.token())
            assert (provider.discovery_fetches, provider.jwks_fetches) == (1, 0)
            ticks.value += JWKS_REFETCH_SECONDS
            provider.discovery_failure = None
            assert (await _native(client, provider.token())).subject
            assert provider.discovery_fetches == 2
        finally:
            await client.close()

    asyncio.run(run())
