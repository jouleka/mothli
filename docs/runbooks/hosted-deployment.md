# Running Mothli on your server

Plain steps for running the many-reader version of Mothli on one server behind Cloudflare.
Every command is typed on the server, in the folder where Mothli is checked out (`~/mothli` below),
unless a step says otherwise. Words in CAPITALS inside a command are yours to replace.

How it fits together:

```
reader --HTTPS--> Cloudflare --tunnel--> tunnel --> proxy --> web --> database
                                                  (the app's pages)   worker --> database
```

Nothing on the server listens to the internet. The `tunnel` container calls out to Cloudflare,
and Cloudflare sends readers through it. Cloudflare handles the HTTPS certificate. The database
is reachable only by the Mothli containers.

## 1. What to prepare

You need these before the first deployment. Write each value into the two settings files in
step 2, never into an email, a chat or a document.

1. **A server** (VPS) running Ubuntu 24.04 or Debian 12, with at least 2 CPUs, 4 GB of memory
   and 40 GB of disk to start. Its size is your decision.
2. **Docker** on the server: follow <https://docs.docker.com/engine/install/> for your system,
   then check:
   ```
   docker compose version
   ```
3. **A domain** you control, added to your Cloudflare account (for example `read.YOURDOMAIN`).
4. **A Cloudflare tunnel**: Cloudflare dashboard > Zero Trust > Networks > Tunnels > Create a
   tunnel > Cloudflared. Name it `mothli`. Copy the **token** it shows (the long text after
   `--token`). Under "Public hostname", add your domain with service **HTTP** and URL
   **`proxy:8080`**.
5. **Cloudflare settings** for the domain:
   - SSL/TLS > Overview > Configure: **Full (strict)**.
   - SSL/TLS > Edge Certificates: **Always Use HTTPS** on.
   - Caching > Cache Rules: one rule with the expression
     `(starts_with(http.request.uri.path, "/api/"))`, action **Bypass cache**.
   - Security > Security rules > Rate limiting rules: one rule for the sign-in addresses
     only, with the expression
     `(http.request.uri.path eq "/api/auth/login") or (http.request.uri.path eq "/api/auth/callback") or (starts_with(http.request.uri.path, "/api/auth/native/"))`,
     5 requests per 10 seconds per IP address, action **Block** for 10 seconds. (The free plan
     offers only a 10 second window and one rule.) Not all of `/api/auth/`: the app asks
     `/api/auth/session` on every page load, so a limit there could block a household or an
     office whose readers share one address. The last part covers the phone apps' sign-in
     (step 4e); it does no harm before the apps are switched on. A server made before it: edit
     the rule and add that part.
6. **The sign-in service** (any OpenID Connect provider). Create a "web application" there with:
   - redirect (callback) address `https://YOURDOMAIN/api/auth/callback`
   - scopes `openid profile email`
   - Note its **issuer** address, **client ID** and **client secret**. Copy the issuer exactly
     as the service shows it, including a slash at the end if it has one.
   - **If the service is Auth0:** choose the application type **Regular Web Application**. The
     issuer is `https://<your tenant domain>/`, with the slash at the end (for example
     `https://your-tenant.us.auth0.com/`). In the application's settings, set the token
     endpoint authentication method to **Basic**: Mothli sends the client secret that way,
     and sign-in will not work with any other choice.
7. **The two AI accounts, for Mothli's chat** (optional): the **writer**, which writes Mothli's
   replies (an OpenAI key, or an Anthropic key instead), and the **checker**, Jev, run by
   TypeSafe, which checks every sentence against what the reader has read before it is shown (a
   TypeSafe key). You pay for both. Mothli runs without them: readers read, keep their place,
   highlights, notes and bookmarks, and use the free library, and the app shows no chat at all.

## 2. First deployment

`deploy/setup.sh` writes the two settings files for you: it makes every password and key, writes
the values you give it, and never shows a password or a key on the screen. You can run it again
at any time: it never changes a value that is already there.

1. Get the code (the folder can be anywhere; `~/mothli` is only the example used here):
   ```
   git clone https://github.com/jouleka/mothli.git ~/mothli
   cd ~/mothli
   ```
2. Make the two settings files, `deploy/.env` and `deploy/app.env`. Put your own values in place
   of the words in capitals:
   ```
   deploy/setup.sh --domain YOURDOMAIN --oidc-issuer ISSUER --oidc-client-id CLIENT_ID
   ```
   It makes both files readable by you alone, makes the nine database passwords and the key that
   encrypts every book file (`HOSTED_STORAGE_FILESYSTEM_KEY`), and writes your domain and the
   sign-in service's issuer and client ID (step 1.6). Leave out a value you do not have yet: it
   asks for each one it is missing (press Enter to skip one). `deploy/setup.sh --help` lists the
   values it can take later, including who runs Mothli (step 4d) and the R2 address
   (step 4.1).
3. Paste the two values only you have. Copy the value first, then run the command and paste.
   Each command asks for one value and hides what you paste:
   ```
   deploy/setup.sh set CLOUDFLARE_TUNNEL_TOKEN
   deploy/setup.sh set OIDC_CLIENT_SECRET
   ```
   The token is the one from step 1.4 (copying Cloudflare's whole install command is fine: the
   token is kept from it); the client secret is from your sign-in service. Each command answers
   `... looks right`, or writes nothing and says what kind of value it expected. To change a value
   later, run the same command: it asks before it replaces anything.

   **For Mothli's chat**, paste the two AI keys the same way, the writer's last:
   ```
   deploy/setup.sh set TYPESAFE_API_KEY
   deploy/setup.sh set OPENAI_API_KEY
   ```
   (or `deploy/setup.sh set ANTHROPIC_API_KEY` in place of the OpenAI key). Everything else the
   chat needs is already set. Then turn on the job worker, which writes Mothli's notes on
   finished chapters, what it remembers about readers and its notes on every book's story (step
   4b):
   ```
   deploy/setup.sh worker on
   ```
   It refuses, saying why, until both keys are in; `deploy/setup.sh worker off` turns it off
   again. Leave both keys empty and the server starts without a chat (and without the worker line).
   Fill in only one and the web process stops at startup with a line naming the missing one
   (step 7 below).
4. Check what is still missing:
   ```
   deploy/setup.sh check
   ```
   It lists settings by name only, never a value, in two lists, each with what to do. The first
   list, "Still needed before Mothli can start", must be gone: then it says
   `Ready to start: nothing needed to start is missing.` The second list, "Needed later", is for
   the backups, Polar and the chat, in steps 4 and 4c.
5. **Copy both files somewhere safe and offline now** (a password manager or an encrypted USB
   stick). Without `HOSTED_STORAGE_FILESYSTEM_KEY` no book can ever be read again, backups
   included.
6. Build and start:
   ```
   docker compose -f deploy/compose.yaml up -d --build --wait
   ```
   The first build takes several minutes. `--wait` returns when everything is healthy. This
   starts only Mothli's own containers (the project is called `mothli`); nothing else on the
   server is touched.
7. Put Mothli's ten scheduled jobs in the server's crontab: the nightly backup at 03:00 (step
   4), the daily erasing of deleted accounts at 04:00 (step 4a), the hourly check of plans with
   Polar at :30 (step 4c), the hourly sweep of unaccepted links at :15 and the notice email every
   10 minutes (step 4l), the hourly check of plans bought in the apps at :45 (step 4m), the check
   that the AI answers every three hours at :05, the daily check for books whose notes have
   stopped at 05:20 and the check for server errors every 10 minutes (all step 6a), and the hourly totals for your dashboard at :50 (step 6c; it
   does nothing until you set it up):
   ```
   deploy/setup.sh cron
   ```
   It adds ten lines, each marked `# mothli-setup:...`, with this folder's real path, and leaves
   every other line of the crontab alone. Running it again replaces those ten and nothing else.
   `deploy/setup.sh cron --show` prints them without changing anything; `crontab -l` shows the
   whole crontab. Until step 4.1 is done, `deploy/backups/backup.log` says
   `BACKUP FAILED while checking the backup key` every night, and until Polar's API key is in
   (step 4c), `deploy/backups/polar-check.log` says `POLAR_API_KEY and HOSTED_BILLING_DSN are
   required` every hour, and until a store is switched on (step 4m),
   `deploy/backups/store-check.log` says `checked 0, changed 0, failed 0 (no store is switched
   on)`. All are expected then and change nothing. Each of the first nine lines runs its job
   through `deploy/report.sh`, which leaves the job and its log as they are and, once the alerts
   are set up (step 6a, after the first backup works), emails you when a job fails or goes quiet.
8. Check it (step 6 below), then open `https://YOURDOMAIN` and sign in.

**By hand, if you ever need to** (to repair a file, say): every password is
`openssl rand -hex 32`, the book files' key is `openssl rand -base64 32`, and both files are
edited with `nano deploy/.env` and `nano deploy/app.env` (then `chmod 600 deploy/.env
deploy/app.env`). Never make a new `HOSTED_STORAGE_FILESYSTEM_KEY` for a server that has books:
take it from your offline copy.

## 3. Updating

```
cd ~/mothli
git pull
docker compose -f deploy/compose.yaml up -d --build --wait
```

If the update adds or changes public pages (guides, comparisons, library pages), tell search
engines once it is up. It reads the live sitemap and sends every address through IndexNow (Bing,
Yandex, Seznam, Naver); it sends nothing about readers:

```
deploy/indexnow.sh
```

Google doesn't use IndexNow: it rereads `sitemap.xml` on its own, or resubmit it in Search Console.

The `migrate` step runs first on every start: it updates the database and resets every
database permission to exactly what the code expects. If it fails, the new web process does not
start; see "When something is wrong".

An update can need a new line in the settings files. After `git pull`, and before `up`, run:

```
deploy/setup.sh
deploy/setup.sh check
```

The first adds any new password the update needs (the update that brought Polar's messages
needed `MOTHLI_DB_BILLING_PASSWORD`, for example) and changes nothing else; the second names
anything left for you. Without a needed line Compose stops with `set ... in deploy/.env` and
nothing changes.

## 4. Backups (every night, to Cloudflare R2)

Every night at 03:00 the server makes one backup file and puts it in a private Cloudflare R2
bucket, `mothli-protected-backups`. The newest 14 are kept there; older ones are removed, but only
after the new one has arrived whole. The app keeps running while it happens.

**What is in a backup:** the whole database (accounts, everything readers keep in their books,
their conversations with Mothli, Mothli's chapter notes and story memory, spend records, the
audit log) and the readers' book files. Story memory is in it on purpose: making it again would
cost about $2.60 for every 30 chapters.

**What is not, on purpose:** the two settings files `deploy/.env` and `deploy/app.env` (they hold
the keys; keep your offline copy from step 2.5), the app stores' two key files in
`deploy/store-keys/` once a store is switched on (step 4m; keep them with that offline copy), the
database passwords and roles (made again from `deploy/.env` when you restore), the app itself (it
is in git) and the logs.

**Every backup is encrypted on the server before it leaves it**, with the backup key,
`MOTHLI_BACKUP_ENCRYPTION_KEY` in `deploy/.env` (you make it once, in step 4.1). What sits in R2
is unreadable without that key, and the key is never sent to R2 and never in git: anyone who gets
the R2 token, or into your Cloudflare account, gets files they cannot open. Inside the backup the
book files are encrypted a second time, as on the server, with `HOSTED_STORAGE_FILESYSTEM_KEY`
from `deploy/app.env`.

**So two keys open a backup, and both are in your offline copy of the settings files** (step 2.5):
the backup key in `deploy/.env` and the book files' key in `deploy/app.env`. **If you lose the
backup key, every backup is lost with it**: nobody, not Cloudflare and not whoever looks after the
code, can open them. There is nothing new to keep somewhere else: keep your offline copy of
`deploy/.env` up to date (step 4.1 tells you when) and it holds the key. Never make a new backup key
over the old one: the new one cannot open the backups made before it.

### 4.1 Once: the bucket and its key, in Cloudflare

1. Cloudflare dashboard > **R2 Object Storage** > **Create bucket**. Name it
   `mothli-protected-backups`, leave the location on Automatic, and create it. Leave "Public
   access" off (it is off unless you turn it on).
2. Back on the R2 page: **Manage API tokens** (the "API" button) > **Create Account API token**.
   - Name: `mothli-backups`
   - Permissions: **Object Read & Write**
   - Specify bucket(s): **Apply to specific buckets only** > `mothli-protected-backups`
   - TTL: Forever
   Then **Create Account API Token**.
3. Cloudflare now shows the token's values **once**. Keep that page open, and on the server paste
   each one (each command asks for its value and hides what you paste):
   ```
   deploy/setup.sh set MOTHLI_BACKUP_ACCESS_KEY_ID
   deploy/setup.sh set MOTHLI_BACKUP_SECRET_ACCESS_KEY
   deploy/setup.sh set MOTHLI_BACKUP_S3_ENDPOINT
   ```
   - `MOTHLI_BACKUP_ACCESS_KEY_ID`: the **Access Key ID**;
   - `MOTHLI_BACKUP_SECRET_ACCESS_KEY`: the **Secret Access Key**;
   - `MOTHLI_BACKUP_S3_ENDPOINT`: the address under **Use jurisdiction-specific endpoints for S3
     clients** (it looks like `https://` + a long code + `.r2.cloudflarestorage.com`). If you gave
     it to `deploy/setup.sh --r2-endpoint` in step 2, it says it is already there.

   The first value shown, "Token value", is not needed.
4. Check that the server can reach the bucket:
   ```
   docker compose -f deploy/compose.yaml run --rm backup
   ```
   It ends with `0 backups in mothli-protected-backups`. A line starting `backup failed:` names
   what is wrong (`... is not set in deploy/.env` means a value is missing).
5. Make the backup key (once, ever). It is made by Mothli's own image, so the images must be
   built (step 2.6):
   ```
   deploy/setup.sh backup-key
   ```
   It writes the key into `deploy/.env` without showing it, then checks it: the last lines say
   `the backup key in deploy/.env is set`. If it says `... is already set: kept`, you made one
   before: keep it and do not make another.

   By hand, only to repair a file: `docker compose -f deploy/compose.yaml run --rm backup python
   -m app.hosted.backups new-key` prints a new key (a line starting `AGE-SECRET-KEY-1`); paste it
   with `deploy/setup.sh set MOTHLI_BACKUP_ENCRYPTION_KEY`, then `clear` the screen.
6. **Copy `deploy/.env` to your offline place again now**, over the old copy: it holds the backup
   key now, and without the key no backup can ever be opened.
