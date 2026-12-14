"""The hosted database roles and their grants, as one script (ADR 0041 part 9).

The tenant and worker roles' privileges are read from ``app/hosted/tenant/grants.py``, the lists
the app's own startup checks read, so they cannot drift. The auth list is the one its repository
checks at startup (``app/hosted/auth/repository.py``); the ``verify`` step runs those very checks,
so a difference stops the deployment.

Run as the database superuser, by the deployment's one-shot ``migrate`` service:

    python scripts/hosted_roles.py deploy     # prepare, migrate, grant, mark, verify
    python scripts/hosted_roles.py prepare    # roles, extensions, schema rights (before a restore)
    python scripts/hosted_roles.py sql        # print the grant statements, for review

Passwords come from the environment (see deploy/.env.example) and are never printed. Every
runtime role ends with exactly the privileges listed here: anything else it holds on a table is
revoked first, in the same transaction.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import conninfo, sql

# Run as a file (python scripts/hosted_roles.py), the app package is one folder up.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.hosted.identities import (  # noqa: E402
    IDENTITY_OPS_COLUMN_UPDATES,
    IDENTITY_OPS_TABLE_PRIVILEGES,
)
from app.hosted.tenant.grants import (  # noqa: E402
    STORE_STATE_COLUMNS,
    BILLING_FUNCTION_PRIVILEGES,
    BILLING_TABLE_PRIVILEGES,
    PURGE_COLUMN_UPDATES,
    PURGE_OTHER_TABLE_PRIVILEGES,
    TENANT_FUNCTION_PRIVILEGES,
    TENANT_TABLE_PRIVILEGES,
    WORKER_COLUMN_PRIVILEGES,
    WORKER_FUNCTION_PRIVILEGES,
    WORKER_TABLE_PRIVILEGES,
    purge_table_privileges,
)

# ADR 0020: the sign-in role (app/hosted/auth/repository.py check_runtime_role). ADR 0047
# (migration 0045): native sign-in's nonces and pending identities. The web process requires those
# only once native sign-in is configured; ``verify`` below requires them always. ADR 0051:
# removing a way of signing in, and the notices of each change.
AUTH_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "users": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    # ADR 0051: removing a way of signing in, and the notices of each change.
    "external_identities": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "identity_notices": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "sessions": frozenset({"SELECT", "INSERT", "UPDATE"}),
    "oidc_login_attempts": frozenset({"SELECT", "INSERT", "DELETE"}),
    "audit_events": frozenset({"INSERT"}),
    "native_attempt_nonces": frozenset({"SELECT", "INSERT", "DELETE"}),
    "pending_identities": frozenset({"SELECT", "INSERT", "DELETE"}),
    # ADR 0054: the per-address cap on automatic links (keyed digests and times only).
    "address_link_events": frozenset({"SELECT", "INSERT", "DELETE"}),
    # ADR 0055: the operator's emailed challenge before deleting or restoring an account.
    "account_challenges": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    # ADR 0056: whether the hourly sweep has run, checked at startup for AUTO_LINK=on.
    "identity_sweep": frozenset({"SELECT"}),
}

# ADR 0029: reads and expires the audit log (python -m app.hosted.audit). Never in web or worker.
AUDIT_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "audit_events": frozenset({"SELECT", "DELETE"}),
}

# ADR 0027: shows and sets a reader's limits (python -m app.hosted.limits). Never in web or worker.
OPERATOR_TABLE_PRIVILEGES: dict[str, frozenset[str]] = {
    "owner_limits": frozenset({"SELECT", "UPDATE"}),
    "books": frozenset({"SELECT"}),
    "source_objects": frozenset({"SELECT"}),
    "jobs": frozenset({"SELECT"}),
    "cost_ledger": frozenset({"SELECT"}),
    "cost_reservations": frozenset({"SELECT"}),
    # ADR 0045 step 2: shows where a reader stands (python -m app.hosted.plans show). Read only:
    # a gift is written through set_gift below.
    "reader_plans": frozenset({"SELECT"}),
}
# ADR 0045 step 2 (migration 0038): gives and ends a gift, the one write on reader_plans this role
# makes, and reads where a reader stands. No other role may execute set_gift.
OPERATOR_FUNCTION_PRIVILEGES: dict[str, frozenset[str]] = {
    "set_gift(uuid,date)": frozenset({"EXECUTE"}),
    "reader_plan_state(uuid)": frozenset({"EXECUTE"}),
}
# ADR 0058 (migration 0054): what reader_plan_state reads of a store subscription, so ``plans
# show`` and the measure command answer for a reader who paid in an app. Never the reference.
OPERATOR_COLUMN_PRIVILEGES: dict[str, frozenset[str]] = {
    "plan_subscriptions": STORE_STATE_COLUMNS,
}


@dataclass(frozen=True)
class Role:
    key: str                      # the role's suffix: <prefix>_<key>
    password_env: str             # the environment variable holding its password
    bypass_rls: bool
    tables: dict[str, frozenset[str]]
    functions: dict[str, frozenset[str]]
    # The purge role (ADR 0041 part 8) also gets SELECT and DELETE on every table that has an
    # ``owner_id`` column, read from the database's catalogue when the grants are made.
    owner_tables: bool = False
    # SELECT on some columns of a table and on no other column of it, {table: columns}: the
    # worker reads when a reader signed up (ADR 0045 step 6) and nothing else of ``users``.
    columns: dict[str, frozenset[str]] = field(default_factory=dict)
    # UPDATE of some columns of a table and of no other column, {table: columns}: the
    # identity_ops role ends a session and answers a notice, and nothing else (ADR 0055); the
    # purge marks a passage set nobody holds (ADR 0060).
    column_updates: dict[str, frozenset[str]] = field(default_factory=dict)


# The migration owner owns every table and function and is a runtime role of nothing. It bypasses
# row-level security as the tests' superuser does, so a migration that changes existing rows sees
# them all (the tables FORCE row security, which would otherwise hide every row from it).
OWNER = Role("owner", "MOTHLI_DB_OWNER_PASSWORD", True, {}, {})
RUNTIME_ROLES: tuple[Role, ...] = (
    Role("auth", "MOTHLI_DB_AUTH_PASSWORD", True, AUTH_TABLE_PRIVILEGES, {}),
    Role("tenant", "MOTHLI_DB_TENANT_PASSWORD", False, TENANT_TABLE_PRIVILEGES,
         TENANT_FUNCTION_PRIVILEGES),
    Role("worker", "MOTHLI_DB_WORKER_PASSWORD", True, WORKER_TABLE_PRIVILEGES,
         WORKER_FUNCTION_PRIVILEGES, columns=WORKER_COLUMN_PRIVILEGES),
    Role("audit", "MOTHLI_DB_AUDIT_PASSWORD", True, AUDIT_TABLE_PRIVILEGES, {}),
    Role("operator", "MOTHLI_DB_OPERATOR_PASSWORD", True, OPERATOR_TABLE_PRIVILEGES,
         OPERATOR_FUNCTION_PRIVILEGES, columns=OPERATOR_COLUMN_PRIVILEGES),
    # ADR 0041 part 8: erases accounts 30 days after the reader asked (python -m app.hosted.purge).
    # Never in web or worker. ADR 0060: and the "no holder since" mark of a passage set.
    Role("purge", "MOTHLI_DB_PURGE_PASSWORD", True, PURGE_OTHER_TABLE_PRIVILEGES, {},
         owner_tables=True, column_updates=PURGE_COLUMN_UPDATES),
    # ADR 0045 step 3: writes a reader's Polar plan from Polar's checked messages (web, the
    # Polar message route only). Row-level security enforced, like the tenant role.
    Role("billing", "MOTHLI_DB_BILLING_PASSWORD", False, BILLING_TABLE_PRIVILEGES,
         BILLING_FUNCTION_PRIVILEGES),
    # ADR 0055: lists and removes automatic links, and sweeps those nobody accepted
    # (python -m app.hosted.identities, in its own one-shot container). Never in web or worker.
    Role("identity_ops", "MOTHLI_DB_IDENTITY_OPS_PASSWORD", True, IDENTITY_OPS_TABLE_PRIVILEGES,
         {}, column_updates=IDENTITY_OPS_COLUMN_UPDATES),
)
ALL_ROLES: tuple[Role, ...] = (OWNER, *RUNTIME_ROLES)
# Roles of tools that are gone, dropped with every privilege they hold where an earlier
# deployment made them: the free library's build command (ADR 0044 step 6; every book's notes
# are now built as readers reach its chapters).
RETIRED_ROLE_KEYS: tuple[str, ...] = ("library",)
EXTENSIONS = ("pgcrypto", "vector")
SCHEMA_MARKER_SETTING = "mothli.schema_version"

# Long, and safe inside a connection URL without escaping (the compose file builds DSNs from it).
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class ProvisioningError(RuntimeError):
    """A refusal with a message that names a setting or a step, never a value."""


def role_name(prefix: str, role: Role) -> str:
    return f"{prefix}_{role.key}"


def grant_statements(prefix: str, role: Role, owner_tables=()) -> list[sql.Composable]:
    """Exactly this role's privileges: revoke everything on the schema's tables, then grant.
    ``owner_tables`` are the tables with an ``owner_id`` column, for the purge role."""
    name = sql.Identifier(role_name(prefix, role))
    tables = purge_table_privileges(owner_tables) if role.owner_tables else role.tables
    statements: list[sql.Composable] = [
        sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(name),
        sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(name),
        sql.SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM {}").format(name),
        sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(name),
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name),
    ]
    for table, privileges in sorted(tables.items()):
        statements.append(sql.SQL("GRANT {} ON TABLE {} TO {}").format(
            sql.SQL(", ").join(sql.SQL(item) for item in sorted(privileges)),
            sql.Identifier("public", table), name))
    for table, columns in sorted(role.columns.items()):
        statements.append(sql.SQL("GRANT SELECT ({}) ON TABLE {} TO {}").format(
            sql.SQL(", ").join(sql.Identifier(column) for column in sorted(columns)),
            sql.Identifier("public", table), name))
    for table, columns in sorted(role.column_updates.items()):
        statements.append(sql.SQL("GRANT UPDATE ({}) ON TABLE {} TO {}").format(
            sql.SQL(", ").join(sql.Identifier(column) for column in sorted(columns)),
            sql.Identifier("public", table), name))
    for function, privileges in sorted(role.functions.items()):
        statements.append(sql.SQL("GRANT {} ON FUNCTION {} TO {}").format(
            sql.SQL(", ").join(sql.SQL(item) for item in sorted(privileges)),
            sql.SQL("public.") + sql.SQL(function), name))
    return statements


def render(statements: list[sql.Composable]) -> str:
    return "\n".join(statement.as_string(None) + ";" for statement in statements)


def _password(env: dict[str, str], variable: str) -> str:
    value = env.get(variable, "")
    if not value:
        raise ProvisioningError(f"{variable} is not set")
    if not _PASSWORD_RE.fullmatch(value):
        raise ProvisioningError(
            f"{variable} must be 32 to 128 letters, digits, '-' or '_' (use: openssl rand -hex 32)")
    return value


def _admin_dsn(env: dict[str, str]) -> str:
    return conninfo.make_conninfo(
        host=env.get("MOTHLI_DB_HOST", "db"), port=env.get("MOTHLI_DB_PORT", "5432"),
        dbname=env.get("MOTHLI_DB_NAME", "mothli"), user=env.get("POSTGRES_USER", "postgres"),
        password=_required(env, "POSTGRES_PASSWORD"))


def _required(env: dict[str, str], variable: str) -> str:
    value = env.get(variable, "")
    if not value:
        raise ProvisioningError(f"{variable} is not set")
    return value


def role_dsn(env: dict[str, str], prefix: str, role: Role) -> str:
    return conninfo.make_conninfo(
        host=env.get("MOTHLI_DB_HOST", "db"), port=env.get("MOTHLI_DB_PORT", "5432"),
        dbname=env.get("MOTHLI_DB_NAME", "mothli"), user=role_name(prefix, role),
        password=_password(env, role.password_env))


def prepare(admin_dsn: str, env: dict[str, str], prefix: str) -> None:
    """Create or reset the login roles, the extensions and the migration owner's schema right."""
    passwords = {role.key: _password(env, role.password_env) for role in ALL_ROLES}
    with psycopg.connect(admin_dsn, autocommit=True) as conn, conn.transaction():
        database = conn.execute("SELECT current_database()").fetchone()[0]
        for role in ALL_ROLES:
            name = sql.Identifier(role_name(prefix, role))
            attributes = sql.SQL(
                "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT "
                + ("BYPASSRLS" if role.bypass_rls else "NOBYPASSRLS"))
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s",
                                  (role_name(prefix, role),)).fetchone()
            verb = sql.SQL("ALTER ROLE") if exists else sql.SQL("CREATE ROLE")
            conn.execute(sql.SQL("{} {} {} PASSWORD {}").format(
                verb, name, attributes, sql.Literal(passwords[role.key])))
            # The startup checks refuse a runtime role that is a member of any role.
            memberships = conn.execute(
                """SELECT parent.rolname FROM pg_auth_members AS membership
                   JOIN pg_roles AS parent ON parent.oid = membership.roleid
                   JOIN pg_roles AS member ON member.oid = membership.member
                   WHERE member.rolname = %s""", (role_name(prefix, role),)).fetchall()
            for (parent,) in memberships:
                conn.execute(sql.SQL("REVOKE {} FROM {}").format(sql.Identifier(parent), name))
        for key in RETIRED_ROLE_KEYS:
            retired = f"{prefix}_{key}"
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (retired,)).fetchone():
                # It owns nothing; DROP OWNED takes away its privileges here and on the database.
                conn.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(retired)))
                conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(retired)))
        for extension in EXTENSIONS:
            conn.execute(sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(
                sql.Identifier(extension)))
        owner = sql.Identifier(role_name(prefix, OWNER))
        conn.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(owner))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
            sql.Identifier(database)))
        for role in ALL_ROLES:
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database), sql.Identifier(role_name(prefix, role))))


