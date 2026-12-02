# ADR 0047 — Native clients: bearer sessions, credential policy per route, and old builds

**Status:** Accepted (2026-11-30). Design: the mobile repository's `docs/architecture/auth-and-api.md`
revision 2, after its security review (`docs/reviews/auth-billing-security-review.md`, cited as
SEC). Amends ADR 0020 (OIDC users and secure sessions), ADR 0029 (the log gate), ADR 0041 part 8
(account deletion) and ADR 0045 step 5 (the gate's order). Built in steps R1 to R4 (below); the
identity, consent and store-billing steps come later and say so here.

## Context

The iOS and Android apps (Expo / React Native) must sign a reader into the same Mothli account
they use on the web, and call the same API. Hosted Mothli was browser-only: one confidential
Auth0 client, `client_secret_basic`, sessions carried only by the `__Host-litlet-session` cookie,
and every write protected by the double-submit CSRF token (ADR 0020). An app cannot hold a
client secret, has no use for cookies, and must not be able to reach what only the web may do
(Paddle's checkout, cancel, keep and portal, SEC A1). Old app builds stay installed for months
after the API moves on.

## Decision

### 1. A second, public Auth0 client; Mothli verifies its ID tokens only

A Native application in the same Auth0 tenant, under the **same issuer string** as the web one
(`OIDC_ISSUER`), with Authorization Code + PKCE run by the app in the system browser. The app
posts the resulting ID token to Mothli and discards every Auth0 token. Mothli performs no token
exchange for it: `OIDCClient.validate_id_token(id_token, audience, nonce, now, not_before)` checks
the token with the **web's own client instance** (one discovery document, one JWKS cache, one
issuer), against the audience the caller passes. The web callback passes `OIDC_CLIENT_ID`, the
native sign-in `OIDC_NATIVE_CLIENT_ID`; the two must differ (startup refuses equal ones), so a token
issued to one client never passes as the other's. The `azp` rule is unchanged. `auth_time` is
read and kept on the native session as `authenticated_at`; when the token has none it is unknown
(NULL, never recent), and the token's `iat` never stands in for it (a silent sign-in mints a new
`iat`; Auth0 sends `auth_time` only when asked with `max_age` or `prompt=login`).

The discovery document and the JWKS are each fetched at most once a minute
(`JWKS_REFETCH_SECONDS`), the window starting at every attempt, successful or not: a token signed
by a key the cached JWKS lacks fetches it again only after the window, and while the provider
fails, requests in between are refused without asking it. Forged tokens cannot be turned into
requests to Auth0, whether it is healthy or failing. The cost, chosen fail-closed: after an Auth0
failure, sign-in (web included) may keep failing for up to a minute after Auth0 recovers.

### 2. Native sign-in: a stateless signed attempt, a single-use nonce, never a silent account

`POST /api/auth/native/start {platform, intent: "sign_in", max_age?: 0}` writes nothing. It
returns a nonce and an attempt `base64url(payload) "." base64url(HMAC-SHA256(NATIVE_ATTEMPT_KEY,
payload))`, the payload holding the nonce, platform, intent, `max_age` and 30 minutes of validity
(ADR 0020's figure). `max_age: 0` marks a step-up: the app sends `max_age=0` to Auth0.

`POST /api/auth/native/session {attempt, id_token, device_id}`, with the `X-Mothli-Client` header:

1. the attempt's MAC (constant-time), expiry, intent and platform (equal to the header's);
2. the ID token as in part 1, with the attempt's nonce, and issued no earlier than the attempt;
   for a step-up, it must also carry an `auth_time` no earlier than the attempt (less the skew),
   else it is refused. auth-and-api.md 4.4 allowed `iat` in its place for a step-up; this is the
   fail-closed choice, since Auth0 documents `auth_time` whenever `max_age` is sent;
3. the nonce's digest inserted once into `native_attempt_nonces`; a second use is a replay. Rows
   exist only for verified tokens; expired ones go on every insert;
4. `(issuer, subject)` resolved exactly as the web resolves it, but **never created** here;
5. a known identity gets a new session (part 3); an unknown one gets
   `409 {"detail": {"code": "identity_unknown", "provider", "create_ticket"}}`, the ticket being
   a random token whose digest keys a 15-minute `pending_identities` row of kind `create`, bound
   to the platform and install id that signed in. `POST /api/auth/native/create {create_ticket,
   device_id}` consumes it once and, only from that platform and install, creates the account as
   the web's first sign-in does (audit `reason_code` `ios_created` or `android_created`). A ticket
   presented from elsewhere is spent and refused. A ticket can do nothing else. Mothli never
   links by email, and an unknown identity is never attached to an existing account (SEC A4).