7. Make the first backup by hand:
   ```
   cd ~/mothli
   deploy/backup.sh
   ```
   The last line says `backup ok: mothli-backup-<date and time>.tar.age, ... MB, in ... s`.
8. It runs every night at 03:00 (before the 04:00 erasing of step 4a) from the crontab line that
   `deploy/setup.sh cron` added in step 2.7. If you skipped that step, run it now.

### 4.2 Did last night's backup run?

```
tail -n 4 deploy/backups/backup.log
docker compose -f deploy/compose.yaml run --rm backup
```

The log's last line should be `backup ok: ...` with last night's date; the second command lists
what is in the bucket, newest first, with sizes. A failed or missing backup also emails you (step
6a); look here once a month anyway. A line `report.sh: could not tell the watcher ...` after it
is about the alerts only: the backup itself is the line above.

If the log's last backup line starts `BACKUP FAILED while ...`, the backup did not happen and **nothing
in R2 was removed**. The words after `while` say which step failed, and the line above it often
says why. Run `deploy/backup.sh` by hand to see it again. Usual causes: the backup key is missing
or damaged (`BACKUP FAILED while checking the backup key`, with
`MOTHLI_BACKUP_ENCRYPTION_KEY ... is not set` or `... is damaged` above it: nothing was dumped;
copy the line back from your offline copy of `deploy/.env`, and make a new key with step 4.1
point 5 only if there never was one), the R2 lines in
`deploy/.env` are wrong or the token was deleted (`backup failed: ... talking to the bucket`), the
server's disk is full (`df -h`), or Mothli is not running
(`docker compose -f deploy/compose.yaml ps`). If the upload failed, the backup file is kept in
`deploy/backups/` and removed by the next backup that works.

### 4.3 Erased accounts stay in the backups for up to 14 days

When a reader's account is erased (next section), it is gone from the server, but the backups made
before that day still hold it, books included, until they are removed: at most 14 days later. So
a reader's data really disappears 14 days after it is erased. **The privacy page has to say
this.** If you ever restore an older backup, run the erasing step right after it (step 5.2).

## 4a. Erasing deleted accounts (every day)

When a reader deletes their account, Mothli signs them out everywhere at once and keeps
everything for 30 days in case they change their mind (signing in again lets them keep it).
After that a daily step erases it: their book files, then every row of theirs. What is left is
the account's bare id and a few audit lines saying when it was asked for and when it was erased,
with no name, no email and no content.

It runs every day at 04:00 from the crontab line that `deploy/setup.sh cron` added in step 2.7.
It uses its own database role (`MOTHLI_DB_PURGE_PASSWORD` in `deploy/.env`), which only this step
has. Run it by hand the same way:

```
docker compose -f deploy/compose.yaml run --rm purge
```

The same step erases Mothli's notes on a book file nobody has any more: 30 days after the last
reader with that exact file removed it or deleted their account (ADR 0044 section 6). A reader
who brings the file back within the 30 days keeps the notes; one who brings it back later gets
them built again, paid again. The file's passage index (section 4o) is kept and erased the same
way, 30 days after the last reader with the file let it go (ADR 0060 section 12); brought back
in time, it is used as it is.

**Checking it ran.** Each run prints one line, for example
`erased 1, unfinished 0, held 0, waiting 3; editions erased 0, unfinished 0, waiting 2; passage sets erased 0, waiting 1, waiting runs dropped 0`:
accounts erased in this run, accounts it could not finish (it ends with an error then), accounts
held back because their Polar plan still renews (next part; it ends with an error then too), and
accounts still inside their 30 days; then the same for book files' notes; then the passage
indexes erased, the passage indexes nobody holds still inside their 30 days, and the index's
waiting runs dropped while it is off (section 4o). `tail deploy/backups/purge.log` shows the last runs
(a line `report.sh: could not tell the watcher ...` is about the alerts only, step 6a). An
account it could not finish (book storage unreachable, the database restarted) is finished by the
next run; nothing of it is shown to anyone meanwhile. The audit log of an erased account ends with
`account.purge`:

```
docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.audit show --owner READER_ID
```

### Deleting an account while paying

A reader who deletes their account while on the plan is never charged again (ADR 0045 step 7).
Asking to delete records, in their plan's row, that the cancel is owed to them (the column
`cancel_owed_since`), then asks Polar to cancel the plan at the end of the period already paid
for, exactly as "Cancel my plan" does. If Polar is down, slow or refuses the request, the deletion still goes through, and the regular
check (part 4c, hourly) asks again every run, those plans first, until Polar's answer shows the
cancel scheduled. Nothing for you to do in the ordinary case. The waiting screen tells the reader
"Your plan won't renew." with the day it is paid for until.

- **Changing their mind.** Within the 30 days the reader can keep their account; their plan still
  ends on its day unless they press **Keep my plan** (on the waiting screen or in Your account),
  which removes the cancel. If the paid period ends first, they are like any reader whose plan
  ended.
- **The purge never erases an account whose plan still renews.** If, when the 30 days are over,
  the plan is still live with no scheduled end (Polar never confirmed the cancel), the purge holds
  that account, untouched, and writes to `purge.log`:
  `purge held an account whose Polar plan still renews: ...`. The line names no one. The run then
  ends with an error, and `held` is above 0. The regular check keeps asking Polar; the next purge
  after Polar confirms erases the account. If `held` stays above 0 for more than a day, look at
  `polar-check.log` (`failed` above 0 means Polar is refusing or down), and find the held
  accounts and their subscriptions:

  ```
  docker compose -f deploy/compose.yaml exec db psql -U postgres -d mothli -c "SELECT u.id, p.polar_subscription_id, p.polar_status, p.cancel_owed_since FROM users u JOIN reader_plans p ON p.owner_id = u.id WHERE u.status = 'deleting' AND u.erase_after <= now() AND p.polar_status IN ('active','trialing','past_due') AND p.ends_at IS NULL"
  ```

  Then cancel each subscription in Polar's dashboard (**Customers > Subscriptions**, the
  subscription id, **Cancel**, at the end of the billing period); the next regular check and purge
  finish the rest.
- **A renewal that came first.** If Polar refused the cancel because a renewal was under way, the
  web log or `polar-check.log` says `polar refused an owed cancel while a renewal is under way:
  ... refund it (runbook)`. That reader may have been charged once more after asking to delete.
  Find readers whose cancel is owed with the query above, without the `erase_after` condition (or
  `cancel_owed_since IS NOT NULL` alone), and in Polar refund any payment of theirs made after
  their `cancel_owed_since`.
- **What is erased, and what is not.** Erasure takes the plan's row (`reader_plans`), the record of
  Polar's messages about it (`polar_events`) and the reader's checkouts (`polar_checkouts`)
  with everything else. Polar is the seller and keeps its own records of the customer, the
  subscription and the payments; Mothli asks Polar to delete nothing. The privacy page says so
  (its sentence is in `docs/product/companion-open-items.md`).
- **The copy of their data** holds `your plan.json`: any gift, and their plan's kind, status and
  dates. No Polar id, token or amount.
- **A plan bought in an app** is not Polar's and holds no account back: step 4m, "Deleting an
  account with a store plan".

## 4b. Story memory: who's who and the story so far

Mothli keeps notes on every reader's book, uploaded or from the free library: who's who and the
story so far. They are made once for each exact book file, a chapter at a time, as readers reach
the chapters (one chapter ahead of the reader furthest on), and each reader is handed them only
up to where they are (ADR 0044). There is nothing to run and no title to choose: it is on in
`deploy/app.env` (`HOSTED_STORY_MEMORY=true`, as the template sets it) and is done by the job
worker, so the worker must be on (`COMPOSE_PROFILES=worker` in `deploy/.env`, step 2.3). With no
AI keys it is off, like the chat. Keep it on: with it off the story panels keep telling readers
"No one yet. Keep reading and I'll keep track of who's who.", which would never come true.

**What it costs, and who pays.** Mothli pays, never a reader: about 2.3 cents a chapter (2.28
cents in the ledger since 1 December 2026), once per book file however many readers have it. It is
spent from the notes account (a reserved account the database makes for itself; nobody signs in
to it), at most `HOSTED_STORY_MEMORY_USD_PER_DAY` a day ($10 unless you set it), and that counts
toward the platform's daily cap, `HOSTED_PLATFORM_USD_PER_DAY` ($15). A chapter that does not fit
waits for the next day; readers keep reading meanwhile.

**Guards against abuse**, which a real reader should never meet: one reader's reading may be the
first to have at most 30 new chapters made a day, 300 a month, and 5 new book files a month
(`HOSTED_STORY_MEMORY_NEW_CHAPTERS_PER_DAY`, `HOSTED_STORY_MEMORY_NEW_CHAPTERS_PER_MONTH`,
`HOSTED_STORY_MEMORY_NEW_FILES_PER_MONTH`). Chapters someone else's reading already made never
count. All five settings are in the caps section of `deploy/app.env`, commented out at their
defaults; raise one if a real reader ever reaches it.

**Each reader's own background work.** Beside the shared story memory, the worker writes each
reader's own chapter notes and what Mothli remembers of them. That is Mothli's cost too, never the
reader's allowance: a reader's day and month count only their conversation (ADR 0041 section 6,
amended 20 November 2026). It is still in the reader's ledger and counts toward the platform's
daily cap. It is held by a day budget for all readers together, `HOSTED_BACKGROUND_USD_PER_DAY`
($3), and by guards against abuse per reader, `HOSTED_READER_BACKGROUND_USD_PER_DAY` ($1) and
`HOSTED_READER_BACKGROUND_USD_PER_MONTH` ($5); a reader who marks 60 chapters read on their first
day uses about $0.42. Past any of them the work waits for the next day and the reader is told
nothing; their chat goes on. Note that the platform's day ($15) must leave room for the chat
beside story memory ($10) and this budget ($3).

**Background work by plan** (ADR 0045 step 6, ADR 0046). Both kinds above run as described for
paying readers (gifts included). For a reader whose plan or gift has stopped, none: the worker
finishes their waiting jobs without doing or paying for anything, and their pages ask for no new
ones (their place is still kept). When they pay again, their next question asks for it, and it
catches up to where they are. A new reader (never a plan or a gift) gets a warm-up, so their
first session is not cold: within 30 days of signing up (`HOSTED_WARMUP_DAYS`), up to 25 chapters
of story memory their reading is the first to have made (`HOSTED_WARMUP_NEW_CHAPTERS`) and $0.50
of chapter notes (`HOSTED_WARMUP_NOTES_USD`); past any of the three, nothing until they pay. At
most about $2.75 a sign-up who never pays. Readers are never told any of it. The worker reads a reader's plan, and when they
signed up (two columns of `users`, never a name or an email); `scripts/hosted_roles.py deploy`
grants and checks both.

## 4c. Polar web checkout

Use separate hosts, databases, tokens and product UUIDs for sandbox and production.
Migration 0057 stops if a legacy subscription exists. Take a database backup before upgrading.
Stop the old web and worker before applying it because the column names change. Reapply roles.

1. Set POLAR_ENVIRONMENT, POLAR_PRICE_MONTHLY and POLAR_PRICE_YEARLY (product UUIDs),
   and POLAR_CHECKOUT_URL (the HTTPS home page). Publish all three OPERATOR fields.
2. In Polar, create an organization token with products:read, checkouts:write,
   subscriptions:write and customer_sessions:write. Store it as POLAR_API_KEY.
   Rotate it before expiry. Use a standard webhook at https://mothli.com/api/billing/polar
   with subscription events and order.refunded, API version 2026-10.
   Store its whsec_ secret as POLAR_WEBHOOK_SECRET. Keep both secrets in protected deploy/app.env.
3. Verify unsigned POSTs return 403, signed deliveries succeed and /api/site shows both prices.
   Set POLAR_CHECKOUT_ENABLED=true and recreate the web service. Turning only this flag off
   pauses new sales while preserving management and renewals. Confirm checkout and the portal.
4. Run `app.hosted.polar_check` hourly and report it as `polar-check`. Deploy the
   watcher and update the matching cron entry together. Check the first successful report.
5. Confirm the same account sees the same active plan on the web and both apps. A web
   subscription must suppress store purchases and a store subscription must suppress web
   checkout. Verify that a second account remains unchanged.

## 4d. The public pages: who runs Mothli, the terms, privacy, refunds and contact

Anyone can read these without signing in. Mothli has them at these addresses, with a footer linking all four on every signed-out page:

- `https://YOURDOMAIN/` the front page: what Mothli is, what is free, the plan and its prices;
- `https://YOURDOMAIN/terms`, `/privacy`, `/refunds` and `/contact`.

**Your details.** The pages print who runs Mothli from three lines in `deploy/app.env`. Write them
with one command (the quotes keep a name with spaces together):

```
deploy/setup.sh --operator-name "YOUR LEGAL NAME" --operator-country "YOUR COUNTRY" --operator-email YOUR@ADDRESS
```

What each one is:

- `OPERATOR_LEGAL_NAME`: your legal name, or your company's, exactly as it should appear in the
  terms;
- `OPERATOR_COUNTRY`: the country you run Mothli from; the terms say its law applies;
- `OPERATOR_CONTACT_EMAIL`: the address readers write to. It is printed on every page, so use
  one you are happy to publish and that you read.

Then `docker compose -f deploy/compose.yaml up -d --wait`. Until all three are set, each page
says only that Mothli is not open for sign-ups here, and **the server refuses to start with
`POLAR_API_KEY`** (a server that can take payments must publish its terms): it stops with
`POLAR_API_KEY requires OPERATOR_LEGAL_NAME, OPERATOR_COUNTRY and OPERATOR_CONTACT_EMAIL`. A
value with markup or on more than one line, or the template's placeholder, is refused by name.

**Public prices** come from the Polar catalog in step 4c. The site omits prices when Polar is off or the catalog is unavailable.

