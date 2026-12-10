"""Reading history imported from other reading apps: each exported file read on this server and
not kept, merged idempotently, matched to the free library, with string ids."""
import random
import string
import time
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient

from _epub import epub_ncx, three_chapter_book
from app import classics
from app.api import classics as classics_api
from app.config import Settings
from app.history import match_key
from app.main import create_app
from tests import history_paging


@pytest.fixture
def c(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, allow_stub=True, data_dir=str(tmp_path / "data"))
    monkeypatch.setattr(classics_api, "fetch_classic", lambda entry, *, max_bytes, client=None: three_chapter_book())
    with TestClient(create_app(settings)) as client:
        yield client


GOODREADS_HEADER = "Title,Author,ISBN13,My Rating,Date Read,Date Added,Exclusive Shelf,My Review\n"
GOODREADS = GOODREADS_HEADER + (
    'Pride and Prejudice,Jane Austen,"=""9780141439518""",5,2021/05/03,2021/04/01,read,Still the best.\n'
    "Crime and Punishment,Fyodor Dostoevsky,,0,,2022/01/09,to-read,\n"
    "The Seven Husbands of Evelyn Hugo,Taylor Jenkins Reid,,4,2023/08/20,,read,\n")


def clipping(heading, meta, body):
    return f"{heading}\r\n- {meta}\r\n\r\n{body}\r\n==========\r\n"


KINDLE = (
    clipping("Pride and Prejudice (Penguin Classics) (Austen, Jane)",
             "Your Highlight on Location 12-13 | Added on Tuesday, April 20, 2021 9:15:00 PM",
             "It is a truth universally acknowledged")
    + clipping("Pride and Prejudice (Penguin Classics) (Austen, Jane)", "Your Note on Location 890",
               "Lizzy at her best")
    + clipping("Deep Work (Newport, Cal)", "Your Highlight on Location 40", "Clarity about what matters"))


def upload(c, content, name="export.csv"):
    blob = content.encode() if isinstance(content, str) else content
    return c.post("/api/history/upload", files={"file": (name, blob, "text/csv")})


def test_titles_from_different_apps_for_one_book_share_a_key():
    assert match_key("Pride and Prejudice (Penguin Classics)", "Austen, Jane") == match_key("Pride and Prejudice", "Jane Austen")
    assert match_key("The Hobbit: or, There and Back Again", "J.R.R. Tolkien") == match_key("Hobbit", "Tolkien, J. R. R.")
    assert match_key("Emma", "Jane Austen") != match_key("Emma", "Alexis Hall")


def test_library_matching_needs_title_and_author_and_forgives_a_spelling():
    assert classics.match_title("Pride and Prejudice", "Jane Austen") == "1342"
    assert classics.match_title("Crime and Punishment", "Fyodor Dostoevsky") == "2554"
    assert classics.match_title("The Great Gatsby", "Fitzgerald, F. Scott") == "64317"
    assert classics.match_title("Emma", "Alexis Hall") is None
    assert classics.match_title("Emma", "") is None
    assert classics.match_title("The Seven Husbands of Evelyn Hugo", "Taylor Jenkins Reid") is None


def test_an_import_lists_the_books_and_says_which_are_free(c):
    counts = upload(c, GOODREADS).json()
    assert counts == {"source": "goodreads", "found": {"books": 3, "highlights": 0},
                      "books_added": 3, "books_updated": 0, "highlights_added": 0, "skipped": 0}
    body = c.get("/api/history").json()
    assert body["books"] == 3 and body["free"] == 2 and body["by_status"]["read"] == 2 and body["by_status"]["want"] == 1
    newest = body["entries"][0]
    assert newest["title"] == "The Seven Husbands of Evelyn Hugo" and newest["classic_id"] is None
    austen = next(entry for entry in body["entries"] if entry["title"] == "Pride and Prejudice")
    assert austen["classic_id"] == "1342" and austen["book_id"] is None and austen["rating"] == 5
    assert austen["sources"] == ["goodreads"] and austen["has_review"] is True
    # once the reader adds it from the library, the history says it is on the shelf
    shelved = c.post("/api/classics/1342").json()["book_id"]
    assert c.get(f"/api/history/{austen['id']}").json()["book_id"] == shelved


