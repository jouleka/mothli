"""The story atlas's reads (ADR 0063): the roster, the encounter history and the name search.

The spoiler tests build one book twice: as written, and with every character the reader may not
use replaced ("poisoned") by other text full of names: the unread gaps, the text after the page
anchor (read once, before the reader went back), a chapter that is not part of the book proper,
and a chapter after the anchor's. Every answer must be the same for both books.
"""
import json

import pytest

from app.memory.store import Store
from app.memory_views import character_payload, entities_payload, entity_roster
from app.read_frontier import ReadAnchor
from app.story_index import encounter_cast, encounters, name_mentions, phonetic_key

POISON = "Dracula told Jonathan of Darsy, Darcy, Mina and Lucy at Castle Dracula. Madam Dracula."
ANCHOR = "Here the reader stands."

# (title, [(kind, text)]): R read; X never the reader's to use (unread, after the anchor, a chapter
# after the anchor's); C read, but on a page that is not part of the book proper.
BOOK = [
    ("One", [("R", "Jonathan rode out. Dracula was a name he feared."),
             ("X", " Dracula and Dracula in a gap the reader skipped. "),
             ("R", "Jonathan reached Castle Dracula at dusk. Madam Mina waved. Lucy smiled.")]),
    ("Contents", [("C", "Dracula Dracula Dracula Jonathan Darcy")]),
    ("Three", [("R", "Dracula smiled at Jonathan. " + "The wolves howled long. " * 20
                + "Count Dracula bowed to Jonathan. Darcy laughed.")]),
    ("Four", [("R", f"Dracula spoke. {ANCHOR}"), ("X", " Dracula and Jonathan again, Darsy.")]),
    ("Five", [("X", "Dracula, Jonathan and Darcy everywhere.")]),
]

ROSTER = [
    {"entity_id": 1, "canonical_name": "Dracula", "aliases": ["Count Dracula", "the Count"],
     "type": "character", "revealed_at": 1, "members": [1]},
    {"entity_id": 2, "canonical_name": "Jonathan", "aliases": ["Harker"], "type": "character",
     "revealed_at": 1, "members": [2]},
    {"entity_id": 3, "canonical_name": "Castle Dracula", "aliases": [], "type": "place",
     "revealed_at": 1, "members": [3, 30]},
    {"entity_id": 4, "canonical_name": "Mina", "aliases": ["Madam"], "type": "character",
     "revealed_at": 1, "members": [4]},
    {"entity_id": 5, "canonical_name": "Lucy", "aliases": ["Madam"], "type": "character",
     "revealed_at": 3, "members": [5]},
]


def book(parts=BOOK, *, poisoned=False):
    chapters, held, atoms = [], {}, []
    for ordinal, (title, segments) in enumerate(parts, 1):
        text, ranges = "", []
        for kind, piece in segments:
            if kind in "XC" and poisoned:
                piece = f" {POISON} {POISON} "
            if kind in "RC":
                ranges.append((len(text), len(text) + len(piece)))
            text += piece
        # Chapters four and five were read once; the reader has gone back to chapter four.
        held[ordinal] = [(0, len(text))] if ordinal >= 4 else ranges
        chapters.append({"ordinal": ordinal, "text": text, "href": f"c{ordinal}.xhtml"})
        atoms.append({"title": title, "char_len": len(text)})
    return chapters, {"mode": "file-driven", "atoms": atoms}, held


def anchor(atom=4, quote=ANCHOR):
    return ReadAnchor(atom=atom, quote=quote, prefix="", cfi="place", position_epoch=0)


def cast(person, together=None, events=None):
    entry = next(item for item in ROSTER if item["entity_id"] == person)
    other = next((item for item in ROSTER if item["entity_id"] == together), None)
    return {"roster": ROSTER, "entry": entry, "other": other, "events": events or {}}


def history(person, together=None, *, poisoned=False, at=None, **options):
    chapters, manifest, held = book(poisoned=poisoned)
    return encounters(chapters, manifest, held, at or anchor(), cast(person, together), **options)


