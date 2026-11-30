"""Who's who, act by act and scene by scene, for the public pages of plays and dialogues
(``/library/<slug>``), as ``book_cast`` does for novels.

Built from the play's own text, at build time, with no model:

- **Who is on stage**: the play's own speaker labels ("HAMLET.", "LADY BRACKNELL.", "MRS. PEARCE"),
  checked against its cast list (Dramatis Personae, "Characters", "Persons of the Play"). A person is
  listed under the first scene in which they speak.
- **Where**: the play's own act and scene headings ("ACT II", "SECOND ACT", "SCENE III"), as the
  text gives them; never a scene's description, which can give it away.
- **What is said about them**: the cast list's own short description ("Prince of Denmark"), unless it
  could give something away ("afterwards", "disguised as"…), and the first words they speak.

The rule, as for novels: **nothing under a scene comes from a later one.** A person's first words
are from the scene they are listed under; the cast list is the play's front matter, read before the
first scene. An "Argument" or preface, which can tell the whole story, is never read.

Dialogues (Plato's, in Jowett's translation) are narrated rather than labelled ("said Socrates"), so
``dialogue_cast`` lists the dialogue's own "Persons of the Dialogue", each under the first part (Book I,
Book II…) that names them, with the persons list's description and the first line naming them. The
translator's introduction, before the persons list, is never read.
"""
from __future__ import annotations

import re

from app.book_cast import _trim, sentences

_NUMBER_WORDS = {"ONE": "I", "TWO": "II", "THREE": "III", "FOUR": "IV", "FIVE": "V", "SIX": "VI",
                 "FIRST": "I", "SECOND": "II", "THIRD": "III", "FOURTH": "IV", "FIFTH": "V", "SIXTH": "VI"}
_ROMAN = r"[IVXL]+|\d{1,2}"
_ACT = re.compile(
    rf"^\s*(?:ACT\s+(?P<a>{_ROMAN}|ONE|TWO|THREE|FOUR|FIVE|SIX|FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH)\b"
    rf"|(?P<b>FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH)\s+ACT\b)", re.M)
_SCENE = re.compile(rf"^\s*SCENE\s+(?P<s>{_ROMAN})\b", re.M | re.I)
# "HAMLET." / "MRS. HIGGINS." / "THE FLOWER GIRL [in the space…]" / "LYSISTRATA:" at a line's start.
_NAME_LABEL = r"(?:AN?[ ])?[A-Z][A-Z’'-]+(?:\.?[ ](?:(?!AND\b)[A-Z][A-Z’'-]+|OF|DE|LA|LE)){0,3}"
# "CORNELIUS, VOLTEMAND." / "ROSENCRANTZ AND GUILDENSTERN.": a speech given to each of them.
_LABEL = re.compile(rf"^[ \t\u00a0]*(?P<label>{_NAME_LABEL}(?:(?:,[ ]|[ ](?:AND|and)[ ]|[ ]&[ ]){_NAME_LABEL}){{0,3}})"
                    r"(?:\.|:|[ ]\[|[ \t]*$)", re.M)
# A label starting with one of these is a heading or a direction, not a speaker.
_NOT_SPEAKERS = frozenset("""
ACT SCENE CURTAIN EPILOGUE PROLOGUE TABLEAU END FINIS EXIT EXEUNT ENTER CONTENTS FOOTNOTES NOTE NOTES
CHARACTERS PERSONS DRAMATIS PERSONAE ARGUMENT INTRODUCTION PREFACE APPENDIX THE END DROP OFF STAGE
ALL BOTH SONG DANCE MUSIC FLOURISH ALARUM INDUCTION INTERLUDE
""".split())
# A title alone ("MRS. ELVSTED enters" cut short) is not a speaker either.
_TITLES_ALONE = frozenset("MR MRS MISS MS DR SIR LADY LORD MADAME MME MONSIEUR".split())
# A speaker's name on a line of its own, as some translations print it: "Creon." / "Leader."
_OWN_LINE_LABEL = re.compile(r"^[ \t\u00a0]*(?P<label>[A-Z][a-z’'-]+(?: [A-Z][a-z’'-]+)?)\.[ \t\u00a0]*$", re.M)
# The list's own heading, on a line of its own ("Dramatis Personæ", "CHARACTERS", "Persons of the Play").
_CAST_HEADING = re.compile(
    r"(?im)(?:(?:^|[ \t\u00a0])(?:Dramatis\s+Person\w*|(?:The\s+)?Persons\s+of\s+the\s+(?:Play|Drama|Comedy|Tragedy)"
    r"|Persons\s+Represented)|^[ \t\u00a0]*(?:(?:Description\s+of\s+)?Characters(?:\s+in\s+the\s+Play)?|The\s+Persons))"
    r"[ \t\u00a0]*[:.]?[ \t\u00a0]*$")
