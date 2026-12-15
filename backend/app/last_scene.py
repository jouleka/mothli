"""Recover a named mention from a single, verified stretch of previously read source.

The pieces are shared with the encounter history and the name search (``app.story_index``, ADR
0063): ``read_source`` and ``read_stretches`` give the text the reader has read before the page
anchor and nothing else, ``name_finder`` finds the names one roster entry owns alone, and
``scene`` cuts what the reader is shown. A name is looked for inside each read stretch on its
own, so no unread character next to a stretch decides whether a name in it counts.
"""
import re

from app.content_scope import is_content
from app.read_frontier import anchor_offset, source_state
from app.retrieval_passages import normalize_source

_WORD = re.compile(r"\w")


def entry_of(people, person):
    selected = next((entry for entry in people if str(entry["entity_id"]) == person), None)
    if selected is None:
        raise LookupError("unknown character")
    return selected


def finder(names, holders=None):
    """``find(text)``: the ``(start, end)`` of each whole match of one of ``names`` (the longest
    at a place wins), leaving out one inside a whole longer name of ``holders[name]``, a list of
    ``(longer name, where name sits in it)``. A C-level search of these names alone: a book of
    millions of characters is read in a moment."""
    pattern = re.compile("(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                         + r")(?!\w)")
    holders = holders or {}

    def whole(text, start, name):
        return (start >= 0 and text.startswith(name, start)
                and not (start and _WORD.match(text, start - 1))
                and not _WORD.match(text, start + len(name)))

    def find(text):
        at = 0
        while match := pattern.search(text, at):
            start, end = match.span()
            if start and _WORD.match(text, start - 1):
                at = start + 1                    # inside a longer word: look on from the next
                continue
            if not any(whole(text, start - offset, longer)
                       for longer, offset in holders.get(match.group(), ())):
                yield start, end
            at = end
    return find


def name_finder(people, person):
    """A ``finder`` of the names only ``person`` owns among ``people``, or None if none is theirs
    alone. A name two entries share is nobody's, and a longer name of anyone else holding one of
    theirs is not theirs: "Mary Jane" is no mention of "Mary", nor "Castle Dracula" of
    "Dracula"."""
    owners = {}
    for entry in people:
        # Match a canonical name in its own spelling. Skip generic descriptive aliases and
        # single-letter initials that would otherwise be treated as named appearances.
        aliases = [alias for alias in entry["aliases"] if len(alias) > 1 and
                   (alias[0].isupper() or alias.lower() == alias.upper())]
        for name in [entry["canonical_name"], *aliases]:
            name = normalize_source(name)
            if name:
                owners.setdefault(name, set()).add(str(entry["entity_id"]))
    targets = {name for name, ids in owners.items() if ids == {person}}
    if not targets:
        return None
    holders = {name: [(longer, offset) for longer in owners
                      if longer not in targets and len(longer) > len(name)
                      for offset in _offsets(longer, name)]
               for name in targets}
    return finder(targets, holders)


def _offsets(longer, name):
    at = longer.find(name)
    while at >= 0:
        yield at
        at = longer.find(name, at + 1)


def read_stretches(chapters, manifest, held, anchor, first=1):
    """The reader's read text before the page anchor, latest chapter first: ``(chapter, text,
    ranges)`` for each chapter of the book proper from ``first`` to the anchor's with any of it
    read, ``text`` its whole normalized text and ``ranges`` its read stretches, cut at the
    anchor. The anchor is checked at once (ValueError); each chapter is read when it is reached."""
    chapter = next((ch for ch in chapters if ch["ordinal"] == anchor.atom), None)
    if chapter is None:
        raise ValueError("unknown anchor")
    cutoff = anchor_offset(chapter["text"], anchor)

    def stretches():
        for ch in reversed(chapters):
            ordinal = ch["ordinal"]
            if not first <= ordinal <= anchor.atom or not is_content(manifest["atoms"][ordinal - 1]):
                continue
            text = normalize_source(ch["text"])
            limit = cutoff if ordinal == anchor.atom else len(text)
            ranges = [(start, min(end, limit, len(text))) for start, end in held.get(ordinal, [])
                      if start < limit]
            if ranges:
                yield ch, text, ranges
    return stretches()


def names_in(find, text, start, end):
    """Each name ``find`` finds whole inside ``text[start:end]`` alone, at its place in ``text``."""
    return [(start + found, start + stop) for found, stop in find(text[start:end])]


def scene(ch, text, span, stretch, anchor, manifest, reach=None):
    """What the reader is shown of the name at ``span`` (to ``reach``, the end of a second name a
    quote must hold too), all of it inside its read ``stretch``."""
    (found, stop), (start, end) = span, stretch
    reach = stop if reach is None else reach
    left = max(start, found - 105)
    right = min(end, reach + 115)
    # Prefer complete words at the excerpt edges, preserving the original name offsets.
    if left > start and not text[left - 1].isspace():
        boundary = text.find(" ", left, found)
        left = boundary + 1 if boundary >= 0 else found
    if right < end and not text[right].isspace():
        boundary = text.rfind(" ", reach, right)
        right = boundary if boundary >= 0 else reach
    ordinal = ch["ordinal"]
    # An ordinary jump may show the surrounding printed page only when this entire
    # spine file belongs to an earlier, wholly read chapter.
    full_page = (manifest.get("mode") == "file-driven" and ordinal < anchor.atom
                 and start == 0 and end == len(text))
    return {"atom": ordinal, "quote": text[left:right], "name": text[found:stop],
            "full_page": full_page, "before": text[max(start, found - 850):found],
            "after": text[stop:min(end, stop + 850)], "prefix": text[left:found],
            "href": ch["href"], "files": list(ch.get("source_files") or [ch["href"].split("#")[0]])}


def find_scene(chapters, manifest, held, anchor, people, person):
    first_chapter = entry_of(people, person)["revealed_at"]
    find = name_finder(people, person)
    stretches = read_stretches(chapters, manifest, held, anchor, first_chapter)
    if find is None:
        return None
    for ch, text, ranges in stretches:
        last = None
        for start, end in ranges:
            for span in names_in(find, text, start, end):
                last = span, (start, end)
        if last:
            return scene(ch, text, *last, anchor, manifest)
    return None


def read_source(book_id, anchor, catalog, settings, worker):
    """The book's verified source and what of it the reader has read: ``(manifest, chapters,
    held)``. LookupError for a book that is not theirs; ValueError when the reading pass the
    anchor was taken in is not the current one."""
    state, book, manifest, chapters = source_state(book_id, catalog, settings, worker)
    if state["position_epoch"] != anchor.position_epoch:
        raise ValueError("reading pass changed")
    if settings.reader_read_map and settings.reader_page_context:
        held = catalog.get_read_map(book_id, incarnation=book["incarnation"])
    else:
        # Legacy position-only books authorize completed chapters.
        held = {ch["ordinal"]: [(0, len(ch["text"]))] for ch in chapters
                if ch["ordinal"] <= state["bookmark"]}
    return manifest, chapters, held


def lookup_scene(book_id, anchor, people, person, catalog, settings, worker):
    manifest, chapters, held = read_source(book_id, anchor, catalog, settings, worker)
    return {"scene": find_scene(chapters, manifest, held, anchor, people, str(person))}
