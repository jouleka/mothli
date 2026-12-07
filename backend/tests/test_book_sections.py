"""A book page's sections are the book's own divisions (app/book_sections.py): cut at its numbered
headings wherever its files begin, named as the book names them, and never two in one."""
from app.book_cast import cast_by_chapter
from app.book_sections import divisions, spanning

WORDS = " ".join(["word"] * 150)


def test_a_stave_run_into_another_file_is_cut_where_the_book_says():
    """The break it catches: A Christmas Carol (Project Gutenberg #46), whose first file held the end
    of Stave One and the start of Stave Two, so Fan and the Fezziwigs were listed under "Chapter 1"."""
    files = [
        {"ordinal": 1, "title": "Contents", "text": "STAVE ONE. Marley’s Ghost\nSTAVE TWO. The First of the Spirits"},
        {"ordinal": 2, "title": "Marley", "text": f"STAVE ONE.\n\nMarley was dead. Scrooge knew he was dead. {WORDS} "
                                                   f"and fell asleep upon the instant. STAVE TWO.\n\nWhen Scrooge awoke, "
                                                   f"his sister Fan came in. {WORDS}"},
        {"ordinal": 3, "title": "Mr. Fezziwig’s Ball", "text": f"Old Fezziwig laughed. {WORDS} STAVE THREE.\n\n{WORDS}"},
    ]
    sections, problems = divisions(files)
    assert problems == []
    assert [section["label"] for section in sections] == ["Stave One", "Stave Two", "Stave Three"]
    assert "Fan" in sections[1]["text"] and "Fan" not in sections[0]["text"]
    assert "Fezziwig" in sections[1]["text"]  # the file break inside Stave Two is not a division
    assert "Contents" not in "".join(section["text"] for section in sections)  # the front is left out
    # Cut by its files instead, the first file holds two staves: the check catches it.
    assert spanning([{**files[1], "label": "Chapter 1"}]) == ["Chapter 1: also holds Stave Two"]


def test_a_chapter_whose_heading_is_a_picture_is_cut_at_its_file():
    files = [{"ordinal": 1, "title": "", "text": f"CHAPTER I.\n\n{WORDS}"},
             {"ordinal": 2, "title": "", "text": f"CHAPTER II.\n\n{WORDS}"},
             {"ordinal": 3, "title": "", "text": f"Chapter three's heading was a picture. {WORDS}"},
             {"ordinal": 4, "title": "", "text": f"CHAPTER IV.\n\n{WORDS}"}]
    sections, problems = divisions(files)
    assert problems == [] and [section["label"] for section in sections] == ["Chapter I", "Chapter II", "Chapter III", "Chapter IV"]
    # With no file to cut at, the book fails rather than ship a section holding two chapters.
    merged = [files[0], {**files[1], "text": files[1]["text"] + " " + files[2]["text"]}, files[3]]
    assert divisions(merged)[1] == ["Chapter II: no heading for the next 1, and the files don't say where"]


def test_chapters_that_restart_in_each_book_are_named_with_their_book():
    text = (f"BOOK THE FIRST\n\nCHAPTER I.\n\n{WORDS}\n\nCHAPTER II.\n\n{WORDS}\n\n"
            f"BOOK THE SECOND\n\nCHAPTER I.\n\n{WORDS}\n\nCHAPTER II.\n\n{WORDS}")
    sections, problems = divisions([{"ordinal": 1, "title": "", "text": text}])
    assert problems == []
    assert [section["label"] for section in sections] == [
        "Book the First, Chapter I", "Book the First, Chapter II", "Book the Second, Chapter I", "Book the Second, Chapter II"]


def test_a_numbered_list_inside_a_chapter_is_not_the_books_division():
    """Moby-Dick's Cetology: "BOOK I. (Folio), CHAPTER I. (Sperm Whale)" inside its Chapter 32."""
    text = "\n\n".join([f"CHAPTER {number}.\n\n{WORDS}" for number in range(1, 11)]
                       + [f"BOOK I.\n\nCHAPTER {number}.\n\n{WORDS}" for number in ("I", "II")]
                       + [f"CHAPTER {number}.\n\n{WORDS}" for number in range(11, 21)])
    sections, problems = divisions([{"ordinal": 1, "title": "", "text": text}])
    assert problems == [] and [section["label"] for section in sections] == [f"Chapter {number}" for number in range(1, 21)]


