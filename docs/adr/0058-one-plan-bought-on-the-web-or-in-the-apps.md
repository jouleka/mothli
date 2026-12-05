# ADR 0058 — One plan, bought on the web or in the apps

**Status:** Accepted (2026-12-05). Extends ADR 0045 (the paid plan through Paddle), ADR 0046
(no free weeks) and ADR 0047 (the iPhone and Android apps, which until now sold nothing).

## Context

The apps must sell the plan through their stores: Apple's in-app purchase and Google Play
Billing. The owner's rule: **one plan**. Bought on the web (Paddle), in the iPhone app (Apple) or
in the Android app (Google), it is the same plan, at the same prices, and works everywhere the
reader signs in. Version 1 is plain: a subscription stays with the account it was bought for,
there is no refund-abuse machinery, no block list and no store webhook. Refunds, expiries and
renewals are learned by asking the stores again, every hour and on demand.

## Decision

### 1. One answer to "does this reader pay?"

`reader_plan_state(reader)` (migration 0054) stays the one function every gate asks: the routes,
the spend check, the worker's claim, the operator's commands. It now also answers `paying`
while the reader has a store subscription that gives access, and `paid_by` may be `apple` or
`google`. The label's order: a gift that lasts today; then a live Paddle plan; then the store
whose subscription lasts longest (Apple before Google when they end together). A reader who
only ever had a store plan and lost it is `ended` with why `plan`. The larger first paid month
(ADR 0045 section 4) stays Paddle's alone.

A store subscription gives access while its status is `active` or `grace` (the store's own
grace period: Apple's status 4, Google's `IN_GRACE_PERIOD`) and its `period_ends_at` plus
**two hours** is ahead. The two hours cover the hourly check: a renewal the store made is seen
before the old period's end is acted on.

`retrying` gives no access. It is Apple's billing retry period (status 3) and Google's account
hold (`ON_HOLD`): the paid time and any grace are over and the store goes on trying the card,
for up to 60 days. Both stores say such a subscription gives nothing, and Mothli follows them.
(A first version of this change kept access for those 60 days, as Paddle's `past_due` does;
that was a mistake in the change, never a decision of the owner's, and was corrected before
anything was deployed.) The row is still listed among the plan's `sources`, with `retrying`
true, no next date, and `renews` as the store says, so the apps can say the last payment did
not go through: a source can be listed while the plan is not `paying`. It does not stop the
web or the apps from selling the reader a plan.

`ended` and `revoked` (refunded, or taken back) give nothing, whatever the dates; Google's
`PAUSED` is stored as `ended`.

### 2. What is stored

