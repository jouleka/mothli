#!/usr/bin/env python3
"""Send Mothli's daily totals to the owner's own dashboard (runbook step 6c; decision D58).

Totals only: how many, per UTC day. No account, address, name, book title or word a reader wrote
leaves the server. The shared library and the demo reader are not counted. Each run resends the
last ten days, so a day's numbers settle as it ends.

Run from the checkout, like the other scheduled jobs:   python3 deploy/totals.py
Reads MOTHLI_TOTALS_URL and MOTHLI_TOTALS_TOKEN from deploy/.env (only those two lines). While
either is missing or empty it does nothing.
"""
import json
import os
import subprocess
import urllib.request
from pathlib import Path

DAYS = 10
CLIENTS = ("web", "ios", "android")
COMPOSE = os.environ.get("MOTHLI_COMPOSE", "docker compose -f deploy/compose.yaml").split()

# Each reader who has read a chapter, once: the first day one was finished. Finished is most of its
# text read here, not marked as read. Under 1,000 characters is usually a dedication or a title page.
# Only the last time a chapter was read is stored, so reading it again can move the day.
FIRST_CHAPTERS = (
    "(SELECT owner_id, min(read_at) AS finished_at FROM ("
    "SELECT r.owner_id, max(r.updated_at) AS read_at FROM read_ranges r "
    "JOIN book_search_documents c ON (c.owner_id, c.book_id, c.book_incarnation, c.ordinal) "
    "= (r.owner_id, r.book_id, r.book_incarnation, r.atom) "
    "WHERE r.source = 'read' AND c.char_end - c.char_start >= 1000 "
    "GROUP BY r.owner_id, r.book_id, r.book_incarnation, r.atom, c.char_start, c.char_end "
    "HAVING sum(r.end_offset - r.start_offset) >= 0.8 * (c.char_end - c.char_start)"
    ") finished GROUP BY owner_id)")

# What is counted per day: (source name, table, its time column, the column holding the reader or
# None for every row, what to count, an extra condition, a column to split by).
FACTS = [
    ("accounts", "users", "created_at", "id", "count(*)", "", ""),
    ("deleted", "users", "deleted_at", "id", "count(*)", "", ""),
    ("sign-ins", "sessions", "created_at", "owner_id", "count(*)", "", "client_kind"),
    ("consents", "ai_consents", "decided_at", "owner_id", "count(*)", "decision = 'granted'", ""),
    ("books", "books", "created_at", "owner_id", "count(*)", "", ""),
    ("uploads", "books", "created_at", "owner_id", "count(*)", "source_kind = 'upload'", ""),
    ("adders", "books", "created_at", "owner_id", "count(DISTINCT t.owner_id)", "", ""),
    ("removed", "books", "deleted_at", "owner_id", "count(*)", "", ""),
    ("first-chapters", FIRST_CHAPTERS, "finished_at", "owner_id", "count(*)", "", ""),
    ("free-looks", "reader_tastes", "started_at", "owner_id", "count(*)", "", ""),
    ("chapters", "audit_events", "occurred_at", "owner_id", "count(*)",
     "action = 'memory.publish'", ""),
    ("messages", "conversation_turns", "created_at", "owner_id", "count(*)", "role = 'user'", ""),
    ("talkers", "conversation_turns", "created_at", "owner_id", "count(DISTINCT t.owner_id)",
     "role = 'user'", ""),
    ("marks", "highlights", "created_at", "owner_id", "count(*)", "", ""),
    ("marks", "bookmarks", "created_at", "owner_id", "count(*)", "", ""),
    ("marks", "annotations", "created_at", "owner_id", "count(*)", "", ""),
    ("checkouts", "polar_checkouts", "created_at", "owner_id", "count(*)", "", ""),
    ("paid-web", "reader_plans", "first_paid_at", "owner_id", "count(*)", "", ""),
    ("paid-apps", "plan_subscriptions", "first_paid_at", "owner_id", "count(*)",
     "environment = 'production'", ""),
    ("failed", "audit_events", "occurred_at", None, "count(*)", "action = 'job.fail'", ""),
]
# Tables that keep only the latest time per row, so they can say who was here today and no more.
TODAY = [
    ("active", "sessions", "last_seen_at", ""),
    ("active-on", "sessions", "last_seen_at", "client_kind"),
    ("reading", "reading_state", "last_opened_at", ""),
]

