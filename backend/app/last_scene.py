"""Recover a named mention from a single, verified stretch of previously read source."""
import re

from app.content_scope import is_content
from app.read_frontier import anchor_offset, source_state
from app.retrieval_passages import normalize_source


def _names(people, person):
    owners = {}
    selected = next((entry for entry in people if str(entry["entity_id"]) == person), None)
    if selected is None:
        raise LookupError("unknown character")
    for entry in people:
        # Match a canonical name in its own spelling. Skip generic descriptive aliases and
        # single-letter initials that would otherwise be treated as named appearances.
        aliases = [alias for alias in entry["aliases"] if len(alias) > 1 and
                   (alias[0].isupper() or alias.lower() == alias.upper())]
        for name in [entry["canonical_name"], *aliases]:
            name = normalize_source(name)
            if name:
                owners.setdefault(name, set()).add(str(entry["entity_id"]))
    # Include longer names owned by someone else, so "Mary Jane" cannot match "Mary".
    targets = {name for name, ids in owners.items() if ids == {person}}
    if not targets:
        return None, targets, selected["revealed_at"]
    names = sorted(owners, key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)")
    return pattern, targets, selected["revealed_at"]


def find_scene(chapters, manifest, held, anchor, people, person):
    pattern, targets, first_chapter = _names(people, person)
    chapter = next((ch for ch in chapters if ch["ordinal"] == anchor.atom), None)
    if chapter is None:
        raise ValueError("unknown anchor")
    cutoff = anchor_offset(chapter["text"], anchor)
    if pattern is None:
        return None
    for ch in reversed(chapters):
        ordinal = ch["ordinal"]
        if not first_chapter <= ordinal <= anchor.atom or not is_content(manifest["atoms"][ordinal - 1]):
            continue
        text = normalize_source(ch["text"])
        limit = cutoff if ordinal == anchor.atom else len(text)
        ranges = [(start, min(end, limit, len(text))) for start, end in held.get(ordinal, [])
                  if start < limit]
        if not ranges:
            continue
        last = None
        index = 0
        for match in pattern.finditer(text):
            while index < len(ranges) and ranges[index][1] <= match.start():
                index += 1
            if index == len(ranges):
                break
            start, end = ranges[index]
            if start <= match.start() and match.end() <= end and match.group() in targets:
                last = match, start, end
        if last:
            last, start, end = last
            left = max(start, last.start() - 105)
            right = min(end, last.end() + 115)
            # Prefer complete words at the excerpt edges, preserving the original name offsets.
            if left > start and not text[left - 1].isspace():
                boundary = text.find(" ", left, last.start())
                left = boundary + 1 if boundary >= 0 else last.start()
            if right < end and not text[right].isspace():
                boundary = text.rfind(" ", last.end(), right)
                right = boundary if boundary >= 0 else last.end()
            quote = text[left:right]
            # An ordinary jump may show the surrounding printed page only when this entire
            # spine file belongs to an earlier, wholly read chapter.
            full_page = (manifest.get("mode") == "file-driven" and ordinal < anchor.atom
                         and start == 0 and end == len(text))
            return {"atom": ordinal, "quote": quote, "name": last.group(), "full_page": full_page,
                    "before": text[max(start, last.start() - 850):last.start()],
                    "after": text[last.end():min(end, last.end() + 850)],
                    "prefix": text[left:last.start()], "href": ch["href"],
                    "files": list(ch.get("source_files") or [ch["href"].split("#")[0]])}
    return None


def lookup_scene(book_id, anchor, people, person, catalog, settings, worker):
    state, book, manifest, chapters = source_state(book_id, catalog, settings, worker)
    if state["position_epoch"] != anchor.position_epoch:
        raise ValueError("reading pass changed")
    if settings.reader_read_map and settings.reader_page_context:
        held = catalog.get_read_map(book_id, incarnation=book["incarnation"])
    else:
        # Legacy position-only books authorize completed chapters.
        held = {ch["ordinal"]: [(0, len(ch["text"]))] for ch in chapters
                if ch["ordinal"] <= state["bookmark"]}
    return {"scene": find_scene(chapters, manifest, held, anchor, people, str(person))}
