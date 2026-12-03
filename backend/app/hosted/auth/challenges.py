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
   Paddle cancel, the reader's jobs cancelled, the account marked) or ``restore_account``, each
   audited with ``reason_code`` ``operator``. The code is spent.

Five failed confirmations spend the code; a new challenge replaces an older one.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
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
_COMMENT = re.compile(r"\([^()]*\)")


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


def _results(header: str) -> tuple[str, list[dict[str, str]]]:
    """An ``Authentication-Results`` header (RFC 8601): its authserv-id and each method's result
    with its properties, comments removed."""
    text = " ".join(str(header).split())
    while _COMMENT.search(text):
        text = _COMMENT.sub(" ", text)
    parts = [part.strip() for part in text.split(";")]
    head = parts[0].split() if parts else []
    authserv = head[0].lower() if head else ""
    found = []
    for part in parts[1:]:
        words = part.split()
        if not words or "=" not in words[0]:
            continue
        method, _eq, result = words[0].partition("=")
        entry = {"method": method.lower(), "result": result.lower()}
        for word in words[1:]:
            key, eq, value = word.partition("=")
            if eq:
                entry[key.lower()] = value.strip('"').lower()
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
    and, when it may not be trusted, why not, in words that name no address."""
    message = BytesParser(policy=policy.default).parsebytes(raw)
    problems: list[str] = []
    senders = getaddresses([str(value) for value in message.get_all("From", [])])
    sender = senders[0][1] if len(senders) == 1 and senders[0][1] else None
    if sender is None:
        problems.append("the reply has no single From address")
    domain = sender.rpartition("@")[2].lower() if sender else ""
    headers = message.get_all("Authentication-Results", [])
    if not headers:
        problems.append("the reply has no Authentication-Results header")
    else:
        authserv, results = _results(headers[0])
        if authserv != authserv_id.strip().lower():
            problems.append("its topmost Authentication-Results header was not added by "
                            f"{authserv_id} (save the reply from that mailbox, as it arrived)")
        else:
            dmarc = [entry for entry in results if entry["method"] == "dmarc"]
            if not any(entry["result"] == "pass" and entry.get("header.from") == domain
                       for entry in dmarc):
                problems.append("DMARC did not pass for the From domain")
            dkim = [entry for entry in results if entry["method"] == "dkim"]
            signers = [entry.get("header.d") or entry.get("header.i", "").rpartition("@")[2]
                       for entry in dkim if entry["result"] == "pass"]
            if not any(_aligned(signer, domain) for signer in signers):
                problems.append("no DKIM signature that passed is aligned with the From domain")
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

    async def _connect(self) -> psycopg.AsyncConnection:  # pragma: no cover - provided by the host
        raise NotImplementedError

    async def account_state(self, *, owner_id: uuid.UUID) -> tuple[str, datetime | None] | None:
        """The account's status and, while it waits to be erased, when; None for no account."""
        async with await self._connect() as conn:
            row = await (await conn.execute(
                "SELECT status, erase_after FROM public.users WHERE id = %s AND deleted_at IS NULL",
                (owner_id,))).fetchone()
        return None if row is None else (row[0], row[1])

    async def deliverable_addresses(self, *, owner_id: uuid.UUID) -> list[str]:
        """Every address a way of signing in of the account proved, once each (by its canonical
        form), at most ten."""
        async with await self._connect() as conn:
            rows = await (await conn.execute(
                "SELECT email FROM public.external_identities WHERE owner_id = %s"
                " AND email IS NOT NULL AND email_verified ORDER BY linked_at, id",
                (owner_id,))).fetchall()
        found: dict[str, str] = {}
        for (email,) in rows:
            normalized = normalize_email(email)
            if normalized is not None and normalized not in found:
                found[normalized] = email
        return list(found.values())[:MAX_ADDRESSES]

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
