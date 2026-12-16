"""Spoiler boundaries when an identity changes or a second reader rewinds."""

from app import atlas
from test_views import env as env

_AT = {"atom": 3, "quote": "Chapter III", "prefix": "", "cfi": "page", "position_epoch": 0}


def test_legacy_edges_wait_for_original_endpoints_even_when_identities_fold(env):
    client, book, app, _ = env
    app.state.settings.reader_read_map = False
    with app.state.store.book(book) as mem:
        father = mem.add_entity("Father Henry", "character", revealed_at=1)
        henry = mem.add_entity("Henry", "character", revealed_at=2)
        guild = mem.add_entity("The Guild", "faction", revealed_at=1)
        duplicate = mem.add_entity("Guild", "faction", revealed_at=2)
        # Old imports could date an edge before either endpoint. The map
        # couldn't have shown it before *those exact ids* were introduced.
        mem.add_edge(henry, guild, "other", "late person", revealed_at=1)
        mem.add_edge(father, duplicate, "other", "late guild", revealed_at=1)
        mem.add_edge(henry, duplicate, "other", "never seen", revealed_at=1, invalid_at=2)
        mem.add_edge(father, guild, "other", "early tie", revealed_at=1)

    def visible(chapter):
        result = client.post(f"/api/books/{book}/atlas", json={"anchor": _AT, "bookmark": chapter})
        assert result.status_code == 200, result.text
        return [(tie["label"], tie["revealed_at"]) for tie in result.json()["relationships"]
                if tie["dst_entity"] == guild]

    assert visible(1) == [("early tie", 1)]
    assert visible(2) == [("early tie", 1), ("late person", 2), ("late guild", 2)]


def test_historical_atlas_rechecks_entire_slider_after_a_concurrent_rewind(env, monkeypatch):
    client, book, app, _ = env
    app.state.settings.reader_read_map = app.state.settings.reader_page_context = True
    client.put(f"/api/books/{book}/read-chapters", json={"atoms": [1, 2], "read": True})
    path = f"/api/books/{book}/atlas"
    snapshot = {"anchor": _AT, "bookmark": 1}
    assert client.post(path, json=snapshot).json()["max_chapter"] == 2
    render = atlas.world

    def mark_unread(*args, **kwargs):
        result = render(*args, **kwargs)
        app.state.catalog.clear_read_map(book, atom=2)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(atlas, "world", mark_unread)
        assert client.post(path, json=snapshot).status_code == 409
    assert client.post(path, json=snapshot).json()["max_chapter"] == 1
