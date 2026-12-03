# ADR 0051 — Ways to sign in, managed by the reader

**Status:** Accepted in part (2026-12-03). Parts 1 to 7 are built and are off by default: with the
default settings no account has "Ways to sign in", every route of it answers `404 ways_closed`, and
`/api/auth/session` is unchanged. Linking a new way of signing in by its address, and a probation
for newly joined ways, are later steps (part 8). Amends ADR 0020, ADR 0047 and ADR 0050.

## Context

ADR 0050 decided which ways of signing in Mothli accepts (Google, Apple, an emailed code) and what
each identity's address proves; one account still had exactly one way in. A reader who signs in
with Apple on a phone and Google on the web needs both to reach one account, and needs to see,
change and end how their account is reached: which ways sign in to it, where it is signed in, and
a way to end every session at once. Every change to how an account signs in must be visible on
every device until the reader has seen it, since the person who made it may not be the owner.

The owner must also be able to try a new way of signing in on the live service with their own
account before anyone else can use it.

## Decision

### 1. Preview accounts (`SIGN_IN_PREVIEW_OWNERS`, `SIGN_IN_PREVIEW_METHODS`)

Two settings, empty by default, open further methods to named accounts only: account ids, and the
methods open to them besides `SIGN_IN_METHODS`. A verified identity of a preview method is accepted
only when it already belongs to a preview account (on the web and in the apps); an unknown one is
refused as a closed method, since no account is known for it. `GET /api/auth/login?method=` accepts
a preview method (the return decides). Settings naming unknown methods or malformed ids are refused
at startup.

### 2. Whether an account has "Ways to sign in"

An account has it when a way besides Google is open to it (part 1 or `SIGN_IN_METHODS`), or
connecting new ways automatically applies to it (part 6). With the defaults no account has it, and
every route below answers `404 {"detail": {"code": "ways_closed"}}` after the usual credential
checks.

### 3. Adding a way of signing in: a fresh sign-in, then the reader's confirmation

