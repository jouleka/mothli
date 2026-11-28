import pytest

from app.last_scene import find_scene
from app.read_frontier import ReadAnchor

CAST = [
    {"entity_id": 1, "canonical_name": "Mara", "aliases": ["Red", "M", "the captain"], "revealed_at": 1},
    {"entity_id": 2, "canonical_name": "Mara Lee", "aliases": ["M"], "revealed_at": 2},
]


def lookup(texts, ranges, atom, quote, *, prefix="", who="1"):
    chapters = [{"ordinal": i, "text": text, "href": f"{i}.xhtml"} for i, text in enumerate(texts, 1)]
    manifest = {"mode": "file-driven", "atoms": [{"content_role": "content"} for _ in chapters]}
    anchor = ReadAnchor(atom=atom, quote=quote, prefix=prefix, cfi="place", position_epoch=0)
    return find_scene(chapters, manifest, ranges, anchor, CAST, who)


def test_latest_unique_alias_inside_read_ranges_before_exact_place_even_on_a_reread():
    first = "Mara left. Red returned. M and Mara Lee went home."
    second = "A SECRET. Red took a key. Mara found an UNREAD letter. Here now. Mara again."
    left, right = second.index("Red"), second.index(" Mara")
    found = lookup([first, second, "Mara in the FUTURE"], {1: [(0, 100)], 2: [(left, right),
                   (second.index("Here"), len(second))], 3: [(0, 40)]}, 2, "Here now.")
    assert (found["atom"], found["name"], found["quote"]) == (2, "Red", "Red took a key.")
    assert found["before"] + found["name"] + found["after"] == found["quote"]
    assert not found["full_page"]
    # When both mentions on the current page are ahead, use the latest unambiguous one before it.
    earlier = lookup([first, second], {1: [(0, len(first))], 2: [(0, len(second))]}, 2, "A SECRET.")
    assert (earlier["atom"], earlier["name"], earlier["full_page"]) == (1, "Red", True)


def test_midchapter_partial_ranges_skip_words_straddling_the_gap_and_shared_or_absent_names():
    text = "Mara Lee and M and xMara and Mara123 saw Red. Here."
    assert lookup([text], {1: [(0, text.index("Red") + 2)]}, 1, "Here.") is None
    with pytest.raises(LookupError):
        lookup([text], {}, 1, "Here.", who="unknown")
    with pytest.raises(ValueError):
        lookup(["Here. Mara. Here."], {1: [(0, 17)]}, 1, "Here.")


def test_names_before_introduction_and_generic_aliases_are_not_scenes():
    first = "Mara Lee. The captain. M. Here."
    second = "Only the captain for now. Here."
    ranges = {1: [(0, len(first))], 2: [(0, len(second))]}
    assert lookup([first, second], ranges, 2, "Here.", who="2") is None
    assert lookup([first, second], ranges, 2, "Here.") is None
