-- ADR 0058: the plan bought in the apps, through Apple's in-app purchase or Google Play Billing
-- (app/hosted/store_purchases.py, app/hosted/store_check.py). One plan: bought on the web through
-- Paddle, or in either app, it makes the reader paying everywhere they sign in.
--
-- One row per store subscription, for the account it belongs to. Written only by the billing
-- role, for the account its transaction is set to (row-level security, as for reader_plans);
-- the tenant role reads the reader's own rows (where they stand, and the plan sheet), the worker
-- and the operator read four columns through reader_plan_state. Nothing is stored that the store
-- did not say, and no amount: the status and dates are what the store last answered.
--
-- Safe on a running system by itself, before scripts/hosted_roles.py grants anything: the one
-- object the running web and worker already use that changes here is reader_plan_state, which
-- runs as its caller and from now on reads plan_subscriptions; the last statement of this file
-- lets every role that may execute it read the four columns it needs, in this transaction. So
-- a deployment that stops after the migrations (a failed backfill, a failed grant) leaves
-- every plan gate answering. lock_timeout: reader_plans is read by every gated request, and
-- the new column takes its exclusive lock for an instant; behind a long transaction the
-- migration gives up (and the deployment stops, to be run again) rather than queue readers.
SET LOCAL lock_timeout = '5s';

-- The columns of plan_subscriptions:
--
--   provider     apple or google
--   environment  production, or sandbox (TestFlight, App Review, Play's license testers): a
--                sandbox purchase is honoured with its own expiry (ADR 0058)
--   original_id  Apple's originalTransactionId; for Google, the SHA-256 (hex) of the purchase
--                token, so the token itself is never a key or an index
--   product      Mothli's key for the plan: monthly or yearly
--   reference    what the store is asked again with: Apple's transaction id, Google's purchase
--                token. Treated as a secret: never logged, never in the reader's copy
--   status       active, grace (the store keeps access while it retries a payment), retrying
--                (the paid period and the grace are over and the store still retries the
--                payment: Apple's billing retry, Google's account hold; no access, as both
--                stores say), ended, revoked (refunded or taken back)
--   period_ends_at  the end of access the store gave: the period's end, or the grace's end
--   auto_renews  whether the store will renew it (the reader can turn this off only in the store)
--   checked_at   when the store was last asked about it (a failed ask by the regular check
--                counts, so one subscription a store cannot answer for is not asked first for
--                ever; what is stored changes only with an answer)
--   first_paid_at  the first time this subscription made the reader paying (a record only; the
--                larger first paid month stays Paddle's, ADR 0045 section 4)
--   unacknowledged  Google only: the store still waits for the purchase to be acknowledged
--                (three days, then it refunds it). Set from the store's answer, cleared when
--                Mothli's acknowledgement is accepted; the regular check takes these first
CREATE TABLE plan_subscriptions (
  owner_id        UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider        TEXT NOT NULL CHECK (provider IN ('apple', 'google')),
  environment     TEXT NOT NULL CHECK (environment IN ('production', 'sandbox')),
  original_id     TEXT NOT NULL,
  product         TEXT NOT NULL CHECK (product IN ('monthly', 'yearly')),
  reference       TEXT NOT NULL CHECK (length(reference) BETWEEN 1 AND 2048),
  status          TEXT NOT NULL
    CHECK (status IN ('active', 'grace', 'retrying', 'ended', 'revoked')),
  period_ends_at  TIMESTAMPTZ,
  auto_renews     BOOLEAN NOT NULL DEFAULT false,
  checked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  first_paid_at   TIMESTAMPTZ,
  unacknowledged  BOOLEAN NOT NULL DEFAULT false,
  PRIMARY KEY (provider, original_id),
  CONSTRAINT plan_subscriptions_original_shape CHECK (
    (provider = 'apple' AND original_id ~ '^[0-9]{1,40}$')
    OR (provider = 'google' AND original_id ~ '^[0-9a-f]{64}$'))
);

CREATE INDEX ix_plan_subscriptions_owner ON plan_subscriptions (owner_id);

ALTER TABLE plan_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE plan_subscriptions FORCE ROW LEVEL SECURITY;
CREATE POLICY plan_subscriptions_owner_isolation ON plan_subscriptions
  USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());

-- The account's binding token: a random UUID, made by the billing role the first time an app
-- asks for it, which the app gives the store with a purchase (Apple's appAccountToken, Google's
-- obfuscatedExternalAccountId), so the store's answer names the account it was bought for. It is
-- never the account's id. NULL until first asked for.
ALTER TABLE reader_plans ADD COLUMN store_account_token UUID UNIQUE;

-- Whether a store subscription was ever recorded for the account: set with the first one and
-- never taken back. A subscription's row can leave its account (a lapsed one the store says was
-- bought again for another account moves to it; a Google purchase replaced by a new one goes),
-- and the reader it left is still one whose plan ended, never a new reader again.
ALTER TABLE reader_plans ADD COLUMN had_store_plan BOOLEAN NOT NULL DEFAULT false;

