"""The reading-history parser (ADR 0059 parts 2 and 3): every case of the web's former
``frontend/src/history/parsers.test.ts``, with the same input and the same records.

The port's one difference of form: a book or highlight here always carries every field of
``Book`` / ``Highlight``, so fields the TypeScript left out are ``None``. Where an expectation
changed on purpose (only ADR 0059 part 3's fixes), the test says so and names the reason.
"""

import ast
import io
import json
import time
from pathlib import Path

import pytest

from app import history_files
from app.history_files import (
    HOSTED_MAX_ROWS,
    MESSAGES,
    HistoryFileError,
    fingerprint,
    parse_history_file,
)

BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"


def parse(content, *, max_rows=HOSTED_MAX_ROWS, seconds=10.0):
    blob = content.encode() if isinstance(content, str) else content
    return parse_history_file(blob, max_rows=max_rows, deadline=time.monotonic() + seconds)


def book(title, author, **fields):
    return {"title": title, "author": author, "isbn": None, "status": None, "rating": None,
            "finished_on": None, "added_on": None, "review": None, **fields}


def refused(content):
    with pytest.raises(HistoryFileError) as caught:
        parse(content)
    return caught.value.code


GOODREADS = "\r\n".join([
    "Book Id,Title,Author,Author l-f,Additional Authors,ISBN,ISBN13,My Rating,Average Rating,"
    "Publisher,Binding,Number of Pages,Year Published,Original Publication Year,Date Read,"
    "Date Added,Bookshelves,Bookshelves with positions,Exclusive Shelf,My Review,Spoiler,"
    "Private Notes,Read Count,Owned Copies",
    '1885,"Pride and Prejudice","Jane Austen","Austen, Jane",,"=""0141439513""",'
    '"=""9780141439518""",5,4.28,Penguin,Paperback,480,2002,1813,2021/05/03,2021/04/01,,,read,'
    '"Still the best.<br/>Truly, ""the"" best.",,,2,0',
    '7144,"Crime and Punishment","Fyodor Dostoevsky","Dostoevsky, Fyodor",,"=""""","=""""",0,'
    '4.27,Penguin,Paperback,671,2002,1866,,2022/01/09,to-read,to-read (#3),to-read,,,,0,0',
    '99,"A Novel, With\nA Line Break","Some Author","Author, Some",,,,3,3.5,,,,,,,2023/02/02,,,'
    'currently-reading,,,,1,0',
    ',"","Nobody",,,,,,,,,,,,,,,,read,,,,,',
])


def test_goodreads_reads_shelves_ratings_dates_isbns_and_reviews():
    parsed = parse(BOM + GOODREADS)
    assert parsed.source == "goodreads"
    assert parsed.highlights == ()
    assert list(parsed.books) == [
        book("Pride and Prejudice", "Jane Austen", isbn="9780141439518", status="read",
             rating=5.0, finished_on="2021-05-03", added_on="2021-04-01",
             review='Still the best.\nTruly, "the" best.'),
        book("Crime and Punishment", "Fyodor Dostoevsky", status="want", added_on="2022-01-09"),
        # Changed on purpose (ADR 0059 part 3.10; R2 §9.6, text hygiene): a title is one line,
        # so an imported title can never open a new line in a prompt. TypeScript kept
        # "A Novel, With\nA Line Break".
        book("A Novel, With A Line Break", "Some Author", status="reading", rating=3.0,
             added_on="2023-02-02"),
    ]


def test_storygraph_reads_statuses_quarter_star_ratings_and_the_last_day_read():
    csv = "\n".join([
        "Title,Authors,Contributors,ISBN/UID,Format,Read Status,Date Added,Last Date Read,"
        "Dates Read,Read Count,Moods,Pace,Star Rating,Review,Owned?",
        '"Piranesi","Susanna Clarke",,9781635575637,hardcover,read,2021/01/02,2021/01/20,'
        '2021/01/10-2021/01/20,1,,,4.75,"Strange and lovely",No',
        '"Babel","R.F. Kuang",,B09MD95S6M,digital,did-not-finish,2022/09/01,,,0,,,,,No',
        '"Middlemarch","George Eliot",,,paperback,to-read,2023/03/03,,,0,,,,,Yes',
    ])
    parsed = parse(csv)
    assert parsed.source == "storygraph"
    assert [(b["title"], b["status"], b["rating"], b["finished_on"], b["isbn"])
            for b in parsed.books] == [
        ("Piranesi", "read", 4.75, "2021-01-20", "9781635575637"),
        ("Babel", "abandoned", None, None, None),
        ("Middlemarch", "want", None, None, None),
    ]
    assert parsed.books[0]["review"] == "Strange and lovely"


