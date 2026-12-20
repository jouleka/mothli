"""A point-in-time Story Atlas, isolated from the reader's own pencil marks.

The Cast's completion rule (80% plus the ending) cannot authorize a map: a single
skipped line can contain the reveal. Require complete, consecutive content through
the exact page, even on a reread. Reading this snapshot never seeds a read map,
moves the reader, schedules extraction or touches the shared edition.
"""

from dataclasses import dataclass, replace
from secrets import randbits
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from app.content_scope import is_content
from app.memory_views import clamp, entity_roster
from app.read_frontier import ReadAnchor, anchor_offset, source_state
from app.read_map import still_read
from app.retrieval_passages import normalize_source

Chapter = Annotated[StrictInt, Field(ge=0, le=2**31 - 1)]
EntityId = StrictInt | Annotated[str, Field(min_length=1, max_length=64)]


class CompletedThrough(BaseModel):
    """No exact page anchor. Only consider finished chapters up to this lower ceiling."""
    model_config = ConfigDict(extra="forbid")
    position_epoch: StrictInt = Field(ge=0, le=2**63 - 1)
    bookmark: Chapter


class AtlasRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReadAnchor
    bookmark: Chapter | None = None


class PersonalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReadAnchor
    entity_id: EntityId
    together: EntityId | None = None
    nickname: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=2000)
    description: str = Field(default="", max_length=300)
    hidden: StrictBool = False
    incorrect: StrictBool = False
    revision: StrictInt = Field(ge=0, le=2**53 - 1)

    @field_validator("nickname", "note", "description")
    @classmethod
    def clean(cls, value):
        if "\x00" in value:
            raise ValueError("unexpected character")
        return value.strip()


@dataclass(frozen=True)
class Window:
    incarnation: str
    epoch: int
    atom: int
    offset: int
    held: dict
    through: int
    mapped: bool = False
    required: dict | None = None

    def verify(self, current):
        # A page read on another device can add to this map. A chapter marked
        # unread in flight invalidates the snapshot before it can be returned.
        if not still_read(self.required if self.required is not None else self.held, current):
            raise ValueError("reading ranges changed")

    def before(self, chapter):
        if chapter is None or chapter >= self.atom:
            return self
        # Clip the private entries and encounters, but recheck the entire range:
        # the response still advertises max_chapter to the history slider.
        return replace(self, atom=chapter, offset=2**31 - 1, required=self.held,
                       held={n: r for n, r in self.held.items() if n <= chapter})


def atlas_source(book_id, anchor, catalog, settings, worker):
    state, book, manifest, chapters = source_state(book_id, catalog, settings, worker)
    if state["position_epoch"] != anchor.position_epoch:
        raise ValueError("reading pass changed")
    if isinstance(anchor, CompletedThrough):
        atom = min(anchor.bookmark, state["bookmark"], len(chapters))
        offset = len(normalize_source(chapters[atom - 1]["text"])) if atom else 0
    else:
        atom = anchor.atom
        if atom > len(chapters) or chapters[atom - 1]["ordinal"] != atom:
            raise ValueError("changed chapter")
        offset = anchor_offset(chapters[atom - 1]["text"], anchor)
    mapped = settings.reader_read_map and settings.reader_page_context
    ranges = catalog.get_read_map(book_id, incarnation=book["incarnation"]) if mapped else {}
    held = {}
    through = 0
    for ch in chapters[:atom]:
        n = ch["ordinal"]
        if not is_content(manifest["atoms"][n - 1]):
            if through == n - 1:
                through = n
            continue
        length = len(normalize_source(ch["text"]))
        limit = offset if n == atom else length
        spans = ranges.get(n, []) if mapped else ([(0, length)] if n <= state["bookmark"] else [])
        visible = [(a, min(b, limit)) for a, b in spans if a < limit]
        if visible:
            held[n] = visible
        if through == n - 1 and (not length or visible == [(0, length)]):
            through = n
    window = Window(book["incarnation"], state["position_epoch"], atom, offset, held,
                    min(state["bookmark"], through), mapped)
    return window, manifest, chapters


