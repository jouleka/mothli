"""An included event and person need not have an included link between them."""

from app.atlas import Window, world
from app.content_scope import ContentMemory
from app.hosted.companion.memory import ContentSnapshot, StoryMemorySnapshot
from app.memory.store import Store

_MANIFEST = {"atoms": [{"ordinal": 1, "title": "One"},
                       {"ordinal": 2, "title": "Family trees"},
                       {"ordinal": 3, "title": "Two"}]}


def _check(memory, event, rose, thorn):
    view = memory.view(3)
    assert view.roster_index()[1] == {rose: {event}}
    assert [row["entity_id"] for row in view.participants_of(event)] == [rose]
    assert [row["event_id"] for row in view.events_for(rose)] == [event]
    assert view.events_for(thorn) == []
    data = world(memory, Window("book", 0, 3, 0, {}, 3), 3, None)
    assert len(data["relationships"]) == 1
    assert "shared_event" not in data["relationships"][0]


def test_local_membership_from_an_excluded_family_tree_cannot_establish_a_shared_event(tmp_path):
    with Store(tmp_path).book("b", meta={"title": "B"}) as memory:
        rose = memory.add_entity("Rose", "character", revealed_at=1)
        thorn = memory.add_entity("Thorn", "character", revealed_at=1)
        memory.add_edge(rose, thorn, "other", "knows", revealed_at=1)
        event = memory.add_event("Rose writes to her brother.", 1, 1)
        memory.add_event_participant(event, rose, "participant", 1)
        memory.add_event_participant(event, thorn, "participant", 2)
        _check(ContentMemory(memory, _MANIFEST), event, rose, thorn)


def test_hosted_membership_from_an_excluded_family_tree_cannot_establish_a_shared_event():
    memory = StoryMemorySnapshot({
        "content_language": "en", "chapters": [], "completed": [], "aliases": [],
        "themes": [], "summaries": [], "states": [],
        "entities": [{"id": name, "name": name, "type": "character", "revealed_at": 1,
                      "invalid_at": None, "recorded_at": "2026-01-01", "retracted_at": None}
                     for name in ("Rose", "Thorn")],
        "edges": [{"id": "tie", "src": "Rose", "dst": "Thorn", "type": "other",
                   "label": "knows", "revealed_at": 1, "invalid_at": None, "live": True}],
        "events": [{"id": "event", "revealed_at": 1, "invalid_at": None, "order_idx": 1,
                    "summary": "Rose writes to her brother.", "kind": None, "live": True,
                    "participants": [{"id": "Rose", "revealed_at": 1},
                                     {"id": "Thorn", "revealed_at": 2}]}]})
    _check(ContentSnapshot(memory, _MANIFEST), "event", "Rose", "Thorn")