Every refused sign-in is `401 {"detail": {"code": "sign_in_failed"}}` and one static log line
naming the stage (at debug level for a missing client header or a malformed body, which anyone can
send). The bodies of these unauthenticated routes are read with a cap (8 KiB, 80 KiB) before they
are parsed (SEC N3): past it the answer is 413, and a malformed start is 422. The routes exist
only when `OIDC_NATIVE_CLIENT_ID` is set.

### 3. Bearer sessions in the same table; kinds never cross

The token is `mth_` + 256 random bits (43 base64url characters); only the SHA-256 of the 43
characters is stored, in `sessions.session_digest`, as for the cookie. `sessions` gains
`client_kind` (`web`, `ios`, `android`; existing rows `web`), `device_id` (the app's install id; not
a security binding), `identity_id` and `authenticated_at`. The session's CSRF digest is of a token
nobody is ever given. Lifetimes are the web's, in their own settings (30 days, 14 idle).

`authenticated_session` (ADR 0020's cookie lookup) changes only once native sign-in is configured:

- an `Authorization` header and the session cookie together: `401 credentials_ambiguous` (T3);
- an `Authorization` header alone: exactly `Bearer mth_<43>` plus a valid `X-Mothli-Client`, and
  the session is looked up **for that header's platform only**; anything else is no session, and
  never falls back to the cookie;
- the cookie alone: looked up for `web` only.

The repository filters `client_kind = ANY(kinds)` in SQL, so a web token sent as a bearer, or a
native token sent as the cookie, finds nothing. Logout, deletion (every session of the account in
one transaction), expiry, an inactive account and the pending-deletion gate apply to both kinds
unchanged. A native sign-in revokes the bearer token presented with it, as the web revokes its old
cookie. Its audit `session.login` carries `reason_code` `ios` or `android`.

### 4. Credential policy per route, explicit, fail-closed

`csrf_valid` is unchanged: the cookie and its double-submit token. `write_allowed` accepts a bearer
session or `csrf_valid`, and is used only where a route's policy says so. Every hosted route takes
its reader through one of:

| Dependency | Credential | Used by |
| --- | --- | --- |
| `_owner` | cookie or bearer | reads (GET) |
| `_writer_owner` (`_writer_mothli` for the gated three) | cookie + CSRF, or bearer | every write the apps need |
| `_cookie_csrf_owner` | cookie + CSRF; bearer is `403 web_only` | Paddle's checkout, cancel, keep, portal |
| `_recent_bearer_writer_owner` | as `_writer_owner`; a bearer session's `authenticated_at` (the provider's `auth_time`) must be within `RECENT_AUTH_SECONDS` (600), else `403 reauth_required` | `POST /api/account/delete` |
| `_bearer_owner`, `_bearer_owner_any_state` | bearer; cookie is `403 app_only` | store billing (billing's ADR 0048) |

`_csrf_owner` is gone (renamed `_cookie_csrf_owner`), so a route copied from an old pattern is
cookie-only. The routes that check the session in their body (session, logout, export, keep,
ending) take either credential; logout and keep use `write_allowed`. There is no CORS, and none may
ever be added for `/api/*`: a browser cannot send `Authorization` across origins without it.
`tests/hosted/test_credential_policy.py` walks every mounted route's dependency tree against a
declared table and sends every credential combination to every route; an undeclared route fails,
and a state-changing route can be declared public or any-state only from a reviewed list
(Paddle's webhook, the three native sign-in routes; logout and keep).

### 5. Old builds: `X-Mothli-Client` and HTTP 426

`X-Mothli-Client: platform=ios; version=1.4.0; build=57; update=<id>|embedded; runtime=<fp>`, strict
grammar, at most 256 bytes, unknown keys ignored. It is not a security boundary. Middleware before
authentication, the request limit and body parsing answers an `/api/` request whose build is below
`MOBILE_MIN_BUILD_<PLATFORM>`, or whose update id is in `MOBILE_BLOCKED_UPDATES`, with
`426 {"detail": {"code": "client_update_required", "platform", "min_build", "reason"}}`. A request
without the header (the web) or with one outside the grammar passes untouched (the latter cannot use
a bearer token). Exempt, so an old build can still leave: `/api/health/*`, `/api/client/config`,
`/api/auth/session`, `/api/auth/logout`, `/api/account/*`, `/api/billing/ending` (SEC N10,
App Store 5.1.1(v)), and `/api/auth/native/start` and `/session`, since deleting from the app needs
a fresh sign-in; `/api/auth/native/create` is not exempt. `GET /api/client/config`
(unauthenticated, `no-store` like every `/api/` answer) tells the apps each platform's minimum and
newest build, store address, `api_compat`, and `max_upload_bytes = min(EPUB_MAX_UPLOAD_BYTES,
EDGE_MAX_UPLOAD_BYTES - 64 KiB)` (the edge limits the whole multipart request).

### 6. Schema: migration 0045

`0045_native_sessions.sql` adds the four `sessions` columns, `oidc_login_attempts.intent` and
`session_id` (for the web's step-up and "add a sign-in method", later), and the tables
`native_attempt_nonces`, `pending_identities` (service tables, no owner) and `identity_notices`
(an owner table, forced RLS, erased by the purge, left out of the reader's copy for now). Revision
1's `native_login_attempts` and `identity_link_tickets` do not exist. Every `ADD COLUMN` has no
default or a constant one and both CHECKs are `NOT VALID`, so neither live table is rewritten or
scanned (a test compares `relfilenode` before and after); `lock_timeout` is 5 s. Billing takes 0047
and any sync tables 0048; consent takes 0046.

The sign-in role gains SELECT, INSERT, DELETE on the two service tables, nothing more. The
deployment always grants them and its `verify` step requires them; the web process requires them
at startup only once native sign-in is configured. DELETE on `external_identities` (removing a way
to sign in) and anything on `identity_notices` are granted with the identity step's code (R7),
not before (least privilege; auth-and-api.md 3.4 had listed them here).

### 7. AI consent: migration 0046, consent before the plan

The apps must ask before a reader's reading and questions go to the AI companies that write and
check Mothli's words (App Store guideline 5.1.2(i)). One answer per account, append-only in
`ai_consents (owner_id, id, seq, consent_version, decision, decided_at, client_kind)`: `granted`,
`declined` or `withdrawn`, for the version of the text and company list the reader saw
(`AI_CONSENT_VERSION`). The answer that holds is the one with the highest `seq`, an identity
column; each reader's answers are written one at a time under a lock, so `seq` is the order they
were given, and a clock stepped back can never make an earlier yes outrank a later no
(`decided_at` only says when). Forced RLS; the tenant role may SELECT and INSERT, never change or
remove an answer; the worker may SELECT. In the reader's copy (`your answers about AI.json`) and
erased by the purge. The migration writes no row: every existing account starts with no answer.

`GET /api/consent/ai` gives `{required_version, current, processors}` (the writer and the checker,
named from the same settings as the privacy page). `PUT /api/consent/ai {version, decision}` (cookie
with CSRF, or bearer) records `granted` only for the current version, and `declined` or `withdrawn`
for any version up to it; anything else is `422 {"detail": {"code": "ai_consent_version",
"version": <current>}}`. The same answer twice is kept once; each new one writes a content-free
audit line (`consent.grant`, `consent.decline`, `consent.withdraw`, reason the client kind), and a
"no" also cancels the reader's waiting companion jobs and asks running ones to stop, in the same
transaction. Both refuse a reader waiting to be erased, and both are exempt from the 426 update
gate (part 5), so an old build can always withdraw. `GET /api/auth/session` gains `ai_consent
{required_version, granted_version, decision}`, `client_kind` and `authenticated_at`.

**The rules** (`app/hosted/consent.py`), checked before the plan, so a refused reader is answered
`403 {"detail": {"code": "ai_consent_required", "version": N}}` before `402 mothli_plan`. A
reader's answer is in one of four states: none, a current yes (to `AI_CONSENT_VERSION` or later),
a stale yes (to an older version: the text or the companies changed since), or a no (`declined`
or `withdrawn`). "Gated routes" are every route behind the plan gate (both chats, the last scene,
the stored conversations, the cast, a person's card, the story so far and its progress);
"background work" is chapter notes, recollections and story memory, stopped both where the
routes ask for it and at the worker's claim, and never depending on the device.

| Answer | Client | `AI_CONSENT_REQUIRED_ON_WEB` | Gated routes | Background work |
|---|---|---|---|---|
| none | web (cookie) | off | the plan decides, as before | runs, as before |
| none | web (cookie) | on | 403 | stops |
| none | app (bearer) | off | 403 | runs |
| none | app (bearer) | on | 403 | stops |
| current yes | any | any | the plan decides | runs |
| stale yes | any | any | 403 | stops |
| no | any | any | 403 | stops |

Background work has no client: its row depends on the answer and the flag alone ("none, flag
off: runs" whichever device turned the page). A stale yes is a refusal everywhere, flag or not:
the reader answered, for a list of companies that is no longer the list, and nothing of theirs may
go to a company they were never asked about. Only a reader who has never answered anywhere is left
as before while the web does not ask. Residual, as accepted: before any answer, an app-only
reader's page turns can queue chapter notes and story memory (chapter text, nothing the reader
wrote: chapter notes read only a position from the conversation).

**A reply already under way finishes.** Consent is checked once per request, before the reply
starts. A withdrawal recorded while a reply streams does not cut it; it ends within the reply's
own time limit, as a background job already claimed finishes. Re-checking between sentences would
stop little: the writer is one call that produces the whole reply, and the calls after it check
sentences already written. Every request after the withdrawal is refused before any model is
called.

**The web.** `AI_CONSENT_REQUIRED_ON_WEB` stays off until the web asks every reader. Until then
the web shows a consent step only to a reader whose answer is a no or a stale yes (given in an
app), and wherever a Mothli route answers `403 ai_consent_required`: in place of each Mothli
panel, what is sent and to whom (the server's list) and "Agree". A reader who has never answered
sees the web exactly as before. Withdrawing on the web, and asking readers who never answered,
come with the web's full consent screen.

### 8. The API document the apps are built from

`backend/scripts/export_openapi.py` builds the hosted app with every switchable router mounted and
placeholder settings, and writes `backend/contract/openapi.hosted.json` (keys sorted, docstrings
left out: they are maintainers' notes, and Python 3.13 dedents them differently from 3.12). It is
never served. CI fails when the committed file is not the API as built, and on a pull request
compares the API with the base branch's file and refuses what would break an installed app. Paths
stay unversioned and changes additive.

Request models refuse unknown fields, so on the request side the check refuses anything that
makes a request valid before invalid now: an operation removed; a body, field or parameter newly
required; a media type no longer taken; a field removed; a type narrowed or changed; enum values
removed, or a field newly limited to some; a bound added or tightened (minimum, maximum, their
exclusive forms, lengths, item and property counts); a pattern, format or multipleOf added or
changed; items newly required to be unique; unknown fields newly refused. On the answer side,
wherever a route describes its answer: a 2xx answer or media type removed, a field removed or no
longer always present, a type changed or widened (null included). It compares through objects,
arrays and `X | None` alternatives, by name.

What it does not catch: answers the routes do not describe (most, today: their document says only
"some JSON"); new values of an enum in an answer (counted as additive); alternatives other than
`X | None` whose number changes; `allOf`, `not` and conditional schemas; header and cookie
parameters removed; error answers (4xx shapes); and any change in behaviour behind an unchanged
shape. Two ways round it are inherent and accepted: the checker runs from the pull request's own
tree, so a pull request can weaken it (review `scripts/export_openapi.py` as code that guards
releases); and anyone who can add the label `api-break-approved` skips it, which needs triage
rights on the repository. The native sign-in routes, which read their own bodies, describe them in
the document; the consent routes describe their answer and their 422.

## Amendments

- **ADR 0020.** Sessions are no longer cookie-only: opaque bearer sessions for native clients live
  in the same table, marked by `client_kind`, and kinds cannot cross. A second, public Auth0 client
  exists, for which Mothli verifies ID tokens only; `client_secret_basic` stays for the web
  client. Native attempts are stateless and signed, last 30 minutes, and their nonces are single
  use. CSRF stays exactly as written for cookies; bearer is accepted only by the named
  dependencies. `sessions.authenticated_at` (the provider's `auth_time`, never `iat`) defines
  recent authentication. The sign-in role's table list is as in part 6. (To come with the identity step: an account may hold several
  identities; adding one needs recent authentication and a confirmation naming both; removing one
  is self-service and never the last.)
- **ADR 0029.** Seven new static lines, `native sign-in refused: <stage>`, in the approved set
  (two of them logged at debug level). No
  token, ID token, nonce, attempt, ticket, subject or address is ever a logging argument. The web
  runs with `--no-access-log`; Caddy has no `log` directive.
- **ADR 0041 part 8.** Deleting the account with a bearer session needs the provider's `auth_time`
  within `RECENT_AUTH_SECONDS`; otherwise `403 reauth_required`, and the app runs a step-up
  sign-in (`max_age: 0`) first, which an old build may also do (the
  deletion also schedules the Paddle cancel, so a stolen token must not reach it). The web is
  unchanged. A bearer session of a deleting account gets the pending-deletion refusal on every
  reader route, as a cookie does; session, logout, keep, export and ending stay open to it.
- **ADR 0045 step 5.** Decided here, built with the consent step (R6): consent is checked before
  the plan, so the refusal order is `403 ai_consent_required`, then `402 mothli_plan`.

## What is built, and what comes later

Built (R1 to R4): parts 1 to 6; (R6) part 7; (R5) part 8. Not yet: identity listing, adding (with web `max_age=0` step-up and
`intent` on the web attempt), removing (and its grants), notices in `/api/auth/session` and "sign out everywhere"
(R7, gated on the staging test that the web and native clients receive the same `sub`; Plan B is a
signed `https://mothli.com/user_id` claim); the web's consent screen, then
`AI_CONSENT_REQUIRED_ON_WEB=true` (R6b), with Paddle's checkout refusing without consent from then
on; store billing (R8, ADR 0048), whose `store/prepare` refuses without consent; response
descriptions for the routes that have none. `POST /api/auth/native/start` accepts only `sign_in` until R7.

## Configuration

`OIDC_NATIVE_CLIENT_ID` (unset: everything native is off and the `Authorization` header is ignored
as before), `NATIVE_ATTEMPT_KEY` (32 random bytes, base64), `NATIVE_SESSION_ABSOLUTE_TTL_SECONDS`,
`NATIVE_SESSION_IDLE_TTL_SECONDS`, `RECENT_AUTH_SECONDS`, `MOBILE_MIN_BUILD_IOS`,
`MOBILE_MIN_BUILD_ANDROID`, `MOBILE_BLOCKED_UPDATES`, `MOBILE_LATEST_BUILD_*`,
`MOBILE_STORE_URL_*`, `EDGE_MAX_UPLOAD_BYTES`. Defaults keep the feature off and refuse no build.
`AI_CONSENT_VERSION` (default 1) and `AI_CONSENT_REQUIRED_ON_WEB` (default false), read by the web
and the worker.
The Cloudflare rate-limiting rule for sign-in covers `/api/auth/native/` (runbook).

## Rollout and rollback

Each step deploys alone and leaves the web unchanged; `test_auth_callback.py` stays green and
unedited. R2's code is compatible with the web as it is. Rolling back after 0045 needs
`backend/scripts/rollback_0045_native_sessions.sql` (it revokes native sessions, drops the new
tables and columns, and removes the migration row) before deploying the older code, whose
`migrate` step re-grants every role and re-marks the schema (the readiness check compares the
whole migration history, so the older code is not ready on a 0045 database). Rolling back only the
code of R3 signs every app user out; their tokens, sent as cookies to older code, would find a
session but never pass a CSRF check, and the rollback script revokes them.

## Residual risks, stated

- **Look-alike apps (T9).** A malicious app rendering Auth0 in its own WebView can obtain a native
  ID token for a reader who signs in with Apple inside it (Google refuses embedded user agents).
  Accepted for v1 pending the owner; app attestation is the first item after launch. A stolen
  session cannot reach Paddle, delete the account without a fresh sign-in, or (R7) add a way to
  sign in.
- **A stolen app token** stays usable (except for Paddle and deletion) until it expires or the
  account is deleted; "sign out everywhere" comes with R7, until then an operator can revoke app
  sessions with one SQL statement (runbook 4e).
- **One credential per request** means a browser that sends any `Authorization` header with its
  cookie (a staging site behind HTTP basic authentication, say) is refused once native sign-in is
  on. No production path does.
- **The client header is not a security boundary**; a lying client only lies about compatibility.

## Verification

`test_native_oidc.py` (audience both ways, issuer forms, nonce, `iat` floor, signature, `auth_time`
never replaced by `iat`, step-up freshness, the JWKS and discovery throttle with a healthy and a
failing provider), `test_native_attempts.py`, `test_client_version.py` (grammar, 426, exemptions, header-less
requests unchanged on every route, configuration, settings), `test_credential_policy.py` (the walk),
`test_native_auth_postgres.py` (sign-in, same `sub` same owner, replay, refusals leave no rows,
silent sign-ins never recent, step-up, create tickets bound to their install, an old build
deleting its account,
forged attempts cost the provider nothing, kinds, logout, expiry, step-up deletion, the
pending-deletion walk with a bearer token, unknown identities, RLS across a web and a native reader,
nothing secret logged, startup role check) and `test_native_sessions_migration_postgres.py`
(no rewrite of live tables, rollback round trip). Part 7: `test_mothli_gate.py` (consent before the
plan, the web unchanged until it asks, an unreadable answer serves nothing),
`test_ai_consent_postgres.py` (the routes, history and audit, isolation by RLS, 403 before 402 for
the app on every gated route, versions, background work stopped at the queue and the claim, the
copy), `test_ai_consent_migration_postgres.py` (no answer for existing readers, rollback round
trip), and the export, purge and pending-deletion walks. Part 8: `tests/contract/test_mobile_contract.py`.
