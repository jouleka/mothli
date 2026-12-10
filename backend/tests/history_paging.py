"""The contract of a title's highlights in pages (ADR 0059 addendum, 2026-12-10), one suite for both
modes: ``tests/api/test_history.py`` runs it against local mode and
``tests/hosted/test_history_routes_postgres.py`` against hosted mode, each through its HTTP routes.

Every check takes ``get(path)``, and some ``upload(text)`` or ``forget(entry_id)``, which call the
mode's routes as one reader and return the response.
"""

from __future__ import annotations

import csv
import io
import random
import re

from app.history_files import fingerprint

TITLE, AUTHOR = "A Book Of Many Passages", "Ann Writer"
CURSOR = re.compile(r"1\.[0-9a-f]{32}")
MARK_KEYS = ["id", "text", "note", "location", "made_at", "source"]
# The walked title: 3,000 placed marks, seven to a position, then 2,000 with no position. With
# pages of 50 the 60th page ends on the last placed mark and the pages after it fall in the null
# run. The file is shuffled, so ties and the null run are kept in the store's order, not the file's.
PLACED, UNPLACED = 3_000, 2_000


def readwise(rows) -> str:
    """A Readwise export of ``(text, note, location)`` rows, all of one book; a location of None
    gives a mark with no position."""
    out = io.StringIO()
    out.write("Highlight,Book Title,Book Author,Note,Location Type,Location,Highlighted at\n")
    write = csv.writer(out, lineterminator="\n").writerow
    for text, note, location in rows:
        write([text, TITLE, AUTHOR, note or "", "location" if location is not None else "",
               "" if location is None else location, "2024-03-04 07:30:00+00:00"])
    return out.getvalue()