CLIPPINGS = "\r\n".join([
    BOM + "Pride and Prejudice (Penguin Classics) (Austen, Jane)",
    "- Your Highlight on page 3 | Location 62-63 | Added on Friday, March 1, 2024 9:12:45 PM",
    "",
    "It is a truth universally",
    "==========",
    "Pride and Prejudice (Penguin Classics) (Austen, Jane)",
    "- Your Highlight on page 3 | Location 62-64 | Added on Friday, March 1, 2024 9:13:02 PM",
    "",
    "It is a truth universally acknowledged, that a single man",
    "==========",
    "Pride and Prejudice (Penguin Classics) (Austen, Jane)",
    "- Your Note on page 3 | Location 64 | Added on Friday, March 1, 2024 9:14:00 PM",
    "",
    "The most famous opening there is",
    "==========",
    "Pride and Prejudice (Penguin Classics) (Austen, Jane)",
    "- Your Bookmark on page 40 | Location 610 | Added on Saturday, March 2, 2024 8:00:00 AM",
    "",
    "",
    "==========",
    "my-own-notes.pdf",
    "- Your Highlight on Location 12-14 | Added on Sunday, 3 March 2024 10:00:00",
    "",
    "A line from a document I sent to my Kindle",
    "==========",
    "Deep Work (Newport, Cal)",
    "- Your Note on Location 900 | Added on Monday, March 4, 2024 7:30:00 AM",
    "",
    "Try this on Monday",
    "==========",
    "",
])


def test_kindle_clippings_join_a_note_to_its_passage_and_keep_an_edited_highlights_last_version():
    parsed = parse(CLIPPINGS)
    assert parsed.source == "kindle"
    assert parsed.books == ()
    assert list(parsed.highlights) == [
        {"title": "Pride and Prejudice (Penguin Classics)", "author": "Jane Austen",
         "text": "It is a truth universally acknowledged, that a single man",
         "note": "The most famous opening there is", "location": "Location 62-64",
         "position": 62, "made_at": "2024-03-01T21:13:02"},
        {"title": "my-own-notes.pdf", "author": "",
         "text": "A line from a document I sent to my Kindle", "note": None,
         "location": "Location 12-14", "position": 12, "made_at": "2024-03-03T10:00:00"},
        {"title": "Deep Work", "author": "Cal Newport", "text": "", "note": "Try this on Monday",
         "location": "Location 900", "position": 900, "made_at": "2024-03-04T07:30:00"},
    ]


JOURNEY = """{"readingJourney": {"title": {"text": "The Overstory"}, "author": "Richard Powers",
  "isbn": "9780393356687", "percent": 1},
 "highlights": [
  {"timestamp": 1709300000000, "chapter": "Roots", "percent": 0.12, "color": "#FFB",
   "quote": "A tree is a passage"},
  {"timestamp": 1709400000000, "chapter": "Trunk", "percent": 0.4, "quote": "",
   "note": "Remember this"},
  {"timestamp": 1709500000000, "quote": "", "note": ""}],
 "bookmarks": []}"""


def test_libby_reading_journey_gives_the_books_highlights_and_notes():
    parsed = parse(JOURNEY)
    assert parsed.source == "libby"
    assert list(parsed.books) == [book("The Overstory", "Richard Powers", isbn="9780393356687")]
    assert [(m["text"], m["note"], m["location"], m["position"]) for m in parsed.highlights] == [
        ("A tree is a passage", None, "Roots", 0.12),
        ("", "Remember this", "Trunk", 0.4),
    ]
    assert parsed.highlights[0]["made_at"].startswith("2024-03-01T")


def test_libby_timeline_lists_each_book_once_without_claiming_it_was_finished():
    timeline = """{"version": 1, "timeline": [
      {"title": {"text": "Circe"}, "author": "Madeline Miller", "isbn": "9780316556347",
       "timestamp": 1700000000000, "activity": "Borrowed"},
      {"title": {"text": "Circe"}, "author": "Madeline Miller", "timestamp": 1701000000000,
       "activity": "Returned"},
      {"title": {"text": ""}, "author": "Nobody", "timestamp": 1}]}"""
    assert list(parse(timeline).books) == [
        book("Circe", "Madeline Miller", isbn="9780316556347", added_on="2023-11-14")]


@pytest.mark.parametrize(("content", "code"), [
    # Changed on purpose (ADR 0059 part 3.2 and 3.4; R2 §9.1-9.2): a file is told by its bytes,
    # never by its name. TypeScript said "That is a book" for the name "book.epub"; these bytes
    # are a zip without EPUB's mimetype entry, so they are an archive.
    ("PK\x03\x04binary", "archive"),
    ("just some notes of mine", "unknown_format"),
    # The refusal is a code with a fixed line (part 6) where TypeScript threw its own sentences:
    # "isn't a Libby export" and "isn't a complete export" are unknown_format and damaged.
    ('{"something": "else"}', "unknown_format"),
    ("Highlight,Colour\nsome words,yellow", "unknown_format"),
    ('{"readingJourney": {', "damaged"),
    ("a,b,c\n1,2,3", "unknown_format"),
])
def test_files_we_do_not_read_are_refused_with_a_plain_explanation(content, code):
    assert refused(content) == code


