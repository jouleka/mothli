"""Series (ADR 0065): the reader's own list, what of the earlier volumes shows inside a later one, and
above all what never does."""
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "api"))
from _epub import epub_ncx  # noqa: E402
from test_chapter_notes import models  # noqa: E402
from test_ingest import InlineExecutor  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.series import same_people, series_hint, suggestions  # noqa: E402


def told(volume, chapter, number):
    who = {1: {1: "Mara", 2: "Corvus", 3: "Vex"}, 2: {1: "Mara", 2: "Jonas", 3: "Ilse"},
           3: {1: "Petra", 2: "Petra", 3: "Petra"}}[volume][chapter]
    return f"{who} carried lantern {volume}{chapter}{number} up the stair."


def add(api, title, volume):
    epub = epub_ncx([(f"c{n}.xhtml", f"Chapter {n}", f"Chapter {n}", " ".join(told(volume, n, i) for i in range(1, 31)))
                     for n in (1, 2, 3)], title=title, author="Ada Writer")
    return api.post("/api/books", files={"file": (title + ".epub", epub, "application/epub+zip")}).json()["book_id"]


def read(api, book, *atoms, yes=True):
    assert api.put(f"/api/books/{book}/read-chapters", json={"atoms": list(atoms), "read": yes}).status_code == 200


def entry(name, *aliases, id=1, type="character"):
    return {"entity_id": id, "canonical_name": name, "aliases": list(aliases), "type": type, "members": [id],
            "listed": True, "revealed_at": 1}


@pytest.fixture
def shelf(tmp_path):
    """Three volumes in a series: the first read to its second chapter, the second to its first, the
    third marked read though it comes after."""
    settings = Settings(_env_file=None, allow_stub=True, reader_page_context=True,
                        reader_conversation_pipeline=True, data_dir=str(tmp_path / "data"))
    app = create_app(settings, ingest_executor=InlineExecutor())
    settings.reader_conversation_jev = settings.reader_conversation_stream = settings.reader_read_map = True
    with TestClient(app) as api:
        one, two, three = (add(api, title, n) for n, title in enumerate(("Lantern", "Harbour", "Winter"), 1))
        for book in (one, two, three):
            api.get(f"/api/books/{book}/read-frontier")
        read(api, one, 1, 2)
        read(api, two, 1)
        read(api, three, 1, 2, 3)
        made = api.post("/api/series", json={"name": " The  Stair ", "books": [
            {"book_id": one, "number": 1}, {"book_id": two, "number": 2}, {"book_id": three, "number": 3}]})
        assert made.status_code == 201, made.text
        yield api, app, (one, two, three), made.json()["series"][0]


# ---- the list -------------------------------------------------------------------------------------

def test_a_series_is_made_changed_and_taken_apart_and_its_books_stay(shelf):
    api, _, (one, two, three), made = shelf
    assert made["name"] == "The Stair"
    assert [book["place"]["state"] for book in made["books"]] == ["reading", "reading", "finished"]
    path = f"/api/series/{made['series_id']}"
    edit = {"name": "The Stair", "revision": made["revision"],
            "books": [{"book_id": three, "number": None}, {"book_id": one, "number": 1}]}
    changed = api.put(path, json=edit).json()["series"][0]
    assert [(book["book_id"], book["number"]) for book in changed["books"]] == [(three, None), (one, 1)]
    assert api.put(path, json=edit).status_code == 409                          # another device was first
    taken = {"name": "Other", "books": [{"book_id": one, "number": 1}, {"book_id": two, "number": 2}]}
    assert api.post("/api/series", json=taken).status_code == 409               # one is in a series already
    assert len(api.get("/api/series").json()["series"]) == 1                    # and nothing half made
    assert api.delete(path).status_code == 204 and api.get("/api/series").json()["series"] == []
    assert {book["book_id"] for book in api.get("/api/books").json()} == {one, two, three}


