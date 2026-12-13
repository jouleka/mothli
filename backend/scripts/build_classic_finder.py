"""Build the small public picker from catalogue metadata, never reader activity or blurbs.

Run from backend with python -m scripts.build_classic_finder. Keep reviewed editions
first, even when another version of a title has more downloads.
"""
import json
import math
import re
from pathlib import Path

from app.classics import GENRES, rows_on_offer

FRONT = Path(__file__).resolve().parents[2] / "frontend"
LIBRARY = FRONT / "src/public/library"


def build():
    editions = {}
    for path in sorted((LIBRARY / "classics").glob("*.json")):
        book = json.loads(path.read_text())
        editions[book["pg"]] = book["slug"]

    plans = {b["pg"]: b for b in json.loads((LIBRARY / "readingPlans.json").read_text())}
    rows = rows_on_offer(70, 2026)
    found = {}
    for row in sorted(rows, key=lambda item: item.pg not in editions):
        title = " ".join(row.title.split())
        key = re.sub(r"\W", "", re.split("[:;]", title)[0].lower())
        if (row.language != "en" or not row.genres or not row.author or not key
                or len(title) > 110 or len(row.author) > 70 or row.kb < 12 or key in found):
            continue
        plan = plans.get(row.pg)
        minutes = math.ceil(plan["words"] / 250) if plan else round(row.kb * 1024 / 1500)
        path = "reading-plans/" + plan["slug"] if plan else editions.get(row.pg)
        found[key] = [row.pg, plan["title"] if plan else title, row.author, minutes,
                      sorted(row.genres), path]
        if len(found) == 2000:
            break
    if len(found) != 2000:
        raise ValueError("Check the number of eligible titles and update the finder")
    data = {"genres": GENRES, "books": list(found.values())}
    (FRONT / "public/classic-finder.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    build()
