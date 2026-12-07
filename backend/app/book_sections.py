"""A book's own divisions, read from its text: the sections a book page's who's who is cut into.

The EPUB's files (the reader's "chapters") don't always follow the book: an illustrated edition may
start a file at a picture caption, so one file holds the end of one stave and the start of the next
(A Christmas Carol, Project Gutenberg #46, listed people from Stave II under "Chapter 1"). So the
pages cut a book at its **own numbered headings** ("STAVE TWO", "CHAPTER XII", "Letter 4", "BOOK THE
FIRST"), wherever they fall in the files, and call each section what the book calls it.

- ``divisions`` finds the headings and keeps the ones that start real text (a table of contents
  lists the same headings with nothing between them). It picks the finest unit the book numbers (its
  chapters, inside its books) and follows the numbers: a run that restarts at 1 inside a chapter
  and then gives way to the chapter's own numbers again (Moby-Dick's whale "BOOK I … CHAPTER I") is
  not the book's division. Where a number is missing (a heading printed as a picture: Pride and
  Prejudice's Chapters XXVII and XXVIII), the text is cut at the edition's file boundaries in that
  stretch, but only when there is exactly one for each missing number; otherwise the book fails.
  The text before the first heading (title page, preface, contents) is left out: a preface can
  tell the whole story.
- ``spanning`` is the check: the sections in which another of the book's own divisions begins.

Only the unit and its number are ever shown ("Stave Two", "Book III, Chapter 4"), never a heading's
title, which can give its chapter away.
"""
from __future__ import annotations

import re

_UNITS = ("STAVE", "CHAPTER", "LETTER", "CANTO", "EPISODE", "BOOK", "PART", "VOLUME", "EPILOGUE")
# Larger units hold smaller ones: a chapter is labelled with its book when chapter numbers restart.
_HIGHER = ("VOLUME", "BOOK", "PART", "EPILOGUE")
_NUMBER_WORDS = ["ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN",
                 "TWELVE", "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN", "EIGHTEEN", "NINETEEN",
                 "TWENTY"]
_ORDINALS = ["FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "SIXTH", "SEVENTH", "EIGHTH", "NINTH", "TENTH",
             "ELEVENTH", "TWELFTH", "THIRTEENTH", "FOURTEENTH", "FIFTEENTH"]
_WORDS = _NUMBER_WORDS + _ORDINALS
_NUM = r"[IVXLC]+|\d{1,3}|" + "|".join(_WORDS)
_TITLE_NUM = r"[IVXLC]+|\d{1,3}|" + "|".join(word.capitalize() for word in _WORDS)
_SPACE = r"[ \t ]"
_UNIT_UPPER = "|".join(_UNITS)
_UNIT_TITLE = "|".join(unit.capitalize() for unit in _UNITS)
_PATTERNS = (
    # "STAVE TWO." anywhere (a heading the text cleaner ran into the line before it), in capitals.
    re.compile(rf"(?<![A-Za-z])(?P<unit>{_UNIT_UPPER}){_SPACE}+(?P<the>THE{_SPACE}+)?(?P<num>{_NUM})(?![A-Za-z])"),
    # "… the next adventure.” Book II THE WORLD BELOW": a book or part heading run into a line.
    re.compile(rf"(?<=[.!?”\"’]){_SPACE}+(?P<unit>Book|Part|Volume){_SPACE}+(?P<num>[IVXLC]+)(?={_SPACE}+[A-Z]{{2}})"),
    # "FIRST EPILOGUE", "SECOND PART".
    re.compile(rf"(?<![A-Za-z])(?P<num>{'|'.join(_ORDINALS)}){_SPACE}+(?P<unit>{_UNIT_UPPER})(?![A-Za-z])"),
    # "Chapter 12" / "Letter IV." / "Book the First" at a line's start, then its end or a title.
    re.compile(rf"(?m)^{_SPACE}*(?P<unit>{_UNIT_TITLE}){_SPACE}+(?P<the>the{_SPACE}+)?(?P<num>{_TITLE_NUM})"
               rf"(?:[.:]?{_SPACE}*$|[.:—–-]?{_SPACE}*(?=[A-Z“\"‘'—–-]))"),
)
# "XII." or "IV. THE FIVE ORANGE PIPS" alone on a line: a numbered heading with no unit word.
_BARE = re.compile(rf"(?m)^{_SPACE}*(?P<num>[IVXLC]+)(?:\.(?:{_SPACE}*$|{_SPACE}+(?=[A-Z][A-Z’'\-,;: ]{{3,}}$))"
                   rf"|{_SPACE}*\n{_SPACE}*\n)")  # "XII." / "IV. THE TITLE" / "III" then a blank line (not a drop capital)
