# ADR 0050 — Ways of signing in: which are accepted, and what an address proves

**Status:** Accepted in part (2026-12-03). Parts 1 to 4 are built. Parts 1 and 2 are off by
default (Google only, as before); parts 3 and 4 run at every sign-in and, while every account has
one Google identity, change what a reader sees only where a token carries no name (part 4).
Linking accounts by email address is not decided here; it comes with its own steps (part 6). Amends ADR 0020 (OIDC users and secure
sessions) and ADR 0047 (native clients). ADR numbers 0048 and 0049 are kept for the store-billing
and reader-host records.

## Context

Mothli signs readers in with Google through one OpenID Connect provider (Auth0), on the web and in
the apps (ADR 0047). Readers asked for Sign in with Apple and for signing in with an emailed code,
and for one account whichever way they use. Before any of that can open, the server must know
which ways it accepts, refuse the rest, and keep what a later step needs to decide whether two
ways belong to one person: each identity's email address in one canonical form, and how much that
address proves about who is signing in now.

Until now the server accepted any identity the provider vouched for, whichever connection at the
provider it came from, including the provider's own username-and-password database, which Mothli
never offered. And every sign-in overwrote the account's name and email with that identity's,
falling back to the address when no name came: with several ways of signing in, the account would
show whichever was used last, and Apple, which sends a name only on the first authorization, would
leave an address as the name.

## Decision

### 1. Methods and the allow-list (`SIGN_IN_METHODS`)

A method is the reader-facing name of a way of signing in, mapped to one connection at the
provider: `google` to `google-oauth2`, `apple` to `apple`, `email` to `email` (the provider's
passwordless one-time code). The connection is the prefix of the ID token's `sub`.

`SIGN_IN_METHODS` (default `google`) lists the open methods. After an ID token has been verified,
and before the identity is looked up, recorded or created, a token whose connection is not an open
method is refused: on the web, the "sign in again" landing with the static log line
`sign-in return failed: method closed`; in the apps, `403 {"detail": {"code": "method_closed"}}`
(and `native sign-in refused: method closed`). A create ticket issued while its method was open is
refused the same way once it closes. Any other connection (the password database `auth0|`
included) is never a method, so it is refused whatever the setting says.

### 2. Choosing the method from Mothli's own screens

`GET /api/auth/login` takes an optional `method`. An open method sends the reader straight to its
connection (`connection=` on the authorization request); a closed one lands on "sign in again"
without reaching the provider or writing an attempt. Without `method`, the provider's own page, as
before. `GET /api/site` and `GET /api/client/config` say which methods are open, in the order the
screens show them (Google, Apple, email).