def test_letters_before_chapters_are_both_kept():
    text = "\n\n".join([f"Letter {number}\n\n{WORDS}" for number in range(1, 3)] + [f"Chapter {number}\n\n{WORDS}" for number in range(1, 3)])
    sections, _problems = divisions([{"ordinal": 1, "title": "", "text": text}])
    assert [section["label"] for section in sections] == ["Letter 1", "Letter 2", "Chapter 1", "Chapter 2"]


def test_the_who_s_who_takes_the_books_own_names_for_its_sections():
    text = (f"STAVE ONE.\n\n“Bah,” said Scrooge. Then old Scrooge laughed, and Scrooge, who was mean, sat. {WORDS}\n\n"
            f"STAVE TWO.\n\n“Dear brother,” said Fan. Then little Fan smiled, and Fan, who was kind, sat. {WORDS}")
    sections, _problems = divisions([{"ordinal": 1, "title": "", "text": text}])
    cast = cast_by_chapter(sections)
    assert [(section["label"], [person["name"] for person in section["people"]]) for section in cast] == [
        ("Stave One", ["Scrooge"]), ("Stave Two", ["Fan"])]


def test_files_that_hold_several_numbered_chapters_are_caught():
    """The break it catches: At the Mountains of Madness, whose three files hold chapters "III."
    to "X." (bare numerals, no "CHAPTER"), shipped as "Chapter 1", "Chapter 2" and "Chapter 3"."""
    from app.book_sections import files_spanning

    long = " ".join(["word"] * 1600)
    files = [{"ordinal": 1, "title": "", "text": f"{long}\n\nIII.\n\n{WORDS}\n\nIV.\n\n{WORDS}"},
             {"ordinal": 2, "title": "", "text": f"V.\n\n{WORDS}\n\nVI.\n\n{WORDS}"}]
    sections, problems = divisions(files)
    assert problems == ["the book's first chapters have no heading (it starts at Chapter III)"]
    assert files_spanning(files, sections) == ["file 1: holds the start of Chapter III", "file 2: holds the start of Chapter VI"]


def test_two_volumes_numbered_alike_with_nothing_between_fail():
    """The break it catches: The Pirate, whose two volumes both run from Chapter I: cut by the second
    run alone, its "Chapter VII" would be open to a reader of the first volume's Chapter VII."""
    volume = "\n\n".join(f"CHAPTER {number}.\n\n{WORDS}" for number in ("I", "II", "III", "IV"))
    sections, problems = divisions([{"ordinal": 1, "title": "", "text": f"{volume}\n\nEND OF VOL. I.\n\n{volume}"}])
    assert problems == ["chapter numbers start again with no heading to tell the runs apart"]


def test_illustrated_contents_identifies_numbered_chapters_split_across_anchors():
    from app.book_sections import numbered_contents_sections

    atoms = [
        {"title": "CONTENTS.", "text": "Introduction 1 I. The Door 51 II. The Market 54"},
        {"title": "Introduction", "text": "This introduction describes the ending."},
        {"title": "The Book", "text": "The Book. I."},
        {"title": "THE DOOR.", "text": "THE DOOR. A woman arrives in town. II."},
        {"title": "THE MARKET.", "text": "THE MARKET. She goes to market."},
    ]
    sections = numbered_contents_sections(atoms)
    assert [(s["label"], s["text"]) for s in sections] == [
        ("Chapter I", "A woman arrives in town."), ("Chapter II", "She goes to market.")
    ]
    for index, change in [(2, {"text": "The Book."}), (3, {"title": "OTHER."}),
                          (4, {"text": "Other text begins here."})]:
        damaged = list(atoms)
        damaged[index] = {**atoms[index], **change}
        assert numbered_contents_sections(damaged) is None
