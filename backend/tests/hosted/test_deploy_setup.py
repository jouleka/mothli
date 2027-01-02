"""deploy/setup.sh, the one command that prepares the server's settings (runbook step 2).

Each test runs the script with bash in a temporary copy of the three files it reads, never the
checkout's own deploy/ folder (which may hold real settings) and never a real crontab.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.hosted.test_deploy import DEPLOY, load_roles

PRICE_MONTHLY = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PRICE_YEARLY = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
ARGS = ["--no-prompt", "--domain", "reader.example.org",
        "--oidc-issuer", "https://issuer.example.org/", "--oidc-client-id", "mothli-test",
        "--operator-name", "Test Operator", "--operator-country", "Testland",
        "--operator-email", "contact@example.org", "--polar-environment", "sandbox",
        "--polar-price-monthly", PRICE_MONTHLY, "--polar-price-yearly", PRICE_YEARLY,
        "--r2-endpoint", "https://r2.example.org"]
PUBLIC_PREFIX = re.compile(r"^(polar_oat_|whsec_|AGE-SECRET-KEY-1|eyJ)")
# Shaped like a Cloudflare tunnel token (base64 of JSON, so it starts eyJ); not a real one.
TUNNEL = "eyJhIjoi" + "Q7xT2mPz9" * 14 + "fQ=="
# What the owner pasted twice on 2026-11-24 instead of the secret.
THE_COMMAND = 'ssh -t server "cd ~/mothli && deploy/setup.sh set OIDC_CLIENT_SECRET"'
SECRET_NAMES = ("PASSWORD", "HOSTED_STORAGE_FILESYSTEM_KEY", "TOKEN", "SECRET", "API_KEY",
                "ACCESS_KEY_ID", "ENCRYPTION_KEY")


def _bash() -> str | None:
    """A real bash: on Windows Git's own, never the WSL launcher that ``bash`` resolves to."""
    if sys.platform == "win32":
        git = shutil.which("git")
        if not git:
            return None
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").is_file() and (folder / "usr" / "bin").is_dir():
                return str(folder / "bin" / "bash.exe")
        return None
    return shutil.which("bash")


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not available")


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A checkout holding only what the script reads: never the real deploy/.env or app.env."""
    deploy = tmp_path / "mothli" / "deploy"
    deploy.mkdir(parents=True)
    for name in ("setup.sh", ".env.example", "app.env.example"):
        shutil.copyfile(DEPLOY / name, deploy / name)
    return tmp_path / "mothli"


def run(checkout: Path, *args: str, stdin: str | None = None,
        path_first: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if path_first is not None:
        env["PATH"] = str(path_first) + os.pathsep + env["PATH"]
    return subprocess.run([BASH, "deploy/setup.sh", *args], cwd=checkout, env=env, text=True,
                          input=stdin if stdin is not None else "", capture_output=True,
                          timeout=60, check=False)


def values(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
                if re.match(r"^[A-Z][A-Z0-9_]*=", line))


def secrets(checkout: Path) -> list[str]:
    found = []
    for name in (".env", "app.env"):
        for key, value in values(checkout / "deploy" / name).items():
            if any(part in key for part in SECRET_NAMES) and len(value) >= 8 \
                    and "OWNER_MUST_FILL_IN" not in value and "GENERATE_WITH" not in value:
                found.append(value)
    return found


def assert_no_secret_in(text: str, checkout: Path, *extra: str) -> None:
    """Not a value, nor any eight characters of one (past the public prefix of its kind, which
    the script may name when a value is not of the kind expected)."""
    for value in [*secrets(checkout), *extra]:
        value = PUBLIC_PREFIX.sub("", value)
        for start in range(len(value) - 7):
            assert value[start:start + 8] not in text


def test_the_files_are_made_private_and_a_second_run_changes_nothing(checkout: Path) -> None:
    first = run(checkout, *ARGS)
    assert first.returncode == 0, first.stderr
    env_file, app_file = checkout / "deploy" / ".env", checkout / "deploy" / "app.env"
    if sys.platform.startswith("linux"):
        for path in (env_file, app_file):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    before = (env_file.read_bytes(), app_file.read_bytes())
    again = run(checkout, *ARGS)
    assert again.returncode == 0, again.stderr
    assert "nothing to change" in again.stdout
    assert (env_file.read_bytes(), app_file.read_bytes()) == before
    assert_no_secret_in(first.stdout + first.stderr + again.stdout + again.stderr, checkout)
    # No temporary file is left beside them.
    assert sorted(p.name for p in (checkout / "deploy").iterdir()) == [
        ".env", ".env.example", "app.env", "app.env.example", "setup.sh"]


def test_generated_values_pass_the_deployments_own_rules(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    env = values(checkout / "deploy" / ".env")
    app = values(checkout / "deploy" / "app.env")
    rule = load_roles()._PASSWORD_RE
    passwords = {name: value for name, value in env.items() if name.endswith("_PASSWORD")}
    assert set(passwords) == {"POSTGRES_PASSWORD", *(role.password_env
                                                    for role in load_roles().ALL_ROLES)}
    for name, value in passwords.items():
        assert rule.fullmatch(value), name
    assert len(set(passwords.values())) == len(passwords)
    assert len(base64.b64decode(app["HOSTED_STORAGE_FILESYSTEM_KEY"], validate=True)) == 32
    # The values that are not secret, as given; Polar's checkout page waits for its key.
    assert env["MOTHLI_DOMAIN"] == "reader.example.org"
    assert env["MOTHLI_BACKUP_S3_ENDPOINT"] == "https://r2.example.org"
    assert app["OIDC_ISSUER"] == "https://issuer.example.org/"
    assert app["OPERATOR_CONTACT_EMAIL"] == "contact@example.org"
    assert app["POLAR_PRICE_MONTHLY"] == PRICE_MONTHLY
    assert app["POLAR_API_KEY"] == "" and app["POLAR_WEBHOOK_SECRET"] == ""
    assert "POLAR_CHECKOUT_URL" not in app
    assert "\n# POLAR_CHECKOUT_URL=https://reader.example.org/\n" in (
        checkout / "deploy" / "app.env").read_text(encoding="utf-8")


def test_a_value_the_owner_already_set_is_kept(checkout: Path) -> None:
    env_file = checkout / "deploy" / ".env"
    text = (DEPLOY / ".env.example").read_text(encoding="utf-8")
    owner_password = "owner-chose-this-" + "x" * 20
    text = text.replace("MOTHLI_DOMAIN=OWNER_MUST_FILL_IN.example", "MOTHLI_DOMAIN=mine.example.org")
    text = text.replace("POSTGRES_PASSWORD=GENERATE_WITH_openssl_rand_hex_32",
                        f"POSTGRES_PASSWORD={owner_password}")
    # An older file, made before the billing role existed: its line is added.
    text = "\n".join(line for line in text.splitlines()
                     if "MOTHLI_DB_BILLING_PASSWORD" not in line) + "\n"
    env_file.write_text(text, encoding="utf-8", newline="\n")
    result = run(checkout, *ARGS)
    assert result.returncode == 0, result.stderr
    env = values(env_file)
    assert env["MOTHLI_DOMAIN"] == "mine.example.org"
    assert env["POSTGRES_PASSWORD"] == owner_password
    assert load_roles()._PASSWORD_RE.fullmatch(env["MOTHLI_DB_BILLING_PASSWORD"])
    assert "MOTHLI_DOMAIN" in result.stdout and "POSTGRES_PASSWORD" in result.stdout
    assert_no_secret_in(result.stdout + result.stderr, checkout)


def test_check_names_what_is_missing_and_prints_no_value(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    result = run(checkout, "check")
    assert result.returncode == 1
    start = result.stdout.split("Needed later", 1)[0]
    assert "CLOUDFLARE_TUNNEL_TOKEN" in start and "OIDC_CLIENT_SECRET" in start
    for name in ("MOTHLI_BACKUP_ACCESS_KEY_ID", "MOTHLI_BACKUP_ENCRYPTION_KEY", "POLAR_API_KEY",
                 "TYPESAFE_API_KEY", "OPENAI_API_KEY"):
        assert name in result.stdout.split("Needed later", 1)[1]
    assert "POSTGRES_PASSWORD" not in result.stdout
    assert_no_secret_in(result.stdout + result.stderr, checkout)

    # The owner pastes the two it named, and Mothli can start (both AI keys empty: no chat).
    assert run(checkout, "set", "CLOUDFLARE_TUNNEL_TOKEN", stdin=f"{TUNNEL}\n").returncode == 0
    assert run(checkout, "set", "OIDC_CLIENT_SECRET", stdin="client-stand-in-value\n").returncode == 0
    ready = run(checkout, "check")
    assert ready.returncode == 0, ready.stdout
    assert "Still needed before Mothli can start" not in ready.stdout
    assert_no_secret_in(ready.stdout + ready.stderr, checkout)

    # One AI key without the other stops the server, so check names the missing one.
    assert run(checkout, "set", "TYPESAFE_API_KEY", stdin="checker-stand-in-value\n").returncode == 0
    half = run(checkout, "check")
    assert half.returncode == 1
    assert "OPENAI_API_KEY" in half.stdout.split("Needed later", 1)[0]
    assert_no_secret_in(half.stdout + half.stderr, checkout)


def test_set_takes_a_piped_value_and_never_shows_it(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    secret = "whsec_" + "q7" * 12
    result = run(checkout, "set", "POLAR_WEBHOOK_SECRET", stdin=f"  {secret}\r\n")
    assert result.returncode == 0, result.stderr
    assert "looks right" in result.stdout
    assert values(checkout / "deploy" / "app.env")["POLAR_WEBHOOK_SECRET"] == secret
    assert_no_secret_in(result.stdout + result.stderr, checkout, secret)

    # Kept without --replace; replaced with it.
    other = "whsec_" + "z9" * 12
    kept = run(checkout, "set", "POLAR_WEBHOOK_SECRET", stdin=other)
    assert kept.returncode == 0 and "kept" in kept.stdout
    assert values(checkout / "deploy" / "app.env")["POLAR_WEBHOOK_SECRET"] == secret
    replaced = run(checkout, "set", "POLAR_WEBHOOK_SECRET", "--replace", stdin=other)
    assert replaced.returncode == 0
    assert values(checkout / "deploy" / "app.env")["POLAR_WEBHOOK_SECRET"] == other
    assert_no_secret_in(kept.stdout + kept.stderr + replaced.stdout + replaced.stderr,
                        checkout, secret, other)

    # A key of the wrong kind is not written, and is named by its kind only.
    wrong = "invalid_" + "w4" * 10
    refused = run(checkout, "set", "POLAR_API_KEY", stdin=wrong)
    assert refused.returncode == 1
    assert "POLAR_API_KEY was not written" in refused.stderr and "organization token" in refused.stderr
    assert_no_secret_in(refused.stdout + refused.stderr, checkout, wrong)
    assert values(checkout / "deploy" / "app.env")["POLAR_API_KEY"] == ""
    assert "POLAR_CHECKOUT_URL" not in values(checkout / "deploy" / "app.env")
    right = "polar_oat_" + "r5" * 10
    assert run(checkout, "set", "POLAR_API_KEY", stdin=right).returncode == 0
    # With the key in, Polar's checkout page is turned on.
    assert values(checkout / "deploy" / "app.env")["POLAR_CHECKOUT_URL"] == (
        "https://reader.example.org/")


def test_set_refuses_an_unknown_name_and_a_value_on_two_lines(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    before = (checkout / "deploy" / "app.env").read_bytes()
    unknown = run(checkout, "set", "NOT_A_SETTING", stdin="anything-at-all")
    assert unknown.returncode == 1
    assert "NOT_A_SETTING is not a setting" in unknown.stderr
    assert "OIDC_CLIENT_SECRET" in unknown.stderr and "CLOUDFLARE_TUNNEL_TOKEN" in unknown.stderr
    two = run(checkout, "set", "OIDC_CLIENT_SECRET", stdin="first-line-value\nsecond-line-value\n")
    assert two.returncode == 1 and "more than one line" in two.stderr
    assert (checkout / "deploy" / "app.env").read_bytes() == before
    assert_no_secret_in(two.stdout + two.stderr, checkout, "first-line-value",
                        "second-line-value")


def cron_lines(checkout: Path) -> list[str]:
    return [line for line in run(checkout, "cron", "--show").stdout.splitlines() if line]


def test_cron_show_prints_the_ten_lines_with_this_checkouts_path(checkout: Path) -> None:
    lines = cron_lines(checkout)
    assert len(lines) == 10
    assert lines[0].startswith("0 3 * * * cd '") and "deploy/backup.sh" in lines[0]
    assert lines[1].startswith("0 4 * * * cd '") and "run --rm purge" in lines[1]
    assert lines[2].startswith("30 * * * * cd '") and "app.hosted.polar_check" in lines[2]
    # ADR 0055: the hourly sweep of links nobody accepted, in its own container and role.
    assert lines[3].startswith("15 * * * * cd '") and \
        "run --rm identity-ops python -m app.hosted.identities sweep-pending" in lines[3]
    # ADR 0056: the notice email, in the web container, which holds the notices key.
    assert lines[4].startswith("*/10 * * * * cd '") and \
        "exec -T web python -m app.hosted.notice_mail" in lines[4]
    # ADR 0058: the hourly check of plans bought in the apps, in the web container, which
    # holds the stores' key files.
    assert lines[5].startswith("45 * * * * cd '") and \
        "exec -T web python -m app.hosted.store_check" in lines[5]
    # The AI accounts, in the web container, which holds their keys; the stopped books, in the
    # worker's, whose role reads the notes.
    assert lines[6].startswith("5 */3 * * * cd '") and \
        "exec -T web python -m app.hosted.ai_check" in lines[6]
    assert lines[7].startswith("20 5 * * * cd '") and \
        "run --rm --no-deps worker python -m app.hosted.stopped_books" in lines[7]
    # Requests that ended in an error, counted on the server itself from the web server's log.
    assert lines[8].startswith("*/10 * * * * cd '") and "-- deploy/server-errors.sh >>" in lines[8]
    # D58: the totals for the owner's dashboard, on the server itself and not through report.sh.
    assert lines[9] == (f"50 * * * * cd '{lines[9].split(chr(39))[1]}' && python3 deploy/totals.py "
                        ">> deploy/backups/totals.log 2>&1 # mothli-setup:totals")
    assert checkout.name in lines[9]
    for line, job in zip(lines[:9], ("backup", "purge", "polar-check", "sweep-pending",
                                     "notice-mail", "store-check", "ai-check",
                                     "stopped-books", "server-errors"), strict=True):
        assert line.endswith(f"# mothli-setup:{job}")
        assert "~/mothli" not in line and checkout.name in line
        # Each job runs through report.sh, and its output still goes to its own log.
        assert f"&& deploy/report.sh {job} -- " in line
        assert f">> deploy/backups/{job}.log 2>&1 #" in line


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in crontab is a shell script")
def test_cron_installs_its_own_lines_once_and_leaves_the_others(checkout: Path,
                                                                tmp_path: Path) -> None:
    """A stand-in ``crontab`` keeps the table in a file: the real one is never touched."""
    bin_dir, table = tmp_path / "bin", tmp_path / "table"
    bin_dir.mkdir()
    table.write_text("15 2 * * * /usr/local/bin/other-product-job\n", encoding="utf-8")
    fake = bin_dir / "crontab"
    fake.write_text(f"""#!/usr/bin/env bash