def test_importing_twice_adds_nothing_and_a_second_source_fills_gaps(c):
    upload(c, GOODREADS)
    assert upload(c, GOODREADS).json() == {
        "source": "goodreads", "found": {"books": 3, "highlights": 0},
        "books_added": 0, "books_updated": 0, "highlights_added": 0, "skipped": 0}
    counts = upload(c, KINDLE).json()
    assert counts["books_added"] == 1 and counts["highlights_added"] == 3
    assert upload(c, KINDLE).json()["highlights_added"] == 0
    body = c.get("/api/history", params={"only": "highlights"}).json()
    assert body["books"] == 4 and body["highlights"] == 3 and body["with_highlights"] == 2 and body["matches"] == 2
    austen = next(entry for entry in body["entries"] if entry["title"] == "Pride and Prejudice")
    assert austen["highlights"] == 2 and austen["sources"] == ["goodreads", "kindle"]
    detail = c.get(f"/api/history/{austen['id']}").json()
    assert detail["review"] == "Still the best."
    assert [(mark["text"], mark["note"]) for mark in detail["marks"]] == [
        ("It is a truth universally acknowledged", None), ("", "Lizzy at her best")]
    # a wish-list entry becomes "read" when another app says so, but a rating already here is kept
    again = ("Title,Authors,Read Status,Star Rating\n"
             "Crime and Punishment,Fyodor Dostoyevsky,read,4.5\n"
             "Pride and Prejudice,Jane Austen,to-read,2\n")
    assert upload(c, again).json()["books_updated"] == 2
    entries = {entry["title"]: entry for entry in c.get("/api/history").json()["entries"]}
    assert entries["Crime and Punishment"]["status"] == "read" and entries["Crime and Punishment"]["rating"] == 4.5
    assert entries["Pride and Prejudice"]["status"] == "read" and entries["Pride and Prejudice"]["rating"] == 5


# Read books finished in 2024 and 2022, and others with only the day they were added (2025,
# 2023) or no day at all; one wanted book added after all of them.
READ_YEARS = GOODREADS_HEADER + (
    "Finished In March,Ann Writer,,0,2024/03/01,2020/01/01,read,\n"
    "Finished Long Ago,Ann Writer,,0,2022/05/01,2020/01/01,read,\n"
    "Added Lately,Ann Writer,,0,,2025/01/01,read,\n"
    "Finished In January,Ann Writer,,0,2024/01/01,2019/01/01,read,\n"
    "Added Between,Ann Writer,,0,,2023/06/01,read,\n"
    "Never Dated,Ann Writer,,0,,,read,\n"
    "Wanted Lately,Ann Writer,,0,,2026/01/01,to-read,\n")
# Each finished year one run, newest first, then the undated ("Sometime before"), newest added.
READ_ORDER = ["Finished In March", "Finished In January", "Finished Long Ago", "Added Lately",
              "Added Between", "Never Dated"]


def test_the_read_view_keeps_each_finished_year_together_and_the_undated_last(c):
    """Mobile release test P1: the read view heads a year where finished_on's year changes, but
    the page was ordered by finished_on or else added_on, so a book with only an added day fell
    between finished years and "2024" and "Sometime before" were headed again, page after page.
    The other views keep their order, newest of either day first."""
    upload(c, READ_YEARS)
    pages = [c.get("/api/history", params={"status": "read", "offset": offset, "limit": 2}).json()
             for offset in (0, 2, 4)]
    assert [entry["title"] for page in pages for entry in page["entries"]] == READ_ORDER
    assert [entry["title"] for entry in c.get("/api/history").json()["entries"]][:3] == [
        "Wanted Lately", "Added Lately", "Finished In March"]


def test_filtering_searching_and_forgetting(c):
    upload(c, GOODREADS)
    upload(c, KINDLE)
    assert c.get("/api/history", params={"status": "want"}).json()["matches"] == 1
    assert c.get("/api/history", params={"only": "free"}).json()["matches"] == 2
    found = c.get("/api/history", params={"q": "AUSTEN pride"}).json()
    assert found["matches"] == 1
    entry_id = found["entries"][0]["id"]
    assert c.delete(f"/api/history/{entry_id}").status_code == 204
    assert c.get(f"/api/history/{entry_id}").status_code == 404
    assert c.delete(f"/api/history/{entry_id}").status_code == 404
    assert c.get("/api/history").json()["highlights"] == 1
    assert c.delete("/api/history").status_code == 204
    assert c.get("/api/history").json()["books"] == 0


