#!/usr/bin/env bash
# Tell search engines that use IndexNow (Bing, Yandex, Seznam, Naver; Bing's index also feeds
# ChatGPT search, Copilot and DuckDuckGo) about every public page, so new and changed pages are
# crawled within hours instead of whenever the crawler next comes by. Run it after a deploy that
# adds or changes public pages (runbook, "Updating"):
#   deploy/indexnow.sh
#
# It reads the live sitemap, so it sends exactly the addresses the site now serves, and posts them
# in one request to api.indexnow.org, which shares them with every engine that takes part. The key
# is not a secret: it is the name of the one file frontend/public/<32 hex>.txt, which holds the same
# text and which IndexNow fetches from the site to check the pages are ours. Sends nothing about
# readers. Needs curl and python3.
set -euo pipefail

site=${MOTHLI_SITE_ORIGIN:-https://mothli.com}
host=${site#*://}
public="$(cd "$(dirname "$0")/.." && pwd)/frontend/public"
keys=()
for file in "$public"/*.txt; do
  name=$(basename "$file" .txt)
  [[ $name =~ ^[0-9a-f]{32}$ ]] && keys+=("$name")
done
if [ "${#keys[@]}" != "1" ]; then
  echo "indexnow: expected one <32 hex>.txt key file in frontend/public, found ${#keys[@]}" >&2
  exit 1
fi
key=${keys[0]}

if [ "$(curl -fsS "$site/$key.txt")" != "$key" ]; then
  echo "indexnow: $site/$key.txt does not serve the key; deploy first" >&2
  exit 1
fi

body=$(curl -fsS "$site/sitemap.xml" | python3 -c '
import json, re, sys
host, key, site = sys.argv[1:4]
urls = re.findall(r"<loc>([^<]+)</loc>", sys.stdin.read())
if not urls:
    sys.exit("indexnow: the sitemap lists no addresses")
print(json.dumps({"host": host, "key": key, "keyLocation": f"{site}/{key}.txt", "urlList": urls}))
' "$host" "$key" "$site")

count=$(printf '%s' "$body" | python3 -c 'import json, sys; print(len(json.load(sys.stdin)["urlList"]))')
status=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "https://api.indexnow.org/indexnow" \
  -H 'Content-Type: application/json; charset=utf-8' --data-binary "$body")

case "$status" in
  200 | 202) echo "indexnow: sent $count addresses (HTTP $status)" ;;
  *) echo "indexnow: api.indexnow.org answered HTTP $status for $count addresses" >&2; exit 1 ;;
esac
