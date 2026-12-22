# ADR 0052 — New ways of signing in: confirmation and probation

**Status:** Accepted in part (2026-12-03). Parts 1 to 7 are built. Nothing links a way of signing
in automatically yet (a later step does); what changes now is for ways a reader adds (parts 1 to
3). Part 6's schema check is its own migration (0052), in a change of its own merged only once
the code here is serving. Amends ADR 0047 and ADR 0051.

## Context

A later step will let a new way of signing in (Apple, an emailed code) join an existing account
when its address matches one the account has proved, once the person signing in accepts it
("Yes, that's mine"). Whoever holds that address then holds a way into the account. Mothli cannot
tell the owner on a new phone from someone who can read the owner's inbox, so a newly joined way
must not be able, for a while, to do what cannot be undone or what keeps it in: delete, export
everything, pay or stop paying, keep an account the owner asked to delete, add or remove ways of
signing in, sign the owner out, or say yes to the AI companies for them. It must still be useful
as what it most likely is: the owner reading on a new device.

A way the reader adds themselves (ADR 0051) is proved twice, by a recent session of the account
and by a fresh sign-in with the new way, and confirmed from that session. But that session may
itself have been taken in the ten minutes after a step-up: then it could add its own way, remove
the owner's, and end with an account only it can enter.

## Decision

### 1. Unconfirmed ways

Every way of signing in that joined an account after it was made (added by the reader, or linked
automatically) is **unconfirmed** until "Yes, this was me" is said for it (`confirmed_at`). It is
said:
- from a **recent** session (`reauth_required` otherwise): confirming widens access, since the
  way stays and older ways may be removed again, so two taken sessions, one of them stale,
  cannot do it;
- of an **older** way that is itself confirmed (or the account's first way; a session made before
  sessions recorded their way counts as that one), not on probation;
- never from the session that made the change: whoever added a way cannot vouch for it, and two
  new ways cannot vouch for each other. The answer is `409 confirm_elsewhere`, which tells the
  reader to sign in again the way they used before (a new session), then answer: on a single
  device that is the honest reader's way through.

`POST /api/auth/identities/{id}/confirm` sets `confirmed_at`, is audited `identity.confirm`, and
answers the way's notices on every device (`409 not_new` for a way with nothing to confirm).

### 2. While a way is unconfirmed

- **Its sessions are on probation** (part 3): a way the reader added, with no time-out, until it
  is confirmed. A session taken after a step-up could otherwise add its own way and then use it,
  long after the taken session is revoked, for everything the owner's ways can do.
- **No older way may be removed** (`409 confirm_newer_first`). The newer way itself may be ("No,
  remove it"), and without a recent sign-in, since that only takes access away; removing a
  confirmed way still needs one.
- Acknowledging notices is refused to it with the rest of probation, so it cannot silence the
  notice of a change it did not make either.
- **Its notice is answered, not acknowledged:** "{Apple} was added as a way to sign in on {3 Dec},
  on {an iPhone}." with "Yes, this was me" and "No, remove it"; acknowledging it is
  `409 answer_required`. As ADR 0051 (amended) has it, the session that made the change and the
  way's own sessions never see the notice.

An honest reader who adds Apple can read, chat and add marks through it at once, and confirms it
from their other device, or after signing in again with their older way on the same one.

### 3. Probation

A session made through an unconfirmed way is on probation. For a way the reader added, until it is
confirmed (`until` null). For a way linked automatically (`linked_via` `auto` or
`confirmed_code`), probation counts from **acceptance** (`accepted_at`, set by the later
linking step at "Yes, that's mine"), never from when the link was made, and lasts while either
holds:
- it was accepted less than `AUTO_LINK_PROBATION_DAYS` (default 7) ago; or
- a **settled** session of the account (one whose way is not on probation, or one made before
  sessions recorded their way) has been used since acceptance. Then the owner has had the notice
  in front of them, and probation lasts until they answer it. Only if the account's older ways
  have gone quiet does the time-out end it.

A link not yet accepted is the later linking step's ("pending entry", removed if not accepted in
15 minutes); until that step exists, such a session is held on probation with no end.

It is computed at every request from the session's way (`sessions.identity_id`), so it ends the
moment the way is confirmed. Signing in again, a fresh sign-in or a second device keep the same
way, so none of them escapes it. A step-up through the new way proves only that way again: it
never ends probation.

### 4. What probation shuts: an allow-list

On probation every write is refused with
`403 {"detail": {"code": "new_sign_in_method", "until": "<ISO time>" | null}}` (`null`: until the
owner answers) unless it is on this list, and so are the reads that copy everything out:
`GET /api/account/export` and `GET /api/history/export` (ADR 0068). Every other read is open.

