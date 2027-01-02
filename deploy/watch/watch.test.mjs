// The watcher's decisions, run with Node's own test runner: `node --test deploy/watch/watch.test.mjs`.
import assert from "node:assert/strict";
import { test } from "node:test";

import watch, {
  cleanReason,
  decideHealth,
  decideReport,
  decideSilence,
  howLong,
  judgeHealth,
  parseReportPath,
  tokenMatches,
} from "./watch.mjs";

const MIN = 60 * 1000;
const HOUR = 60 * MIN;
const T0 = Date.UTC(2026, 10, 24, 3, 0);
const SITE = "https://site.example";
const TOKEN = "a".repeat(64);

// ---- The site ------------------------------------------------------------------------------------

function runHealth(checks) {
  let state = null;
  const mails = [];
  checks.forEach((check, i) => {
    const d = decideHealth(state, check, T0 + i * 5 * MIN, SITE);
    if (!d) return;
    if (d.mail) mails.push(d.mail);
    state = d.next;
  });
  return { state, mails };
}

const UP = { ready: true };
const DOWN = { ready: false, problem: "it answered with code 503" };

test("the site: quiet until it has answered ready once", () => {
  const { mails, state } = runHealth([DOWN, DOWN, DOWN]);
  assert.equal(mails.length, 0);
  assert.equal(state, null);
});

test("the site: one blip is not an email; two downs in a row are one email; back is one", () => {
  assert.equal(runHealth([UP, DOWN, UP]).mails.length, 0);
  const { mails } = runHealth([UP, DOWN, DOWN, DOWN, DOWN, DOWN, UP, UP]);
  assert.deepEqual(mails.map((m) => m.subject), [
    "Mothli: the site is not answering",
    "Mothli: the site is back",
  ]);
  assert.match(mails[0].text, /since 2026-11-24 03:05 UTC \(5 minutes ago\)/);
  assert.match(mails[0].text, /curl https:\/\/site\.example\/api\/health\/ready/);
  assert.match(mails[0].text, /code 503/);
  assert.match(mails[1].text, /from 2026-11-24 03:05 UTC \(25 minutes ago\)/);
});

test("the site: nothing is written while nothing changes", () => {
  const { state } = runHealth([UP]);
  assert.equal(decideHealth(state, UP, T0 + HOUR, SITE), null);
});

test("the site: a lost down email is tried again on the next check", () => {
  const { state } = runHealth([UP, DOWN]);
  const second = decideHealth(state, DOWN, T0 + 10 * MIN, SITE);
  assert.ok(second.mail);
  assert.equal(second.unsent.mailed, false);
  assert.ok(decideHealth(second.unsent, DOWN, T0 + 15 * MIN, SITE).mail);
});

test("the site: what counts as ready", () => {
  assert.deepEqual(judgeHealth(200, '{"status":"ready"}'), { ready: true });
  assert.equal(judgeHealth(200, '{"status":"not_ready"}').ready, false);
  assert.equal(judgeHealth(200, "<html>").ready, false);
  assert.equal(judgeHealth(503, '{"status":"ready"}').problem, "it answered with code 503");
});

// ---- Reports -------------------------------------------------------------------------------------

test("a failure emails at once, then at most every 6 hours, then once when it works again", () => {
  let state = decideReport("polar-check", null, "ok", "", T0).next;
  const mails = [];
  for (let h = 1; h <= 8; h += 1) {
    const d = decideReport("polar-check", state, "fail", "checked 3, changed 0, failed 1", T0 + h * HOUR);
    if (d.mail) mails.push(d.mail);
    state = d.next;
  }
  assert.equal(mails.length, 2); // hours 1 and 7
  assert.equal(mails[0].subject, "Mothli: the hourly Polar check failed");
  assert.match(mails[0].text, /tail -n 5 deploy\/backups\/polar-check\.log/);
  assert.match(mails[1].text, /failing since 2026-11-24 04:00 UTC \(6 hours ago\)/);
  const back = decideReport("polar-check", state, "ok", "", T0 + 9 * HOUR);
  assert.equal(back.mail.subject, "Mothli: the hourly Polar check works again");
  assert.equal(decideReport("polar-check", back.next, "ok", "", T0 + 10 * HOUR).mail, null);
});

