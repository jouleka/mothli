"""A reminder follows the visible page AND the map, without writing a new place."""
import test_read_map
from test_read_map import anchor, line, read_from_heading, read_page

map_env = test_read_map.map_env


def test_reminder_in_a_partial_chapter_uses_one_stretch_and_no_later_line(map_env):
    api, book, app, _ = map_env
    path = f"/api/books/{book}"
    read_page(api, book, 3, 11, 12)
    read_page(api, book, 3, 30, 42)
    before = [api.get(path + url).json() for url in ("/read-map", "/read-frontier")]
    place = app.state.catalog.get_state(book)
    response = api.post(path + "/reminder", json=anchor(3, 38, after=False))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["partial"] and not data["people"] and not data["chapters"]
    assert data["recent"]["chapter"] == 3
    scene = data["recent"]["scene"]
    assert not scene["full_page"]
    assert line(3, 37) in scene["name"] and scene["name"] in scene["quote"]
    assert line(3, 30) in response.text
    for hidden in ("Mara", "Corvus", line(3, 12), line(3, 29), line(3, 38), line(3, 42)):
        assert hidden not in response.text
    assert before == [api.get(path + url).json() for url in ("/read-map", "/read-frontier")]
    assert place == app.state.catalog.get_state(book)
    rewound = api.post(path + "/reminder", json=anchor(3, 12, after=True)).json()
    assert rewound["boundary"] != data["boundary"]
    assert rewound["recent"]["scene"]["name"] == line(3, 11) + " " + line(3, 12)
    assert api.post(path + "/reminder", json={**anchor(3, 20, after=False),
                                             "quote": "lamp"}).status_code == 409
    assert api.post(path + "/position/reset", json={"position_epoch": 0, "fresh": True}).is_success
    assert api.post(path + "/reminder", json=anchor(3, 38, after=False)).status_code == 409
    fresh = api.post(path + "/reminder", json=anchor(3, 38, after=False, epoch=1)).json()
    assert not fresh["chapters"] and not fresh["recent"] and not fresh["people"]


def test_even_a_finished_chapter_with_a_gap_cannot_supply_facts(map_env):
    api, book, _, _ = map_env
    path = f"/api/books/{book}"
    read_from_heading(api, book, 1, 53)
    read_page(api, book, 1, 56, 60)
    assert api.get(path + "/position").json()["bookmark"] == 1
    answer = api.post(path + "/reminder", json=anchor(2, 1, after=False))
    assert answer.json()["as_of_chapter"] == 0
    assert answer.json()["partial"] and not answer.json()["chapters"]
    assert line(1, 60) in answer.text and line(1, 55) not in answer.text
    assert "Corvus" not in answer.text
    fallback = api.post(path + "/reminder", json={"position_epoch": 0, "bookmark": 3}).json()
    assert not fallback["recent"] and not fallback["chapters"]


def test_reminder_rechecks_the_map_in_flight_and_never_reads_atlas_margins(map_env, monkeypatch):
    api, book, app, _ = map_env
    read_page(api, book, 1, 7, 9)
    catalog = app.state.catalog
    original = catalog.atlas_entries

    def forget(book_id, window, edit=None, *, check_only=False):
        assert check_only and edit is None
        catalog.clear_read_map(book_id, atom=1)
        return original(book_id, window, check_only=True)

    monkeypatch.setattr(catalog, "atlas_entries", forget)
    changed = api.post(f"/api/books/{book}/reminder", json=anchor(1, 9, after=True))
    assert changed.status_code == 409 and "Mara" not in changed.text


def test_absence_uses_confirmed_pages_not_openings_marks_or_skims(map_env):
    api, book, app, _ = map_env
    path = f"/api/books/{book}"

    def gap():
        return api.get(path + "/position").json()["read_gap_seconds"]

    assert gap() is None
    assert api.put(path + "/read-chapters", json={"atoms": [1], "read": True}).is_success
    assert gap() is None
    read_page(api, book, 2, 1, 20)
    assert 0 <= gap() < 60
    catalog = app.state.catalog
    with catalog._lock, catalog._conn:
        catalog._conn.execute("UPDATE read_ranges SET updated_at=datetime('now','-7 days') "
                              "WHERE book_id=? AND source='read'", (book,))
    assert api.put(path + "/read-page", json={"skimmed": True, "start": anchor(2, 21, after=False),
                                            "end": anchor(2, 23, after=True)}).is_success
    assert 604800 <= gap() < 604860
    assert 604800 <= gap() < 604860


def test_quick_recaps_keep_a_continuous_ending_and_titles():
    from app.reminder import _ending

    last = "M. Morrel asks Mr. Darcy to meet him."
    long = "The company heard nothing for three days. " * 22 + last
    assert _ending(long, 8) == last
    assert _ending(long, 75).endswith(last)
    assert long.endswith(_ending(long, 75))


def test_quick_never_presents_distant_notes_as_the_current_situation(map_env):
    api, book, _, _ = map_env
    path = f"/api/books/{book}"
    assert api.put(path + "/read-chapters", json={"atoms": [1], "read": True}).is_success
    read_page(api, book, 3, 19, 31)
    result = api.post(path + "/reminder", json=anchor(3, 31, after=True)).json()
    assert result["quick"] is None and result["partial"]
    assert result["chapters"][-1]["atom"] == 1
    assert line(3, 31) in result["recent"]["scene"]["name"]