def search(query, *, poisoned=False, parts=BOOK, **options):
    chapters, manifest, held = book(parts, poisoned=poisoned)
    return name_mentions(chapters, manifest, held, anchor(), query, **options)


def test_the_history_counts_only_whole_names_of_one_owner_in_read_text_before_the_anchor():
    """The break it catches: a mention counted, quoted, ordered or paged from text the reader may
    not use, a name inside a longer name of something else ("Castle Dracula") or a name two
    entries share ("Madam") credited to one of them, or a mention before its owner is met."""
    found = history(1)
    assert [(row["atom"], row["mentions"], len(row["scenes"])) for row in found["chapters"]] == [
        (4, 1, 1), (3, 2, 2), (1, 1, 1)]
    assert [scene["name"] for scene in found["chapters"][1]["scenes"]] == ["Dracula",
                                                                           "Count Dracula"]
    assert found["next"] is None
    assert (found["first"]["atom"], found["first"]["scene"]["quote"]) == (
        1, "Jonathan rode out. Dracula was a name he feared.")
    assert history(1, poisoned=True) == found
    assert history(4)["chapters"][0]["scenes"][0]["quote"].startswith("Jonathan reached")
    assert history(4)["chapters"][0]["mentions"] == 1          # "Madam" is Mina's and Lucy's
    # Lucy is met in chapter three: her name in chapter one is not yet a mention of her.
    assert history(5) == {"chapters": [], "next": None, "first": None}
    for person in (2, 3, 4):
        assert history(person, poisoned=True) == history(person), person
    # A lower anchor shows less: chapter four is past it.
    lower = anchor(3, "Count Dracula bowed to Jonathan.")
    assert [row["atom"] for row in history(1, at=lower)["chapters"]] == [3, 1]
    assert [row["atom"] for row in history(1, at=lower, poisoned=True)["chapters"]] == [3, 1]


def test_together_is_two_names_within_240_characters_inside_one_read_stretch():
    """The break it catches: two names far apart, or either side of an unread gap, counted as a
    page naming both; or a quote that does not hold both names."""
    found = history(1, 2)
    assert [(row["atom"], row["mentions"]) for row in found["chapters"]] == [(3, 2), (1, 1)]
    first = found["chapters"][1]["scenes"][0]
    assert first["name"] == "Jonathan" and first["quote"].startswith("Jonathan rode out. Dracula")
    assert history(1, 2, poisoned=True) == found
    # Each name is read as its own history reads it: chapter one writes "will" as an ordinary
    # word, so chapter two's "Will you stay, Bob?" is no page naming Will Smith and Bob.
    roster = [{"entity_id": 1, "canonical_name": "Will Smith", "aliases": [], "type": "character",
               "revealed_at": 1, "members": [1]},
              {"entity_id": 2, "canonical_name": "Bob", "aliases": [], "type": "character",
               "revealed_at": 2, "members": [2]}]
    chapters, manifest, held = book([("One", [("R", "Will Smith said he will come.")]),
                                     ("Two", [("R", f"Bob waited. Will you stay, Bob? {ANCHOR}")])])
    both = {"roster": roster, "entry": roster[0], "other": roster[1], "events": {}}
    assert encounters(chapters, manifest, held, anchor(2), both)["chapters"] == []


def test_every_scene_opens_where_its_words_are_even_among_repeated_sentences():
    """The break it catches: a scene whose quote does not start with its prefix and name, or
    whose long context is not the read text itself, so the client cannot tell repeated
    sentences apart."""
    parts = [("One", [("R", "Dracula smiled. " * 120 + ANCHOR)])]
    chapters, manifest, held = book(parts)
    found = encounters(chapters, manifest, held, anchor(1), cast(1))
    [row] = found["chapters"]
    assert row["mentions"] == 120 and len(row["scenes"]) == 2
    text = chapters[0]["text"]
    for scene in [*row["scenes"], found["first"]["scene"]]:
        assert scene["quote"].startswith(scene["prefix"] + scene["name"])
        assert scene["before"] + scene["name"] + scene["after"] in text[:text.index(ANCHOR)]


