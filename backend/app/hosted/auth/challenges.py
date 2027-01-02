"""Deleting or restoring an account at the reader's emailed request (ADR 0055).

A reader whose only way of signing in is stopped, or lost, cannot reach "Delete my account" or
"Keep my account". The operator then acts for them, from the web container, proven by a code:

1. ``challenge``: a random code (``ABCD-EFGH``, 8 characters from 31 that cannot be misread) is
   emailed from the notices account to every deliverable address of the account's ways of signing
   in, with replies going to the operator's contact address. Only digests are kept: of the code,
   and of each address it went to; it lasts 72 hours.
2. The reader replies. The operator saves the reply as it arrived (the whole message, headers
   and all: "Download original" or "Show original") and gives it to ``confirm``, which accepts it
   only when:
   - the topmost ``Authentication-Results`` header, the one the operator's own mail provider
     added on receipt, names that provider (``--authserv-id``); any lower one can be written by
     the sender and is never read;
   - it says ``dmarc=pass`` for the From domain, and ``dkim=pass`` with a signing domain aligned
     with it (the same domain, or one is a subdomain of the other);
   - the From address is one of those the code went to;
   - the message quotes the code.
   A From line, or an inbound request alone, never counts.
3. Then exactly what the reader's own route does: ``account.delete_owner_account`` (the owed
   Polar cancel, the reader's jobs cancelled, the account marked) or ``restore_account``, each
   audited with ``reason_code`` ``operator``. The code is spent.

Five failed confirmations spend the code; a new challenge replaces an older one.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses

import psycopg

from app.hosted.auth.addresses import normalize_email
from app.hosted.mail import Mail

CHALLENGE_HOURS = 72
MAX_FAILURES = 5
MAX_ADDRESSES = 10
PURPOSES = ("delete", "restore")
# No 0/O, 1/I/L: a code read aloud or retyped is not misread.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_IN_TEXT = re.compile(r"(?<![A-Z0-9])([A-Z2-9]{4})[\s-]?([A-Z2-9]{4})(?![A-Z0-9])")


def new_code() -> str:
    letters = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"{letters[:4]}-{letters[4:]}"


def code_digest(code: str) -> bytes:
    return hashlib.sha256(re.sub(r"[^A-Z0-9]", "", code.upper()).encode("ascii")).digest()


def address_digest(address: str) -> bytes | None:
    normalized = normalize_email(address)
    return None if normalized is None else hashlib.sha256(normalized.encode("utf-8")).digest()


def challenge_mail(purpose: str, *, to: str, code: str, expires_at: datetime,
                   reply_to: str) -> Mail:
    """The challenge: what was asked, the code, what to do if it was not them. Nothing about the
    account (no name, books or ways), and no link."""
    until = expires_at.strftime("%d %b %Y %H:%M UTC")
    if purpose == "delete":
        subject = "Deleting your Mothli account"
        asked = "delete the Mothli account that signs in with this email address"
    else:
        subject = "Keeping your Mothli account"
        asked = ("keep the Mothli account that signs in with this email address, which is "
                 "waiting to be deleted")
    text = (f"Someone asked Mothli to {asked}.\n\n"
            f"If that was you, reply to this email and keep this code in your reply: {code}\n\n"
            f"If it wasn't you, ignore this email. Nothing changes unless you reply. The code "
            f"works until {until}.\n")
    return Mail(to=to, subject=subject, text=text, reply_to=reply_to)


# ---- the reply ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Reply:
    sender: str | None
    sender_digest: bytes | None
    code_digests: tuple[bytes, ...]
    problems: tuple[str, ...]


class MalformedResults(ValueError):
    """An ``Authentication-Results`` header that does not parse (an open quote or comment)."""


def _without_comments(text: str) -> str:
    """RFC 8601 (RFC 5322 CFWS): comments, nested, with quoted-pairs, removed; quoted strings
    kept whole, a ``(`` or ``;`` inside one included."""
    out: list[str] = []
    depth, quoted, index = 0, False, 0
    while index < len(text):
        char = text[index]
        if quoted:
            out.append(char)
            if char == "\\" and index + 1 < len(text):
                out.append(text[index + 1])
                index += 1
            elif char == '"':
                quoted = False
        elif depth:
            if char == "\\":
                index += 1
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    out.append(" ")
        elif char == "(":
            depth = 1
        elif char == ")":
            raise MalformedResults("a comment closes that was never opened")
        else:
            out.append(char)
            quoted = char == '"'
        index += 1
    if quoted or depth:
        raise MalformedResults("a quoted string or a comment is not closed")
    return "".join(out)


_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|=|;|[^\s=;"]+')


def _unquote(token: str) -> str:
    if token.startswith('"') and token.endswith('"') and len(token) >= 2:
        return re.sub(r"\\(.)", r"\1", token[1:-1])
    return token


def _results(header: str) -> tuple[str, list[dict[str, str]]]:
    """An ``Authentication-Results`` header (RFC 8601): its authserv-id and each method's result
    with its properties. Comments are removed and quoted strings kept whole, so a ``;`` or a
    ``(`` inside a value the sender chose (a quoted local part, say) never starts a result of
    its own. ``MalformedResults`` when it does not parse."""
    tokens = _TOKEN.findall(_without_comments(" ".join(str(header).split())))
    parts: list[list[str]] = [[]]
    for token in tokens:
        if token == ";":
            parts.append([])
        else:
            parts[-1].append(token)
    if not parts[0] or parts[0][0] in ("=", ";"):
        raise MalformedResults("no authserv-id")
    authserv = _unquote(parts[0][0]).lower()
    found = []
    for part in parts[1:]:
        if not part or part == ["none"]:
            continue
        if len(part) < 3 or part[1] != "=":
            raise MalformedResults("a result that is not method=result")
        entry = {"method": part[0].lower(), "result": _unquote(part[2]).lower()}
        index = 3
        while index < len(part):
            if index + 2 < len(part) and part[index + 1] == "=":
                entry.setdefault(part[index].lower(), _unquote(part[index + 2]).lower())
                index += 3
            else:
                index += 1
        found.append(entry)
    return authserv, found


def _aligned(signer: str, domain: str) -> bool:
    signer, domain = signer.rstrip(".").lower(), domain.rstrip(".").lower()
    return bool(signer) and (signer == domain or domain.endswith("." + signer)
                             or signer.endswith("." + domain))


def _text_of(message) -> str:
    parts = message.walk() if message.is_multipart() else [message]
    texts = []
    for part in parts:
        if part.get_content_maintype() != "text":
            continue
        try:
            texts.append(part.get_content())
        except (LookupError, ValueError):
            continue
    return "\n".join(texts)


def read_reply(raw: bytes, *, authserv_id: str) -> Reply:
    """What a saved reply proves (see the module): its sender, the codes it quotes (as digests)
    and, when it may not be trusted, why not, in words that name no address.

    Only the topmost ``Authentication-Results`` header is read, and it must carry the
    operator's own provider's authserv-id: a reply with no header from that provider on top is
    refused, and so is one where any other header also names that id (a sender's forgery that
    the provider did not remove). In it: exactly one DMARC result, ``pass``, for the From
    domain; at least one DKIM signature aligned with the From domain, and every aligned one
    ``pass``."""
    message = BytesParser(policy=policy.default).parsebytes(raw)
    problems: list[str] = []
    senders = getaddresses([str(value) for value in message.get_all("From", [])])
    sender = senders[0][1] if len(senders) == 1 and senders[0][1] else None
    if sender is None:
        problems.append("the reply has no single From address")
    domain = sender.rpartition("@")[2].lower().rstrip(".") if sender else ""
    expected = authserv_id.strip().lower()
    headers = [str(value) for value in message.get_all("Authentication-Results", [])]
    parsed = []
    for header in headers:
        try:
            parsed.append(_results(header))
        except MalformedResults:
            parsed.append(None)
    if not headers or parsed[0] is None or parsed[0][0] != expected:
        problems.append("its topmost Authentication-Results header was not added by "
                        f"{authserv_id} (save the reply from that mailbox, as it arrived)")
    elif any(entry is None or entry[0] == expected for entry in parsed[1:]):
        problems.append(f"another Authentication-Results header also names {authserv_id}: "
                        "not trusted")
    else:
        results = parsed[0][1]
        dmarc = [entry for entry in results if entry["method"] == "dmarc"]
        if len(dmarc) != 1 or dmarc[0]["result"] != "pass" \
                or dmarc[0].get("header.from", "").rstrip(".") != domain:
            problems.append("DMARC did not pass, once, for the From domain")
        aligned = []
        for entry in results:
            if entry["method"] != "dkim":
                continue
            signer = entry.get("header.d") or entry.get("header.i", "").rpartition("@")[2]
            if _aligned(signer, domain):
                aligned.append(entry)
        if not aligned or any(entry["result"] != "pass" for entry in aligned):
            problems.append("no DKIM signature aligned with the From domain passed, or one "
                            "failed")
    codes = {code_digest(first + second)
             for first, second in _CODE_IN_TEXT.findall(_text_of(message).upper())}
    if not codes:
        problems.append("the reply quotes no code")
    return Reply(sender=sender, sender_digest=None if sender is None else address_digest(sender),
                 code_digests=tuple(sorted(codes)), problems=tuple(problems))


# ---- the records ----------------------------------------------------------------------------------


class ChallengeRepository:
    """The challenge's records, mixed into the sign-in repository (its role reads every account's
    ways of signing in already)."""

    __slots__ = ()

    async def _connect(self) -> AbstractAsyncContextManager[psycopg.AsyncConnection]:  # pragma: no cover
        raise NotImplementedError

    async def account_state(self, *, owner_id: uuid.UUID) -> tuple[str, datetime | None] | None:
        """The account's status and, while it waits to be erased, when; None for no account."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT status, erase_after FROM public.users WHERE id = %s AND deleted_at IS NULL",
                (owner_id,))).fetchone()
        return None if row is None else (row[0], row[1])

    async def deliverable_addresses(self, *, owner_id: uuid.UUID,
                                    stopped: frozenset[str] = frozenset()
                                    ) -> tuple[list[str], int]:
        """The addresses that may decide for the account, once each (by canonical form), at
        most ten, and how many more there were: only the strong address of a settled way, one
        the account was made with or that was confirmed (ADR 0052), never a way still on
        probation, a link still waiting for "Welcome back", a weak address, or a way of a stopped
        method (``stopped`` connections). Whoever reads such a mailbox could already sign in by
        it; nobody else may delete or keep the account by mail."""
        from app.hosted.auth.addresses import connection_of
        from app.hosted.auth.probation import unconfirmed_for

        async with await self._connect() as conn:
            rows = await (await conn.execute(
                f"SELECT e.email, e.subject FROM public.external_identities AS e"
                f" WHERE e.owner_id = %s AND e.email IS NOT NULL AND e.email_verified"
                f" AND e.email_strength = 'strong' AND e.email_checked_at IS NOT NULL"
                f" AND NOT ({unconfirmed_for(self, 'e')}) ORDER BY e.linked_at, e.id",
                (owner_id,))).fetchall()
        found: dict[str, str] = {}
        for email, subject in rows:
            normalized = normalize_email(email)
            if normalized is not None and normalized not in found \
                    and connection_of(subject) not in stopped:
                found[normalized] = email
        addresses = list(found.values())
        return addresses[:MAX_ADDRESSES], max(0, len(addresses) - MAX_ADDRESSES)

    async def store_challenge(self, *, owner_id: uuid.UUID, purpose: str, digest: bytes,
                              sent_to: list[bytes], now: datetime) -> datetime:
        expires_at = now + timedelta(hours=CHALLENGE_HOURS)
        async with await self._connect() as conn:
            await conn.execute(
                "INSERT INTO public.account_challenges (owner_id, purpose, code_digest, sent_to,"
                " created_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (owner_id, purpose) DO UPDATE SET code_digest = excluded.code_digest,"
                " sent_to = excluded.sent_to, created_at = excluded.created_at,"
                " expires_at = excluded.expires_at, failures = 0",
                (owner_id, purpose, digest, sent_to, now, expires_at))
        return expires_at

    async def check_challenge(self, *, owner_id: uuid.UUID, purpose: str,
                              reply: Reply, now: datetime) -> str:
        """``ok`` (kept until ``spend_challenge``), or why not: ``none``, ``expired``, ``reply``
        (the reply's own checks failed), ``sender`` (not an address the code went to),
        ``code``; each failure counts, and the fifth spends the code."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT code_digest, sent_to, expires_at, failures FROM public.account_challenges"
                " WHERE owner_id = %s AND purpose = %s FOR UPDATE",
                (owner_id, purpose))).fetchone()
            if row is None:
                return "none"
            digest, sent_to, expires_at, failures = row
            if expires_at <= now:
                await conn.execute("DELETE FROM public.account_challenges WHERE owner_id = %s"
                                   " AND purpose = %s", (owner_id, purpose))
                return "expired"
            outcome = "ok"
            if reply.problems:
                outcome = "reply"
            elif reply.sender_digest is None or \
                    bytes(reply.sender_digest) not in {bytes(item) for item in sent_to}:
                outcome = "sender"
            elif not any(secrets.compare_digest(bytes(digest), candidate)
                         for candidate in reply.code_digests):
                outcome = "code"
            if outcome != "ok":
                if failures + 1 >= MAX_FAILURES:
                    await conn.execute("DELETE FROM public.account_challenges WHERE owner_id = %s"
                                       " AND purpose = %s", (owner_id, purpose))
                else:
                    await conn.execute("UPDATE public.account_challenges SET failures = %s"
                                       " WHERE owner_id = %s AND purpose = %s",
                                       (failures + 1, owner_id, purpose))
        return outcome

    async def spend_challenge(self, *, owner_id: uuid.UUID, purpose: str) -> None:
        async with await self._connect() as conn:
            await conn.execute("DELETE FROM public.account_challenges WHERE owner_id = %s"
                               " AND purpose = %s", (owner_id, purpose))
