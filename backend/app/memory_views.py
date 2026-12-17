"""The story memory screens, built the same way in both modes (ADR 0042 section 9).

The cast (``/graph``), a person's card (``/character/{id}``), the story so far (``/notes``) and
the progress the app polls (``/ingest``). Moved from ``app/api/views.py`` and ``app/api/ingest.py``
without change: the local routes call these over a ``MemoryDB``, the hosted routes over a
``HostedBookStore`` snapshot, so the spoiler rules exist once.

THE CLAMP (``clamp``): a view shows the memory as of the smallest of the chapter asked for, the
reader's place and the last chapter whose memory is complete. Every read below then goes through
``mem.view(eff)``, whose rows are bounded by ``revealed_at <= eff`` and valid time.

ADR 0063 adds the roster (``entity_roster``: the people as ``/graph`` shows them, then the places,
groups and things), its listing (``/entities``) and, on a card, the last note on a place, group or
thing and the people it comes up with. Repairs are made in the view; nothing stored changes.
"""

from app.unicode_text import fold_accents, is_proper_word, words

_IDENTITY_HONORIFICS = {"father", "elder", "abbot", "brother", "mother", "sister"}
_OTHER_KINDS = ("place", "faction", "object")
_ARTICLES = frozenset({"the", "a", "an"})
_RELATED = 8


def clamp(requested, place, durable):
    """The chapter a view is shown as of: never past the reader's ``place`` or the ``durable``
    (complete) memory, and never past what was ``requested`` (a scrubber; None for the place)."""
    high_water = min(place, durable)
    return high_water if requested is None else min(requested, high_water)


def _honorific_variants(characters):
    """The legacy split identities among ``characters``: (variant id -> the id it is folded into,
    that id -> its variants)."""
    single_names = {}
    for character in characters:
        name = character["canonical_name"].strip()
        if len(name.split()) == 1:
            single_names.setdefault(name.casefold(), []).append(character)

    remap = {}
    folded = {}
    for character in characters:
        tokens = character["canonical_name"].strip().split()
        if len(tokens) != 2 or tokens[0].casefold().rstrip(".") not in _IDENTITY_HONORIFICS:
            continue
        candidates = single_names.get(tokens[1].casefold(), [])
        if len(candidates) == 1 and candidates[0]["entity_id"] != character["entity_id"]:
            canonical = candidates[0]
            remap[character["entity_id"]] = canonical["entity_id"]
            folded.setdefault(canonical["entity_id"], []).append(character)
    return remap, folded


def _coalesce_honorific_characters(characters, relationships, *, variants=None):
    """Repair legacy split identities in a view without mutating stored evidence.

    Only a two-token honorific plus an exact, unique one-token canonical name is folded; broad
    surname or fuzzy matching would risk merging distinct people.
    """
    remap, folded = variants if variants is not None else _honorific_variants(characters)
    if not remap:
        return characters, relationships

    merged_characters = []
    for character in characters:
        if character["entity_id"] in remap:
            continue
        variants = folded.get(character["entity_id"], [])
        aliases = list(character.get("aliases", []))
        for variant in variants:
            aliases.append(variant["canonical_name"])
            aliases.extend(variant.get("aliases", []))
            character["revealed_at"] = min(character["revealed_at"], variant["revealed_at"])
        character["aliases"] = list(dict.fromkeys(alias for alias in aliases
                                                   if alias != character["canonical_name"]))
        merged_characters.append(character)

    merged_relationships = []
    seen = set()
    for relationship in relationships:
        relationship["src_entity"] = remap.get(relationship["src_entity"], relationship["src_entity"])
        relationship["dst_entity"] = remap.get(relationship["dst_entity"], relationship["dst_entity"])
        if relationship["src_entity"] == relationship["dst_entity"]:
            continue
        key = (relationship["src_entity"], relationship["dst_entity"], relationship["rel_type"],
               relationship["label"], relationship["revealed_at"], relationship["invalid_at"])
        if key not in seen:
            seen.add(key)
            merged_relationships.append(relationship)
    return merged_characters, merged_relationships