@pytest.mark.parametrize("books", [[], [(1, 2), (2, 1)], [(1, 1), (2, 1)], [(1, 1), (1, 2)], [(1, -1)]])
def test_a_series_that_makes_no_sense_is_refused(shelf, books):
    api, _, ids, _ = shelf
    body = {"name": "S", "books": [{"book_id": ids[n], "number": number} for n, number in books]}
    assert api.post("/api/series", json=body).status_code == 422


def test_a_removed_book_leaves_its_series_and_the_last_one_takes_it_along(shelf):
    api, _, (one, two, three), _ = shelf
    assert api.delete(f"/api/books/{one}").status_code == 204
    assert [b["book_id"] for b in api.get("/api/series").json()["series"][0]["books"]] == [two, three]
    assert api.get(f"/api/books/{two}/earlier").json()["books"] == []
    for book in (two, three):
        api.delete(f"/api/books/{book}")
    assert api.get("/api/series").json()["series"] == []


# ---- what a file says ------------------------------------------------------------------------------

def opf(meta):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as made:
        made.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                      '<rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
        made.writestr("c.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><metadata>{meta}</metadata></package>')
    blob.seek(0)
    return blob


@pytest.mark.parametrize("meta, hint", [
    ('<meta property="belongs-to-collection" id="c">The Stair</meta><meta refines="#c" property="collection-type">'
     'series</meta><meta refines="#c" property="group-position">2</meta>', {"name": "The Stair", "number": 2}),
    ('<meta property="belongs-to-collection" id="c">Boxed Set</meta><meta refines="#c" property="collection-type">'
     'set</meta>', None),
    ('<meta property="belongs-to-collection">Some Shelf</meta>', None),
    ('<meta name="calibre:series" content="The Stair"/><meta name="calibre:series_index" content="3.0"/>',
     {"name": "The Stair", "number": 3}),
    ('<meta name="calibre:series" content="The Stair"/><meta name="calibre:series_index" content="2.5"/>',
     {"name": "The Stair", "number": None}),
    ('<meta name="calibre:series" content="The Stair"/>', {"name": "The Stair", "number": None}),   # never "Book 1"
    ("", None)])
def test_what_a_file_says_of_its_series(meta, hint):
    assert series_hint(opf(meta)) == hint


def test_only_books_whose_files_agree_are_suggested_and_a_second_copy_is_not():
    books = [{"book_id": key, "author": by} for key, by in
             (("a", "Ada"), ("b", "Ada"), ("b2", "Ada"), ("c", "Someone Else"), ("d", "Ada"))]
    hints = {"a": {"name": "The Stair", "number": 1}, "b": {"name": "the stair", "number": 2},
             "b2": {"name": "The Stair", "number": 2}, "c": {"name": "The Stair", "number": 3}}
    found = suggestions(books, hints, [])
    assert [[b["book_id"] for b in one["books"]] for one in found] == [["a", "b"]]
    joined = [{"series_id": "s", "name": "The Stair", "books": [{"book_id": "a", "number": 1}]}]
    assert suggestions(books, hints, joined)[0]["series_id"] == "s"
    assert suggestions(books, {"a": hints["a"]}, []) == []


# ---- the same person -------------------------------------------------------------------------------

@pytest.mark.parametrize("here, there, how", [
    (entry("Anne Shirley"), entry("Anne Shirley", "Anne"), "name"),
    (entry("Mrs. Rachel Lynde"), entry("Rachel Lynde"), "name"),
    (entry("Anne"), entry("Anne Shirley"), "likely"),
    (entry("Mr. Darcy"), entry("Mr. Darcy"), "likely"),
    (entry("Avonlea", type="place"), entry("Avonlea", type="place"), "name"),
    (entry("Matthew Cuthbert"), entry("Matthew Keith"), None),           # two full names that differ
    (entry("Mr. Bennet"), entry("Mrs. Bennet"), None),
    (entry("Mr. Henry Wood"), entry("Mrs. Henry Wood"), None),
    (entry("Anne", type="place"), entry("Anne"), None),
    (entry("the doctor"), entry("the doctor"), None),                    # a role is not a name
    (entry("Hatta"), entry("Hatter"), None),                             # never guessed, never hinted
])
def test_who_is_taken_for_the_same_person(here, there, how):
    assert {key: value[1] for key, value in same_people([here], [there]).items()} == ({"1": how} if how else {})


def test_a_name_two_people_share_matches_neither():
    two = [entry("John Smith", id=1), entry("John Smith", id=2)]
    assert same_people([entry("John Smith")], two) == {} == same_people(two, [entry("John Smith")])


# ---- what a later volume shows ---------------------------------------------------------------------

def test_a_later_volume_looks_back_only_and_only_as_far_as_was_read(shelf):
    api, _, (one, two, three), _ = shelf
    body = api.get(f"/api/books/{two}/earlier").json()
    assert [book["title"] for book in body["books"]] == ["Lantern"]
    assert body["books"][0]["state"] == "partly" and body["books"][0]["through"] == 2
    assert [person["name"] for person in body["people"]] == ["Mara"]
    again = json.dumps([body, api.get(f"/api/books/{two}/refresher").json()])
    assert "Vex" not in again and "Corvus" in again          # chapter 3 of the first is not read
    assert "Winter" not in again and "Petra" not in again     # the third is not so much as mentioned
    first = api.get(f"/api/books/{one}/earlier").json()       # nor is anything after the first one
    assert first["books"] == first["people"] == [] and first["series"]["name"] == "The Stair"
    assert api.get(f"/api/books/{two}/earlier").json()["people"][0]["earlier"][0]["how"] == "likely"


def test_marking_an_earlier_chapter_unread_takes_it_out_of_the_later_volume(shelf):
    api, _, (one, two, _three), _ = shelf
    read(api, one, 2, yes=False)
    assert "Corvus" not in api.get(f"/api/books/{two}/refresher").text
    read(api, one, 1, yes=False)
    assert api.get(f"/api/books/{two}/earlier").json()["people"] == []


def test_the_order_decides_what_is_earlier(shelf):
    api, _, (one, two, three), made = shelf
    api.put(f"/api/series/{made['series_id']}", json={"name": "The Stair", "revision": made["revision"], "books": [
        {"book_id": two, "number": 1}, {"book_id": one, "number": 2}, {"book_id": three, "number": 3}]})
    assert api.get(f"/api/books/{two}/earlier").json()["books"] == []
    assert [book["title"] for book in api.get(f"/api/books/{one}/earlier").json()["books"]] == ["Harbour"]


def test_a_persons_history_and_the_readers_word_on_it(shelf):
    api, app, (one, two, _three), _ = shelf
    mara = api.get(f"/api/books/{two}/earlier").json()["people"][0]
    path = f"/api/books/{two}/earlier/{mara['entity_id']}"
    history = api.post(path, json={}).json()["books"]
    assert [book["book_id"] for book in history] == [one]
    assert {scene["atom"] for scene in history[0]["scenes"]} == {1}
    word = {"book_id": one, "entity_id": mara["earlier"][0]["entity_id"]}
    assert api.put(path, json={**word, "same": False}).status_code == 204
    no = api.get(f"/api/books/{two}/earlier").json()["people"][0]["earlier"][0]
    assert no["how"] == "apart" and no["note"] is None          # said no to: kept only to be taken back
    assert api.post(path, json={}).json()["books"] == []
    assert api.put(path, json={**word, "same": True}).status_code == 204
    assert api.get(f"/api/books/{two}/earlier").json()["people"][0]["earlier"][0]["how"] == "reader"
    assert api.put(path, json={**word, "same": None}).status_code == 204       # taken back: the question again
    assert api.get(f"/api/books/{two}/earlier").json()["people"][0]["earlier"][0]["how"] == "likely"
    assert api.put(path, json={**word, "entity_id": 999, "same": True}).status_code == 404
    # A word given further on waits until the reader is there again.
    app.state.catalog.set_series_link(two, str(mara["entity_id"]), one, str(word["entity_id"]), same=False, atom=2)
    assert len(api.get(f"/api/books/{two}/earlier").json()["people"]) == 1


# ---- the conversation ------------------------------------------------------------------------------

def ask(api, book, question):
    frontier = api.get(f"/api/books/{book}/read-frontier").json()
    response = api.post(f"/api/books/{book}/ask/stream", json={"question": question, "read_frontier": frontier})
    assert response.status_code == 200, response.text
    return [json.loads(row[6:]) for row in response.text.splitlines() if row.startswith("data: ")]


def test_a_question_about_the_last_book_gets_its_read_pages_under_its_name(shelf, monkeypatch):
    api, app, (one, two, three), _ = shelf
    seen = models(app, monkeypatch, reply="Back in Lantern, Corvus carried lantern 127 up the stair.")
    events = ask(api, two, "Who was Corvus in the last book, with lantern 127?")
    prompt = seen["reply"][-1]
    assert told(1, 2, 7) in prompt and "From “Lantern”, book 1 of this series" in prompt
    assert "Vex" not in prompt and "Petra" not in prompt and "Winter" not in prompt and "Ilse" not in prompt
    assert [e["text"] for e in events if e["type"] == "sentence"] == [
        "Back in Lantern, Corvus carried lantern 127 up the stair."]
    turns = app.state.catalog.get_turns(two, incarnation=app.state.catalog.get_book(two)["incarnation"])
    assert set(turns[-1]["drew_on"]) == {one, two}

    def shown():
        return [turn["content"] for turn in api.get(f"/api/books/{two}/conversation").json()["turns"]]

    assert len(shown()) == 2
    read(api, one, 2, yes=False)                    # the page it leaned on is unread again
    assert shown() == []
    read(api, one, 2)
    assert len(shown()) == 2


def test_a_question_about_this_book_alone_is_asked_as_if_there_were_no_series(shelf, monkeypatch):
    api, app, (_one, two, _three), made = shelf
    seen = models(app, monkeypatch, reply="Mara carried lantern 215 up the stair.")
    ask(api, two, "What did Mara carry?")
    with_series = seen["reply"][-1]
    api.delete(f"/api/series/{made['series_id']}")
    app.state.catalog.clear_turns(two)
    ask(api, two, "What did Mara carry?")
    assert seen["reply"][-1] == with_series and "Lantern" not in with_series


def test_the_first_book_never_hears_of_the_next(shelf, monkeypatch):
    api, app, (one, _two, _three), _ = shelf
    seen = models(app, monkeypatch, reply="We haven't got that far yet.")
    ask(api, one, "Who is Jonas, and what happens in the next book, book 2?")
    assert not any(word in seen["reply"][-1].replace("Who is Jonas", "")
                   for word in ("Harbour", "Winter", "Petra", "Jonas carried", "in the series"))


def test_a_turn_that_leaned_on_a_book_no_longer_earlier_is_not_shown(shelf, monkeypatch):
    api, app, (one, two, _three), made = shelf
    models(app, monkeypatch, reply="Back in Lantern, Corvus carried lantern 127 up the stair.")
    ask(api, two, "Who was Corvus in the last book, with lantern 127?")
    path = f"/api/books/{two}/conversation"
    assert len(api.get(path).json()["turns"]) == 2
    api.put(f"/api/series/{made['series_id']}", json={"name": "S", "revision": made["revision"], "books": [
        {"book_id": two, "number": 1}, {"book_id": one, "number": 2}]})
    assert api.get(path).json()["turns"] == []