if [ "$1" = -l ]; then cat '{table}'; elif [ "$1" = - ]; then cat > '{table}'; else exit 2; fi
""", encoding="utf-8")
    fake.chmod(0o755)
    for _ in range(2):
        result = run(checkout, "cron", path_first=bin_dir)
        assert result.returncode == 0, result.stderr
    lines = table.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "15 2 * * * /usr/local/bin/other-product-job"
    assert lines[1:] == cron_lines(checkout)
    assert (checkout / "deploy" / "backups").is_dir()


def test_the_watchers_two_settings_are_set_checked_and_never_shown(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    later = run(checkout, "check").stdout.split("Needed later", 1)[1]
    assert "MOTHLI_WATCH_URL" in later and "MOTHLI_WATCH_TOKEN" in later
    assert "step 6a" in later

    token = "watch-stand-in-" + "k3" * 16
    piped = run(checkout, "set", "MOTHLI_WATCH_TOKEN", stdin=f"{token}\n")
    assert piped.returncode == 0 and "looks right" in piped.stdout
    url = run(checkout, "set", "MOTHLI_WATCH_URL", stdin="https://mothli-watch.example.workers.dev\n")
    assert url.returncode == 0 and "looks right" in url.stdout
    env = values(checkout / "deploy" / ".env")
    assert env["MOTHLI_WATCH_TOKEN"] == token
    assert env["MOTHLI_WATCH_URL"] == "https://mothli-watch.example.workers.dev"
    after = run(checkout, "check").stdout
    assert "MOTHLI_WATCH_URL" not in after and "MOTHLI_WATCH_TOKEN" not in after
    assert_no_secret_in(piped.stdout + piped.stderr + after, checkout, token)

    # Their rules: a long token of plain characters; an https:// address with no path.
    short = run(checkout, "set", "MOTHLI_WATCH_TOKEN", "--replace", stdin="too-short\n")
    assert short.returncode == 1 and "32 or more" in short.stderr
    assert values(checkout / "deploy" / ".env")["MOTHLI_WATCH_TOKEN"] == token
    for bad in ("http://mothli-watch.example.workers.dev", "https://watch.example.org/report"):
        wrong = run(checkout, "set", "MOTHLI_WATCH_URL", "--replace", stdin=bad)
        assert wrong.returncode == 1 and "does not look right" in wrong.stdout


def env_text(checkout: Path) -> str:
    return (checkout / "deploy" / ".env").read_text(encoding="utf-8")


def test_worker_on_needs_both_ai_keys_and_changes_only_its_line(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    before = env_text(checkout)
    assert "\n# COMPOSE_PROFILES=worker\n" in before

    refused = run(checkout, "worker", "on")
    assert refused.returncode == 1 and "needs both AI keys" in refused.stderr
    assert run(checkout, "set", "TYPESAFE_API_KEY", stdin="checker-stand-in-value\n").returncode == 0
    assert run(checkout, "worker", "on").returncode == 1
    assert env_text(checkout) == before
    assert run(checkout, "set", "OPENAI_API_KEY", stdin="writer-stand-in-value\n").returncode == 0

    on = run(checkout, "worker", "on")
    assert on.returncode == 0, on.stderr
    assert "is on" in on.stdout
    assert env_text(checkout) == before.replace("\n# COMPOSE_PROFILES=worker\n",
                                                "\nCOMPOSE_PROFILES=worker\n")
    assert "already on" in run(checkout, "worker", "on").stdout
    assert "COMPOSE_PROFILES" not in run(checkout, "check").stdout

    off = run(checkout, "worker", "off")
    assert off.returncode == 0 and "is off" in off.stdout
    assert env_text(checkout) == before
    assert "already off" in run(checkout, "worker", "off").stdout
    assert "deploy/setup.sh worker on" in run(checkout, "check").stdout
    assert run(checkout, "worker", "maybe").returncode == 1


# 2026-11-24: twice the owner pasted the command itself into the hidden prompt, `set` wrote it and
# said "looks right", and sign-in then failed at the code exchange with nothing to say why.
def test_set_refuses_the_command_pasted_in_place_of_a_secret(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    before = [(checkout / "deploy" / name).read_bytes() for name in (".env", "app.env")]
    for name in ("OIDC_CLIENT_SECRET", "CLOUDFLARE_TUNNEL_TOKEN", "POLAR_API_KEY"):
        pasted = THE_COMMAND.replace("OIDC_CLIENT_SECRET", name)
        result = run(checkout, "set", name, stdin=f"{pasted}\n")
        assert result.returncode == 1
        assert f"{name} was not written" in result.stderr
        assert "that looks like the command, not the value: copy the value first, then run " \
            "the command and paste" in result.stderr
        assert "looks right" not in result.stdout
        assert "mothli &&" not in result.stdout + result.stderr
    assert [(checkout / "deploy" / name).read_bytes() for name in (".env", "app.env")] == before


@pytest.mark.parametrize("name", ["OIDC_CLIENT_SECRET", "TYPESAFE_API_KEY",
                                  "MOTHLI_BACKUP_SECRET_ACCESS_KEY", "MOTHLI_BACKUP_ACCESS_KEY_ID"])
def test_a_pasted_secret_must_be_one_word(checkout: Path, name: str) -> None:
    assert run(checkout, *ARGS).returncode == 0
    file = checkout / "deploy" / ("app.env" if name in ("OIDC_CLIENT_SECRET", "TYPESAFE_API_KEY")
                                  else ".env")
    before = file.read_bytes()
    two_words = "first-half-of-it\tsecond-half-of-it"
    result = run(checkout, "set", name, stdin=f"{two_words}\n")
    assert result.returncode == 1
    assert f"{name} was not written: expected one word, with no spaces inside" in result.stderr
    assert file.read_bytes() == before
    assert_no_secret_in(result.stdout + result.stderr, checkout, "first-half-of-it",
                        "second-half-of-it")
    # Settings that are not secrets keep today's behaviour (written, then named if they look odd).
    plain = run(checkout, "set", "OPERATOR_COUNTRY", "--replace", stdin="Two Words\n")
    assert plain.returncode == 0 and "looks right" in plain.stdout


def test_the_tunnel_token_is_kept_from_cloudflares_install_command(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    command = f"sudo cloudflared service install {TUNNEL}"
    result = run(checkout, "set", "CLOUDFLARE_TUNNEL_TOKEN", stdin=f"{command}\n")
    assert result.returncode == 0, result.stderr
    assert "kept the token from the command you pasted" in result.stdout
    assert "looks right" in result.stdout
    assert values(checkout / "deploy" / ".env")["CLOUDFLARE_TUNNEL_TOKEN"] == TUNNEL
    assert_no_secret_in(result.stdout + result.stderr, checkout, TUNNEL)

    # Two token-shaped words, or none: nothing is guessed, and nothing is written.
    for pasted in (f"cloudflared tunnel run --token {TUNNEL} {TUNNEL[:-4]}AAAA",
                   "cloudflared tunnel run --token not-a-token", "eyJshort"):
        refused = run(checkout, "set", "CLOUDFLARE_TUNNEL_TOKEN", "--replace", stdin=pasted)
        assert refused.returncode == 1
        assert "CLOUDFLARE_TUNNEL_TOKEN was not written: expected the tunnel's token" \
            in refused.stderr
        assert values(checkout / "deploy" / ".env")["CLOUDFLARE_TUNNEL_TOKEN"] == TUNNEL
        assert_no_secret_in(refused.stdout + refused.stderr, checkout, TUNNEL)


def test_check_names_a_secret_that_breaks_its_rule(checkout: Path) -> None:
    """A file written before these rules (or by hand): check says so, and starts nothing."""
    assert run(checkout, *ARGS).returncode == 0
    assert run(checkout, "set", "CLOUDFLARE_TUNNEL_TOKEN", stdin=TUNNEL).returncode == 0
    app_file = checkout / "deploy" / "app.env"
    text = app_file.read_text(encoding="utf-8")
    text = text.replace("\nOIDC_CLIENT_SECRET=OWNER_MUST_FILL_IN\n",
                        f"\nOIDC_CLIENT_SECRET={THE_COMMAND}\n", 1)
    text = text.replace("\nTYPESAFE_API_KEY=\n", "\nTYPESAFE_API_KEY=two words\n", 1)
    app_file.write_text(text, encoding="utf-8", newline="\n")
    result = run(checkout, "check")
    assert result.returncode == 1
    start = result.stdout.split("Needed later", 1)[0]
    assert "Still needed before Mothli can start" in start
    oidc = next(line for line in start.splitlines() if "OIDC_CLIENT_SECRET" in line)
    assert "that looks like the command, not the value: copy the value first" in oidc
    typesafe = next(line for line in start.splitlines() if "TYPESAFE_API_KEY" in line)
    assert "one word, with no spaces inside" in typesafe
    assert "mothli &&" not in result.stdout + result.stderr
    assert "two words" not in result.stdout + result.stderr


def test_the_notices_mail_accounts_two_settings_need_each_other(checkout: Path) -> None:
    """ADR 0056: the address is filled in, the key pasted unseen; one without the other stops
    the start, as the app does."""
    assert run(checkout, *ARGS).returncode == 0
    sender = run(checkout, "set", "IDENTITY_MAIL_FROM", stdin="notices@mail.example.org\n")
    assert sender.returncode == 0 and "looks right" in sender.stdout
    blocked = run(checkout, "check")
    first = blocked.stdout.split("Needed later", 1)[0]
    assert blocked.returncode == 1 and "IDENTITY_MAIL_API_KEY" in first
    key = "re_stand_in_notices_" + "k4" * 12
    piped = run(checkout, "set", "IDENTITY_MAIL_API_KEY", stdin=f"{key}\n")
    assert piped.returncode == 0 and "looks right" in piped.stdout
    after = run(checkout, "check")
    assert "IDENTITY_MAIL" not in after.stdout.split("Needed later", 1)[0]
    assert values(checkout / "deploy" / "app.env")["IDENTITY_MAIL_API_KEY"] == key
    assert_no_secret_in(piped.stdout + piped.stderr + after.stdout, checkout, key)


APPLE = {"APPLE_IAP_ISSUER_ID": "11111111-2222-4333-8444-555555555555",
         "APPLE_IAP_KEY_ID": "ABCDE12345",
         "APPLE_IAP_KEY_PATH": "/run/mothli/store-keys/apple-iap.p8",
         "APPLE_BUNDLE_ID": "example.invented.reader",
         "APPLE_PRODUCT_MONTHLY": "invented.reader.monthly",
         "APPLE_PRODUCT_YEARLY": "invented.reader.yearly"}
GOOGLE = {"GOOGLE_PLAY_CREDENTIALS_PATH": "/run/mothli/store-keys/google-play.json",
          "GOOGLE_PLAY_PACKAGE": "example.invented.reader",
          "GOOGLE_PLAY_SUBSCRIPTION": "invented_plan",
          "GOOGLE_PLAY_BASE_MONTHLY": "monthly", "GOOGLE_PLAY_BASE_YEARLY": "yearly"}


def _first_list(checkout: Path) -> tuple[int, str]:
    result = run(checkout, "check")
    return result.returncode, result.stdout.split("Needed later", 1)[0]


def _web_image(tmp_path: Path, checkout: Path, answer: str) -> tuple[Path, Path]:
    """A stand-in ``docker`` that answers the one command the check gives the web's image, as
    ``python -m app.hosted.store_check --keys`` would: ``answer`` is a shell snippet that reads
    the key folder (as the image, which sees what the operator's user may not) and prints the
    lines. Returns its folder, for PATH, and the file that records each call."""
    bin_dir, calls = tmp_path / "bin", tmp_path / "docker-calls"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "docker"
    fake.write_text(f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> '{calls}'
keys='{checkout}/deploy/store-keys'
{answer}
""", encoding="utf-8")
    fake.chmod(0o755)
    return bin_dir, calls