def _called(name, aliases):
    """Somebody first met as "his wife" goes by the first real name revealed since, "Mrs. Bennet"."""
    def real(form):
        return any(is_proper_word(word.text) for word in words(form))
    shown = name if real(name) else next(filter(real, aliases), name)
    return shown, [form for form in [name, *aliases] if form != shown]


def _people(v, aliases):
    people = []
    for row in v.characters():
        name, others = _called(row["canonical_name"], aliases.get(row["entity_id"], []))
        people.append({**row, "canonical_name": name, "aliases": others})
    return people


def graph_payload(mem, eff):
    """The people graph as of ``eff``: the ``GET /graph`` body."""
    v = mem.view(eff)
    chars = _people(v, v.alias_index())
    rels = [dict(r) for r in v.relationships()]
    chars, rels = _coalesce_honorific_characters(chars, rels)
    # This endpoint is the people graph. Other visible entity types remain available through
    # cards/timeline, but every returned graph edge must resolve to a returned character.
    character_ids = {row["entity_id"] for row in chars}
    rels = [row for row in rels if row["src_entity"] in character_ids
            and row["dst_entity"] in character_ids]
    return {"as_of_chapter": eff, "characters": chars, "relationships": rels}


def character_payload(mem, eff, entity_id):
    """A person's card as of ``eff`` (the ``GET /character/{id}`` body), or None when they are not
    visible at ``eff``: the route answers that 404, the same as for an id that does not exist.

    A place, group or thing answers with its roster entry (an id folded into another answers with
    that one, its names as aliases), its last note and the people it comes up with (ADR 0063); a
    person's card has neither (``note`` None, ``related`` empty)."""
    v = mem.view(eff)
    entry = None
    if (v.bio(entity_id) or {}).get("type") not in (None, "character"):
        aliases, events, states = v.roster_index()
        roster = entity_roster(mem, eff, aliases=aliases, events=events)
        entry = next((item for item in roster
                      if entity_id in item["members"]), None)
    members = entry["members"] if entry else [entity_id]
    card = _character_card(mem, eff, members[0], members)
    if card is None:
        return None
    if entry is None:
        return {"as_of_chapter": eff, **card, "note": None, "related": []}
    if len(members) > 1:
        card["aliases"] = entry["aliases"]
    return {"as_of_chapter": eff, **card, "note": _note(states, members),
            "related": _related(v, members, roster, events)}


def entity_roster(mem, eff, *, aliases=None, events=None, first_by_id=None):
    """Everything story memory names as of ``eff`` (ADR 0063): the people exactly as ``/graph``
    shows them (honorific splits folded), then the places, groups and things.

    A place, group or thing whose name differs from an earlier-met one of its kind only by
    accents, case, a leading "the", "a" or "an", or punctuation is folded into that one: its
    names become aliases and its id answers for it (as a folded person's does). ``listed``: shown when browsing; every
    person, and another kind when it has a proper name, takes part in two visible events or has
    a visible tie (an unnamed "note" or "tavern" stays in the roster, so a name still has its
    owner, but is not browsed). ``members``: the ids an entry stands for, its own first."""
    v = mem.view(eff)
    if aliases is None or events is None:
        aliases, events, _ = v.roster_index()
    people = _people(v, aliases)
    if first_by_id is not None:
        first_by_id.update((person["entity_id"], person["revealed_at"]) for person in people)
    # The roster needs folded names, not the people graph's edge projection.
    variants = _honorific_variants(people)
    folded, _ = _coalesce_honorific_characters(people, [], variants=variants)
    _, by_character = variants
    roster = [{**person, "listed": True, "members": [
        person["entity_id"], *(variant["entity_id"] for variant in
                               by_character.get(person["entity_id"], []))]}
              for person in folded]
    tied = {end for edge in v.relationships() for end in (edge["src_entity"], edge["dst_entity"])}
    kept = {}
    for kind in _OTHER_KINDS:
        for row in v.entities_of_type(kind):
            if first_by_id is not None:
                first_by_id[row["entity_id"]] = row["revealed_at"]
            forms = aliases.get(row["entity_id"], [])
            names = [row["canonical_name"], *forms]
            same = " ".join(fold_accents(word).casefold()
                            for word in _named_words(row["canonical_name"]))
            entry = kept.get((kind, same or row["entity_id"]))
            if entry is None:
                entry = kept[(kind, same or row["entity_id"])] = {
                    "entity_id": row["entity_id"], "canonical_name": row["canonical_name"],
                    "type": kind, "revealed_at": row["revealed_at"], "aliases": [],
                    "members": []}
                roster.append(entry)
            entry["aliases"] = list(dict.fromkeys(
                name for name in [*entry["aliases"], *names] if name != entry["canonical_name"]))
            entry["members"].append(row["entity_id"])
    for entry in kept.values():
        entry["listed"] = (
            any(is_proper_word(word) for name in [entry["canonical_name"], *entry["aliases"]]
                for word in _named_words(name))
            or not tied.isdisjoint(entry["members"])
            or len(_event_ids(events, entry["members"])) >= 2)
    return roster