`plan_subscriptions`, one row per store subscription for the account that holds it: the store,
the environment (`production` or `sandbox`), the store's id for it (Apple's
`originalTransactionId`; for Google the SHA-256 of the purchase token, so the token is never a
key), Mothli's product key (`monthly` or `yearly`), the reference the store is asked again with
(Apple's transaction id, Google's purchase token: treated as a secret, never logged, never in a
reader's copy of their data), the status, the end of access, whether it renews, and when the
store was last asked. No amount, no receipt, nothing the store did not say. Row-level security
as on every owner table; only the billing role writes it; the tenant role reads the reader's
own rows; the worker and the operator read the four columns `reader_plan_state` needs and
nothing else; the rows go with the account when it is erased.

Each account has a **binding token**, a random UUID kept in `reader_plans.store_account_token`,
made the first time an app asks for the plan, never the account's id. The app gives it to the
store with the purchase (Apple's `appAccountToken`, Google's `obfuscatedExternalAccountId`), so
the store's own answer names the account a purchase was bought for.

### 3. Asking the stores

Two small clients behind one interface (`app/hosted/store_api.py`), so the routes and the check
never know which store they ask and the tests stand a fake in for either. No vendor SDK: each
client is a few HTTP calls, and `cryptography` and `httpx` are already dependencies.

**Apple, the App Store Server API** (`app/hosted/apple_store.py`). An ES256 JWT (issuer id, key
id, bundle id, the In-App Purchase key) authorizes each request. A purchase the app sends is
looked up with Get Transaction Info, in production first and in the sandbox when production
answers error 4040010, as Apple's overview says to do without environment information; its
status is then read with Get All Subscription Statuses. Every signed payload Apple returns is
verified here, not trusted because it came over TLS: the JWS's `x5c` chain must be three
certificates ending in Apple Root CA - G3 exactly (bundled), the intermediate and the signing
certificate must carry Apple's marker extensions, each must be issued by the next and valid
now, and the ES256 signature must check. That is what Apple's own App Store Server Library
does without its optional online revocation check, which version 1 leaves out. Checked: the
bundle id is ours, the product is one of the two, the type is an auto-renewable subscription,
`inAppOwnershipType` is `PURCHASED` (a Family Sharing copy grants nothing), no revocation date.
Status: 1 active; 4 grace, with access until the grace's end; 3 retrying (no access); 2
ended; 5 revoked.

**Google, the Play Developer API** (`app/hosted/google_play.py`). A service account's OAuth
token (scope `androidpublisher`) authorizes `purchases.subscriptionsv2.get` by package and
purchase token. Checked: the line item is our subscription and one of its two base plans.
State: `ACTIVE`, and `CANCELED` until its expiry, are active; `IN_GRACE_PERIOD` is grace;
`ON_HOLD` is retrying (no access); `PAUSED` and `EXPIRED` are ended; `PENDING` (Google still waits for
the payment) decides nothing: it is answered like a store that could not be asked, so the app
keeps the purchase. A purchase Google reports unacknowledged is acknowledged from the server
as soon as it is recorded (whichever account it is recorded on), and again by the hourly check
while Google still says so, so it is never refunded after three days because the app died
before acknowledging it, or because the app was answered `409` and does not acknowledge. A
purchase with `testPurchase` set is a license tester's and is stored as `sandbox`.

Each call has a timeout and one retry. A store that is slow, down, refusing Mothli's own
credentials or answering something that cannot be verified is **unreachable**: nothing is
decided, nothing is written, and the app or the next check asks again. Only a clear answer
that the purchase is not one Mothli honours is **invalid**.

"Not found" is not such an answer about a reference the app has just sent: Apple's
"transaction id not found" in both environments, and Google's 404 (or 400) about a well-formed
token, are answered like a store that could not be asked. A purchase made a moment ago may not
be known to the store's servers yet, and a wrong bundle id or package name in the settings
answers the same for every real purchase; called invalid, the iPhone app would finish the
transaction and the Android app would leave it unacknowledged, to be refunded. The price is
that a reference nobody ever sold is asked about again each time the app starts. About a
subscription stored before, which the store answered for once, "not found" does end it.

Pages read (December 2026):

- Apple: App Store Server API (overview, "If you don't have environment information");
  Get Transaction Info; Get All Subscription Statuses; `status`; `TransactionIdNotFoundError`;
  `JWSTransactionDecodedPayload`; `JWSRenewalInfoDecodedPayload`; `JWSDecodedHeader` (the `x5c`
  chain); `inAppOwnershipType`; `autoRenewStatus`; Generating JSON Web Tokens for API requests;
  Creating API keys to authorize API requests
  (developer.apple.com/documentation/appstoreserverapi/...); Apple PKI
  (apple.com/certificateauthority).
- Google: `purchases.subscriptionsv2` and its `get`; `purchases.subscriptions.acknowledge`
  (developers.google.com/android-publisher/api-ref/rest/v3/...); Getting started, for the
  service account's two permissions (developers.google.com/android-publisher/getting_started);
  the lifecycle of a subscription
  (developer.android.com/google/play/billing/lifecycle/subscriptions).

Real-time developer notifications and App Store Server Notifications are not used.

### 4. The routes

- `GET /api/billing/plan` keeps every field and adds `paid_by`, `sources` (every live paid
  source, and a store subscription whose payment is being retried after its period, which
  pays for nothing: its seller, kind, whether it renews, its next date, whether a payment is being
  retried, and where it is managed) and, for an app's session where its platform's store is
  switched on, `store` (what both stores sell here, the account's binding token, and whether
  the app may sell now: not while the reader pays through Paddle or a store, has not said yes
  to the AI question, or is waiting to be erased). A browser is never given `store`. While a
  store plan is live the browser is offered no checkout, and `POST /api/billing/checkout`
  refuses the same reader, so the web never sells a second plan to a store payer.
- `POST /api/billing/store/purchases`, for the apps alone (a bearer session; the browser's
  cookie is told `app_only`): `{"store", "product", "reference"}`. The store is asked. Which
  plan was bought is the store's answer alone: `product` is the app's belief, may be null or
  left out, and decides nothing (Play does not tell the app the base plan of a purchase it
  finds, and hands back an owned purchase under whichever plan was just tapped).

  **Whose purchase it is** does not depend on whose session sends it. A phone's store account
  outlives a sign-out, so the app can send one reader's unfinished purchase under the next
  reader's session, and it finishes the purchase with the store on the answer. So: an account
  that already holds the subscription keeps it; else it is the living account whose binding
  token the store's own answer carries; else (no token: bought outside the app or redeemed; or
  a token naming no living account) the account that sends it first. The row is written for
  that account by the request that delivers it, and Google's purchase acknowledged, so the
  reader who paid is on the plan at once and never has to send it again.

  **The app finishes a purchase on three answers and keeps it, to send again, on any other**,
  so only these judge a purchase:
  - `200` with the plan: the purchase is this account's, recorded as what the store says it
    is now. One that has expired or was refunded is still answered `200`: it gives nothing,
    and the plan says so. Sending it again is answered the same (each renewal is sent again).
  - `409 purchase_other_account`: it is another account's (and, when its token names that
    account, was recorded there just now).
  - `422 purchase_invalid`: the store itself says the reference is no purchase Mothli honours
    (another app, another product, a Family Sharing copy, a Google purchase over for more
    than 60 days), or the reference is not a transaction id or a purchase token at all. On
    Android the app does not acknowledge after this answer, so Google refunds the purchase:
    it is never given for anything that may yet change.

  Never final: `502 store_unreachable` (the store could not be asked or its answer not
  verified, that store is not switched on here, the store does not know the reference, Google
  still waits for the payment, or the row could not be written), `422 request_invalid` (the body is not this route's: no purchase
  was judged), and every other answer.