| Open on probation |
|---|
| Every GET and HEAD except `GET /api/account/export` and `GET /api/history/export` |
| `PUT /api/books/{id}/position`, `/read-page`, `/read-frontier`, `/preferences` |
| `PUT /api/books/{id}/read-chapters` with `read: true` only ("I haven't read this" is refused) |
| `POST /api/books/{id}/highlights`, `/annotations`, `/bookmarks` (adding only) |
| `POST /api/books` (upload), `POST /api/classics/{id}` |
| `POST /api/books/{id}/ask/stream`, `POST /api/reader/ask/stream`, `POST /api/books/{id}/character/{entity_id}/last-scene` |
| `PUT /api/consent/ai` with `declined` or `withdrawn` only (never `granted`) |
| `POST /api/auth/logout` |
| `POST /api/auth/identities/{id}/not-mine` (its own way only) |

Everything else is refused: every `DELETE` and `PATCH`, position reset, keeping a deleted
account, deleting the account, web billing writes, every Ways-to-sign-in write (adding a way, on the
web and in the apps, included), the setting, signing out everywhere or another session, and
acknowledging notices.

Refusal is the default: every write dependency (`_writer_owner`, `_cookie_csrf_owner`, the recent
ones, the apps-only ones) refuses a session on probation; the open writes take
`_probation_open_writer_owner`; routes that check the session in their body (export, keep, consent
with its value, read-chapters with its value) call `require_settled`. The route-policy walk holds
the list: a route that takes the open dependency and is not listed, or is listed and does not take
it, fails; every route is requested with a session on probation, by cookie and by bearer, and must
be refused exactly when the list says.

Said plainly: probation stops destruction, money and persistence. It does not stop reading: the
read routes return the conversations, notes and marks an export would, page by page.

### 5. "This isn't my account"

`POST /api/auth/identities/{id}/not-mine` from the way's own session (open on probation), for a
way linked automatically, within 15 minutes of its joining: the way leaves the account and its
sessions end, this one included (a way that has left keeps no session); audited `identity.unlink`
with reason `not_mine`, and the owner is told on every device. `409 not_own_identity` from any
other session, `409 not_new`, `409 too_late`. Its final shape (from the pending entry of "welcome
back", and offering a new account) is the later linking step's.

### 6. Every session records its way (migrations 0050, 0052)

Probation is keyed on `sessions.identity_id`, so no session may lack one. The code requires it
(`create_session` takes it; the web has passed it since ADR 0050, the apps since ADR 0047).

Migration 0050 adds `external_identities.accepted_at` (part 3). Migration 0052 then:
1. gives each session made before sessions recorded their way its account's one way, where the
   account has exactly one (every account had one until ADR 0051);
2. deletes any session still without one (none is expected; a live one is signed out). A deleted
   row rather than a revoked one, since a revoked row without a way would fail the check;
3. adds `CHECK (identity_id IS NOT NULL)` `NOT VALID`, then validates it.

0052 is its own migration because, while it runs, the code already serving keeps making sessions:
it must be deployed only once the running code records the way (code from ADR 0050 on), and on a
server still running older code, in a later deployment than the code. It refuses to run unless
the newest session records its way (a quiet hour proves nothing) and no session of the last hour
lacks one. Linking by address (`AUTO_LINK=on`) is refused at startup until it is in.

### 7. What the reader sees

`/api/auth/session` gains `probation`: `null` for a settled session, else
`{"method": "apple", "until": <ISO time> | null}`; on probation its `notices` are empty (they are
for the older devices). A refusal says "For your safety, a new way of signing in can't do this
yet. Confirm it from a device you already use" and, when the time-out applies, ", or try again on
{10 Dec}." Ways to sign in marks an unconfirmed way "(new, not confirmed yet)" with "Yes, this was
me"; from a session on probation it offers nothing but "This isn't my account".

## Amendments

- **ADR 0047.** Every write dependency refuses a session on probation; `/api/auth/native/start`
  with `intent: "add_identity"` too.
- **ADR 0051.** A way the reader adds is unconfirmed until confirmed from another session of an
  older way; meanwhile no older way may be removed and its notice is answered, not acknowledged.

## Configuration

`AUTO_LINK_PROBATION_DAYS` (default 7, 1 to 90).

## Rollout and rollback

Deploy the code (with 0050). Once it is serving, sign in once with it, then deploy 0052; the
runbook gives the query showing the newest session records its way first. Rolling back needs
`rollback_0052_session_identities.sql` (if 0052 is in), then `rollback_0050_probation.sql`, before
deploying older code.

## Verification

`test_probation_postgres.py` (sessions through a linked way on probation, web and app, from
acceptance; a link not yet accepted held; an added way not on probation but unconfirmed, with the
removal rule and who may vouch; the shut and open routes for real; the time-out and the owner
around; yes, no and "this isn't my account"; one reader against another; the schema check),
`test_probation_migrations_postgres.py` (0050, 0052's backfill, deletions and validated check, the
rollbacks), `test_credential_policy.py` (the allow-list, every route requested on probation by
cookie and by bearer, the values refused on the open routes), `Probation.test.tsx` (the web).