The web keeps today's single button while Google alone is open. Once another method is open, it
draws Mothli's own button for each ("Continue with Google", "Sign in with Apple", "Continue with
email"), all the same size, each going to `/api/auth/login?method=…`. The public pages written for
visitors without JavaScript keep the single button (the provider's page then offers its ways).

### 3. What an address proves (migration 0047)

At every sign-in the identity's row records its address in one canonical form
(`email_normalized`), its worth (`email_strength`) and when (`email_checked_at`), by one function
(`app/hosted/auth/addresses.py`) that every later use will share.

Normalisation fails closed: any address it cannot put in exactly one form has none, and takes
part in no match.
- Unicode NFC; surrounding space removed.
- The domain lowercased and converted to IDNA (punycode). Python's codec is IDNA 2003, which maps
  some characters onto others (`ß` to `ss`, full-width letters to ASCII); a domain that does not
  come back as itself is refused rather than folded. A domain already in punycode gives the same
  form as its Unicode spelling.
- The local part lowercased if it is ASCII; otherwise no form.
- Nothing else is folded: dots and `+tags` are kept, `googlemail.com` is not `gmail.com`, and a
  trailing dot gives another string.
- Quoted local parts, comments and domain literals (any of `"()[]\,;:<>`) have no form: each
  would be a second form of one mailbox.

Worth: `strong` when the person signing in can read that mailbox now, as far as Mothli can tell;
`weak` when the address was verified once but may have changed hands; `none` otherwise.

| Connection | Strong | Weak | None |
|---|---|---|---|
| `email` (one-time code just entered) | verified | — | unverified, missing |
| `google-oauth2` | verified `gmail.com` | any other verified domain (`googlemail.com` and company domains included) | unverified, missing |
| `apple` | verified, not private, `icloud.com`, `me.com`, `mac.com` | any other verified address (Gmail through Apple included) | unverified, missing, the private relay |
| anything else | — | — | always (and refused, part 1) |

Apple may send `email_verified` and `is_private_email` as strings: only `true` and `"true"` count.
An address is private when the token says so or its domain is `privaterelay.appleid.com`. Whether
an emailed code's identity is verified as expected, and whether iCloud addresses are never
reissued, are checked on the live service before either method opens; until then neither is open.

The migration adds the three columns without rewriting the table and records nothing for existing
identities: each is recorded at its next sign-in. A backfill, by the same function, comes with the
step that first reads them.

### 4. The profile rule

The account's name and email follow its earliest identity only (by `linked_at`), so another way of
signing in (an Apple relay address, say) never changes what the account shows; each identity's
own row still records its own address. A name is taken only when the token carries one, and never
when it is an email address: a later token without a name (Apple after the first authorization)
leaves the name as it is, and a new account whose token names nobody is "Reader", never its
address or its subject. For an account with one identity, which is every account today, the only
change is that a token without a name no longer replaces the name with the address.

### 5. What is the same

The web callback and native sign-in resolve identities exactly as before: a known identity signs
in, an unknown one creates an account on the web and gets `identity_unknown` in the apps. Nothing
links accounts. A web session now records the identity it was made through
(`sessions.identity_id`), as the apps' sessions already did; sessions made before keep none, and
requiring one is a later step's.

### 6. Later, not decided here

Linking a new way of signing in to an existing account by a proven address, the reader's setting
for it, a probation for newly linked ways, adding and removing ways of signing in, and notices of
each, each with its own record. They will read what part 3 records. (Adding and removing, the
setting and the notices: ADR 0051.)

## Amendments

- **ADR 0020.** Email is still neither an account key nor constrained; it is now also recorded per
  identity in a canonical form with its worth (part 3). The account's profile follows its earliest
  identity (part 4) rather than the latest sign-in. Identity linking stays out of scope here.
- **ADR 0047.** The apps' sign-in refuses a connection that is not an open method with
  `method_closed` (part 1), and `/api/client/config` gains `sign_in_methods` (part 2). Apple, when
  it opens, signs in through the provider's web flow in the system browser, like Google, so the
  attempt nonce of ADR 0047 part 2 stays the one replay defence.

## Configuration

`SIGN_IN_METHODS` (default `google`). Opening a method also needs it to exist and be enabled at the
provider (runbook 4f).

## Rollout and rollback

Deploying changes nothing a reader can see while `SIGN_IN_METHODS=google`, provided every existing
identity is a Google one; the runbook gives the query to check before the first deploy. Rolling back
after 0047 needs `backend/scripts/rollback_0047_identity_addresses.sql` before deploying older code
(the readiness check compares the whole migration history); only the recorded worth is lost.

## Verification

`test_sign_in_addresses.py` (normalisation, worth, methods, claims as strings, display names,
settings), `test_sign_in_methods_postgres.py` (refusal on the web and in the apps for each other
connection, nothing recorded; `/login?method=`; the worth recorded and refreshed at sign-in; the
profile rule; the identity on a web session), `test_identity_addresses_migration_postgres.py`
(no rewrite, rollback round trip), the web's `SignIn.test.tsx` and `site.test.ts` (one door while
Google alone is open; a button per method otherwise).
