"""ADR 0047: the stateless native sign-in attempt is signed, bound to its platform and intent, and
lasts 30 minutes. The break it catches: an attempt accepted after any change to it, with another
key, past its time, for the other platform, or for anything but a sign-in. No database."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.hosted.auth import native
from app.hosted.auth.native import ATTEMPT_SECONDS, sign_attempt, verify_attempt
from app.hosted.auth.tokens import new_token

KEY = b"k" * 32
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _verify(attempt: str, *, key: bytes = KEY, platform: str = "ios", now: datetime = NOW):
    return verify_attempt(key, attempt, platform=platform, now=now, skew_seconds=60)


def _encode(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def test_an_attempt_this_server_signed_is_accepted_for_30_minutes_on_its_platform() -> None:
    nonce = new_token()
    attempt = sign_attempt(KEY, nonce=nonce, platform="ios", now=NOW)
    found = _verify(attempt)
    assert found is not None and (found.nonce, found.platform, found.intent) == (
        nonce, "ios", "sign_in")
    assert found.exp - found.iat == ATTEMPT_SECONDS == 1800
    assert _verify(attempt, now=NOW + timedelta(minutes=29, seconds=59)) is not None
    assert _verify(attempt, now=NOW + timedelta(minutes=30)) is None
    assert _verify(attempt, platform="android") is None
    assert _verify(attempt, key=b"j" * 32) is None
    # Made in the future (a clock far off, or a forged time): refused past the skew.
    assert _verify(attempt, now=NOW - timedelta(minutes=2)) is None


def test_any_change_to_an_attempt_is_refused() -> None:
    attempt = sign_attempt(KEY, nonce=new_token(), platform="ios", now=NOW)
    encoded, mac = attempt.split(".")
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    changed = [
        {**payload, "platform": "android"},
        {**payload, "intent": "add_identity"},
        {**payload, "exp": payload["exp"] + 3600},
        {**payload, "nonce": new_token()},
        {**payload, "session_id": "00000000-0000-0000-0000-000000000000"},
        {**payload, "max_age": 0},          # a plain sign-in cannot be turned into a step-up
    ]
    for edited in changed:
        assert _verify(f"{_encode(edited)}.{mac}") is None
    flipped = mac[:-1] + ("A" if mac[-1] != "A" else "B")
    for forged in (f"{encoded}.{flipped}", f"{encoded}.", f".{mac}", encoded, f"{attempt}.x",
                   attempt + "=", " " + attempt, "x" * 2000):
        assert _verify(forged) is None


def _signed(payload: dict) -> str:
    """An attempt signed with the real key, as only this server could make it."""
    encoded = _encode(payload)
    mac = hmac.new(KEY, native._ATTEMPT_CONTEXT + encoded.encode(), hashlib.sha256).digest()
    return f"{encoded}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode()}"


@pytest.mark.parametrize("payload", [
    {"v": 2},
    {"intent": "add_identity"},
    {"iat": True},
    {"exp": "1"},
    {"nonce": "short"},
    {"extra": 1},
    {"max_age": 5},
    {"max_age": False},
])
def test_a_correctly_signed_attempt_with_a_wrong_shape_is_refused(payload) -> None:
    """Even signed with the real key, an attempt that is not a plain sign-in of the exact shape
    is refused: nothing in it is trusted beyond its shape."""
    iat = int(NOW.timestamp())
    base = {"v": 1, "nonce": new_token(), "platform": "ios", "intent": "sign_in",
            "session_id": None, "max_age": None, "iat": iat, "exp": iat + ATTEMPT_SECONDS}
    assert _verify(_signed(base)) is not None
    assert _verify(_signed({**base, **payload})) is None


def test_a_step_up_attempt_says_so_and_a_plain_one_does_not() -> None:
    plain = _verify(sign_attempt(KEY, nonce=new_token(), platform="ios", now=NOW))
    step_up = _verify(sign_attempt(KEY, nonce=new_token(), platform="ios", now=NOW, max_age=0))
    assert (plain.max_age, step_up.max_age) == (None, 0)