- `GET /api/billing/ending` (the one billing route a reader waiting to be erased may call)
  also lists the reader's store subscriptions (live, or being retried), in the shape of the plan's `sources`.

**Money already taken is never refused.** The purchase route does not ask for the AI consent,
is open to a reader waiting to be erased and to a session on probation (ADR 0052), and is
exempt from the old-build gate (ADR 0047): a purchase the store vouches for is recorded,
whatever state the account or the app is in. The plan and its ending are exempt from that
gate too: whatever the build, a reader can see what they pay for, which store still renews it
and where to cancel, and a purchase an old build made is bound to its account (the binding
token is read from the plan).

The purchase route and the store section exist only where a store's settings are all present,
each store on its own. With none, the server behaves exactly as before.

### 5. Keeping it true

`python -m app.hosted.store_check`, hourly from the server's crontab, in the web container
(which alone holds the two key files). It asks the stores again about every subscription that
is live, in grace or retrying, or whose access ended in the last 35 days (a reader may renew
in the store after a lapse without opening the app): up to 500 a run, first those whose period
is over or ends within two hours, then the longest unasked. It prints
`checked N, changed N, failed N` and nothing of any reader. A store that fails three times in a
row is left alone for that run. A subscription the store no longer finds, or no longer vouches
for, is ended.

The plan sheet asks too: before answering `GET /api/billing/plan` the server re-asks the store
about a subscription of the reader whose period has passed, or which was not asked about for
twelve hours, or which ended lately; at most two subscriptions, one short call each with no
retry, never within a minute of the last ask, and never failing the plan (it is answered from
what is stored). So a renewal shows the moment the reader opens the sheet.

**A refund.** The plan a full refund paid for ends at the next check after the store reports
it: Apple answers status 5 or a revocation date; Google answers `EXPIRED` once it has taken
the purchase back. In the worst case that is the hour between two runs plus the run itself,
while a store can be reached and no more subscriptions wait than a run takes (500; `--size`
raises it to 1000); otherwise the first run that reaches it. A refund given in Play Console
without removing the entitlement does not end the plan, by Google's design: the operator
chooses "refund and revoke" there.

### 6. Sandbox purchases are honoured in production

