# ADR 0057 — Plain sign-in, and the same account for the same verified address

**Status:** Accepted (2026-12-04). Supersedes, by default, the ceremony of ADR 0051 (the
per-account setting and its one-time question), ADR 0052 (probation, "Yes, this was me" / "No,
remove it"), ADR 0054 (pending entry, "Welcome back", confirm by a fresh code, the weak tier) and
the part of ADR 0056 that made `AUTO_LINK=on` wait for the notices mail account. They stay
reachable with `LINK_CEREMONY=on` until their code is deleted.

## Context

The owner's decision: a reader signs up or in with an emailed code, Google or Apple, lands in the
app, and that is all. Landing in an existing account happens only when the address is the same.
The one thing kept from the reader-facing machinery is seeing where one is signed in and signing
out there.

## Decision

A new setting, `LINK_CEREMONY` (`off` by default, or `on`). With `off`:

1. **Every sign-in through an open way is an ordinary session.** No session waits for "Welcome
   back", no way of signing in is on probation or unconfirmed, no notice asks for an answer, the
   one-time question is never asked, and `409 confirm_email` is never answered.
2. **Same account if and only if the same verified address.** When linking applies (`AUTO_LINK`
   `on`, or `preview` for the preview accounts), a way Mothli does not know joins an existing
   account when the provider states its address verified, it is not Apple's private relay, and
   in canonical form (ADR 0050) it is the address of a verified identity of exactly one existing
   account. Whichever provider vouches (Apple vouching for a Gmail address too): there is no weak
   tier. The identity joins, accepted and confirmed, in the transaction that makes the session.
   Anything else is a new account.
3. **For every account.** No per-account setting and no question: the setting the account holds is
   ignored. `AUTO_LINK=on` no longer needs the notices mail account; the courtesy email still goes
   when it is set.
4. **The protections stay:** the address lock on every identity insert, three links per address
   per day and five ways per account (beyond them, and when more than one account has the
   address, the reader is offered a new account, as before; accounts are never merged), never
   into a suspended account, refusal for an account waiting to be erased, stopped and closed
   ways, the reasons a session ended, the operator's commands and the hourly sweep.
5. **Where you're signed in is everyone's.** The session list, ending one session and signing out
   everywhere (and acknowledging their notices) work for every hosted account, and the session
   answer carries `sign_in_methods` for every account. Notices whose words point to the removed
   setting (a link nobody continued, or one its person disowned) are not shown.
6. **No ways by hand.** Adding a way (the web's `intent=add_identity`, the apps' `add_identity`
   attempt, `/identities/verify`, `pending`, `confirm`, `cancel`), removing one
   (`DELETE /identities/{id}`) and the per-account setting (`PUT /identities/auto-link`,
   `/auto-link/seen`) answer `404 ways_closed`: a way that joined by the address must never be
   able to add its own and remove the owner's. `GET /identities` stays, read only, where Ways to
   sign in exists. A way left unconfirmed from before counts as confirmed wherever it is read.
7. **The courtesy email's words** say why the way joined, and, if it was not the reader, to sign
   out everywhere and write to the operator's contact address; never "confirm" or "No, remove
   it". The operator's `auto-links` lists links settled at once without `--include-confirmed`;
   `--revoke` alone does not end an incident (the way links back while its address matches):
   `AUTO_LINK=off` or a stopped method first.
8. **The answers keep their shape.** `entry` is null, `probation` is null, `notices` holds no
   question, `auto_link` says `ask: false, notice: false`; released clients need no change.

## Consequences

- Whoever controls a mailbox an account has proved, through any provider that states it verified
  (including a Google Workspace or Apple account on a domain whose mailboxes can change hands),
  enters that account at once, with full rights: there is no probation and no "Yes, this was me"
  from an older device, and the owner hears of it only from an information notice on their other
  devices and the courtesy email when it is set.
- Later: delete the ceremony's code, its endpoints and `LINK_CEREMONY` itself, once no supported
  client calls them.

## Configuration

`deploy/app.env`: `AUTO_LINK=on` to link for everyone; `LINK_CEREMONY` stays `off` (the default).
Runbook step 4k.