@pytest.mark.parametrize(("send", "code"), [
    ({"files": [("file", ("a.csv", b"Title,Author\nX,Y\n", "text/csv")),
                ("file", ("b.csv", b"Title,Author\nZ,Y\n", "text/csv"))]}, "bad_upload"),
    ({"files": {"other": ("a.csv", b"Title,Author\nX,Y\n", "text/csv")}}, "bad_upload"),
    ({"data": {"file": "Title,Author\nX,Y\n"}}, "bad_upload"),
    ({"json": {"source": "goodreads", "books": [{"title": "X", "author": "Y"}]}}, "bad_upload"),
    ({"files": {"file": ("book.epub", b"PK\x03\x04" + bytes(26) + b"mimetypeapplication/epub+zip",
                         "application/epub+zip")}}, "book_file"),
    ({"files": {"file": ("x.csv", b"SQLite format 3\x00", "text/csv")}}, "database"),
    ({"files": {"file": ("x.csv", b"Title,Author\n\"Unclosed,Y\nZ,Y\n", "text/csv")}}, "damaged"),
    ({"files": {"file": ("x.csv", b"a,b,c\n1,2,3\n", "text/csv")}}, "unknown_format"),
    ({"files": {"file": ("x.csv", b"", "text/csv")}}, "empty_file"),
])
def test_anything_but_one_readable_export_is_refused_with_a_plain_line(c, send, code):
    answer = c.post("/api/history/upload", **send)
    assert answer.status_code == 422
    assert answer.json()["detail"]["code"] == code and answer.json()["detail"]["message"]
    assert c.get("/api/history").json()["books"] == 0


