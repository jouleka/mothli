"""The reader's list as a file in Goodreads' columns (ADR 0068): it comes back the same through
Mothli's own import, and a title on the shelf and in the history is one row."""
import csv
import io
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from _epub import epub_ncx
from app.config import Settings
from app.history_export import make_library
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


def on_shelf(number, title, author="Ann Writer", *, read=True, source="upload"):
    return {"book_id": f"bk{number}", "title": title, "author": author, "source": source,
            "added_at": "2026-02-02T00:00:00", "read": read}


@pytest.mark.parametrize(("history", "shelf", "expected"), [
    # Volumes told apart by a subtitle, and one whose name begins with another's.
    ([("The Ring: Volume II", "")],
     [on_shelf(1, "The Ring: Volume I"), on_shelf(2, "The Ring: Volume II", read=False)],
     ["The Ring: Volume II | to-read", "The Ring: Volume I | read 2026/03/04"]),
    ([("Saga, Part 1", "")], [on_shelf(1, "Saga, Part 10")],
     ["Saga, Part 1 | to-read", "Saga, Part 10 | read 2026/03/04"]),
    # Volumes told apart in brackets.
    ([("War (Volume 1)", "")], [on_shelf(1, "War (Volume 2)")],
     ["War (Volume 1) | to-read", "War (Volume 2) | read 2026/03/04"]),
    # A free-library number guessed from a title without its subtitle.
    ([("Essays — Volume 02", "")], [on_shelf(1, "Essays — Volume 16", source="gutenberg:3600")],
     ["Essays — Volume 02 | to-read", "Essays — Volume 16 | read 2026/03/04"]),
    # A series and one book of it.
    ([("The Ring", "")], [on_shelf(1, "The Ring: The Two Towers")],
     ["The Ring | to-read", "The Ring: The Two Towers | read 2026/03/04"]),
    # The reader's own link goes before a like name, whichever title comes first.
    ([("Emma", ""), ("Emma (Penguin ed.) annotated", "bk1")], [on_shelf(1, "Emma")],
     ["Emma (Penguin ed.) annotated | read 2026/03/04", "Emma | to-read"]),
    # Two titles the reader linked to one book are both that book.
    ([("Emma", "bk1"), ("Emma annotated", "bk1")], [on_shelf(1, "Emma")],
     ["Emma | read 2026/03/04", "Emma annotated | read 2026/03/04"]),
    # Read elsewhere, with a copy here not yet opened.
    ([("Emma", "", "Ann Writer", "read")], [on_shelf(1, "Emma", read=False)], ["Emma | read"]),
    # Authors of one surname, and none at all.
    ([], [on_shelf(1, "Poems", "Emily Brontë"), on_shelf(2, "Poems", "Anne Brontë", read=False)],
     ["Poems | read 2026/03/04", "Poems | to-read"]),
    ([("Poems", "", "")], [on_shelf(1, "Poems", None), on_shelf(2, "Poems", None, read=False)],
     ["Poems | to-read", "Poems | read 2026/03/04", "Poems | to-read"]),
    # One book: the same name but for case, accents and punctuation, and two copies of it.
    ([("Émile: (Or) on Education", "", "J.-J. Rousseau")],
     [on_shelf(1, "EMILE - Or, On Education", "J. J. Rousseau", read=False),
      on_shelf(2, "Emile, or On Education", "J.J. Rousseau")], ["Émile: (Or) on Education | read 2026/03/04"]),
    ([("Programming in C", "")], [on_shelf(1, "Programming in C++")],
     ["Programming in C | to-read", "Programming in C++ | read 2026/03/04"]),
    ([], [on_shelf(1, "Emma", source="gutenberg:158", read=False),
          on_shelf(2, "Emma: A Novel", source="gutenberg:158")], ["Emma | read 2026/03/04"]),
])
def test_only_one_and_the_same_book_is_one_row(history, shelf, expected):
    def entry(title, own, author="Ann Writer", status="want"):
        return {"title": title, "author": author, "own_book_id": own or None, "classic_id": "3600",
                "status": status, "finished_on": None, "added_on": "2020-01-01", "created_on": "2020-01-01"}
    pages = [[entry(*said) for said in history]]
    progress = {book["book_id"]: {"counter": int(book["read"]), "begun": book["read"], "last_read":
                                  "2026-03-04" if book["read"] else None} for book in shelf}
    catalog = SimpleNamespace(list_books=lambda: shelf, shelf_progress=lambda: progress)
    chapters = {book["book_id"]: [{"ordinal": 1, "title": "One"}] for book in shelf}
    written = list(csv.DictReader(io.StringIO(make_library(pages, catalog, chapters).read().decode())))
    assert [f"{row['Title']} | {row['Exclusive Shelf']} {row['Date Read']}".strip()
            for row in written] == expected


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
        return book
    shelve("The Ring: First Part", read=2)
    shelve("The Ring: Second Part", read=0)
    shelve("Marked Only", read=2, source="told")
    (Path(c.app.state.settings.data_dir) / "books" / shelve("Never Opened") / "atoms.json").write_text("[]")
    bring(c, HEADER + "The Ring: Second Part,Ann Writer,,,4,,2020/01/01,to-read,Good.\n"
                      "Given Up,Ann Writer,,,0,,2020/01/01,did-not-finish,\n")
    today = time.strftime("%Y/%m/%d", time.gmtime())
    content, written = rows(c)
    assert [(row["Title"], row["Exclusive Shelf"], row["Date Read"], row["Date Added"], row["My Rating"],
             row["Read Count"]) for row in written] == [
        ("Given Up", "did-not-finish", "", "2020/01/01", "0", "0"),
        ("The Ring: Second Part", "currently-reading", "", "2020/01/01", "4", "1"),
        ("The Ring: First Part", "read", today, today, "0", "1"),
        ("Marked Only", "read", "", today, "0", "1"),
        ("Never Opened", "to-read", "", today, "0", "0")]
    # Mothli's import keeps the first of the two parts: the one with the reader's stars.
    c.delete("/api/history")
    bring(c, content.decode())
    back = c.get("/api/history").json()["entries"]
    assert [(entry["title"], entry["rating"]) for entry in back if "Ring" in entry["title"]] == [
        ("The Ring: Second Part", 4)]