def test_the_history_comes_twelve_chapters_at_a_time_with_the_first_only_on_the_first_page():
    parts = [(f"Part {n}", [("R", f"Dracula waits in part {n}.")]) for n in range(1, 15)]
    parts.append(("Part 15", [("R", ANCHOR)]))
    chapters, manifest, held = book(parts)
    at = anchor(15)
    page = encounters(chapters, manifest, held, at, cast(1))
    assert [row["atom"] for row in page["chapters"]] == list(range(14, 2, -1))
    assert page["next"] == 3 and page["first"]["atom"] == 1
    rest = encounters(chapters, manifest, held, at, cast(1), before=3)
    assert ([row["atom"] for row in rest["chapters"]], rest["next"], rest["first"]) == (
        [2, 1], None, None)


def test_notes_are_listed_only_where_the_name_is_read():
    events = {1: ["Jonathan arrives."], 2: ["A note on the contents page."],
              3: ["One.", "Two.", "Three.", "Four."]}
    chapters, manifest, held = book()
    found = encounters(chapters, manifest, held, anchor(), cast(1, events=events))
    assert {row["atom"]: row["events"] for row in found["chapters"]} == {
        4: [], 3: ["One.", "Two.", "Three."], 1: ["Jonathan arrives."]}


def test_the_name_search_matches_only_words_of_the_read_text():
    """The break it catches: a near or sound-alike match, a phrase choice, a count or ``next``
    decided by a word the reader has not read: "Darsy" occurs only unread, so it is never
    searched; "Darcy" is read once."""
    found = search("Darsy")
    assert found["matched"] == ["Darcy"]
    assert [(row["atom"], row["mentions"]) for row in found["chapters"]] == [(3, 1)]
    assert search("Darsy", poisoned=True) == found
    assert search("dracula")["matched"] == ["Dracula"]
    assert search("Jonathon")["matched"] == ["Jonathan"]                  # one edit
    assert search("Mia")["matched"] == []         # three letters: too few to guess "Mina" from
    # The name asked for is the longest word: none like it read, nothing shown (not every "Mr").
    titled = [("One", [("R", "Mr. Bennet met Madame de Saint-Méran. "), ("X", "Mr. Collins.")]),
              ("Two", [("R", ANCHOR)])]
    chapters, manifest, held = book(titled)
    assert name_mentions(chapters, manifest, held, anchor(2), "Mr. Collins")["matched"] == []
    assert name_mentions(chapters, manifest, held, anchor(2), "mr bennet")["matched"] == [
        "Mr. Bennet"]                             # as the book prints it
    # Two words as long as each other: the one the pages have, whichever was typed first.
    assert name_mentions(chapters, manifest, held, anchor(2), "Colins Bennet")["matched"] == [
        "Bennet"]
    found = name_mentions(chapters, manifest, held, anchor(2), "saint meran")
    assert found["chapters"][0]["scenes"][0]["name"] == "Saint-Méran"
    assert found["matched"] == ["Saint-Méran"]    # as the book prints it, not "Saint Méran"
    assert name_mentions(chapters, manifest, held, anchor(2), "\u0301Bennet")["matched"] == [
        "Bennet"]                                 # a stray accent first: no error
    assert search("count dracula")["matched"] == ["Count Dracula"]
    assert search("dracula's castle")["matched"] == ["Dracula"]           # no such phrase read
    for query in ("Draculaa", "Zzzz", "Mina Lucy", "wolves"):
        assert search(query, poisoned=True) == search(query), query
    assert search("Zzzz") == {"chapters": [], "next": None, "matched": []}
    unread_only = [("One", [("R", "Jonathan walks."), ("X", " Darsy waits.")]),
                   ("Two", [("R", ANCHOR)])]
    chapters, manifest, held = book(unread_only, poisoned=False)
    assert name_mentions(chapters, manifest, held, anchor(2), "Darsy")["matched"] == []
    assert name_mentions(chapters, manifest, held, anchor(2), "Dorsy")["matched"] == []


