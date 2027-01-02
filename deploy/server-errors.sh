#!/usr/bin/env bash
# Count the requests that ended in an error on the web server in the last hour (runbook, step 6a,
# "When requests are failing"). Started every ten minutes by the server's crontab:
#   */10 * * * * cd ~/mothli && deploy/report.sh server-errors -- deploy/server-errors.sh >> deploy/backups/server-errors.log 2>&1
# or by hand the same way. The web server writes one line for each such request, with the kind of
# failure and the route's pattern and nothing of a reader (app/main.py, _ServerErrors). This
# reads those lines from the container's log, changes nothing, and prints one line:
#   server errors: 412 in the last hour (psycopg.OperationalError 409, HTTP503 3)
# the most frequent kinds first, four at most. It stops with status 1 when there is any. The log
# starts again when the web server is replaced, so an update clears the count; with no web server
# at all it reads nothing and says 0 (the watcher's own check of the site tells you of that).
set -Eeuo pipefail
export LC_ALL=C  # one order of the kinds, whoever runs it
cd "$(dirname "$0")/.."
COMPOSE=${MOTHLI_COMPOSE:-docker compose -f deploy/compose.yaml}

log=$($COMPOSE logs --no-log-prefix --since 60m web)
# Whole lines only: an error's own text, which the server also logs, can never count as one.
kinds=$(printf '%s\n' "$log" |
  grep -Ex '\{"event": "server-error", "error": "[A-Za-z0-9_.]+", "route": "[^"]*"\}' |
  cut -d '"' -f 8 | sort | uniq -c | sort -k1,1nr -k2 || true)
count=$(printf '%s\n' "$kinds" | awk '{ n += $1 } END { print n + 0 }')
if [ "$count" -eq 0 ]; then
  echo "server errors: 0 in the last hour"
  exit 0
fi
echo "server errors: $count in the last hour ($(printf '%s\n' "$kinds" |
  awk 'NR <= 4 { printf "%s%s %s", sep, $2, $1; sep = ", " }'))"
exit 1
