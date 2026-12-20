"""Books that belong together, and what the reader met in the earlier ones (ADR 0065).

A series is the reader's own list: a name and their books in reading order. Nothing joins it by
itself. Inside volume N, Mothli may look back at the volumes before N in that list, each only as
far as the reader has read *that* volume, and never at a volume after N: not its name, not a
count, not that there is more. Every read below goes through the same read map, clamp and story
memory views as the volume's own screens, so a chapter marked unread is gone from here too.

People are matched between volumes by the names story memory already shows the reader in both, and
by ties both books already show. No private notes or identities the reader has not been told. Each book keeps its
own people; a match is worked out when it is asked for, so nothing is merged and nothing needs undoing.
"""
import re
import zipfile
from types import SimpleNamespace
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from app.atlas import Window, world
from app.book_cast import HONORIFICS, _MEN, _WOMEN
from app.ingest.segmentation.epub_segmenter import MAX_METADATA_BYTES, _ln, _opf_path, _parse, _read
from app.last_scene import WHOLE_MAP, finder
from app.match_keys import title_key
from app.memory_views import _event_ids, _note, clamp, entity_roster
from app.read_map import read_snapshot
from app.reader_place import content_numbers, place_line
from app.story_index import encounter_cast, encounters
from app.unicode_text import fold_accents, is_proper_word, words

MAX_BOOKS = 60
LOOK_BACK = 8              # the nearest earlier volumes whose people are looked up at once
THIN = 6                   # mentions below which somebody is hardly on the pages read here
TIE = 40                   # a tie said in more than this is a sentence, not a reminder
PEOPLE = 6                 # who a refresher names, of one volume
_ARTICLES = frozenset({"the", "a", "an"})
_WHOSE = frozenset({"my", "your", "his", "her", "its", "our", "their"})
_SENTENCE = re.compile(r".+?(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)[.!?…]+[\"'”’)]*(?=\s+[^a-z\s]|$)", re.S)

BookId = Annotated[str, Field(min_length=1, max_length=64)]