_PERSONS_OF_DIALOGUE = re.compile(r"PERSONS\s+OF\s+THE\s+DIALOGUE\s*:?", re.I)
# A cast-list description that could give something away is not shown.
_GIVES_AWAY = re.compile(
    r"(?i)\b(afterwards?|later|disguised|disguise|becomes?|became|supposed|really|in reality|secretly|"
    r"dies|died|death|killed|murder\w*|real name|true name|unknown|turns out|marries|married to|widow)\b")
MIN_PEOPLE = 4
LINE_CHARS = 200


def _roman(text: str) -> str:
    text = text.upper()
    if text in _NUMBER_WORDS:
        return _NUMBER_WORDS[text]
    if text.isdigit():
        value, out = int(text), ""
        for number, letters in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
            while value >= number:
                out, value = out + letters, value - number
        return out
    return text


def _shown(label: str) -> str:
    """"LADY BRACKNELL" -> "Lady Bracknell", "MRS. PEARCE" -> "Mrs. Pearce"."""
    small = {"OF": "of", "DE": "de", "LA": "la", "LE": "le", "THE": "the"}
    words = label.split()
    return " ".join(small.get(word, word.capitalize()) if index else word.capitalize()
                    for index, word in enumerate(words)).replace("’S", "’s")


def cast_list(text: str) -> list[tuple[str, str]]:
    """The play's own list of persons: ``[(NAME, description)]``, names as the list writes them."""
    heading = _CAST_HEADING.search(text or "")
    if not heading:
        return []
    out = []
    for line in text[heading.end():].splitlines()[:80]:
        line = line.replace("\u00a0", " ").strip().rstrip(".")
        if not line:
            continue
        if _ACT.match(line) or _SCENE.match(line) or line.upper().startswith(("SCENE", "THE SCENE", "PLACE")):
            break
        match = re.match(r"^(?P<name>[A-Z][A-Za-z’'. -]{1,48}?)(?:,\s+|\s+\(|\s*[—–]\s*|\s*$)(?P<rest>.*)$", line)
        if not match:
            continue
        name = match.group("name").strip().rstrip(",")
        letters = [char for char in name if char.isalpha()]
        if len(letters) < 2 or sum(char.isupper() for char in letters) < 0.7 * len(letters):
            continue
        out.append((name.upper(), match.group("rest").strip().rstrip(")").strip()))
    return out


