"""Ways of signing in and what an address is worth (ADR 0050), without a database.

The break it catches: an address put in two forms that should be one, or one form that should be
two (a dot, a ``+tag``, ``googlemail.com``, a trailing dot, a look-alike domain folded onto a real
one); an address counted strong that is not (any domain through Google but Gmail, Gmail through
Apple, Apple's private relay, an unverified address, a provider Mothli does not accept); a claim
Apple sends as a string misread; a display name that is an email address; or SIGN_IN_METHODS
taking a name it does not know.
"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.hosted.auth.addresses import (
    NONE,
    STRONG,
    WEAK,
    connection_of,
    email_strength,
    is_private,
    is_true,
    method_of,
    method_open,
    normalize_email,
)
from app.hosted.auth.oidc import OIDCClient


@pytest.mark.parametrize(("address", "normalized"), [
    ("reader@gmail.com", "reader@gmail.com"),
    ("Reader@GMail.COM", "reader@gmail.com"),               # ASCII case, both sides
    ("  reader@gmail.com  ", "reader@gmail.com"),           # surrounding space
    ("first.last@gmail.com", "first.last@gmail.com"),       # dots are kept
    ("firstlast@gmail.com", "firstlast@gmail.com"),         # ...so this is another address
    ("reader+mothli@gmail.com", "reader+mothli@gmail.com"),  # a +tag is kept
    ("reader@googlemail.com", "reader@googlemail.com"),     # never folded onto gmail.com
    ("reader@gmail.com.", "reader@gmail.com."),             # a trailing dot is another string
    ("a@Bücher.de", "a@xn--bcher-kva.de"),                  # IDNA, lowercased
    ("a@XN--BCHER-KVA.de", "a@xn--bcher-kva.de"),           # already punycode: the same form
    ("a@Bücher.de", "a@xn--bcher-kva.de"),            # NFC first: decomposed u + umlaut
])
def test_an_address_has_one_canonical_form(address, normalized) -> None:
    assert normalize_email(address) == normalized


@pytest.mark.parametrize("address", [
    None, "", "   ", "no-at-sign", "two@@signs.com", "a@b@c.com", "@gmail.com", "reader@",
    "jö@gmail.com",                 # a local part that is not ASCII takes part in no match
    "a@straße.de",                  # IDNA 2003 would fold ß onto ss: refused, not folded
    "a@ＥＸＡＭＰＬＥ.com",           # full-width letters would fold onto ASCII: refused
    "a@xn--zz.com",                 # punycode that is not valid
    "a@x..com", "a@.x.com",         # empty labels
    "a b@gmail.com", "a@gm ail.com", "a\t@gmail.com", "a@gmail.com\x00",
    "x" * 320 + "@gmail.com",       # longer than any address
    # RFC 5322's quoted local parts, comments and domain literals: each would be a second form
    # of one mailbox, so none has a form.
    '"victim"@gmail.com', 'vic"tim@gmail.com', "victim(c)@gmail.com", "(c)victim@gmail.com",
    "victim@[127.0.0.1]", "victim@[IPv6:::1]", "vic\\tim@gmail.com", "a,b@gmail.com",
    "a;b@gmail.com", "a:b@gmail.com", "<victim>@gmail.com", "victim@gmail.com>",
    12,
])
def test_anything_without_one_form_has_none(address) -> None:
    assert normalize_email(address) is None


@pytest.mark.parametrize(("subject", "address", "verified", "private", "strength"), [
    # An emailed one-time code was just entered: the person reads that mailbox now.
    ("email|abc", "someone@company.example", True, False, STRONG),
    ("email|abc", "someone@company.example", False, False, NONE),
    # Google: authoritative for Gmail only.
    ("google-oauth2|1", "reader@gmail.com", True, False, STRONG),
    ("google-oauth2|1", "reader@googlemail.com", True, False, WEAK),
    ("google-oauth2|1", "reader@company.example", True, False, WEAK),
    ("google-oauth2|1", "reader@gmail.com", False, False, NONE),
    # Apple: its own iCloud mailboxes only; any other address it verified once is weak.
    ("apple|000.abc", "reader@icloud.com", True, False, STRONG),
    ("apple|000.abc", "reader@me.com", True, False, STRONG),
    ("apple|000.abc", "reader@mac.com", True, False, STRONG),
    ("apple|000.abc", "reader@gmail.com", True, False, WEAK),
    ("apple|000.abc", "reader@outlook.example", True, False, WEAK),
    ("apple|000.abc", "x7abc@privaterelay.appleid.com", True, True, NONE),
    ("apple|000.abc", "reader@icloud.com", True, True, NONE),
    ("apple|000.abc", "reader@icloud.com", False, False, NONE),
    # Any other connection is never strong (and is refused before resolution anyway).
    ("auth0|123", "reader@gmail.com", True, False, NONE),
    ("github|123", "reader@gmail.com", True, False, NONE),
    ("no-connection", "reader@gmail.com", True, False, NONE),
])
def test_what_an_address_is_worth_by_who_asserted_it(subject, address, verified, private,
                                                     strength) -> None:
    assert email_strength(subject, normalize_email(address), verified=verified,
                          private=private) == strength


@pytest.mark.parametrize("subject", ["google-oauth2|1", "email|abc"])
def test_a_quoted_or_commented_gmail_address_is_never_strong(subject) -> None:
    for address in ('"victim"@gmail.com', "victim(c)@gmail.com", "victim@[127.0.0.1]"):
        assert email_strength(subject, normalize_email(address), verified=True,
                              private=False) == NONE


def test_an_address_without_a_canonical_form_is_worth_nothing() -> None:
    assert email_strength("email|abc", None, verified=True, private=False) == NONE
    assert email_strength("email|abc", normalize_email("jö@gmail.com"), verified=True,
                          private=False) == NONE


@pytest.mark.parametrize(("value", "true"), [
    (True, True), ("true", True), (False, False), ("false", False), ("True", False),
    (1, False), ("1", False), (None, False),
])
def test_apples_string_or_boolean_claims(value, true) -> None:
    assert is_true(value) is true


def test_the_private_relay_is_known_by_the_claim_or_by_its_domain() -> None:
    assert is_private("reader@icloud.com", "true")
    assert is_private("reader@icloud.com", True)
    assert is_private("x7abc@PrivateRelay.AppleID.com", None)
    assert not is_private("reader@icloud.com", "false")
    assert not is_private(None, None)


@pytest.mark.parametrize(("subject", "connection", "method"), [
    ("google-oauth2|103547991597142817347", "google-oauth2", "google"),
    ("apple|001234.abcdef.1234", "apple", "apple"),
    ("email|5f1b2c3d", "email", "email"),
    ("auth0|5f1b2c3d", "auth0", None),
    ("google-oauth2|", None, None),
    ("|123", None, None),
    ("plain-subject", None, None),
])
def test_the_connection_and_method_of_a_subject(subject, connection, method) -> None:
    assert connection_of(subject) == connection
    assert method_of(subject) == method


def test_only_the_open_methods_are_accepted() -> None:
    assert method_open("google-oauth2|1", ("google",))
    assert not method_open("apple|1", ("google",))
    assert method_open("apple|1", ("google", "apple"))
    assert not method_open("auth0|1", ("google", "apple", "email"))
    assert not method_open("plain", ("google", "apple", "email"))


HOSTED = dict(_env_file=None, deployment_mode="hosted",
              hosted_auth_dsn="postgresql://unused.invalid/a",
              hosted_tenant_dsn="postgresql://unused.invalid/t",
              oidc_issuer="https://idp.example/", oidc_client_id="web",
              oidc_client_secret="not-a-real-secret",
              oidc_redirect_uri="https://reader.example/api/auth/callback",
              trusted_hosts="reader.example")


def test_sign_in_methods_default_to_google_and_are_shown_in_one_order() -> None:
    assert Settings(**HOSTED).sign_in_method_values() == ("google",)
    assert Settings(**HOSTED, sign_in_methods="email, apple,google").sign_in_method_values() == (
        "google", "apple", "email")


@pytest.mark.parametrize("value", ["", " , ", "google,password", "auth0", "Google"])
def test_sign_in_methods_refuse_a_name_they_do_not_know(value) -> None:
    with pytest.raises(ValueError, match="SIGN_IN_METHODS"):
        Settings(**HOSTED, sign_in_methods=value)


def _claims(**claims):
    client = OIDCClient(issuer="https://idp.example/", client_id="web",
                        client_secret="not-a-real-secret",
                        redirect_uri="https://reader.example/api/auth/callback",
                        scopes="openid profile email", signing_algorithms=("RS256",),
                        clock_skew_seconds=60, timeout_seconds=5)
    return client._identity_claims({"sub": "apple|001", "iat": 1_800_000_000, **claims})


def test_a_display_name_is_a_name_never_an_address_and_never_the_subject() -> None:
    named = _claims(name="Ada Reader", email="ada@icloud.com", email_verified="true")
    assert (named.display_name, named.name_given, named.email_verified) == ("Ada Reader", True, True)
    # Apple after the first authorization: no name. A provider may put an address in name.
    for claims in ({"email": "ada@icloud.com"}, {"name": "ada@icloud.com"},
                   {"name": "  ", "preferred_username": "ada@icloud.com"}, {}):
        found = _claims(**claims)
        assert (found.display_name, found.name_given) == ("Reader", False), claims
    assert _claims(preferred_username="ada").display_name == "ada"


def test_apple_claims_as_strings_and_the_relay() -> None:
    relay = _claims(email="x7abc@privaterelay.appleid.com", email_verified="true",
                    is_private_email="true")
    assert (relay.email_verified, relay.is_private_email) == (True, True)
    hidden_by_domain = _claims(email="x7abc@privaterelay.appleid.com", email_verified=True)
    assert hidden_by_domain.is_private_email
    shared = _claims(email="ada@icloud.com", email_verified="false", is_private_email="false")
    assert (shared.email_verified, shared.is_private_email) == (False, False)
