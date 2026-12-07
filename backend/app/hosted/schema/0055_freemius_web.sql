-- Freemius licenses pay for the same account on all devices. Keep historical Paddle
-- fields independent. The pending address is a keyed digest, never a buyer's raw email.
SET LOCAL lock_timeout = '5s';
ALTER TABLE reader_plans
  ADD COLUMN fs_checkout_address BYTEA,
  ADD COLUMN fs_checkout_since TIMESTAMPTZ,
  ADD COLUMN fs_cancel_owed BOOLEAN NOT NULL DEFAULT false;
CREATE TABLE freemius_licenses (
  owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  license_id TEXT PRIMARY KEY CHECK (license_id ~ '^[1-9][0-9]{0,18}$'),
  expires_at TIMESTAMPTZ,
  next_payment_at TIMESTAMPTZ,
  cycle TEXT NOT NULL CHECK (cycle IN ('monthly','yearly')),
  checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  renews BOOLEAN NOT NULL
);
CREATE INDEX ix_freemius_licenses_owner ON freemius_licenses(owner_id);
ALTER TABLE freemius_licenses ENABLE ROW LEVEL SECURITY;
ALTER TABLE freemius_licenses FORCE ROW LEVEL SECURITY;
CREATE POLICY freemius_licenses_owner ON freemius_licenses USING (owner_id = app_current_owner_id())
  WITH CHECK (owner_id = app_current_owner_id());
CREATE UNIQUE INDEX ux_fs_checkout_address ON reader_plans(fs_checkout_address)
  WHERE fs_checkout_address IS NOT NULL;

-- Resolve a signed notification to an existing license or the account that opened checkout.
-- An established license binding always wins. An earlier purchase cannot claim a new intent.
CREATE FUNCTION freemius_holder(license TEXT, address BYTEA, bought TIMESTAMPTZ)
RETURNS UUID LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT coalesce(
    (SELECT f.owner_id FROM public.freemius_licenses f JOIN public.users u ON u.id=f.owner_id
     WHERE f.license_id=license AND u.status <> 'deleted'),
    (SELECT p.owner_id FROM public.reader_plans p JOIN public.users u ON u.id=p.owner_id
     WHERE p.fs_checkout_address=address AND u.status <> 'deleted'
       AND bought BETWEEN date_trunc('second',p.fs_checkout_since)
                      AND p.fs_checkout_since + interval '24 hours'));
$$;
REVOKE ALL ON FUNCTION freemius_holder(TEXT, BYTEA, TIMESTAMPTZ) FROM PUBLIC;

-- Use the signed-in session's verified address for a new checkout.
CREATE FUNCTION freemius_checkout_email(reader UUID, identity UUID)
RETURNS TEXT LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT e.email_normalized FROM public.external_identities e
  JOIN public.users u ON u.id = e.owner_id
  WHERE e.owner_id = reader AND reader = public.app_current_owner_id()
    AND e.id = identity AND e.email_verified AND u.status = 'active';
$$;
REVOKE ALL ON FUNCTION freemius_checkout_email(UUID, UUID) FROM PUBLIC;

CREATE FUNCTION freemius_due(batch INTEGER) RETURNS SETOF TEXT
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT f.license_id FROM public.freemius_licenses f JOIN public.reader_plans p USING(owner_id)
  WHERE f.renews OR f.expires_at > now() - interval '30 days'
  ORDER BY (f.renews AND p.fs_cancel_owed) DESC, f.checked_at, f.license_id
  LIMIT LEAST(GREATEST(batch, 0), 1000);
$$;
REVOKE ALL ON FUNCTION freemius_due(INTEGER) FROM PUBLIC;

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
           kept.first_paid_at, EXISTS (SELECT 1 FROM public.freemius_licenses f
             WHERE f.owner_id=kept.owner_id AND f.expires_at > now()) AS fs_live,
           COALESCE(kept.gift_until >= (now() AT TIME ZONE 'UTC')::date, false) AS gifted,
           kept.gift_until IS NOT NULL OR kept.paddle_subscription_id IS NOT NULL
             OR kept.had_store_plan OR EXISTS (SELECT 1 FROM public.freemius_licenses f
               WHERE f.owner_id=kept.owner_id) AS had_plan,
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
    WHERE (found.paddle_live OR found.fs_live) AND NOT found.gifted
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
  SELECT CASE WHEN found.gifted OR found.paddle_live OR found.fs_live OR store.live_by IS NOT NULL THEN 'paying'
              WHEN found.had_plan OR store.had_store THEN 'ended'
              ELSE 'new' END,
         CASE WHEN found.gifted OR found.paddle_live OR found.fs_live OR store.live_by IS NOT NULL THEN NULL
              WHEN found.had_plan OR store.had_store THEN 'plan' END,
         CASE WHEN found.gifted THEN 'gift' WHEN found.paddle_live THEN 'paddle'
              WHEN found.fs_live THEN 'freemius' ELSE store.live_by END,
         found.gift_until,
         found.paddle_status,
         found.period_ends_at,
         found.ends_at,
         found.first_paid_at,
         first_spent.usd
  FROM (SELECT 1) AS one LEFT JOIN found ON true CROSS JOIN store
       LEFT JOIN first_spent ON true;
$$;

-- Keep callers of reader_plan_state working between the migration and role provisioning.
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
      'GRANT SELECT (owner_id, expires_at)'
      ' ON public.freemius_licenses TO %I', caller);
  END LOOP;
END $grant$;
