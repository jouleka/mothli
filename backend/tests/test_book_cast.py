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


def _names(chapters):
    return {person["name"]: (section["label"], person["also"]) for section in cast_by_chapter(chapters)
            for person in section["people"]}


def test_people_who_share_a_surname_stay_apart():
    """The break it catches: A Christmas Carol's Bob Cratchit "also called Mrs. Cratchit, Bob",
    David Copperfield's Mr. Micawber "also called Mrs. Micawber, Miss Micawber"."""
    chapters = [
        {"ordinal": 1, "title": "I", "part_label": "", "text": (
            "It was late when Bob Cratchit came in from the cold. “Merry Christmas,” said Bob Cratchit. The clerk, "
            "Bob Cratchit, who was poor, smiled at his master. “Bob,” said Scrooge, “you’ll want all day tomorrow.” "
            "Then poor Bob went home to his wife and children.")},
        {"ordinal": 2, "title": "II", "part_label": "", "text": (
            "Then up rose Mrs. Cratchit, dressed out but poorly. “What has ever got your precious father?” "
            "said Mrs. Cratchit. Mrs. Cratchit, who was brave, laughed. Mr. Micawber bowed. “My dear,” said "
            "Mrs. Micawber, who sat by Mr. Micawber. Mr. Micawber, who was hopeful, smiled at Mrs. Micawber.")},
    ]
    names = _names(chapters)
    assert names["Bob Cratchit"][0] == "Chapter I" and "Mrs. Cratchit" not in names["Bob Cratchit"][1]
    assert names["Mrs. Cratchit"] == ("Chapter II", [])  # her own entry, where she is first named
    assert names["Mr. Micawber"][1] == [] and names["Mrs. Micawber"][1] == []


def test_one_person_s_names_still_join_when_title_and_given_name_agree():
    """Esther Summerson is Miss Summerson and Miss Esther Summerson; Aunt Josephine is Miss Josephine Barry."""
    chapters = [
        {"ordinal": 1, "title": "I", "part_label": "", "text": (
            "Miss Esther Summerson came in. “Good morning,” said Esther Summerson. Esther Summerson, who was "
            "kind, smiled. “Miss Summerson,” said the lawyer. Miss Summerson laughed. Then poor Esther Summerson sat. "
            "Miss Josephine Barry arrived. “Child,” said Miss Josephine Barry. “Aunt Josephine!” cried Diana. "
            "Aunt Josephine, who was rich, sat down. Miss Josephine Barry smiled.")},
        {"ordinal": 2, "title": "II", "part_label": "", "text": "Nothing more."},
    ]
    names = _names(chapters)
    esther = next(value for name, value in names.items() if "Summerson" in name)
    assert set(esther[1]) | {next(name for name in names if "Summerson" in name)} >= {"Miss Summerson", "Esther Summerson"}
    barry = next(name for name in names if "Josephine" in name)
    assert {barry, *names[barry][1]} >= {"Aunt Josephine", "Miss Josephine Barry"}


def test_names_of_two_people_are_caught():
    from app.book_cast import conflicting

    assert conflicting(["Bob Cratchit", "Mrs. Cratchit", "Bob"])
    assert conflicting(["Madame Defarge", "Monsieur Defarge"])
    assert conflicting(["Mr. Micawber", "Miss Micawber"])
    assert conflicting(["Sherlock Holmes", "Mycroft Holmes"])
    assert not conflicting(["Esther Summerson", "Miss Summerson", "Miss Esther Summerson"])
    assert not conflicting(["Rachel Lynde", "Mrs. Rachel Lynde", "Mrs. Lynde"])
    assert not conflicting(["Miss Josephine Barry", "Aunt Josephine"])
    assert not conflicting(["Sherlock Holmes", "Mr. Sherlock Holmes", "Mr. Holmes", "Holmes"])


def test_a_reviewed_allusion_is_excluded_only_in_its_own_edition():
    chapters = [{"ordinal": 1, "title": "Chapter 1", "text":
        "Sir Isaac Newton is said to have studied light. King Arthur rode into the hall."}]
    cast = cast_by_chapter(chapters, excluded=frozenset({"Sir Isaac Newton"}))
    assert names_by_chapter(cast)[1] == ["King Arthur"]
    assert "Sir Isaac Newton" in names_by_chapter(cast_by_chapter(chapters))[1]
