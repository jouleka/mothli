"""The sign-in answers the apps read, described for the OpenAPI document they generate their types
from (``scripts/export_openapi.py``). Documentation only: the routes build their answers
themselves (``native.py``, ``api.py``), and these models are never used to check them; the tests
check the answers against the same field names.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class Linked(BaseModel):
    """What "Welcome back" shows (ADR 0054), and nothing else of the account."""

    identity_id: str
    method: str | None
    email_hint: str | None
    account_created_at: str | None
    books: int | None
    conversations: int | None
    other_methods: list[str]
    devices: int


class SessionUser(BaseModel):
    id: str
    display_name: str
    email: str | None


class NativeSession(BaseModel):
    """A native session (ADR 0047). One made by an automatic link waits for "Welcome back":
    ``entry`` is ``pending``, ``linked`` says what to show, and there is no ``user`` until the
    person says "Yes, that's mine" (then read ``GET /api/auth/session``)."""

    token: str
    expires_at: str
    idle_ttl_seconds: int
    user: SessionUser | None = None
    entry: Literal["pending"] | None = None
    linked: Linked | None = None


class PendingEntry(BaseModel):
    """``GET /api/auth/session`` for a session waiting for "Welcome back" (ADR 0054)."""

    entry: Literal["pending"]
    expires_at: str
    linked: Linked


class SessionAnswer(BaseModel):
    """``GET /api/auth/session``: for a session waiting for "Welcome back" only ``entry``
    (``pending``), ``expires_at`` and ``linked``; for an entered one ``entry`` is null and the
    rest of the session follows (its other fields are not described here)."""

    model_config = ConfigDict(extra="allow")

    entry: Literal["pending"] | None
    expires_at: str
    linked: Linked | None = None
    user: SessionUser | None = None


class SignInRefusalDetail(BaseModel):
    """Every refusal of a native sign-in or create, by ``code``:

    - ``identity_unknown`` (409): ``provider``, ``create_ticket``, and ``hint`` (a masked
      address) when an account may already exist;
    - ``confirm_email`` (409): ``provider``, ``email_hint``, ``email``, ``confirm_ticket``;
    - ``confirm_expired`` (409): the confirm ticket presented is unknown, spent, expired or of
      another install; start again;
    - ``identity_known`` (409, create): the identity belongs to an account by now; sign in again;
    - ``account_deleting`` (403): ``email_hint``, ``erase_after``;
    - ``method_closed`` (403): ``reason``;
    - ``sign_in_failed`` (401)."""

    code: str
    provider: str | None = None
    create_ticket: str | None = None
    hint: str | None = None
    email_hint: str | None = None
    email: str | None = None
    confirm_ticket: str | None = None
    erase_after: str | None = None
    reason: str | None = None


class SignInRefusal(BaseModel):
    detail: SignInRefusalDetail


NATIVE_RESPONSES = {
    200: {"model": NativeSession},
    401: {"model": SignInRefusal},
    403: {"model": SignInRefusal},
    409: {"model": SignInRefusal},
}