@pytest.mark.parametrize("word, key", [("darcy", "drs"), ("darsy", "drs"), ("philip", "flp"),
                                       ("knightley", "ntl"), ("wright", "rt"), ("thomas", "tms"),
                                       ("elizabeth", "alsbt"), ("xavier", "ksfr")])
def test_the_phonetic_key(word, key):
    """The same examples are in the client's tests (``storySearch``)."""
    assert phonetic_key(word) == key


# ---- the roster, the listing and the card, over the local story memory ----------------------------

def _memory(tmp_path, *, upto=99):
    """One book's memory; only rows revealed by ``upto`` when given (the same ids, as every
    later row is written after the earlier ones)."""
    store = Store(data_dir=str(tmp_path), trace=True)
    ids = {}
    with store.book("b", meta={"title": "B"}) as mem:
        for key, name, kind, at in [("mara", "Mara", "character", 1),
                                    ("league", "The Red-Headed League", "faction", 1),
                                    ("lodge", "Briony Lodge", "place", 1),
                                    ("garden", "garden", "place", 1),
                                    ("note", "note", "object", 1),
                                    ("tavern", "tavern", "place", 1),
                                    ("league2", "red-headed league", "faction", 2),
                                    ("jonas", "Jonas", "character", 2),
                                    ("key", "little golden key", "object", 3),
                                    ("vex", "Vex", "character", 3)]:
            if at <= upto:
                ids[key] = mem.add_entity(name, kind, revealed_at=at)
        mem.add_edge(ids["mara"], ids["tavern"], "other", "drinks at", revealed_at=1)
        for summary, at, who in [("Mara digs in the garden.", 1, ["mara", "garden"]),
                                 ("Jonas waters the garden.", 2, ["jonas", "garden", "league2"]),
                                 ("Mara reads a note.", 2, ["mara", "note"]),
                                 ("Vex burns the note.", 3, ["vex", "note"]),
                                 ("Vex sits in the garden.", 3, ["vex", "garden"])]:
            if at <= upto:
                mem.add_event(summary, at, 1, participants=[(ids[key], "actor") for key in who])
        if upto >= 2:
            mem.add_alias(ids["lodge"], "the Lodge", 2)
            mem.add_state(ids["lodge"], 2, {"note": "Irene has left the Lodge."})
        if upto >= 3:
            mem.add_alias(ids["lodge"], "Irene's house", 3)
            mem.add_state(ids["lodge"], 3, {"note": "The Lodge burns."}, )
            mem.add_state(ids["garden"], 3, {"note": "   "})
    return store, ids


def _shown(store, eff, ids):
    with store.book("b") as mem:
        return {"entities": entities_payload(mem, eff),
                "cards": {key: character_payload(mem, eff, ids[key]) for key in ids},
                "roster": entity_roster(mem, eff)}


def test_places_groups_and_things_are_folded_listed_and_carded_as_of_the_place(tmp_path):
    store, ids = _memory(tmp_path / "all")
    shown = _shown(store, 2, ids)
    listed = {row["name"]: row for row in shown["entities"]["entities"]}
    assert list(listed) == ["Mara", "Briony Lodge", "garden", "tavern", "The Red-Headed League",
                            "Jonas"]
    assert listed["The Red-Headed League"]["aliases"] == ["red-headed league"]
    assert listed["Briony Lodge"]["note"] == "Irene has left the Lodge."
    assert listed["Mara"]["note"] is None
    unlisted = [row for row in shown["roster"] if not row["listed"]]
    assert [row["canonical_name"] for row in unlisted] == ["note"]   # one event, no name, no tie
    # The folded id answers with the entry it was folded into; a person's card is unchanged.
    league, folded = shown["cards"]["league"], shown["cards"]["league2"]
    assert folded == league and league["entity_id"] == ids["league"]
    assert league["related"] == [{"entity_id": ids["jonas"], "name": "Jonas"}]
    assert shown["cards"]["garden"]["related"] == [{"entity_id": ids["mara"], "name": "Mara"},
                                                   {"entity_id": ids["jonas"], "name": "Jonas"}]
    assert shown["cards"]["mara"]["note"] is None and shown["cards"]["mara"]["related"] == []
    assert [tie["name"] for tie in shown["cards"]["tavern"]["ties"]] == ["Mara"]
    for key in ("key", "vex"):
        assert shown["cards"][key] is None
    # Nothing revealed after chapter 2 (a thing, a person, an alias, a note, an event, a
    # participant) changes a word: the same as a memory that never had it.
    early, early_ids = _memory(tmp_path / "early", upto=2)
    assert json.dumps(_shown(store, 2, early_ids), default=str) == json.dumps(
        _shown(early, 2, early_ids), default=str)
    later = _shown(store, 3, ids)
    assert {row["name"]: row["note"] for row in later["entities"]["entities"]}["Briony Lodge"] \
        == "The Lodge burns."
    assert {row["name"] for row in later["entities"]["entities"]} >= {"note", "Vex"}


