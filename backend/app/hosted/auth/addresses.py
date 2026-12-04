"""Sign-in methods and email addresses (ADR 0050): which ways of signing in a server accepts, and
what an identity's email address is worth.

Pure functions, no I/O. They are the one place these rules live, so the web callback, native
sign-in, the recording of each identity's address at every sign-in, and (later) the matching of
addresses all agree.

**Methods.** A method is the reader-facing name of a sign-in service, and maps to one connection
at the sign-in provider; the connection is the prefix of the identity's ``sub``
(``google-oauth2|...``). Only the methods in ``SIGN_IN_METHODS`` are accepted; an ID token from
any other connection (the provider's username-and-password database, ``auth0|``, included) is
refused before the identity is looked up.

**Strength.** An address is ``strong`` when the person signing in can read that mailbox now, as
far as Mothli can tell; ``weak`` when it was verified once but could have changed hands since;
``none`` when it is missing, unverified, private (Apple's relay) or cannot be normalised. Nothing
links accounts on it yet: it is recorded, so that a later step can.

**Normalisation** fails closed: anything it cannot put in one canonical form gives ``None``, which
takes part in no match.
"""

from __future__ import annotations

import unicodedata

# Method -> connection at the sign-in provider. The connection names are the provider's; the
# method names are what /api/auth/login?method= and the apps use.
METHOD_CONNECTIONS: dict[str, str] = {
    "google": "google-oauth2",
    "apple": "apple",
    "email": "email",
}
CONNECTION_METHODS = {connection: method for method, connection in METHOD_CONNECTIONS.items()}
# ADR 0053: the states of a method in which an account's existing identities still sign in and
# step up (open, closed to new readers, preview for a preview account).
STEP_UP_STATES = ("open", "existing_only", "preview")

STRONG, WEAK, NONE = "strong", "weak", "none"
STRENGTHS = (STRONG, WEAK, NONE)

# The domains whose mailbox is the provider's own account. Gmail usernames are never reissued; an
# iCloud address belongs to the Apple Account that holds it. googlemail.com is deliberately not
# here (no statement makes it authoritative), and neither is any company domain.
_GOOGLE_STRONG_DOMAINS = frozenset({"gmail.com"})
_APPLE_STRONG_DOMAINS = frozenset({"icloud.com", "me.com", "mac.com"})
APPLE_RELAY_DOMAIN = "privaterelay.appleid.com"
_MAX_ADDRESS = 320


def connection_of(subject: str) -> str | None:
    """The connection an identity's ``sub`` names (``google-oauth2|123`` -> ``google-oauth2``), or
    None when it names none."""
    head, separator, rest = subject.partition("|")
    return head if separator and head and rest else None


def method_of(subject: str) -> str | None:
    """The method an identity's ``sub`` belongs to, or None for any other connection."""
    connection = connection_of(subject)
    return None if connection is None else CONNECTION_METHODS.get(connection)


def method_open(subject: str, open_methods: tuple[str, ...]) -> bool:
    """Whether an identity's connection is one of the open methods (``SIGN_IN_METHODS``): a
    ``sub`` that names no known connection is never open."""
    method = method_of(subject)
    return method is not None and method in open_methods


def is_true(value: object) -> bool:
    """A claim that Apple may send as a boolean or as a string: only ``True`` or ``"true"``."""
    return value is True or value == "true"


# RFC 5322 specials: never part of an address Mothli gives a form to.
_SPECIALS = frozenset('"()[]\\,;:<>')


def normalize_email(address: str | None) -> str | None:
    """The canonical form of an address, or None when it has none.

    Unicode NFC; the domain lowercased and converted to IDNA (punycode); the local part lowercased
    when it is ASCII, else no form at all. Nothing else is folded: no dots removed, no ``+tag``
    stripped, ``googlemail.com`` is not ``gmail.com``, and a trailing dot is kept (so it matches
    nothing without one)."""
    if not isinstance(address, str):
        return None
    value = unicodedata.normalize("NFC", address.strip())
    if not value or len(value) > _MAX_ADDRESS or value.count("@") != 1:
        return None
    if any(ord(ch) < 33 or ord(ch) == 127 or ch.isspace() for ch in value):
        return None
    # Quoted local parts, comments and domain literals (``"x"@``, ``x(c)@``, ``x@[127.0.0.1]``)
    # would each be a second form of one mailbox: such an address has no form at all.
    if any(ch in _SPECIALS for ch in value):
        return None
    local, domain = value.split("@")
    if not local or not domain or not local.isascii():
        return None
    lowered = domain.lower()
    try:
        ascii_domain = lowered.encode("idna").decode("ascii")
        # Python's codec is IDNA 2003, which maps some characters onto others (ß to ss, final
        # sigma, full-width letters); a domain that does not come back as itself is refused
        # rather than folded. One already in punycode comes back as its Unicode form.
        unicode_form = lowered.encode("ascii").decode("idna") if lowered.isascii() else lowered
        if ascii_domain.encode("ascii").decode("idna") != unicode_form:
            return None
    except UnicodeError:
        return None
    # The IDNA codec already refuses an empty label (``x..com``, ``.x.com``); kept so that a
    # change of codec can never let one through.
    if not ascii_domain or ".." in ascii_domain or ascii_domain.startswith("."):
        return None
    return f"{local.lower()}@{ascii_domain}"


def is_private(address: str | None, private_claim: object) -> bool:
    """Whether an address is Apple's private relay: the token says so, or its domain does."""
    if is_true(private_claim):
        return True
    normalized = normalize_email(address)
    return normalized is not None and normalized.rsplit("@", 1)[1] == APPLE_RELAY_DOMAIN


def email_strength(subject: str, normalized: str | None, *, verified: bool,
                   private: bool) -> str:
    """How much an identity's address proves, by the connection that asserted it.

    ``email|`` (an emailed one-time code just entered): strong when verified. ``google-oauth2|``:
    strong only for a verified ``gmail.com`` address, weak for any other verified address.
    ``apple|``: strong only for a verified, not private iCloud address (``icloud.com``,
    ``me.com``, ``mac.com``), weak for any other verified address (Apple verified it once, which
    says nothing about who reads it now). Any other connection, and any missing, unverified,
    private or unnormalisable address: none."""
    if normalized is None or not verified or private:
        return NONE
    domain = normalized.rsplit("@", 1)[1]
    connection = connection_of(subject)
    if connection == "email":
        return STRONG
    if connection == "google-oauth2":
        return STRONG if domain in _GOOGLE_STRONG_DOMAINS else WEAK
    if connection == "apple":
        return STRONG if domain in _APPLE_STRONG_DOMAINS else WEAK
    return NONE


def looks_like_address(value: str) -> bool:
    """Whether a would-be display name is an email address (never shown as a name)."""
    return "@" in value
