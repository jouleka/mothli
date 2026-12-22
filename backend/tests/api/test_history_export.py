"""The reader's list as a file in Goodreads' columns (ADR 0068): it comes back the same through
Mothli's own import, and a title on the shelf and in the history is one row."""
import csv
import io
import time

import pytest
from fastapi.testclient import TestClient

from _epub import epub_ncx
from app.config import Settings
from app.history_files import parse_history_file
from app.main import create_app

HEADER = "Title,Author,ISBN,ISBN13,My Rating,Date Read,Date Added,Exclusive Shelf,My Review\n"


@pytest.fixture
def c(tmp_path):
    settings = Settings(_env_file=None, allow_stub=True, reader_page_context=True, reader_memory_ingest=False,
                        data_dir=str(tmp_path / "data"))
    with TestClient(create_app(settings)) as client:
        yield client


def bring(c, content, name="export.csv"):
    assert c.post("/api/history/upload", files={"file": (name, content.encode(), "text/csv")}).status_code == 200


def rows(c):
    answer = c.get("/api/history/export")
    assert answer.headers["content-disposition"].startswith('attachment; filename="mothli-library-')
    return answer.content, list(csv.DictReader(io.StringIO(answer.text, newline="")))


def test_the_file_brought_back_in_gives_the_same_books(c):
    source = HEADER + (
        'Pride and Prejudice,Jane Austen,,"=""9780141439518""",5,2024/05/03,2024/04/01,read,'
        '"Still ""the"" best,<br/><br/>really. AT&amp;T &amp;amp; 1 &lt; 2, a&lt;b, &amp;copy2020"\n'
        'Der Prozeß,Franz Kafka,"=""0141439513""",,4.5,2023/01/02,2023/01/01,did-not-finish,\n'
        "ノルウェイの森,村上春樹,,,0,,2022/02/02,currently-reading,- slow start\n"
        "Мастер и Маргарита,Михаил Булгаков,,,0,,2022/02/03,to-read,\n")
    bring(c, source)
    bring(c, "Deep Work (Newport, Cal)\r\n- Your Highlight on Location 40\r\n\r\nClarity\r\n==========\r\n",
          "My Clippings.txt")
    content, written = rows(c)
    deadline = time.monotonic() + 10
    before = parse_history_file(source.encode(), max_rows=10, deadline=deadline).books
    after = parse_history_file(content, max_rows=10, deadline=deadline)
    assert after.source == "goodreads"
    *listed, unsorted = after.books
    assert before[0]["review"] == 'Still "the" best,\n\nreally. AT&T &amp; 1 < 2, a<b, &copy2020'
    assert before[2]["review"] == "- slow start"
    # Words a spreadsheet would run get a "'" in front, which stays when they come back.
    assert listed == [{**book, "review": "'- slow start"} if book is before[2] else book for book in before]
    assert (unsorted["title"], unsorted["author"], unsorted["status"]) == ("Deep Work", "Cal Newport", None)
    assert [row["Exclusive Shelf"] for row in written] == [
        "read", "did-not-finish", "currently-reading", "to-read", "unsorted"]


def test_a_book_on_the_shelf_and_in_the_history_is_one_row(c):
    def shelve(title, *, read=None, source="read"):
        chapters = [(f"c{n}.xhtml", f"Chapter {n}", f"Chapter {n}", f"{title} goes on. " * 12) for n in (1, 2)]
        blob = epub_ncx([*chapters, ("i.xhtml", "Index", "Index", "words " * 20)], title=title, author="Ann Writer")
        book = c.post("/api/books", files={"file": ("b.epub", blob, "application/epub+zip")}).json()["book_id"]
        if read is not None:
            catalog = c.app.state.catalog
            catalog.set_bookmark(book, read)
            catalog.add_read_range(book, incarnation=catalog.get_book(book)["incarnation"], atom=1,
                                   start=0, end=50, source=source)
    shelve("The Ring: First Part", read=2)
    shelve("The Ring: Second Part", read=0)
    shelve("Marked Only", read=2, source="told")
    shelve("Never Opened")
    bring(c, HEADER + "The Ring: Second Part,Ann Writer,,,4,,2020/01/01,to-read,Good.\n"
                      "Given Up,Ann Writer,,,0,,2020/01/01,did-not-finish,\n")
    today = time.strftime("%Y/%m/%d", time.gmtime())
    _content, written = rows(c)
    assert [(row["Title"], row["Exclusive Shelf"], row["Date Read"], row["Date Added"], row["My Rating"])
            for row in written] == [
        ("The Ring: Second Part", "currently-reading", "", "2020/01/01", "4"),
        ("Given Up", "did-not-finish", "", "2020/01/01", "0"),
        ("The Ring: First Part", "read", today, today, "0"),
        ("Marked Only", "read", "", today, "0"),
        ("Never Opened", "to-read", "", today, "0")]
