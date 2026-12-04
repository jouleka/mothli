# ADR 0056 — The notice email, and switching linking on

**Status:** Accepted (2026-12-04). With the default settings nothing changes: no mail is sent until
the notices mail account is set, and `AUTO_LINK` stays `off`. `AUTO_LINK=on` is now accepted at
startup once its conditions hold. Amends ADR 0054, 0055.

## Context

When a way of signing in joins an account automatically, the account's owner must hear of it.
The in-app notice is the primary channel (ADR 0051, 0054): on every settled device, until
answered. The design also asks for a courtesy email to every address the account proved, from a
provider account of its own, separate from the one that sends sign-in codes (ADR 0050), so that
exhausting or abusing the codes' quota cannot silence notices, and a leak of this key cannot
expose codes. For a reader whose only mailbox is the one used to link, the email reaches that same
mailbox: it is never what makes linking acceptable, and it must hold nothing that helps whoever
reads that mailbox.

## Decision

### 1. What is mailed, and when

The notice of an automatic link (`identity_added`, `automatic`) once its person said "Yes, that's
mine" (`accepted_at`), not yet answered in the app, at most a day old. **It is mailed at
acceptance, not at link time:** the notice is written when the link is made, but no mail goes
until the link is accepted. A link nobody accepted, or
that its person disowned, is not mailed: the owner's in-app notice says what happened. Ways the
reader added themselves are not mailed (they are held unconfirmed, ADR 0052, and noticed in the
app).

The email is wording 14 and nothing more: subject "A new way to sign in to Mothli", body "{Apple}
was added as a way to sign in to your Mothli account on {3 Dec 2026}. If this was you, you can
confirm it in the app. If it wasn't, open Mothli on a device you already use and choose No, remove
it." No link, no code, no device, and no address at all, not even a masked one (the notices
about links that were removed carry only the masked address, and are not mailed). One message per
address, so no address learns of another.

### 2. Durable, through the notices

An owed notice is one with no `mailed_at`. `python -m app.hosted.notice_mail`, every ten minutes
from the crontab through `deploy/report.sh` (the watcher's `notice-mail` job), in the web
container (which holds the notices key; the sign-in role reads notices and addresses), sends what
is owed, each notice in its own transaction: claimed `FOR UPDATE SKIP LOCKED`, `mailed_at` set once
the provider took a message (or when the account has no address to send to), and left for the next
run when every message failed. At most ten notices are mailed per account per day; the rest wait,
and are dropped once a day old.

### 3. The provider, behind the interface

`app/hosted/mail.py`'s `Mailer`: `ResendMailer` with `IDENTITY_MAIL_FROM` (an address on the mail
domain) and `IDENTITY_MAIL_API_KEY` (a sending-only key restricted to that domain, the owner's to
paste), one plain-text message per call, ten seconds at most; without both, `NoMailer`. Both are
set or neither (startup refuses one alone). The operator's challenge (ADR 0055) uses the same
sender, with replies to `OPERATOR_CONTACT_EMAIL`. Tests use a recording sender or a stand-in
transport; none reaches the network.

### 4. `AUTO_LINK=on`

Accepted at startup only when:
- `IDENTITY_MAIL_FROM` and `IDENTITY_MAIL_API_KEY` are set (settings), as is `LINK_ADDRESS_KEY`;
- the database holds the session-identities check, looked up by its name `ck_sessions_identity`
  on `sessions` and validated (migration 0052), whatever number it carries;
- the hourly sweep (ADR 0055) has recorded at least one run (`identity_sweep`): its crontab line,
  container and role work. A sweep that stops later raises the watcher's alert.

Otherwise the web process refuses to start and names what is missing. The sign-in role gains
SELECT on `identity_sweep` for this check.

### 5. The privacy page

It now says, whatever ways this server offers: an address is used to sign the reader in, to
connect a new way of signing in when it proves the same address, to email them a security notice,
and to email them a code when they ask the operator to delete or keep their account and cannot
sign in (ADR 0055; only digests of the code and of the addresses it went to are kept, 72 hours);
Apple, if they sign in with Apple; and the email provider (Resend), which sends sign-in codes,
those notices and that code, and keeps what it sends for 30 days. Resend states that "email and
log data is retained for 30 days on Free, Pro, and Scale plans" while an account is active
(https://resend.com/security/gdpr, read 4 December 2026), with backups for 7 days; Enterprise
plans may differ, so the owner checks the page again if the notices account ever moves to one.

## Configuration

`IDENTITY_MAIL_FROM`, `IDENTITY_MAIL_API_KEY` (unset). The crontab's fifth line comes with
`deploy/setup.sh cron`; the watcher needs a redeploy to know `notice-mail`.

## Verification

`test_notice_mail_postgres.py`, `test_mail.py`, `test_deploy_setup.py`, `test_report_script.py`,
`watch.test.mjs`, `PublicPages.test.tsx`.