test("a failed backup says what the log said and the command to look", () => {
  const d = decideReport("backup", null, "fail", "BACKUP FAILED while uploading to R2: ...", T0);
  assert.equal(d.mail.subject, "Mothli: last night's backup failed");
  assert.match(d.mail.text, /What it said: BACKUP FAILED while uploading to R2/);
  assert.match(d.mail.text, /tail -n 4 deploy\/backups\/backup\.log/);
  assert.match(d.mail.text, /step 4\.2/);
  assert.equal(d.unsent.failMailedAt, null); // a lost email is tried with the next failure
});

test("a failed check of the app stores says its count line and where to look", () => {
  const d = decideReport("store-check", null, "fail",
    "the app stores check: checked 4, changed 1, failed 2", T0);
  assert.equal(d.mail.subject, "Mothli: the hourly check of the app stores failed");
  assert.match(d.mail.text, /What it said: the app stores check: checked 4, changed 1, failed 2/);
  assert.match(d.mail.text, /tail -n 5 deploy\/backups\/store-check\.log/);
  assert.match(d.mail.text, /step 4m/);
  const back = decideReport("store-check", d.next, "ok", "", T0 + HOUR);
  assert.equal(back.mail.subject, "Mothli: the hourly check of the app stores works again");
});

test("the AI not answering is said in the subject, with the account that does not", () => {
  const { mail } = decideReport("ai-check", null, "fail",
    "writer (openai-compatible): no credit left; checker (typesafe): answers", T0);
  assert.equal(mail.subject, "Mothli: the AI is not answering");
  assert.match(mail.text, /What it said: writer \(openai-compatible\): no credit left/);
  assert.match(mail.text, /tail -n 5 deploy\/backups\/ai-check\.log/);
  assert.match(mail.text, /at most every 6 hours while it keeps failing, sooner if/);
});

test("an AI account that stops is emailed at once, whatever was emailed just before", () => {
  let state = null;
  const mailed = ["it stopped with exit status 1",
    "writer (openai-compatible): no credit left; checker (typesafe): answers",
    "writer (openai-compatible): no usable answer (service); checker (typesafe): answers",
    "writer (openai-compatible): no credit left; checker (typesafe): no credit left",
  ].map((reason, n) => {
    const d = decideReport("ai-check", state, "fail", reason, T0 + n * HOUR);
    state = d.next;
    return Boolean(d.mail);
  });
  assert.deepEqual(mailed, [true, true, false, true]);
});

test("server errors email at once, and again at once for a kind of error not yet named", () => {
  const first = decideReport("server-errors", null, "fail",
    "server errors: 412 in the last hour (psycopg.OperationalError 409, KeyError 3)", T0);
  assert.equal(first.mail.subject, "Mothli: requests are failing on the server");
  assert.match(first.mail.text, /What it said: server errors: 412 in the last hour/);
  assert.match(first.mail.text, /logs --since 60m web \| grep server-error \| tail -n 20/);
  assert.match(first.mail.text, /step 6a, "When requests are failing"/);
  const same = decideReport("server-errors", first.next, "fail",
    "server errors: 500 in the last hour (psycopg.OperationalError 497, KeyError 3)", T0 + 10 * 60000);
  assert.equal(same.mail, null);
  const other = decideReport("server-errors", same.next, "fail",
    "server errors: 501 in the last hour (psycopg.OperationalError 497, ValueError 4)",
    T0 + 20 * 60000);
  assert.equal(other.mail.subject, "Mothli: requests are failing on the server");
  // The line holds four kinds at most, so one can leave it and come back: KeyError, which the
  // first email named and the second did not, is not new.
  const back = decideReport("server-errors", other.next, "fail",
    "server errors: 502 in the last hour (psycopg.OperationalError 497, KeyError 4)", T0 + 30 * 60000);
  assert.equal(back.mail, null);
  const clean = decideReport("server-errors", back.next, "ok", "", T0 + 2 * HOUR);
  assert.equal(clean.mail.subject, "Mothli: the check for server errors works again");
});