# As the real command answers: ok for a file that is there and not empty, refused otherwise,
# and nothing for a store that is off.
_KEYS_ANSWER = """
status=0
for pair in APPLE_IAP_KEY_PATH:apple-iap.p8 GOOGLE_PLAY_CREDENTIALS_PATH:google-play.json; do
  name=${pair%%:*}; file=${pair#*:}
  grep -q "^$name=" deploy/app.env || continue
  if [ -s "$keys/$file" ]; then echo "ok $name"
  else echo "refused $name: $name is not a readable key file"; status=2; fi
done
echo "noise on stderr: Container web-run Creating" >&2
exit $status
"""


def test_a_store_is_whole_or_off_and_its_key_file_must_be_in_place(checkout: Path,
                                                                    tmp_path: Path) -> None:
    """ADR 0058: as the app checks at startup. One setting of a store without the others stops
    the start, naming each one missing; all of them without a key file the web process can
    use stop it too, naming where the file goes; with the file there, nothing about the store
    is left; and the other store stays off, asked for nothing."""
    assert run(checkout, *ARGS).returncode == 0
    docker, calls = _web_image(tmp_path, checkout, _KEYS_ANSWER)

    def _first_list(checkout: Path) -> tuple[int, str]:
        result = run(checkout, "check", path_first=docker)
        assert "noise" not in result.stdout
        return result.returncode, result.stdout.split("Needed later", 1)[0]

    _code, before = _first_list(checkout)
    assert "APPLE_" not in before and "GOOGLE_PLAY_" not in before     # off: nothing is asked
    assert "APPLE_" not in run(checkout, "check").stdout               # nor listed for later
    assert run(checkout, "set", "APPLE_BUNDLE_ID",
               stdin=APPLE["APPLE_BUNDLE_ID"] + "\n").returncode == 0
    code, first = _first_list(checkout)
    assert code == 1
    listed = {line.split()[0] for line in first.splitlines()[1:] if line.startswith("  ")}
    assert {name for name in listed if name.startswith("APPLE_")} == set(APPLE) - {
        "APPLE_BUNDLE_ID"}
    assert "APPLE_BUNDLE_ID needs it (a store is on with all of its settings, or none)" in first
    assert "GOOGLE_PLAY_" not in first
    assert not calls.exists()            # the web's image is asked about a whole store only
    for name, value in APPLE.items():
        if name != "APPLE_BUNDLE_ID":
            written = run(checkout, "set", name, stdin=value + "\n")
            assert written.returncode == 0 and "looks right" in written.stdout, name
    code, first = _first_list(checkout)
    assert code == 1 and "APPLE_IAP_KEY_PATH" in first
    assert "put the right file at deploy/store-keys/apple-iap.p8" in first
    assert "the web process cannot use its key file" in first
    assert [line for line in first.splitlines() if "APPLE_" in line] == [
        line for line in first.splitlines() if "APPLE_IAP_KEY_PATH" in line]
    # Asked of a one-off web container: no dependency started, no terminal, removed after.
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "compose -f deploy/compose.yaml run --rm --no-deps -T web python -m"
        " app.hosted.store_check --keys"]
    keys = checkout / "deploy" / "store-keys"
    keys.mkdir()
    (keys / "apple-iap.p8").write_text("")                              # empty is not a key
    assert "APPLE_IAP_KEY_PATH" in _first_list(checkout)[1]
    (keys / "apple-iap.p8").write_text("a stand-in, not a key\n")
    assert "APPLE_" not in _first_list(checkout)[1]
    # The other store, the same way, on its own.
    for name, value in GOOGLE.items():
        assert run(checkout, "set", name, stdin=value + "\n").returncode == 0, name
    assert "put the right file at deploy/store-keys/google-play.json" in _first_list(checkout)[1]
    (keys / "google-play.json").write_text("{}\n")
    code, first = _first_list(checkout)
    assert "GOOGLE_PLAY_" not in first and "APPLE_" not in first


