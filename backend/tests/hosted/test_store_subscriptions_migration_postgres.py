"""Migration 0054 (ADR 0058, the plan bought in the apps) on real PostgreSQL: what it does to a
database that already has readers, and its rollback.

The break it catches: a reader who stood somewhere before the migration standing elsewhere
after it; a row readable or writable across accounts; a status, a store or an id outside the
allowed ones; a function PUBLIC may run; a role that asks where a reader stands refused
between the migration and the grants a deployment applies after it; or a rollback that leaves
anything behind, changes where a reader stands, or cannot be followed by the migration again.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import conninfo, sql

from app.hosted.migrations import discover_migrations
from tests.hosted.test_deploy import load_roles
from tests.hosted import test_native_sessions_migration_postgres as m0045
from tests.hosted.test_native_sessions_migration_postgres import _apply_before

pytestmark = pytest.mark.postgres

admin_dsn = m0045.admin_dsn
database = m0045.database

STORES = 54
ROLLBACK = Path(__file__).parents[2] / "scripts" / "rollback_0054_store_subscriptions.sql"
STATE = ("SELECT reader.id, state.* FROM users AS reader,"
         " LATERAL reader_plan_state(reader.id) AS state ORDER BY reader.id")
FUNCTIONS = ("store_purchase_holders(text,text,uuid)",
             "store_subscriptions_to_check(integer,integer)")


def _readers(conn) -> dict[str, uuid.UUID]:
    """One reader of each standing before the stores: new, gifted, a gift that passed, a live
    Paddle plan, one being retried, one that stopped."""
    found = {}
    for label in ("new", "gift", "gift_over", "paddle", "past_due", "stopped"):
        found[label] = owner = uuid.uuid4()
        conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Made-up')", (owner,))
    conn.execute("SELECT set_gift(%s, '9999-12-31'::date)", (found["gift"],))
    conn.execute("SELECT set_gift(%s, '2020-01-31'::date)", (found["gift_over"],))
    for label, status in (("paddle", "active"), ("past_due", "past_due"),
                          ("stopped", "canceled")):
        conn.execute(
            "INSERT INTO reader_plans (owner_id, paddle_subscription_id, paddle_status,"
            " paddle_occurred_at, first_paid_at, period_ends_at) VALUES (%s, %s, %s, now(),"
            " now() - interval '3 days', now() + interval '27 days')",
            (found[label], "sub_" + (label.replace("_", "") + "0" * 26)[:26], status))
    return found


def _shape(conn) -> dict:
    return {
        "tables": conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1").fetchall(),
        "plan_columns": conn.execute(
            "SELECT column_name, data_type, is_nullable FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = 'reader_plans' ORDER BY 1"
        ).fetchall(),
        "plan_constraints": conn.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'reader_plans'::regclass ORDER BY 1").fetchall(),
        "functions": conn.execute(
            "SELECT proname, pg_get_function_identity_arguments(oid) FROM pg_proc"
            " WHERE pronamespace = 'public'::regnamespace AND (proname LIKE 'store%'"
            " OR proname = 'reader_plan_state') ORDER BY 1, 2").fetchall(),
        "plan_state": conn.execute(
            "SELECT pg_get_functiondef('reader_plan_state(uuid)'::regprocedure)").fetchone(),
        "history": conn.execute(
            "SELECT version, name FROM app_schema_migrations ORDER BY 1").fetchall(),
    }


def test_0054_adds_the_stores_and_moves_no_reader(database, monkeypatch) -> None:
    _apply_before(database, STORES, monkeypatch)
    with psycopg.connect(database) as conn:
        readers = _readers(conn)
        before = conn.execute(STATE).fetchall()
        plans = conn.execute("SELECT to_jsonb(plan) FROM reader_plans AS plan ORDER BY owner_id"
                             ).fetchall()
    assert discover_migrations()[STORES - 1].name == "store_subscriptions"
    _apply_before(database, STORES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        # Every reader stands where they stood, column for column; no row of a plan changed,
        # and none has a binding token until an app asks for one.
        assert conn.execute(STATE).fetchall() == before
        assert conn.execute("SELECT to_jsonb(plan) - 'store_account_token' - 'had_store_plan'"
                            " FROM reader_plans AS plan ORDER BY owner_id").fetchall() == plans
        assert conn.execute("SELECT count(*) FROM reader_plans WHERE had_store_plan"
                            ).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM reader_plans WHERE store_account_token"
                            " IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM plan_subscriptions").fetchone()[0] == 0
        # Row-level security, forced; nothing for PUBLIC on the table or the two look-ups.
        assert conn.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
                            " WHERE oid = 'plan_subscriptions'::regclass").fetchone() == (
            True, True)
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert not conn.execute("SELECT has_table_privilege('public',"
                                    " 'public.plan_subscriptions', %s)", (privilege,)
                                    ).fetchone()[0]
        for function in FUNCTIONS:
            assert conn.execute(
                "SELECT prosecdef, has_function_privilege('public', oid, 'EXECUTE')"
                " FROM pg_proc WHERE oid = %s::regprocedure", (function,)).fetchone() == (
                True, False)
        assert conn.execute("SELECT prosecdef FROM pg_proc WHERE oid ="
                            " 'reader_plan_state(uuid)'::regprocedure").fetchone() == (False,)
        owner = readers["new"]
        row = ("INSERT INTO plan_subscriptions (owner_id, provider, environment, original_id,"
               " product, reference, status, period_ends_at) VALUES (%s, %s, %s, %s, %s, %s,"
               " %s, now() + interval '30 days')")
        good = (owner, "apple", "production", "2000000000001234", "monthly",
                "2000000000001234", "active")
        for position, bad in ((1, "amazon"), (2, "staging"), (3, "not-digits"),
                              (3, "a" * 64), (4, "weekly"), (5, ""), (5, "9" * 2049),
                              (6, "paused")):
            values = list(good)
            values[position] = bad
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(row, values)
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(row, (owner, "google", "production", "2000000000001234", "monthly",
                               "an-invented-token", "active"))      # Google's id is a digest
        conn.execute(row, good)
        conn.execute(row, (owner, "google", "sandbox", "c" * 64, "yearly", "an-invented-token",
                           "grace"))
        # One subscription is one account's: the same store and id cannot be stored twice.
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute(row, (readers["gift"], *good[1:]))
        # A binding token is one account's too.
        token = uuid.uuid4()
        conn.execute("UPDATE reader_plans SET store_account_token = %s WHERE owner_id = %s",
                     (token, readers["paddle"]))
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute("UPDATE reader_plans SET store_account_token = %s WHERE owner_id = %s",
                         (token, readers["stopped"]))
        # The store's rows count for where the reader stands, and go with the account.
        assert conn.execute("SELECT state, why, paid_by FROM reader_plan_state(%s)",
                            (owner,)).fetchone() == ("paying", None, "apple")
        conn.execute("DELETE FROM users WHERE id = %s", (owner,))
        assert conn.execute("SELECT count(*) FROM plan_subscriptions").fetchone()[0] == 0


def test_where_a_reader_stands_with_a_store_plan_beside_a_gift_or_a_paddle_plan(
        database, monkeypatch) -> None:
    """The label's order: a gift, then a live Paddle plan, then the store whose plan lasts
    longest (Apple before Google when they end together); the first paid month stays
    Paddle's; and a reader who only ever had a store plan and lost it is ended for the plan."""
    _apply_before(database, STORES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        readers = _readers(conn)

        def stand(label: str) -> tuple:
            return conn.execute("SELECT state, why, paid_by, first_paid_at IS NOT NULL,"
                                " first_month_spent_usd IS NOT NULL FROM reader_plan_state(%s)",
                                (readers[label],)).fetchone()

        def store(label: str, provider: str, status: str, ends: str) -> None:
            conn.execute(
                "INSERT INTO plan_subscriptions (owner_id, provider, environment, original_id,"
                " product, reference, status, period_ends_at) VALUES (%s, %s, 'production',"
                " %s, 'monthly', 'r', %s, now() + %s::interval)"
                " ON CONFLICT (provider, original_id) DO UPDATE SET status = EXCLUDED.status,"
                " period_ends_at = EXCLUDED.period_ends_at",
                (readers[label], provider,
                 str(uuid.uuid5(uuid.NAMESPACE_OID, label).int)[:16] if provider == "apple"
                 else uuid.uuid5(uuid.NAMESPACE_OID, label).hex * 2, status, ends))

        assert stand("new") == ("new", None, None, False, False)
        store("new", "google", "active", "20 days")
        assert stand("new") == ("paying", None, "google", False, False)
        store("new", "apple", "active", "20 days")
        assert stand("new")[2] == "apple"
        store("new", "google", "active", "25 days")
        assert stand("new")[2] == "google"
        store("new", "google", "ended", "25 days")
        store("new", "apple", "revoked", "20 days")
        assert stand("new") == ("ended", "plan", None, False, False)
        # Beside a gift and beside Paddle: theirs is the label, and Paddle's first month is
        # measured as before.
        for label, expected in (("gift", "gift"), ("paddle", "paddle"), ("past_due", "paddle")):
            before = stand(label)
            store(label, "apple", "active", "30 days")
            assert stand(label) == before and before[2] == expected
        assert stand("paddle")[3:] == (True, True)
        # A gift that passed, or a Paddle plan that stopped: the store plan is what pays, and
        # no first paid month comes with it.
        for label in ("gift_over", "stopped"):
            assert stand(label)[:3] == ("ended", "plan", None)
            store(label, "google", "grace", "3 days")
            assert stand(label)[:3] == ("paying", None, "google")
            assert stand(label)[4] is False
        # A payment the store retries after the period and its grace (Apple's billing retry,
        # Google's account hold) gives nothing, however the dates stand.
        for ends in ("-1 days", "9 days"):
            store("stopped", "google", "retrying", ends)
            assert stand("stopped")[:3] == ("ended", "plan", None)
        # The look-up the regular check pages through: live ones, and lately ended ones.
        conn.execute("UPDATE plan_subscriptions SET status = 'ended',"
                     " period_ends_at = now() - interval '40 days' WHERE owner_id = %s",
                     (readers["gift"],))
        listed = {row[0] for row in conn.execute(
            "SELECT reader FROM store_subscriptions_to_check(100, 35)")}
        assert listed == {readers[label] for label in ("new", "paddle", "past_due",
                                                       "gift_over", "stopped")}
        assert conn.execute("SELECT count(*) FROM store_subscriptions_to_check(2, 35)"
                            ).fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM store_subscriptions_to_check(-5, 35)"
                            ).fetchone()[0] == 0