# A heading starts real text when this many words follow it before the next heading.
MIN_WORDS = 60
# A piece of an edition's file standing in for a chapter whose heading is a picture.
MIN_PIECE = 120
# A chain of numbers may skip this many (headings printed as pictures) and still be one chain.
MAX_SKIP = 3


def _value(number: str) -> int | None:
    number = number.upper()
    if number.isdigit():
        return int(number)
    if number in _NUMBER_WORDS:
        return _NUMBER_WORDS.index(number) + 1
    if number in _ORDINALS:
        return _ORDINALS.index(number) + 1
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    if not number or any(char not in values for char in number):
        return None
    total = 0
    for index, char in enumerate(number):
        value = values[char]
        total += -value if index + 1 < len(number) and values[number[index + 1]] > value else value
    return total


def _printed(number: str) -> str:
    """How a number is shown: "XII" and "12" as printed, "TWO" as "Two"."""
    return number.upper() if re.fullmatch(r"[IVXLCivxlc]+", number) else number if number.isdigit() else number.capitalize()


def _headings(text: str) -> list[dict]:
    found: dict[int, dict] = {}
    for pattern in _PATTERNS:
        for match in pattern.finditer(text):
            value = _value(match.group("num"))
            if value is None or any(abs(match.start() - at) < 3 for at in found):
                continue
            unit, number = match.group("unit").capitalize(), _printed(match.group("num"))
            groups = match.groupdict()
            if match.start("num") < match.start("unit"):
                name = f"{number} {unit}"                      # "Second Epilogue"
            elif groups.get("the"):
                name = f"{unit} the {number}"                  # "Book the First"
            else:
                name = f"{unit} {number}"                      # "Stave Two", "Chapter XII"
            found[match.start()] = {"at": match.start(), "end": match.end(), "unit": unit.upper(),
                                    "value": value, "number": number, "name": name}
    for match in _BARE.finditer(text):
        value = _value(match.group("num"))
        if value is not None and not any(abs(match.start() - at) < 3 for at in found):
            found[match.start()] = {"at": match.start(), "end": match.end(), "unit": "", "value": value,
                                    "number": _printed(match.group("num")), "name": f"Chapter {_printed(match.group('num'))}"}
    return [found[at] for at in sorted(found)]


def _with_words(text: str, headings: list[dict]) -> list[dict]:
    for index, heading in enumerate(headings):
        end = headings[index + 1]["at"] if index + 1 < len(headings) else len(text)
        heading["words"] = len(text[heading["end"]:end].split())
    return headings


def _starts(text: str, headings: list[dict]) -> list[dict]:
    """The headings that begin real text: not a table of contents' entries, which come in a run
    with a title's worth of words between them, nor "BOOK II" followed at once by "CHAPTER I". A
    short chapter between long ones (Moby-Dick's "Midnight Aloft") is still a chapter."""
    headings = _with_words(text, headings)
    kept = []
    for index, heading in enumerate(headings):
        if heading["words"] >= MIN_WORDS:
            kept.append(heading)
            continue
        if heading["words"] < 8:
            continue  # a heading followed at once by another
        before = headings[index - 1]["words"] if index else MIN_WORDS
        after = headings[index + 1]["words"] if index + 1 < len(headings) else MIN_WORDS
        if before >= MIN_WORDS and after >= MIN_WORDS:
            kept.append(heading)  # a short chapter, not part of a list
    # The same heading twice in a row (a running head, or a heading and its repeat): one division.
    once = []
    for heading in kept:
        if once and once[-1]["unit"] == heading["unit"] and once[-1]["value"] == heading["value"]:
            continue
        once.append(heading)
    return once