def test_the_key_files_are_judged_by_the_web_process_and_never_by_who_runs_the_check(
        checkout: Path, tmp_path: Path) -> None:
    """The break it catches: the runbook gives the key folder to root and the web's group
    alone (mode 750), so the operator's own user cannot see into it, and the check called a
    key that was there missing; and a file that was there but not a key, or not readable by the
    web's user, passed the check and stopped the site at the restart. Only the web's image
    says: its lines are believed, anything else of its answer is not, and no answer at all is
    never a pass."""
    assert run(checkout, *ARGS).returncode == 0
    for name, value in {**APPLE, **GOOGLE}.items():
        assert run(checkout, "set", name, stdin=value + "\n").returncode == 0, name
    keys = checkout / "deploy" / "store-keys"

    def first(answer: str) -> tuple[int, str]:
        docker, _calls = _web_image(tmp_path, checkout, answer)
        result = run(checkout, "check", path_first=docker)
        return result.returncode, result.stdout.split("Needed later", 1)[0]

    # No file the operator can see, and the web reads both: nothing is asked for.
    assert not keys.exists()
    _code, listed = first('echo "ok APPLE_IAP_KEY_PATH"; echo "ok GOOGLE_PLAY_CREDENTIALS_PATH"')
    assert "APPLE_" not in listed and "GOOGLE_PLAY_" not in listed
    # Files the operator can see, and the web cannot use one of them: that one is named, with
    # the web's own reason and nothing else of its answer.
    keys.mkdir()
    (keys / "apple-iap.p8").write_text("a stand-in, not a key\n")
    (keys / "google-play.json").write_text("{}\n")
    code, listed = first(
        'echo "ok APPLE_IAP_KEY_PATH"; echo "something else: `cat $keys/google-play.json`";'
        ' echo "refused GOOGLE_PLAY_CREDENTIALS_PATH: GOOGLE_PLAY_CREDENTIALS_PATH is not a'
        ' service account key file $(echo \\; rm -rf nothing) <b>"; exit 2')
    assert code == 1 and "APPLE_" not in listed
    (line,) = [line for line in listed.splitlines() if "GOOGLE_PLAY_" in line]
    assert "the web process cannot use its key file (GOOGLE_PLAY_CREDENTIALS_PATH is not a" \
           " service account key file" in line
    assert "put the right file at deploy/store-keys/google-play.json" in line
    assert not any(mark in listed for mark in ("something else", "{}", ";", "<b>", "$("))
    # The image answers nothing (docker is not running, the image is not built), or about
    # another store only: never a pass.
    for silent in ("exit 1", "exit 0", 'echo "ok APPLE_IAP_KEY_PATH"',
                   'echo "ok GOOGLE_PLAY_CREDENTIALS_PATH and more"; echo "ok APPLE_IAP_KEY_PATH"'):
        code, listed = first(silent)
        assert code == 1 and "GOOGLE_PLAY_CREDENTIALS_PATH" in listed, silent
        assert "its key file could not be checked: the web's image did not answer" in listed
    # The web's settings do not load (something else in the list is missing): the key is
    # neither passed nor blamed, and the list says what to do first.
    code, listed = first('echo "refused SETTINGS: the settings do not load"; exit 2')
    assert code == 1 and "the web process cannot use" not in listed
    assert listed.count("could not be checked yet: the web's settings do not load") == 2
    # A store that is not whole is not asked about at all.
    docker, calls = _web_image(tmp_path, checkout, "exit 0")
    calls.unlink(missing_ok=True)
    app_env = checkout / "deploy" / "app.env"
    text = app_env.read_text(encoding="utf-8")
    for name in (*APPLE, "GOOGLE_PLAY_PACKAGE"):
        text = re.sub(rf"(?m)^{name}=", f"# {name}=", text)
    app_env.write_text(text, encoding="utf-8")
    result = run(checkout, "check", path_first=docker)
    assert result.returncode == 1 and "GOOGLE_PLAY_PACKAGE" in result.stdout
    assert "key file" not in result.stdout.split("Needed later", 1)[0]
    assert not calls.exists()


