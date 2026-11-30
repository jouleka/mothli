"""The who's who on the free library's book pages (app/book_cast.py): built from a book's own text,
with nothing under a chapter that comes from after it."""
from app.book_cast import cast_by_chapter

CHAPTERS = [
    {"ordinal": 1, "title": "Chapter I", "part_label": "", "text": (
        "It was raining when Mr. Hale came home. “You are late,” said his wife. "
        "Mr. Hale took off his coat and sat by the fire. They lived on Baker Street in a narrow house.\n\n"
        "“Where is Nora?” asked Mr. Hale. Nobody answered him.")},
    {"ordinal": 2, "title": "Chapter II", "part_label": "", "text": (
        "Nora Hale, his daughter, came down at noon. “Good morning,” said Nora. "
        "She told her father that Nora would not be going to church. Hale smiled at Nora.")},
    {"ordinal": 3, "title": "Chapter III", "part_label": "", "text": (
        "At the end of the year Captain Price arrived, and Nora married him. “At last,” said Nora. "
        "Captain Price was a quiet man, and Nora was happy.")},
]


def names_by_chapter(cast):
    return {section["chapter"]: [person["name"] for person in section["people"]] for section in cast}


def test_each_person_is_listed_at_the_chapter_they_are_met_with_a_line_that_names_them():
    cast = cast_by_chapter(CHAPTERS)
    listed = names_by_chapter(cast)
    assert "Mr. Hale" in listed[1]
    assert "Captain Price" in listed[3]
    assert any("Nora" in name for name in listed[2]) or any("Nora" in name for name in listed[1])
    for section in cast:
        assert section["label"] == f"Chapter {'I' * section['chapter']}"
        for person in section["people"]:
            assert person["name"] in person["line"] or any(name in person["line"] for name in person["also"])


def test_nothing_under_a_chapter_comes_from_after_it():
    """The break it catches: a person's line, or one of their names, taken from a later chapter
    (here: who Nora marries in chapter 3, shown under the chapter she was met in)."""
    cast = cast_by_chapter(CHAPTERS)
    for section in cast:
        for person in section["people"]:
            assert person["from"] <= section["chapter"]
            assert "married" not in person["line"] or section["chapter"] == 3
    # The same book cut off after chapter 2 lists exactly what the full book lists up to chapter 2:
    # whether someone is listed, and how, never depends on what comes later.
    early = cast_by_chapter(CHAPTERS[:2])
    assert early == [section for section in cast if section["chapter"] <= 2]


def test_places_and_headings_are_not_people():
    listed = [name for names in names_by_chapter(cast_by_chapter(CHAPTERS)).values() for name in names]
    assert not any("Baker" in name or "Street" in name for name in listed)
    assert "Chapter" not in " ".join(listed)


def test_a_name_ends_at_a_possessive():
    chapters = [{"ordinal": 1, "title": "1", "part_label": "", "text": (
        "Dr. Seward’s Diary was on the table. “Read it,” said Dr. Seward. Dr. Seward sighed.")},
                {"ordinal": 2, "title": "2", "part_label": "", "text": "Nothing happened."}]
    names = [person["name"] for section in cast_by_chapter(chapters) for person in section["people"]]
    assert "Dr. Seward" in names and not any("Diary" in name for name in names)
