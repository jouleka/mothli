# ADR 0055 — Operating ways of signing in: the incident command, the sweep, deletion on request, and why a session ended

**Status:** Accepted (2026-12-04). With the default settings nothing a reader sees changes, except
that a device signed out by another device's action is now told why. `AUTO_LINK=on` stays refused
at startup until the notices' mail exists. Amends ADR 0041 (part 8: deletion), 0051, 0053, 0054.

## Context

Linking by address (ADR 0054) can be abused through a compromised mail provider or sign-in
connection. The sign-in service keeps its own logs for a day, so Mothli's records are the trail,
and the owner needs one command to list and undo what was linked since a suspect time. Links
nobody accepts must go even when nobody signs in again. A reader whose only way of signing in is
stopped can no longer reach "Delete my account", which the app stores require to stay reachable.
And a device signed out by the reader's own action elsewhere ("Sign out everywhere", removing a
way) should know it, to wipe what it holds; today every ended session gets the same bare `401`.

## Decision

### 1. The `identity_ops` role

A tools-only database role, non-superuser, `BYPASSRLS` (it must see every account's links, which
row-level security hides), inheriting nothing, run only in its own one-shot container
(`identity-ops`, `HOSTED_IDENTITY_OPS_DSN`), never by web or worker. It holds exactly:

| Table | Privileges | For |
|---|---|---|
| `external_identities` | SELECT, DELETE | listing links, removing one |
| `sessions` | SELECT, UPDATE | ending a removed way's sessions |
| `users` | SELECT | |
| `audit_events` | INSERT | `identity.unlink` |
| `identity_notices` | SELECT, INSERT, UPDATE | the owner's notice; answering the one that asked about the removed way |
| `address_link_events` | SELECT, DELETE | deleting the cap's day-old records |
| `identity_sweep` | SELECT, INSERT, UPDATE | recording the sweep's run |

The deployment's verify step runs its startup check, which refuses anything else. It takes no
account row lock (that would need UPDATE on `users`): each removal is one conditional delete, so
an acceptance or a confirmation that lands first wins, and a session made through a way while it
is being removed is refused at its first request (part 5).

### 2. `auto-links` (the incident command)

`python -m app.hosted.identities auto-links --since T [--connection email|apple|google]
[--client web|ios|android] [--include-confirmed] [--revoke]` lists ways linked automatically or by
a fresh code since `T`: owner id, identity id, connection, client (that of the first session made
through it), when, and state (`pending`, `young`, `confirmed`); never an address. Confirmed ones
only with `--include-confirmed`. With `--revoke`, each listed way is deleted, its sessions end
with reason `link_revoked`, the notice that asked about it is answered, `identity.unlink` with
`reason_code` `operator` pairs with its `identity.link` by the identity's id, and the owner gets a
notice (`identity_removed`, reason `operator`). A line says when an account is left with no way.

Incident order (runbook 4l): `AUTO_LINK=off`; `auto-links --since ... --revoke`; stop the method
if it is the cause (ADR 0053); disable the connection at the sign-in service.

### 3. The hourly sweep

`sweep-pending`, from the crontab at :15 through `deploy/report.sh` like the other scheduled jobs:
removes every link nobody accepted within 15 minutes, by the same function the sign-in and the
owner's session load use (ADR 0054), deletes `address_link_events` older than a day, and upserts
its run into `identity_sweep` (`last_ran_at`, `removed`, `pruned`), which `last-sweep` prints.
The watcher knows it as a job: a failure emails at once, and three quiet hours raise the existing
"no word from" alert. It runs whatever `AUTO_LINK` says, so the alert does not depend on the
setting either.

### 4. Deleting or restoring at the reader's emailed request

In the web container, with the web's own settings and roles:
`request-deletion --owner ID --challenge` (or `restore`) emails a code (8 characters from 31 that
cannot be misread, valid 72 hours) from the notices account to every address the account's ways
proved, replies going to `OPERATOR_CONTACT_EMAIL`. Only digests are kept, of the code and of each
address (`account_challenges`, an owner table under forced row-level security, read by the
sign-in role). `--confirm --authserv-id NAME < reply.eml` reads the saved reply and acts only when
the topmost `Authentication-Results` header was added by the operator's own provider (`NAME`), it
says `dmarc=pass` for the From domain and `dkim=pass` with an aligned signing domain, the From
address is one the code went to, and the reply quotes the code. Then the one code path of the
reader's own route: `delete_owner_account` (the owed Paddle cancel, the reader's jobs, the mark)
or `restore_account`, audited `account.delete` / `account.restore` with `reason_code` `operator`.
Five refused tries spend the code.

### 5. Why a session ended

`sessions.ended_reason` records why a session was ended early: `signed_out_everywhere`,
`identity_removed` (a way removed, "No, remove it" included), `link_revoked` (part 2),
`signed_out_remotely` (one session ended from another's list), `method_stopped` (the runbook's
clean-up after a stop). A request bearing that session's own token, by cookie or bearer, then
gets `401 {"detail": {"code": "session_ended", "reason": ..., "message": "Authentication
required"}}`; a session refused because its way is stopped right now gets `method_stopped`
without being ended. Signing out, expiry (absolute or idle, including a session revoked only after
it would have expired), a link nobody accepted, "This isn't my account", account deletion, a
token never issued and a forged one all get the same bare `401` as before. Nobody without the
real token can name the session's digest, so a revoked token stays indistinguishable from a
never-valid one to everyone else. Additive: the detail was a string and stays one in every other
case.

A session whose recorded way of signing in no longer exists is refused (and ended): it would
otherwise count as settled.

### 6. Mail

`app/hosted/mail.py` is the one interface for Mothli's own security mail (`Mail`, `Mailer`).
Without the notices account's settings the sender is `NoMailer`, which sends nothing and says
so; the challenge then refuses and keeps nothing. Tests use a recording sender; none reaches the
network. The sender itself is a later step.

## Schema (migration 0053, identity operations)

`sessions.ended_reason` with its check `NOT VALID`; `identity_notices.reason` gains `operator`;
`identity_sweep`; `account_challenges`. The sign-in role gains SELECT, INSERT, UPDATE and DELETE
on `account_challenges`; the new role is part 1's. Rollback:
`backend/scripts/rollback_0053_identity_operations.sql`.

## Configuration

`MOTHLI_DB_IDENTITY_OPS_PASSWORD` in `deploy/.env` (`deploy/setup.sh` makes it). The cron line
comes with `deploy/setup.sh cron`; the watcher needs a redeploy to know the new job.

## Verification

`test_identity_operations_postgres.py` (the role's exact rights and its startup check; listing
and revoking with every filter, the paired audit, the notice, the ended sessions' reason; the
sweep and its record; the challenge and every refusal of a reply; deletion and restore through
the shared function, audited; each ended-session reason, and none for expiry, signing out, an
unknown token or a session revoked after it expired), `test_identity_operations_migration_postgres.py`,
`test_deploy.py` (the role), `test_deploy_setup.py` (the cron line), `test_report_script.py` and
`watch.test.mjs` (the watcher's job).
