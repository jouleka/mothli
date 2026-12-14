-- Refuse a cutover on installations with legacy subscriptions.
-- Gifts, limits and app-store purchases stay intact.
SET LOCAL lock_timeout = '5s';
LOCK TABLE reader_plans IN ACCESS EXCLUSIVE MODE;
DO $guard$ BEGIN
  IF EXISTS (SELECT FROM reader_plans WHERE paddle_subscription_id IS NOT NULL) THEN
    RAISE EXCEPTION 'Legacy web subscriptions require a separate migration';
  END IF;
END $guard$;

ALTER TABLE reader_plans
  DROP CONSTRAINT reader_plans_paddle_subscription_id_check,
  DROP CONSTRAINT reader_plans_paddle_customer_id_check,
  DROP CONSTRAINT reader_plans_paddle_price_id_check;
ALTER TABLE reader_plans RENAME COLUMN paddle_customer_id TO polar_customer_id;
ALTER TABLE reader_plans RENAME COLUMN paddle_subscription_id TO polar_subscription_id;
ALTER TABLE reader_plans RENAME COLUMN paddle_status TO polar_status;
ALTER TABLE reader_plans RENAME COLUMN paddle_occurred_at TO polar_occurred_at;
ALTER TABLE reader_plans RENAME COLUMN paddle_price_id TO polar_price_id;
ALTER TABLE reader_plans ADD CHECK (polar_customer_id::uuid::text = polar_customer_id);
ALTER TABLE reader_plans ADD CHECK (polar_subscription_id::uuid::text = polar_subscription_id);
ALTER TABLE reader_plans ADD CHECK (polar_price_id::uuid::text = polar_price_id);
ALTER TABLE reader_plans RENAME CONSTRAINT reader_plans_paddle_subscription_id_key TO reader_plans_polar_subscription_id_key;
ALTER TABLE reader_plans RENAME CONSTRAINT reader_plans_paddle_whole TO reader_plans_polar_whole;
ALTER TABLE reader_plans RENAME CONSTRAINT reader_plans_paddle_status_check TO reader_plans_polar_status_check;
ALTER TABLE paddle_events RENAME TO polar_events;
ALTER TABLE paddle_checkouts RENAME TO polar_checkouts;
-- Keep the session UUID to resume an unfinished checkout, never the URL or client secret.
ALTER TABLE polar_checkouts ADD COLUMN checkout_id UUID, ADD COLUMN checked_at TIMESTAMPTZ;
ALTER TABLE polar_events RENAME CONSTRAINT paddle_events_pkey TO polar_events_pkey;
ALTER TABLE polar_checkouts RENAME CONSTRAINT paddle_checkouts_pkey TO polar_checkouts_pkey;
ALTER POLICY paddle_events_owner_isolation ON polar_events RENAME TO polar_events_owner_isolation;
ALTER POLICY paddle_checkouts_owner_isolation ON polar_checkouts RENAME TO polar_checkouts_owner_isolation;
ALTER TABLE polar_events DROP CONSTRAINT paddle_events_event_id_check,
  DROP CONSTRAINT paddle_events_event_type_check,
  ADD CHECK (event_id ~ '^[a-zA-Z0-9_-]{1,128}$'),
  ADD CHECK (event_type ~ '^(subscription|order)\.[a-z_]{1,32}$') NOT VALID;

ALTER FUNCTION paddle_reader(text,uuid) RENAME TO polar_reader;
ALTER FUNCTION paddle_plans_to_check(integer) RENAME TO polar_plans_to_check;
CREATE OR REPLACE FUNCTION polar_reader(subscription TEXT, named UUID)
RETURNS UUID
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  SELECT person.id
  FROM public.users AS person
  WHERE person.status <> 'deleted'
    AND person.id = COALESCE(
      (SELECT plan.owner_id FROM public.reader_plans AS plan
       WHERE plan.polar_subscription_id = polar_reader.subscription),
      polar_reader.named);
$$;

