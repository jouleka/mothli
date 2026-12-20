"""A return to one book. No generation, history writes or stored reminders.

The Atlas window is stricter than the chapter counter. A skipped line rules out a whole
chapter's notes and every later chapter's derived facts. A single verified stretch can
still be quoted, even in a chapter read out of order or one with no story memory.
"""
import hashlib
import json
import re

from app.atlas import CompletedThrough, atlas_source
from app.last_scene import scene
from app.retrieval_passages import normalize_source
from app.series import VolumeNotes, reminder_people, summary_text

# A short last thought with room to open more of the passage. Don't start after a title.
_END = re.compile(r"(?<!\b[A-Z])(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)[.!?…。！？]+[”’\"')]*\s+")


def _ending(text, budget):
    """A continuous ending of a checked summary, never spliced together or cut mid-sentence."""
    if not text or len(text.split()) <= budget:
        return text
    words = text.rsplit(maxsplit=budget)
    start = len(words[0])
    at = _END.search(text, max(0, start - 1))
    return text[at.end():] if at else text


def _recent(window, chapters, manifest, numbers):
    """Use one stretch, including at a chapter transition. Never join across a gap.
    Trim a sentence broken by the page turn when enough complete text precedes it."""
    for atom, ranges in reversed(window.held.items()):
        ch = chapters[atom - 1]
        text = normalize_source(ch["text"])
        start, end = ranges[-1]
        passage = text[start:end].rstrip()
        # An opening heading or an isolated couple of words is not a scene.
        if not passage or (not start and len(passage) < 48 and atom == window.atom
                           and end < len(text)):
            continue
        end = start + len(passage)
        near = max(start, end - 430)
        breaks = [m.end() for m in _END.finditer(text, near, end)]
        stop = end
        if (breaks and end - breaks[-1] < 140 and breaks[-1] - start > 120
                and passage.rstrip("”’\"')")[-1:] not in ".!?…。！？"):
            stop = breaks[-1] - 1
        first = max(start, stop - 275)
        if first > start:
            candidates = [at for at in breaks if at < stop - 70]
            if candidates:
                first = min(candidates, key=lambda at: abs(at - first))
            if not text[first - 1].isspace():
                space = text.find(" ", first, stop - 70)
                if space > 0:
                    first = space + 1
        piece = scene(ch, text, (first, stop), (start, end), window, manifest)
        # Even the preview stays inside these offsets. The main reader never moves.
        piece["full_page"] = False
        return {"chapter": numbers[atom], "scene": piece}
    return None


def reminder(book_id, body, catalog, settings, worker, store, *, present=None, recover=None):
    window, manifest, chapters = atlas_source(book_id, body, catalog, settings, worker)
    if isinstance(body, CompletedThrough):
        window = window.before(window.through)
    with store.book(book_id) as memory:
        durable = memory.completion_frontier(manifest["atoms"])
        language = memory.content_language()
        volume = VolumeNotes(present(memory, manifest) if present else memory,
                             manifest, window.through, durable)
    recent = _recent(window, chapters, manifest, volume.numbers)
    passage = recent["scene"] if recent else None
    lines = passage["before"] + passage["name"] + passage["after"] if passage else ""
    people = []
    for person in reminder_people(volume, recent=lines):
        detail = person["reminder"] or (person["met"] or {}).get("text")
        if detail:
            people.append({"entity_id": person["entity_id"], "name": person["name"], "text": detail})
        if len(people) == 4:
            break

    latest = [atom for atom in volume.numbers if atom <= volume.eff][-5:]
    gaps = volume.gaps.intersection(latest)
    recovered = recover(window, gaps) if gaps and recover else {}
    summaries = {row["revealed_at"]: row["summary"] for row in volume.summaries}
    notes = []
    for atom in latest:
        text = (recovered.get(atom, {}).get("recovered_summary") if atom in gaps
                else summaries.get(atom))
        notes.append({"atom": atom, "chapter": volume.numbers[atom], "text": summary_text(text or "") or None,
                      "unremembered": atom in gaps})
    # Don't serve an old synopsis as "where we left off". When memory lags or the
    # reader is deep into another chapter the quick view opens with the verified page.
    quick = None
    if notes and (window.atom <= notes[-1]["atom"]
                  or (window.atom == notes[-1]["atom"] + 1 and window.offset <= 2500)):
        quick = _ending(notes[-1]["text"], 75)
        if quick and len(quick.split()) > 100:
            quick = None
    for note in notes:
        note["text"] = _ending(note["text"], 180)
    partial = bool(volume.gaps or any(not row["text"] for row in notes)
                   or any(volume.eff < atom < window.atom for atom in volume.numbers)
                   or any(atom > volume.eff + 1 or len(ranges) > 1 or ranges[0][0] > 0
                          for atom, ranges in window.held.items()))
    identity = [window.incarnation, window.epoch, window.atom, window.offset, window.held, volume.eff]
    # Recheck edition, reading pass and confirmed ranges under the position lock, without
    # reading the private overlay. An in-flight mark-unread must invalidate this response.
    catalog.atlas_entries(book_id, window, check_only=True)
    return {"boundary": hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
            "language": language, "as_of_chapter": volume.eff, "partial": partial,
            "quick": quick, "recent": recent, "people": people, "chapters": notes}
