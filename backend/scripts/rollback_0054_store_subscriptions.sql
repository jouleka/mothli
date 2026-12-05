-- Undo migration 0054_store_subscriptions.sql (ADR 0058), for going back to code from before it.
--
-- Run as the migration owner (or the database superuser), with the web and worker containers
-- stopped, in one transaction:
--
--   docker compose -f deploy/compose.yaml exec -T db psql -U postgres -d mothli -v ON_ERROR_STOP=1 \
--     --single-transaction -f - < backend/scripts/rollback_0054_store_subscriptions.sql
--
-- then deploy the older code, and run deploy/setup.sh check (the store settings must be
-- commented out: older code does not know them and ignores them). Going back further runs the
-- 0053 script after this one (newest first).
--
-- What is lost: every store subscription Mothli recorded, and every account's binding token.
-- Readers who paid in an app stop being paying readers at once (reader_plan_state is put back as
-- 0042 made it), although the store keeps charging them: before running this, list them with the
-- runbook's "Looking up a store subscription" query and give each a gift until their paid period
-- ends (python -m app.hosted.plans gift ACCOUNT --until DATE), or refund them in the store. If
-- the migration is applied again later, the apps claim each purchase again on their next launch
-- (they hold their own purchase records) with a new binding token, and a purchase whose token
-- named the old one is claimable by the signed-in account as one with no token is.
SET LOCAL lock_timeout = '5s';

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
           kept.gift_until IS NOT NULL OR kept.paddle_subscription_id IS NOT NULL AS had_plan,
           COALESCE(kept.paddle_status IN ('active', 'trialing', 'past_due')
                    AND (kept.ends_at IS NULL OR now() < kept.ends_at), false) AS paddle_live
    FROM public.reader_plans AS kept
    WHERE kept.owner_id = reader_plan_state.reader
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
  SELECT CASE WHEN found.gifted OR found.paddle_live THEN 'paying'
              WHEN found.had_plan THEN 'ended'
              ELSE 'new' END,
         CASE WHEN found.gifted OR found.paddle_live THEN NULL
              WHEN found.had_plan THEN 'plan' END,
         CASE WHEN found.gifted THEN 'gift' WHEN found.paddle_live THEN 'paddle' END,
         found.gift_until,
         found.paddle_status,
         found.period_ends_at,
         found.ends_at,
         found.first_paid_at,
         first_spent.usd
  FROM (SELECT 1) AS one LEFT JOIN found ON true LEFT JOIN first_spent ON true;
$$;

DROP FUNCTION store_subscriptions_to_check(INTEGER, INTEGER);
DROP FUNCTION store_purchase_holders(TEXT, TEXT, UUID);
ALTER TABLE reader_plans DROP COLUMN store_account_token;
ALTER TABLE reader_plans DROP COLUMN had_store_plan;
DROP TABLE plan_subscriptions;

DELETE FROM app_schema_migrations WHERE version = 54 AND name = 'store_subscriptions';