def test_the_encounter_cast_is_the_roster_as_of_the_clamped_chapter(tmp_path):
    store, ids = _memory(tmp_path)
    with store.book("b") as mem:
        garden = encounter_cast(mem, 2, ids["garden"])
        assert garden["events"] == {1: ["Mara digs in the garden."],
                                    2: ["Jonas waters the garden."]}
        assert encounter_cast(mem, 3, ids["garden"], ids["vex"])["events"] == {
            3: ["Vex sits in the garden."]}
        with pytest.raises(LookupError):
            encounter_cast(mem, 2, ids["garden"], ids["vex"])           # met in chapter 3
        with pytest.raises(LookupError):
            encounter_cast(mem, 2, ids["key"])
        assert encounter_cast(mem, 2, ids["league2"])["entry"]["entity_id"] == ids["league"]


def test_a_folded_entry_keeps_its_latest_note_and_a_company_is_not_the_company(tmp_path):
    store = Store(data_dir=str(tmp_path))
    with store.book("b", meta={"title": "B"}) as mem:
        early = mem.add_entity("briony lodge", "place", revealed_at=1)
        late = mem.add_entity("Briony Lodge", "place", revealed_at=3)
        mem.add_state(early, 1, {"note": "Quiet."})
        mem.add_state(late, 3, {"note": "Burnt down."})
        for name in ("A Company", "The Company", "a tavern", "The Tavern"):
            mem.add_entity(name, "faction", revealed_at=1)
        names = [entry["canonical_name"] for entry in entity_roster(mem, 3)]
        assert names == ["briony lodge", "A Company", "The Company", "a tavern"]
        assert character_payload(mem, 3, early)["note"] == "Burnt down."
        assert character_payload(mem, 2, early)["note"] == "Quiet."
        # A split identity the Cast folds is one person beside a place too, and in the roster.
        zosima = mem.add_entity("Zosima", "character", revealed_at=1)
        father = mem.add_entity("Father Zosima", "character", revealed_at=1)
        mem.add_event("They pray at the lodge.", 1, 1,
                      participants=[(zosima, "actor"), (father, "actor"), (early, "place")])
        assert character_payload(mem, 3, early)["related"] == [
            {"entity_id": zosima, "name": "Zosima"}]
        assert [entry["members"] for entry in entity_roster(mem, 3)
                if entry["canonical_name"] == "Zosima"] == [[zosima, father]]


def test_mentions_keep_every_read_spelling_and_the_printed_phrase():
    parts = [("One", [("R", "JOSÉ GARCÍA. José García. Jose Garcia. MR DARCY. "),
                      ("X", " José García. "),
                      ("R", "Mr. Hale. Mr. Hale. Darcy. Darcy. " + ANCHOR)])]
    chapters, manifest, held = book(parts)
    for query in ("jose garcia", "José García", "jose jose garcia"):
        result = name_mentions(chapters, manifest, held, anchor(1), query)
        assert result["chapters"][0]["mentions"] == 3
        if query != "jose jose garcia":
            assert result["matched"] == ["JOSÉ GARCÍA"]
            assert result["chapters"][0]["scenes"][0]["name"] == "JOSÉ GARCÍA"
    # The commonest spellings "Mr" and "Darcy" are not the spellings in the phrase.
    found = name_mentions(chapters, manifest, held, anchor(1), "Mr. Darcy")
    assert found["matched"] == ["MR DARCY"]
    assert found["chapters"][0]["mentions"] == 1