**The words.** The terms, privacy notice and refunds page are in `frontend/src/public/legal.tsx`
and are true to what the code does on the day they are dated. Before going live, have them read
by someone who knows the law where you are: ADR 0045's "Step 8 built" lists each statement that is
a legal choice (the law that applies, the limit on responsibility, the minimum age of 18, who is
responsible for readers' data and on what basis, data handled outside the EU) and the ones you
must check yourself: name your sign-in service and the company you rent the server from, if you
want them named; and check what each AI company keeps of what it is sent, under your account's
terms with them. The privacy page names the AI company your chat uses by itself, from the AI keys
in `deploy/app.env` (Anthropic, OpenAI, or the host in `OPENAI_BASE_URL`), and with no keys says
the chat is not open here.

The proxy serves the app's page at those four addresses (`deploy/Caddyfile`, `@pages`); nothing
else changes in it, and the browser's security policy is the same as before.

## 4e. The iOS and Android apps (ADR 0047)

Off until you switch it on: with no `OIDC_NATIVE_CLIENT_ID` in `deploy/app.env`, the server has no
`/api/auth/native/` and no `/api/client/config`, and reads no request as an app's. The browser
works exactly as before either way. Switch it on on a staging server first, then here.

**Once, at the sign-in service (Auth0):**

1. Applications > Create Application > **Native**, in the same tenant as the web application.
   Name it `Mothli app`.
2. Settings: Token Endpoint Authentication Method **None**; under Advanced > Grant Types only
   **Authorization Code**. Allowed Callback URLs and Allowed Logout URLs, both:
   `https://<AUTH0 DOMAIN>/ios/com.mothli.app/callback,https://<AUTH0 DOMAIN>/android/com.mothli.app/callback`.
   **No custom scheme** (`com.mothli.app://...`) in this application: any app could claim one.
   `<AUTH0 DOMAIN>` is the **same host as `OIDC_ISSUER`** (the custom domain if the issuer is the
   custom domain, the tenant domain if it is the tenant domain): never mixed, or every app sign-in
   fails with "native sign-in refused: id token" (the token's issuer differs by one character).
3. Advanced > Device Settings: the Apple Team ID and bundle id `com.mothli.app`; the Android package
   `com.mothli.app` and the Play App Signing SHA-256 fingerprint.
4. Connections: `google-oauth2` and `apple` only. Add no account-linking Action, Rule or extension.
5. Copy its **Client ID**. It is not secret, and it is not `OIDC_CLIENT_ID`.

**On the server:**

```
deploy/setup.sh set OIDC_NATIVE_CLIENT_ID
openssl rand -base64 32     # copy the line it prints, then:
deploy/setup.sh set NATIVE_ATTEMPT_KEY
docker compose -f deploy/compose.yaml up -d --wait
```

(or uncomment both lines with `nano deploy/app.env`). The web process refuses to start, naming
the setting, if the client id equals `OIDC_CLIENT_ID`, if the key is missing or not 32 bytes, or
if the sign-in role lacks the grants migration 0045 brought (the `migrate` step gives them; a
database restored from before 0045 gets them on its first `migrate`). Check the rate-limit rule
of step 1.5 has its third part.

**The staging test that gates the rest:** sign in on staging with one Google account in the
browser and in a TestFlight or internal build, then compare:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "SELECT client_kind, owner_id FROM sessions WHERE revoked_at IS NULL ORDER BY created_at DESC LIMIT 4"
```

The web and the app rows must name the same `owner_id`. If they do not, stop: the apps must not
go live (the design's Plan B, an Auth0 Action claim, is the fix).

**Old builds.** When a build must no longer be used, set `MOBILE_MIN_BUILD_IOS` or
`MOBILE_MIN_BUILD_ANDROID` to the oldest build number still allowed; to stop one over-the-air
update, add its id to `MOBILE_BLOCKED_UPDATES`. Restart the web process. Those builds are answered
`426 client_update_required` and the app asks the reader to update; they can still sign in, sign
out, keep or delete the account, and take their copy. Set `MOBILE_LATEST_BUILD_*` and `MOBILE_STORE_URL_*`
when a build ships. Requests from browsers are never refused this way.

**Switching it off again.** Comment out `OIDC_NATIVE_CLIENT_ID` and restart: the apps can no
longer sign in or use their sessions. To end every app session at once as well:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "UPDATE sessions SET revoked_at = now() WHERE client_kind <> 'web' AND revoked_at IS NULL"
```

**Going back to code from before migration 0045.** The readiness check compares the database's
whole migration history with the code's, so older code is not ready on a database with 0045. Stop
the web and the worker, undo the migration, then deploy the older code (its `migrate` step resets
every role's grants and the schema marker):

```
docker compose -f deploy/compose.yaml stop web worker
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli \
  -v ON_ERROR_STOP=1 --single-transaction -f - < backend/scripts/rollback_0045_native_sessions.sql
git checkout <the older commit>
docker compose -f deploy/compose.yaml up -d --build --wait
```

It ends every app session first (older code cannot tell them from browser sessions), then drops
the new tables and columns; no row of a browser session changes. Run the script from the newer
checkout (the older one does not have it). Make a backup (step 4) before.

**AI consent (migration 0046).** The apps ask every reader, after their first sign-in on a device,
whether Mothli may send their reading and questions to its AI companies; an app's request to
Mothli without a yes is answered `403 ai_consent_required`, before the plan is checked. The
answers are each reader's (`ai_consents`), in their copy of their data and erased with their
account. Deploying it changes nothing for a web reader: nobody has an answer yet, and the web does
not ask until its own screen ships. Two settings in `deploy/app.env`, read by the web and the
worker:

- `AI_CONSENT_VERSION` (default 1). Raise it whenever the consent text or the companies it names
  change, a new writer (`ANTHROPIC_API_KEY` in place of `OPENAI_API_KEY`, say) included. Every
  reader is asked again; until they say yes to the new version, the apps get no Mothli.
- `AI_CONSENT_REQUIRED_ON_WEB` (default false). Leave it off until the web's consent screen
  ships. Turned on, a reader without a yes to the current version gets no Mothli anywhere, and no
  chapter notes, story memory or recollections are made for them.

A reader who says no (in an app, today) gets no Mothli on the web either, and their waiting
background work stops at once; the web shows them a short consent step in place of Mothli, where
they can say yes again. Raising `AI_CONSENT_VERSION` does the same for every reader who said yes to
the older version: Mothli and their background work stop until they say yes to the new one, in an
app or on that step. After changing either setting, restart the web and the worker **together**
(`docker compose -f deploy/compose.yaml up -d --wait`, which recreates every container that reads
`deploy/app.env`): the worker reads them only at startup, and until both have restarted they
disagree.

To go back to code from before 0046, run `backend/scripts/rollback_0046_ai_consent.sql` the same
way as the 0045 script above, before it if going back further (newest first). Every reader's
answers are lost with it; the apps ask again once the newer code is back.

## 4f. Ways of signing in (ADR 0050)

`SIGN_IN_METHODS` in `deploy/app.env` names the ways of signing in Mothli accepts: `google`,
`apple` and `email` (an emailed one-time code). The default is `google`, which is what Mothli has
always offered. A valid sign-in through any other way is refused, on the web ("sign in again") and
in the apps (`method_closed`), before any account is looked up or made; so is the provider's own
username-and-password database (`auth0|`), whatever this setting says.

**Before deploying this for the first time**, check that every existing way in is a Google one,
since anything else would be refused from then on:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "SELECT split_part(subject, '|', 1) AS connection, count(*) FROM external_identities GROUP BY 1"
```

Only `google-oauth2` is expected. If another appears, stop and decide before deploying.

With Google alone open, the web's welcome is unchanged: one button, which goes to the sign-in
service's own page. Once another way is open, the welcome shows Mothli's own button for each
("Continue with Google", "Sign in with Apple", "Continue with email"), each going straight to its
way (`/api/auth/login?method=…`), and the apps show the same list (`/api/client/config`). Open a way
only after it exists and is enabled at the provider; restart the web after changing the setting.

**Closing a way does not sign anyone out.** Taking a way out of `SIGN_IN_METHODS` refuses every
new sign-in through it, but sessions already made through it, on the web and in the apps, keep
working until they end by themselves (up to 30 days; 14 without use). To end them at once as well,
name the way's connection (`apple` or `email`; Google's is `google-oauth2`):

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "UPDATE sessions s SET revoked_at = now() FROM external_identities i
   WHERE s.owner_id = i.owner_id AND s.identity_id = i.id
     AND split_part(i.subject, '|', 1) = 'apple' AND s.revoked_at IS NULL"
```

Each session made since this change records the identity it signed in with; older ones record
none, and were all made through Google.

Every sign-in also records, on that identity, its email address in one canonical form and what it
proves (`strong`, `weak` or `none`); nothing uses these yet. The account's name and email follow
its earliest way of signing in, and a name is never replaced by "Reader" or by an address.

To go back to code from before migration 0047, run `backend/scripts/rollback_0047_identity_addresses.sql`
as the 0045 script above shows, before the 0046 and 0045 scripts if going back further (newest
first). Only the recorded addresses' worth is lost; it is recorded again at the next sign-in.

## 4g. Ways to sign in, managed by the reader (ADR 0051)

With the defaults nothing here exists for anyone. An account has "Ways to sign in" (in its account
sheet, and in the apps) once a way besides Google is open to it, or `AUTO_LINK` applies to it: it
lists the ways the account signs in with, adds one (a fresh sign-in with it, then a plain
confirmation), removes one (never the last; its sessions end), shows where the account is signed
in, and signs out everywhere. Each change is shown on every device until the reader says they
have seen it.

**Trying a new way on the live service with your own account first.** Enable its connection at the
provider, then in `deploy/app.env`:

```
SIGN_IN_PREVIEW_OWNERS=<your account id>
SIGN_IN_PREVIEW_METHODS=apple
```

and restart the web. Your account id is `user.id` in `/api/auth/session` when you are signed in.
Then add Apple from Ways to sign in. Everyone else still has Google only: an Apple sign-in that is
not already yours is refused ("method closed"). Remove both settings to end the preview; ways you
added stay.

**Connecting new ways automatically.** `AUTO_LINK` (`off`, `preview`, `on`) and
`AUTO_LINK_EXISTING` (`ask`, `on`, `off`) only decide what the account's setting says and whether
readers are asked about it; nothing connects anything by address until a later step is built, and
until then the web refuses to start with `AUTO_LINK=on`.

**The sign-in role** needs `DELETE` on `external_identities` and `SELECT, INSERT, UPDATE` on
`identity_notices`; the one-shot migrate service grants them on deploy, and the web refuses to
start without them.

**Ending one way's sessions for everyone** (for example after closing it): the SQL in 4f.

To go back to code from before migration 0049, run `backend/scripts/rollback_0049_notice_sources.sql`
(which sessions made changes and which ways notices are about are lost), before the 0048 script.
To go back to code from before migration 0048, run `backend/scripts/rollback_0048_ways_to_sign_in.sql`
as the 0045 script above shows, before the 0047 script if going back further (newest first). Ways
already added stay, as ordinary identities; how each joined, the accounts' answers and the notices'
acknowledgements are lost.

## 4h. New ways of signing in: confirmation and probation (ADR 0052)

A way of signing in added after an account was made is unconfirmed until "Yes, this was me" is
said for it from a recent session of an older way on another device (or after signing in again
with that way). Until then its sessions may read, chat, add marks and keep their place, and
nothing else, and no older way can be removed. A session made through a way linked automatically
(only the later linking step makes those) is held the same way for `AUTO_LINK_PROBATION_DAYS` (7)
from its acceptance, or until the owner answers the notice when they have used an older device
since. The refusal's code is `new_sign_in_method`. There is no override: the owner confirms it,
or removes it.

Requiring every session to record its way (migration 0052) is a change of its own, merged only
once this code is serving; its section below says how to deploy it.

To go back to code from before 0050, run `backend/scripts/rollback_0050_probation.sql`, as the
0045 script above shows, before the 0049 script if going back further (newest first).

## 4i. Moving a way of signing in between states, and stopping one (ADR 0053)

Each way of signing in (`google`, `apple`, `email`) is in one state, set in `deploy/app.env`; the
web restarts to take a change, and refuses to start if a way is named in two of the first three:

| To make a way | Put it in | Remove it from |
|---|---|---|
| open to everyone | `SIGN_IN_METHODS` | `SIGN_IN_METHODS_EXISTING`, `SIGN_IN_PREVIEW_METHODS` |
| kept for the readers who use it, nobody new (closing a way readers use) | `SIGN_IN_METHODS_EXISTING` | the other two |
| for your own account only (preview) | `SIGN_IN_PREVIEW_METHODS`, with your id in `SIGN_IN_PREVIEW_OWNERS` | the other two |
| closed to everyone, its readers included | none of them | all three |
| stopped (an emergency) | `SIGN_IN_STOPPED`, wherever else it is | nothing |

Before closing a way to everyone, check whether readers use it; if any do, keep it for them
instead:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "SELECT split_part(subject, '|', 1) AS connection, count(*) FROM external_identities GROUP BY 1"
```

Without a method, a sign-in now asks the provider for Google, so a way enabled at the provider
but not open here never shows on the provider's own page.

**Emergency stop** (for example the email provider or the Apple connection compromised):

1. Add the way to `SIGN_IN_STOPPED` and restart the web. Every sign-in, step-up and session
   through it is refused at once, on the web and in the apps; sessions through readers' other
   ways go on.
2. End its sessions, so lifting the stop does not revive sessions someone else may hold (name its
   connection: `apple`, `email`, or `google-oauth2`):

   ```
   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
     "UPDATE sessions s SET revoked_at = now(), ended_reason = 'method_stopped'
      FROM external_identities i
      WHERE s.owner_id = i.owner_id AND s.identity_id = i.id
        AND split_part(i.subject, '|', 1) = 'apple' AND s.revoked_at IS NULL"
   ```

   (`ended_reason` tells each device holding one of them why it was signed out; it exists from
   migration 0053.)

   Stopping Google also stops sessions that record no way (from before sessions recorded it,
   until migration 0052 has run); to end those as well, add
   `UPDATE sessions SET revoked_at = now() WHERE identity_id IS NULL AND revoked_at IS NULL`.
3. If ways may have been linked through it, follow the incident order of step 4l.
4. Disable the connection at the provider if the compromise is there.

A reader whose only way is stopped is told so, with the contact address, and cannot sign in until
it is lifted. Keep a stop to hours or days. To lift it, take the way out of `SIGN_IN_STOPPED` and
restart.

## 4j. Every session records its way of signing in (migration 0052)

This change is deployed only once the code that records each session's way of signing in (ADR
0050 on) is serving. In order:

1. Deploy the code (everything up to migration 0051).
2. **Sign in once** with it, on the web or in an app, with any account (yours). That session is
   the proof the migration looks for.
3. Check, then deploy the change with migration 0052:

   ```
   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
     "SELECT (SELECT identity_id IS NOT NULL FROM sessions ORDER BY created_at DESC, id DESC
              LIMIT 1) AS newest_records_its_way,
             count(*) FILTER (WHERE identity_id IS NULL) AS without_in_the_last_hour
      FROM sessions WHERE created_at > now() - interval '1 hour'"
   ```

   `newest_records_its_way` must be `t` and `without_in_the_last_hour` must be `0`.

The migration checks the same two things and refuses to run otherwise (`migration 0052 refused:
...`); the deployment then stops before anything changes: do step 2 and deploy again. A quiet hour
proves nothing, which is why the newest session counts, not the last hour alone. It gives older
sessions their account's one way of signing in, deletes any session it cannot (none is expected;
that reader signs in again), and requires a way on every session from then on. While it checks
every session against the new rule, the sessions table is locked: sign-ins and signed-in requests
wait for it, expected to be well under a second at this size, during the migrate step. Linking by address
(`AUTO_LINK=on`) is refused at startup until this is in.

To go back, run `backend/scripts/rollback_0052_session_identities.sql` as the 0045 script above
shows, before the 0051 script if going back further (newest first).

## 4k. Linking a new way of signing in by a proven address (ADR 0054)

`AUTO_LINK` decides whether a sign-in with a way Mothli does not know, using an address an account
has already proved, joins that account. It is `off` by default (every sign-in as before). The web
refuses to start with `on` until all of these hold, and names the one missing:

1. migration 0052 is in (every session records its way of signing in: step 4j);
2. the hourly sweep has run at least once (step 4l: `docker compose -f deploy/compose.yaml run
   --rm identity-ops` prints its last run);
3. only with `LINK_CEREMONY=on`: the notices mail account is set (`IDENTITY_MAIL_FROM`,
   `IDENTITY_MAIL_API_KEY`: step 4l, "The notice email").

**`LINK_CEREMONY` (ADR 0057), `off` by default.** With `off`, a sign-in whose address the
provider states verified (never Apple's private relay) and that is the address of exactly one
existing account joins that account at once, an ordinary sign-in: no "Welcome back", no
probation, no confirm-by-code, no per-account setting or question; any other sign-in makes a new
account. "Where you're signed in", signing out one session and signing out everywhere are every
account's. With `on`, everything below and in ADR 0051 to 0056 applies as before. To link for
everyone, in `deploy/app.env`:

```
AUTO_LINK=on
LINK_CEREMONY=off
```

(`LINK_CEREMONY=off` is the default; the line only makes it visible.) The notice email still goes
when its account is set, and nothing is sent when it is not.

Before switching it on for everyone, try it on your own account:

```
AUTO_LINK=preview
SIGN_IN_PREVIEW_OWNERS=<your account id>
```

`LINK_ADDRESS_KEY` must be set (`deploy/setup.sh` makes it, as it makes the other keys); the web
refuses to start with `AUTO_LINK` not off without it. Keep it with the other keys: losing it only
resets the cap of three links per address per day. `AUTO_LINK_NATIVE_EMAIL` (owner decision) lets an
emailed-code sign-in in the apps link; without it those get the choice screen.

A link waits for the person's "Yes, that's mine" for 15 minutes; one nobody accepts is removed,
with a notice to the account's owner. The deployment's migrate step also fills in the recorded
address of every identity that has not signed in since ADR 0050 (`ok: address backfill`).

To go back to code from before migration 0051 (link decision), run
`backend/scripts/rollback_0051_link_decision.sql` as the 0045 script above shows (it removes
every link nobody accepted and ends its sessions, and any session still waiting for "Welcome
back"), after the 0052 script if that is in, and before the 0050 script if going back further.

## 4l. Ways of signing in: the operator's commands (ADR 0055)

**The role and its container.** `identity-ops` (in `deploy/compose.yaml`, tools profile) runs
`python -m app.hosted.identities` as its own database role, `MOTHLI_DB_IDENTITY_OPS_PASSWORD` in
`deploy/.env` (`deploy/setup.sh` makes it; on a server set up before, run `deploy/setup.sh` once
more: it fills in only what is missing). The role sees every account's ways of signing in and
sessions and may remove a way, end its sessions, write the audit and leave a notice; nothing
else. The deployment's last step checks its exact rights (`ok: startup role checks`).

**The hourly sweep.** `deploy/setup.sh cron` adds it (at :15); on a server set up before, run
`deploy/setup.sh cron` again, then redeploy the watcher (`cd deploy/watch && npx wrangler@4
deploy`, step 6a) so it knows the new job. Each run removes every link nobody accepted within its
15 minutes (as a sign-in through it or its owner's next visit would), deletes the link cap's
records older than a day, and records when it ran. Its log, `deploy/backups/sweep-pending.log`,
says `removed N, pruned N` each hour. To see when it last ran:

```
docker compose -f deploy/compose.yaml run --rm identity-ops
```

(`{"last_ran_at": ..., "removed": ..., "pruned": ...}`). If the watcher says it went quiet, or
`last_ran_at` is more than two hours old: `crontab -l` must show the `# mothli-setup:sweep-pending`
line, and the log's last lines say why it stopped. It runs whatever `AUTO_LINK` says; while linking
is on, a stopped sweep leaves unaccepted links to be removed only at their next sign-in or their
owner's next visit, so fix it the same day.

**The incident order** (a way of signing in or its mail provider may have been used to link into
accounts):

1. `AUTO_LINK=off` in `deploy/app.env`, and restart the web (`docker compose -f
   deploy/compose.yaml up -d web`). Nothing links from then on.
2. List what was linked since the suspect time (UTC), then remove it:
   ```
   docker compose -f deploy/compose.yaml run --rm identity-ops \
     python -m app.hosted.identities auto-links --since 2026-12-20T00:00Z
   docker compose -f deploy/compose.yaml run --rm identity-ops \
     python -m app.hosted.identities auto-links --since 2026-12-20T00:00Z --revoke
   ```
   Narrow it with `--connection email|apple` and `--client web|ios|android`. Each line names the
   account, the way, its client, when it was linked and its state (`pending`, `young`,
   `confirmed`); never an address. Confirmed ones (the owner said "Yes, this was me") are left
   alone unless you add `--include-confirmed`; with `LINK_CEREMONY=off` (ADR 0057) every link is
   confirmed in the moment it is made, by nobody, and those are always listed. With `--revoke` each one goes, its sessions end
   (each device is told `link_revoked`), the audit pairs `identity.unlink operator` with its
   `identity.link` by the way's id, and the owner sees a notice. A line with
   `"left_without_a_way": true` is an account with no way of signing in left: its reader needs
   your help (they can add a way only by signing in, so restore the way by hand once the incident
   is over, or follow "Deleting at a reader's request" below if they ask).
   **With `LINK_CEREMONY=off`, `--revoke` alone is not an incident response:** a removed way
   links straight back on its next sign-in if its address still matches. Step 1 (`AUTO_LINK=off`)
   must be in first, or the method stopped (`SIGN_IN_STOPPED`, step 4i).
3. If a method itself is the cause, stop it (step 4i).
4. Disable the connection at the sign-in service if the compromise is there.

**Why a device was signed out.** A device whose session was ended is told why on its next request
(`401 {"detail": {"code": "session_ended", "reason": ...}}`): `signed_out_everywhere`,
`identity_removed`, `link_revoked`, `signed_out_remotely` (one device ended from another's list of
sessions) or `method_stopped`. Signing out, expiry, a link nobody accepted, "This isn't my account"
and deleting the account give none. Only the device holding that session's token can see it.

**Deleting, or keeping, an account at its reader's request.** For a reader who cannot sign in (for
example their only way is stopped): never on a request alone. These run in the web container, with
the web's own settings, so they do exactly what "Delete my account" and "Keep my account" do.

**Before the first real use, once:** find your mail provider's name for itself, and test the check
with a real reply.

- In any message you received in the mailbox of `OPERATOR_CONTACT_EMAIL`, open the original
  (Gmail: ⋮ > "Show original") and look at the headers: the **first** `Authentication-Results:`
  line starts with your provider's name for itself, before the first `;` (Gmail's is
  `mx.google.com`). If there is no `Authentication-Results:` line at all, your provider does not
  add one and this path cannot be used: tell readers to sign in another way, or ask support to
  wait until the stop is lifted.
