# ADR 0054 — Linking a new way of signing in by a proven address

**Status:** Accepted in part (2026-12-03). The decision, its locks, pending entry ("Welcome
back"), confirming by a fresh emailed code and the web's screens are built. With the default
settings (`AUTO_LINK=off`) nothing links and every sign-in is answered exactly as before.
`AUTO_LINK=on` is refused at startup until three things exist: the check that every session
records its way of signing in (migration 0052, `ck_sessions_identity`), the notices' mail (ADR
0056), and a run of the hourly sweep of links nobody accepted (ADR 0055). `preview` exercises it for the preview accounts.
The operator's commands (list and revoke automatic links, the sweep, deletion and restore on
request) are ADR 0055's. Amends ADR 0020, 0047, 0050, 0051, 0052.

## Context

A reader who signs in with Apple or an emailed code on a new device, using an address their
Mothli account already proved, should reach that account, not a second one. Linking by address is
also how an account is taken over: whoever reads the address's inbox, or pre-registers it, gets
in. So a link happens only when both sides prove the address now, into exactly one account that
allows it, and the person must say "Yes, that's mine" before anything of the account is shown;
the account's owner is told, and the new way is on probation (ADR 0052).

## Decision

### 1. When the decision runs

Only when linking applies to the sign-in: `AUTO_LINK=on`, or `preview` and a preview account is
among the matching accounts. In every other case an identity Mothli does not know is answered as
before: on the web an account is made at once; in the apps, `409 identity_unknown` with a create
ticket and nothing more.

### 2. The decision

For an identity Mothli does not know, on the web's return and in `/api/auth/native/session`,
after the method checks of ADR 0053. An account **matches** when one of its identities recorded the
same canonical address (ADR 0050) as verified (strong or weak), through a way its account may
still sign in with (ADR 0053's open, closed to new readers, or preview for that account: never a
stopped way, nor a former preview way), and that identity is not itself a link waiting for
"Welcome back". The new identity's own way must be open to new readers: no other way makes a link,
and a confirm ticket completes only while both the held way and email are open. The first row
that holds decides:

| # | Condition | Outcome |
|---|---|---|
| 1 | the address was linked 3 times in the last day | choice |
| 2 | no usable address (missing, unverified, private, no canonical form) | choice, no hint |
| 3 | no account matches | an account at once |
| 4 | more than one account matches | choice, with the hint |
| 5 | the one account's matching identity is weak | choice, with the hint |
| 6 | the account is waiting to be erased | refused, `account_deleting` with the day |
| 7 | its setting is not effectively on (ADR 0051), it is suspended, or it holds 5 ways | choice, with the hint |
| 8 | one of its strong matching identities is an emailed-code one made less than 30 days ago | choice, with the hint |
| 9 | the new address is weak | confirm by a fresh emailed code |
| 10 | the new address is strong | link, pending "Welcome back" |

An emailed-code sign-in in the apps (row 10), and confirming by code in the apps (row 9), give the
choice screen unless `AUTO_LINK_NATIVE_EMAIL` is on (an owner decision: a look-alike app could
relay a code). Accounts are never merged; nothing links into an ambiguous, weak, deleting,
opted-out, suspended or full account.

"Choice" is today's create path: in the apps `identity_unknown` with its create ticket (now with
`hint`, the masked address, when an account may exist); on the web a create page: the identity is
held for 15 minutes behind an HttpOnly `__Host-litlet-new` cookie, `/?signin=new` (or `new-match`)
offers "Create a new account" (`POST /api/auth/create`, same origin, for that identity only) or "I
already use Mothli" (sign in the usual way, then add the way in Ways to sign in).

### 3. Confirming by a fresh emailed code (row 9)