def entities_payload(mem, eff):
    """The ``GET /entities`` body: the listed roster as of ``eff``, by first chapter, then the
    roster's order. ``note``: the last note story memory keeps on a place, group or thing (never
    on a person: the people's card does not change)."""
    v = mem.view(eff)
    aliases, events, states = v.roster_index()
    roster = entity_roster(mem, eff, aliases=aliases, events=events)
    listed = sorted((entry for entry in roster if entry["listed"]),
                    key=lambda entry: entry["revealed_at"])
    return {"as_of_chapter": eff, "entities": [
        {"entity_id": entry["entity_id"], "name": entry["canonical_name"], "type": entry["type"],
         "aliases": entry["aliases"], "first_seen": entry["revealed_at"],
         "note": None if entry["type"] == "character" else _note(states, entry["members"])}
        for entry in listed]}


def _named_words(name):
    """A name's words, without a leading "the", or "a"/"an" before an ordinary word ("a tavern";
    "A Company" keeps its letter)."""
    found = [word.text for word in words(name)]
    first = found[0].casefold() if found else ""
    if first == "the" or (first in _ARTICLES and len(found) > 1 and not is_proper_word(found[1])):
        return found[1:]
    return found


def _event_ids(events, members):
    return {event for member in members for event in events.get(member, ())}


def _note(states, members):
    """The latest non-empty current note among the folded members."""
    latest = None
    for member in members:
        noted, state = states.get(member, (None, None))
        note = state.get("note") if isinstance(state, dict) else None
        if isinstance(note, str) and note.strip():
            if latest is None or noted > latest[0]:
                latest = noted, note
    return latest and latest[1]


def _related(v, members, roster, events):
    """The people in the visible events the entity takes part in, most shared events first (then
    the first met in story order), at most eight, each as the Cast shows them (a folded split
    identity is the one person). Taking part in one event is all it says."""
    ids = _event_ids(events, members)
    if not ids:
        return []
    # Preserve participants_of order within each event and count folded people once.
    shown = {member: entry for entry in roster for member in entry["members"]}
    present = {}
    for person in v.characters():
        member = person["entity_id"]
        for eid in events.get(member, ()):
            if eid in ids:
                entry = shown[member]
                present.setdefault(eid, {})[entry["entity_id"]] = entry["canonical_name"]
    shared, names = {}, {}
    for event in v.timeline():
        for person, name in present.get(event["event_id"], {}).items():
            shared[person] = shared.get(person, 0) + 1
            names.setdefault(person, name)
    ranked = sorted(shared, key=lambda person: -shared[person])
    return [{"entity_id": person, "name": names[person]} for person in ranked[:_RELATED]]


