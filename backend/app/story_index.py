"""The encounter history and the name search over the pages read, in both modes (ADR 0063).

Story memory gives the names and the notes, as of the clamped chapter (``entity_roster`` over
``mem.view(eff)``); the book's text is read only inside the reader's read stretches before the
page anchor (``app.last_scene.read_stretches``). Nothing past either bound reaches a result, a
count, an order, ``matched``, ``next``, ``first`` or an error. No model is called.

Two names "together" are a place where a name of each is found within 240 characters of the other
in one read stretch: a co-mention, never called a meeting.
"""
import re
from collections import Counter
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.last_scene import (
    name_finder,
    names_in,
    ordinary_in,
    read_source,
    read_stretches,
    scene,
)
from app.memory_views import _event_ids, entity_roster
from app.read_frontier import ReadAnchor
from app.unicode_text import fold_accents, is_proper_word

PAGE = 12        # chapters a page, latest first
APART = 400      # a chapter's last place is shown too when it starts this far after its first
NEAR = 240       # two names this close name both
EVENTS = 3       # story memory's notes shown at a chapter
_WORDS = re.compile(r"[^\W_]+")
_Before = Annotated[StrictInt, Field(ge=1, le=2**31 - 1)]


class EncountersRequest(BaseModel):
    atlas: bool = False
    bookmark: Annotated[StrictInt, Field(ge=0, le=2**31 - 1)] | None = None
    model_config = ConfigDict(extra="forbid")
    anchor: ReadAnchor
    together: StrictInt | Annotated[str, Field(max_length=64)] | None = None
    before: _Before | None = None


class MentionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: ReadAnchor
    query: str = Field(min_length=1, max_length=80)
    before: _Before | None = None


def encounter_cast(mem, eff, person, together=None):
    """What story memory gives an encounter history as of ``eff``: the roster, the entry asked for
    (an id folded into another stands for that one) and the one it is asked ``together`` with,
    and by chapter the summaries of the visible events they take part in (both of them, with
    ``together``), in story order. LookupError when either is not in the roster."""
    v = mem.view(eff)
    aliases, participation, _ = v.roster_index()
    roster = entity_roster(mem, eff, aliases=aliases, events=participation)
    entry = _entry(roster, person)
    other = None if together is None else _entry(roster, together)
    if other is entry:
        raise LookupError("unknown character")
    ids = _event_ids(participation, entry["members"])
    if other is not None:
        ids &= _event_ids(participation, other["members"])
    events = {}
    for event in v.timeline():
        if event["event_id"] in ids:
            events.setdefault(event["revealed_at"], []).append(event["summary"])
    return {"roster": roster, "entry": entry, "other": other, "events": events}


def _entry(roster, person):
    found = next((entry for entry in roster
                  if str(person) in map(str, entry["members"])), None)
    if found is None:
        raise LookupError("unknown character")
    return found


def lookup_encounters(book_id, body, cast, catalog, settings, worker):
    manifest, chapters, held = read_source(book_id, body.anchor, catalog, settings, worker)
    return encounters(chapters, manifest, held, body.anchor, cast, body.before)


def encounters(chapters, manifest, held, anchor, cast, before=None):
    """The ``/encounters`` body: the chapters whose read text names the entry (or names both),
    latest first, ``PAGE`` at a time below ``before``; and, on the first page, the earliest."""
    entry, other = cast["entry"], cast["other"]
    ours = [found for found in (entry, other) if found is not None]
    # Verify the anchor and normalize each read chapter just once. Lowercase evidence
    # starts at each name's own reveal, whereas paired scenes require both reveals.
    first, both = min(f["revealed_at"] for f in ours), max(f["revealed_at"] for f in ours)
    stretches = list(read_stretches(chapters, manifest, held, anchor, first))
    finds = [name_finder(cast["roster"], str(f["entity_id"]),
                         ordinary_in(stretches, first=f["revealed_at"])) for f in ours]
    if first != both:
        stretches = [item for item in stretches if item[0]["ordinal"] >= both]
    if None in finds:
        return {"chapters": [], "next": None, "first": None}
    body, earliest = _listing(stretches, lambda text, ranges: _places(finds, text, ranges),
                              anchor, manifest, before, cast["events"])
    body["first"] = None
    if before is None and earliest is not None:
        ch, text, place = earliest
        body["first"] = {"atom": ch["ordinal"], "scene": _scene(ch, text, place, anchor, manifest)}
    return body