def test_atlas_listing_matches_the_bounded_roster_without_per_entity_queries(tmp_path):
    from app.atlas import Window, world

    store, ids = _memory(tmp_path)
    with store.book("b") as mem:
        for n in (1, 2, 3):
            result = world(mem, Window("book", 0, n, 0, {}, n), n, None)
            expected = entities_payload(mem, n)["entities"]
            assert result["entities"] == expected
        for i in range(500):
            person = mem.add_entity(f"Somebody {i}", "character", revealed_at=1)
            mem.add_alias(person, f"Alias {i}", 1)
            mem.add_edge(person, ids["mara"], "other", "writes to", 1)
        start = len(mem.executed_sql)
        large = world(mem, Window("book", 0, 1, 0, {}, 1), 1, None)
        assert len(large["relationships"]) == 501
        assert 0 < len(mem.executed_sql) - start < 20


def test_browser_anchor_at_gutenberg_zero_width_spaces_preserves_offsets_and_uniqueness():
    from app.read_frontier import anchor_offset

    anchor = ReadAnchor(atom=1, quote="said? —how", prefix="said?", cfi="fixture", position_epoch=0)
    assert anchor_offset("She said?\ufeff—how", anchor) == len("She said?")
    text = "She said? \ufeff —how"
    assert anchor_offset(text, anchor.model_copy(update={"prefix": anchor.quote})) == len(text)
    # A browser cannot distinguish these two occurrences. Never choose the later one.
    with pytest.raises(ValueError, match="ambiguous"):
        anchor_offset("She said?\ufeff—how and then said? —how", anchor)


def test_cast_work_is_bounded_by_tables_not_by_the_number_of_names(tmp_path):
    from app.ingest.extraction.pipeline import all_entities
    from app.memory_views import graph_payload, notes_payload

    store, ids = _memory(tmp_path)
    with store.book("b") as mem:
        def counts():
            result = []
            for load in (lambda: graph_payload(mem, 2), lambda: notes_payload(mem, 2),
                         lambda: all_entities(mem.view(2)), lambda: entities_payload(mem, 2),
                         lambda: encounter_cast(mem, 2, ids["mara"], ids["jonas"]),
                         lambda: character_payload(mem, 2, ids["garden"])):
                before = len(mem.executed_sql)
                load()
                result.append(len(mem.executed_sql) - before)
            return result

        initial = counts()
        with mem.transaction():
            for i in range(100):
                member = mem.add_entity(f"Guest {i}", "character", revealed_at=1)
                mem.add_alias(member, f"Visitor {i}", 2)
                mem.add_alias(member, f"Future {i}", 3)
                mem.add_event("Visits.", 2, i, participants=[
                    (member, "actor"), (ids["garden"], "place")])
        assert counts() == initial
        assert initial[:4] == [3, 7, 6, 8]
        view = mem.view(2)
        assert view.alias_index()[member] == ["Visitor 99"]
        assert "Future" not in json.dumps(entities_payload(mem, 2))


def test_paired_encounters_keep_each_names_lowercase_evidence_and_printed_apostrophes():
    roster = [
        {"entity_id": 1, "canonical_name": "Rose Miller", "type": "character",
         "aliases": [], "revealed_at": 1},
        {"entity_id": 2, "canonical_name": "O'Brien", "type": "character",
         "aliases": [], "revealed_at": 2},
    ]
    cast = {"roster": roster, "entry": roster[0], "other": roster[1], "events": {}}
    parts = [("One", [("R", "They rose at dawn.")]),
             ("Two", [("R", "Rose and O’Brien. " + "Away. " * 50 + "Rose Miller meets OʼBrien.")]),
             ("Three", [("R", ANCHOR)])]
    result = encounters(*book(parts), anchor(3), cast)
    assert result["chapters"][0]["mentions"] == 1
    assert result["first"]["scene"]["name"] == "Rose Miller"
