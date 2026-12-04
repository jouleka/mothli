"""Mothli's own security mail: the one interface every sender of it goes through (ADR 0055).

Mothli sends little mail of its own, all of it about an account's security, from the notices
mail account (never the account that sends sign-in codes: see ADR 0050): the operator's challenge
before deleting or restoring an account at the reader's request, and the courtesy email that a
way of signing in was added. The in-app notice is the primary channel; mail is a courtesy and may
fail without changing anything else.

``notice_mailer(settings)`` is the sender for this process: ``ResendMailer`` with the notices
account's two settings (ADR 0056), else ``NoMailer``, which sends nothing and says so
(``MailUnavailable``). Tests use a ``RecordingMailer``, or ``ResendMailer`` with a stand-in
transport, so no test reaches the network. Nothing here logs an address, a subject or a body.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import httpx

RESEND_URL = "https://api.resend.com/emails"
SEND_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    text: str
    reply_to: str | None = None


class MailUnavailable(RuntimeError):
    """No mail can be sent from here (no notices account configured), or the provider refused or
    could not be reached. The message names the cause, never an address."""


class Mailer(Protocol):
    def send(self, mail: Mail) -> None: ...


class NoMailer:
    """The sender while no notices account is configured: sends nothing."""

    def send(self, mail: Mail) -> None:
        raise MailUnavailable(
            "no notices mail account is configured (IDENTITY_MAIL_FROM, IDENTITY_MAIL_API_KEY)")


@dataclass
class RecordingMailer:
    """For tests: keeps what it was asked to send."""

    sent: list[Mail] = field(default_factory=list)

    def send(self, mail: Mail) -> None:
        self.sent.append(mail)


class ResendMailer:
    """The notices account at Resend (the provider ADR 0050 names), through its sending API, with
    a sending-only key restricted to the mail domain: one plain-text message to one address per
    call, ten seconds at most. ``transport`` is for tests (no network)."""

    def __init__(self, *, api_key: str, sender: str,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._api_key = api_key
        self._sender = sender
        self._transport = transport

    def send(self, mail: Mail) -> None:
        body = {"from": self._sender, "to": [mail.to], "subject": mail.subject,
                "text": mail.text}
        if mail.reply_to:
            body["reply_to"] = mail.reply_to
        try:
            with httpx.Client(transport=self._transport, timeout=SEND_TIMEOUT_SECONDS) as client:
                answer = client.post(RESEND_URL, json=body,
                                     headers={"Authorization": f"Bearer {self._api_key}"})
        except httpx.HTTPError:
            raise MailUnavailable("the notices mail provider could not be reached") from None
        if not 200 <= answer.status_code < 300:
            raise MailUnavailable(
                f"the notices mail provider answered {answer.status_code}") from None


def notice_mailer(settings, *, transport: httpx.BaseTransport | None = None) -> Mailer:
    """The sender of the notices account for this process (ADR 0056)."""
    key = settings.identity_mail_api_key
    if key is None or not settings.identity_mail_from:
        return NoMailer()
    return ResendMailer(api_key=key.get_secret_value(), sender=settings.identity_mail_from,
                        transport=transport)