def _places(finds, text, ranges):
    """Each place in one chapter's read text: ``(span, stretch, reach)`` of each name found, or,
    with two finders, of the earlier name of each pair of theirs within ``NEAR`` of each other."""
    places = []
    for start, end in ranges:
        if len(finds) == 1:
            places += [(span, (start, end), span[1]) for span in names_in(finds[0], text, start, end)]
            continue
        marks = sorted([(*span, 0) for span in names_in(finds[0], text, start, end)]
                       + [(*span, 1) for span in names_in(finds[1], text, start, end)])
        at = 0
        while at + 1 < len(marks):
            (found, stop, who), (later, reach, whose) = marks[at], marks[at + 1]
            if who != whose and later - stop <= NEAR:
                places.append(((found, stop), (start, end), reach))
                at += 2
            else:
                at += 1
    return places


def _scene(ch, text, place, anchor, manifest):
    span, stretch, reach = place
    return scene(ch, text, span, stretch, anchor, manifest, reach)


def _listing(stretches, places_of, anchor, manifest, before, events=None):
    """The chapters with places below ``before``, latest first, at most ``PAGE``; ``next``, the
    ``before`` of the next page when there is one; and the earliest place found."""
    listed, more, earliest = [], False, None
    for ch, text, ranges in stretches:
        if before is not None and ch["ordinal"] >= before:
            continue
        places = places_of(text, ranges)
        if not places:
            continue
        earliest = ch, text, places[0]
        if len(listed) == PAGE:
            more = True
            if before is not None:
                break
            continue
        row = {"atom": ch["ordinal"], "mentions": len(places)}
        if events is not None:
            row["events"] = events.get(ch["ordinal"], [])[:EVENTS]
        shown = [places[0]] + ([places[-1]] if places[-1][0][0] - places[0][0][0] >= APART
                               else [])
        row["scenes"] = [_scene(ch, text, place, anchor, manifest) for place in shown]
        listed.append(row)
    return {"chapters": listed, "next": listed[-1]["atom"] if more else None}, earliest


# ---- the name search over the pages read (``/mentions``) -----------------------------------------

def lookup_mentions(book_id, body, catalog, settings, worker):
    manifest, chapters, held = read_source(book_id, body.anchor, catalog, settings, worker)
    return name_mentions(chapters, manifest, held, body.anchor, body.query, body.before)


def name_mentions(chapters, manifest, held, anchor, query, before=None):
    """The ``/mentions`` body: where a name with no card is found on the pages read.

    The query's words, accents and case folded, are matched against the words of the read text
    only: exactly (any word), else, for a query word of four letters or more, nearly (a proper
    word at most 1 edit away, 2 for a query word of six letters or more, or sounding the same
    with the same first letter); exact first, then
    the fewest edits, then the most used. The chosen words are looked for in a row, when every
    query word has one; when that is nowhere in the read text, the longest query word's alone.
    Nothing when the longest query word has none."""
    stretches = list(read_stretches(chapters, manifest, held, anchor))
    counts = Counter()
    for _ch, text, ranges in reversed(stretches):
        for start, end in ranges:
            counts.update(_WORDS.findall(text, start, end))
    # Keep every printed variant in the read stretches. Picking one spelling per word
    # can miss whole phrases when their words are usually capitalized differently.
    words = _WORDS.findall(_fold(query))
    if not words:
        return {"chapters": [], "next": None, "matched": []}
    variants = {}
    for surface in counts:
        variants.setdefault(_fold(surface), []).append(surface)
    choices = {word: _choose(word, counts, variants) for word in dict.fromkeys(words)}
    chosen = [(word, choices[word]) for word in words]
    # The longest word is the name asked for: with none like it on the pages read there is
    # nothing to show ("Mr. Collins" before he comes is not every "Mr").
    most = max((len(word) for word, _surface in chosen), default=0)
    longest = next((surface for word, surface in chosen if len(word) == most and surface), None)
    surfaces = [surface for _word, surface in chosen]
    phrases = [surfaces] if longest and len(surfaces) > 1 and all(surfaces) else []
    for phrase in [*phrases, [longest]] if longest else []:
        find = _in_a_row(phrase)
        # As the book prints it on the pages read ("d’If", not the query's two words "d If").
        shown = next((text[found:stop] for _ch, text, ranges in stretches for start, end in ranges
                      for found, stop in names_in(find, text, start, end)), None)
        if shown:
            def places_of(text, ranges, find=find):
                return _places([find], text, ranges)
            body, _earliest = _listing(stretches, places_of, anchor, manifest, before)
            return {**body, "matched": [" ".join(shown.split())]}
    return {"chapters": [], "next": None, "matched": []}