def test_test_purchases_are_switched_off_with_one_word(checkout: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    wrong = run(checkout, "set", "STORE_TEST_PURCHASES", stdin="sometimes\n")
    assert wrong.returncode == 1 and "off or on" in wrong.stdout + wrong.stderr
    assert run(checkout, "set", "--replace", "STORE_TEST_PURCHASES",
               stdin="off\n").returncode == 0
    assert values(checkout / "deploy" / "app.env")["STORE_TEST_PURCHASES"] == "off"
    template = (DEPLOY / "app.env.example").read_text(encoding="utf-8")
    assert re.search(r"^# STORE_TEST_PURCHASES=on$", template, re.M)


@pytest.mark.parametrize(("name", "value", "said"), [
    ("APPLE_IAP_KEY_PATH", "/etc/keys/apple.p8", "/run/mothli/store-keys/"),
    ("APPLE_IAP_KEY_PATH", "/run/mothli/store-keys/../app.env", "/run/mothli/store-keys/"),
    ("GOOGLE_PLAY_CREDENTIALS_PATH", "google-play.json", "/run/mothli/store-keys/"),
    ("APPLE_IAP_ISSUER_ID", "not-an-issuer", "issuer ID"),
    ("APPLE_IAP_KEY_ID", "abcde12345", "10 capital letters and digits"),
    ("GOOGLE_PLAY_PACKAGE", "nodots", "package name"),
    ("GOOGLE_PLAY_BASE_MONTHLY", "Monthly Plan", "base plan"),
])
def test_a_store_setting_of_the_wrong_shape_is_named(checkout: Path, name: str, value: str,
                                                     said: str) -> None:
    """The shapes the app refuses at startup (app/config.py), and a key file's path outside
    the one folder the web process is given."""
    assert run(checkout, *ARGS).returncode == 0
    written = run(checkout, "set", name, stdin=value + "\n")
    assert written.returncode == 1 and "does not look right" in written.stdout
    assert said in written.stdout
    code, first = _first_list(checkout)
    assert code == 1 and name in first and "does not look right" in first


def test_the_two_plans_of_a_store_are_two_products(checkout: Path, tmp_path: Path) -> None:
    assert run(checkout, *ARGS).returncode == 0
    docker, _calls = _web_image(tmp_path, checkout, 'echo "ok APPLE_IAP_KEY_PATH"')
    for name, value in {**APPLE, "APPLE_PRODUCT_YEARLY": APPLE["APPLE_PRODUCT_MONTHLY"]}.items():
        assert run(checkout, "set", name, stdin=value + "\n").returncode == 0, name
    result = run(checkout, "check", path_first=docker)
    first = result.stdout.split("Needed later", 1)[0]
    assert result.returncode == 1 and "APPLE_PRODUCT_YEARLY" in first and "two products" in first
    assert "key file" not in first


def test_setup_and_the_app_agree_on_every_store_settings_shape() -> None:
    """The names the script knows are the app's (app/config.py), and the template's lines are
    off: a new deployment has no store until the owner switches one on."""
    from app.config import APPLE_SETTINGS, GOOGLE_SETTINGS

    script = (DEPLOY / "setup.sh").read_text(encoding="utf-8")
    names = re.findall(r'^(APPLE|GOOGLE)_SETTINGS="([^"]+)"', script, re.M)
    assert {kind: tuple(text.split()) for kind, text in names} == {
        "APPLE": APPLE_SETTINGS, "GOOGLE": GOOGLE_SETTINGS}
    assert tuple(APPLE) == APPLE_SETTINGS and tuple(GOOGLE) == GOOGLE_SETTINGS
    template = (DEPLOY / "app.env.example").read_text(encoding="utf-8")
    for name in (*APPLE_SETTINGS, *GOOGLE_SETTINGS):
        assert re.search(rf"^# {name}=", template, re.M), name
        assert not re.search(rf"^{name}=", template, re.M), name


def test_auto_link_on_needs_the_notices_mail_only_with_the_ceremony(checkout: Path) -> None:
    """ADR 0057: as the app checks at startup, AUTO_LINK=on waits for the notices mail account
    only with LINK_CEREMONY=on."""
    assert run(checkout, *ARGS).returncode == 0
    assert run(checkout, "set", "AUTO_LINK", stdin="on\n").returncode == 0
    plain = run(checkout, "check").stdout.split("Needed later", 1)[0]
    assert "IDENTITY_MAIL" not in plain
    wrong = run(checkout, "set", "LINK_CEREMONY", stdin="maybe\n")
    assert "off or on" in wrong.stdout + wrong.stderr
    assert run(checkout, "set", "--replace", "LINK_CEREMONY", stdin="on\n").returncode == 0
    ceremony = run(checkout, "check")
    first = ceremony.stdout.split("Needed later", 1)[0]
    assert ceremony.returncode == 1
    assert "IDENTITY_MAIL_FROM" in first and "IDENTITY_MAIL_API_KEY" in first
    assert "LINK_CEREMONY=on needs it" in first


@pytest.mark.parametrize(("lines", "blocked"), [
    ({}, None),                                                    # the default: google
    ({"SIGN_IN_METHODS": "google,apple,email"}, None),
    ({"SIGN_IN_METHODS": "google", "SIGN_IN_METHODS_EXISTING": "apple",
      "SIGN_IN_PREVIEW_METHODS": "email", "SIGN_IN_STOPPED": "google"}, None),
    ({"SIGN_IN_METHODS": ""}, "SIGN_IN_METHODS"),
    ({"SIGN_IN_METHODS": " , "}, "SIGN_IN_METHODS"),
    ({"SIGN_IN_METHODS": "google,facebook"}, "SIGN_IN_METHODS"),
    ({"SIGN_IN_METHODS": "Google"}, "SIGN_IN_METHODS"),
    ({"SIGN_IN_STOPPED": "fax"}, "SIGN_IN_STOPPED"),
    ({"SIGN_IN_METHODS": "google,apple", "SIGN_IN_METHODS_EXISTING": "apple"},
     "SIGN_IN_METHODS_EXISTING"),
    ({"SIGN_IN_METHODS": "google", "SIGN_IN_PREVIEW_METHODS": "google"},
     "SIGN_IN_PREVIEW_METHODS"),
    ({"SIGN_IN_METHODS_EXISTING": "email", "SIGN_IN_PREVIEW_METHODS": "email"},
     "SIGN_IN_PREVIEW_METHODS"),
])
def test_check_refuses_the_sign_in_methods_the_app_refuses(checkout: Path, tmp_path: Path,
                                                            lines, blocked) -> None:
    """The same combinations app/config.py refuses at startup stop `check` (a method open and
    closed to new readers at once once took the service down while check said ready)."""
    from app.config import Settings

    assert run(checkout, *ARGS).returncode == 0
    app_file = checkout / "deploy" / "app.env"
    text = app_file.read_text(encoding="utf-8")
    for name, value in lines.items():
        text = re.sub(rf"(?m)^#\s*{name}=.*$", f"{name}={value}", text, count=1)
    app_file.write_text(text, encoding="utf-8", newline="\n")
    first = run(checkout, "check").stdout.split("Needed later", 1)[0]
    sign_in = [line for line in first.splitlines() if "SIGN_IN" in line]
    # The app's own startup rule agrees with check, case by case.
    values = {name.lower(): value for name, value in lines.items()}
    try:
        Settings.model_construct(**values)._check_sign_in_methods()
        refused = False
    except ValueError:
        refused = True
    assert refused == (blocked is not None)
    if blocked is None:
        assert sign_in == []
    else:
        assert any(line.lstrip().startswith(blocked) or f" {blocked}" in line
                   for line in sign_in), first