def _chain(headings: list[dict]) -> list[dict]:
    """The longest run of numbers counting up from 1 (skipping a few at most): the book's own
    numbering, without a run nested inside one of its chapters. When the numbers run twice (a
    contents list with a line about each chapter, then the chapters), the later run is the book's."""
    best: list[dict] = []
    for begin, first in enumerate(headings):
        if first["value"] > 1 + MAX_SKIP:
            continue
        chain, expected = [], 1
        for heading in headings[begin:]:
            if expected <= heading["value"] <= expected + MAX_SKIP:
                chain.append(heading)
                expected = heading["value"] + 1
        if len(chain) >= len(best):
            best = chain
    return best


def _restarting(headings: list[dict], every: list[dict]) -> list[list[dict]] | None:
    """Numbers that restart at 1 in each book or part: the runs, each after a higher heading."""
    runs: list[list[dict]] = []
    for heading in headings:
        if not runs and heading["value"] <= 1 + MAX_SKIP:
            runs.append([heading])  # the first run may begin after a missing heading or two
        elif heading["value"] == 1:
            higher = [other for other in every if other["unit"] in _HIGHER and other["unit"] != heading["unit"]
                      and (not runs or runs[-1][-1]["at"] < other["at"]) and other["at"] < heading["at"]]
            if runs and not higher:
                return None  # restarts with nothing to tell the runs apart
            runs.append([heading])
        elif runs and runs[-1][-1]["value"] < heading["value"] <= runs[-1][-1]["value"] + 1 + MAX_SKIP:
            runs[-1].append(heading)
    return runs if len(runs) > 1 else None


def _context(heading: dict, every: list[dict]) -> str:
    higher = [other for other in every if other["unit"] in _HIGHER and other["unit"] != heading["unit"]
              and other["at"] < heading["at"]]
    if not higher:
        return ""
    return higher[-1]["name"]


def numbered_contents_sections(chapters: list[dict]) -> list[dict] | None:
    """Match printed contents entries to consecutive EPUB chapter titles. Some illustrated
    editions put each chapter number at the *end* of the preceding atom. Require agreement
    between number, title, and body before discarding the introductory matter."""
    for index, contents in enumerate(chapters):
        if (contents.get("title") or "").strip(" .").casefold() not in {"contents", "table of contents"}:
            continue
        entries = re.findall(r"\b([IVXLCDM]+)\.\s+([^\d]+?)\s+\d+\b", contents["text"])
        if len(entries) < 2:
            continue
        first = len(chapters) - len(entries)
        if first <= index:
            continue
        sections = []
        for ordinal, (number, title) in enumerate(entries, start=1):
            i = first + ordinal - 1
            chapter = chapters[i]
            heading = (chapter.get("title") or "").strip()
            body = chapter["text"].strip()
            if (number != _roman(ordinal)
                    or title.casefold().rstrip(".") != heading.casefold().rstrip(".")
                    or not body.startswith(heading)
                    or not re.search(rf"(?<!\w){number}\.$", chapters[i - 1]["text"].rstrip())):
                break
            body = body[len(heading):].strip()
            if ordinal < len(entries):
                body = body.removesuffix(f"{_roman(ordinal + 1)}.").rstrip()
            if not body:
                break
            sections.append({**chapter, "ordinal": ordinal, "label": f"Chapter {number}", "text": body})
        if len(sections) == len(entries):
            return sections
    return None