test("stopped books email when another book stops, otherwise once a week", () => {
  const [a, b] = ["0f3c2a10-1111-4222-8333-444455556666", "7be1d902-1111-4222-8333-444455556666"];
  let state = null;
  const mailed = [];
  const day = (n, reason, lost = false) => {
    const d = decideReport("stopped-books", state, "fail", reason, T0 + n * 24 * HOUR);
    if (d.mail) mailed.push(n);
    state = lost ? d.unsent : d.next;
    return d.mail;
  };
  const mail = day(0, `stopped books: 1 (${a})`);
  assert.equal(mail.subject, "Mothli: a book's story notes have stopped");
  assert.match(mail.text, /every 7 days while it keeps failing, sooner if it names something new, and/);
  day(1, "it stopped with exit status 1");
  for (let n = 2; n <= 7; n += 1) day(n, `stopped books: 1 (${a})`);
  day(8, `stopped books: 2 (${b}, ${a})`, true); // this email is lost: the next day tries again
  day(9, `stopped books: 2 (${b}, ${a})`);
  day(10, `stopped books: 1 (${b})`);
  assert.deepEqual(mailed, [0, 7, 8, 9]);
});

test("a check that could not look says it failed, not what it looks for", () => {
  for (const [job, subject] of [["ai-check", "Mothli: the AI check failed"],
    ["stopped-books", "Mothli: the stopped-books check failed"]]) {
    const { mail } = decideReport(job, null, "fail", "it stopped with exit status 1", T0);
    assert.equal(mail.subject, subject);
  }
});

test("an account held for Polar is named in the subject", () => {
  const d = decideReport("purge", null, "fail", "an account is waiting on Polar", T0);
  assert.equal(d.mail.subject, "Mothli: a deleted account is waiting on Polar");
});

// ---- Silence -------------------------------------------------------------------------------------

test("a job that never said ok is never quiet", () => {
  assert.equal(decideSilence("backup", null, T0 + 100 * HOUR), null);
  const failedOnly = decideReport("backup", null, "fail", "", T0).next;
  assert.equal(decideSilence("backup", failedOnly, T0 + 100 * HOUR), null);
});

test("quiet jobs: 26 hours for backup and purge, 3 for the Polar check, once a day", () => {
  const backup = decideReport("backup", null, "ok", "", T0).next;
  assert.equal(decideSilence("backup", backup, T0 + 25 * HOUR), null);
  const first = decideSilence("backup", backup, T0 + 26 * HOUR);
  assert.equal(first.mail.subject, "Mothli: no word from the nightly backup for 26 hours");
  assert.match(first.mail.text, /crontab -l/);
  assert.equal(decideSilence("backup", first.next, T0 + 49 * HOUR), null);
  assert.ok(decideSilence("backup", first.next, T0 + 50 * HOUR).mail);

  const purge = decideReport("purge", null, "ok", "", T0).next;
  assert.equal(decideSilence("purge", purge, T0 + 25 * HOUR), null);
  assert.ok(decideSilence("purge", purge, T0 + 26 * HOUR));

  const polar = decideReport("polar-check", null, "ok", "", T0).next;
  assert.equal(decideSilence("polar-check", polar, T0 + 2 * HOUR), null);
  assert.ok(decideSilence("polar-check", polar, T0 + 3 * HOUR));

  const sweep = decideReport("sweep-pending", null, "ok", "", T0).next;
  assert.equal(decideSilence("sweep-pending", sweep, T0 + 2 * HOUR), null);
  const quiet = decideSilence("sweep-pending", sweep, T0 + 3 * HOUR).mail;
  assert.equal(quiet.subject, "Mothli: no word from the hourly sweep of unaccepted links for 3 hours");
  assert.match(quiet.text, /tail -n 5 deploy\/backups\/sweep-pending\.log/);

  const mail = decideReport("notice-mail", null, "ok", "", T0).next;
  assert.equal(decideSilence("notice-mail", mail, T0 + 59 * 60 * 1000), null);
  assert.ok(decideSilence("notice-mail", mail, T0 + HOUR));

  const stores = decideReport("store-check", null, "ok", "", T0).next;
  assert.equal(decideSilence("store-check", stores, T0 + 2 * HOUR), null);
  const still = decideSilence("store-check", stores, T0 + 3 * HOUR).mail;
  assert.equal(still.subject, "Mothli: no word from the hourly check of the app stores for 3 hours");
  assert.match(still.text, /tail -n 5 deploy\/backups\/store-check\.log/);

  const again = decideReport("backup", first.next, "ok", "", T0 + 30 * HOUR);
  assert.equal(again.mail.subject, "Mothli: the nightly backup reported again");
  assert.equal(decideSilence("backup", again.next, T0 + 31 * HOUR), null);
});

// ---- Small parts ---------------------------------------------------------------------------------

