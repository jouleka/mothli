"""The notice email: "A new way to sign in to Mothli" (ADR 0056; runbook 4l).

When a way of signing in joins an account automatically and its person says "Yes, that's mine"
(ADR 0054), the account's owner is told in the app (the notice: the primary channel, on every
settled device until it is answered) and, as a courtesy, by email to every address the account's
ways of signing in proved. For a reader whose only mailbox is the one that was used to link, the
email reaches that same mailbox, so it is never what makes linking safe; and it holds nothing that
would help whoever reads that mailbox: no link, no code, no device, no address.

Durable through the notices themselves: an accepted link's notice with no ``mailed_at``, not yet
answered, is mail still owed. This command, run every ten minutes in the web container from the
crontab (it holds the notices key, and the sign-in role reads notices and addresses), sends what
is owed, one notice per transaction: claimed with ``FOR UPDATE SKIP LOCKED``, marked ``mailed_at``
once the provider took a message for it, and left for the next run when none went. A notice more
than a day old is not mailed any more, and at most ten notices are mailed per account per day
(design M10). Sign-in codes go through another provider account with its own quota (ADR 0050),
so nothing here can use theirs up, nor theirs silence this.

    docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.notice_mail

It prints ``mailed N, waiting N, failed N`` and nothing about any reader. Without the notices
account it prints that it is not set and sends nothing.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import UTC, datetime, timedelta

import psycopg

from app.hosted.auth.addresses import normalize_email
from app.hosted.mail import Mail, Mailer, MailUnavailable, NoMailer

MAX_NOTICE_MAILS_PER_DAY = 10
MAIL_WITHIN = timedelta(days=1)
METHOD_NAMES = {"google": "Google", "apple": "Apple", "email": "Email"}
_OWED = """
    n.kind = 'identity_added' AND n.automatic AND n.mailed_at IS NULL
    AND n.acknowledged_at IS NULL AND n.created_at > %s
    AND EXISTS (SELECT 1 FROM public.external_identities AS e
                WHERE e.owner_id = n.owner_id AND e.id = n.identity_id
                  AND e.accepted_at IS NOT NULL)
"""


def notice_mail(to: str, *, method: str | None, day: datetime, ceremony: bool = True,
                contact: str = "") -> Mail:
    """Wording 14, and nothing else. ADR 0057: without the ceremony (``ceremony`` false) there is
    nothing to confirm or remove in the app: the plain wording says why the way joined and what
    to do if it was not the reader (sign out everywhere, then write to ``contact``,
    OPERATOR_CONTACT_EMAIL, when it is set)."""
    name = METHOD_NAMES.get(method or "", "A new way of signing in")
    on = f"{day.astimezone(UTC).day} {day.astimezone(UTC):%b %Y}"
    if not ceremony:
        write = f", then write to {contact}" if contact else ""
        return Mail(to=to, subject="A new way to sign in to Mothli", text=(
            f"{name} was added as a way to sign in to your Mothli account on {on}, because it "
            "proved the same email address. If this wasn't you, open Mothli, go to Where "
            f"you're signed in and choose Sign out everywhere{write}.\n"))
    return Mail(to=to, subject="A new way to sign in to Mothli", text=(
        f"{name} was added as a way to sign in to your Mothli account on {on}. If this was you, "
        "you can confirm it in the app. If it wasn't, open Mothli on a device you already use "
        "and choose No, remove it.\n"))


def _addresses(conn, owner_id: uuid.UUID) -> list[str]:
    rows = conn.execute(
        "SELECT email FROM public.external_identities WHERE owner_id = %s AND email IS NOT NULL"
        " AND email_verified ORDER BY linked_at, id", (owner_id,)).fetchall()
    found: dict[str, str] = {}
    for (email,) in rows:
        normalized = normalize_email(email)
        if normalized is not None and normalized not in found:
            found[normalized] = email
    return list(found.values())


def send_owed(dsn: str, mailer: Mailer, *, now: datetime, ceremony: bool = True,
              contact: str = "") -> tuple[int, int, int]:
    """(mailed, waiting, failed): notices mailed now, owed ones left for later (the account's
    day is full), and ones whose every message failed (tried again on the next run)."""
    mailed = waiting = failed = 0
    with psycopg.connect(dsn) as conn:
        owed = conn.execute(
            f"SELECT n.owner_id, n.id FROM public.identity_notices AS n WHERE {_OWED}"
            " ORDER BY n.created_at, n.id", (now - MAIL_WITHIN,)).fetchall()
    for owner_id, notice_id in owed:
        with psycopg.connect(dsn) as conn, conn.transaction():
            row = conn.execute(
                f"SELECT n.provider, n.created_at FROM public.identity_notices AS n"
                f" WHERE n.owner_id = %s AND n.id = %s AND {_OWED} FOR UPDATE SKIP LOCKED",
                (owner_id, notice_id, now - MAIL_WITHIN)).fetchone()
            if row is None:
                continue
            today = conn.execute(
                "SELECT count(*) FROM public.identity_notices WHERE owner_id = %s"
                " AND mailed_at > %s", (owner_id, now - timedelta(days=1))).fetchone()[0]
            if today >= MAX_NOTICE_MAILS_PER_DAY:
                waiting += 1
                continue
            addresses = _addresses(conn, owner_id)
            sent = 0
            for address in addresses:
                try:
                    mailer.send(notice_mail(address, method=row[0], day=row[1],
                                            ceremony=ceremony, contact=contact))
                except MailUnavailable:
                    continue
                sent += 1
            # Nowhere to send it is done too; a provider that took no message is tried again.
            if addresses and sent == 0:
                failed += 1
                continue
            conn.execute("UPDATE public.identity_notices SET mailed_at = %s"
                         " WHERE owner_id = %s AND id = %s", (now, owner_id, notice_id))
            mailed += 1
    return mailed, waiting, failed


def main(argv: list[str] | None = None, *, mailer: Mailer | None = None,
         now: datetime | None = None) -> int:
    from app.config import Settings
    from app.hosted.mail import notice_mailer

    argparse.ArgumentParser(description="Mail the notices of new ways of signing in").parse_args(
        argv)
    settings = Settings()
    mailer = mailer or notice_mailer(settings)
    if isinstance(mailer, NoMailer):
        print("the notices mail account is not set (IDENTITY_MAIL_FROM, IDENTITY_MAIL_API_KEY): "
              "nothing sent", flush=True)
        return 0
    if settings.hosted_auth_dsn is None:
        print("refused: HOSTED_AUTH_DSN is not set (run it in the web container)",
              file=sys.stderr)
        return 2
    mailed, waiting, failed = send_owed(settings.hosted_auth_dsn.get_secret_value(), mailer,
                                        now=now or datetime.now(UTC),
                                        ceremony=settings.link_ceremony == "on",
                                        contact=settings.operator_contact_email)
    print(f"mailed {mailed}, waiting {waiting}, failed {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