- Send yourself a test: from another mailbox you own on a provider that signs its mail (Gmail,
  for example), write to `OPERATOR_CONTACT_EMAIL`, save that message as below, and run step 3
  against an account of your own with a code you sent it. It must answer only with
  `refused: the reply is not from an address the code was sent to` (or the code), never with a
  line about `Authentication-Results`, DMARC or DKIM. If it does, your provider's header is not
  what this check reads: do not use this path.

1. Send the code (it needs the notices mail account, `IDENTITY_MAIL_FROM` and
   `IDENTITY_MAIL_API_KEY`, and `OPERATOR_CONTACT_EMAIL`, where the reply comes):
   ```
   docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.identities \
     request-deletion --owner ACCOUNT_ID --challenge
   ```
   It emails a code only to the addresses that may decide for the account: the strong address
   of a way the account was made with or that was confirmed ("Yes, this was me"), and not of a
   stopped method. Never a way still new (on probation), a link nobody accepted, or a weak
   address (a company address through Google, an address checked once through Apple): those
   mailboxes cannot delete the account in the app either. It prints the masked addresses and
   until when the code works (72 hours), and says when an account has more than ten. For "Keep
   my account" use `restore` instead of `request-deletion`, the same way.

   **No address may decide** (`refused: none of the account's ways ...`): nothing was sent. Do
   not act on email. The reader keeps the account until they can sign in: with a way they still
   have, or the stopped one once the stop is lifted (a stop is meant to last hours or days), and
   then "Delete my account" or "Keep my account" themselves. Tell them that, and nothing about
   the account.
2. The reader replies to that email. In your mailbox, save the reply **as it arrived**, whole:
   Gmail: open it, ⋮ > "Download message" (a `.eml` file); elsewhere "View source" or "Show
   original", saved as a file. Do not forward it to yourself: forwarding replaces the headers
   that prove where it came from.
3. Copy the file to the server and confirm, with your provider's name found above:
   ```
   docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.identities \
     request-deletion --owner ACCOUNT_ID --confirm --authserv-id mx.google.com < reply.eml
   ```
   It does it only when all of these hold, and otherwise prints each that does not
   (`refused: ...`) and does nothing:
   - the topmost `Authentication-Results` header names your provider, and no other one does
     (lower ones can be written by anyone; they are never read, and one naming your provider is
     a forgery your provider did not remove);
   - in it, exactly one `dmarc=pass`, for the From address's domain;
   - in it, at least one `dkim=pass` whose signing domain (`header.d`) is the From domain, or one
     of them a subdomain of the other, and no such signature that failed;
   - the From address (exactly one) is one the code was sent to;
   - the reply holds the code (a plain reply quotes the email, code included: the code is the
     secret, the headers prove which mailbox replied).
   Then: `deleted: the account will be erased after ...` (Polar's cancel owed, the reader's work
   stopped, every device signed out, audited `account.delete` with `operator`), or `restored`
   (`account.restore`, `operator`). Five refused tries spend the code; send a new one.
   Delete `reply.eml` from the server afterwards.

   A reply through Apple's private relay is not known to pass (Apple's relay may re-sign it as
   its own domain): it is refused, and nothing happens; such a reader signs in another way.

**The notice email.** When a way of signing in links to an account automatically and its person
says "Yes, that's mine", the account's owner is told in the app and, as a courtesy, by email to
every address the account's ways proved: "A new way to sign in to Mothli" (no link, no code).
With `LINK_CEREMONY=off` (ADR 0057) the link is made at once and the email says that the way was
added because it proved the same address, and that whoever did not do it should sign out
everywhere from "Where you're signed in" and write to `OPERATOR_CONTACT_EMAIL` (named only when
it is set).
It needs the notices mail account, separate from the one that sends sign-in codes:

1. At the provider (Resend), a second account for notices, with `mail.YOURDOMAIN` verified (SPF,
   DKIM, return-path and DMARC in Cloudflare) and a **sending-only** key restricted to that
   domain. Sign in to its console with a passkey or a hardware key.
2. On the server:
   ```
   deploy/setup.sh set IDENTITY_MAIL_FROM      # notices@mail.YOURDOMAIN
   deploy/setup.sh set IDENTITY_MAIL_API_KEY   # pasted, never shown
   docker compose -f deploy/compose.yaml up -d web
   ```
   Both or neither: the web refuses to start with one alone.
3. `deploy/setup.sh cron` (again, on a server set up before) adds its line, every 10 minutes in
   the web container; redeploy the watcher (step 6a) so it knows the `notice-mail` job. Its log,
   `deploy/backups/notice-mail.log`, says `mailed N, waiting N, failed N`, or, without the
   account, that nothing was sent. `failed` means the provider took none of a notice's messages:
   the next run tries again, for a day. At most ten notices are mailed per account per day
   (`waiting`). The in-app notice does not depend on any of it.

The same account sends the code of "Deleting, or keeping, an account at its reader's request"
above, with replies to `OPERATOR_CONTACT_EMAIL`.

To go back to code from before migration 0053, run
`backend/scripts/rollback_0053_identity_operations.sql` as the 0045 script above shows, before
the 0052 script if going back further.

## 4m. The same plan, bought in the apps (ADR 0058)

One plan: bought on the web through Polar, in the iPhone app through Apple or in the Android app
through Google, it is the same plan and works everywhere the reader signs in. Off until you switch
it on: with none of the settings below in `deploy/app.env` there is no purchase route, the apps
are told of no store, and nothing about plans changes. Each store is switched on by itself. The
apps must be signing readers in first (step 4e), and the same two products, at the same prices as
the web plan’s, must exist in each store.