1. **The session must be recent:** it authenticated at the provider within `RECENT_AUTH_SECONDS`
   (ADR 0047). Web sessions now record the ID token's `auth_time` as the apps' do (never `iat`). A
   session that is not recent first signs in again: on the web `GET /api/auth/login?intent=reauth`
   asks the provider for `max_age=0`, and the return is accepted only when the token's `auth_time`
   is from after the attempt and the identity is already this session's account's (else "sign in
   again", `sign-in return failed: step-up for another account`).
2. **Prove the new way with a fresh sign-in, bound to this session.**
   - Web: `GET /api/auth/login?intent=add_identity&method=…`, from a recent session of an account
     that is not waiting to be erased, for a method open to it; `max_age=0`. The return never
     signs anyone in or out and lands on `/?ways=confirm` (or `already`, `in-use`, `limit`,
     `closed`, `reauth`, `failed`).
   - Apps: `POST /api/auth/native/start {"platform", "intent": "add_identity"}` with the app's own
     recent bearer session returns an attempt that names the session and is always fresh; then
     `POST /api/auth/identities/verify {"attempt", "id_token"}` from that session. A sign-in attempt
     is never accepted here, nor an add attempt at `/api/auth/native/session`.
3. **Held for 15 minutes:** the identity is stored as a `pending_identities` row of kind `link`
   bound to the account and the session (one per session; a new one replaces it). Not when it
   already belongs to this account (`already_linked`, nothing to do) or another
   (`409 identity_in_use`: accounts are never merged), or the account holds five ways
   (`409 identity_limit`).
4. **Confirmed from the same session, still recent:** `POST /api/auth/identities/confirm`, after
   the screen has said, in the reader's words, which account and which new way, and that anyone
   who can sign in with it will see the reader's books and conversations. Everything is checked
   again under the locks of part 7: the identity is inserted (`linked_via` `added`), audited as
   `identity.link` with reason `added_<method>_<client>`, and a notice is written. `POST
   /api/auth/identities/cancel` drops it. A retry after this session's own confirmation
   succeeded answers `already_linked`; an identity a sign-in created in the same moment for
   another account, `identity_in_use`. Held ways past their 15 minutes are deleted whenever ways
   are next read or held, so no address or name lingers.

### 4. Removing a way, ending sessions

- `DELETE /api/auth/identities/{id}` (recent): never the account's last way (`409
  last_identity`). Every session that way signed in ends, the caller's included when it did; for
  the Google way, so do sessions made before sessions recorded their way (all of them Google
  ones). The web asks once more before removing, naming the way and who will be signed out.
  Audited `identity.unlink` (reason `removed`), with a notice. The identity at the provider stays;
  a later sign-in with it is unknown to Mothli.
- `GET /api/auth/sessions` lists the account's live sessions: kind, a device label (`Web`,
  `iPhone`, `Android`), when made and last used, and which is the caller's. No network detail is
  kept or shown. `DELETE /api/auth/sessions/{id}` ends one (`session.revoke`).
- `POST /api/auth/sessions/revoke-all` ("Sign out everywhere") ends every session of the account,
  web and apps, the caller's included, and drops any way waiting to be confirmed. It does not
  remove any way of signing in, change consent, the plan or data, or end anything at the provider.
  It needs no recent sign-in: it only takes access away. Audited `session.revoke_all`, with a
  notice. The repository can also end only one connection's sessions, for an operator closing a
  method.

### 5. Notices, kept until seen

Each change of part 3 and 4 writes an `identity_notices` row (kind, provider, the kind of client
it was made from, the session that made it, and the way of signing in it is about, if one). An
account's unacknowledged notices are in `/api/auth/session` on every device until the reader
acknowledges one (`POST /api/auth/notices/{id}/ack`), which hides it everywhere. Whoever made a
change may not be the owner, so the session that made it, and any session made through the way it
is about, neither see it nor may acknowledge it (`409 own_change`): the owner's other devices
still do (migration 0049).
Emailing them, and asking "was this you?" about an added way, are later steps (the columns
`automatic` and `mailed_at` exist for them).

### 6. The setting for connecting new ways automatically (`AUTO_LINK`, `AUTO_LINK_EXISTING`)

`users.auto_link` is `on`, `off` or `unasked`; every existing account is `unasked`. `AUTO_LINK`
(`off` by default; `preview` for the preview accounts only; `on`) says whether the setting applies
at all; nothing links by address yet (part 8). New accounts made while `AUTO_LINK` is `on` start
`on`. How an `unasked` account behaves is `AUTO_LINK_EXISTING`:

| Value | `unasked` means | What the reader sees once |
|---|---|---|
| `ask` (default) | off until answered | the question "Connect new ways to sign in automatically?"; "Turn on" is `on`, "Not now" is `off` |
| `on` | on | a notice that new ways now connect when the email matches (acknowledged with `POST /api/auth/identities/auto-link/seen`; the account stays `unasked`) |
| `off` | off | nothing |

`PUT /api/auth/identities/auto-link {"state": "on" | "off"}` records the reader's choice (audited
`account.auto_link`, reason `on` or `off`), and is `404 auto_link_closed` where the setting does
not apply. Turning it on widens who may later reach the account, so it needs a recent sign-in
(`reauth_required`); turning it off is an ordinary write.

Until linking by address exists, `AUTO_LINK=on` is refused at startup: it would tell every reader
that new ways now connect when nothing does, and spend the one notice they need when it is true.
`preview` stays, for the preview accounts. `/api/auth/session` says `{state, effective, offered, ask, notice}`; a later step acts
on `effective` alone.

### 7. Locks

One order wherever a way of signing in joins or leaves an account:
1. the transaction's address lock of every usable address involved
   (`pg_advisory_xact_lock(hashtextextended('mothli.address:' || form, 0))`), ascending;
2. the accounts' `users` rows, `FOR UPDATE`, ascending;
3. identities, sessions and pending rows.

Holding and confirming an addition take 1 (the new identity's address, when it has a form) and 2;
removing, the setting and signing out everywhere take 2. The cap of five and the last way are
checked under 2, so two confirmations or two removals at once cannot pass them. The identity
insert stays unique on `(issuer, subject)`.

### 8. Later, not decided here

Linking a new way by a proven address (it will read part 6's `effective` and take part 7's locks);
a probation for newly joined ways, with "yes, this was me" and "no, remove it" on the notice; the
schema check that every new session records its identity (sessions made before identities were
recorded have none, and nothing here assumes one); emailed notices; the operator's command.

## Schema (migration 0048)

`users.auto_link` (`NOT NULL DEFAULT 'unasked'`, checked `NOT VALID`) and `auto_link_answered_at`;
`external_identities.linked_via` (`NOT NULL DEFAULT 'created'`: `created`, `added`, and two values
for later steps) and `confirmed_at`; `identity_notices.client_kind`, `automatic`,
`acknowledged_at`, `mailed_at`. Constant defaults and `NOT VALID` checks, so no table is rewritten
or scanned under its lock; `lock_timeout` 5 s. The sign-in role gains `DELETE` on
`external_identities` and `SELECT, INSERT, UPDATE` on `identity_notices`, and requires them at
startup; the deployment's one-shot migrate service grants them before the web starts.

## Amendments

- **ADR 0020.** An account may have up to five external identities, added only by its reader as
  above; web sessions record the identity and the `auth_time` they were made with.
- **ADR 0047.** `/api/auth/native/start` takes `intent: "add_identity"` from a recent bearer
  session; new routes take the credential policies `recent_write` (cookie with its CSRF token, or
  bearer, and recent) and `recent_bearer` (the apps' verify step).
- **ADR 0050.** Part 1's methods can be opened to named accounts first (part 1 here).

## Rollout and rollback

Deploying changes nothing a reader sees while the settings are at their defaults. To try a new
way on the live service: enable its connection at the provider, set `SIGN_IN_PREVIEW_OWNERS` to
the owner's account id and `SIGN_IN_PREVIEW_METHODS` to the method, and add it through Ways to
sign in. Rolling back after 0048 needs `backend/scripts/rollback_0048_ways_to_sign_in.sql` before
deploying older code; ways already added stay as ordinary identities.

## Verification

`test_ways_to_sign_in_postgres.py` (nothing with the defaults; adding on the web and in the apps,
with the step-up, the freshness of each sign-in, the binding to the session, the cap, ways of
other accounts, cancelling and expiry; removing and its sessions; sessions and signing out
everywhere; notices; the setting under each `AUTO_LINK_EXISTING`; preview accounts; one reader
against another; and the locks: two confirmations of one identity, two at the cap, two removals,
the address lock and the account row lock, deletion and a closed method meanwhile),
`test_ways_to_sign_in_migration_postgres.py`, `test_credential_policy.py` (each new route's
policy, and recent sign-in with either credential), `WaysToSignIn.test.tsx` (the web's screens).