def migrate(owner_dsn: str) -> None:
    from app.hosted.migrations import apply_migrations

    apply_migrations(owner_dsn)


def backfill(owner_dsn: str) -> None:
    from app.hosted.address_backfill import backfill_addresses

    backfill_addresses(owner_dsn)


def grant(admin_dsn: str, prefix: str) -> None:
    from app.hosted.purge import owner_tables

    with psycopg.connect(admin_dsn, autocommit=True) as conn, conn.transaction():
        tables = owner_tables(conn)
        for role in RUNTIME_ROLES:
            for statement in grant_statements(prefix, role, tables):
                conn.execute(statement)


def mark(admin_dsn: str) -> str:
    """Record, from the database's own migration table, the schema the readiness check expects."""
    from app.main import schema_marker

    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT version, name, checksum FROM app_schema_migrations ORDER BY version"
        ).fetchall()
        marker = schema_marker(rows)
        database = conn.execute("SELECT current_database()").fetchone()[0]
        conn.execute(sql.SQL("ALTER DATABASE {} SET {} = {}").format(
            sql.Identifier(database), sql.SQL(SCHEMA_MARKER_SETTING), sql.Literal(marker)))
    return marker


def verify(admin_dsn: str, env: dict[str, str], prefix: str) -> None:
    """Run the app's own startup checks against the roles just granted."""
    from app.hosted.auth.repository import PostgresAuthRepository
    from app.hosted.identities import IdentityOps
    from app.hosted.jobs import PostgresWorkerRepository
    from app.hosted.purge import PostgresAccountPurge
    from app.hosted.tenant.repository import PostgresTenantRepository

    roles = {role.key: role for role in RUNTIME_ROLES}
    asyncio.run(PostgresAuthRepository(
        role_dsn(env, prefix, roles["auth"]), native_sign_in=True,
        # ADR 0057: in the mode the web runs in.
        link_ceremony=env.get("LINK_CEREMONY", "off").strip() == "on").check_runtime_role())
    asyncio.run(
        PostgresTenantRepository(role_dsn(env, prefix, roles["tenant"])).check_runtime_role())
    PostgresWorkerRepository(role_dsn(env, prefix, roles["worker"])).check_runtime_role()
    PostgresAccountPurge(role_dsn(env, prefix, roles["purge"])).check_runtime_role()
    IdentityOps(role_dsn(env, prefix, roles["identity_ops"])).check_runtime_role()
    # The startup checks read tables only: every role's functions are checked here, both ways
    # (held by the role, not by PUBLIC). The billing role has no startup check of its own (the
    # web process uses it only for Polar's messages), so its table rights are checked here too:
    # exactly its list, nothing on any other table, and row-level security not bypassed.
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        billing = roles["billing"]
        name = role_name(prefix, billing)
        held = conn.execute(
            """SELECT table_class.relname, privilege
               FROM pg_class AS table_class
               JOIN pg_namespace AS namespace ON namespace.oid = table_class.relnamespace
               CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE',
                                       'REFERENCES','TRIGGER']) AS privilege
               WHERE namespace.nspname = 'public' AND table_class.relkind = 'r'
                 AND has_table_privilege(%s, table_class.oid, privilege)""",
            (name,)).fetchall()
        found: dict[str, set[str]] = {}
        for table, privilege in held:
            found.setdefault(table, set()).add(privilege)
        bypass = conn.execute("SELECT rolbypassrls OR rolsuper FROM pg_roles WHERE rolname = %s",
                              (name,)).fetchone()[0]
        if found != {table: set(rights) for table, rights in billing.tables.items()} or bypass:
            raise ProvisioningError("the billing role's privileges are not as reviewed")
        # A role that reads only some columns of a table (the worker's has its own startup check;
        # the operator's, ADR 0058, has none): SELECT on exactly those columns, so never on the
        # table, and no other privilege on any column of it but what its table-wide list gives
        # (the worker's INSERT on passages, ADR 0060).
        for role in RUNTIME_ROLES:
            for table, allowed in role.columns.items():
                rows = conn.execute(
                    """SELECT attname, privilege,
                              has_column_privilege(%s, attrelid, attnum, privilege) AS held
                       FROM pg_attribute
                       CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','REFERENCES'])
                         AS privilege
                       WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped""",
                    (role_name(prefix, role), f"public.{table}")).fetchall()
                whole = role.tables.get(table, frozenset())
                held = {(column, privilege) for column, privilege, has in rows if has}
                expected = {(column, privilege) for column, privilege, _has in rows
                            if privilege in whole
                            or (privilege == "SELECT" and column in allowed)}
                if held != expected:
                    raise ProvisioningError(
                        f"column privileges on {table} are not as reviewed")
        for role in RUNTIME_ROLES:
            for function in role.functions:
                signature = f"public.{function}"
                held = conn.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE')",
                                    (role_name(prefix, role), signature)).fetchone()[0]
                public = conn.execute("SELECT has_function_privilege('public', %s, 'EXECUTE')",
                                      (signature,)).fetchone()[0]
                if not held or public:
                    raise ProvisioningError(
                        f"function privileges on {function} are not as reviewed")