Mothli receives no messages from the stores. What a subscription is now (renewed, expired, a
payment being retried, refunded) it learns by asking the store again: every hour ("The regular
check of the stores" below) and whenever a reader opens the plan sheet.

**Once, for Apple (App Store Connect):**

1. The two auto-renewable subscriptions exist in one subscription group; note their product IDs.
2. Users and Access > Integrations > In-App Purchase (in the sidebar under Keys) > **Generate
   In-App Purchase Key**. Download the key file (it can be downloaded once; Apple keeps no copy).
   Note the **Key ID** beside it and the **Issuer ID** above the list.
3. Copy the key file to the server as `deploy/store-keys/apple-iap.p8` (see "The key files").
4. On the server:
   ```
   deploy/setup.sh set APPLE_IAP_ISSUER_ID     # the Issuer ID
   deploy/setup.sh set APPLE_IAP_KEY_ID        # the Key ID
   deploy/setup.sh set APPLE_IAP_KEY_PATH      # /run/mothli/store-keys/apple-iap.p8
   deploy/setup.sh set APPLE_BUNDLE_ID         # the iPhone app's bundle ID
   deploy/setup.sh set APPLE_PRODUCT_MONTHLY   # the monthly subscription's product ID
   deploy/setup.sh set APPLE_PRODUCT_YEARLY    # the yearly subscription's product ID
   ```

**Once, for Google (Google Cloud and Play Console):**

1. The subscription exists in Play Console with two base plans (monthly and yearly); note the
   subscription's product ID and the two base plan IDs.
2. In Google Cloud Console, in a project of yours: enable the **Google Play Android Developer
   API**, then Service Accounts > Create service account, and under its Keys make a **JSON** key.
3. In Play Console > Users and permissions > Invite new users: the service account's email
   address, with **View financial data, orders, and cancellation survey responses** and **Manage
   orders and subscriptions** for the app, and nothing else.
4. Copy the JSON key to the server as `deploy/store-keys/google-play.json`.
5. On the server:
   ```
   deploy/setup.sh set GOOGLE_PLAY_CREDENTIALS_PATH   # /run/mothli/store-keys/google-play.json
   deploy/setup.sh set GOOGLE_PLAY_PACKAGE            # the Android app's package name
   deploy/setup.sh set GOOGLE_PLAY_SUBSCRIPTION       # the subscription's product ID
   deploy/setup.sh set GOOGLE_PLAY_BASE_MONTHLY       # the monthly base plan's ID
   deploy/setup.sh set GOOGLE_PLAY_BASE_YEARLY        # the yearly base plan's ID
   ```

**The key files.** They are files, not settings: they live in `deploy/store-keys/` on the server
(git ignores the folder) and nowhere else but your offline copy. `deploy/compose.yaml` gives that
folder, read-only, to the web container alone, as `/run/mothli/store-keys`; that is why the two
`..._PATH` settings start with `/run/mothli/store-keys/`. The web process runs as user and group
10001, so make the folder and the files readable by that group and by no one else:

```
cd ~/mothli
sudo install -d -m 750 -o root -g 10001 deploy/store-keys
sudo install -m 640 -o root -g 10001 /path/to/the-downloaded-key deploy/store-keys/apple-iap.p8
sudo install -m 640 -o root -g 10001 /path/to/the-service-account.json deploy/store-keys/google-play.json
```

Keep a copy of both where the offline copy of `deploy/.env` is kept. To replace a key (a new
In-App Purchase key, a new service account key): put the new file in place under the same name
(for Apple also `deploy/setup.sh set APPLE_IAP_KEY_ID --replace`), run `deploy/setup.sh check`,
restart the web as below, then revoke the old key in its console.

**Switching it on.** Always in this order: check first, restart only when it says ready.

```
deploy/setup.sh check
docker compose -f deploy/compose.yaml up -d --wait web
```

**Run `deploy/setup.sh check` before every restart of the web after touching a store setting or
a key file.** The web refuses to start with a store whose key file it cannot read or that is not
a key, and a web that does not start is the site down. `check` finds that out beforehand: for
each store that is switched on it starts a one-off container of the web's own image (as the
web's user, 10001, with `deploy/store-keys` mounted as the web has it), which reads and parses
the key file, calls no store, and prints nothing of the key. Your own user is not asked: the
folder belongs to root and group 10001, so you cannot even list it without `sudo`, and that is
as it should be.

Under "Still needed before Mothli can start", `check` names a store with some of its settings
and not others, a value of the wrong shape, and:

- `the web process cannot use its key file (...)`: the file is missing, the web's user cannot
  read it (a wrong owner or mode is the usual cause: install it again as above), or it is not
  the key (the wrong file was copied). The words in brackets say which.
- `its key file could not be checked: the web's image did not answer`: docker is not running,
  or the image is not built yet (`docker compose -f deploy/compose.yaml build web`).
- `its key file could not be checked yet: the web's settings do not load`: something else in
  the same list is missing; fill that in first.

Do not restart while any of these is listed. If the web was restarted anyway and does not come
up, `docker compose -f deploy/compose.yaml logs --tail 50 web` names the setting; fix the file
and start it again. Then run `deploy/setup.sh cron` once more on a server set up before (it adds
the hourly store check) and redeploy the watcher (step 6a) so it knows the `store-check` job.

To switch a store off again: put `#` in front of all of its lines in `deploy/app.env` and
restart the web. Its readers then keep the plan only until their stored period ends, since
nothing is asked any more; switch it off only to stop selling for good.

**Never change a product ID or a base plan ID that readers hold.** A subscription is recognised
by them: with a different ID in the settings, every subscription bought under the old one ends
at its next check. Changing a price in the store is fine: no amount is stored here.

**The regular check of the stores.** Every hour at :45, from the crontab line `deploy/setup.sh
cron` adds, in the web container (which holds the key files). It asks the stores about every
subscription that is live, in a grace period or having a payment retried, and every one whose
access ended in the last 35 days (a reader may renew in the store without opening the app): up
to 500 a run: first a Google purchase that still waits to be acknowledged (Google refunds one
left three days), then those about to run out, then those not asked for longest. By hand:
`docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.store_check`.

Each run prints one line, `checked 12, changed 1, failed 0`, and nothing about any reader;
`tail -n 5 deploy/backups/store-check.log` shows the last runs. `failed` above 0 means a store
could not be reached, refused Mothli's own key, or answered something that could not be
verified; nothing is changed for those subscriptions, and the next run asks again. If `failed`
stays above 0, look at the web's log for one of these lines (none holds a key, a token or an
id):

- `the App Store refused Mothli's own credentials: check the APPLE_IAP_ settings`: the issuer
  ID, the key ID, the key file or the bundle ID is not the one App Store Connect has (or the key
  was revoked there).
- `the App Store's production address refused Mothli's credentials (its sandbox did not)`:
  expected until the app's first release. Until an app has been on sale, Apple answers 401 at
  its production address to the very key its sandbox accepts, so Mothli asks the sandbox too
  and TestFlight and App Review purchases work. The line is written only when the sandbox did
  not answer with the purchase either (it did not know it, was down, or refused the question;
  production was never asked); nothing was decided and the app sends it again. If it still
  appears once the app is on sale, treat it as the line above.
- `Google refused Mothli's service account: check GOOGLE_PLAY_CREDENTIALS_PATH`: the JSON key
  was deleted in Google Cloud, or the file is another account's.
- `the Play Developer API refused Mothli's service account: check its permissions in Play
  Console`: the two permissions of step 3 above are missing (a new invitation can take a while
  to take effect at Google).
- `an App Store signed payload did not verify; nothing was decided`: Apple's answer was not
  signed under Apple's root certificate as this version of Mothli knows it. If it persists,
  update Mothli.

`refused: ...` in `store-check.log` names a setting whose key file cannot be read. With more
than 500 store subscriptions, those about to run out are still asked every hour and the rest
take turns, so a refund in the middle of a period is seen an hour or two later (`--size`, up to
1000, and `--pause`, the seconds between two calls, change the run when asked by hand). The
watcher (step 6a) emails you when this check fails, and when it has said nothing for 3 hours.

**How long things take.**

- A purchase: at once. The app sends it and the reader is paying before the app's next request.
- A renewal: by the next hourly check, and at once when the reader opens the plan sheet. A
  subscription stays good for two hours past its period's end, which covers the hour between
  checks.
- A payment that fails: the reader keeps the plan only through the store's own grace period
  (if the store gives one), and the apps show that the last payment did not go through. After
  it, while the store goes on retrying the card (Apple's billing retry, Google's account hold,
  up to 60 days), the reader is not on the plan, as both stores say; the apps still show the
  line, and the plan is back by the next check after the payment goes through.
- A refund: the plan it paid for ends at the first check after the store reports it, so within
  about an hour. In Play Console choose **Refund and revoke** (remove the entitlement): a plain
  refund there leaves the subscription running, by Google's design, and Mothli follows Google.

**A reader paid in the app and the plan did not arrive.**

1. Ask them to open the app while online and open Your account. The app sends every purchase
   the store still holds each time it starts; a purchase made while the store or Mothli was
   unreachable is taken then.
2. Find the account's id (the audit log, step 7) and look at what is stored ("Looking up a store
   subscription" below) and where the reader stands:
   `docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.plans show ACCOUNT_ID`.
3. No row for them: the purchase was refused or never sent. The usual reasons:
   - it was bought while signed in to **another Mothli account** (the app says so:
     `purchase_other_account`). A subscription belongs to the account it was bought for, which
     the store's own answer names, whoever is signed in when the app sends it: it is recorded
     on that account and, while it gives access, not moved (ADR 0058). The reader signs in to
     that account, or cancels in the store and buys again from the account they want; you may
     refund the first in the store. (A subscription that lapsed and is then bought again from
     another Mothli account on the same phone does move to that account: the store says who
     paid this time.) The same holds for a change of plan made in the app while signed in to
     a second Mothli account, on a phone whose subscription is live on the first: it is the
     first account's subscription that changed, so the change is recorded there and the
     second account is told `purchase_other_account`. That is the rule, not a fault.
   - Google still waits for the payment (cash at a shop, a slow card): the app keeps the
     purchase and sends it again; it is the plan once Google says it is paid.
   - it is a **Family Sharing** copy, or another product: not the plan.
   - the store's key is failing (the log lines above; `store-check.log` shows `failed`).
   - the store does not know the purchase: for a minute after buying that can be so, and the
     app sends it again; if it stays so for every Android purchase, `GOOGLE_PLAY_PACKAGE` is
     not the app's package name.
   - the app was told to wait (`purchase_rate_limited`, `store_busy`): one account may send 20
     purchases in 10 minutes and 10 different references no store vouches for in an hour, and
     the server asks the stores at most 60 times a minute for everyone. A reader does not
     reach these; the app keeps the purchase and sends it again by itself.
4. A row that says `ended` or `revoked` though the reader was charged: run the check by hand
   (above), then look again. If the store itself says expired or refunded, that is the answer.
5. Meanwhile, to let the reader in at once, give them a gift until the date their period ends
   (`... python -m app.hosted.plans gift ACCOUNT_ID --until DATE`, step 7). A gift never
   conflicts with a store plan.

**Looking up a store subscription.** By account (never select the `reference` column: for
Google it is the purchase token, kept like a password):

```
docker compose -f deploy/compose.yaml exec db psql -U postgres -d mothli -c "SELECT provider, environment, product, status, period_ends_at, auto_renews, checked_at, created_at FROM plan_subscriptions WHERE owner_id = 'ACCOUNT_ID'"
```

`status` is `active`, `grace` (the store keeps access while it retries a payment), `retrying`
(the paid period and the grace are over and the store still retries: no access), `ended` or `revoked` (refunded, or taken
back). `environment` `sandbox` marks a test purchase (below). Everyone paying through a store
now, with the day their period ends:

```
docker compose -f deploy/compose.yaml exec db psql -U postgres -d mothli -c "SELECT owner_id, provider, environment, product, status, period_ends_at FROM plan_subscriptions WHERE status IN ('active','grace') AND period_ends_at + interval '2 hours' > now() ORDER BY period_ends_at"
```

To find the account behind an Apple order a reader quotes, look the order up in App Store
Connect; Mothli keeps no order number and no amount.

**Test purchases count.** TestFlight builds, App Review and the stores' own testers buy in the
stores' test environments, against this server, and App Review must see a purchase work. Such a
purchase is the plan until its own short period ends, and is stored with `environment`
`sandbox`. While it lasts that tester is a paying reader who paid nothing, within the same caps
as any reader. Only a development or TestFlight build (TestFlight is by your invitation) or App
Review can buy in Apple's sandbox, never the build the App Store sells; on Android only an
address on your licence tester list in Play Console.

To stop honouring them, in both stores at once: `deploy/setup.sh set STORE_TEST_PURCHASES`
(answer `off`), `deploy/setup.sh check`, restart the web. A test purchase sent after that is
refused, and those recorded before end at the next hourly check. **Leave it `on` (the default)
whenever a build is with App Review**: the reviewer buys in the sandbox, against this server,
and a refused purchase there is a rejected build. Who holds one now:

```
docker compose -f deploy/compose.yaml exec db psql -U postgres -d mothli -c "SELECT owner_id, provider, product, status, period_ends_at FROM plan_subscriptions WHERE environment = 'sandbox' ORDER BY period_ends_at DESC"
```

**Deleting an account with a store plan.** Mothli cannot end an App Store or Google Play
subscription for a reader. Asking to delete cancels nothing there; the apps tell the reader that
the store plan keeps renewing until they cancel it in the store, with the day of its next
renewal. The daily erasing (step 4a) never waits for a store plan as it waits for a Polar plan:
after the 30 days the account is erased with its store rows, whatever the store still charges.
If such a reader writes that they are still charged, they cancel in the store's own
subscriptions screen; you can refund in the store. If they sign up again, their app sends the
purchase to the new account.

To go back to code from before migration 0054, read the top of
`backend/scripts/rollback_0054_store_subscriptions.sql` first: readers paying through a store
stop being paying readers the moment it runs, though the store still charges them, so list them
with the query above and give each a gift until their period ends. Then put `#` in front of
every store line in `deploy/app.env`, run the script as the 0045 script above shows, and run
`deploy/setup.sh cron` from the older checkout so the store check's line goes.

## 4n. Reading history from other apps: going back (ADR 0059)

To stop the feature, set `HOSTED_HISTORY_IMPORT=false` in `deploy/app.env` and run
`docker compose -f deploy/compose.yaml up -d web`: the history routes answer 404 and every
reader's history is kept as it was. Undo its migrations only to go back to code from before them,
newest first, each as the 0045 script above shows (web and worker stopped, one transaction, then
the older code):

- **Code from before migration 0056:** run
  `backend/scripts/rollback_0056_history_statistics_marks.sql`. It puts back 0055's statistics
  refresh, which looks at `history_entries` only. Nothing a reader made changes.
- **Code from before migration 0055:** run the 0056 script, then
  `backend/scripts/rollback_0055_reading_history.sql`. It drops `history_entries` and
  `history_marks`, so every reader's imported history, ratings, reviews, highlights and notes
  are gone. Run it only with the owner's yes, and always run `deploy/backup.sh` first and wait
  for its last line, `backup ok: ...` (section 4.1): that backup is encrypted and kept off the
  server, and it is the only copy. Make no other dump of these tables: a plain `pg_dump` would
  write every reader's highlights unencrypted wherever it runs.

## 4o. The passage index (ADR 0060)

The passage index lets Mothli find, by meaning, the parts of a book a reader has already read. It
is built by the worker from each book file, once for everyone who has that exact file, and only
as far as its readers have read (two chapters past the furthest one). It holds positions and
numbers, never the book's words, and it is never in a reader's copy of their data. It is off
until you turn it on, and with it off Mothli answers exactly as before.