def many_marks(seed=59):
    rows = [(f"Placed passage number {number:05d}", None, number // 7) for number in range(PLACED)]
    rows += [(f"Unplaced passage number {number:05d}", f"note {number}" if number % 3 else None,
              None) for number in range(UNPLACED)]
    random.Random(seed).shuffle(rows)
    return rows


# The old form's answer is compared byte for byte with what it was before pages: two placed marks
# out of order, one with a note, and one with no position.
OLD_FORM = [("The second, placed first", None, 9), ("Unplaced", "its note", None),
            ("The first", "a note", 2)]


# The answer to it as both modes gave it before pages, taken from the code before the change.
OLD_FORM_ANSWER = (
    '{{"id":"{entry_id}","title":"A Book Of Many Passages","author":"Ann Writer","status":null,'
    '"rating":null,"finished_on":null,"added_on":null,"classic_id":null,"isbn":null,'
    '"sources":["readwise"],"highlights":3,"has_review":false,"review":null,"marks":['
    '{{"id":"0","text":"The first","note":"a note","location":"Location 2",'
    '"made_at":"2024-03-04T07:30:00","source":"readwise"}},'
    '{{"id":"1","text":"The second, placed first","note":null,"location":"Location 9",'
    '"made_at":"2024-03-04T07:30:00","source":"readwise"}},'
    '{{"id":"2","text":"Unplaced","note":"its note","location":null,'
    '"made_at":"2024-03-04T07:30:00","source":"readwise"}}],"book_id":null}}')


def old_form(get, upload) -> tuple[str, bytes]:
    upload(readwise(OLD_FORM))
    entry_id = entry_titled(get)["id"]
    answer = get(f"/api/history/{entry_id}")
    assert answer.status_code == 200, answer.text
    return entry_id, answer.content


def entry_titled(get, title=TITLE) -> dict:
    return next(entry for entry in get("/api/history?limit=100").json()["entries"]
                if entry["title"] == title)


def full(get, entry_id) -> list[dict]:
    """The old form's marks: every one, as clients that predate paging read them."""
    answer = get(f"/api/history/{entry_id}")
    assert answer.status_code == 200, answer.text
    assert "marks_next" not in answer.json()
    return answer.json()["marks"]


def page(get, entry_id, after, limit) -> dict:
    answer = get(f"/api/history/{entry_id}/marks?after={after}&limit={limit}")
    assert answer.status_code == 200, answer.text
    assert list(answer.json()) == ["marks", "next"]
    return answer.json()


def checked(marks, following, limit):
    """A page holds at most ``limit`` marks, a full one unless it is the last, and its cursor names
    its last mark. Every id is the mark's fingerprint."""
    assert len(marks) <= limit
    for mark in marks:
        assert list(mark) == MARK_KEYS
        assert mark["id"] == fingerprint(mark["text"], mark["note"])
    if following is not None:
        assert CURSOR.fullmatch(following) and following == f"1.{marks[-1]['id']}"
        assert len(marks) == limit
    return marks


def walk(get, entry_id, limit, first=None) -> list[list[dict]]:
    """Every page of a title, from the detail's first page through ``next`` to its end."""
    first = limit if first is None else first
    opened = get(f"/api/history/{entry_id}?marks_limit={first}")
    assert opened.status_code == 200, opened.text
    pages = [checked(opened.json()["marks"], opened.json()["marks_next"], first)]
    following = opened.json()["marks_next"]
    while following is not None:
        answer = page(get, entry_id, following, limit)
        pages.append(checked(answer["marks"], answer["next"], limit))
        following = answer["next"]
        assert len(pages) <= 5_001
    return pages


def without_ids(marks):
    return [{key: mark[key] for key in MARK_KEYS[1:]} for mark in marks]


def the_walk_returns_the_full_list(get, upload):
    """Following ``next`` through 5,000 marks gives the old full list's marks in its order, with no
    repeats or gaps, ending on null; page edges fall on the last placed mark, in the null run, and
    at every mark with pages of one."""
    added = upload(readwise(many_marks())).json()
    assert added["highlights_added"] == PLACED + UNPLACED, added
    entry = entry_titled(get)
    assert entry["highlights"] == PLACED + UNPLACED
    everything = full(get, entry["id"])
    assert len(everything) == PLACED + UNPLACED
    assert [mark["location"] is None for mark in everything] == [False] * PLACED + [True] * UNPLACED

    pages = walk(get, entry["id"], 50)
    walked = [mark for marks in pages for mark in marks]
    assert without_ids(walked) == without_ids(everything)
    assert len({mark["id"] for mark in walked}) == len(walked)
    assert len(pages) == (PLACED + UNPLACED) // 50
    assert pages[59][-1]["location"] is not None and pages[60][0]["location"] is None
    assert pages[61][0]["location"] is None and pages[60][-1]["location"] is None

    # The detail's first page may differ in size from the pages after it.
    assert [mark["id"] for marks in walk(get, entry["id"], 100, first=7) for mark in marks] == [
        mark["id"] for mark in walked]
    # Pages of one, across a seven-way tie, the last placed mark and into the null run.
    following, seen = f"1.{walked[PLACED - 12]['id']}", []
    for _ in range(20):
        answer = page(get, entry["id"], following, 1)
        seen += checked(answer["marks"], answer["next"], 1)
        following = answer["next"]
    assert seen == walked[PLACED - 11:PLACED + 9]
    # The last mark's cursor is a page with nothing in it.
    assert page(get, entry["id"], f"1.{walked[-1]['id']}", 50) == {"marks": [], "next": None}


def a_title_with_no_marks_has_no_next(get, upload):
    upload(readwise([("Only this", None, 3)]))
    upload("Title,Author,Exclusive Shelf\nNo Marks At All,Ann Writer,read\n")
    bare = entry_titled(get, "No Marks At All")
    opened = get(f"/api/history/{bare['id']}?marks_limit=50").json()
    assert (opened["marks"], opened["marks_next"], opened["highlights"]) == ([], None, 0)
    marked = entry_titled(get)
    opened = get(f"/api/history/{marked['id']}?marks_limit=1").json()
    assert (len(opened["marks"]), opened["marks_next"]) == (1, None)
    assert set(opened) == {*bare_keys(get, marked["id"]), "marks_next"}


def bare_keys(get, entry_id) -> list[str]:
    return list(get(f"/api/history/{entry_id}").json())


def refusals(get, upload):
    """A malformed cursor or a size out of range is FastAPI's 422; a cursor from another title, or
    for a title that is not the reader's, is the detail's 404."""
    upload(readwise([("First of one", None, 1), ("Second of one", None, 2)]))
    upload(readwise([("Elsewhere", None, 1)]).replace(TITLE, "Another Book"))
    one, other = entry_titled(get), entry_titled(get, "Another Book")
    mark = full(get, one["id"])[0]
    good = f"1.{fingerprint(mark['text'], mark['note'])}"
    assert page(get, one["id"], good, 50)["marks"][0]["text"] == "Second of one"
    for after in ("", "1.", "2." + good[2:], good[2:], good.upper(), good[:-1], good + "0",
                  "1." + "g" * 32, good + "%0A", "1.%20" + good[3:]):
        answer = get(f"/api/history/{one['id']}/marks?after={after}")
        assert answer.status_code == 422, after
    assert get(f"/api/history/{one['id']}/marks").status_code == 422
    for limit in (0, 101, -1, "x"):
        assert get(f"/api/history/{one['id']}/marks?after={good}&limit={limit}"
                   ).status_code == 422, limit
        assert get(f"/api/history/{one['id']}?marks_limit={limit}").status_code == 422, limit
    assert len(page(get, one["id"], good, 100)["marks"]) == 1
    unknown = (404, {"detail": "unknown title"})
    elsewhere = f"1.{fingerprint('Elsewhere', None)}"
    for entry_id, after in ((other["id"], good), (one["id"], elsewhere),
                            (one["id"], "1." + "0" * 32), ("x" * 300, good),
                            ("00000000-0000-4000-8000-000000000000", good)):
        answer = get(f"/api/history/{entry_id}/marks?after={after}")
        assert (answer.status_code, answer.json()) == unknown, (entry_id, after)
    for entry_id in ("x" * 300, "00000000-0000-4000-8000-000000000000"):
        answer = get(f"/api/history/{entry_id}?marks_limit=5")
        assert (answer.status_code, answer.json()) == unknown


def changes_during_a_walk(get, upload, forget):
    """A re-import between pages adds no repeats: what lands after the anchor comes on later pages,
    what lands before it waits for the next opening. Forgetting the title ends the walk with 404."""
    upload(readwise([(f"Passage {number:03d}", None, number * 10) for number in range(120)]))
    entry = entry_titled(get)
    opened = get(f"/api/history/{entry['id']}?marks_limit=50").json()
    second = page(get, entry["id"], opened["marks_next"], 50)
    walked = opened["marks"] + second["marks"]
    assert walked[-1]["text"] == "Passage 099"
    later = upload(readwise([("Before everything", None, 0), ("Between 040 and 041", None, 405),
                             ("Just after the anchor", None, 991), ("At the end", None, 5_000),
                             ("Nowhere in particular", None, None),
                             ("Passage 100", None, 1000)])).json()
    assert later["highlights_added"] == 5
    rest = page(get, entry["id"], second["next"], 50)
    assert rest["next"] is None
    walked += rest["marks"]
    assert [mark["text"] for mark in rest["marks"]] == [
        "Just after the anchor", *(f"Passage {number:03d}" for number in range(100, 120)),
        "At the end", "Nowhere in particular"]
    assert len({mark["id"] for mark in walked}) == len(walked)
    reopened = [mark for marks in walk(get, entry["id"], 50) for mark in marks]
    assert without_ids(reopened) == without_ids(full(get, entry["id"]))
    assert {"Before everything", "Between 040 and 041"} <= {mark["text"] for mark in reopened}

    cursor = get(f"/api/history/{entry['id']}?marks_limit=2").json()["marks_next"]
    assert forget(entry["id"]).status_code == 204
    gone = get(f"/api/history/{entry['id']}/marks?after={cursor}")
    assert (gone.status_code, gone.json()) == (404, {"detail": "unknown title"})


def linking_answers_the_lists_entry(get, upload, link):
    """``PUT …/book`` answers the title as the list shows it: no review and no marks."""
    upload(readwise([("Linked passage", "with a note", 4)]))
    entry = entry_titled(get)
    answer = link(entry["id"])
    assert answer.status_code == 200, answer.text
    assert answer.json() == entry_titled(get)
    assert answer.json()["book_id"] and answer.json()["highlights"] == 1
    assert "marks" not in answer.json() and "review" not in answer.json()
