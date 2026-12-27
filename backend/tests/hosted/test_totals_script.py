"""deploy/totals.py: daily totals for the owner's dashboard, and nothing of a reader."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import psycopg
import pytest

from tests.api._epub import epub_ncx
from tests.hosted import test_companion_read_map_postgres as read_map_gate
from tests.hosted.test_companion_stream_postgres import Reader

admin_dsn = read_map_gate.admin_dsn
database = read_map_gate.database
tenant_dsn = read_map_gate.tenant_dsn
readers = read_map_gate.readers
reading_app = read_map_gate.reading_app

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"
spec = importlib.util.spec_from_file_location("totals", DEPLOY / "totals.py")
totals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(totals)

DAYS = ["2026-12-13", "2026-12-14"]


def rows(lines: list[str]) -> dict[tuple[str, str, str, str], float]:
    return {(r["section"], r["name"], r["segment"], r["day"]): r["value"]
            for r in totals.metrics(lines, DAYS)}


def test_a_day_nothing_happened_on_is_zero() -> None:
    found = rows(["fact|2026-12-14|books||2"])
    assert found["Books", "Books put on a shelf", "", "2026-12-14"] == 2
    assert found["Books", "Books put on a shelf", "", "2026-12-13"] == 0
    assert found["At a glance", "Books added", "", "2026-12-14"] == 2


def test_sources_with_one_name_and_rows_with_two_sources_add_up() -> None:
    found = rows(["fact|2026-12-14|marks||1", "fact|2026-12-14|marks||2",
                  "fact|2026-12-14|paid-web||1", "fact|2026-12-14|paid-apps||3"])
    assert found["Companion", "Highlights, bookmarks and notes", "", "2026-12-14"] == 3
    assert found["At a glance", "Plans paid", "", "2026-12-14"] == 4


def test_a_split_row_has_one_line_per_kind_of_client() -> None:
    found = rows(["fact|2026-12-14|sign-ins|ios|2", "fact|2026-12-14|sign-ins|web|1"])
    assert found["People", "Sign-ins", "ios", "2026-12-14"] == 2
    assert found["People", "Sign-ins", "web", "2026-12-14"] == 1
    assert found["People", "Sign-ins", "android", "2026-12-14"] == 0


def test_who_was_here_is_sent_for_today_only() -> None:
    """Those tables keep the latest time only: yesterday's number is no longer known."""
    found = rows(["today|2026-12-14|active||3"])
    assert found["At a glance", "Readers active", "", "2026-12-14"] == 3
    assert ("At a glance", "Readers active", "", "2026-12-13") not in found


def test_every_row_has_its_own_place_and_every_source_is_asked_for() -> None:
    sent = totals.metrics([], DAYS)
    places = {(r["section"], r["name"], r["segment"]): r["position"] for r in sent}
    assert len(set(places.values())) == len(places)
    # The dashboard keeps one number per day, name and client: a name in two sections is lost.
    assert len({(name, segment) for _, name, segment in places}) == len(places)
    asked = {name for name, *_ in totals.FACTS} | {name for name, *_ in totals.TODAY} | {"cost"}
    for _, _, _, source, _ in totals.ROWS:
        for name in source if isinstance(source, tuple) else (source,):
            assert name in asked


def test_the_query_counts_people_only_and_reads_no_readers_words() -> None:
    sql = totals.query()
    assert "issuer NOT LIKE 'urn:mothli:%'" in sql  # not the demo reader, nor the library
    for word in ("email", "display_name", "content", "title", "selected_text", "body", "subject"):
        assert word not in sql


def test_only_its_two_settings_are_read() -> None:
    text = "POSTGRES_PASSWORD=never-read\nMOTHLI_TOTALS_URL = 'https://example.test/x' \n"
    assert totals.setting(text, "MOTHLI_TOTALS_URL") == "https://example.test/x"
    assert totals.setting(text, "MOTHLI_TOTALS_TOKEN") == ""
    assert totals.setting("# MOTHLI_TOTALS_TOKEN=abc\n", "MOTHLI_TOTALS_TOKEN") == ""


def test_without_its_settings_it_does_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    def never(*args, **kwargs):
        raise AssertionError("the database was asked")

    monkeypatch.setattr(totals.subprocess, "run", never)
    totals.main()


@pytest.mark.postgres
def test_a_first_chapter_and_a_free_look_are_counted_once_a_reader(
        database: str, reading_app, readers: dict) -> None:
    """Reader a finished two chapters, the first yesterday. Reader b finished none: a dedication
    read, three quarters of a chapter read, and a chapter only marked as read."""
    client, tokens, _app = reading_app
    a, b = (Reader(client, tokens, label, readers[label]) for label in "ab")
    lamps = read_map_gate.upload(client, tokens, "a", read_map_gate.lamp_book())
    a.read(lamps, 1, 1, 60)
    a.read(lamps, 2, 1, 60)
    dedicated = read_map_gate.upload(client, tokens, "b", epub_ncx(
        [(f"c{n}.xhtml", title, title,
          " ".join(read_map_gate.line(n, i) for i in range(1, last + 1)))
         for n, title, last in ((1, "To a friend", 20), (2, "Part 2", 60), (3, "Part 3", 60))],
        title="The Dedicated Lamp Book"))
    b.read(dedicated, 1, 1, 20)
    b.read(dedicated, 2, 1, 45)
    b.mark(dedicated, [3])
    with psycopg.connect(database) as conn:
        for owner in readers.values():
            conn.execute("INSERT INTO external_identities (owner_id,issuer,subject)"
                         " VALUES (%s,'https://idp.example',%s)", (owner, str(owner)))
        conn.execute("UPDATE read_ranges SET updated_at=now()-interval '1 day'"
                     " WHERE owner_id=%s AND atom=1", (a.owner,))
        conn.execute("INSERT INTO reader_tastes (owner_id,book_id,through) VALUES (%s,%s,3)",
                     (b.owner, dedicated))
        asked = conn.execute(totals.query())
        days = [str(day) for (day,) in asked]
        asked.nextset()
        sent = totals.metrics(["|".join(row) for row in asked], days)
    assert {(row["name"], row["day"]): row["value"] for row in sent if row["value"]
            and ("first chapter" in row["name"] or "free look" in row["name"])} == {
        ("Finished a first chapter", days[-2]): 1,
        ("Readers who finished a first chapter", days[-2]): 1,
        ("Took the free look", days[-1]): 1,
        ("Readers who took the free look", days[-1]): 1}
