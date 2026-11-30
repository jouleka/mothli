"""Who's who, chapter by chapter, for the public pages of free-library books (``/library/<slug>``).

Built from a public-domain book's own text, at build time, with no model: the chapters are cut by
Mothli's own splitter (``chapter_texts``), the people are the names the text itself uses for people,
and what is said about each one is a line from the book. Chapters are named as the book names them
("Chapter XII", "Letter 4"), or counted from its first real chapter when its headings carry no
number; not by the app's own count, which also counts a cover and title page as chapters.

The spoiler rule, which the tests hold this to: **a chapter's section says nothing from after that
chapter.** A person is listed under the first chapter by whose end the text so far shows that the
name is a person's (``ACCEPT``), and everything in their entry comes from that chapter or earlier:
the line quoted, the other names they go by. Which names count, and how they are told apart from
places and ordinary capitalised words, is decided from the text up to that chapter only, so even
being listed hints at nothing later (a name mentioned once that matters later is not singled out).

What it cannot do, and so never claims: say who a person is in its own words, or follow someone who
is only ever called "the stranger". The page says the lines are the book's own.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

# Titles a name can carry. A title alone is never a person.
HONORIFICS = {
    "mr": "Mr.", "mrs": "Mrs.", "ms": "Ms.", "miss": "Miss", "dr": "Dr.", "doctor": "Doctor",
    "lady": "Lady", "lord": "Lord", "sir": "Sir", "madame": "Madame", "mme": "Mme.", "madam": "Madam",
    "monsieur": "Monsieur", "m": "M.", "mademoiselle": "Mademoiselle", "mlle": "Mlle.",
    "captain": "Captain", "capt": "Capt.", "colonel": "Colonel", "col": "Col.", "major": "Major",
    "general": "General", "lieutenant": "Lieutenant", "sergeant": "Sergeant", "inspector": "Inspector",
    "professor": "Professor", "prof": "Prof.", "father": "Father", "aunt": "Aunt", "uncle": "Uncle",
    "count": "Count", "countess": "Countess", "prince": "Prince", "princess": "Princess", "king": "King",
    "queen": "Queen", "duke": "Duke", "duchess": "Duchess", "baron": "Baron", "baroness": "Baroness",
    "reverend": "Reverend", "rev": "Rev.", "mister": "Mister", "master": "Master", "mistress": "Mistress",
    "dame": "Dame", "brother": "Brother", "sister": "Sister", "signor": "Signor", "herr": "Herr",
    "frau": "Frau", "squire": "Squire", "judge": "Judge", "cousin": "Cousin", "granny": "Granny",
}
# Whether a title is a man's or a woman's, so "Mr. Bennet" and "Mrs. Bennet" are never one person.
_MEN = frozenset("mr mister sir lord monsieur m count prince king duke baron master father uncle brother "
                 "signor herr squire".split())
_WOMEN = frozenset("mrs miss ms lady madame mme madam mademoiselle mlle countess princess queen duchess "
                   "baroness mistress aunt sister dame frau granny".split())
_ABBREVIATIONS = ("Mr", "Mrs", "Ms", "Dr", "St", "Mme", "Mlle", "Rev", "Capt", "Col", "Gen", "Prof", "Lt",
                  "Sgt", "M", "Messrs", "Jr", "Sr", "No", "Mt")

# Capitalised words that are not names, or not on their own.
_NOT_NAMES = frozenset("""
i i'm i'll i've i'd a an the and but or nor for so yet if when then there here this that these those
it its he she we you they him her us them his hers my mine our ours your yours their theirs me
what why how who whom whose where which while whilst though although because as at by in on of to
from with without upon into after before since until till unless whether oh ah o alas yes no not
nay aye well now still even just only perhaps indeed surely besides thus hence however therefore
chapter volume book part section letter stave canto act scene prologue epilogue preface contents
note notes footnote appendix introduction illustration illustrations index finis end
diary journal memorandum memoranda postscript
god lord heaven heavens christ jesus providence devil satan bible christian christians
sir madam ma'am mister master miss mrs mr dr ms mme mlle monsieur madame mademoiselle
monday tuesday wednesday thursday friday saturday sunday
january february march april may june july august september october november december
christmas easter michaelmas
english england french france german germany italian italy spanish spain american america
british britain scotch scottish scotland irish ireland london paris rome europe europa
latin greek dutch russian russia indian india chinese china african africa
north south east west northern southern eastern western
mrs. mr. dr. st
one two three four five six seven eight nine ten first second third last
every each all some any many much more most such other another same
let do does did don't can't won't shall will would could should must might may
good dear poor old young little great right honourable honorable
ladyship lordship majesty highness excellency grace honour honor reverence worship
project gutenberg ebook ebooks
""".split())

_SPEECH = (r"said|says|cried|replied|asked|answered|exclaimed|continued|whispered|returned|added|"
           r"observed|repeated|began|shouted|muttered|murmured|called|remarked|resumed|interrupted|"
           r"rejoined|retorted|demanded|inquired|enquired|sighed|laughed|thought|wrote|declared|"
           r"responded|groaned|sobbed|screamed|answer'd|reply'd")
_KIN = (r"father|mother|wife|husband|son|daughter|sister|brother|aunt|uncle|niece|nephew|cousin|"
        r"friend|servant|maid|master|mistress|lover|sweetheart|guardian|grandmother|grandfather|"
        r"widow|child|children|family|daughters|sons|sisters|brothers|nurse|governess|companion|"
        r"housekeeper|butler|valet|landlord|landlady|employer|partner|neighbour|neighbor")

# A name followed by one of these is a place: "King Edward Street", "Baker Street", "Thornfield Hall".
_PLACE_WORDS = ("Street|Road|Lane|Square|Hall|Park|House|Court|Place|Abbey|Castle|Church|Chapel|Bridge|"
                "Inn|Hotel|College|River|Lake|Island|Isle|Mountain|Mountains|Hill|Hills|Wood|Woods|Forest|"
                "Valley|Row|Gardens|Terrace|Avenue|Crescent|Cross|Manor|Grange|Farm|Cottage|Lodge|Station|"
                "Bay|Harbour|Harbor|Street’s|Office|Club|Theatre|Theater|Museum|Gate|Tower|Palace|Hospital|"
                "School|Academy|Company|Society|Bank|Valley|Strait|Sea|Ocean|Channel|Point|Head|Cape")

_UPPER = "A-ZÀ-ÖØ-ÞĀ-ſ"
_WORD = rf"[{_UPPER}][\w’'-]*"
# Small words inside a name: "Lady Catherine de Bourgh", "Van Helsing", "Ludwig van Beethoven".
_PARTICLE = r"(?:de|du|da|di|del|della|van|von|der|den|ten|ter|le|la)"
_HONORIFIC = "|".join(sorted((re.escape(word.capitalize()) for word in HONORIFICS), key=len, reverse=True))
# A name: an optional title, then one to three capitalised words.
_NAME = re.compile(rf"(?:\b(?P<title>{_HONORIFIC})(?P<dot>\u2024|\.)?\s+)?(?P<name>{_WORD}(?:[ ](?:{_PARTICLE}[ ])?(?!(?:{_HONORIFIC})\b){_WORD}){{0,2}})"
                   rf"(?P<after>\s+(?:{_PLACE_WORDS})\b)?")
_SENTENCE_END = re.compile(r"(?<=[.!?…])[’”\"')\]]*\s+(?=[“\"‘'(\[]?[" + _UPPER + "])")
_OPENING = re.compile(r"[“\"‘'(\[—–-]\s*$")

# How a name becomes a person, from the text so far: a name with a title once; any other name seen
# at least twice away from the start of a sentence or a line of speech, with a sign that it is a
# person's (``_signals``), or with two such signs.
ACCEPT_MENTIONS = 2
ACCEPT_WITH_TITLE = 1
LINE_CHARS = 240
# A person's line is one of the first few sentences that name them: an introduction, not the
# chapter's last page (where a story's answer would be).
FIRST_LINES = 3
MAX_PEOPLE_PER_CHAPTER = 16
MAX_OTHER_NAMES = 4
OPENING_WORDS = 150


@dataclass
class _Name:
    key: str
    shown: str                # as the text spells it, title included: "Mr. Darcy", "Mr Darcy"
    title: str                # the title's key ("mr"), or "" for none
    words: tuple              # the name without its title
    mentions: int = 0
    signals: int = 0
    first: int = 0            # the chapter it is first seen in (any position)
    accepted: int = 0         # the chapter by whose end it counts as a person, 0 if never
    lines: list = field(default_factory=list)   # (chapter, order, sentence) naming it, in text order

    @property
    def sex(self) -> str:
        return "m" if self.title in _MEN else "f" if self.title in _WOMEN else ""


def _protect(text: str) -> str:
    """Keep "Mr. Darcy" in one sentence: the dot of a known abbreviation is set aside."""
    return re.sub(rf"\b({'|'.join(_ABBREVIATIONS)})\.(?=\s)", "\\1\u2024", text)


def sentences(text: str) -> list[str]:
    """A chapter's text cut into sentences (roughly: enough to quote one)."""
    out = []
    for paragraph in re.split(r"\n\s*\n", _protect(text or "")):
        paragraph = re.sub(r"\s+", " ", paragraph).strip()
        if paragraph:
            out.extend(part.strip() for part in _SENTENCE_END.split(paragraph) if part.strip())
    return out