def divisions(chapters: list[dict]) -> tuple[list[dict] | None, list[str]]:
    """``(sections, problems)``. ``sections`` is ``[{ordinal, label, title, part_label, text}]`` cut at
    the book's own numbered headings, or None when it numbers no divisions of its own (it is then cut
    by its files, and checked with ``spanning``). ``problems`` says why a book can't be cut cleanly."""
    texts = [chapter.get("text", "") for chapter in chapters]
    text, files, at = "", [], 0
    for piece in texts:
        files.append(at)
        text += piece + "\n\n"
        at = len(text)
    every = _headings(text)
    starts = _starts(text, [dict(heading) for heading in every])
    by_unit: dict[str, list[dict]] = {}
    for heading in starts:
        by_unit.setdefault(heading["unit"], []).append(heading)
    plans, problems = {}, []
    for unit, found in by_unit.items():
        chain = _chain(found)
        runs = _restarting(found, every)
        restarting = sum(len(run) for run in runs) if runs and sum(len(run) for run in runs) >= 0.9 * len(found) else 0
        # The single run, measured from where it starts: a list of illustrations before it doesn't count…
        after = [heading for heading in found if chain and heading["at"] >= chain[0]["at"]]
        single = len(chain) if len(chain) >= 2 and len(chain) >= 0.9 * len(after) else 0
        # …but chapters of real length before it do: two volumes, both "Chapter I" onward, would
        # leave the first unlisted and the second's "Chapter VII" open to a reader of the first.
        before = [heading for heading in found if chain and heading["at"] < chain[0]["at"] and heading["words"] >= MIN_PIECE]
        if single and len(before) >= 3 and restarting < single:
            problems.append(f"{(unit or 'chapter').lower()} numbers start again with no heading to tell the runs apart")
            continue
        if restarting > single:
            plans[unit] = runs
        elif single:
            plans[unit] = [chain]
    if not plans:
        return (None, problems) if not problems else ([], problems)
    # The finest unit: the one with the most headings; a named unit before bare numerals. Another
    # unit that comes wholly before or after it joins it: Frankenstein's four letters, then its chapters.
    unit = max(plans, key=lambda name: (sum(len(run) for run in plans[name]), name not in _HIGHER, name != ""))
    runs = list(plans[unit])
    span = (runs[0][0]["at"], runs[-1][-1]["at"])
    for other, other_runs in plans.items():
        if other in (unit, "") or other in _HIGHER or len(other_runs) != 1:
            continue
        first, last = other_runs[0][0]["at"], other_runs[0][-1]["at"]
        if last < span[0] or first > span[1]:
            runs.append(other_runs[0])
            span = (min(span[0], first), max(span[1], last))
    runs.sort(key=lambda run: run[0]["at"])
    word = (unit or "CHAPTER").capitalize()
    cuts = []
    for run in runs:
        for index, heading in enumerate(run):
            cuts.append((heading["at"], heading["end"], heading["number"], heading))
            following = run[index + 1] if index + 1 < len(run) else None
            missing = following["value"] - heading["value"] - 1 if following else 0
            if missing <= 0:
                continue
            # Headings printed as pictures: cut at the edition's files in that stretch, one a number.
            inside = [start for start in files if heading["end"] < start < following["at"]
                      and len(text[start:following["at"]].split()) >= MIN_PIECE]
            inside = [start for position, start in enumerate(inside)
                      if len(text[start:(inside[position + 1] if position + 1 < len(inside) else following["at"])].split()) >= MIN_PIECE]
            if len(inside) != missing:
                problems.append(f"{word} {heading['number']}: no heading for the next {missing}, and the files don't say where")
                continue
            numeral = heading["number"].isupper() and re.fullmatch(r"[IVXLC]+", heading["number"])
            for step, start in enumerate(inside, start=1):
                value = heading["value"] + step
                cuts.append((start, start, _roman(value) if numeral else str(value), {**heading, "at": start}))
    cuts.sort(key=lambda cut: cut[0])
    restarts = len(plans[unit]) > 1
    out, bounds = [], []
    for index, (start, end, number, heading) in enumerate(cuts, start=1):
        stop = cuts[index][0] if index < len(cuts) else len(text)
        bounds.append((end, stop))
        label = heading["name"] if heading["at"] == start and heading.get("name") and heading["number"] == number \
            else f"{heading['unit'].capitalize() or word} {number}"
        if restarts:
            context = _context(heading, every)
            label = f"{context}, {label}" if context else label
        out.append({"ordinal": index, "label": label, "title": label, "part_label": "",
                    "text": _without_title(text[end:stop]), "at": start})
    # The check: no section holds the heading of the division after it.
    for (_start, _end, _number, heading), (begin, stop), section in zip(cuts, bounds, out):
        inside = [other for other in every if other["unit"] == heading["unit"] and begin <= other["at"] < stop
                  and other["value"] == heading["value"] + 1]
        if inside:
            problems.append(f"{section['label']} also holds {inside[0]['name']}")
    if len({section["label"] for section in out}) != len(out):
        problems.append("two sections would have the same name")
    first = runs[0][0]
    if first["value"] > 1 and len(text[:first["at"]].split()) >= 1500:
        problems.append(f"the book's first {word.lower()}s have no heading (it starts at {first['name']})")
    words = [len(section["text"].split()) for section in out]
    if len(out) > 5 and max(words) > 0.4 * sum(words):
        problems.append(f"{out[words.index(max(words))]['label']} holds most of the book: a heading must have been missed")
    return out, problems


