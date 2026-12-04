"""Mothli's own security mail: the one interface every sender of it goes through (ADR 0055).

Mothli sends little mail of its own, all of it about an account's security, from the notices
mail account (never the account that sends sign-in codes: see ADR 0050): the operator's challenge
before deleting or restoring an account at the reader's request, and the courtesy email that a
way of signing in was added. The in-app notice is the primary channel; mail is a courtesy and may
fail without changing anything else.

``notice_mailer(settings)`` is the sender for this process. Without the notices account's
settings it is ``NoMailer``, which sends nothing and says so (``MailUnavailable``); tests put a
``RecordingMailer`` in its place, so no test reaches the network. Nothing here logs an address,
a subject or a body.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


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


def notice_mailer(settings) -> Mailer:
    """The sender of the notices account for this process."""
    return NoMailer()