def _restore(text: str) -> str:
    return text.replace("\u2024", ".")


def _plain(word: str) -> str:
    return word.lower().replace("’", "'")


def _clean_name(raw: str) -> tuple[str, ...]:
    """The name in a run of capitalised words, as the text spells it: no possessive, no leading
    "But" or trailing ordinary word, nothing in capitals (a heading)."""
    words = []
    for word in raw.split():
        bare = re.sub(r"[’']s$", "", word)
        words.append(bare.rstrip("’'-"))
        if bare != word:
            break  # "Seward’s Diary": the name ends at the possessive
    while words and _plain(words[0]) in _NOT_NAMES:
        words.pop(0)
    while words and _plain(words[-1]) in _NOT_NAMES:
        words.pop()
    if any(_plain(word) in _NOT_NAMES for word in words):
        words = words[:1]  # "Elizabeth And Jane" (a heading): only the first name-like word
    if not words or any(len(word) < 2 or word.isupper() for word in words):
        return ()
    if re.fullmatch(r"[IVXLCDM]+", words[0]):
        return ()
    return tuple(words)


def _found_in(sentence: str):
    """Each name in a sentence: (key, shown, title, words, at_start)."""
    for match in _NAME.finditer(sentence):
        if match.group("after") or re.fullmatch(_PLACE_WORDS, match.group("name").split()[-1]):
            continue  # "Baker Street", "King Edward Street": a place
        title = match.group("title")
        words = _clean_name(match.group("name"))
        if not words:
            continue
        before = sentence[:match.start()]
        at_start = not before.strip() or bool(_OPENING.search(before)) or before.rstrip().endswith((":", ";"))
        if title:
            # A title at the start of a sentence still marks a name.
            written = title + ("." if match.group("dot") else "")
            shown = f"{written} {' '.join(words)}"
            yield shown.lower().replace(".", ""), shown, title.lower(), words, False
        else:
            if len(words) == 1 and words[0].lower() in HONORIFICS:
                continue
            shown = " ".join(words)
            yield shown.lower(), shown, "", words, at_start