The identity is held as a `confirm` ticket for 15 minutes (bound to the install in the apps, to an
HttpOnly `__Host-litlet-confirm` cookie on the web), with the account it would join. The person
then signs in with an emailed code: the apps post the code's ID token with `confirm_ticket`; the web
starts it with `/api/auth/login?confirm=1`, which asks the provider for the email connection with
the address as `login_hint`. Only an emailed-code identity whose canonical address is the held
identity's, and strong, completes it: the held identity (not the code's, which is proof only and
never stored) then links with `linked_via` `confirmed_code`, rows 4 to 8 decided again under the
locks, into the account the ticket was made for and only while it is still the one matching
account. Any other sign-in that arrives with a ticket spends it and goes on as an ordinary
sign-in, in the apps also when the held identity has become known meanwhile. In the apps a ticket
that is unknown, spent, past its 15 minutes or another install's is told apart:
`409 {"detail": {"code": "confirm_expired"}}`, and the app starts again; on the web that case
lands on "sign in again" (`/?signin=again`), so the browser never quietly turns the proof into a
different sign-in. With `AUTO_LINK=off` (or `LINK_ADDRESS_KEY` gone) nothing completes a ticket:
on the web a return that brings one is spent and lands on "sign in again".

### 4. A link waits for "Welcome back"

A link inserts the identity with `accepted_at` NULL and makes a session in **pending entry**
(`sessions.entry_pending`, expiring in 15 minutes), in the same transaction. **Such a link is
entered only by "Yes, that's mine"**: no other path ever gives it an ordinary session. Such a session is
refused with `403 {"detail": {"code": "entry_pending"}}` in `authenticated_session` itself, before
any route runs, except on four routes: `GET /api/auth/session` (which answers only
`{"entry": "pending", "expires_at", "linked": {...}}`), `POST /api/auth/entry/accept`,
`POST /api/auth/identities/{id}/not-mine` and `POST /api/auth/logout`. The route-policy walk sends
a real request with such a session to every route, by cookie and by bearer.

`linked` is what "Welcome back" shows: the way that linked and the masked address it matched, when
the account was started, its books and conversations (read through the tenant role), its other
ways by name only, and how many devices are signed in. Nothing else of the account reaches a
session waiting for it, on the web or in the apps: no name, no address, no account id (the apps'
answer has no `user` while pending; they read the session after "Yes, that's mine"). The
exported OpenAPI document describes these answers (`NativeSession`, `PendingEntry`, `Linked`,
`SignInRefusal`; documentation only, the routes build them themselves), so the apps generate
their types from it.

- **"Yes, that's mine"** (`entry/accept`) sets `accepted_at` (probation counts from it, ADR 0052),
  clears pending entry and gives the session its ordinary lifetime: only within the link's own
  15 minutes, and only while the link still stands (below); otherwise the link is removed and
  the answer is `409 not_pending`.
- **"This isn't my account"** (`not-mine`, from that session only) removes only the way that just
  linked and ends only its sessions; the account's setting, other ways and other sessions are not
  touched. `identity.unlink` with `not_mine`, and the owner is told. The answer carries "Create a
  new account" for that identity alone (a create ticket for the app's install, or the browser's
  create cookie), which makes an ordinary new account through the existing create path.
- **A create ticket makes an account or nothing.** `POST /api/auth/create` and
  `/api/auth/native/create` never resolve into an existing account: when the held identity
  belongs to an account by then (linked again, waiting or not, or made by another request) the
  answer is `409 {"detail": {"code": "identity_known"}}` and the person signs in again.
- **Not answered in 15 minutes:** the link is removed (identity, sessions, `identity.unlink` with
  `not_accepted`, the owner told), at the next sign-in through it or the owner's next session
  load, whatever `AUTO_LINK` says now (and by the hourly sweep, ADR 0055). Until then a
  sign-in through it gets only another session waiting for "Welcome back", ending with the
  link's own 15 minutes, and it counts as absent everywhere: not a way toward the five, not a
  newer way that blocks removing an older one.
