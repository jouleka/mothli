"""deploy/report.sh: runs a scheduled job unchanged and tells the watcher ok or fail."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.hosted.test_deploy_setup import BASH  # a real bash, never Windows' WSL launcher

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"
CURL = shutil.which("curl")
TOKEN = "test-token-" + "0" * 40  # a stand-in, never a real one

pytestmark = pytest.mark.skipif(not BASH or not CURL, reason="needs bash and curl")


class Watcher:
    """A stand-in for the Worker: records each report and answers 204."""

    def __init__(self) -> None:
        self.reports: list[dict] = []
        reports = self.reports

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the http.server name
                length = int(self.headers.get("Content-Length") or 0)
                reports.append({"path": self.path,
                                "auth": self.headers.get("Authorization"),
                                "body": self.rfile.read(length).decode()})
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def watcher():
    w = Watcher()
    yield w
    w.close()


def setup(tmp_path: Path, url: str, token: str = TOKEN) -> Path:
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    script = deploy / "report.sh"
    script.write_bytes((DEPLOY / "report.sh").read_bytes())
    (deploy / ".env").write_text(
        "OTHER_SETTING_NOT_FOR_JOBS=kept-out\n"
        f"MOTHLI_WATCH_URL={url}\n"
        f'MOTHLI_WATCH_TOKEN="{token}"\n', encoding="utf-8")
    return script


def run(script: Path, job: str, command: str) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, script.as_posix(), job, "--", BASH, "-c", command],
                          capture_output=True, text=True, timeout=60, check=False)


def test_ok_passes_output_and_status_through_and_reports_ok(tmp_path, watcher):
    script = setup(tmp_path, watcher.url)
    done = run(script, "polar-check",
               "echo 'checked 2, changed 0, failed 0'; echo note >&2; env")
    assert done.returncode == 0
    assert done.stdout.startswith("checked 2, changed 0, failed 0\n")
    assert done.stderr == "note\n"
    assert "kept-out" not in done.stdout  # deploy/.env is not loaded into the job
    assert watcher.reports == [
        {"path": "/report/polar-check/ok", "auth": f"Bearer {TOKEN}", "body": ""}]


def test_a_failed_backup_reports_its_own_words(tmp_path, watcher):
    script = setup(tmp_path, watcher.url)
    done = run(script, "backup",
               "echo '2026-11-24T03:00:00Z backup started'; "
               "echo '2026-11-24T03:00:09Z BACKUP FAILED while uploading to R2: kept' >&2; exit 1")
    assert done.returncode == 1
    assert "BACKUP FAILED while uploading to R2" in done.stderr
    assert watcher.reports[0]["path"] == "/report/backup/fail"
    assert watcher.reports[0]["body"] == "BACKUP FAILED while uploading to R2: kept"


def test_the_sweep_reports_ok_and_its_own_refusal(tmp_path, watcher):
    """ADR 0055: the hourly sweep of unaccepted links is a job the watcher knows."""
    script = setup(tmp_path, watcher.url)
    assert run(script, "sweep-pending", "echo 'removed 1, pruned 0'").returncode == 0
    failed = run(script, "sweep-pending",
                 "echo \"refused: the identity_ops role's privileges are not exactly its "
                 "reviewed list\" >&2; exit 2")
    assert failed.returncode == 2
    assert [report["path"] for report in watcher.reports] == [
        "/report/sweep-pending/ok", "/report/sweep-pending/fail"]
    assert watcher.reports[1]["body"] == (
        "the sweep of unaccepted links: refused: the identity_ops role")


def test_the_notice_email_reports_its_count_line(tmp_path, watcher):
    """ADR 0056: the notice email's failure says how many, never who."""
    script = setup(tmp_path, watcher.url)
    failed = run(script, "notice-mail", "echo 'mailed 0, waiting 0, failed 2'; exit 1")
    assert failed.returncode == 1
    assert watcher.reports == [{"path": "/report/notice-mail/fail", "auth": f"Bearer {TOKEN}",
                                "body": "the notice email: mailed 0, waiting 0, failed 2"}]


def test_the_check_of_the_app_stores_reports_its_count_line_or_the_setting_refused(tmp_path,
                                                                                   watcher):
    """ADR 0058: a failed check of the stores says how many, or which setting's key file could
    not be used; never a reader, a purchase or a token."""
    script = setup(tmp_path, watcher.url)
    failed = run(script, "store-check", "echo 'checked 4, changed 1, failed 2'; exit 1")
    assert failed.returncode == 1
    refused = run(script, "store-check",
                  "echo 'refused: APPLE_IAP_KEY_PATH is not a readable .p8 key file' >&2; exit 2")
    assert refused.returncode == 2
    quiet = run(script, "store-check",
                "echo 'checked 0, changed 0, failed 0 (no store is switched on)'")
    assert quiet.returncode == 0
    assert watcher.reports == [
        {"path": "/report/store-check/fail", "auth": f"Bearer {TOKEN}",
         "body": "the app stores check: checked 4, changed 1, failed 2"},
        {"path": "/report/store-check/fail", "auth": f"Bearer {TOKEN}",
         "body": "the app stores check: refused: APPLE_IAP_KEY_PATH is not a readable .p8 key "
                 "file"},
        {"path": "/report/store-check/ok", "auth": f"Bearer {TOKEN}", "body": ""}]