def _description(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip(" ,;.")
    # "THISBE, WALL, MOONSHINE…": a line naming several people, not a description of one.
    if len(re.findall(r"\b[A-Z]{3,}\b", text)) >= 2:
        return ""
    if not text or len(text) > 110 or _GIVES_AWAY.search(text):
        return ""
    return text[:1].upper() + text[1:]


class _Cast:
    """Speaker labels mapped to the cast list: "HELMER" to "TORVALD HELMER", "MEPHIST" to
    "MEPHISTOPHILIS", "QUEEN" to "GERTRUDE, the Queen", each only when it fits one person."""

    def __init__(self, listed: list[tuple[str, str]]):
        self.listed = listed

    def find(self, label: str) -> tuple[str, str] | None:
        for name, description in self.listed:
            if name == label:
                return name, description
        words = [entry for entry in self.listed if label in entry[0].split()]
        if len(words) == 1:
            return words[0]
        if len(label) >= 4:
            starts = [entry for entry in self.listed if entry[0].split()[0].startswith(label)]
            if len(starts) == 1:
                return starts[0]
        role = [entry for entry in self.listed
                if re.search(rf"\b{re.escape(label.capitalize())}\b", entry[1])]
        if len(role) == 1:
            return role[0]
        return None


def _first_words(speech: str) -> str:
    """The first sentence a person speaks, without stage directions; verse keeps its line breaks as " / "."""
    speech = re.sub(r"^[^\[\]]{0,120}\]", " ", speech)  # the rest of a direction the label began: "[coyly]"
    speech = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", speech)  # stage directions
    lines = [re.sub(r"\s+", " ", line).strip() for line in speech.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    verse = len(lines) > 1 and sum(len(line) for line in lines) / len(lines) < 60
    speech = (" / " if verse else " ").join(lines).strip(" .,:;/")
    parts = sentences(speech)
    first = parts[0] if parts else speech
    if len(first) < 12 and len(parts) > 1:
        first = " ".join(parts[:2])
    return _trim(first.strip(" /"), "")


def play_cast(chapters: list[dict]) -> tuple[list[dict], str] | None:
    """``([{chapter, label, people: [{name, also, role, line, spoken, from, from_label}]}], units)``
    for a play with act (and scene) headings and speaker labels, or None. ``units`` is "scene" when
    the play has scenes, else "act"."""
    front = "\n".join(chapter.get("text", "") for chapter in chapters[:2])
    cast = _Cast(cast_list(front))
    labels_seen: dict[str, int] = {}
    everything = "\n".join(chapter.get("text", "") for chapter in chapters)
    global _LOWERCASE, _TITLE_CASE_LABELS
    _LOWERCASE = set(re.findall(r"\b[a-z][a-z’'-]+\b", everything))
    # Names on a line of their own are read only in a play that labels its speakers that way.
    _TITLE_CASE_LABELS = len(_LABEL.findall(everything)) < 30
    for chapter in chapters:
        for match in _labels(chapter.get("text", "")):
            for part in _parts(_label_of(match)):
                labels_seen[part] = labels_seen.get(part, 0) + 1

    def speaker(label: str) -> bool:
        words = label.replace(".", "").split()
        if not words or words[0] in _NOT_SPEAKERS or " ".join(words) in _TITLES_ALONE or len(label) < 2:
            return False
        return labels_seen.get(label, 0) >= 3 or cast.find(label) is not None

    # A play with no act or scene headings at all (a Greek tragedy) is one section, "the play".
    headless = not any(_ACT.search(chapter.get("text", "")) or _SCENE.search(chapter.get("text", ""))
                       for chapter in chapters)
    act, scene, started = "", "", False
    places: list[tuple[str, str]] = []       # (act, scene) in order of first speech
    first: dict[str, dict] = {}               # display name -> its entry
    for chapter in chapters:
        text = chapter.get("text", "")
        marks = sorted([(m.start(), "act", _roman(m.group("a") or m.group("b"))) for m in _ACT.finditer(text)]
                       + [(m.start(), "scene", _roman(m.group("s"))) for m in _SCENE.finditer(text)]
                       + [(m.start(), "label", m) for m in _labels(text)], key=lambda mark: mark[0])
        for index, (at, kind, value) in enumerate(marks):
            if kind == "act":
                act, scene, started = value, "", True
                continue
            if kind == "scene":
                if scene and value == "I" and not _ACT_BETWEEN(marks, index):
                    act = _next(act)  # "SCENE I" again with no act heading: the next act has begun
                scene, started = value, True
                continue
            speakers = [part for part in _parts(_label_of(value)) if speaker(part)]
            if not (started or headless) or not speakers:
                continue
            place = (act or "I", scene)
            if place not in places:
                places.append(place)
            end = marks[index + 1][0] if index + 1 < len(marks) else len(text)
            words = _first_words(text[value.end():end])
            for label in speakers:  # a joint speech is each speaker's first words too
                entry = cast.find(label)
                name = _shown(entry[0]) if entry else _shown(label)
                if name in first or not words:
                    continue
                first[name] = {"name": name, "also": [_shown(label)] if _shown(label) != name else [],
                               "role": _description(entry[1]) if entry else "", "line": words, "spoken": True,
                               "place": place, "chapter": chapter["ordinal"]}
    if not places or not first:
        return None
    has_scenes = any(scene for _act, scene in places)

    def label_of(place: tuple[str, str]) -> str:
        if headless:
            return "the play"
        act_part = f"Act {place[0]}"
        return f"{act_part}, Scene {place[1]}" if has_scenes and place[1] else act_part

    by_place: dict[tuple[str, str], list[dict]] = {}
    for person in first.values():
        by_place.setdefault(person["place"], []).append(person)
    sections, last = [], 0
    for position, place in enumerate(places, start=1):
        people = by_place.get(place, [])
        if not people:
            continue
        label = label_of(place)
        chapter = max(position, last + 1)
        for person in people:
            person["from"] = chapter
            person["from_label"] = label
            del person["place"], person["chapter"]
        sections.append({"chapter": chapter, "label": label, "people": people})
        last = chapter
    if len({section["label"] for section in sections}) != len(sections):
        return None  # the headings don't give each scene a name of its own
    if sum(len(section["people"]) for section in sections) < MIN_PEOPLE:
        return None
    return sections, ("play" if headless else "scene" if has_scenes else "act")


_LOWERCASE: set[str] = set()
_TITLE_CASE_LABELS = False


def _labels(text: str):
    """Every speaker label in a text, in order: capitals ("HAMLET.") and names on a line of their own
    ("Creon."). A name on its own line counts only if the play never uses it as an ordinary word:
    "Creon." does, "True." and "Farewell." do not."""
    own = [match for match in _OWN_LINE_LABEL.finditer(text)
           if _TITLE_CASE_LABELS and not any(word.lower() in _LOWERCASE for word in match.group("label").split())]
    found = list(_LABEL.finditer(text)) + own
    return sorted(found, key=lambda match: match.start())


def _label_of(match) -> str:
    return match.group("label").upper()


def _parts(label: str) -> list[str]:
    """"CORNELIUS, VOLTEMAND" -> ["CORNELIUS", "VOLTEMAND"]."""
    return [part.strip() for part in re.split(r",[ ]|[ ]AND[ ]|[ ]&[ ]", label.upper()) if part.strip()]


def _ACT_BETWEEN(marks, index) -> bool:  # noqa: N802 - reads as a question
    """Whether an act heading came since the last scene heading."""
    for _at, kind, _value in reversed(marks[:index]):
        if kind == "scene":
            return False
        if kind == "act":
            return True
    return False


def _next(act: str) -> str:
    order = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]
    return order[order.index(act) + 1] if act in order[:-1] else act


def _dialogue_begins(text: str) -> int:
    """Where the dialogue itself begins in its first part: past the persons list and the scene note."""
    match = _PERSONS_OF_DIALOGUE.search(text)
    rest = text[match.end():]
    scene = re.search(r"(?i)\bSCENE\s*:|\bThe scene\b", rest[:1500])
    after = scene.end() if scene else len(_persons_block(rest))
    paragraph = re.search(r"\n\s*\n", rest[after:])
    return match.end() + after + paragraph.end() if paragraph else len(text)


def _persons_block(rest: str) -> str:
    return re.split(r"(?i)\bSCENE\s*:|\bThe scene\b|\n\s*\n\s*(?=[A-Z][^\n]{80,})", rest[:1500], maxsplit=1)[0]


def _persons_of_dialogue(text: str) -> list[tuple[str, str]]:
    """"PERSONS OF THE DIALOGUE: Apollodorus, who repeats…. Phaedrus, Pausanias, Agathon." ->
    ``[(name, description)]``."""
    match = _PERSONS_OF_DIALOGUE.search(text or "")
    if not match:
        return []
    block = _persons_block(text[match.end():])
    block = re.sub(r"\s+", " ", block).strip()
    block = re.sub(r"(?i)\band others\b.*$", "", block)
    out = []
    for part in re.split(r"(?<=[.,])\s+(?=[A-Z])", block):
        part = part.strip(" .,")
        found = re.match(r"^((?:[A-Z][a-z’'-]+)(?: (?:of )?[A-Z][a-z’'-]+)?)(?:,\s*|\s+)?(.*)$", part)
        if not found or found.group(1).lower() in {"a", "the", "and", "others", "scene"}:
            continue
        name, rest = found.group(1), found.group(2)
        if rest and not rest.startswith(("who", "the ", "a ", "an ", "his ", "brother", "son", "father", "friend")):
            rest = ""
        out.append((name, rest))
    return out


def dialogue_cast(chapters: list[dict]) -> tuple[list[dict], str] | None:
    """For a narrated dialogue with a "Persons of the Dialogue" list: each person under the first part
    of the dialogue that names them. None when there is no such list or too few persons."""
    start = next((index for index, chapter in enumerate(chapters)
                  if _PERSONS_OF_DIALOGUE.search(chapter.get("text", ""))), None)
    if start is None:
        return None
    opening = chapters[start]["text"]
    persons = _persons_of_dialogue(opening)
    if len(persons) < MIN_PEOPLE:
        return None
    parts = chapters[start:]
    labels = {}
    for index, chapter in enumerate(parts, start=1):
        title = re.sub(r"\s+", " ", chapter.get("title") or "")
        book = re.match(r"(?i)book\s+([ivxl]+|\d+)\b", title)
        labels[chapter["ordinal"]] = f"Book {_roman(book.group(1))}" if book else (
            "the dialogue" if len(parts) == 1 else f"Part {index}")
    if len(set(labels.values())) != len(labels):
        labels = {chapter["ordinal"]: f"Part {index}" for index, chapter in enumerate(parts, start=1)}
    sections: dict[int, list[dict]] = {}
    for name, description in persons:
        for chapter in parts:
            text = chapter["text"]
            if chapter is parts[0]:
                text = text[_dialogue_begins(text):]  # past the list itself
            lines = [line for line in sentences(text) if re.search(rf"\b{re.escape(name)}\b", line)]
            if lines:
                line = next((line for line in lines[:3] if 40 <= len(line) <= 300), lines[0])
                sections.setdefault(chapter["ordinal"], []).append({
                    "name": name, "also": [], "role": _description(description), "line": _trim(line, name),
                    "from": chapter["ordinal"], "from_label": labels[chapter["ordinal"]],
                })
                break
    if sum(len(people) for people in sections.values()) < MIN_PEOPLE:
        return None
    return [{"chapter": ordinal, "label": labels[ordinal], "people": people}
            for ordinal, people in sorted(sections.items())], ("book" if any(
                label.startswith("Book") for label in labels.values()) else "part")