def test_the_rollback_script_restores_the_schema_before_0054(database, monkeypatch) -> None:
    _apply_before(database, STORES, monkeypatch)
    with psycopg.connect(database) as conn:
        readers = _readers(conn)
        before = _shape(conn)
        standing = conn.execute(STATE).fetchall()
        plans = conn.execute("SELECT to_jsonb(plan) FROM reader_plans AS plan ORDER BY owner_id"
                             ).fetchall()
    _apply_before(database, STORES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert _shape(conn) != before
        conn.execute("UPDATE reader_plans SET store_account_token = gen_random_uuid()")
        conn.execute(
            "INSERT INTO plan_subscriptions (owner_id, provider, environment, original_id,"
            " product, reference, status, period_ends_at) VALUES (%s, 'apple', 'production',"
            " '2000000000001234', 'yearly', '2000000000001234', 'active',"
            " now() + interval '300 days')", (readers["new"],))
        assert conn.execute("SELECT state FROM reader_plan_state(%s)",
                            (readers["new"],)).fetchone() == ("paying",)
    with psycopg.connect(database) as conn:
        conn.execute(ROLLBACK.read_text(encoding="utf-8"))
    with psycopg.connect(database) as conn:
        assert _shape(conn) == before
        # Everyone stands where they stood before the stores; the store payer is new again
        # (the script's own words say what to do for them first).
        assert conn.execute(STATE).fetchall() == standing
        assert conn.execute("SELECT to_jsonb(plan) FROM reader_plans AS plan ORDER BY owner_id"
                            ).fetchall() == plans
    _apply_before(database, STORES + 1, monkeypatch)
    with psycopg.connect(database) as conn:
        assert conn.execute("SELECT max(version) FROM app_schema_migrations").fetchone()[0] == \
            STORES
        assert conn.execute("SELECT count(*) FROM plan_subscriptions").fetchone()[0] == 0


def test_0054_alone_leaves_every_role_that_asks_where_a_reader_stands_answered(
        database, admin_dsn, monkeypatch) -> None:
    """The break it catches: a deployment applies the migrations, then a backfill, and only
    then the grants (``scripts/hosted_roles.py``); ``reader_plan_state`` runs as its caller and
    reads ``plan_subscriptions`` from the migration on. Stopped in between (the backfill
    fails), the running web and worker were refused on every gated request. The migration
    alone must leave each role that could ask before able to ask, and able to read nothing
    more of the new table than the function reads."""
    roles = load_roles()
    _apply_before(database, STORES, monkeypatch)
    prefix = f"before{uuid.uuid4().hex[:10]}"
    made: list[sql.Identifier] = []
    stand = "SELECT state, paid_by FROM public.reader_plan_state(%s)"

    def asks(role, reader: uuid.UUID, statement: str = stand, *values):
        dsn = conninfo.make_conninfo(database, user=roles.role_name(prefix, role))
        with psycopg.connect(dsn) as conn:
            conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(reader),))
            return conn.execute(statement, values or (reader,)).fetchall()

    try:
        for role in roles.RUNTIME_ROLES:
            # Each role as a deployment before 0054 left it: every grant of today's that the
            # older schema can take (the rest name what 0054 makes).
            name = sql.Identifier(roles.role_name(prefix, role))
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOINHERIT {}").format(
                    name, sql.SQL("BYPASSRLS" if role.bypass_rls else "NOBYPASSRLS")))
            made.append(name)
            with psycopg.connect(database, autocommit=True) as conn:
                for statement in roles.grant_statements(prefix, role):
                    try:
                        # Reproduce the billing object names in use before migration 0057.
                        conn.execute(statement.as_string(conn).replace("polar_", "paddle_"))
                    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedFunction,
                            psycopg.errors.UndefinedColumn):
                        # 0054's objects, and those of later migrations (0055's history tables,
                        # 0060's passage index, 0063's private atlas, 0065's series,
                        # 0066's free taste).
                        assert "plan_subscriptions" in statement.as_string(None) \
                            or "store_" in statement.as_string(None) \
                            or "history_" in statement.as_string(None) \
                            or "atlas_entries" in statement.as_string(None) \
                            or "series" in statement.as_string(None) \
                            or "reader_tastes" in statement.as_string(None) \
                            or "passage" in statement.as_string(None)
        callers = [role for role in roles.RUNTIME_ROLES
                   if "reader_plan_state(uuid)" in role.functions]
        others = [role for role in roles.RUNTIME_ROLES if role not in callers]
        assert {role.key for role in callers} == {"tenant", "worker", "operator"}
        with psycopg.connect(database) as conn:
            readers = _readers(conn)
        before = {role.key: [asks(role, reader) for reader in readers.values()]
                  for role in callers}
        assert before["tenant"] == before["worker"] == before["operator"]

        _apply_before(database, STORES + 1, monkeypatch)        # the migration, and no grants

        for role in callers:
            assert [asks(role, reader) for reader in readers.values()] == before[role.key]
            # The four columns the function reads, and nothing else of the table.
            asks(role, readers["new"], "SELECT owner_id, provider, status, period_ends_at"
                 " FROM public.plan_subscriptions WHERE owner_id = %s")
            for statement in (
                    "SELECT reference FROM public.plan_subscriptions WHERE owner_id = %s",
                    "SELECT original_id FROM public.plan_subscriptions WHERE owner_id = %s",
                    "DELETE FROM public.plan_subscriptions WHERE owner_id = %s",
                    "SELECT * FROM public.store_purchase_holders('apple', '1', %s)"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    asks(role, readers["new"], statement)
        with psycopg.connect(database) as conn:
            for role in others:
                assert not conn.execute(
                    "SELECT has_any_column_privilege(%s, 'public.plan_subscriptions', 'SELECT')",
                    (roles.role_name(prefix, role),)).fetchone()[0], role.key
            # A store plan recorded now counts for each caller at once.
            conn.execute(
                "INSERT INTO plan_subscriptions (owner_id, provider, environment, original_id,"
                " product, reference, status, period_ends_at) VALUES (%s, 'apple',"
                " 'production', '2000000000001234', 'monthly', '2000000000001234', 'active',"
                " now() + interval '30 days')", (readers["new"],))
        for role in callers:
            assert asks(role, readers["new"]) == [("paying", "apple")]
        # The deployment's own grants, applied afterwards, are taken and say the same (but for
        # those naming what a later migration makes: 0055's history tables and function, 0060's
        # passage index and 0063's private atlas, 0065's series, 0066's free
        # taste).
        with psycopg.connect(database, autocommit=True) as conn:
            for role in callers:
                for statement in roles.grant_statements(prefix, role):
                    try:
                        # Reproduce the billing object names in use before migration 0057.
                        conn.execute(statement.as_string(conn).replace("polar_", "paddle_"))
                    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedFunction):
                        assert "history_" in statement.as_string(None) \
                            or "atlas_entries" in statement.as_string(None) \
                            or "series" in statement.as_string(None) \
                            or "reader_tastes" in statement.as_string(None) \
                            or "passage" in statement.as_string(None)
        for role in callers:
            assert asks(role, readers["new"]) == [("paying", "apple")]
    finally:
        for name in made:
            with psycopg.connect(database, autocommit=True) as conn:
                conn.execute(sql.SQL("DROP OWNED BY {}").format(name))
            with psycopg.connect(admin_dsn, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP ROLE {}").format(name))