def test_the_old_batch_route_is_gone_and_a_compressed_or_oversized_upload_is_refused(c):
    assert c.post("/api/history/import", json={"source": "goodreads", "books": []}).status_code in (404, 405)
    encoded = c.post("/api/history/upload", files={"file": ("x.csv", b"Title,Author\nX,Y\n", "text/csv")},
                     headers={"Content-Encoding": "gzip"})
    assert encoded.status_code == 415 and encoded.json()["detail"]["code"] == "encoded_upload"
    huge = c.post("/api/history/upload", content=b"x",
                  headers={"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(65 * 1024 * 1024)})
    assert huge.status_code == 413 and huge.json()["detail"]["limit"] == 64 * 1024 * 1024


def test_a_highlight_with_no_words_and_a_book_with_no_real_title_are_left_out(c):
    answer = upload(c, clipping("Deep Work (Newport, Cal)", "Your Highlight on Location 1", "   ")
                    + clipping("(Unknown)", "Your Highlight on Location 2", "orphan"))
    assert answer.status_code == 422 and answer.json()["detail"]["code"] == "nothing_found"
    assert c.get("/api/history").json()["books"] == 0


def test_a_book_the_reader_added_themselves_is_recognised_in_their_history(c):
    # not in the free library: the reader brings their own copy, and the history then opens it
    upload(c, GOODREADS_HEADER + "The Seven Husbands of Evelyn Hugo: A Novel,Taylor Jenkins Reid,,,,,read,\n"
           "Synthetic,Somebody Else,,,,,to-read,\n")
    before = {entry["title"]: entry for entry in c.get("/api/history").json()["entries"]}
    assert all(entry["book_id"] is None and entry["classic_id"] is None for entry in before.values())
    own = epub_ncx([("c1.xhtml", "One", "One", "Evelyn tells her story. " * 30)],
                   title="The Seven Husbands of Evelyn Hugo", author="Taylor Jenkins Reid")
    book_id = c.post("/api/books", files={"file": ("evelyn.epub", own, "application/epub+zip")}).json()["book_id"]
    after = {entry["title"]: entry for entry in c.get("/api/history").json()["entries"]}
    assert after["The Seven Husbands of Evelyn Hugo: A Novel"]["book_id"] == book_id
    # a different author's book of the same name is not mistaken for it
    assert after["Synthetic"]["book_id"] is None
    other = epub_ncx([("c1.xhtml", "One", "One", "A different book entirely. " * 30)], title="Synthetic", author="Jane Doe")
    c.post("/api/books", files={"file": ("other.epub", other, "application/epub+zip")})
    assert c.get(f"/api/history/{after['Synthetic']['id']}").json()["book_id"] is None


def test_the_reader_can_say_which_shelf_book_is_their_copy(c):
    upload(c, GOODREADS_HEADER + '"Tomorrow, and Tomorrow, and Tomorrow",Gabrielle Zevin,,,,,currently-reading,\n')
    entry = c.get("/api/history").json()["entries"][0]
    # the file calls itself something else entirely, so only the reader's say-so links it
    own = epub_ncx([("c1.xhtml", "One", "One", "Sam and Sadie make a game. " * 30)], title="TTT final", author="unknown")
    book_id = c.post("/api/books", files={"file": ("ttt.epub", own, "application/epub+zip")}).json()["book_id"]
    assert c.get(f"/api/history/{entry['id']}").json()["book_id"] is None
    linked = c.put(f"/api/history/{entry['id']}/book", json={"book_id": book_id})
    assert linked.status_code == 200 and linked.json()["book_id"] == book_id
    assert c.get("/api/history").json()["entries"][0]["book_id"] == book_id
    assert "own_book_id" not in c.get("/api/history").json()["entries"][0]
    assert isinstance(entry["id"], str)
    # A malformed, missing or unknown id, of the title or of the book, is the same 404.
    for bad in ("nope", "../x", "x" * 300):
        assert c.put(f"/api/history/{entry['id']}/book", json={"book_id": bad}).json() == {"detail": "unknown book"}
    for bad in ("9999", "abc", "1.5", "-1", "x" * 300):
        assert c.put(f"/api/history/{bad}/book", json={"book_id": book_id}).json() == {"detail": "unknown title"}
        assert c.get(f"/api/history/{bad}").json() == {"detail": "unknown title"}
        assert c.delete(f"/api/history/{bad}").status_code == 404
    # once the book is taken off the shelf, the history no longer offers to open it
    assert c.delete(f"/api/books/{book_id}").status_code == 204
    assert c.get(f"/api/history/{entry['id']}").json()["book_id"] is None


def test_a_glimpse_is_one_of_the_readers_own_marked_passages(c):
    assert c.get("/api/history/glimpse").json() == {"mark": None}
    upload(c, clipping("Deep Work (Newport, Cal)", "Your Highlight on Location 1", "too short")
           + clipping("Deep Work (Newport, Cal)", "Your Note on Location 2", "a note alone is not a passage to quote back")
           + clipping("Deep Work (Newport, Cal)", "Your Highlight on Location 3",
                      "Clarity about what matters provides clarity about what does not."))
    mark = c.get("/api/history/glimpse").json()["mark"]
    assert mark["text"].startswith("Clarity about what matters") and mark["title"] == "Deep Work"
    assert mark["author"] == "Cal Newport" and isinstance(mark["entry_id"], str)
    marks = c.get(f"/api/history/{mark['entry_id']}").json()["marks"]
    assert [m["id"] for m in marks] == ["0", "1", "2"]

def test_optional_history_cover_uses_only_the_isbn_and_rejects_missing_art(c, monkeypatch):
    requests = []

    @contextmanager
    def serve(method, url, **kwargs):
        requests.append(url)
        assert not kwargs["follow_redirects"]
        yield httpx.Response(200, content=b"\xff\xd8\xffart" if len(requests) == 1 else b"<html/>")

    monkeypatch.setattr(httpx, "stream", serve)
    url = "/api/history/covers/isbn/9780141439518"
    assert c.get(url).headers["content-type"] == "image/jpeg"
    assert c.get(url).status_code == 404
    assert c.get("/api/history/covers/isbn/bogus").status_code == 404
    assert requests == ["https://covers.openlibrary.org/b/isbn/9780141439518-M.jpg?default=false"] * 2


def poems(count):
    """A Goodreads export of ``count`` books all called "Poems", each by a different made-up poet:
    the file that compared every author with every one before it."""
    letters = random.Random(59)
    return GOODREADS_HEADER + "".join(
        f"Poems,Ann {''.join(letters.choices(string.ascii_lowercase, k=9))},,,,,read,\n"
        for _ in range(count))


@pytest.mark.parametrize("count", [2_000, 49_000])
def test_one_title_by_thousands_of_authors_is_read_in_bounded_time(c, count):
    started = time.monotonic()
    answer = upload(c, poems(count))
    took = time.monotonic() - started
    assert answer.status_code == 200, answer.text
    assert answer.json()["books_added"] == count
    assert took < 3, took


def test_local_and_hosted_read_an_upload_and_name_a_copy_through_one_set_of_rules(c):
    """Code review S5: the upload's steps and refusals, the answer and ``OwnCopy`` were written
    twice. Both routers take them from ``app.history_web``, so a body local once let through (an
    extra field) is now refused there as hosted refuses it."""
    from app import history_web
    from app.api import history as local
    from app.hosted.tenant import history as hosted

    for shared in ("OwnCopy", "read_upload", "refusing_unreadable_files", "brought_in", "refusal",
                   "with_shelf", "matcher"):
        assert getattr(local, shared) is getattr(hosted, shared) is getattr(history_web, shared)
    upload(c, GOODREADS)
    entry = c.get("/api/history").json()["entries"][0]["id"]
    assert c.put(f"/api/history/{entry}/book", json={"book_id": "x", "more": 1}).status_code == 422


def test_a_file_that_lost_its_worker_to_another_is_told_to_try_again():
    """Security N1: a file queued behind another reader's stuck parse is ``history_busy``, 503,
    not the file's fault; the parser's own refusals stay 422."""
    from fastapi import HTTPException

    from app.history_files import HistoryFileError
    from app.history_web import refusing_unreadable_files

    for code, status in (("history_busy", 503), ("too_slow", 422), ("unreadable", 422)):
        with pytest.raises(HTTPException) as refused, refusing_unreadable_files():
            raise HistoryFileError(code)
        assert (refused.value.status_code, refused.value.detail["code"]) == (status, code)


def test_an_upload_naming_any_coding_in_any_content_encoding_line_is_refused(c):
    """Security nit: only the first Content-Encoding line was read, so "identity" then "gzip"
    passed."""
    body = {"file": ("x.csv", b"Title,Author\nX,Y\n", "text/csv")}
    for codings in ([("Content-Encoding", "identity"), ("Content-Encoding", "gzip")],
                    [("Content-Encoding", "identity, gzip")]):
        answer = c.post("/api/history/upload", files=body, headers=codings)
        assert answer.status_code == 415 and answer.json()["detail"]["code"] == "encoded_upload"
    assert c.post("/api/history/upload", files=body,
                  headers=[("Content-Encoding", "identity")]).status_code == 200


def test_with_no_entries_the_shelf_is_not_read():
    """Performance nit: with hosted history off, every home reply still listed the shelf."""
    from app.history_web import with_shelf

    class Unread:
        def list_books(self):
            raise AssertionError("the shelf was read for no entries")

    assert with_shelf([], Unread(), None) == []


# ---- a title's highlights in pages (ADR 0059 addendum, 2026-12-10): the contract in
# tests/history_paging.py, which the hosted routes pass too ------------------------------------------

def test_without_marks_limit_a_title_is_answered_byte_for_byte_as_before_pages(c):
    entry_id, body = history_paging.old_form(c.get, lambda text: upload(c, text))
    assert body.decode() == (
        f'{{"id":"{entry_id}","title":"A Book Of Many Passages","author":"Ann Writer","status":null,'
        '"rating":null,"finished_on":null,"added_on":null,"classic_id":null,"isbn":null,'
        '"sources":["readwise"],"highlights":3,"has_review":false,"review":null,"marks":['
        '{"id":"0","text":"The first","note":"a note","location":"Location 2",'
        '"made_at":"2024-03-04T07:30:00","source":"readwise"},'
        '{"id":"1","text":"The second, placed first","note":null,"location":"Location 9",'
        '"made_at":"2024-03-04T07:30:00","source":"readwise"},'
        '{"id":"2","text":"Unplaced","note":"its note","location":null,'
        '"made_at":"2024-03-04T07:30:00","source":"readwise"}],"book_id":null}')


def test_following_next_walks_a_titles_marks_in_the_old_lists_order(c):
    history_paging.the_walk_returns_the_full_list(c.get, lambda text: upload(c, text))


def test_a_title_with_no_marks_opens_with_no_next(c):
    history_paging.a_title_with_no_marks_has_no_next(c.get, lambda text: upload(c, text))


def test_a_malformed_cursor_is_refused_and_one_from_elsewhere_is_unknown(c):
    history_paging.refusals(c.get, lambda text: upload(c, text))


def test_an_import_or_a_forget_between_pages(c):
    history_paging.changes_during_a_walk(c.get, lambda text: upload(c, text),
                                         lambda entry_id: c.delete(f"/api/history/{entry_id}"))


def test_naming_the_readers_copy_answers_the_lists_entry(c):
    def link(entry_id):
        own = epub_ncx([("c1.xhtml", "One", "One", "Passages of my own. " * 30)],
                       title="Mine", author="unknown")
        book_id = c.post("/api/books", files={"file": ("mine.epub", own, "application/epub+zip")}
                         ).json()["book_id"]
        return c.put(f"/api/history/{entry_id}/book", json={"book_id": book_id})
    history_paging.linking_answers_the_lists_entry(c.get, lambda text: upload(c, text), link)