TestFlight builds, App Review and sandbox testers buy in Apple's sandbox; Play's license
testers buy test purchases. App Review reviews the build against the production server and
must see a purchase work, so a sandbox purchase is honoured here, with its own real expiry
(the stores keep test periods short and renew them only a limited number of times), and
stored as `sandbox`. The cost: for as long as such a purchase lasts, a tester or reviewer is a paying
reader who paid nothing, within the same per-reader caps as anyone (ADR 0045). Only people the
owner let in can make one: a build signed for the app, or an address on Play's tester list.

### 7. Deleting the account

Mothli cannot end an App Store subscription for a reader, and version 1 does not use Google's
API to end one either. Asking to delete cancels nothing in a store. The app is told which
store still renews and when (`sources` on the plan and on `GET /api/billing/ending`, with
`manage_at`), and tells the reader to cancel there. The purge **does not wait** for a store
subscription as it waits for a Paddle plan that still renews: Mothli could never make a store
stop, so waiting could be for ever. After the 30 days the account is erased with its rows,
whatever the store still charges; the subscription then belongs to no account here, and if the
same person signs up again their app can send it to the new account. While the account waits
(the 30 days), its subscription is still its own and no other account can take it.

### 8. The reader's copy of their data

`your plan.json` gains `bought_in_an_app`: for each store subscription the store, the kind,
the status as the store last gave it, whether it was a test purchase, whether it renews, and
its dates. The reference and the store's ids are left out.

### 9. Settings

`APPLE_IAP_ISSUER_ID`, `APPLE_IAP_KEY_ID`, `APPLE_IAP_KEY_PATH`, `APPLE_BUNDLE_ID`,
`APPLE_PRODUCT_MONTHLY`, `APPLE_PRODUCT_YEARLY`; `GOOGLE_PLAY_CREDENTIALS_PATH`,
`GOOGLE_PLAY_PACKAGE`, `GOOGLE_PLAY_SUBSCRIPTION`, `GOOGLE_PLAY_BASE_MONTHLY`,
`GOOGLE_PLAY_BASE_YEARLY`. A store is on with all of its settings and off with none; a store
half set, a value of the wrong shape, a missing or unreadable key file, or a store without the
billing role stops the start and is a blocking item of `deploy/setup.sh check`. The two key
files live in `deploy/store-keys/` on the server and are mounted read-only into the web
container alone.

## What version 1 leaves out, and why

- **Moving a subscription between accounts.** A subscription stays with the account it was
  bought for until that account is erased. A reader who bought on one account and signs in to
  another is told `purchase_other_account` (and the purchase is kept on, or recorded for, the
  account it was bought for). Moving one needs a rule for who may take it and
  what the old account keeps; the owner chose to wait for a real case.
- **Store notifications** (App Store Server Notifications, Play's real-time developer
  notifications). They would shorten the hour to seconds, at the price of two more public
  routes, their signatures and their replay rules. Asking again is enough at this size and
  cannot be forged.
- **Refund-abuse handling**: no consumption reports to Apple, no voided-purchases list from
  Google, no count of refunds, no block list.
- **Price and product changes.** Each plan is one product per store. Changing a product id in
  the settings ends every subscription bought under the old one at its next check (the store
  no longer answers with one of Mothli's products); a second id per plan, as Paddle's prices
  have, is not built. A reader who changes plan inside a store (Google issues a new purchase
  token) is seen when the app sends the new purchase; the old one ends when Google says so.
- **Offers, introductory prices and Family Sharing.** A shared copy grants nothing.
- **Online revocation checks** of Apple's certificates.
- **Stopping a second plan bought outside Mothli's screens.** The apps and the web each refuse
  to sell to a reader who already pays, but a store's own screens can resubscribe a reader who
  also pays through Paddle. Both then run; it is settled by a refund.

## Consequences

- A reader who pays in an app is a paying reader on the web and on the other phone, with no
  step of their own.
- What Mothli knows of a store subscription is up to an hour old, unless the reader opens the
  plan sheet.
- The hourly check is the only way an expiry or a refund is learned: the watcher emails when
  it fails or goes quiet for three hours.
- Going back before migration 0054 drops every store row and binding token; store payers stop
  being paying readers at once though the store still charges them
  (`backend/scripts/rollback_0054_store_subscriptions.sql` says what to do first).