def _in_a_row(surfaces):
    """A finder of the words in a row, whole, with whatever punctuation the book puts between
    them: "Mrs. Harker", "Saint-Méran", "d’If"."""
    parts = ["(?:" + "|".join(map(re.escape, spellings)) + ")" for spellings in surfaces]
    pattern = re.compile(r"(?<!\w)" + r"[\W_]{1,3}".join(parts) + r"(?!\w)")
    return lambda text: (match.span() for match in pattern.finditer(text))


def _fold(text):
    return fold_accents(text).casefold()


def _choose(word, counts, variants):
    """The printed forms of the chosen word, or None. Only proper words are guesses."""
    if word in variants:
        return variants[word]
    if len(word) < 4:                      # too short to guess a spelling from: "xq" is not "X"
        return None
    limit, key, best = (1 if len(word) <= 5 else 2), phonetic_key(word), None
    for surface, count in counts.items():
        folded = _fold(surface)
        close = abs(len(folded) - len(word)) <= limit
        alike = folded[:1] == word[:1]
        if not (close or alike) or not is_proper_word(surface):
            continue
        distance = _distance(folded, word)
        if distance <= limit or (alike and phonetic_key(folded) == key):
            if best is None or (distance, -count) < best[0]:
                best = (distance, -count), surface
    if best is None:
        return None
    return [surface for surface in variants[_fold(best[1])] if is_proper_word(surface)]


def _distance(a, b):
    """Damerau-Levenshtein distance (each adjacent swap one edit; the optimal string alignment
    form)."""
    before, row = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            cost = min(row[j] + 1, current[j - 1] + 1, row[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            current.append(cost)
        before, row = row, current
    return row[-1]


def phonetic_key(word):
    """How a folded, lowercase word sounds, roughly (the client's search has the same rules in
    TypeScript, ``frontend/src/companion/storySearch.ts``): ph→f, ck→k, c→s before e/i/y else k,
    q→k, x→ks, z→s, v→f, gh dropped, a leading kn→n and wr→r, w and h dropped after the first
    letter, y→i, every vowel after the first letter dropped, a leading vowel→a, repeated letters
    once. "darcy" and "darsy" are both "drs"."""
    word = word.replace("ph", "f").replace("ck", "k")
    word = re.sub("c(?=[eiy])", "s", word).replace("c", "k").replace("q", "k")
    word = word.replace("x", "ks").replace("z", "s").replace("v", "f").replace("gh", "")
    if word.startswith(("kn", "wr")):
        word = word[1:]
    word = word[:1] + re.sub("[wh]", "", word[1:])
    word = word.replace("y", "i")
    word = word[:1] + re.sub("[aeiou]", "", word[1:])
    if word[:1] and word[0] in "aeiou":
        word = "a" + word[1:]
    return re.sub(r"(.)\1+", r"\1", word)
