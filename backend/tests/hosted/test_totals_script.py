"""deploy/totals.py: daily totals for the owner's dashboard, and nothing of a reader."""

from __future__ import annotations

import importlib.util
from pathlib import Path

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