def notes_payload(mem, eff):
    """LIT-31 codex 'the story broken down': per-chapter summary + highlights (who first appears +
    that chapter's events) + the visible cast for name-chip wrapping. Highlights are grouped by
    ``revealed_at`` through the funnel (an entity/event stamped later than eff is never read), so the
    breakdown is spoiler-safe by construction — no gate needed (structured reads only)."""
    v = mem.view(eff)
    titles = {c["chapter_key"]: c["title"] for c in v.chapters()}
    new_by_ch: dict[int, list] = {}
    for e in _people(v, v.alias_index()):                     # type='character', revealed_at<=eff
        new_by_ch.setdefault(e["revealed_at"], []).append(
            {"entity_id": e["entity_id"], "name": e["canonical_name"]})
    events_by_ch: dict[int, list] = {}
    for ev in v.timeline():                                   # revealed_at<=eff, order-stable
        events_by_ch.setdefault(ev["revealed_at"], []).append(ev["summary"])
    chapters = [{"chapter_key": s["chapter_key"], "revealed_at": s["revealed_at"],
                 "title": titles.get(s["chapter_key"], ""), "summary": s["summary"],
                 "new_characters": new_by_ch.get(s["revealed_at"], []),
                 "events": events_by_ch.get(s["revealed_at"], [])}
                for s in v.chapter_summaries()]
    cast = _visible_cast(mem, eff)
    return {"as_of_chapter": eff, "cast": cast, "chapters": chapters}


def ingest_payload(progress, durable, status):
    """The ``GET /ingest`` body: how many chapters' memory is complete, and how building it goes."""
    return {"ingest_progress": min(progress, durable),
            "status": status["status"],
            "flags": status.get("flags") or [], "error": status.get("error")}


def _visible_cast(mem, eff):
    """The bookmark-bounded cast for the recap's clickable name affordances. Each visible surface form
    (a character's canonical name + each visible alias) paired with its ``entity_id`` (LIT-30), so a
    chip on 'Mitya' and one on 'Dmitri' both resolve to the ONE character card. All ``revealed_at <=
    eff`` — the client wraps ONLY these, so a name it makes clickable can never be a future entity.
    Deduped by name (a clean surface-form -> id map); read under the per-book lock."""
    v = mem.view(eff)
    out, seen = [], set()
    aliases = v.alias_index()
    for ch in v.characters():
        eid = ch["entity_id"]
        for name in [ch["canonical_name"], *aliases.get(eid, [])]:
            if name not in seen:
                seen.add(name)
                out.append({"name": name, "entity_id": eid})
    return out


def _character_card(mem, eff, entity_id, members=()):
    """LIT-30 name card for a character AS OF ``eff``: identity (``bio``) + visible ties (relationships
    touching the entity, resolved to the other endpoint's name). Returns None when the entity is not
    visible at ``eff`` (a future / unknown id) so the route can 404 — indistinguishable from
    nonexistent, no leak. Every read is funnel-bounded (``bio`` and ``relationships`` both apply the
    ``revealed_at <= eff`` filter + referential closure), so ties can only reach visible-both-endpoint
    edges — a tie to a not-yet-met character is absent. Structured data only; run under the per-book
    lock. No LLM/gate on this path. ``members``: the ids folded into this one (ADR 0063), whose
    ties are its own too."""
    v = mem.view(eff)
    bio = v.bio(entity_id)
    if bio is None:
        return None
    id2name = {e["entity_id"]: e["canonical_name"]
               for t in ("place", "faction", "object")
               for e in v.entities_of_type(t)}
    id2name.update((e["entity_id"], e["canonical_name"]) for e in _people(v, v.alias_index()))
    folded = set(members) - {entity_id}
    ours = folded | {entity_id}
    ties, seen = [], set()
    for e in v.relationships():                       # already restricted to visible-both-endpoints,
        if e["src_entity"] in ours and e["dst_entity"] in id2name:        # ordered by revealed_at
            other, direction = e["dst_entity"], "out"
        elif e["dst_entity"] in ours and e["src_entity"] in id2name:
            other, direction = e["src_entity"], "in"
        else:
            continue
        if other in seen or other in folded:
            continue                                  # one line per related person — the extraction
        seen.add(other)                               # emits overlapping edges; keep the first (earliest)
        ties.append({"entity_id": other, "name": id2name[other], "rel_type": e["rel_type"],
                     "label": e["label"], "direction": direction})
    name, aliases = (_called(bio["name"], bio["aliases"]) if bio["type"] == "character"
                     else (bio["name"], bio["aliases"]))
    return {"entity_id": entity_id, "name": name, "type": bio["type"],
            "aliases": aliases, "first_seen": bio["first_seen"],
            "status": bio["state"], "ties": ties}
