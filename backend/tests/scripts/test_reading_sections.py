"""Checks for section guides that do not depend on any downloaded editions."""

import pytest

from scripts.reading_sections import (
    HEADINGS,
    by_heading,
    passages,
    spoken_sections,
    story_only,
    with_passages,
)
from tests.api._epub import epub_ncx


def test_corrected_book_starts_at_story_and_ends_before_notes(monkeypatch):
    monkeypatch.setitem(HEADINGS, 65238, ("h2", r"\d+ ", 2))
    epub = epub_ncx(
        [
            (
                "one.xhtml",
                "Contents",
                "Contents",
                "The secret ending.</p><h2>1 First</h2><p>Morning.",
            ),
            (
                "two.xhtml",
                "More",
                "More",
                "Still morning.</p><h2>2 Home</h2><p>Night.</p><h2>Notes</h2><p>Ads.",
            ),
        ]
    )
    parts = by_heading(65238, epub)
    assert [p["text"] for p in parts] == ["Morning.\n\nStill morning.", "Night."]
    monkeypatch.setitem(HEADINGS, 65238, ("h2", r"\d+ ", 3))
    with pytest.raises(ValueError, match="printed divisions"):
        by_heading(65238, epub)


def test_cast_free_section_is_still_readable_and_future_names_never_rank_it():
    parts = [
        {
            "ordinal": 1,
            "label": "Chapter I",
            "text": "Ada entered the garden quietly and sat down by the fountain.",
        },
        {
            "ordinal": 2,
            "label": "Chapter II",
            "text": "Ada heard the gate open and turned to look down the long path.",
        },
        {
            "ordinal": 3,
            "label": "Chapter III",
            "text": "Adele came in at last, the lost key hidden in her pocket.",
        },
    ]
    cast = [
        {"chapter": 1, "label": "Chapter I", "people": [{"name": "Ada", "also": []}]},
        {"chapter": 3, "label": "Chapter III", "people": [{"name": "Adele", "also": []}]},
    ]
    guide = with_passages(parts, cast)
    assert guide[:2] == with_passages(parts[:2], cast[:1])
    assert guide[1]["people"] == []
    assert guide[1]["mentions"] == ["Ada"]
    assert guide[1]["passages"]
    assert "mentions" not in guide[2]
    assert all(
        line.strip("…") in part["text"]
        for section, part in zip(guide, parts)
        for line in section["passages"]
    )
    with pytest.raises(ValueError, match="Missing divisions"):
        with_passages(parts[:2], cast)


def test_an_act_split_across_files_stays_together():
    parts = spoken_sections(
        3825,
        [{"text": t} for t in ["ACT I", "ACT II", "End of Act II", "ACT III", "ACT IV", "ACT V"]],
        "act",
    )
    assert len(parts) == 5
    assert parts[1]["text"] == "ACT II\n\nEnd of Act II"
    assert parts[2]["label"] == "Act III"


def test_notes_and_publisher_catalogues_never_become_part_of_the_story():
    assert story_only(69087, [{"text": "The story. THE END A new book from another author."}]) == [
        {"text": "The story."}
    ]
    with pytest.raises(ValueError, match="end of the story"):
        story_only(69087, [{"text": "Unexpected edition."}])
    assert not passages("[Illustration: A castle at the end of the long winding road.]")