def deploy(env: dict[str, str], prefix: str) -> None:
    admin = _admin_dsn(env)
    steps = (
        ("roles", lambda: prepare(admin, env, prefix)),
        ("migrations", lambda: migrate(role_dsn(env, prefix, OWNER))),
        # ADR 0054: every identity's address and its worth, as a sign-in records them.
        ("address backfill", lambda: backfill(role_dsn(env, prefix, OWNER))),
        ("grants", lambda: grant(admin, prefix)),
        ("schema marker", lambda: mark(admin)),
        ("startup role checks", lambda: verify(admin, env, prefix)),
    )
    for label, step in steps:
        step()
        print(f"ok: {label}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hosted database roles and grants")
    parser.add_argument("command", choices=("deploy", "prepare", "sql"))
    parser.add_argument("--prefix", default=os.environ.get("MOTHLI_DB_ROLE_PREFIX", "mothli"))
    args = parser.parse_args(argv)
    if not _PREFIX_RE.fullmatch(args.prefix):
        parser.error("the role prefix must be lowercase letters, digits and '_'")
    env = dict(os.environ)
    try:
        if args.command == "sql":
            for role in RUNTIME_ROLES:
                print(f"-- {role_name(args.prefix, role)}")
                if role.owner_tables:
                    print("-- and SELECT, DELETE on every table with an owner_id column")
                print(render(grant_statements(args.prefix, role)))
        elif args.command == "prepare":
            prepare(_admin_dsn(env), env, args.prefix)
            print("ok: roles", flush=True)
        else:
            deploy(env, args.prefix)
    except ProvisioningError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - name the failure, never print a DSN or a password
        print(f"failed: {type(exc).__name__}: {_safe(exc, env)}", file=sys.stderr)
        return 1
    return 0


def _safe(exc: BaseException, env: dict[str, str]) -> str:
    """The exception's message with every configured password removed."""
    text = str(exc).splitlines()[0] if str(exc) else ""
    for role in ALL_ROLES:
        value = env.get(role.password_env)
        if value:
            text = text.replace(value, "***")
    admin = env.get("POSTGRES_PASSWORD")
    if admin:
        text = text.replace(admin, "***")
    return text[:300]


if __name__ == "__main__":
    raise SystemExit(main())
