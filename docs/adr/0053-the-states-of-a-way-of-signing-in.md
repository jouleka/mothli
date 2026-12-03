# ADR 0053 — The states of a way of signing in

**Status:** Accepted (2026-12-03). Built. With the default settings nothing a reader sees changes:
Google is open, nothing else is named, and the only difference is that the provider's own sign-in
page is now asked for Google by name. Amends ADR 0050 and ADR 0051.

## Context

ADR 0050 opened a way of signing in (Google, Apple, an emailed code) to everyone or to nobody, and
ADR 0051 added preview accounts. That leaves no good answer for two real cases:
- **Closing a way that readers use.** Taking it out of `SIGN_IN_METHODS` strands every reader who
  signs in only that way.
- **An emergency.** If a way is compromised (the email provider, the Apple connection), every
  sign-in, session and step-up through it must stop at once, while the account's other ways go on.

Whether a way is closed must also never be read from whether identities of it exist: the owner's
own preview identity would otherwise turn a preview into a public way the day the preview ends.

## Decision

### 1. Four settings, five states

| State | Set by | New accounts, adding a way | Its identities sign in and step up | Its sessions | On the sign-in screen |
|---|---|---|---|---|---|
| **Stopped** | `SIGN_IN_STOPPED` | refused (`stopped`) | refused (`stopped`) | refused on every request | no |
| **Open** | `SIGN_IN_METHODS` | yes | yes | live | yes |
| **Closed to new readers** | `SIGN_IN_METHODS_EXISTING` | refused (`existing_only`) | yes | live | under "More ways to sign in" |
| **Preview** | `SIGN_IN_PREVIEW_METHODS` (with `SIGN_IN_PREVIEW_OWNERS`) | preview accounts only | preview accounts only | live | on a preview account's own devices |
| **Not open** | none of these | refused (`not_open`) | refused (`not_open`) | — | no |

Stopped wins over every other setting; then open; then closed to new readers; then preview. A way
in none is not open, whatever identities of it exist. At startup, `SIGN_IN_METHODS`,
`SIGN_IN_METHODS_EXISTING` and `SIGN_IN_PREVIEW_METHODS` may not name the same way, and each names
only `google`, `apple` or `email`; `SIGN_IN_STOPPED` may name any.

### 2. The order at every entry point

The web's return from the provider, the apps' `/api/auth/native/session` and
`/api/auth/native/create`, after the ID token is verified:
1. a connection that is no way at all (`auth0|`, enterprise, anything else): refused, before any
   lookup;
2. a stopped way: refused, before any lookup;
3. an open way: on as before (an unknown identity makes an account on the web, a ticket in the
   apps);
4. otherwise the read-only lookup of the identity's account (never the web's resolve, which
   makes accounts and refreshes profiles): a known identity of a way closed to new readers, or of
   a preview way for a preview account, signs in; anything else is refused with the way's reason.

`/api/auth/native/create` makes an account only through an open way. The refusal says why:
`403 {"detail": {"code": "method_closed", "reason": "not_open" | "existing_only" | "stopped"}}` in
the apps, and the landing `/?signin=not-open`, `/?signin=existing-only` or
`/?signin=stopped&way=apple` on the web. The reason belongs to the way, not the person; whether an
identity is known shows only to whoever holds its valid ID token, so it is no way to learn who has
an account.

### 3. Stopped reaches every use

- A session made through a stopped way is refused on every request, cookie and bearer alike
  (`authenticate_session`); a session that records no way (made before sessions recorded it) counts
  as Google's. Sessions through the account's other ways go on.
- Signing in, stepping up and adding a way through it are refused, known identity or not; a way
  held for confirmation through it is not added.
- It is left out of every list: the open ways, the ways closed to new readers, the preview ways,
  and the account's own ways.
- Its sessions are refused, not ended: the runbook's clean-up ends them, so that lifting the stop
  revives nothing someone else may hold.
- Its identities are never candidates for linking by address (the later step that links reads
  `Settings.method_state`).
- A way of a stopped method is not confirmed ("Yes, this was me") while the stop is on, whoever
  asks: `409 {"detail": {"code": "method_closed", "reason": "stopped"}}`. A way joined while its
  method may have been compromised never becomes permanent, nor gains the power to remove older
  ways, during the stop. "No, remove it" stays open.

**A stop is visible to anyone.** `GET /api/auth/login?method=apple` lands an anonymous caller on
`/?signin=stopped&way=apple`, so the stop is public as soon as it is set. That is kept: the public
configuration already shows the same thing (the way leaves `sign_in_methods` the moment it stops),
and the landing is what lets a reader whose only way it is read "switched off for now ... write to
us", where "isn't available yet" would mislead them. Answering `not_open` to callers without a
session would hide nothing the configuration does not already show.

### 4. What the screens are told

- `GET /api/client/config` and `GET /api/site` gain `sign_in_methods_existing` (the ways closed to
  new readers, less stopped ones); `sign_in_methods` already leaves stopped ones out.
- `/api/auth/session` gains `methods`: the methods of the account's own ways a step-up will
  actually accept now (open, closed to new readers, or preview for a preview account: never a
  stopped way, never a way no longer open at all, such as a former preview way, and never an
  unconfirmed way). Deleting the account offers a step-up only through these. For a preview account only, it also gains
  `preview_methods`: the preview ways not open to everyone, less stopped ones.
- The web shows Mothli's buttons for the open ways as before, and a quiet "More ways to sign in"
  line with the ways closed to new readers and this device's preview ways (marked "Preview"). A
  device keeps a preview account's `preview_methods` after signing out, and drops them when a
  session no longer names them, on "Sign out everywhere" and when the account is deleted. The
  refusals use wording 10: "This way of signing in isn't available yet."; "This way of signing in
  is only for readers who already use it. Choose another way to start your account."; "Signing in
  with Apple is switched off for now. Sign in another way, or write to {contact} if this was your
  only way in."
- `GET /api/auth/login` accepts an open way, a way closed to new readers, or a preview way (the
  return decides who). **Without `method` it asks the provider for Google**, so the provider's own
  page never lists a way that is enabled there but not open here. A step-up accepts any way the
  account's identities may still sign in with; adding a way, only a way open to the account.

## Amendments

- **ADR 0050.** A way is open, closed to new readers, preview, stopped or not open (part 1), and
  the order of checks is part 2's. `/login` without `method` sends Google.
- **ADR 0051.** The ways an account may add exclude stopped ways and ways closed to new readers.

## Configuration

`SIGN_IN_METHODS` (default `google`), `SIGN_IN_METHODS_EXISTING` (empty), `SIGN_IN_STOPPED`
(empty), `SIGN_IN_PREVIEW_OWNERS` and `SIGN_IN_PREVIEW_METHODS` (empty). The runbook (4i) says how
to move a way between states and what to do in an emergency.

## Verification

`test_method_states_postgres.py` (the defaults; a way closed to new readers keeping its readers,
on the web and in the apps, and letting nobody new in, by sign-in, ticket or addition; the
known-or-unknown difference shown only for a valid token; a stopped way refusing sign-in,
step-ups, sessions by cookie and bearer and a held addition, while the account's other ways go on;
sessions that record no way stopped with Google; the runbook's clean-up; a connection that is no
way refused before any lookup; preview methods told to preview accounts only; the account's own
ways, without an unconfirmed one; a stopped way's identity not confirmed; a former preview
account's preview way neither signing in nor offered; a connection that is no way never looked up;
the startup checks), `test_sign_in_methods_postgres.py` (reasons and the default
connection), `SignIn.test.tsx` (the web).