-- Who holds a store subscription, and whose binding token a purchase carries: the one look
-- across accounts claiming a purchase needs, answered as two ids (either NULL: no such row, no
-- such token, or the account is erased). It runs as the migration owner, so the billing role
-- sees no other reader's row; only the billing role may execute it (scripts/hosted_roles.py).
CREATE FUNCTION store_purchase_holders(store TEXT, original TEXT, token UUID)
RETURNS TABLE (holder UUID, named UUID)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  SELECT
    (SELECT person.id FROM public.plan_subscriptions AS held
     JOIN public.users AS person ON person.id = held.owner_id
     WHERE held.provider = store_purchase_holders.store
       AND held.original_id = store_purchase_holders.original
       AND person.status <> 'deleted'),
    (SELECT person.id FROM public.reader_plans AS plan
     JOIN public.users AS person ON person.id = plan.owner_id
     WHERE store_purchase_holders.token IS NOT NULL
       AND plan.store_account_token = store_purchase_holders.token
       AND person.status <> 'deleted');
$$;

REVOKE ALL ON FUNCTION store_purchase_holders(TEXT, TEXT, UUID) FROM PUBLIC;

-- The regular check (python -m app.hosted.store_check): up to ``size`` store subscriptions of
-- accounts that are not erased, each live (active, grace, retrying) or whose access ended within
-- ``recent_days`` (a reader may renew after a lapse). First a paid purchase Google still waits
-- to have acknowledged (it refunds one left three days); then those whose access is about to
-- run out or has (a live one whose period ends within two hours or is over: a renewal, an
-- expiry or a payment retried is due); then the least recently asked, so every one is reached
-- over the runs. Ids only: the check reads each row as its reader.
CREATE FUNCTION store_subscriptions_to_check(size INTEGER, recent_days INTEGER)
RETURNS TABLE (reader UUID, provider TEXT, original_id TEXT)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  SELECT held.owner_id, held.provider, held.original_id
  FROM public.plan_subscriptions AS held
  JOIN public.users AS person ON person.id = held.owner_id
  WHERE person.status <> 'deleted'
    AND (held.status IN ('active', 'grace', 'retrying')
         OR held.period_ends_at > now() - make_interval(
              days => LEAST(GREATEST(store_subscriptions_to_check.recent_days, 0), 366)))
  ORDER BY (held.unacknowledged AND held.status IN ('active', 'grace')) DESC,
           (held.status IN ('active', 'grace', 'retrying')
            AND COALESCE(held.period_ends_at <= now() + interval '2 hours', true)) DESC,
           held.checked_at, held.provider, held.original_id
  LIMIT LEAST(GREATEST(store_subscriptions_to_check.size, 0), 1000);
$$;

REVOKE ALL ON FUNCTION store_subscriptions_to_check(INTEGER, INTEGER) FROM PUBLIC;

-- Where one reader stands, as in 0042, with the stores: a gift that lasts today wins; then a
-- live Paddle plan; then a store subscription that gives access, paid by 'apple' or 'google':
-- active or in the store's grace, until period_ends_at plus two hours (the hourly check, or the
-- plan sheet asking the store again, brings a renewal within that). One whose payment the
-- store retries after its period and grace ended (status retrying) gives none. A reader who
-- had any plan, gift or store subscription (reader_plans.had_store_plan, or a row here) and has
-- none live is 'ended' with why 'plan'. The first paid month stays Paddle's. Same arguments and columns as 0042, so it is replaced in place and its grants stay.
-- It runs as its caller: each role that may execute it reads plan_subscriptions' owner_id,
-- provider, status and period_ends_at (scripts/hosted_roles.py), the reader's own rows only
-- where row-level security applies to the role.
CREATE OR REPLACE FUNCTION reader_plan_state(reader UUID)
RETURNS TABLE (state TEXT, why TEXT, paid_by TEXT, gift_until DATE, paddle_status TEXT,
               period_ends_at TIMESTAMPTZ, plan_ends_at TIMESTAMPTZ, first_paid_at TIMESTAMPTZ,
               first_month_spent_usd NUMERIC)