_SMALL_WORDS = frozenset("a an and as at but by for from in into nor of on or the to with is was".split())


def _titlelike(line: str) -> bool:
    """"Mrs. Rachel Lynde Is Surprised", "The Period", "": a title (or nothing), not a line of prose."""
    words = [word for word in re.findall(r"[^\W\d_][\w’'-]*", line)]
    if not words:
        return True
    plain = re.sub(r"\b(Mr|Mrs|Ms|Dr|St|Mme|Mlle|Messrs|Capt|Col|Rev)\.", r"\1", line)
    if len(line.strip()) > 90 or re.search(r"[,;]\s|[.!?]\s+\S", plain.strip(" .")):
        return False
    capital = [word for word in words if word[0].isupper()]
    return len(capital) >= 0.7 * len([word for word in words if word.lower() not in _SMALL_WORDS] or words)


def _without_title(text: str) -> str:
    """A section's text without its heading's title ("Mrs. Rachel Lynde Is Surprised", "THE FIRST OF
    THE THREE SPIRITS"): the rest of the heading's line, and a short line in capitals after it.
    A title is never shown, and its words must not pass for a name or a line."""
    rest, _newline, after = text.partition("\n")
    if not _titlelike(rest):
        return text  # the heading runs straight into prose ("CHAPTER IV. When Jane and Elizabeth…")
    text = after
    first, _newline, after = text.lstrip().partition("\n")
    if first.strip() and (not rest.strip(" .:\t\u00a0") and _titlelike(first) or _capitals(first)):
        text = after  # the title on the heading's next line: "Mrs. Rachel Lynde Is Surprised"
    # A title in capitals run into the first line of prose: "MARLEY'S GHOST Marley was dead".
    return re.sub(r"^(\s*)[A-Z][A-Z’'-]{2,}(?:[ \t\u00a0]+(?:[A-Z][A-Z’'-]{2,}|OF|A|AN|IN|TO|AT|ON|BY)){1,10}[.:]?[ \t\u00a0]+"
                  r"(?=[A-Z][a-z])", r"\1", text, count=1)


def _capitals(line: str) -> bool:
    letters = [char for char in line if char.isalpha()]
    return bool(letters) and len(line) <= 90 and sum(char.isupper() for char in letters) >= 0.8 * len(letters)


def _roman(value: int) -> str:
    out = ""
    for number, letters in ((100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while value >= number:
            out, value = out + letters, value - number
    return out


def spanning(sections: list[dict]) -> list[str]:
    """The sections in which another of the book's own divisions begins (a heading followed by real
    text, after the section's own first lines): each must hold one division at most."""
    caught = []
    for section in sections:
        text = section.get("text", "")
        named = [heading for heading in _starts(text, _headings(text))
                 if heading["unit"] and heading["unit"] not in _HIGHER and len(text[:heading["at"]].split()) >= 40]
        if named:
            caught.append(f"{section.get('label') or section.get('title') or section['ordinal']}: "
                          f"also holds {named[0]['unit'].capitalize()} {named[0]['number']}")
    return caught


def files_spanning(chapters: list[dict], sections: list[dict]) -> list[str]:
    """The edition's files that hold the start of one of the book's divisions after their own first
    lines (``sections`` from ``divisions``, even when it found problems): cut by those files, a
    section would hold two divisions."""
    caught, at = [], 0
    for chapter in chapters:
        text = chapter.get("text", "")
        start, end = at, at + len(text)
        inside = [section for section in sections
                  if start < section.get("at", -1) < end and len(text[:section["at"] - start].split()) >= 40]
        if inside:
            caught.append(f"file {chapter['ordinal']}: holds the start of {inside[0]['label']}")
        at = end + 2
    return caught