test("the token: only the exact token, and never a short one", async () => {
  assert.equal(await tokenMatches(TOKEN, TOKEN), true);
  assert.equal(await tokenMatches(`${TOKEN}x`, TOKEN), false);
  assert.equal(await tokenMatches("", TOKEN), false);
  assert.equal(await tokenMatches("short", "short"), false);
  assert.equal(await tokenMatches("", undefined), false);
});

test("report paths, reasons and times", () => {
  assert.deepEqual(parseReportPath("POST", "/report/backup/fail"), { job: "backup", outcome: "fail" });
  assert.equal(parseReportPath("GET", "/report/backup/ok"), null);
  assert.equal(parseReportPath("POST", "/report/other/ok"), null);
  assert.equal(parseReportPath("POST", "/report/backup/maybe"), null);
  assert.equal(parseReportPath("POST", "/report/constructor/ok"), null);
  assert.equal(cleanReason("one\nline\u0000 é"), "one line");
  assert.equal(cleanReason("x".repeat(1000)).length, 300);
  assert.equal(howLong(5 * MIN), "5 minutes");
  assert.equal(howLong(HOUR + MIN), "1 hour 1 minute");
  assert.equal(howLong(3 * 24 * HOUR), "3 days");
});

// ---- The Worker itself, with stand-ins for KV and email --------------------------------------------

function fakeEnv(extra = {}) {
  const store = new Map();
  const sent = [];
  let writes = 0;
  return {
    store,
    sent,
    writes: () => writes,
    env: {
      WATCH_TOKEN: TOKEN,
      SITE_URL: SITE,
      MAIL_FROM: "watch@site.example",
      MAIL_TO: "owner@site.example",
      STATE: {
        get: async (key) => (store.has(key) ? JSON.parse(store.get(key)) : null),
        put: async (key, value) => { writes += 1; store.set(key, value); },
      },
      EMAIL: { send: async (message) => { sent.push(message); return { messageId: "1" }; } },
      ...extra,
    },
  };
}

const post = (path, token, body = "") => new Request(`https://watch.example${path}`, {
  method: "POST",
  headers: token ? { Authorization: `Bearer ${token}` } : {},
  body,
});

test("the Worker answers 404 with nothing to everything but a report with the token", async () => {
  const { env, sent, writes } = fakeEnv();
  for (const request of [
    new Request("https://watch.example/"),
    post("/report/backup/fail", null),
    post("/report/backup/fail", "b".repeat(64)),
    post("/report/nope/fail", TOKEN),
  ]) {
    const response = await watch.fetch(request, env);
    assert.equal(response.status, 404);
    assert.equal(await response.text(), "");
  }
  assert.equal(sent.length, 0);
  assert.equal(writes(), 0);
});

test("the Worker records a report, emails a failure, and stays quiet for a job switched off", async () => {
  const { env, sent, store } = fakeEnv({ JOBS_OFF: "polar-check" });
  assert.equal((await watch.fetch(post("/report/backup/fail", TOKEN, "BACKUP FAILED while x"), env)).status, 204);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].to, "owner@site.example");
  assert.equal(sent[0].from, "watch@site.example");
  assert.ok(store.has("job:backup"));
  assert.equal((await watch.fetch(post("/report/polar-check/fail", TOKEN), env)).status, 204);
  assert.equal(sent.length, 1);
  assert.ok(!store.has("job:polar-check"));
});

test("the Worker's cron run: down twice is one email, and a lost email does not stop the run", async (t) => {
  const { env, sent, writes } = fakeEnv();
  const answers = [[200, '{"status":"ready"}'], [503, "{}"], [503, "{}"], [503, "{}"]];
  t.mock.method(globalThis, "fetch", async () => {
    const [status, body] = answers.shift();
    return new Response(body, { status });
  });
  for (let i = 0; i < 4; i += 1) {
    await watch.scheduled({ scheduledTime: T0 + i * 5 * MIN }, env);
  }
  assert.equal(sent.length, 1);
  assert.equal(sent[0].subject, "Mothli: the site is not answering");
  assert.equal(writes(), 4); // ready once, then each changed down count

  const failing = fakeEnv();
  failing.env.EMAIL.send = async () => { throw Object.assign(new Error("no"), { code: "E_X" }); };
  t.mock.method(console, "error", () => {});
  const report = await watch.fetch(post("/report/backup/fail", TOKEN), failing.env);
  assert.equal(report.status, 204);
  assert.equal(JSON.parse(failing.store.get("job:backup")).failMailedAt, null);
});