def test_the_ai_check_the_stopped_books_and_the_server_errors_report_their_one_line(tmp_path,
                                                                                    watcher):
    script = setup(tmp_path, watcher.url)
    lines = {"ai-check": "writer (openai-compatible): no credit left; checker (typesafe): answers",
             "stopped-books": "stopped books: 1 (0f3c)",
             "server-errors": "server errors: 3 in the last hour (KeyError 3)"}
    for job, line in lines.items():
        assert run(script, job, f"echo '{line}'; exit 1").returncode == 1
    assert run(script, "ai-check", "echo 'refused: hosted mode requires JEV_ENABLED' >&2; exit 2"
               ).returncode == 2
    assert [(report["path"], report["body"]) for report in watcher.reports] == [
        ("/report/ai-check/fail", lines["ai-check"]),
        ("/report/stopped-books/fail", lines["stopped-books"]),
        ("/report/server-errors/fail", lines["server-errors"]),
        ("/report/ai-check/fail", "refused: hosted mode requires JEV_ENABLED")]


def test_the_server_errors_check_counts_the_web_servers_lines_by_kind(tmp_path):
    """deploy/server-errors.sh with a stand-in for ``docker compose``: it counts the lines the
    web server wrote (app/main.py, _ServerErrors) and nothing else in the log."""
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    script = deploy / "server-errors.sh"
    script.write_bytes((DEPLOY / "server-errors.sh").read_bytes())
    log, compose = tmp_path / "web.log", tmp_path / "compose.sh"
    compose.write_text(f'[ "$*" = "logs --no-log-prefix --since 60m web" ] && cat \'{log.as_posix()}\'\n',
                       encoding="utf-8")

    def check() -> tuple[int, str]:
        done = subprocess.run([BASH, script.as_posix()], capture_output=True, text=True,
                              timeout=60, check=False,
                              env={**os.environ, "MOTHLI_COMPOSE": f"{BASH} {compose.as_posix()}"})
        return done.returncode, done.stdout

    def line(error: str) -> str:
        return json.dumps({"event": "server-error", "error": error, "route": "/api/books"})

    log.write_text("INFO:     Started server process [1]\nKeyError: 'server-error'\n",
                   encoding="utf-8")
    assert check() == (0, "server errors: 0 in the last hour\n")
    log.write_text("\n".join([line("KeyError"), "ERROR:    Exception in ASGI application",
                              *[line("psycopg.OperationalError")] * 3, line("KeyError"),
                              *[line(f"app.Kind{n}") for n in range(3)]]) + "\n",
                   encoding="utf-8")
    assert check() == (1, "server errors: 8 in the last hour (psycopg.OperationalError 3, "
                          "KeyError 2, app.Kind0 1, app.Kind1 1)\n")
    log.unlink()  # the log cannot be read: the check fails and says no count
    code, said = check()
    assert code != 0 and "server errors" not in said


def test_a_held_account_is_a_failure_that_names_polar(tmp_path, watcher):
    script = setup(tmp_path, watcher.url)
    done = run(script, "purge",
               "echo 'erased 0, unfinished 0, held 1, waiting 3; editions erased 0, "
               "unfinished 0, waiting 0'; exit 1")
    assert done.returncode == 1
    assert watcher.reports[0]["path"] == "/report/purge/fail"
    assert "waiting on Polar" in watcher.reports[0]["body"]


def test_other_failures_give_the_exit_status(tmp_path, watcher):
    script = setup(tmp_path, watcher.url)
    done = run(script, "purge", "printf 'odd\\001line\\n'; exit 7")
    assert done.returncode == 7
    assert done.stdout == "odd\x01line\n"  # output passes through untouched
    assert watcher.reports[0]["body"] == "it stopped with exit status 7"


def test_an_unreachable_watcher_never_fails_the_job_or_shows_the_token(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    script = setup(tmp_path, f"http://127.0.0.1:{closed}")
    for command, status in (("echo fine", 0), ("echo bad; exit 4", 4)):
        done = run(script, "backup", command)
        assert done.returncode == status
        assert "could not tell the watcher" in done.stderr
        assert TOKEN not in done.stdout + done.stderr


def test_no_settings_means_no_report(tmp_path, watcher):
    script = setup(tmp_path, "", token="")
    done = run(script, "backup", "echo fine")
    assert (done.returncode, done.stdout, done.stderr) == (0, "fine\n", "")
    assert watcher.reports == []


def test_a_wrong_call_is_refused(tmp_path, watcher):
    script = setup(tmp_path, watcher.url)
    done = run(script, "nightly", "echo never")
    assert done.returncode == 2
    assert "never" not in done.stdout
    assert watcher.reports == []