**Its parts.** Three switches in `deploy/app.env`, each needing the one before:
`HOSTED_PASSAGE_INDEX` (the worker builds it; needs `READER_CONVERSATION_JEV=true`),
`HOSTED_PASSAGE_SEARCH` (a reply inside a book also looks there) and `HOSTED_PASSAGE_SHELF`
(does nothing yet). The model's files are inside the image
(`PASSAGE_MODEL_DIR`, set by the image; checked against their fingerprints when loaded), so
nothing is downloaded while Mothli runs: the image's build fetches them once (about 311 MB, from
the publisher's own Hugging Face repository, refused unless each file's fingerprint matches) and
Docker keeps them in its build cache. `PASSAGE_MODELS=none` in `deploy/.env` builds the image
without them (no download); such an image runs as before with the three switches off, and with
one on it cannot load the model (the worker's index runs fail and retry, replies use today's
search, and the log says the model's files are missing), so build it only for a server that
keeps them off. `PASSAGE_MODELS=all` adds the alternative model. The model's library (ONNX Runtime) would report the machine to Microsoft; the image turns that off (`ORT_DISABLE_TELEMETRY=1`), so do not unset it. `PASSAGE_MODEL` picks the
model; leave it as it is.
The worker, the web and the daily erase (section 4a) all read it from `deploy/app.env`, and
they must agree: **the erase must run with the same `PASSAGE_MODEL` as the worker**, or, with
the index on in its settings, it erases every index the worker built as "another model's" (each
is then built again, at processor cost only). Do not set `PASSAGE_MODEL` or
`HOSTED_PASSAGE_INDEX` for one service alone. With `HOSTED_PASSAGE_INDEX` off in its own
settings the erase leaves other models' indexes alone and removes only those of book files
nobody has held for 30 days. At most
`HOSTED_PASSAGE_NEW_FILES_PER_DAY` new book files (10 unless you set it) are started for one
reader in a day; the rest wait for the next day.

**Turning it on, in this order.** Each step waits for the one before.

1. **The index.** Set `HOSTED_PASSAGE_INDEX=true` in `deploy/app.env` (leave
   `HOSTED_PASSAGE_SEARCH=false`) and run
   `docker compose -f deploy/compose.yaml up -d worker web`. Both must restart: the worker then
   runs index jobs, and the web asks for them (a page read, a finished chapter, a question).
   New reading asks for the index from then on; replies do not change yet.
2. **The backfill**, once, for the books readers have already read:

   ```
   docker compose -f deploy/compose.yaml run --rm worker python -m app.hosted.companion.passage_index backfill
   ```

   It prints `books with a page read: N, runs asked for: N, held back: N` (the last are books of
   readers Mothli does not work for now, left alone). Running it again asks for nothing new
   while runs wait.
3. **Check a set is serving.** After a few minutes:

   ```
   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
     "SELECT s.model, count(DISTINCT s.id) AS sets, count(c.atom) AS chapters, count(DISTINCT s.id) FILTER (WHERE s.failed_at IS NOT NULL) AS failed FROM passage_sets s LEFT JOIN passage_chapters c ON c.owner_id = s.owner_id AND c.set_id = s.id GROUP BY s.model"
   ```

   You want one line, the model `arctic-m2:...`, with `sets` and `chapters` above 0 and
   `failed` 0. No line at all: the worker has built nothing yet (look at its log); a `failed`
   above 0: see "Is it healthy?" below. Do not go on until this looks right.
4. **Time the question model on this server**, in a one-off container with the web's settings
   and limits (it loads its own copy of the model and stops; the running web is not touched):

   ```
   docker compose -f deploy/compose.yaml run --rm --no-deps web python -m app.passage_embedder time
   ```

   It prints `model arctic-m2:..., 2 threads: loaded in N s; 50 questions: median N ms, p95 N
   ms, slowest N ms`. A reply waits at most 400 ms for the whole lookup (question and
   database) and uses today's search when it takes longer, so the p95 should be well under
   200 ms (about 10 ms on a recent laptop). If it is not, stop here: the index would rarely be
   used, and each reply would wait the 400 ms for nothing.
5. **The search.** Set `HOSTED_PASSAGE_SEARCH=true` and run
   `docker compose -f deploy/compose.yaml up -d web`. The web loads the question model in the
   background as it starts (about 250 MB more in the web's memory; check with
   `docker stats --no-stream`). Each reply's log line (`"event": "conversation-stream"`) then
   has `"passage_index": {"outcome": ...}`: `used` (with how many windows it added), `missing`
   (that book has no index yet), `skipped` (a "who is X?" question), `timeout` or `failed`. The
   last two mean the reply used today's search; a warning line says which.

**Is it healthy?** The worker loads the model on its first index run. Check its memory then with
`docker stats --no-stream`: the worker should stay well under its 1 GB limit (the model takes
about 250 MB, about 370 MB at its busiest). A worker that cannot load the model (its files
missing, or a `PASSAGE_MODEL` the image was not built with) logs `passage index: the index model
could not be loaded` and its runs end with a retryable `internal_error` in the jobs; nothing is marked, and
the runs build again once the worker is fixed and readers read on. A window the model fails on
ends its run with `internal_error` and marks that book file's index failed: it is left alone for
a day, then tried again. In the web, many
`timeout` outcomes in a row mean the server is too slow for the lookup: turn the search off
(below) and look at step 4 again.

**Turning it off, in the reverse order.**

1. **The search first.** Set `HOSTED_PASSAGE_SEARCH=false` and run
   `docker compose -f deploy/compose.yaml up -d web`. Replies are exactly today's from then on and
   the web no longer loads the model. This alone is the quick way back if replies look wrong.
2. **Then the index**, only if you want building to stop too: set `HOSTED_PASSAGE_INDEX=false`
   and run `docker compose -f deploy/compose.yaml up -d worker web`. Both must restart: the
   worker stops claiming index runs, and the web stops asking for them. (The web refuses to
   start with the search on and the index off, so step 1 comes first.) Runs already waiting are
   never claimed with the switch off; the next daily erase (section 4a), which reads the same
   `deploy/app.env`, deletes them and prints how many (`waiting runs dropped N`). A run under way
   at the restart is put back to wait and goes the same way. Nothing more is built.

What was built stays until the daily erase (section 4a), which removes the index of a book file
30 days after the last reader holding the file let it go (it counts them in its line as
`passage sets ... waiting N`; a reader who brings the file back inside the 30 days is served the
index as it is, and the next run takes it off that count), whether the index is on or off; while
`HOSTED_PASSAGE_INDEX` is on in its settings it also removes, at once, every index made by
another model or window version. Turning the index back on later starts again from step 1; what
is still there is used, not built again. The free catalogue's indexes built ahead (section 4q)
are the exception: the daily erase never removes them until you `unkeep` them.

**Going back to code from before migration 0060.** With web and worker stopped, run
`backend/scripts/rollback_0060_passage_index.sql` as the 0045 script above shows. It drops the
three index tables and the waiting index runs; nothing a reader made changes, and the index is
built again from the book files when the feature comes back.

## 4p. Story memory's cost switches (ADR 0061)

Four settings in `deploy/app.env` make story memory (section 4b) cheaper. All are off unless you
set them, and off everything is as before. The worker reads them when it starts, so after any
change run `docker compose -f deploy/compose.yaml up -d worker`. Nothing in the database changes.

- **`STORY_MEMORY_TRIM_FLAGGED=true`** (**do not turn on for now**; see the note below): when the
  check flags only a small detail (a person's state, a tie, an event, a theme), that detail is
  removed and the rest is kept, instead of writing the chapter's notes again. To stop:
  `STORY_MEMORY_TRIM_FLAGGED=false`. Notes already trimmed stay as they are.
- **`FLEX_WAIT_SECONDS=30`** (recommended): when the half-price lane has no room for a call, the
  worker asks it again a few times over up to 30 seconds before paying full price (0 to 120; 0
  pays full price at once). The worker's job lease grows by the same amount. The worker's log
  says `flex had room for a background call after waiting N s` when it worked and `flex still had
  no room ... sending it standard` when it did not; many of the second mean the wait is too
  short. To stop: `FLEX_WAIT_SECONDS=0`.
- **`STORY_MEMORY_EXTRACTION_MODEL` and `STORY_MEMORY_REVIEW_MODEL`**: leave them unset for now
  (ADR 0061 section 2). Each must be exactly a chat model the app prices (`gpt-6.1-terra`,
  `gpt-6-luna`, ...), or the app refuses to start. **To go back from another writing model, set
  the variable to the old model by name, `STORY_MEMORY_EXTRACTION_MODEL=gpt-6.1-terra`. Never
  remove the line, or leave it empty, while books begun on another model exist.** Set, books
  begun with the other model keep it and new books use terra; removed, every book begun with the
  other model stops building (the job fails with a model migration required, and is not
  retried).

**Amended (2026-12-16).** On 15 December 2026, with `STORY_MEMORY_TRIM_FLAGGED=true` and
`FLEX_WAIT_SECONDS=30`, one chapter was built 40 times between 09:36 and 10:13 UTC: 100
extraction calls and 214 review calls, $1.08 in all. Each job failed with `internal_error` and
was cancelled in favour of the job left waiting behind it. It stopped when the provider's credit
ran out. The cause was the worker recording every reviewed failure as a retryable
`internal_error` (fixed in #258; ADR 0061, "Amended").

Now a chapter has a cap: once the calls made for it, by every run of every reader, add up to
$0.25, the next run publishes it as unremembered at no cost and the book goes on, however the
earlier runs ended. Calls that failed at the provider are not counted, so an account out of
credit or an outage never uses up a chapter's cap. To see what a chapter has cost:
`SELECT purpose, sum(usd) FROM cost_ledger WHERE book_id='<edition>' AND chapter_ordinal=<n> GROUP BY 1;`
No default changed.

**Leave `STORY_MEMORY_TRIM_FLAGGED` off** until both of these are true:

- its hosted test passes;
- one chapter has been built on the server with trimming on while you watch
  `docker compose -f deploy/compose.yaml logs -f worker` and the job's row in `jobs`.

## 4q. The free catalogue's index, built ahead (ADR 0062)

A command you run by hand builds the whole passage index (section 4o) of the free catalogue's 560
most-read books, most popular first, and keeps it for good, so a reader who adds one of them is
helped from their first question. For each book it downloads that one EPUB from Project
Gutenberg's mirror (10 seconds between downloads, one at a time), builds the index, and drops the
file: nothing of the book is kept but the index's positions and numbers. It costs no AI fees, only
processor time: roughly 30 to 65 hours of one core for all 560, so run it a night at a time.

**Before the first run:** the code with migration 0061 is deployed (`docker compose -f
deploy/compose.yaml up -d` as usual), `HOSTED_PASSAGE_INDEX=true` in `deploy/app.env` (section 4o,
step 1), and the owner has approved the privacy page's sentence (ADR 0062, question 1).

**Run it for a night** (8 hours here), in a one-off container of the worker service: it has the
worker's settings and database role, the way out to the internet, and the worker's limits (1 CPU,
1 GB). The running worker is not touched.

```
docker compose -f deploy/compose.yaml run -d --no-deps --name mothli-prebuild worker \
  python -m app.hosted.companion.passage_prebuild run --max-minutes 480
docker logs -f mothli-prebuild          # Ctrl-C leaves it running; it only stops the log
```

Check its limits once it has started: `docker stats --no-stream mothli-prebuild` should show a
memory limit of 1 GiB. If it shows the whole server's memory instead, set them yourself:
`docker update --cpus 1 --memory 1g --memory-swap 1g mothli-prebuild`. To leave more of the
processor to readers while it runs: `docker update --cpus 0.5 mothli-prebuild` (it then takes
about twice as long).

It prints one line per book, `12/560 gutenberg:1342: built (61 chapters, 512 windows embedded)
in 371 s` (or `already there`, `skipped (reason)`, `failed (reason)`), and at the end
`built N, already there N, partly built N, skipped N (...), failed N (...); N downloads in N
min`. Books with a complete index are not downloaded again, nor books it could not build lately
(it remembers them, and why), so the next night's run goes straight to the books still missing.
Run the same command each night until `status` (below) says all 560 have a complete kept set, or
that the rest are listed as not built. `failed (could not be fetched)` means Project Gutenberg did
not answer, answered "not found" at both its addresses, or redirected somewhere it may not follow;
it is not downloaded again for a week (or until `--recheck`). `failed (internal (SomeError))` is a
fault in Mothli on that book: the run goes on with the next one; tell whoever looks after the code,
with the book's number. If the database cannot be reached, the run stops at once with its summary.
The exit code is 0 when nothing failed, 1 when something did, 143 when it was stopped. Only one
run at a time: a second one prints `another run of this command is under way` and stops. Other
options: `--limit N` (how many of the most-read books, 560 unless you say), `--max-books N` (stop
after N downloads), `--pause-seconds N` (between downloads; 10 unless you say).

When it has ended, read its last line and remove the container:

```
docker logs --tail 1 mothli-prebuild && docker rm mothli-prebuild
```

**To stop it early:** `docker stop mothli-prebuild`. It lets go of the book it was building at
once and prints its summary (`stopped: asked to stop`); readers are only ever served whole
chapters of it, and the next run goes on where it stopped. Then remove the container as above.

**To see what is built:**

```
docker compose -f deploy/compose.yaml run --rm --no-deps worker \
  python -m app.hosted.companion.passage_prebuild status
```

It lists each kept book (`gutenberg:1342: ready, 61 chapters, 512 windows, kept since
2026-12-16`), each book it could not build (`gutenberg:84: not built (too_large), last tried
2026-12-16`), and ends with `kept sets N; not built N; of the first 560 catalogue books, N have a
complete kept set for this model`. It works with `HOSTED_PASSAGE_INDEX` off too, as `unkeep` does.

**Once a month**, add `--recheck` to a night's run: it downloads every book again (about a
gigabyte in all) to find the files Project Gutenberg has regenerated, builds and keeps the new
file's index, and hands the old one to the daily erase (removed 30 days after the last reader
holding the old file lets it go). It also tries again the books listed as not built. Until then, a
reader who adds a regenerated book is helped as before this section: the index is built as they
read.

**After a deploy that changes how books are split into chapters, or which chapters count as the
book proper**, run a night with `--recheck` as well: a kept index records the chapters as the code
that built it split the book, and `status` cannot tell whether it still matches without
downloading every book again. After a change of `PASSAGE_MODEL` (or of the index's window version)
the ordinary run builds every book again for the new model; the old model's kept indexes are
released book by book as the new ones are complete.

**To undo it** (the index of these books then goes the way of any other: the daily erase removes
each one 30 days after nobody holds its file):

```
docker compose -f deploy/compose.yaml run --rm --no-deps worker \
  python -m app.hosted.companion.passage_prebuild unkeep --all
```

or `unkeep --book 1342` for one book. It prints `kept sets unmarked: N`. Readers notice nothing
except that a book nobody holds will be indexed again, as they read, after its index is erased.
**Going back to code from before migration 0061:** with web and worker stopped, run
`backend/scripts/rollback_0061_passage_sets_kept.sql` as the 0060 script above shows. It makes
every kept index an ordinary one again (and forgets the books not built), so no `unkeep` is needed
first: the daily erase treats them as any other from then on.

## 4r. The free taste (ADR 0066)

With `HOSTED_FREE_TASTE=true`, a reader who never had a plan may see the cast and the story so far
in one book they choose, once, for its first three chapters. The catch-up on returning to that book
("Catch me up") opens with them; its "Last scene" tab is the reader's own last-read passage. The
chats, and the cast's Last Scene, stay behind the plan. It only shows notes already made, so it
should cost nothing. It needs story memory (section 4b) running: a book with no notes has nothing to
offer, and its readers keep the usual invitation. So does a reader past the warm-up
(`HOSTED_WARMUP_*`) in a book whose notes do not reach the end of the third chapter.

**Turn it on:** with migration 0066 deployed, set `HOSTED_FREE_TASTE=true` in `deploy/app.env` and
run `docker compose -f deploy/compose.yaml up -d web`. The worker does not read it.

**Turn it off:** set it to `false` and run the same command. The invitation is back at once, and
turned on again each reader still has the book they chose. The public pages, the Terms
and both store listings promise this free look: change them too if it stays off.

**Watch the first readers.** Who has chosen a book, and any money spent on a reply since, while they
still had no plan:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "SELECT t.owner_id, t.started_at, t.through, l.purpose, l.recorded_at, l.usd
   FROM reader_tastes t LEFT JOIN cost_ledger l
     ON l.owner_id = t.owner_id AND l.recorded_at >= t.started_at AND NOT l.background
   ORDER BY t.started_at DESC, l.recorded_at LIMIT 50"
```

Every reader without a plan should have one line with `purpose` and `usd` empty. A line with a
purpose is right only for somebody who has joined since; for anybody else, turn the taste off and
look into it. Background notes (`background` true) are the ordinary warm-up, which the taste neither
starts nor adds to, and story memory is on the notes account's own rows.

**Going back to code from before migration 0066:** turning the setting off stops the taste, but only
on code that has the migration: older code refuses to start on a database that has it. So, with web
and worker stopped and before the older code is deployed, run
`backend/scripts/rollback_0066_reader_tastes.sql` as the 0045 script above shows. It drops the
table, so which book each reader chose is forgotten.

## 5. Restoring

### 5.1 Test a backup (once a month, on the live server)

```
cd ~/mothli
deploy/restore.sh --test latest
```

It downloads the newest backup, decrypts it with the backup key in `deploy/.env`, checks its
checksums, restores it into a scratch database (`mothli_restore_test`) beside the live one, checks
that every table has the backup's row count and which migration the database is at, counts the
book files, then deletes the scratch database. Readers notice nothing, and the live database is
not touched. It needs free disk of about twice the backup's size (`df -h`). The last line says
`TEST RESTORE OK: ...`, which also proves your backup key opens your backups. Anything else ends
with `TEST RESTORE FAILED while ...`: keep that output and look at the backups before you need one.
`... while decrypting the backup` with `... does not open this backup` above it means the key in
`deploy/.env` is not the one the backup was made with; `... damaged or cut short` means the file
itself is broken (try the backup before it, by name). Either way nothing was restored.

To test an older one, name it instead of `latest` (the names come from
`docker compose -f deploy/compose.yaml run --rm backup`).

### 5.2 Restore for real

Only into an empty Mothli: a new server, or this one after removing everything. Restoring an
older backup loses everything readers did after it was made. You need the **same** `deploy/app.env`
the backup was made with (the book files' key) and the **same** `deploy/.env` (the backup key and
the R2 lines): your offline copies.

1. On a new server: steps 1.2 and 2.1, then put your offline copies of `deploy/.env` and
   `deploy/app.env` in `deploy/` (`chmod 600 deploy/.env deploy/app.env`). Do not run
   `deploy/setup.sh` before that: it would make new passwords and a new book files' key. If a
   store is switched on in `deploy/app.env`, put its key file back in `deploy/store-keys/` too
   (step 4m, "The key files"): the web does not start without it.
2. Only if this server already runs Mothli and you mean to replace everything on it:
   ```
   docker compose -f deploy/compose.yaml down --volumes
   ```
   This deletes the database and all book files on this server.
3. Build, then restore the newest backup:
   ```
   docker compose -f deploy/compose.yaml build
   deploy/restore.sh latest
   ```
   (or a backup's name instead of `latest`). It prints six numbered steps:
   1. downloads the backup, decrypts it with the backup key and checks its checksums;
   2. checks that the database and the book folder are empty (it refuses otherwise);
   3. makes the database roles from `deploy/.env` and restores the database in one go;
   4. puts the book files back;
   5. checks every table's row count against the backup's, and prints the migration the
      database is at beside this code's newest (`... at migration 0037; this code's newest is
      0037`). A backup made by older code is fine (the next step updates it); one made by newer
      code is refused: run `git pull` and start again;
   6. starts everything: the deployment step resets every permission and runs the app's own
      checks, and it waits until the web process answers "ready".

   The last line says `RESTORE OK: ...`. Anything else ends with `RESTORE FAILED while ...` or
   `RESTORE REFUSED: ...`, naming the step.
4. Check it: step 6 below (`curl https://YOURDOMAIN/api/health/ready` answers `{"status":"ready"}`),
   then open the site and sign in.
5. Erase again what was erased after the backup was made (the requests are in the restored
   database, so the same step finds them):
   ```
   docker compose -f deploy/compose.yaml run --rm purge
   ```
6. Put the scheduled jobs in this server's crontab: `deploy/setup.sh cron` (step 2.7).

### 5.3 Opening a backup by hand, without Mothli's code

You should never need this: `deploy/restore.sh` does it all. It is here so that your backups stay
yours even if Mothli's code were gone. A backup file (`mothli-backup-<date and time>.tar.age`) is a
standard **age** file (<https://age-encryption.org>; the format is age v1, encrypted to the X25519
key that `MOTHLI_BACKUP_ENCRYPTION_KEY` holds). Inside is an ordinary tar. On any Linux or Mac
computer:

1. Install the `age` tool: `sudo apt install age` (Ubuntu, Debian) or `brew install age` (Mac).
2. Get the backup file: from the server's `deploy/backups/` folder after a restore downloaded it,
   or from the Cloudflare dashboard (R2 > `mothli-protected-backups` > the file > Download).
3. Put the backup key in a file only you can read, from your offline copy of `deploy/.env`:
   ```
   (umask 077; grep '^MOTHLI_BACKUP_ENCRYPTION_KEY=' deploy/.env | cut -d= -f2- > backup-key.txt)
   ```
4. Decrypt and unpack it, then check its checksums:
   ```
   age --decrypt -i backup-key.txt -o backup.tar mothli-backup-DATE.tar.age
   mkdir backup && tar -C backup -xf backup.tar
   (cd backup && sha256sum -c SHA256SUMS)
   rm backup-key.txt backup.tar
   ```
   If the key is wrong, or the file was changed or cut short, `age` stops with an error: then
   stop too, and delete whatever it wrote (`rm -f backup.tar`). The `sha256sum` line prints `OK`
   for each of `database.dump`, `counts.txt` and `books.tar`.
5. The folder `backup` now holds the database (`database.dump`, for PostgreSQL's `pg_restore`),
   the row counts and the book files (`books.tar`, still encrypted with
   `HOSTED_STORAGE_FILESYSTEM_KEY`). On a Mothli server, `deploy/restore.sh` takes that folder's
   full path (for example `/root/backup`) in place of `latest`: it checks the checksums again and
   restores from it as from a download.
   The folder holds readers' emails and conversations: delete it (`rm -rf backup`) when done.

`deploy/restore.sh` takes only an encrypted backup file or such an unpacked folder: it refuses a
plain `.tar`, since Mothli never makes an unencrypted backup.

## 6. Is it healthy?

```
docker compose -f deploy/compose.yaml ps
```

Every service should say `running (healthy)`, and `migrate` `exited (0)`. From any computer:

```
curl https://YOURDOMAIN/api/health/live
curl https://YOURDOMAIN/api/health/ready
```

`live` answers `{"status":"ok"}` while the web process runs. `ready` answers `{"status":"ready"}`
only when the database answers, its permissions are exactly as reviewed, and its version is the
code's; otherwise `{"status":"not_ready"}` with code 503. Point an uptime monitor at `ready`.

Recent messages from a service:

```
docker compose -f deploy/compose.yaml logs --tail 100 web
```

## 6a. Alerts: how Mothli tells you something is wrong

A small program in your Cloudflare account, the watcher (`deploy/watch/`), emails you through your
domain's Email Routing when:

- **the site is down**: every 5 minutes it asks `https://YOURDOMAIN/api/health/ready`; after two
  bad answers in a row (not `ready`, or nothing within 10 seconds) you get one email, and one more
  when it is back;
- **a scheduled job failed**: the backup (03:00), the erasing of deleted accounts (04:00), the
  hourly Polar check, the hourly sweep of unaccepted links, the notice email (every 10
  minutes) and the hourly check of the app stores tell it how they went; a failure emails you
  at once, again at most every 6
  hours while it keeps failing, and once when it works again;
- **the AI is not answering**: every three hours the server asks the writer and the checker one
  small question each ("When the AI is not answering" below);
- **a book's story notes have stopped**: looked for once a day (05:20). You get one email, another
  when a further book stops, and otherwise a reminder once a week ("When a book's notes have
  stopped" below);
- **requests are failing on the server**: every 10 minutes the server counts the requests that
  ended in an error in the last hour, which the site check above does not see ("When requests
  are failing" below);
- **a job went quiet**: no word from the backup, the erasing or the stopped-books check for 26
  hours, from the AI check for 7 hours, from the Polar check, the sweep or the check of the app
  stores for 3 hours, or from the notice email or the check for server errors for an hour: once a day until it reports again (the
  job did not run, or the server cannot reach the watcher).

Each email says what happened and when, the first command to type, and the step of this runbook
to read. It is quiet until it has something to watch: the site until it has answered `ready` once,
each job until it has reported a success once. It costs nothing on Cloudflare's free plan.

The jobs report through `deploy/report.sh`: the first nine crontab lines of step 2.7 run each job
through it. It runs the job exactly as before, its output still going to the job's log, and then
tells the watcher `ok` or `fail` with one short line (for example the backup's
`BACKUP FAILED while ...` words; never anything of a reader). If the watcher cannot be reached,
the job is not affected and its log ends with `report.sh: could not tell the watcher ...`. Until
the two `MOTHLI_WATCH_` settings are in `deploy/.env`, it reports nothing.

**Once: setting it up**, after the first backup has worked (step 4.1; before that every night's
backup fails, and would email you). Your domain's Email Routing must be on, with your inbox
listed and **Verified** under Email Routing > Destination addresses: the watcher can send only to
such an address. Steps 1 to 4 are done on the computer that puts the watcher in place (it needs
Node.js and a bash terminal: on Windows, Git Bash), in the Mothli folder.

1. Sign Wrangler, Cloudflare's tool, in to your account. A browser page opens; check the account
   and choose Allow:
   ```
   npx wrangler@4 login --scopes account:read user:read workers:write workers_scripts:write workers_kv:write
   ```
   This lets Wrangler on this computer see your account and change your Workers and their storage,
   nothing else (without `--scopes` it would ask for everything Wrangler can do, billing included).
2. Put the watcher in place:
   ```
   cd deploy/watch
   npx wrangler@4 deploy
   ```
   The last lines show its address, `https://mothli-watch.SOMETHING.workers.dev`: keep it for
   step 5. If Wrangler asks for a workers.dev subdomain, any short name will do. If it wrote an
   `"id"` into `wrangler.jsonc`, leave that change out of git (`git checkout wrangler.jsonc`).
3. Make the watcher's token and send it to both places without it ever being shown: to the
   watcher, and over SSH into the server's `deploy/.env` (SERVER is how you reach the server with
   `ssh`; `~/mothli` is where Mothli is checked out there):
   ```
   token=$(openssl rand -hex 32)
   printf '%s' "$token" | npx wrangler@4 secret put WATCH_TOKEN
   printf '%s\n' "$token" | ssh SERVER '~/mothli/deploy/setup.sh set MOTHLI_WATCH_TOKEN'
   unset token
   ```
   The server answers `MOTHLI_WATCH_TOKEN ... looks right`. Nobody needs to keep a copy: to make a
   new one, run the same four lines with `set MOTHLI_WATCH_TOKEN --replace`.
4. Give the watcher its other settings, one at a time, still in `deploy/watch`; each asks for the
   value:
   ```
   npx wrangler@4 secret put SITE_URL
   npx wrangler@4 secret put MAIL_FROM
   npx wrangler@4 secret put MAIL_TO
   ```
   `SITE_URL`: `https://YOURDOMAIN`. `MAIL_FROM`: any address at your domain, for example
   `alerts@YOURDOMAIN` (it needs no mailbox). `MAIL_TO`: your verified inbox. While Polar's API
   key is not in yet (step 4c), also `npx wrangler@4 secret put JOBS_OFF` with the value
   `polar-check` (later: Cloudflare > Workers & Pages > mothli-watch > Settings > Variables and
   Secrets, and delete `JOBS_OFF`). Then `npx wrangler@4 logout`.
5. On the server, give it the watcher's address of step 2 (it asks for it):
   ```
   deploy/setup.sh set MOTHLI_WATCH_URL
   ```
   `deploy/setup.sh check` no longer lists the two `MOTHLI_WATCH_` settings under "Needed later".
6. Try it, on the server:
   ```
   deploy/report.sh backup -- false
   deploy/report.sh backup -- true
   ```
   Within a minute: "Mothli: last night's backup failed", then "Mothli: the nightly backup works
   again". This counts as the backup's first success, so from now on a night without a backup
   report emails you. Nothing came? Check the spam folder, then run `deploy/setup.sh check`;
   `report.sh` says `could not tell the watcher` when it cannot reach it.

**On a server set up before the AI check and the stopped-books check**: redeploy the watcher first
(sign in as in step 1 above, then step 2) so it knows the new jobs, then update the server (section
3) and run `deploy/setup.sh cron` again.

An email that `the AI check failed` or `the stopped-books check failed` means the check itself could
not run (an update was under way, say) and tells you nothing about the AI or the books. Look at its
log after the next run (three hours later, or the next morning): the last line should be a result.

**When the AI is not answering.** The email's "What it said" names the account: `writer` writes
the replies and the notes (OpenAI, unless you chose Anthropic), `checker` is TypeSafe. While
either is out, readers get no replies, though the site itself is up.

- `no credit left`: add credit on that provider's billing page. Nothing to restart: replies work
  again at once, and notes that were not written are asked for again as readers read on.
- `the key is refused`: make a new key at the provider, put it in with `deploy/setup.sh set
  OPENAI_API_KEY --replace` (or `TYPESAFE_API_KEY`, `ANTHROPIC_API_KEY`), then
  `docker compose -f deploy/compose.yaml up -d`.
- `no usable answer (...)`: it was asked three times over about a minute and a half. `network`:
  the server could not reach it. Otherwise look at the provider's billing page first (an Anthropic
  account with no credit shows up here too), then at its status page (OpenAI's is
  status.openai.com). Wait for the next check, or ask now:
  `docker compose -f deploy/compose.yaml exec -T web python -m app.hosted.ai_check`.

The questions are real calls, because the free ones still answer for an account with no credit.
They hold no book text and nothing of a reader, cost at most about a third of a dollar a month, and
are not in the spend records (`cost_ledger`).

**When a book's notes have stopped.** Three chapters in a row could not be written, so Mothli
makes no more notes for that file, for any reader (ADR 0044 section 3). Its readers keep the book
and the chat; people and events after the stop are missing. The email holds the id of the file's
notes, never a title or a reader. To see what went wrong with each chapter, with that id:

```
docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -c \
  "SELECT payload_metadata->>'chapter' AS chapter, sanitized_error->>'code' AS reason, completed_at FROM jobs WHERE payload_metadata->>'edition'='<id>' AND state='failed' ORDER BY completed_at"
```

`grounding_rejected` means the review refused the notes, `invalid_model_output` that the writer's
answer could not be used, `too_many_unremembered` is the stop itself. A chapter with no row reached
its spending cap (section 4p), or the account whose reading asked for it has been erased. Nothing
starts a stopped file again yet: that needs a change to the code, so pass the id and the reasons
on. The email that `the stopped-books check works again` means no reader has a stopped book any
more.

**When requests are failing.** The site can answer `ready` while readers get "something went
wrong": on 2 January 2027 about 3,000 requests failed within an hour (the database had no
connection left) and the site check saw nothing. For each request the server fails, the web
server writes one line to its log with the kind of failure and the route, never an error's
message or anything of a reader. The kind is the error's name in the code when nothing handled
it (the reader got a 500), or `HTTP503` and the like when the app itself answered 500 or more
("busy; try again shortly", say). `deploy/server-errors.sh` counts the last hour's lines every 10
minutes. The email's "What it said" is its line, for example
`server errors: 412 in the last hour (psycopg.OperationalError 409, HTTP503 3)`: how many, and
the four most frequent kinds. You get one email when it starts, another at once when a kind
appears that no email since it started has named, otherwise at most one every 6 hours, and
`the check for server errors works again` once an hour has passed with none.

The email's first command shows the last lines, each with its route. When the email names an
error (anything but `HTTP5..`), this shows the last one in full, with the place in the code:

```
docker compose -f deploy/compose.yaml logs --since 60m web | tac | sed '/Exception in ASGI application/q' | tac
```

That text can hold a reader's data: read it on the server and pass on only the error's kind, the
route and the lines that name files of the code. `psycopg.OperationalError` means the database
refused or lost a connection: look at `docker compose -f deploy/compose.yaml logs --since 60m db`.
`HTTP503` is the app saying it is busy or that the AI did not answer (the AI check above tells
you which account); the route says which part. On `/api/billing/polar` it can be a single answer
asking Polar to send a message again, which needs nothing. Anything else is most likely a fault
in the code. The count starts again
when the web server is replaced, so an update clears it. An email that
`the check for server errors failed` means Docker could not be asked for the log;
`deploy/backups/server-errors.log` holds what Docker said.

**On a server set up before the check for server errors**: redeploy the watcher first (step 2
above), then update the server (section 3) and run `deploy/setup.sh cron` again.

**Turning one watch off** (for example the Polar check before Polar is set up): the watcher's
setting `JOBS_OFF`, the jobs not to watch separated by commas, as in step 4. To stop everything,
Cloudflare > Workers & Pages > mothli-watch > Settings > Trigger events: delete the cron trigger.

## 6b. Measuring what paying readers use and what the calls cost

Before and after a change meant to make the chat cheaper, take the numbers (read only; it writes
nothing):
```
docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.measure
```
`--days 7` looks at the last 7 UTC days instead of 30. It prints one line of JSON, numbers and
account ids only (never a title, a word of a conversation or an email address):

- `readers`: one entry per paying reader (`state` `paying`, as `app.hosted.plans show` says):
  `replies_per_day` for every day of the window, `replies_per_month` for every month they have
  talked with Mothli, and `unique_uploads`, how many books on their shelf are files they uploaded
  that no other account has (Mothli builds that book's story memory for them alone). A reply is
  one writer call of a reply in a book or on the home page; its checks and second looks are not
  counted.
- `calls`: every account's calls in the window, per `purpose` and `phase`: how many, and the
  totals of full-price input, input written to the provider's cache, input read from it, output,
  and `usd`. `calls_without_split` counts calls whose cache split is not known (from before this
  was recorded, a failed call, a check or an embedding); their whole input counts as full price.

To compare, run it for the same number of days before the change and again after it.

## 6c. Daily totals on your own dashboard

`deploy/totals.py` counts each UTC day's totals and sends them to a dashboard of yours every hour
at :50: readers active, sign-ups and sign-ins (web, iOS, Android), books added, readers who
finished a first chapter, readers who took the free look, messages to Mothli, marks, checkouts
started, plans paid, AI cost and failed jobs. Numbers only: no account, address, name, title or
word a reader wrote leaves the server (decision D58). The shared library and the demo reader are
not counted. "Readers active" is known for today only, so it starts on the day you switch this on;
the rest go ten days back.

A first chapter is finished once 80% of its text was read in Mothli; a chapter marked as read, and
a piece under 1,000 characters (usually a dedication or a title page), don't count. The day is
approximate. The database keeps only the last time each chapter was read, and a reader counts on the
earliest of those days, so reading a chapter's last pages later, or going back to it, can move them
to a later day. Days older than the ten resent are no longer corrected: a reader who moves after
that is on both. Removing the book, or reading it fresh, forgets its chapters, so the next one they
finish counts as their first.

It sends nothing until `deploy/.env` has `MOTHLI_TOTALS_URL` (an address that takes
`{"metrics": [{"day", "section", "name", "segment", "value", "position"}]}` by POST with a bearer
key) and `MOTHLI_TOTALS_TOKEN` (that key). Try it once by hand; it answers `sent 10 days`:
```
python3 deploy/totals.py
```
Its log is `deploy/backups/totals.log`. A missed hour is made up by the next one.

## 7. When something is wrong

- **A reader says the site is down.** Run the two `curl` lines of step 6.
  - `live` fails too: `docker compose -f deploy/compose.yaml ps`, then
    `docker compose -f deploy/compose.yaml up -d --wait`.
  - `ready` says `not_ready`: run the deployment step by hand; it names what is wrong:
    ```
    docker compose -f deploy/compose.yaml run --rm migrate
    ```
    `refused: ... is not set` means a setting is missing in `deploy/.env`. `failed: ...` names
    the check that failed. Then `docker compose -f deploy/compose.yaml restart web`.
- **The web process stops right after starting.** `docker compose -f deploy/compose.yaml logs
  --tail 50 web`. A line `hosted mode requires NAME` names a missing setting in
  `deploy/app.env`; `the streamed chat in hosted mode requires NAME` means one AI key is filled in
  and the other is not (fill in both, or empty both).
- **A scheduled job's log (`deploy/backups/purge.log`, for example) or the worker's ends in
  `ValidationError ... requires ...`.** The job read `deploy/app.env` and stopped before doing
  anything, so nothing was changed. The line names what is missing. If it names a `POLAR_` setting or
  `HOSTED_BILLING_DSN`, the server's code is older than the one that keeps Polar's settings to
  the web process: `git pull` and `docker compose -f deploy/compose.yaml up -d --build --wait`
  (step 3), then run the job by hand once (`docker compose -f deploy/compose.yaml run --rm
  purge`). Otherwise fill in what it names, as for the web process above.
- **Readers see no chat.** Both AI keys in `deploy/app.env` are empty (or the file was made from
  an older template whose chat lines were commented out: copy the chat section from
  `deploy/app.env.example`). Fill them in, then
  `docker compose -f deploy/compose.yaml up -d --wait`; readers see the chat after their next
  sign-in or page reload.
- **A reader is stuck at a limit.** See their limits (leave out `--owner READER_ID` to list
  everyone; the ids are also in the audit log):
  ```
  docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.limits show --owner READER_ID
  ```
  Only a paying reader can reach one (ADR 0046: talking with Mothli is the plan from the first
  question); setting a reader's own day or month limit with `app.hosted.limits` replaces the
  default caps for them. A reader who does not pay is refused by the plan, whatever their limits:
  give them a gift (below) to let them in.
- **Mothli on the house: your own account and test accounts** (ADR 0045, gifts). A gifted account
  is a paying reader without Polar, held only by a paying reader's hidden day and month guards ($1.00 and $4.00), or by its own limits if you set
  them with `app.hosted.limits`. Find the account's id in the audit log (below; sign in with it
  first), then give it a gift for good:
  ```
  docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.plans gift ACCOUNT_ID
  ```
  or until the end of a day (UTC), for a tester:
  ```
  docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.plans gift ACCOUNT_ID --until 2027-06-30
  ```
  Look at where an account stands (the state and the gift's date; never a book or a word of a
  conversation):
  ```
  docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.plans show ACCOUNT_ID
  ```
  It prints one line, for example
  `{"gift_until": "for good", "owner_id": "…", "paid_by": "gift", "state": "paying", "why": null}`.
  `state` is `new` (never had a plan or a gift), `ended` (with `why` `plan`: a plan or a gift
  that stopped) or `paying` (`paid_by`: `gift` or `polar`, step 4c). End a gift with
  `... python -m app.hosted.plans gift ACCOUNT_ID --end`; the account is then wherever it would
  be without it: `ended` if it has had a Polar plan, else `new`. Either way Mothli is closed to
  it until it pays. (A gift that simply runs out keeps its date, so the account shows `ended`.)
  `HOSTED_FREE_DAYS` and `HOSTED_FREE_USD` are gone (ADR 0046); if `deploy/app.env` still has
  them, they are ignored, and the lines can be deleted.
- **"Add to my books" in the free library always says Mothli couldn't get the book.** The web
  process fetches each book itself, over HTTPS, from Project Gutenberg's `gutenberg.pglaf.org`
  and `www.gutenberg.org` (nowhere else, and through no proxy). If your server's provider or a
  firewall limits outbound traffic, allow those two hosts on port 443. To check from the server:
  `docker compose -f deploy/compose.yaml exec web python -c "import httpx; print(httpx.head('https://gutenberg.pglaf.org/').status_code)"`.
- **What happened to an account.** The audit log holds no content, only what happened and when:
  ```
  docker compose -f deploy/compose.yaml run --rm tools python -m app.hosted.audit show --owner READER_ID --limit 50
  ```
- **The server is out of disk.** `df -h`. Backup files left in `deploy/backups/` by a failed upload
  (step 4.2) can go once a later backup has worked: `rm deploy/backups/mothli-backup-*.tar.age`.
- Anything else: save the output of `docker compose -f deploy/compose.yaml logs --tail 300 > problem.txt`
  and hand it to whoever looks after the code. It holds no reader content and no password.

## 8. Only you can fill in

`deploy/setup.sh check` lists, by name, whichever of these the settings files still lack.

- The domain name (`MOTHLI_DOMAIN`), and adding it to Cloudflare.
- The Cloudflare tunnel and its token (`CLOUDFLARE_TUNNEL_TOKEN`), the rate-limit rule and the
  cache rule.
- The server and its size.
- The sign-in service: which one, and its issuer, client ID and client secret (`OIDC_*`).
- The two AI accounts and their keys, for Mothli's chat: the writer (`OPENAI_API_KEY`, or
  `ANTHROPIC_API_KEY`) and the checker, TypeSafe (`TYPESAFE_API_KEY`), in `deploy/app.env`.
- The spending caps: $1.00 per reader per day and $4.00 per reader per month (a paying or gifted
  reader's hidden guards, decided 23 November 2026, ADR 0045), $15 a day for the whole platform
  and $10 a day for story memory (ADR 0044) are the owner's numbers. There are no free weeks
  (ADR 0046): talking with Mothli is the plan from the first question.
- Polar web billing (step 4c) uses the product credentials, signed webhook and hourly reconciliation job. Store the billing role password in `MOTHLI_DB_BILLING_PASSWORD` in `deploy/.env`.
- The app stores (step 4m): the two subscriptions in App Store Connect and in Play Console at
  the web plan’s prices, Apple's In-App Purchase key (its file, key ID and issuer ID), Google's
  service account and its JSON key with the two Play Console permissions, the eleven `APPLE_`
  and `GOOGLE_PLAY_` lines in `deploy/app.env`, and the two key files in `deploy/store-keys/`.
- The phone apps (step 4e): the Auth0 Native application and its client id
  (`OIDC_NATIVE_CLIENT_ID`), the attempt key (`NATIVE_ATTEMPT_KEY`), Apple's and Google's app ids
  in its Device Settings, the staging test, and the oldest builds still allowed.
- Who runs Mothli, for the public pages (step 4d): `OPERATOR_LEGAL_NAME`, `OPERATOR_COUNTRY` and
  `OPERATOR_CONTACT_EMAIL` in `deploy/app.env`, and a lawyer's reading of the terms and the
  privacy notice before going live.
- How long backups are kept, and where the off-server copies go. That is also how long a deleted
  account's data lives on in backups (step 4), and the privacy page says two weeks: change both
  together.
- Where the offline copy of `deploy/.env` and `deploy/app.env` is kept.