CREATE OR REPLACE FUNCTION polar_plans_to_check(size INTEGER)
RETURNS TABLE (reader UUID, subscription TEXT)
LANGUAGE sql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
  SELECT plan.owner_id, plan.polar_subscription_id
  FROM public.reader_plans AS plan
  JOIN public.users AS person ON person.id = plan.owner_id
  WHERE plan.polar_subscription_id IS NOT NULL
    AND person.status <> 'deleted'
    AND (plan.polar_status IN ('active', 'trialing', 'past_due')
         OR plan.polar_occurred_at > now() - interval '30 days')
  ORDER BY (plan.cancel_owed_since IS NOT NULL
            AND plan.polar_status IN ('active', 'trialing', 'past_due')
            AND plan.ends_at IS NULL) DESC,
           random()
  LIMIT LEAST(GREATEST(polar_plans_to_check.size, 0), 1000);
$$;

REVOKE ALL ON FUNCTION polar_plans_to_check(INTEGER) FROM PUBLIC;

-- Copy the EXECUTE grants when replacing a function with a renamed output column.
ALTER FUNCTION reader_plan_state(uuid) RENAME TO old_reader_plan_state;
CREATE FUNCTION reader_plan_state(reader UUID)
RETURNS TABLE (state TEXT, why TEXT, paid_by TEXT, gift_until DATE, polar_status TEXT,
               period_ends_at TIMESTAMPTZ, plan_ends_at TIMESTAMPTZ, first_paid_at TIMESTAMPTZ,
               first_month_spent_usd NUMERIC)
LANGUAGE sql
STABLE
STRICT
SET search_path = pg_catalog, public, pg_temp
AS $$
  WITH found AS (
    SELECT kept.gift_until, kept.polar_status, kept.period_ends_at, kept.ends_at,
           kept.first_paid_at,
           COALESCE(kept.gift_until >= (now() AT TIME ZONE 'UTC')::date, false) AS gifted,
           kept.gift_until IS NOT NULL OR kept.polar_subscription_id IS NOT NULL
             OR kept.had_store_plan AS had_plan,
           COALESCE(kept.polar_status IN ('active', 'trialing', 'past_due')
                    AND (kept.ends_at IS NULL OR now() < kept.ends_at), false) AS polar_live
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
    WHERE found.polar_live AND NOT found.gifted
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
  SELECT CASE WHEN found.gifted OR found.polar_live OR store.live_by IS NOT NULL THEN 'paying'
              WHEN found.had_plan OR store.had_store THEN 'ended'
              ELSE 'new' END,
         CASE WHEN found.gifted OR found.polar_live OR store.live_by IS NOT NULL THEN NULL
              WHEN found.had_plan OR store.had_store THEN 'plan' END,
         CASE WHEN found.gifted THEN 'gift' WHEN found.polar_live THEN 'polar'
              ELSE store.live_by END,
         found.gift_until,
         found.polar_status,
         found.period_ends_at,
         found.ends_at,
         found.first_paid_at,
         first_spent.usd
  FROM (SELECT 1) AS one LEFT JOIN found ON true CROSS JOIN store
       LEFT JOIN first_spent ON true;
$$;
REVOKE ALL ON FUNCTION reader_plan_state(uuid) FROM PUBLIC;
DO $grant$ DECLARE caller TEXT; BEGIN
  FOR caller IN
    SELECT role.rolname FROM pg_catalog.pg_proc AS routine
    CROSS JOIN LATERAL pg_catalog.aclexplode(routine.proacl) AS held
    JOIN pg_catalog.pg_roles AS role ON role.oid = held.grantee
    WHERE routine.oid = 'public.old_reader_plan_state(uuid)'::regprocedure
      AND held.privilege_type = 'EXECUTE' AND held.grantee <> routine.proowner
  LOOP
    EXECUTE format('GRANT EXECUTE ON FUNCTION public.reader_plan_state(uuid) TO %I', caller);
  END LOOP;
END $grant$;
DROP FUNCTION old_reader_plan_state(uuid);