LANGUAGE sql
STABLE
STRICT
SET search_path = pg_catalog, public, pg_temp
AS $$
  WITH found AS (
    SELECT kept.gift_until, kept.paddle_status, kept.period_ends_at, kept.ends_at,
           kept.first_paid_at,
           COALESCE(kept.gift_until >= (now() AT TIME ZONE 'UTC')::date, false) AS gifted,
           kept.gift_until IS NOT NULL OR kept.paddle_subscription_id IS NOT NULL
             OR kept.had_store_plan AS had_plan,
           COALESCE(kept.paddle_status IN ('active', 'trialing', 'past_due')
                    AND (kept.ends_at IS NULL OR now() < kept.ends_at), false) AS paddle_live
    FROM public.reader_plans AS kept
    WHERE kept.owner_id = reader_plan_state.reader
  ), store AS (
    SELECT (SELECT held.provider FROM public.plan_subscriptions AS held
            WHERE held.owner_id = reader_plan_state.reader
              AND held.status IN ('active', 'grace')
              AND held.period_ends_at + interval '2 hours' > now()
            ORDER BY held.period_ends_at DESC, held.provider LIMIT 1) AS live_by,
           EXISTS (SELECT 1 FROM public.plan_subscriptions AS held
                   WHERE held.owner_id = reader_plan_state.reader) AS had_store
  ), first_month AS (
    SELECT found.first_paid_at
    FROM found
    WHERE found.paddle_live AND NOT found.gifted
      AND now() < found.first_paid_at + interval '30 days'
  ), first_spent AS (
    SELECT first_month.first_paid_at,
           COALESCE((SELECT sum(entry.usd) FROM public.cost_ledger AS entry
                     WHERE entry.owner_id = reader_plan_state.reader
                       AND entry.purpose IS NOT NULL AND NOT entry.background
                       AND entry.recorded_at >= first_month.first_paid_at), 0)
         + COALESCE((SELECT sum(held.reserved_usd) FROM public.cost_reservations AS held
                     WHERE held.owner_id = reader_plan_state.reader
                       AND held.state = 'reserved' AND held.purpose IS NOT NULL
                       AND NOT held.background
                       AND held.created_at <= now() - interval '15 minutes'
                       AND held.created_at >= first_month.first_paid_at), 0) AS usd
    FROM first_month
  )
  SELECT CASE WHEN found.gifted OR found.paddle_live OR store.live_by IS NOT NULL THEN 'paying'
              WHEN found.had_plan OR store.had_store THEN 'ended'
              ELSE 'new' END,
         CASE WHEN found.gifted OR found.paddle_live OR store.live_by IS NOT NULL THEN NULL
              WHEN found.had_plan OR store.had_store THEN 'plan' END,
         CASE WHEN found.gifted THEN 'gift' WHEN found.paddle_live THEN 'paddle'
              ELSE store.live_by END,
         found.gift_until,
         found.paddle_status,
         found.period_ends_at,
         found.ends_at,
         found.first_paid_at,
         first_spent.usd
  FROM (SELECT 1) AS one LEFT JOIN found ON true CROSS JOIN store
       LEFT JOIN first_spent ON true;
$$;

-- Every role that may ask where a reader stands may read what the function now reads of a
-- store subscription: the four columns, and nothing else of the table. Granted here, in the
-- transaction that changes the function, to whoever holds EXECUTE on it (the web's role, the
-- worker's, the operator's: no role is named in a migration), so no caller is ever refused
-- between this migration and the grants scripts/hosted_roles.py applies after it, which state
-- the same privileges by name (and the tenant role's SELECT on the whole of its own rows).
-- (The block's opening is on one line: the migration loader refuses a file in which a line
-- starts a transaction, and reads the block's first word as that.)
DO $grant$ DECLARE caller TEXT; BEGIN
  FOR caller IN
    SELECT role.rolname
    FROM pg_catalog.pg_proc AS routine
    CROSS JOIN LATERAL pg_catalog.aclexplode(routine.proacl) AS held
    JOIN pg_catalog.pg_roles AS role ON role.oid = held.grantee
    WHERE routine.oid = 'public.reader_plan_state(uuid)'::regprocedure
      AND held.privilege_type = 'EXECUTE'
      AND held.grantee <> routine.proowner
  LOOP
    EXECUTE format(
      'GRANT SELECT (owner_id, provider, status, period_ends_at)'
      ' ON public.plan_subscriptions TO %I', caller);
  END LOOP;
END $grant$;
