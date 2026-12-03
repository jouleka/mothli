"""Typed values crossing the hosted authentication boundary."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class LoginAttempt:
    issuer: str
    code_verifier: str
    nonce: str
    return_to: str


@dataclass(frozen=True, slots=True)
class IdentityClaims:
    issuer: str
    subject: str
    display_name: str
    email: str | None
    email_verified: bool
    # When the person last authenticated at the provider, as Unix seconds: the ID token's
    # ``auth_time`` (ADR 0047). None when the token has none: never its ``iat``.
    authenticated_at: int | None = None
    # ADR 0050: whether the token carried a real name (Apple sends one on the first authorization
    # only; ``display_name`` is then "Reader", which must never replace a name already kept), and
    # whether the address is Apple's private relay (the claim, or the relay's domain).
    name_given: bool = True
    is_private_email: bool = False


@dataclass(frozen=True, slots=True)
class Principal:
    owner_id: uuid.UUID
    session_id: uuid.UUID
    display_name: str
    email: str | None
    csrf_digest: bytes
    expires_at: datetime
    # Set while the reader has asked to delete their account (ADR 0041 part 8): the moment it
    # will be erased. Such a session may only keep the account or sign out.
    erase_after: datetime | None = None
    # ADR 0047: which client the session was issued to (``web`` for the browser cookie, ``ios`` or
    # ``android`` for a native bearer token), the external identity that signed it in, and when
    # that sign-in authenticated at the provider (None: not known, so never "recent").
    client_kind: str = "web"
    identity_id: uuid.UUID | None = None
    authenticated_at: datetime | None = None