- **Anything changed during the wait:** a sign-in through the link, or its acceptance, first
  decides again, under the address's and the account's locks, whether the link still stands: its
  way still open; linking still applying to the account (not switched off, the account still
  previewing it); the account still active (not waiting to be erased, not suspended) and still
  "on"; still the one matching account, through a strong identity of a usable way (not removed,
  not stopped, not a fresh emailed-code one); still under five ways. If not, the link is removed
  (as above) and the sign-in is decided afresh (for an account waiting to be erased,
  `account_deleting`). The per-address cap is not asked again: it limits making links, and this
  one is counted already.
- **Its way closes or stops meanwhile:** the link is not completed. A link waiting for "Welcome
  back" is no existing way, so a sign-in through a way closed to new readers is refused with that
  way's reason (ADR 0053's read-only lookup ignores such links), and `entry/accept` answers
  `403 method_closed` with the reason; "This isn't my account" and signing out stay open.

The owner's notice of the link (`identity_added`, `automatic`) is written with it, naming its way
and the session that made it; when the link is removed it is answered and replaced by "Someone
signed in with Apple using j•••@gmail.com on 3 Dec and didn't continue" (or "…said this isn't
their account"). Nothing of the address beyond its mask is kept with a notice.

### 5. Locks

The address lock, then the matching accounts' rows in id order, then rows, in one transaction
that also makes the session (ADR 0051's order). Every identity insert takes the address lock,
the web's account-making sign-in of ADR 0050 included; a known identity whose address changed
takes both addresses' locks and its account's row. The match is read again once the account's
row is held, so a Remove of the matching way (which takes the account's row only) that committed
first is seen: anything but the same one account is the choice screen. So two sign-ins with one
address make one account, an identity racing itself makes one row, a link decided after
deletion was asked, after the setting was turned off or after its match was removed does not
land, and adding a way with that address meanwhile makes no second account. The tests run these
with two connections at once.

### 6. The cap, and its key

Each link (automatic or by code) writes `address_link_events`: an HMAC-SHA-256 of the canonical
address under `LINK_ADDRESS_KEY` (a new server secret, made by `deploy/setup.sh`; an address is
guessable, so never a bare hash) and the time, nothing else; rows older than a day are deleted.
A fourth link to one address within a day gets the choice screen; removed links still count.

### 7. Recorded addresses

Identities that have not signed in since ADR 0050 have no recorded address. The deployment's
migrate step fills them (`app/hosted/address_backfill.py`), with the very functions a sign-in
uses; a row never checked is worth nothing to the decision.

## Schema (migration 0051, link decision)

`sessions.entry_pending`; the `confirm` kind of `pending_identities`; `identity_notices.reason`
and `email_hint`; `address_link_events`; a partial index on `external_identities.email_normalized`.
The sign-in role gains SELECT, INSERT and DELETE on `address_link_events`. The session-identities
migration of ADR 0052 follows it as 0052.

## Configuration

`AUTO_LINK` (`off`; `preview`; `on` refused for now), `AUTO_LINK_NATIVE_EMAIL` (false),
`LINK_ADDRESS_KEY` (required while `AUTO_LINK` is not off).

## Verification

`test_linking_postgres.py` (the defaults pinned for both clients, with and without a usable
address and with a match; under preview, a match into another account answered as before; a link
on the web and in the apps, "Welcome back", the four routes, accepting; every choice row; the
deleting account; confirming by code on the web and a code to another address; "This isn't my
account"; a link nobody accepted; the decision with linking on; two identities with one address;
an identity racing itself; a link against deletion and against the setting turned off; the
backfill), `test_linking_entry_postgres.py` (a link entered only by accepting it: create tickets
that never enter an account, every change during the wait, the link's own 15 minutes, the races
with two connections, links nobody accepted counted as no ways, linking off with a code in
flight, every check of confirming by code, rows 2, 4, 7 and 9, and what a waiting session is
told), `test_link_decision_migration_postgres.py` (and its rollback removing links nobody
accepted), `test_credential_policy.py` (every route
with a pending session, cookie and bearer), `Linking.test.tsx` (the web).
