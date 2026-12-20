import pytest

from app.last_scene import find_scene
from app.read_frontier import ReadAnchor

CAST = [
    {"entity_id": 1, "canonical_name": "Mara", "aliases": ["Red", "M", "the captain"], "revealed_at": 1},
    {"entity_id": 2, "canonical_name": "Mara Lee", "aliases": ["M"], "revealed_at": 2},
]


def lookup(texts, ranges, atom, quote, *, prefix="", who="1", cast=CAST):
    chapters = [{"ordinal": i, "text": text, "href": f"{i}.xhtml"} for i, text in enumerate(texts, 1)]
    manifest = {"mode": "file-driven", "atoms": [{"content_role": "content"} for _ in chapters]}
    anchor = ReadAnchor(atom=atom, quote=quote, prefix=prefix, cfi="place", position_epoch=0)
    return find_scene(chapters, manifest, ranges, anchor, cast, who)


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


def test_a_persons_own_name_words_count_unless_shared_ordinary_or_of_a_title_or_a_place():
    cast = [{"entity_id": number, "canonical_name": name, "aliases": aliases, "revealed_at": 1,
             "type": kind}
            for number, (name, aliases, kind) in enumerate([
                ("Elizabeth Bennet", ["Lizzy"], "character"), ("Mr. Bennet", [], "character"),
                ("Old Dantès", [], "character"), ("King of Bohemia", [], "character"),
                ("Netherfield Park", [], "place")], 1)]
    text = ("Lizzy sat. Elizabeth rose; Bennet and an old Dantès. Old friends in Bohemia by the "
            "Park. Here.")

    def named(who, upto=len(text)):
        found = lookup([text], {1: [(0, upto)]}, 1, "Here.", who=who, cast=cast)
        return found and found["name"]

    assert named("1") == "Elizabeth"            # hers alone; "Bennet" is two people's
    assert named("2") is None
    assert named("3") == "Dantès"               # the pages write "old" as an ordinary word
    assert named("4") is None and named("5") is None
    # Only the pages read decide what is ordinary: with "an old" not read, "Old" is his name.
    assert lookup(["Old friends. An old man. Here."], {1: [(0, 12)]}, 1, "Here.", who="3",
                  cast=cast)["name"] == "Old"


def test_a_name_written_with_a_straight_apostrophe_is_the_books_curly_one():
    cast = [{"entity_id": 1, "canonical_name": "Darcy's letter", "aliases": [], "revealed_at": 1,
             "type": "object"},
            {"entity_id": 2, "canonical_name": "Darcy", "aliases": [], "revealed_at": 1}]
    text = "Darcy wrote. She read Darcy’s letter twice. Here."
    found = lookup([text], {1: [(0, len(text))]}, 1, "Here.", cast=cast)
    assert found["name"] == "Darcy’s letter"                # shown as the book prints it
    # ...and, being the letter's name, it is no mention of the man.
    assert lookup([text], {1: [(0, len(text))]}, 1, "Here.", who="2", cast=cast)["quote"].startswith(
        "Darcy wrote")


def test_half_a_hyphenated_name_and_a_month_are_no_mention_and_a_folded_id_answers():
    cast = [{"entity_id": 1, "canonical_name": "Saint-Méran", "aliases": [], "revealed_at": 1,
             "members": [1, 10]},
            {"entity_id": 2, "canonical_name": "Jo March", "aliases": [], "revealed_at": 1}]
    text = "Saint-Méran spoke to Jo March. The Saint-Germain quarter, in March. Here."

    def named(who):
        return lookup([text], {1: [(0, len(text))]}, 1, "Here.", who=who, cast=cast)["name"]

    assert named("1") == "Saint-Méran"          # not the "Saint" of Saint-Germain
    assert named("2") == "Jo March"             # not the month
    assert named("10") == "Saint-Méran"         # an id folded into the entry (ADR 0063)



def test_display_breaks_follow_read_paragraphs_without_changing_the_anchor():
    source = "CHAPTER II.\nA visitor\n \nThe captain\nlooked up.\n\nRed arrived.\n\nNo one followed. Here. SECRET"
    text = " ".join(source.split())
    s = lookup([source], {1: [(0, len(text))]}, 1, "Here.")
    assert s["before"] == "CHAPTER II. A visitor\nThe captain looked up.\n"
    assert s["after"] == " arrived.\nNo one followed. "
    assert s["quote"] == text[:text.index("Here.")]
    assert s["quote"].startswith(s["prefix"] + s["name"])
    assert (s["before"] + s["name"] + s["after"]).replace("\n", " ") == s["quote"]
    anchored = "Chapter III. Red arrived. Here."
    assert lookup([anchored], {1: [(0, len(anchored))]}, 1, "Here.")["before"] == "Chapter III.\n"