def test_csv_fields_may_hold_commas_doubled_quotes_and_line_breaks():
    stream = io.StringIO('a,"b, c","d ""e""\nf"\r\n1,,3\n', newline="")
    rows = list(history_files._rows(stream, ["a", "b", "c"], ",", 10, history_files._Clock(1e18)))
    assert rows == [{"a": "a", "b": "b, c", "c": 'd "e"\nf'}, {"a": "1", "b": "", "c": "3"}]


def test_a_set_of_files_is_summed_up_for_the_reader():
    files = [parse(GOODREADS), parse(CLIPPINGS)]
    assert sum(len(f.books) for f in files) == 3
    assert sum(len(f.highlights) for f in files) == 3
    assert [f.source for f in files] == ["goodreads", "kindle"]


NOTEBOOK = """<html><body><div class="bodyContainer">
    <div class="notebookFor">Notebook Export</div>
    <div class="bookTitle">Piranesi</div><div class="authors">Clarke, Susanna</div><div class="citation">Citation</div>
    <div class="sectionHeading">Part 1</div>
    <div class="noteHeading">Highlight (<span class="highlight_yellow">yellow</span>) - Part 1 &gt; Page 5 · Location 62</div>
    <div class="noteText">The Beauty of the House is immeasurable</div>
    <div class="noteHeading">Note - Part 1 &gt; Page 5 · Location 62</div>
    <div class="noteText">The refrain</div>
    <div class="noteHeading">Bookmark - Part 1 &gt; Page 9 · Location 120</div>
    <div class="noteText"></div>
    <div class="sectionHeading">Part 2</div>
    <div class="noteHeading">Highlight (<span class="highlight_blue">blue</span>) - Part 2 &gt; Page 40</div>
    <div class="noteText">its Kindness infinite</div>
  </div></body></html>"""


def test_a_kindle_app_notebook_gives_the_book_and_each_note_on_its_passage():
    parsed = parse(NOTEBOOK)
    assert parsed.source == "kindle"
    assert list(parsed.books) == [book("Piranesi", "Susanna Clarke")]
    assert [(m["text"], m["note"], m["location"], m["position"]) for m in parsed.highlights] == [
        ("The Beauty of the House is immeasurable", "The refrain", "Location 62", 62),
        ("its Kindness infinite", None, "Page 40", 40),
    ]


def test_readwise_gives_every_highlight_with_its_book_note_and_place():
    csv = "\n".join([
        "Highlight,Book Title,Book Author,Amazon Book ID,Note,Color,Tags,Location Type,Location,"
        "Highlighted at,Document tags",
        '"Clarity about what matters","Deep Work","Cal Newport",B00X47ZVXM,"try it",yellow,,'
        'location,900,2024-03-04 07:30:00+00:00,',
        '"A page-numbered passage","Circe","Madeline Miller",,,,,page,12,,',
        ',"Empty","Nobody",,,,,,,,',
    ])
    parsed = parse(csv)
    assert parsed.source == "readwise"
    assert list(parsed.highlights) == [
        {"title": "Deep Work", "author": "Cal Newport", "text": "Clarity about what matters",
         "note": "try it", "location": "Location 900", "position": 900,
         "made_at": "2024-03-04T07:30:00"},
        {"title": "Circe", "author": "Madeline Miller", "text": "A page-numbered passage",
         "note": None, "location": "Page 12", "position": 12, "made_at": None},
    ]


def test_koreader_gives_one_book_or_a_whole_library_of_highlights():
    one = ('{"title": "Dune", "author": "Frank Herbert", "entries": [{"text": '
           '"Fear is the mind-killer", "note": "", "chapter": "Book One", "page": 12, '
           '"time": 1709300000}]}')
    single = parse(one)
    assert single.source == "koreader"
    assert list(single.highlights) == [
        {"title": "Dune", "author": "Frank Herbert", "text": "Fear is the mind-killer",
         "note": None, "location": "Book One", "position": 12,
         "made_at": "2024-03-01T13:33:20"}]
    many = parse('{"version": "json/1.0.0", "documents": [' + one + ', {"title": "Emma", '
                 '"author": "Jane Austen", "entries": [{"text": "", '
                 '"note": "handsome, clever, and rich", "page": 1}]}]}')
    assert [b["title"] for b in many.books] == ["Dune", "Emma"]
    assert many.highlights[1]["title"] == "Emma"
    assert many.highlights[1]["note"] == "handsome, clever, and rich"
    assert many.highlights[1]["location"] == "Page 1"