class SeriesBook(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book_id: BookId
    # Which book of the series it is; None for a side story, which only has a place in the order.
    number: Annotated[StrictInt, Field(ge=0, le=999)] | None = None


class SeriesEdit(BaseModel):
    """The whole series as the reader wants it, in reading order."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=120)
    books: list[SeriesBook] = Field(min_length=1, max_length=MAX_BOOKS)
    revision: StrictInt = Field(default=0, ge=0, le=2**31 - 1)

    @field_validator("name")
    @classmethod
    def clean(cls, value):
        value = " ".join(value.split())
        if not value or "\x00" in value:
            raise ValueError("a series needs a name")
        return value

    @model_validator(mode="after")
    def in_order(self):
        numbers = [book.number for book in self.books if book.number is not None]
        if any(a >= b for a, b in zip(numbers, numbers[1:])):
            raise ValueError("book numbers must go up in reading order")
        if len({book.book_id for book in self.books}) != len(self.books):
            raise ValueError("a book is in a series once")
        return self


class NotTogether(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book_ids: list[BookId] = Field(min_length=1, max_length=MAX_BOOKS)


class SamePerson(BaseModel):
    """The reader's word on one match; ``same`` None takes it back."""
    model_config = ConfigDict(extra="forbid")
    book_id: BookId
    entity_id: StrictInt | Annotated[str, Field(min_length=1, max_length=64)]
    same: StrictBool | None


class HistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    together: StrictInt | Annotated[str, Field(min_length=1, max_length=64)] | None = None


# ---- what a file says of its own series -----------------------------------------------------------

def series_hint(blob):
    """``{"name", "number"}`` from an EPUB's own metadata, or None. EPUB 3's
    ``belongs-to-collection`` first (a typed series, else one with a position), then calibre's.
    It is only ever shown as a question: files are often wrong about this."""
    try:
        with zipfile.ZipFile(blob) as zf:
            root = _parse(_read(zf, _opf_path(zf), MAX_METADATA_BYTES))
    except Exception:              # noqa: BLE001 - the file was already judged readable or not
        return None
    if root is None:
        return None
    collections, refined, calibre = [], {}, {}
    for el in root.iter():
        if _ln(el.tag) != "meta":
            continue
        prop, text = el.get("property") or "", " ".join((el.text or "").split())
        if prop == "belongs-to-collection" and text and not el.get("refines"):
            collections.append((el.get("id"), text))
        elif el.get("refines"):
            refined.setdefault(el.get("refines").lstrip("#"), {})[prop] = text
        elif (el.get("name") or "").startswith("calibre:series"):
            calibre[el.get("name")] = " ".join((el.get("content") or "").split())
    ranked = []
    for key, name in collections:
        about = refined.get(key, {})
        kind = about.get("collection-type", "")
        if kind != "set" and (kind == "series" or "group-position" in about):
            ranked.append((kind != "series", name, about.get("group-position")))
    ranked.sort(key=lambda item: item[0])
    name, at = ranked[0][1:] if ranked else (calibre.get("calibre:series"), calibre.get("calibre:series_index"))
    if not name or len(name) > 120:
        return None
    # A missing number stays missing: never "Book 1". "2.5" is a side story between two books.
    whole = re.fullmatch(r"(\d{1,3})(?:\.0+)?", at or "")
    return {"name": name, "number": int(whole[1]) if whole else None}


def suggestions(books, hints, series):
    """Books whose own files say they belong together: ``[{name, series_id, books}]``. Two of them at
    least, or one that names a series the reader already has. Same author; a second copy or a
    translation of a volume (the same number) is left out."""
    taken = {book["book_id"] for one in series for book in one["books"]}
    known = {_same(one["name"]): one for one in series}
    author = {book["book_id"]: _same(book.get("author") or "") for book in books}
    groups = {}
    for book in books:
        hint = hints.get(book["book_id"])
        if hint and book["book_id"] not in taken:
            groups.setdefault((_same(hint["name"]), author[book["book_id"]]), []).append(
                (hint["number"], hint["name"], book["book_id"]))
    found = []
    for (name, by), members in groups.items():
        home = known.get(name)
        if home and by not in {author.get(book["book_id"]) for book in home["books"]}:
            home = None
        used = {book["number"] for book in home["books"]} if home else set()
        picked, room = [], MAX_BOOKS - len(home["books"] if home else ())
        for number, _label, book_id in sorted(members, key=lambda item: (item[0] is None, item[0] or 0)):
            if len(picked) < room and (number is None or number not in used):
                picked.append({"book_id": book_id, "number": number})
                used.add(number)
        if picked and (home or len(picked) > 1):
            found.append({"name": home["name"] if home else members[0][1],
                          "series_id": home["series_id"] if home else None, "books": picked})
    return found


def _same(text):
    return " ".join(fold_accents(word.text).casefold() for word in words(text))


def shelf_payload(catalog, outlines):
    """``GET /api/series``: the reader's series with how far they are in each volume, and what their
    files suggest. ``outlines``: ``{book: (manifest, chapters finished, chapter the reader is in)}``."""
    series = catalog.list_series()
    for one in series:
        for book in one["books"]:
            if book["book_id"] in outlines:
                book["place"] = shelf_place(*outlines[book["book_id"]])
    return {"series": series,
            "suggestions": suggestions(catalog.list_books(), catalog.series_hints(), series)}


def shelf_place(manifest, bookmark, atom):
    """How far the reader is in one volume, for the shelf: no title of a chapter, only numbers."""
    numbers = content_numbers(manifest)
    total, last = len(numbers), max(numbers, default=0)
    done = sum(ordinal <= bookmark for ordinal in numbers)
    if total and bookmark >= last:
        return {"state": "finished", "chapter": total, "chapters": total}
    here = numbers.get(atom) or (done and done + 1)     # no page opened yet: the first one not finished
    return {"state": "reading" if here else "new", "chapter": here, "chapters": total}


# ---- the volumes before this one -----------------------------------------------------------------

def before(catalog, book_id):
    """``(series, this volume, the volumes before it in reading order)``; None when the book is in no
    series. The one place that decides what may be looked back at."""
    for one in catalog.list_series():
        for place, member in enumerate(one["books"]):
            if member["book_id"] == str(book_id):
                return one, member, one["books"][:place]
    return None


def earlier_ids(catalog, book_id):
    found = before(catalog, book_id)
    return {member["book_id"] for member in found[2]} if found else set()


def later_ids(catalog, book_id):
    """The volumes that come after this one: nothing tied to them is said here."""
    found = before(catalog, book_id)
    return {book["book_id"] for book in found[0]["books"]} - {found[1]["book_id"]} - {
        member["book_id"] for member in found[2]} if found else set()


def earlier_records(catalog, book_id):
    """``({book: [incarnation, read map]}, {book: where the reader is})`` of the earlier volumes: what
    a stored turn that leaned on one is checked against. No source is opened."""
    read, points = {}, {}
    found = before(catalog, book_id)
    for member in found[2] if found else ():
        other = member["book_id"]
        book, state = catalog.get_book(other), catalog.get_state(other)
        if not book or not state:
            continue
        place = catalog.get_read_position(other, incarnation=book["incarnation"])
        if place:
            read[other] = [book["incarnation"], catalog.get_read_map(other, incarnation=book["incarnation"])]
            points[other] = {"atom": place[0], "offset": place[1], "position_epoch": state["position_epoch"]}
    return read, points


def earlier_reading(catalog, settings, worker, book_id, question, query, here):
    """What a chat inside this volume may draw on from the ones before it: ``(series, this volume, items
    as ``home_conversation.shelf_books`` makes them)``, or None. The volumes the message is about: one it
    names by title or number, or where somebody it names has been met and ``here``, the text read of
    this one, has little on them; all of them when it asks about "the last book" or "before". Nothing
    for a message about this volume alone, whose reply is then exactly a single book's."""
    from app.ask import FOLLOW_UP, book_names_in
    from app.home_conversation import asked_about

    found = before(catalog, book_id)
    if not found or not found[2]:
        return None
    one, member, earlier = found
    items = []
    for other in earlier[-LOOK_BACK:]:
        try:
            point, chapters, state, manifest, book, held = read_snapshot(
                other["book_id"], catalog, settings, worker)
        except (LookupError, OSError, ValueError, RuntimeError):
            continue
        items.append({"book": book, "chapters": chapters, "state": state, "manifest": manifest, "point": point,
                      "numbers": content_numbers(manifest), "held": held, "number": other["number"],
                      "from": f"From “{book['title']}”, " + _called(other["number"])})
    read = [item for item in items if item["chapters"]]
    if not read:
        return None
    about, titled = asked_about(question, read)
    numbered = volume_numbers(question)
    named = titled + [item for item in read if item["number"] in numbered and item not in titled]
    if not named and not numbered and FOLLOW_UP.fullmatch(question):
        previous = query.partition("\n")[2]
        _, titles = asked_about(previous, read)
        numbers = volume_numbers(previous)
        named = [item for item in read if item["number"] in numbers] or titles
    if named:
        chosen = named
    elif _LOOKS_BACK.search(question):
        chosen = about or read
    else:
        # Somebody named, here or in what was just said ("why did she do that?"), who is new on these
        # pages or hardly on them. Of a heroine on every page this volume has plenty.
        def met(item):
            names = book_names_in(query, "\n".join(chapter["text"] for chapter in item["chapters"]))
            return any(len(re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", here, re.I)) < THIN for name in names
                       if name not in _OF_A_BOOK)
        chosen = [item for item in read if met(item)] or ([] if here else read[-1:])
    return (one, member, chosen[-3:]) if chosen else None


def _called(number):
    return "an earlier book of this series" if number is None else f"book {number} of this series"


def series_line(one, member, book, items):
    """Where this volume stands, for the writer and the checker alike."""
    return (f"“{book['title']}” is " + (_called(member["number"]).replace("this series", f"the series “{one['name']}”")
                                        if member["number"] is not None else f"in the series “{one['name']}”")
            + ", and it is the book the reader is in now. Any passage that names no book is from it. "
              "Earlier in the series: " + " ".join(place_line({**item, "skimmed": set()}) for item in items))


_ORDINALS = {"first": 1, "one": 1, "second": 2, "two": 2, "third": 3, "three": 3, "fourth": 4, "four": 4,
             "fifth": 5, "five": 5}
_NUMBERED = re.compile(r"\b(?:book|volume|vol\.?) (\d{1,3}|one|two|three|four|five)\b|"
                       r"\b(first|second|third|fourth|fifth) (?:book|volume|one)\b", re.I)
# Only what can hardly be meant of the open book: "why did she do that again?" is about this one.
_LOOKS_BACK = re.compile(
    r"\b(?:last|previous|earlier|other|prior) (?:book|volume)s?\b|\b(?:in|from) the (?:last|previous|earlier) one\b|"
    r"\bbooks? (?:before|so far)\b|\b(?:series|previously|originally|used to|back then)\b|"
    r"\bremember (?:when|how)\b|\bfirst (?:met|meet|appear|appeared)\b|"
    r"\bhow did (?:they|\w+ and \w+) (?:\w+ )?(?:meet|know|become)\b", re.I)
_OF_A_BOOK = frozenset({"book", "volume", "chapter", "part", "page", "series", "story", "novel", *_ORDINALS})


_IN_A_VOLUME = re.compile(r"^(?:(?:yes|no|well|back|earlier),? )?(?:in|from) ([^,]{3,100}), (?=\S)", re.I)
_THE_ONE_BEFORE = re.compile(r"(?:the |that )?(?:last|previous|earlier|other) (?:book|volume|one)", re.I)


def volume_numbers(question):
    """The explicit book numbers in a reader question or an answer."""
    return {int(digit) if digit.isdigit() else _ORDINALS[digit.lower()]
            for match in _NUMBERED.finditer(question) for digit in match.groups()
            # "The second one" may be a sister or a letter; "in the second one" is a book.
            if digit and (not match[0].lower().endswith(" one") or match[1]
                          or re.search(r"\b(?:in|from) the $", question[:match.start()], re.I))}


def volume_opening(member, items):
    """For a sentence that opens by saying which volume it is about ("In the first book, Alice…"):
    ``(the rest of it, the ids of the volumes that can mean)``; ``(sentence, None)`` for any other. No
    printed line says which volume it is in: where it stands does, so that part is checked here."""
    numbers = {item["book"]["book_id"]: item["number"] for item in items}
    titles = {item["book"]["book_id"]: title_key(item["book"]["title"]) for item in items}
    numbers[member["book_id"]] = member["number"]

    def split(sentence):
        opening = _IN_A_VOLUME.match(sentence)
        if not opening:
            return sentence, None
        said = opening[1]
        if found := _NUMBERED.fullmatch(re.sub(r"^the ", "", said, flags=re.I)):
            digit = found[1] or found[2]
            number = int(digit) if digit.isdigit() else _ORDINALS[digit.lower()]
            meant = {book for book, its in numbers.items() if its == number}
        elif _THE_ONE_BEFORE.fullmatch(said):
            meant = {item["book"]["book_id"] for item in items}
        else:
            meant = {book for book, title in titles.items() if title == title_key(said)}
        return (sentence[opening.end():], meant) if meant else (sentence, None)
    return split


class VolumeNotes:
    """The same bounded facts and introductions for this book and earlier volumes."""

    def __init__(self, mem, manifest, place, durable):
        self.numbers = content_numbers(manifest)
        self.place = place
        self.eff = clamp(None, self.place, durable)
        view = mem.view(self.eff)
        self.gaps = set(view.unremembered()) if hasattr(view, "unremembered") else set()
        aliases, self.events, self.states = view.roster_index()
        self.roster = entity_roster(mem, self.eff, aliases=aliases, events=self.events)
        self.summaries = [dict(row) for row in view.chapter_summaries()]
        self.told = [(event["event_id"], event["revealed_at"], event["summary"]) for event in view.timeline()]
        self.world = world(mem, SimpleNamespace(through=self.place), durable, None)

    def entry(self, entity_id):
        return next((entry for entry in self.roster
                     if str(entity_id) in map(str, entry["members"])), None)

    def met(self, entry):
        """``{"chapter", "text"}``: the first thing they had a part in, which says who somebody is
        better than where they were last seen."""
        return next(({"chapter": self.numbers[atom], "text": text}
                     for atom, text in self.moments(entry)), None)

    def moments(self, entry, *, latest=False):
        """A listed participant need not be named in an event summary. Use a moment that actually
        names this person, so a passing group scene doesn't become somebody's introduction."""
        ids = _event_ids(self.events, entry["members"])
        names = [name for name in (entry["canonical_name"], *entry["aliases"])
                 if any(is_proper_word(word.text) for word in words(name))]
        if not names:
            return
        named = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)")
        for event, atom, text in (reversed(self.told) if latest else self.told):
            if event in ids and atom in self.numbers and text and named.search(text):
                yield atom, text


class _Volume(VolumeNotes):
    """One volume through the last consecutive, wholly read chapter. The ordinary
    completion counter (80% plus the ending) alone cannot authorize a recap."""

    def __init__(self, member, desk, *, text=False):
        catalog, settings, worker, store, present = desk
        self.member, self.id = member, member["book_id"]
        (self.point, self.chapters, state, self.manifest, self.book, self.held) = read_snapshot(
            self.id, catalog, settings, worker, include_text=text)
        with store.book(self.id) as memory:
            durable = memory.completion_frontier(self.manifest["atoms"])
            super().__init__(present(memory, self.manifest) if present else memory, self.manifest,
                             min(state["bookmark"], state["read_through"]), durable)

    def about(self):
        """The volume's own line: what was read of it, and whether Mothli's notes reach as far."""
        total = len(self.numbers)
        read = sum(chapter["whole"] for chapter in self.chapters if chapter["ordinal"] in self.numbers)
        done = sum(ordinal <= self.place for ordinal in self.numbers)
        return {"book_id": self.id, "title": self.book["title"], "number": self.member["number"],
                "chapters": total, "read": read, "through": done,
                "state": "finished" if total and done == total else "partly" if self.chapters or done else "unread",
                **({"gaps": True} if self.gaps else {}),
                "remembered": sum(ordinal <= self.eff and ordinal not in self.gaps
                                  for ordinal in self.numbers)}


def _volumes(desk, members):
    volumes = []
    for member in members:
        try:
            volumes.append(_Volume(member, desk))
        except (LookupError, OSError, ValueError, RuntimeError):
            continue             # a volume whose source cannot be verified is left out, as at home
    return volumes


# ---- the same person in two books ----------------------------------------------------------------

_TITLES = {"capt": "captain", "col": "colonel", "dr": "doctor", "prof": "professor",
           "rev": "reverend", "mister": "mr", "mlle": "mademoiselle", "mme": "madame"}
_GENERATIONS = {"jr", "sr", "junior", "senior", "ii", "iii", "iv", "younger", "elder"}


def _forms(entry):
    """The proper names an entry goes by, each ``(its titles, its other words)``, folded. "His
    Wife" is no name."""
    forms = set()
    for name in [entry["canonical_name"], *entry["aliases"]]:
        parts = [word.text for word in words(name)]
        if parts and parts[0].casefold() in _ARTICLES:
            parts = parts[1:]
        elif parts and parts[0].casefold() in _WHOSE:
            continue
        titles = []
        while parts and parts[0].casefold() in HONORIFICS:
            title = parts.pop(0).casefold()
            titles.append(_TITLES.get(title, title))
        if parts and all(is_proper_word(part) for part in parts):
            forms.add((tuple(titles), tuple(fold_accents(part).casefold() for part in parts)))
    return forms


def _sexes(forms):
    titles = {title for found, _parts in forms for title in found}
    return bool(titles & _MEN), bool(titles & _WOMEN)


def _name_index(roster):
    forms, owners = {}, {}
    for entry in roster:
        if not entry["listed"]:
            continue
        key, kind = str(entry["entity_id"]), entry["type"]
        forms[key] = _forms(entry)
        for titles, parts in forms[key]:
            keys = {(kind, parts)}
            if kind == "character":
                if titles:
                    keys.add((kind, "title", titles, parts[-1]))
                if not titles or len(parts) > 1:
                    keys.add((kind, "given", parts[0]))
            for name in keys:
                owners.setdefault(name, set()).add(key)
    return forms, {name: next(iter(ids)) for name, ids in owners.items() if len(ids) == 1}


def _compatible(ours, theirs):
    (man, woman), (other_man, other_woman) = _sexes(ours), _sexes(theirs)
    if man and other_woman or woman and other_man:
        return False
    # "Henry Stone Jr." and his father can both go by "Henry Stone".
    def generations(forms):
        return {parts[-1] for _, parts in forms if parts[-1] in _GENERATIONS}

    return generations(ours) == generations(theirs)


def same_people(here, there):
    """Unique, reciprocal name candidates. A full name is still only a candidate: _candidates
    checks it against the ties visible in both books. Never guess a hidden alias from resemblance."""
    ours, mine = _name_index(here)
    theirs, other = _name_index(there)
    by_id = {str(entry["entity_id"]): entry for entry in there}
    the = {parts for entry in [*here, *there] for name in [entry["canonical_name"], *entry["aliases"]]
           if name.split(" ")[0].casefold() in _ARTICLES
           for _titles, parts in _forms({"canonical_name": name, "aliases": ()})}
    pairs, reverse = {}, {}
    for name, key in mine.items():
        if name not in other:
            continue
        kind = name[0]
        full = len(name) == 2 and (kind != "character" or len(name[1]) > 1)
        if len(name) == 2 and not full:
            continue
        match = other[name]
        if kind == "character":
            left, right = ours[key], theirs[match]
            if not _compatible(left, right):
                continue
            if not full and all(any(len(parts) > 1 for _, parts in forms) for forms in (left, right)):
                # Two different surnames cannot be bridged by just a given name. A *revealed*
                # nickname and the same surname can be put to the reader as a question.
                if name[1] != "given":
                    continue
                def nickname(forms):
                    return ((), (name[2],)) in forms
                def surnames(forms):
                    return {parts[-1] for _, parts in forms if len(parts) > 1}
                if not ((nickname(left) or nickname(right)) and surnames(left) & surnames(right)):
                    continue
        pairs.setdefault(key, {}).setdefault(match, "likely")
        if full and name[1] not in the:
            pairs[key][match] = "name"
        reverse.setdefault(match, set()).add(key)
    return {key: (by_id[match], how) for key, matches in pairs.items() if len(matches) == 1
            for match, how in matches.items() if len(reverse[match]) == 1}


def _candidates(here, volume):
    """Namesakes get a question, not a shared history. A full name plus the same named tie in
    both books can stand on its own. Ties can only corroborate a name, never discover one."""
    found = same_people(here.roster, volume.roster)

    def connections(book):
        ties = set()
        for tie in book.world["relationships"]:
            label = " ".join(tie["label"].casefold().split()).rstrip(".")
            if label and tie["invalid_at"] is None:
                ties.add((str(tie["src_entity"]), str(tie["dst_entity"]), label))
        return ties

    previous = connections(volume)
    supported = set()
    for a, b, label in connections(here):
        if a in found and b in found and found[a][1] == found[b][1] == "name":
            if (str(found[a][0]["entity_id"]), str(found[b][0]["entity_id"]), label) in previous:
                supported.update((a, b))
    return {key: (entry, "likely" if entry["type"] == "character" and key not in supported else how)
            for key, (entry, how) in found.items()}


def _matches(catalog, here, volume, apart=None):
    """``same_people``, with the reader's own word over it. Their word holds from the page they gave
    it on: on a new reading, back before that page, it would say something they have not got to.
    ``apart`` collects the matches they said no to, so that the no can be taken back."""
    found = _candidates(here, volume)
    for link in catalog.series_links(here.id):
        if link["earlier_id"] != volume.id or link["atom"] > here.place:
            continue
        entry, match = here.entry(link["entity_id"]), volume.entry(link["earlier_entity"])
        if entry is None:
            continue
        key = str(entry["entity_id"])
        # A confirmation cannot resurrect an alias or relationship after rewinding either book.
        if key not in found or found[key][0] is not match:
            continue
        if link["same"]:
            found[key] = match, "reader"
            if apart is not None:
                apart.pop(key, None)
        else:
            del found[key]
            if apart is not None:
                apart[key] = match, "apart"
    return found


# ---- the bodies ------------------------------------------------------------------------------------

def _opened(desk, book_id):
    found = before(desk[0], book_id)
    if found is None:
        raise LookupError("not in a series")
    one, member, earlier = found
    return one, member, _volumes(desk, earlier[-LOOK_BACK:])


def earlier_payload(desk, book_id):
    """``GET /earlier``: the volumes before this one and who in this one was met there, each with the
    last thing known of them there. The body of every "Previously" in a card, the cast and the map."""
    catalog = desk[0]
    if before(catalog, book_id) is None:
        return {"series": None, "books": [], "people": []}
    one, member, volumes = _opened(desk, book_id)
    here = _Volume(member, desk)
    people = {}
    for volume in volumes:
        apart = {}
        for key, (entry, how) in [*_matches(catalog, here, volume, apart).items(), *apart.items()]:
            people.setdefault(key, []).append({
                "book_id": volume.id, "entity_id": entry["entity_id"], "name": entry["canonical_name"],
                "how": how, "note": None if how == "apart" else _lasting_note(volume, entry),
                "met": None if how == "apart" else volume.met(entry)})
    return {"series": {"series_id": one["series_id"], "name": one["name"], "number": member["number"]},
            "books": [volume.about() for volume in volumes],
            "people": [{"entity_id": entry["entity_id"], "name": entry["canonical_name"],
                        "type": entry["type"], "earlier": people[str(entry["entity_id"])]}
                       for entry in here.roster if str(entry["entity_id"]) in people]}


def _first_sentence(text):
    text = " ".join(text.split())
    found = _SENTENCE.match(text)
    return found[0] if found else text


def summary_text(text):
    """A chapter's summary without the sentences about "an unnamed speaker": what the notes could not
    pin on anybody is no reminder of anything. All of it when nothing else would be left."""
    text = " ".join(text.split())
    kept = [found[0].strip() for found in _SENTENCE.finditer(text)
            if not re.search(r"\bspeakers?\b", found[0], re.I)]
    return " ".join(kept) or text


_PASSING = re.compile(r"^(?:seated|sitting|standing|kneeling|present|watching|listening|waiting)\b", re.I)
# Only symmetric labels can safely be read in either direction. Never turn "adopted by" into
# an assertion about the wrong person, or remove a qualifier like "no longer".
_MUTUAL = {"brother and sister", "sister and brother", "siblings", "brothers", "sisters",
           "husband and wife", "wife and husband", "friends", "best friends", "close friends",
           "neighbors", "neighbours", "neighbors and friends", "rivals", "academic rivals", "cousins"}


def _reminder(volume, entry, kept, note, seen):
    """One memorable tie and a moment involving this person. Keep verified event wording intact,
    prefer a later scene with the same pair and never fill in missing subjects or intentions."""
    opening, other = "", None
    for tie in kept:
        label = tie["label"].rstrip(".").casefold()
        pair = frozenset((tie["name"], entry["canonical_name"]))
        if pair not in seen and label in _MUTUAL and is_proper_word(tie["name"]) and is_proper_word(entry["canonical_name"]):
            seen.add(pair)
            if label in {"brother and sister", "sister and brother"}:
                label = "siblings"
            if label in {"wife and husband", "husband and wife"}:
                label = "married"
            other = tie["name"]
            opening = f'{entry["canonical_name"]} and {other} were {label}.'
            break
    choices = []
    for _, text in volume.moments(entry, latest=True):
        if text not in seen and len(text) <= 220 and not re.search(r"\b(?:unnamed|speaker|narrator)\b", text, re.I):
            choices.append(text)
        if len(choices) == 4:
            break
    # Recent decisions, feelings and changes usually tell more than a passing movement.
    turning = re.compile(r"\b(?:decid|reconcil|promis|regret|refus|fear|plan|worr|marri|arrest|"
                         r"resolv|reveal|forgiv|confess|suspect|admit|discover|wish)\w*", re.I)
    def rank(text):
        return (bool(turning.search(text)), bool(other and other in text))

    # A later note can record a change after the last named event.
    if note and note not in seen and turning.search(note):
        choices.insert(0, note)
    detail = max(choices, key=rank, default=note)
    if detail:
        seen.add(detail)
    return " ".join(part for part in (opening, detail) if part)


def _lasting_note(volume, entry):
    note = _note(volume.states, entry["members"])
    return None if note and _PASSING.match(note) and len(note.split()) <= 6 else note


def _who(volume, entry, ties, names, ranks):
    """Who somebody was: their ties, and how things last stood with them. The tie to the person most of
    the volume is about comes first, then those to others named here (``ranks``). Any other tie to a
    person the last note names is left to that note, which is the later word on the two, unless all it
    names is a title or their own surname. Only for somebody with neither, the first thing they did."""
    note = _lasting_note(volume, entry)
    said = {word.text.casefold() for word in words(note or "")} - HONORIFICS.keys() - {
        word.text.casefold() for word in words(entry["canonical_name"])}
    told = {}                                       # the same words about two people are said once
    for other, label in sorted(reversed(ties.items()), key=lambda tie: ranks.get(tie[0], PEOPLE)):
        if not ranks.get(other, PEOPLE) or not any(
                word.text.casefold() in said for word in words(names[other]) if is_proper_word(word.text)):
            told.setdefault(label, {"label": label, "name": names[other]})
    kept = list(told.values())[:2]
    return {"entity_id": entry["entity_id"], "name": entry["canonical_name"], "note": note, "ties": kept,
            "met": None if note or kept else volume.met(entry)}


def reminder_people(volume, *, recent=""):
    """People named on the recent page first, then the most involved in events up to here.
    A shared name never promotes either person."""
    characters = [entry for entry in volume.roster if entry["type"] == "character"]
    mentioned = {}
    if recent:
        owners = {}
        for entry in volume.roster:
            for name in [entry["canonical_name"], *entry["aliases"]]:
                if name in recent and name.strip() and is_proper_word(name.split()[0]):
                    owners.setdefault(name, set()).add(entry["entity_id"])
        # Match the longest exact form first: "Miss Darcy" is not a mention of "Darcy".
        if owners:
            for start, end in finder(owners)(recent):
                ids = owners.get(recent[start:end], ())
                if len(ids) == 1:
                    mentioned[next(iter(ids))] = end
    busiest = sorted(characters, key=lambda entry: (
        -mentioned.get(entry["entity_id"], 0), -len(_event_ids(volume.events, entry["members"]))))[:PEOPLE]
    names = {str(entry["entity_id"]): entry["canonical_name"] for entry in volume.roster
             if entry["type"] == "character"}      # who they were to whom: "our club" is nobody
    ranks = {str(entry["entity_id"]): at for at, entry in enumerate(busiest)}
    ties = {}
    for tie in volume.world["relationships"]:
        if tie["invalid_at"] is not None:
            continue
        for person, other in ((tie["src_entity"], tie["dst_entity"]), (tie["dst_entity"], tie["src_entity"])):
            # One tie to a person, the one learned last; a sentence is not a reminder.
            if str(other) in names and 0 < len(tie["label"] or "") <= TIE:
                mine = ties.setdefault(str(person), {})
                mine.pop(str(other), None)
                mine[str(other)] = tie["label"]
    people, seen = [], set()
    for entry in busiest:
        person = _who(volume, entry, ties.get(str(entry["entity_id"]), {}), names, ranks)
        person["reminder"] = _reminder(volume, entry, person["ties"], person["note"], seen)
        people.append(person)
    return people


def refresher_payload(desk, book_id):
    """``GET /refresher``: what to remember before this volume, from the notes on the chapters read of
    each earlier one. What is picked follows from those chapters alone (the last ones read, who was
    in the most of what happened): this volume is not opened, so nothing in it can tip the choice.
    Nothing is written for it, so it is there at once and costs nothing."""
    one, member, volumes = _opened(desk, book_id)
    books = []
    for volume in volumes:
        told = [row for row in volume.summaries
                if row["revealed_at"] in volume.numbers and (row["summary"] or "").strip()]
        people = reminder_people(volume)
        books.append({**volume.about(),
                      "last": [{"chapter": volume.numbers[row["revealed_at"]], "text": summary_text(row["summary"])}
                               for row in told[-2:]],
                      "story": [{"chapter": volume.numbers[row["revealed_at"]],
                                 "text": _first_sentence(summary_text(row["summary"]))} for row in told],
                      "people": people})
    # Recheck before returning a playable recap. Another device may have removed a
    # chapter, restarted a reading pass, or changed which volumes are earlier.
    catalog = desk[0]
    for volume in volumes:
        window = Window(volume.book["incarnation"], volume.point["position_epoch"],
                        volume.point["atom"], volume.point["offset"], volume.held, volume.place,
                        mapped=True)
        catalog.atlas_entries(volume.id, window, check_only=True)
    current = before(catalog, book_id)
    if not current or current[0] != one:
        raise ValueError("series changed")
    return {"series": {"series_id": one["series_id"], "name": one["name"], "number": member["number"]},
            "books": books}


def history_payload(desk, book_id, entity_id, together=None):
    """``POST /earlier/{entity}``: one person (or two, ``together``) through the earlier volumes, oldest
    first: what was known of them there, their ties with the chapter each was learned in, what
    happened, and the scenes to open again."""
    catalog = desk[0]
    _one, member, volumes = _opened(desk, book_id)
    here = _Volume(member, desk)
    asked = [here.entry(entity) for entity in (entity_id, together) if entity is not None]
    if None in asked:
        raise LookupError("unknown character")
    books = []
    for volume in volumes:
        matches = _matches(catalog, here, volume)
        pair = [matches.get(str(entry["entity_id"])) for entry in asked]
        if None in pair or (len(pair) > 1 and any(how == "likely" for _, how in pair)):
            continue
        ids = [entry["entity_id"] for entry, _how in pair]
        with desk[3].book(volume.id) as memory:
            mem = desk[4](memory, volume.manifest) if desk[4] else memory
            cast = encounter_cast(mem, volume.eff, ids[0], ids[1] if len(ids) > 1 else None)
        chapters = desk[2].source_chapters(volume.id)
        places = encounters(chapters, volume.manifest, volume.held, WHOLE_MAP, cast)
        names = {str(entry["entity_id"]): entry["canonical_name"] for entry in volume.roster}
        ties = [tie for tie in volume.world["relationships"]
                if str(ids[0]) in (str(tie["src_entity"]), str(tie["dst_entity"]))
                and (len(ids) < 2 or str(ids[1]) in (str(tie["src_entity"]), str(tie["dst_entity"])))]
        books.append({
            **volume.about(), "entity_id": ids[0], "name": pair[0][0]["canonical_name"], "how": pair[0][1],
            "note": _note(volume.states, pair[0][0]["members"]) if len(ids) < 2 else None,
            "ties": [{"label": tie["label"], "chapter": volume.numbers.get(tie["revealed_at"]),
                      "name": names[str(tie["dst_entity"] if str(tie["src_entity"]) == str(ids[0])
                                        else tie["src_entity"])],
                      "shared_event": tie.get("shared_event")} for tie in ties if tie["label"]],
            "events": [{"chapter": volume.numbers.get(atom), "text": text}
                       for atom, texts in sorted(cast["events"].items()) for text in texts][-4:],
            "scenes": _scenes(places, volume.numbers,
                              [name for entry, _how in pair for name in (entry["canonical_name"], *entry["aliases"])]
                              if len(ids) > 1 else ())})
    return {"books": books}


def _both(scene, names):
    """A scene of two people, marked from the one name to the other."""
    room = len(scene["quote"]) - len(scene["prefix"]) - len(scene["name"])
    ends = [found.end() for name in names if name.casefold() != scene["name"].casefold()
            for found in [re.search(rf"(?<!\w){re.escape(name)}(?!\w)", scene["after"][:room])] if found]
    end = min(ends, default=0)
    return {**scene, "name": scene["name"] + scene["after"][:end], "after": scene["after"][end:]}


def _scenes(places, numbers, names=()):
    """The first and the last place the name (or both ``names``) is found on the pages read."""
    last = places["chapters"][0]["scenes"][-1] if places["chapters"] else None
    first = places["first"]["scene"] if places["first"] else None
    return [{**_both(scene, names), "chapter": numbers.get(scene["atom"])}
            for scene in ([first, last] if first != last else [last]) if scene]


def decide(desk, book_id, entity_id, body):
    """Keep the reader's word that someone here is, or is not, the one met in an earlier volume.
    Only a pair both visible to them now can be spoken of."""
    catalog = desk[0]
    _one, member, volumes = _opened(desk, book_id)
    here = _Volume(member, desk)
    volume = next((volume for volume in volumes if volume.id == body.book_id), None)
    entry = here.entry(entity_id)
    match = volume and volume.entry(body.entity_id)
    if entry is None or not match or _candidates(here, volume).get(str(entry["entity_id"]), (None,))[0] is not match:
        raise LookupError("unknown character")
    catalog.set_series_link(here.id, str(entry["entity_id"]), volume.id, str(match["entity_id"]),
                            same=body.same, atom=here.place, instead=entry["members"])