def _signals(sentence: str, words: tuple) -> int:
    """Signs in one sentence that a name is a person's: speech given to it ("…,” said Clerval),
    family or household ties (her sister Jane, Darcy's friend), "who" after it, "poor Justine"."""
    name = re.escape(" ".join(words))
    patterns = (
        # dialogue attribution: the verb right after the speech, the name right after the verb
        rf"[”\"’'],?\s+(?:{_SPEECH})\s+(?:(?:the|old|young|little|poor)\s+|(?:{_HONORIFIC})[.\u2024]?\s+)?{name}\b",
        rf"\b{name}\s+(?:{_SPEECH})\b",
        rf"\b{name}(?:’s|'s)\s+(?:\w+\s+)?(?:{_KIN})\b",
        rf"\b(?:his|her|my|their|your|our)\s+(?:\w+\s+)?(?:{_KIN}),?\s+{name}\b",
        rf"\b{name},?\s+(?:who|whom)\b",  # not "whose": "the Pacific, whose waves"
        rf"\b(?:poor|dear|little|my dear|dearest)\s+{name}\b",
        rf"\b{name}\s+(?:and I|and myself|herself|himself)\b",
    )
    return sum(1 for pattern in patterns if re.search(pattern, sentence))


_DESCRIBING = [
    (re.compile(r"^,\s+(?:a|an|the|his|her|their|who|whose|whom|my|our)\b"), 3),
    (re.compile(r"^\s+(?:was|is|had been|seemed|looked|became)\s+(?:a|an|the|very|not|so|quite|rather|tall|short|young|old)\b"), 3),
]