# (section, row name, kind, source name or names, one row per kind of client). The dashboard
# keeps one number per day, name and client, so a name is used once.
ROWS = [
    # The dashboard shows this first section as large cards; the rest as a table.
    ("At a glance", "Readers active", "today", "active", False),
    ("At a glance", "Sign-ups", "fact", "accounts", False),
    ("At a glance", "Books added", "fact", "books", False),
    ("At a glance", "Finished a first chapter", "fact", "first-chapters", False),
    ("At a glance", "Took the free look", "fact", "free-looks", False),
    ("At a glance", "Messages to Mothli", "fact", "messages", False),
    ("At a glance", "Checkouts started", "fact", "checkouts", False),
    ("At a glance", "Plans paid", "fact", ("paid-web", "paid-apps"), False),
    ("People", "New accounts", "fact", "accounts", False),
    ("People", "Sign-ins", "fact", "sign-ins", True),
    ("People", "Readers active on", "today", "active-on", True),
    ("People", "Readers who opened a book", "today", "reading", False),
    ("People", "Agreed to the AI notice", "fact", "consents", False),
    ("People", "Accounts deleted", "fact", "deleted", False),
    ("Books", "Books put on a shelf", "fact", "books", False),
    ("Books", "Of those, uploaded", "fact", "uploads", False),
    ("Books", "Readers who added a book", "fact", "adders", False),
    ("Books", "Books removed", "fact", "removed", False),
    ("Books", "Readers who finished a first chapter", "fact", "first-chapters", False),
    ("Books", "Chapters Mothli remembered", "fact", "chapters", False),
    ("Companion", "Readers who took the free look", "fact", "free-looks", False),
    ("Companion", "Messages from readers", "fact", "messages", False),
    ("Companion", "Readers who talked", "fact", "talkers", False),
    ("Companion", "Highlights, bookmarks and notes", "fact", "marks", False),
    ("Money", "Plan checkouts started", "fact", "checkouts", False),
    ("Money", "Plans paid on the web", "fact", "paid-web", False),
    ("Money", "Plans paid in the apps", "fact", "paid-apps", False),
    ("Money", "AI cost (USD)", "fact", "cost", False),
    ("Trouble", "Background jobs failed", "fact", "failed", False),
]


def query(days=DAYS):
    """One line per day, then one line per number: kind|day|name|client|value."""
    utc_today = "(now() AT TIME ZONE 'utc')::date"
    parts = []
    for name, table, column, owner, count, extra, split in FACTS:
        where = [f"t.{column} >= span.first"]
        if owner:
            where.append(f"t.{owner} IN (SELECT id FROM people)")
        if extra:
            where.append(f"t.{extra}")
        parts.append(
            f"SELECT 'fact', (t.{column} AT TIME ZONE 'utc')::date::text, '{name}', "
            f"{'t.' + split if split else chr(39) * 2}, ({count})::text FROM {table} t, span "
            f"WHERE {' AND '.join(where)} GROUP BY 2, 4")
    for name, table, column, split in TODAY:
        parts.append(
            f"SELECT 'today', span.last::text, '{name}', "
            f"{'t.' + split if split else chr(39) * 2}, count(DISTINCT t.owner_id)::text "
            f"FROM {table} t, span WHERE t.owner_id IN (SELECT id FROM people) "
            f"AND (t.{column} AT TIME ZONE 'utc')::date = span.last GROUP BY 2, 4")
    parts.append("SELECT 'fact', day::text, 'cost', '', round(settled_usd::numeric, 2)::text "
                 "FROM platform_spend_days, span WHERE day >= span.first")
    return (
        f"SELECT generate_series({utc_today} - {days - 1}, {utc_today}, interval '1 day')::date;\n"
        f"WITH span AS (SELECT {utc_today} - {days - 1} AS first, {utc_today} AS last),\n"
        # A person: an account with a way of signing in that is not Mothli's own (the demo reader).
        "people AS (SELECT u.id FROM users u WHERE EXISTS (SELECT 1 FROM external_identities e "
        "WHERE e.owner_id = u.id AND e.issuer NOT LIKE 'urn:mothli:%'))\n"
        + "\nUNION ALL ".join(parts) + ";\n")


def metrics(lines, days):
    """The dashboard's rows for these days. A day nothing happened on is 0."""
    found = {}
    for line in lines:
        kind, day, name, client, value = line.split("|")
        found[kind, day, name, client] = found.get((kind, day, name, client), 0) + float(value)
    result = []
    position = 0
    for section, name, kind, source, split in ROWS:
        sources = source if isinstance(source, tuple) else (source,)
        for segment in CLIENTS if split else ("",):
            position += 1
            # "today" numbers come from a latest-time column: an earlier day's is no longer known,
            # so the dashboard keeps what it was last sent for that day.
            for day in days[-1:] if kind == "today" else days:
                total = sum(found.get((kind, day, item, segment), 0) for item in sources)
                result.append({"day": day, "section": section, "name": name, "segment": segment,
                               "value": round(total, 2), "position": position})
    return result


def setting(text, name):
    """The last NAME=value line of deploy/.env, without quotes or spaces. Nothing else is read."""
    value = ""
    for line in text.splitlines():
        key, found, rest = line.partition("=")
        if found and key.strip() == name:
            value = rest.strip().strip("'\"")
    return value


def main():
    env = Path("deploy/.env")
    text = env.read_text() if env.is_file() else ""
    url, token = setting(text, "MOTHLI_TOTALS_URL"), setting(text, "MOTHLI_TOTALS_TOKEN")
    if not url or not token:
        return
    output = subprocess.run(  # noqa: S603 - fixed words, no reader input
        [*COMPOSE, "exec", "-T", "db", "sh", "-c",
         'exec psql -X -At -v ON_ERROR_STOP=1 -U postgres -d "$POSTGRES_DB"'],
        input=query(), capture_output=True, text=True, timeout=120, check=True).stdout.split()
    days, lines = output[:DAYS], output[DAYS:]
    body = json.dumps({"metrics": metrics(lines, days)}, separators=(",", ":")).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={  # noqa: S310
        "Content-Type": "application/json", "Authorization": "Bearer " + token,
        "User-Agent": "Mothli-Totals/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
        if response.status != 200:
            raise RuntimeError("the dashboard did not accept the totals")
    print(f"sent {len(days)} days")


if __name__ == "__main__":
    main()