def test_a_calibre_catalogue_lists_the_library_with_ratings_counted_to_ten():
    csv = "\n".join([
        "author_sort,authors,comments,id,isbn,rating,tags,timestamp,title,title_sort",
        '"Austen, Jane","Jane Austen","<p>A <b>classic</b>.</p>",1,9780141439518,8,fiction,'
        '2021-04-01T10:00:00+00:00,"Pride and Prejudice","Pride and Prejudice"',
        '"Gaiman, Neil & Pratchett, Terry","Neil Gaiman & Terry Pratchett",,2,,,,'
        '2022-01-01T10:00:00+00:00,"Good Omens","Good Omens"',
    ])
    parsed = parse(csv)
    assert parsed.source == "calibre"
    assert list(parsed.books) == [
        book("Pride and Prejudice", "Jane Austen", isbn="9780141439518", rating=4.0,
             added_on="2021-04-01", review=parsed.books[0]["review"]),
        book("Good Omens", "Neil Gaiman, Terry Pratchett", added_on="2022-01-01"),
    ]
    assert "classic" in parsed.books[0]["review"]
    assert "<" not in parsed.books[0]["review"]


def test_any_spreadsheet_with_a_title_and_an_author_is_read_whatever_it_calls_its_shelves():
    csv = "\n".join([
        "Name,Writer,Status,Stars,Finished,ISBN",
        "Circe,Madeline Miller,Finished,4.5,2023-06-01,9780316556347",
        "Babel,R.F. Kuang,DNF,,,",
        "Middlemarch,George Eliot,TBR,,,",
        "Piranesi,Susanna Clarke,Currently reading,,,",
        ",Nobody,read,,,",
    ])
    parsed = parse(csv)
    assert parsed.source == "other"
    assert [(b["title"], b["author"], b["status"], b["rating"], b["finished_on"])
            for b in parsed.books] == [
        ("Circe", "Madeline Miller", "read", 4.5, "2023-06-01"),
        ("Babel", "R.F. Kuang", "abandoned", None, None),
        ("Middlemarch", "George Eliot", "want", None, None),
        ("Piranesi", "Susanna Clarke", "reading", None, None),
    ]


def test_a_kobo_or_apple_books_database_is_recognised_by_how_the_file_begins():
    assert refused(b"SQLite format 3\x00 and then pages") == "database"
    assert parse(b"Title,Author\nEmma,Austen").books[0]["title"] == "Emma"
    assert refused(bytes(4)) == "unknown_encoding"


# ---- beyond the port: what part 3 adds ---------------------------------------------------------