def _score(sentence: str, shown: str) -> int:
    score = 0
    at = sentence.find(shown)
    if at >= 0:
        after = sentence[at + len(shown):]
        score += sum(points for pattern, points in _DESCRIBING if pattern.search(after))
    if re.search(rf"\b(?:{_KIN})\b", sentence):
        score += 2
    if 50 <= len(sentence) <= LINE_CHARS + 20:
        score += 1
    if len(sentence) > 420:
        score -= 2
    if re.search(r"[“”\"]", sentence):
        score -= 1
    return score


def _trim(sentence: str, shown: str) -> str:
    """At most ``LINE_CHARS`` characters of a sentence, around the name, cut at word edges."""
    text = _restore(sentence).strip()
    if len(text) <= LINE_CHARS:
        return text
    at = max(text.find(_restore(shown)), 0)
    start = max(0, min(at - LINE_CHARS // 3, len(text) - LINE_CHARS))
    piece = text[start:start + LINE_CHARS]
    if start > 0:
        piece = "…" + piece[piece.find(" ") + 1:]
    if start + LINE_CHARS < len(text):
        piece = piece[:piece.rfind(" ")].rstrip(",;:—–-") + "…"
    return piece


class _Families:
    def __init__(self):
        self.parent = {}

    def find(self, key):
        self.parent.setdefault(key, key)
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def join(self, a, b):
        self.parent[self.find(b)] = self.find(a)


def _compatible(a: _Name, b: _Name) -> bool:
    return not a.sex or not b.sex or a.sex == b.sex


def _families(names: dict[str, _Name]) -> tuple[_Families, set[str]]:
    """Which accepted names are one person, and which bare names are too ambiguous to list.

    "Sherlock Holmes" and "Mr. Sherlock Holmes" (the same words); "Mr. Holmes" and "Mr. Sherlock
    Holmes" (the only Holmes of that sex with a first name); "Holmes" with them when every Holmes is
    one person; "Elizabeth" or "Miss Elizabeth" with "Elizabeth Bennet" when she is the only
    Elizabeth. "Bennet" alone, when there are several Bennets, is left out."""
    families = _Families()
    accepted = [name for name in names.values() if name.accepted]
    for name in accepted:
        families.find(name.key)
    by_words = defaultdict(list)
    for name in accepted:
        by_words[name.words].append(name)
    for group in by_words.values():
        if len(group[0].words) > 1:
            for other in group[1:]:
                if _compatible(group[0], other):
                    families.join(group[0].key, other.key)
    full = [name for name in accepted if len(name.words) > 1]
    for name in accepted:
        if len(name.words) != 1 or not name.title:
            continue
        word = name.words[0]
        # "Mr. Holmes": a man's (or anyone's) full name ending in Holmes; "Miss Irene": one starting with Irene.
        ending = {other.words for other in full if other.words[-1] == word and _compatible(name, other)}
        starting = {other.words for other in full if other.words[0] == word and _compatible(name, other)}
        match = ending if len(ending) == 1 and not starting else starting if len(starting) == 1 and not ending else set()
        for other in full:
            if other.words in match and _compatible(name, other):
                families.join(other.key, name.key)
    ambiguous = set()
    for name in accepted:
        if len(name.words) != 1 or name.title:
            continue
        word = name.words[0]
        # A surname alone joins whoever has it ("Darcy" with "Mr. Darcy"); a first name alone joins
        # only a plain full name ("Elizabeth" with "Elizabeth Bennet"), never a titled one, since
        # "Catherine" may be Kitty while "Lady Catherine" is someone else.
        first_name = any(other.words[0] == word for other in full)
        related = {families.find(other.key) for other in accepted if other is not name and (
            (other.words[-1] == word and (len(other.words) > 1 or not first_name))
            or (other.words[0] == word and len(other.words) > 1 and not other.title))}
        if len(related) == 1:
            families.join(related.pop(), name.key)
        elif len(related) > 1:
            ambiguous.add(name.key)
    # "the Miss Bennets": a family, not a person.
    surnames = {name.words[-1] for name in accepted}
    for name in accepted:
        last = name.words[-1]
        if last.endswith("s") and (last[:-1] in surnames or (last.endswith("es") and last[:-2] in surnames)):
            ambiguous.add(name.key)
    return families, ambiguous


def _label(chapters: list[dict]) -> dict[int, str]:
    if chapters and all(chapter.get("label") for chapter in chapters):
        return {chapter["ordinal"]: chapter["label"] for chapter in chapters}  # the book's own (book_sections)
    return _label_by_files(chapters)


def _label_by_files(chapters: list[dict]) -> dict[int, str]:
    """What each chapter is called on the page: the book's own numbering when its heading starts
    with one ("Chapter XII", "Letter 4", "IV. The Five Orange Pips"), with its part when numbers
    repeat; else "Chapter n" counted from the first chapter of prose. Never the heading's words, which can give away what
    happens in it."""
    own = {}
    part = ""
    for chapter in chapters:
        if chapter.get("part_label"):
            part = re.sub(r"\s+", " ", chapter["part_label"]).strip().rstrip(".").title()
        title = re.sub(r"\s+", " ", chapter.get("title") or "").strip()
        match = (re.match(r"(?i)(chapter|letter|stave|canto)\s+([ivxlcdm]+|\d{1,3})\b", title)
                 or re.match(r"()([IVXLCDM]+|\d{1,3})(?:\.|$|\s)", title))
        if match:
            kind = (match.group(1) or "Chapter").capitalize()
            number = match.group(2) if match.group(2).isdigit() else match.group(2).upper()
            own[chapter["ordinal"]] = (f"{kind} {number}", part)
    labels = {}
    plain = [text for text, _part in own.values()]
    repeats = len(plain) != len(set(plain))
    # Counted from the first chapter with real prose, so a title page or contents is not "Chapter 1".
    start = next((chapter["ordinal"] for chapter in chapters if len((chapter.get("text") or "").split()) >= OPENING_WORDS),
                 chapters[0]["ordinal"] if chapters else 1)
    numbered = len(own) >= len(chapters) * 0.6
    for chapter in chapters:
        ordinal = chapter["ordinal"]
        if numbered and ordinal in own:
            text, part = own[ordinal]
            labels[ordinal] = f"{part}, {text}" if repeats and part and len(part) <= 30 else text
        elif ordinal < start:
            labels[ordinal] = "the opening pages"
        else:
            labels[ordinal] = f"Chapter {ordinal - start + 1}"
    if len(set(labels.values())) != len(labels):
        labels = {chapter["ordinal"]: (f"Chapter {chapter['ordinal'] - start + 1}" if chapter["ordinal"] >= start
                                       else "the opening pages") for chapter in chapters}
    return labels


def _main_name(known: list[_Name]) -> _Name:
    """The name a person goes by: their fullest plain name ("Sherlock Holmes", "Irene Adler"), else
    a titled one ("Mr. Darcy", "Dr. Watson"), else the one most used."""
    return sorted(known, key=lambda name: (
        not (len(name.words) > 1 and not name.title),
        not name.title,
        -name.mentions,
        -len(name.words),
        name.first,
    ))[0]


def cast_by_chapter(chapters: list[dict]) -> list[dict]:
    """``[{chapter, label, people: [{name, also, line, from, from_label}]}]``: for each chapter in
    which someone is first listed, those people, each with the names they go by so far and one of
    the first lines that name them, from that chapter or before it.

    ``chapters`` is ``chapter_texts`` output: ``[{ordinal, title, part_label, text}]`` in order."""
    names: dict[str, _Name] = {}
    order = 0
    for chapter in chapters:
        ordinal = chapter["ordinal"]
        for sentence in sentences(chapter.get("text", "")):
            order += 1
            seen_here = set()
            for key, shown, title, words, at_start in _found_in(sentence):
                name = names.get(key)
                if name is None:
                    name = names[key] = _Name(key=key, shown=_restore(shown), title=title, words=words, first=ordinal)
                if not at_start:
                    name.mentions += 1
                name.signals += _signals(sentence, words)
                if key not in seen_here and len(name.lines) < 12 and name.shown in _restore(sentence):
                    name.lines.append((ordinal, order, _restore(sentence)))
                seen_here.add(key)
        # Decided at this chapter's end, from the text so far only.
        for name in names.values():
            if not name.accepted and (
                    (name.title and name.mentions >= ACCEPT_WITH_TITLE)
                    or (name.signals >= 1 and name.mentions >= ACCEPT_MENTIONS)
                    or (name.signals >= 2 and name.mentions >= 2)):
                name.accepted = ordinal

    families, ambiguous = _families(names)
    groups = defaultdict(list)
    for key, name in names.items():
        if name.accepted and key not in ambiguous:
            groups[families.find(key)].append(name)
    labels = _label(chapters)
    by_chapter = defaultdict(list)
    for members in groups.values():
        listed = min(member.accepted for member in members)
        known = [member for member in members if member.first <= listed]
        main = _main_name(known)
        forms = {member.shown for member in known}
        lines = sorted({line for member in known for line in member.lines if line[0] <= listed})[:FIRST_LINES]
        if not lines:
            continue
        best = max(lines, key=lambda line: (max(_score(line[2], form) for form in forms if form in line[2])
                                            if any(form in line[2] for form in forms) else -9, -line[1]))
        form = next((form for form in sorted(forms, key=lambda form: (-len(form), form)) if form in best[2]), main.shown)
        also = sorted(forms - {main.shown}, key=lambda shown: (shown != form, -len(shown), shown))[:MAX_OTHER_NAMES]
        by_chapter[listed].append({
            "name": main.shown,
            "also": also,
            "line": _trim(best[2], form),
            "from": best[0],
            "from_label": labels.get(best[0], f"Chapter {best[0]}"),
            "_weight": sum(member.mentions for member in members if member.first <= listed),
        })
    out = []
    for ordinal in sorted(by_chapter):
        people = sorted(by_chapter[ordinal], key=lambda person: -person["_weight"])[:MAX_PEOPLE_PER_CHAPTER]
        for person in people:
            del person["_weight"]
        out.append({"chapter": ordinal, "label": labels.get(ordinal, f"Chapter {ordinal}"), "people": people})
    return out