def world(mem, window, durable, bookmark, *, targets=None):
    maximum = min(window.through, durable)
    eff = clamp(bookmark, maximum, durable)
    view = mem.view(eff)
    aliases, events, states = view.roster_index()
    first = {}
    roster = entity_roster(mem, eff, aliases=aliases, events=events, first_by_id=first)
    owners = {member: entry["entity_id"] for entry in roster for member in entry["members"]}
    if targets is not None:
        # A legacy "Father Corvus" can become an alias of a later "Corvus".
        # Key his private margin by the earliest visible member, so his note
        # survives the fold without ever registering a new story alias.
        order = {member: i for i, member in enumerate(first)}
        for entry in roster:
            target = (min(entry["members"], key=order.get)
                      if entry["type"] == "character" else entry["entity_id"])
            targets[str(entry["entity_id"])] = str(target)
    # First-person narration can omit a participant's name entirely. Give dated
    # ties context only from a visible event involving both, never from proximity.
    participation, by_chapter = {}, {}
    for member, event_ids in events.items():
        if member in owners:
            participation.setdefault(owners[member], set()).update(event_ids)
    for event in view.timeline():
        by_chapter.setdefault(event["revealed_at"], []).append(event)
    ties, seen, connected = [], set(), set()
    for edge in view.relationship_history():
        src, dst = owners.get(edge["src_entity"]), owners.get(edge["dst_entity"])
        if src is None or dst is None or src == dst:
            continue
        # A legacy early edge stamp cannot date the tie before both endpoints
        # were known. Use the original identities: an earlier alias cannot
        # make a tie visible before the raw endpoint actually existed.
        known = max(edge["revealed_at"], first[edge["src_entity"]], first[edge["dst_entity"]])
        if edge["invalid_at"] is not None and edge["invalid_at"] <= known:
            continue
        tie = {"src_entity": src, "dst_entity": dst, "label": edge["label"] or "",
               "rel_type": edge["rel_type"], "revealed_at": known,
               "invalid_at": edge["invalid_at"]}
        key = tuple(tie.values())
        if key not in seen:
            seen.add(key)
            for event in by_chapter.get(known, ()):
                if (event["event_id"] in participation.get(src, ())
                        and event["event_id"] in participation.get(dst, ())):
                    tie["shared_event"] = event["summary"]
                    break
            ties.append(tie)
            connected.update((src, dst))
    ties.sort(key=lambda tie: tie["revealed_at"])
    entities = []
    for entry in sorted(roster, key=lambda row: row["revealed_at"]):
        if not entry["listed"] and entry["entity_id"] not in connected:
            continue
        latest = max((states[m] for m in entry["members"] if m in states),
                     default=(0, None), key=lambda item: item[0])[1]
        note = latest.get("note") if isinstance(latest, dict) else None
        entities.append({"entity_id": entry["entity_id"], "name": entry["canonical_name"],
                         "type": entry["type"], "aliases": entry["aliases"],
                         "first_seen": entry["revealed_at"],
                         "note": note if isinstance(note, str) and note.strip() else None})
    return {"as_of_chapter": eff, "max_chapter": maximum,
            "entities": entities, "relationships": ties}


def personal(catalog, book_id, window, result, body, targets):
    """Apply the private layer last. Neither name matching nor extraction can see it."""
    listed = {str(entry["entity_id"]) for entry in result["entities"]}
    ids = {targets[str(e["entity_id"])]: e["entity_id"] for e in result["entities"]}
    edit = None
    if isinstance(body, PersonalRequest):
        a, b = str(body.entity_id), "" if body.together is None else str(body.together)
        if a not in listed or a == b or (b and b not in listed):
            raise LookupError("unknown entry")
        first, second = sorted((targets[a], targets[b])) if b else (targets[a], "")
        edit = (first, second, body.revision, body.model_dump(
            exclude={"anchor", "entity_id", "together", "revision"}))
    elif body.bookmark is not None:
        window = window.before(result["as_of_chapter"])
    records = catalog.atlas_entries(book_id, window, edit)
    return {**result, "personal": [
        {**fields, "entity_id": ids[a], "together": ids.get(b), "revision": revision}
        for (a, b), (revision, fields) in records.items() if a in ids and (not b or b in ids)
    ]}


def visible_entries(rows, window, edit):
    """Select the latest applicable version per target, then compare and swap.

    Each position gets an independent history. Editing while rereading cannot
    detect, overwrite or derive a revision number from a later note.
    """
    visible, priority, replaced = {}, {}, []
    for row in rows:
        ranges = row["ranges"]
        if not still_read(ranges, window.held):
            continue
        target = row["first_id"], row["second_id"]
        position = row["atom"], row["source_offset"]
        # At the same page prefer the most complete applicable context.
        # Restoring a skipped chapter thus restores the reader's original note.
        coverage = sum(end - start for spans in ranges.values() for start, end in spans)
        rank = position, coverage, row["revision"]
        if target not in priority or rank > priority[target]:
            priority[target] = rank
            visible[target] = row["revision"], row["fields"]
        if edit and target == edit[:2] and (
                position == (window.atom, window.offset) or not any(edit[3].values())):
            replaced.append((*position, row["revision"]))
    if edit is None:
        return visible, None
    first, second, expected, fields = edit
    current, previous = visible.get((first, second), (0, {}))
    if current != expected:
        if fields == previous:
            return visible, None  # identical retry after a lost response
        raise ValueError("atlas entry changed")
    # A clear on an empty margin has nothing to delete. Writing a tombstone
    # here would erase older entries made invisible by a gap in the read map.
    if not current and not any(fields.values()):
        return visible, None
    revision = randbits(52) + 1
    visible[first, second] = revision, fields
    return visible, (first, second, revision, fields, replaced)


def atlas(book_id, body, catalog, settings, worker, store, *, present=None, person=None):
    """Read exactly one validated source snapshot for a map or its passage details."""
    from app.story_index import encounter_cast, encounters

    window, manifest, chapters = atlas_source(book_id, body.anchor, catalog, settings, worker)
    bookmark = body.bookmark if not isinstance(body, PersonalRequest) else None
    with store.book(book_id) as memory:
        durable = memory.completion_frontier(manifest["atoms"])
        mem = present(memory, manifest) if present else memory
        if person is None:
            targets = {}
            result = world(mem, window, durable, bookmark, targets=targets)
        else:
            eff = clamp(bookmark, window.through, durable)
            cast = encounter_cast(mem, eff, person, body.together)
    if person is not None:
        held = window.before(eff).held if bookmark is not None else window.held
        history = encounters(chapters, manifest, held, body.anchor, cast, body.before)
        catalog.atlas_entries(book_id, window, check_only=True)
        return history
    return personal(catalog, book_id, window, result, body, targets)
