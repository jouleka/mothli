"""Strict OIDC Authorization Code + PKCE client for the hosted browser flow.

The same client also verifies ID tokens that a native app obtained itself (ADR 0047): one
configured issuer, one cached discovery document and JWKS, and the audience passed in by the
caller, so the web callback checks the web client id and the native sign-in the native one.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from app.hosted.auth.addresses import is_private, is_true, looks_like_address
from app.hosted.auth.models import IdentityClaims

_MAX_DOCUMENT_BYTES = 1024 * 1024
_MAX_ID_TOKEN_BYTES = 64 * 1024
# The provider's discovery document and JWKS are each fetched at most once in this many seconds,
# whether the last attempt succeeded or failed: a token signed by a key the cached JWKS lacks (key
# rotation) fetches it again only once the window has passed, and while the provider fails, no
# request in between asks it again (the request is refused instead). So a stream of forged tokens
# can never become a stream of requests to the provider, healthy or not (ADR 0047, threat T10).
JWKS_REFETCH_SECONDS = 60.0


class OIDCError(RuntimeError):
    """A deliberately detail-free public authentication failure."""


@dataclass(frozen=True, slots=True)
class OIDCMetadata:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    signing_algorithms: frozenset[str]


class OIDCClient:
    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: str,
        signing_algorithms: tuple[str, ...],
        clock_skew_seconds: int,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
        jwks_refetch_seconds: float = JWKS_REFETCH_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.issuer = issuer
        self.client_id = client_id
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.scopes = scopes
        self.signing_algorithms = signing_algorithms
        self.clock_skew_seconds = clock_skew_seconds
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )
        self._metadata: OIDCMetadata | None = None
        self._jwks: KeySet | None = None
        self._jwks_attempted_at: float | None = None
        self._metadata_attempted_at: float | None = None
        self._jwks_refetch_seconds = jwks_refetch_seconds
        self._monotonic = monotonic
        self._metadata_lock = asyncio.Lock()
        self._jwks_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._http.aclose()

    async def metadata(self) -> OIDCMetadata:
        if self._metadata is not None:
            return self._metadata
        async with self._metadata_lock:
            if self._metadata is not None:
                return self._metadata
            if self._recently(self._metadata_attempted_at):
                raise OIDCError("OIDC discovery failed")
            self._metadata_attempted_at = self._monotonic()
            # OpenID Connect Discovery 1.0 section 4: drop one trailing slash before the
            # well-known path; the issuer comparisons below stay exact.
            document = await self._get_json(
                self.issuer.removesuffix("/") + "/.well-known/openid-configuration"
            )
            if document.get("issuer") != self.issuer:
                raise OIDCError("OIDC discovery failed")
            endpoints = {}
            for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
                value = document.get(name)
                if not isinstance(value, str) or not self._is_https_url(value):
                    raise OIDCError("OIDC discovery failed")
                endpoints[name] = value
            methods = document.get("token_endpoint_auth_methods_supported")
            if methods is not None and (
                not isinstance(methods, list) or "client_secret_basic" not in methods
            ):
                raise OIDCError("OIDC discovery failed")
            challenge_methods = document.get("code_challenge_methods_supported")
            if not isinstance(challenge_methods, list) or "S256" not in challenge_methods:
                raise OIDCError("OIDC discovery failed")
            response_types = document.get("response_types_supported")
            if not isinstance(response_types, list) or "code" not in response_types:
                raise OIDCError("OIDC discovery failed")
            advertised = document.get("id_token_signing_alg_values_supported")
            if not isinstance(advertised, list):
                raise OIDCError("OIDC discovery failed")
            algorithms = frozenset(self.signing_algorithms).intersection(
                value for value in advertised if isinstance(value, str)
            )
            if not algorithms or "none" in {value.lower() for value in algorithms}:
                raise OIDCError("OIDC discovery failed")
            self._metadata = OIDCMetadata(
                issuer=self.issuer,
                signing_algorithms=algorithms,
                **endpoints,
            )
            return self._metadata

    async def authorization_url(
        self,
        *,
        state: str,
        nonce: str,
        code_challenge: str,
        connection: str | None = None,
        max_age: int | None = None,
        login_hint: str | None = None,
    ) -> str:
        """The provider's authorization address. With ``connection`` (ADR 0050: a method the
        reader chose on Mothli's own sign-in screen, mapped by the server's allow-list) the
        provider goes straight to that connection; without it, its own page, as before. With
        ``max_age`` (ADR 0051: ``0`` for a fresh sign-in) the provider must authenticate the
        person again and say when in ``auth_time``."""
        metadata = await self.metadata()
        parameters = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": self.scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if connection is not None:
            parameters["connection"] = connection
        if max_age is not None:
            parameters["max_age"] = str(max_age)
        if login_hint is not None:
            # ADR 0054: confirming by a fresh emailed code, to the address the person's own
            # token carried.
            parameters["login_hint"] = login_hint
        query = urlencode(parameters)
        separator = "&" if urlsplit(metadata.authorization_endpoint).query else "?"
        return metadata.authorization_endpoint + separator + query

    async def exchange_and_validate(
        self,
        *,
        code: str,
        code_verifier: str,
        nonce: str,
        now: datetime,
        fresh_since: float | None = None,
    ) -> IdentityClaims:
        """Exchange the callback's code and verify its ID token. With ``fresh_since`` (ADR 0051:
        the Unix time a fresh sign-in was asked for with ``max_age=0``) the token must carry an
        ``auth_time`` no earlier than that, less the clock skew; a token without one is
        refused."""
        if not code or len(code) > 4096:
            raise OIDCError("OIDC callback failed")
        metadata = await self.metadata()
        try:
            response = await self._http.post(
                metadata.token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "code_verifier": code_verifier,
                },
                auth=(self.client_id, self._client_secret),
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise OIDCError("OIDC callback failed") from exc
        if response.status_code != 200:
            raise OIDCError("OIDC callback failed")
        token_response = self._response_json(response)
        id_token = token_response.get("id_token")
        if not isinstance(id_token, str) or len(id_token) > _MAX_ID_TOKEN_BYTES:
            raise OIDCError("OIDC callback failed")
        claims = await self._decode_id_token(id_token, metadata)
        self._validate_claims(claims, audience=self.client_id, nonce=nonce, now=now)
        identity = self._identity_claims(claims)
        if fresh_since is not None and (
            identity.authenticated_at is None
            or identity.authenticated_at < fresh_since - self.clock_skew_seconds
        ):
            raise OIDCError("OIDC callback failed")
        return identity

    async def validate_id_token(
        self,
        id_token: str,
        *,
        audience: str,
        nonce: str,
        now: datetime,
        not_before: float,
        fresh: bool = False,
    ) -> IdentityClaims:
        """Verify an ID token this server did not exchange for itself (ADR 0047): a native app's,
        obtained with its own public client. Every check of the web callback applies, against
        this client's one configured issuer and the ``audience`` given (the native client id);
        the token must also have been issued no earlier than ``not_before`` (the Unix time the
        app's signed attempt was made) less the clock skew, so a token minted before the attempt
        cannot be used with it. With ``fresh`` (a step-up: the app asked the provider for
        ``max_age=0``), the token must also carry ``auth_time`` no earlier than ``not_before``
        less the skew: a person who authenticated during this attempt, never a silent sign-in;
        a token without ``auth_time`` is refused. Raises ``OIDCError`` with no detail."""
        if not audience or not isinstance(id_token, str) or not id_token \
                or len(id_token) > _MAX_ID_TOKEN_BYTES:
            raise OIDCError("OIDC token refused")
        metadata = await self.metadata()
        claims = await self._decode_id_token(id_token, metadata)
        self._validate_claims(claims, audience=audience, nonce=nonce, now=now)
        if claims["iat"] < not_before - self.clock_skew_seconds:
            raise OIDCError("OIDC token refused")
        identity = self._identity_claims(claims)
        if fresh and (identity.authenticated_at is None
                      or identity.authenticated_at < not_before - self.clock_skew_seconds):
            raise OIDCError("OIDC token refused")
        return identity

    async def _decode_id_token(
        self, id_token: str, metadata: OIDCMetadata
    ) -> dict[str, Any]:
        key_set = await self._key_set(metadata.jwks_uri, refresh=False)
        try:
            token = jwt.decode(id_token, key_set, algorithms=metadata.signing_algorithms)
        except JoseError:
            # Perhaps a rotated key: fetch the JWKS again, at most once per throttle window
            # (otherwise the set already held, possibly just refreshed by another request).
            key_set = await self._key_set(metadata.jwks_uri, refresh=True)
            try:
                token = jwt.decode(id_token, key_set, algorithms=metadata.signing_algorithms)
            except JoseError as exc:
                raise OIDCError("OIDC callback failed") from exc
        if not isinstance(token.claims, dict):
            raise OIDCError("OIDC callback failed")
        return token.claims

    def _validate_claims(
        self, claims: dict[str, Any], *, audience: str, nonce: str, now: datetime
    ) -> None:
        required = ("iss", "sub", "aud", "exp", "iat", "nonce")
        if any(name not in claims for name in required):
            raise OIDCError("OIDC callback failed")
        if claims["iss"] != self.issuer:
            raise OIDCError("OIDC callback failed")
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject or len(subject) > 255:
            raise OIDCError("OIDC callback failed")
        claimed = claims["aud"]
        if isinstance(claimed, str):
            audiences = [claimed]
        elif isinstance(claimed, list) and all(isinstance(item, str) for item in claimed):
            audiences = claimed
        else:
            raise OIDCError("OIDC callback failed")
        if audience not in audiences:
            raise OIDCError("OIDC callback failed")
        authorized_party = claims.get("azp")
        if (len(audiences) > 1 or authorized_party is not None) and authorized_party != audience:
            raise OIDCError("OIDC callback failed")
        if not isinstance(claims["nonce"], str) or not secrets.compare_digest(
            claims["nonce"], nonce
        ):
            raise OIDCError("OIDC callback failed")
        timestamp = now.timestamp()
        expiry = claims["exp"]
        issued = claims["iat"]
        not_before = claims.get("nbf")
        if isinstance(expiry, bool) or not isinstance(expiry, (int, float)):
            raise OIDCError("OIDC callback failed")
        if isinstance(issued, bool) or not isinstance(issued, (int, float)):
            raise OIDCError("OIDC callback failed")
        if expiry <= timestamp - self.clock_skew_seconds:
            raise OIDCError("OIDC callback failed")
        if issued > timestamp + self.clock_skew_seconds:
            raise OIDCError("OIDC callback failed")
        if not_before is not None and (
            isinstance(not_before, bool)
            or not isinstance(not_before, (int, float))
            or not_before > timestamp + self.clock_skew_seconds
        ):
            raise OIDCError("OIDC callback failed")

    def _identity_claims(self, claims: dict[str, Any]) -> IdentityClaims:
        email_value = claims.get("email")
        email = email_value.strip() if isinstance(email_value, str) else None
        if email is not None and (not email or len(email) > 320 or any(ord(ch) < 32 for ch in email)):
            email = None
        # ADR 0050: the name the token gives, never an email address (a provider may put one in
        # name), else "Reader"; never the subject either.
        given = next(
            (
                cleaned
                for value in (claims.get("name"), claims.get("preferred_username"))
                if isinstance(value, str)
                and (cleaned := "".join(ch for ch in value.strip() if ord(ch) >= 32)[:200])
                and not looks_like_address(cleaned)
            ),
            None,
        )
        display = given or "Reader"
        # OIDC Core 2: auth_time is when the person authenticated. Auth0 includes it only when the
        # authorization asked for max_age or prompt=login. Absent or malformed (never refused here,
        # so the web callback behaves as before) it is unknown: never the token's iat, which a
        # silent sign-in mints as freshly as a real one.
        auth_time = claims.get("auth_time")
        if isinstance(auth_time, bool) or not isinstance(auth_time, (int, float)) \
                or auth_time > claims["iat"] + self.clock_skew_seconds:
            auth_time = None
        return IdentityClaims(
            issuer=self.issuer,
            subject=claims["sub"],
            display_name=display,
            email=email,
            # Apple may send these as the strings "true" and "false" (ADR 0050).
            email_verified=is_true(claims.get("email_verified")),
            authenticated_at=None if auth_time is None else int(auth_time),
            name_given=given is not None,
            is_private_email=is_private(email, claims.get("is_private_email")),
        )

    async def _key_set(self, uri: str, *, refresh: bool) -> KeySet:
        if self._jwks is not None and not refresh:
            return self._jwks
        async with self._jwks_lock:
            if self._jwks is not None and not refresh:
                return self._jwks
            if self._recently(self._jwks_attempted_at):
                # Fetched (or tried) within the window: the set held, possibly just refreshed by
                # another request, or a refusal while there is none.
                if self._jwks is None:
                    raise OIDCError("OIDC key discovery failed")
                return self._jwks
            # Stamped before the request, so a failing provider is asked once per window too.
            self._jwks_attempted_at = self._monotonic()
            document = await self._get_json(uri)
            keys = document.get("keys")
            if not isinstance(keys, list) or not keys or len(keys) > 20:
                raise OIDCError("OIDC key discovery failed")
            try:
                self._jwks = KeySet.import_key_set(document)
            except (TypeError, ValueError) as exc:
                raise OIDCError("OIDC key discovery failed") from exc
            return self._jwks

    def _recently(self, attempted_at: float | None) -> bool:
        return (attempted_at is not None
                and self._monotonic() - attempted_at < self._jwks_refetch_seconds)

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = await self._http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise OIDCError("OIDC discovery failed") from exc
        if response.status_code != 200:
            raise OIDCError("OIDC discovery failed")
        return self._response_json(response)

    @staticmethod
    def _response_json(response: httpx.Response) -> dict[str, Any]:
        if len(response.content) > _MAX_DOCUMENT_BYTES:
            raise OIDCError("OIDC response was invalid")
        try:
            value = response.json()
        except ValueError as exc:
            raise OIDCError("OIDC response was invalid") from exc
        if not isinstance(value, dict):
            raise OIDCError("OIDC response was invalid")
        return value

    @staticmethod
    def _is_https_url(value: str) -> bool:
        parsed = urlsplit(value)
        return bool(
            parsed.scheme == "https"
            and parsed.hostname
            and not parsed.username
            and not parsed.password
            and not parsed.fragment
        )