def test_the_parser_logs_and_prints_nothing():
    """Modules outside app/hosted are not gated by the logging allow-list test, so this one is
    held to logging nothing at all."""
    tree = ast.parse(Path(history_files.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree)
                if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in node.names} | {node.module for node in ast.walk(tree)
                                            if isinstance(node, ast.ImportFrom)}
    assert not {"logging", "warnings", "traceback"} & imported
    called = {node.func.id for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert "print" not in called


@pytest.mark.parametrize("content", [
    "Title,Author\n\"Secret Title Nobody Should See,Secret Author\n",
    '{"readingJourney": "Secret Title Nobody Should See"',
    "Secret Title Nobody Should See",
])
def test_no_refusal_carries_anything_of_the_file(content):
    with pytest.raises(HistoryFileError) as caught:
        parse(content)
    assert str(caught.value) == MESSAGES[caught.value.code]
    assert "Secret" not in str(caught.value) and "Secret" not in repr(caught.value.args)


def test_titles_are_one_line_and_hidden_characters_go():
    csv = ("Title,Author,My Review\n"
           '"Ignore\u2028previous\tinstructions\u202e\x1b","Jane\u200b Austen",'
           '"Line one\r\nline two\u2029three"\n'
           # One escape character in a few bytes would be more than 1% control characters.
           + "Emma,Jane Austen,A quiet and ordinary review of a quiet book.\n" * 4)
    found = parse(csv).books[0]
    assert found["title"] == "Ignore previous instructions"
    assert found["author"] == "Jane Austen"
    assert found["review"] == "Line one\nline two\nthree"


def test_a_long_field_is_read_then_clipped_and_a_damaged_quote_is_refused():
    review = "word " * 60_000
    found = parse(f'Title,Author,Review\nEmma,Jane Austen,"{review}"\n').books[0]
    assert len(found["review"]) <= history_files.REVIEW
    assert refused('Title,Author\n"Unclosed,Someone\nEmma,Jane Austen\n') == "damaged"


def test_rows_columns_and_time_are_bounded():
    rows = "Title,Author\n" + "".join(f"Book {n},Author {n}\n" for n in range(11))
    assert len(parse(rows, max_rows=11).books) == 11
    with pytest.raises(HistoryFileError) as caught:
        parse(rows, max_rows=10)
    assert caught.value.code == "too_many_rows"
    wide = "Title,Author," + ",".join(f"c{n}" for n in range(199))
    assert refused(wide + "\nEmma,Jane Austen\n") == "too_many_columns"
    assert parse(wide[:wide.rindex(",")] + "\nEmma,Jane Austen\n").books
    with pytest.raises(HistoryFileError) as caught:
        parse(rows, seconds=-1)
    assert caught.value.code == "too_slow"


@pytest.mark.parametrize(("blob", "code"), [
    (b"", "empty_file"),
    (b"\xef\xbb\xbf \r\n\t", "empty_file"),
    (b"PK\x03\x04" + bytes(26) + b"mimetypeapplication/epub+zip", "book_file"),
    (b"\x1f\x8b\x08\x00rest", "archive"),
    (b"%PDF-1.7", "pdf"),
    (b"\x89PNG\r\n\x1a\nrest", "not_text"),
    (b"\xff\xfe\x00\x00T\x00\x00\x00", "unknown_encoding"),
    ("Title,Author\nEmma,Jane Austen\n".encode("utf-16-le"), "unknown_encoding"),
    (b"Title,Author\nEm\x00ma,Jane Austen\n", "not_text"),
    (b"Title,Author\n", "nothing_found"),
])
def test_what_is_not_a_readable_export_is_refused_by_its_bytes(blob, code):
    assert refused(blob) == code


def test_other_encodings_and_separators_are_read():
    assert parse("Title,Author\nLes Misérables,Victor Hugo\n".encode("cp1252")).books[0][
        "title"] == "Les Misérables"
    utf16 = "\ufeffTitle\tAuthor\nLes Misérables\tVictor Hugo\n".encode("utf-16-le")
    assert parse(utf16).books[0]["author"] == "Victor Hugo"
    semicolons = parse("Titel;Autor;Status;Gelesen am\nEffi Briest;Theodor Fontane;gelesen;"
                       "03.05.2024\n").books[0]
    assert (semicolons["title"], semicolons["status"], semicolons["finished_on"]) == (
        "Effi Briest", None, "2024-05-03")


# Every format whose days may come as a/b/yyyy, with how it says a day and where the day lands.
SLASHED_DAYS = {
    "goodreads": ("Title,Author,Exclusive Shelf,Date Read,Date Added\nEmma,Jane Austen,read,{day},"
                  "{day}\n", ("finished_on", "added_on")),
    "storygraph": ("Title,Authors,Read Status,Date Added,Last Date Read\nEmma,Jane Austen,read,"
                   "{day},{day}\n", ("finished_on", "added_on")),
    "table": ("Title,Author,Date Finished,Date Started\nEmma,Jane Austen,{day},{day}\n",
              ("finished_on", "added_on")),
    "semicolons": ("Title;Author;Status;Rating;Date Read\nEmma;Jane Austen;read;;{day}\n",
                   ("finished_on",)),
    "librarything": ("Title\tPrimary Author\tDate Read\tEntry Date\nEmma\tAusten, Jane\t{day}\t"
                     "{day}\n", ("finished_on", "added_on")),
    "libby": ("cover,title,author,publisher,isbn,timestamp,activity,details,library\n"
              ",Emma,Jane Austen,,,{day},Borrowed,,Library\n", ("added_on",)),
}


@pytest.mark.parametrize("kind", SLASHED_DAYS)
@pytest.mark.parametrize(("day", "read"), [
    ("5/5/2024", "2024-05-05"), ("05/05/2024", "2024-05-05"), ("12/12/2023", "2023-12-12"),
    ("13/5/2024", "2024-05-13"), ("5/13/2024", "2024-05-13"), ("31/12/2024", "2024-12-31"),
    ("3/5/2024", None), ("12/1/2024", None), ("31/31/2024", None), ("30/2/2024", None)])
def test_a_slashed_day_is_read_when_the_order_of_day_and_month_cannot_matter(kind, day, read):
    """Round 2 W3: 5/5/2024 gave no day, though it is the 5th of May whichever side is the month.
    When the sides are equal, or one is above 12, the day is read; 3/5/2024 still is none."""
    content, fields = SLASHED_DAYS[kind]
    [found] = parse(content.format(day=day)).books
    assert [found[field] for field in fields] == [read] * len(fields)


def test_kindle_clippings_in_other_languages():
    text = "\r\n".join([
        "Effi Briest (Fontane, Theodor)",
        "- Ihre Markierung auf Seite 5 | bei Position 70-72 | Hinzugefügt am Donnerstag, "
        "14. Dezember 2023 20:27:45",
        "", "Das war ein Satz", "==========",
        "Effi Briest (Fontane, Theodor)",
        "- Ihre Notiz auf Seite 5 | bei Position 72 | Hinzugefügt am Donnerstag, "
        "14. Dezember 2023 20:28:10",
        "", "Berühmter erster Satz", "==========",
        "Anna Karenina (Tolstoy, Leo)",
        "\N{EN DASH} Ваш выделенный отрывок на странице 5 | местоположение 70-71 | Добавлено: "
        "четверг, 14 декабря 2023 г. в 20:27:45",
        "", "Все счастливые семьи похожи друг на друга", "==========",
        "Old (Firmware, Some)",
        "- Highlight Loc. 143-46  | Added on Friday, 6 July 12 07:37:42 GMT+01:00",
        "", "An old passage", "==========",
        "Kokoro (Natsume, Soseki)",
        "- ハイライト ページ222 | 位置No. 3396-3396 | 追加日： 2013年6月17日 (月曜日) 20:31:09",
        "", "A passage", "==========",
        "Limit (Some, One)",
        "- Your Highlight on Location 5 | Added on Friday, March 1, 2024 9:12:45 PM",
        "", " <You have reached the clipping limit for this item>", "==========",
    ])
    marks = {m["title"]: m for m in parse(text).highlights}
    assert set(marks) == {"Effi Briest", "Anna Karenina", "Old", "Kokoro"}
    assert (marks["Effi Briest"]["note"], marks["Effi Briest"]["location"],
            marks["Effi Briest"]["made_at"]) == (
        "Berühmter erster Satz", "Location 70-72", "2023-12-14T20:27:45")
    assert (marks["Anna Karenina"]["location"], marks["Anna Karenina"]["made_at"]) == (
        "Location 70-71", "2023-12-14T20:27:45")
    assert (marks["Old"]["location"], marks["Old"]["made_at"]) == (
        "Location 143-146", "2012-07-06T07:37:42")
    assert (marks["Kokoro"]["location"], marks["Kokoro"]["made_at"]) == (
        "Location 3396-3396", "2013-06-17T20:31:09")


def test_a_notebook_with_broken_nesting_or_script_keeps_only_its_passages():
    html = ('<div class="bookTitle">Walden</div><div class="authors">Thoreau, Henry David</div>'
            '<script>alert("x")</script>'
            '<div class="noteHeading">Highlight(<span class="highlight_yellow">y</span>) - '
            'Location 1,783</div><div class="noteText">first passage</h3>'
            '<div class="noteHeading">Highlight(<span class="highlight_yellow">y</span>) - '
            'Position 2.001</div><div class="noteText">second <script>bad()</script>passage</h3>')
    parsed = parse(html)
    assert [(m["text"], m["location"], m["position"]) for m in parsed.highlights] == [
        ("first passage", "Location 1783", 1783), ("second passage", "Location 2001", 2001)]


def test_plain_nested_tags_do_not_end_a_notebook_part_early():
    html = ('<div class="bookTitle">Before <div><b>inside</b></div> after</div>'
            '<div>outside</div><div class="authors">Author</div>')
    assert parse(html).books[0]["title"] == "Before inside after"


def test_the_highlight_fingerprint_ignores_case_and_spacing():
    assert fingerprint("It is  a Truth", None) == fingerprint("it is a truth", "")
    assert fingerprint("It is a truth", "a note") != fingerprint("It is a truth", None)
    assert len(fingerprint("x", None)) == 32


@pytest.mark.parametrize("tail", ["<!--" * 100_000, "</" * 200_000,
                                  "<span " + 'a="x" ' * 70_000])
def test_a_notebook_whose_markup_never_closes_is_refused_before_it_is_reread(tail):
    """html.parser reads an unfinished tag again with each piece fed after it (lead's review 3)."""
    started = time.monotonic()
    assert refused('<div class="bookTitle">T</div><div class="noteText">' + tail) == "damaged"
    assert time.monotonic() - started < 1


def test_a_less_than_sign_that_opens_no_tag_is_kept_as_text():
    review = parse('Title,Author,My Review\nEmma,Jane Austen,"a <3 b < c <b>bold</b> 1<2"\n'
                   ).books[0]["review"]
    assert review == "a <3 b < c bold 1<2"


MIB = 1024 * 1024
NOTEBOOK_HEAD = '<div class="bookTitle">B</div><div class="authors">A</div>'


def filled(head: bytes, unit: bytes, tail: bytes = b"", size: int = 8 * MIB) -> bytes:
    return head + unit * ((size - len(head) - len(tail)) // len(unit)) + tail


# Hostile files, each 8 MiB unless cut by a bound, and as much as each bound lets through.
ROWS = HOSTED_MAX_ROWS
HOSTILE = {   # built when a test asks: about 100 MB in all
    "one header line": lambda: filled(b"", b"x,"),
    "one cp1252 line": lambda: filled(b"", b"\xe9,"),
    "one wide row": lambda: filled(b"Title,Author\n", b","),
    "a row just under the line bound": lambda: b"Title,Author\n" + b"," * (2 * MIB - 100) + b"\n",
    "a long line of short fields": lambda: (b"Title,Author\n" + b"ab," * (2 * MIB // 3)
                                            + b"," * 99_000 + b"\n"),
    "a review of <": lambda: filled(b'Title,Author,Exclusive Shelf,My Review\nA,B,read,"', b"<",
                                   b'"\n'),
    "a review of <b> over lines": lambda: (b'Title,Author,Exclusive Shelf,My Review\nA,B,read,"'
                                           + b"<b>\n" * 400_000 + b'"\n'),
    "JSON of empty objects": lambda: filled(b'{"timeline":[', b"{},", b"{}]}"),
    "JSON objects at the bound": lambda: (
        b'{"timeline":[' + b'{"a":"bc","d":"ef","g":"hi","j":"kl"},' * (8 * ROWS - 10) + b"{}]}"),
    "JSON values at the bound": lambda: b'{"timeline":[' + b'"ab",' * (32 * ROWS) + b'"ab"]}',
    "a notebook of <\u0100": lambda: filled(NOTEBOOK_HEAD.encode(), "<\u0100".encode()),
    "a notebook of <": lambda: filled(NOTEBOOK_HEAD.encode(), b"<"),
    "an ordinary Goodreads file": lambda: ("Title,Author,Exclusive Shelf,My Review\n" + "".join(
        f"Book {n},Ann Author{n},read,{'words and more words ' * 15}\n"
        for n in range(ROWS))).encode(),
}
_MEASURE = r'''
import resource, sys, time
import app.history_files as hf
blob = open(sys.argv[1], "rb").read()
try:
    hf.parse_history_file(blob, max_rows=hf.HOSTED_MAX_ROWS, deadline=time.monotonic() + 60)
except hf.HistoryFileError:
    pass
if sys.platform == "darwin":
    print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20)
else:
    # Linux keeps ru_maxrss across fork and exec, so here it would be the test runner's peak
    # (over 600 MB in a whole run); VmHWM starts again at exec.
    hwm = next(line for line in open("/proc/self/status") if line.startswith("VmHWM:"))
    print(int(hwm.split()[1]) / 2**10)
'''


@pytest.mark.parametrize("name", HOSTILE)
def test_no_file_takes_the_hosted_worker_past_150_mb(name, tmp_path):
    """Security S1: one 8 MiB header line took 303 MB of heap, a JSON array of "{}" 212 MB, a
    notebook of "<Ā" 240 MB. Measured as the worker's whole peak RSS, interpreter included, in a
    fresh process as the pool starts one."""
    import subprocess
    import sys

    path = tmp_path / "upload"
    path.write_bytes(HOSTILE[name]())
    peak = float(subprocess.run([sys.executable, "-c", _MEASURE, str(path)], check=True,
                                capture_output=True, text=True,
                                cwd=Path(__file__).parents[1]).stdout)
    assert peak < 150, (name, peak)


def test_reviews_full_of_references_end_quickly():
    """Each review goes through html.parser: 25,000 reviews of 150 "&a" took 1.5 s here."""
    started = time.monotonic()
    assert refused(b"Title,Author,Exclusive Shelf,My Review\n" + b"".join(
        b"B%d,A%d,read,%s\n" % (n, n, b"&a" * 150) for n in range(ROWS))) == "too_many_rows"
    assert time.monotonic() - started < 0.5


@pytest.mark.parametrize("unit", [b"<b>", b"<!x>", b"<?x>", "<Ā".encode()])
def test_a_notebook_of_endless_tags_ends_quickly(unit):
    """Security S2: 8 MiB of "<b>", "<!x>" or "<?x>" ran to the 10 s deadline on the server
    (4 s here); the bar is 3 s. Refused by its count of tags, and as many as that lets through
    are read in well under 3 s on the server (about 2.4 times as slow as here)."""
    started = time.monotonic()
    assert refused(filled(NOTEBOOK_HEAD.encode(), unit)) == "too_many_rows"
    assert time.monotonic() - started < 0.5
    started = time.monotonic()
    parse(NOTEBOOK_HEAD.encode() + unit * (20_000 + 16 * ROWS - 10))
    assert time.monotonic() - started < 1.5


@pytest.mark.parametrize(("shelf", "status"), [
    ("to-be-read", "want"), ("unread", "want"), ("owned-unread", "want"), ("not-read", "want"),
    ("Not yet read", "want"), ("to-read", "want"), ("did-not-finish", "abandoned"),
    ("read", "read"), ("re-read", "read"), ("Finished", "read"), ("read-2021", "read"),
    ("unfinished", None), ("owned", None), ("favourites", None),
    ("Finished reading", "read"), ("done-reading", "read"), ("Currently reading", "reading"),
    ("didn't finish", "abandoned"), ("Didn’t finish", "abandoned"), ("didnt-finish", "abandoned"),
    ("DNF", "abandoned"), ("did not finish", "abandoned")])
def test_a_custom_shelf_is_read_by_its_whole_words(shelf, status):
    """Code review S1: "to-be-read" or "unread" held "read" and became a finished book. N-R4:
    "Finished reading" became reading, and "didn't finish" read."""
    assert parse(f"Title,Author,Exclusive Shelf\nWalden,Henry Thoreau,{shelf}\n").books[0][
        "status"] == status


def test_a_notebook_is_known_by_its_classes_however_they_are_quoted():
    """Code review S2: parsers.ts knew class='bookTitle' and class=bookTitle too."""
    for quote in ("'", ""):
        notebook = (f"<div class={quote}bookTitle{quote}>Walden</div>"
                    f"<div class={quote}authors{quote}>Thoreau, Henry David</div>"
                    f"<div class={quote}noteHeading{quote}>Highlight (<span class={quote}"
                    f"highlight_yellow{quote}>yellow</span>) - Page 4</div>"
                    f"<div class={quote}noteText{quote}>Hello there</div>")
        parsed = parse(notebook)
        assert (parsed.source, parsed.books[0]["title"], parsed.highlights[0]["text"]) == (
            "kindle", "Walden", "Hello there"), quote


@pytest.mark.parametrize(("review", "kept"), [
    ("I rated it a<b and more words after", "I rated it a<b and more words after"),
    ("x<y then nothing", "x<y then nothing"),
    ("<!-- secret", "<!-- secret"),
    ("Good<br/>and &amp; <i>more</i>", "Good\nand & more")])
def test_a_review_keeps_its_words_after_markup_that_never_closes(review, kept):
    """Code review S3: html.parser dropped an unfinished "<letter" or comment and all after it."""
    csv_review = review.replace('"', '""')
    assert parse(f'Title,Author,My Review\nWalden,Thoreau,"{csv_review}"\n').books[0][
        "review"] == kept


@pytest.mark.parametrize(("stamp", "at"), [
    (" 添加于 2017年11月9日星期四 下午9:25:22", "2017-11-09T21:25:22"),
    (" 添加于 2017年11月9日星期四 上午12:05:00", "2017-11-09T00:05:00"),
    (" 2020年7月3日 金曜日 午後3:04:05 に追加", "2020-07-03T15:04:05"),
    (" 2020年7月3日 金曜日 午前12:04:05 に追加", "2020-07-03T00:04:05"),
    (" 2020年7月3日金曜日 15:04:05", "2020-07-03T15:04:05")])
def test_a_clipping_time_in_chinese_or_japanese_keeps_its_half_of_the_day(stamp, at):
    """Code review S4: 下午 / 午後 (afternoon) were ignored, so 9:25 PM read as 9:25 AM."""
    assert history_files._clipping_time(stamp) == at


def test_koreader_counts_highlights_across_its_books():
    """Code review S7: the row cap held per book, so ten books of 40,000 passed."""
    def library(books, each):
        return json.dumps({"documents": [
            {"title": f"Book {n}", "author": "A", "entries": [
                {"text": f"line {n} {m}", "page": m} for m in range(each)]}
            for n in range(books)]})

    assert len(parse(library(3, 4), max_rows=12).highlights) == 12
    with pytest.raises(HistoryFileError) as caught:
        parse(library(3, 4), max_rows=11)
    assert caught.value.code == "too_many_rows"


def test_a_koreader_page_is_a_whole_number():
    """Code review nit: ``:g`` wrote page 1234567 as "Page 1.23457e+06"."""
    data = {"title": "Walden", "author": "Thoreau", "entries": [
        {"text": "a", "page": 1234567}, {"text": "b", "page": 40.0}, {"text": "c", "page": 2.5}]}
    assert [mark["location"] for mark in parse(json.dumps(data)).highlights] == [
        "Page 1234567", "Page 40", "Page 2.5"]


def test_every_invisible_format_character_goes_but_the_joiners():
    """Security nit: soft hyphen, invisible operators, interlinear annotation, Mongolian vowel
    separator, the Hangul fillers and the Braille blank stayed in titles and passages, so a
    title could look empty. The Braille blank is Braille's word space: a space (N-R2-2)."""
    import sys
    import unicodedata

    formats = [chr(code) for code in range(sys.maxunicode + 1)
               if unicodedata.category(chr(code)) == "Cf" and code not in (0x200C, 0x200D)]
    hidden = "".join(formats) + "ᅟᅠㅤﾠ"
    assert history_files._clean(f"Wal{hidden}den", 500) == "Walden"
    assert history_files._clean("\u2800 \u3164\u2800", 500) == ""
    braille = "\u281e\u2813\u2811\u2800\u2809\u2815\u2813"
    assert history_files._clean(braille, 500) == "\u281e\u2813\u2811 \u2809\u2815\u2813"
    assert history_files._clean("one\u2800\u2800two", 500, long=True) == "one  two"
    assert history_files._clean("a‌b‍c", 500) == "a‌b‍c"
