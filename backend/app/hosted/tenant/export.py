"""Hosted mode: "Take a copy of my data" (ADR 0041 part 8).

One zip for the signed-in reader: a short plain-text read-me that says what each file is, and JSON
files a person can open and another program can parse. Everything in it is the reader's own or
about them, and nothing Mothli wrote goes further than the app would show them now: each book's
conversation through ``visible_turns``, Mothli's chapter notes through ``usable_notes`` over the
read text of ``read_snapshot``, the home chat through ``home_turns``, what Mothli remembers through
``listed``, and highlights, notes and bookmarks through the repository's ``list_reader_marks``,
the same functions the app's screens use. The book files themselves are not in it.

Taking a copy changes nothing: the one write a read can cause (a book's read map beginning from
the older position record, ``read_map._started``) is kept in memory for this copy only. The zip is
written one book at a time into a spooled temporary file and streamed from there, so memory holds
one book's parse and conversation at most; book parses go through a cache of this copy's own, so
other readers' cached books stay cached.

Which tables are in it is checked against the database's catalogue in
``tests/hosted/test_account_export_postgres.py``: every table with an ``owner_id`` is either named
in ``IN_THE_COPY`` or in ``LEFT_OUT`` with the reason.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import tempfile
import textwrap
import threading
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime

from app.catalog.catalog import Catalog
from app.config import _items
from app.chapter_notes import VERSION, usable_notes
from app.home_conversation import HOME, home_turns
from app.hosted.companion.history import HostedHistory
from app.hosted.companion.memory import ContentSnapshot, HostedBookStore, StoryMemoryUnavailable
from app.hosted.companion.source import HostedBookSource, SourceParseCache
from app.hosted.companion.store import HostedCompanionCatalog
from app.hosted.tenant.models import OwnerId
from app.memory_views import clamp, graph_payload, notes_payload
from app.read_map import chapter_fractions, read_snapshot, visible_turns
from app.recollections import listed

HISTORY_FILE = "your reading history from other apps.json"
# Every table with an owner_id, and where it is in the copy.
IN_THE_COPY = {
    "books": "shelf.json and each book's file: title, author, when added, where it came from",
    "reading_state": "each book's file: where you are",
    "read_ranges": "each book's file: how much of each chapter you have read",
    "read_position": "each book's file: where you are",
    "highlights": "each book's file, with the words highlighted",
    "annotations": "each book's file, with the words they are on",
    "bookmarks": "each book's file",
    "reader_preferences": "each book's file: how it looks on your screen",
    "conversation_turns": "each book's file (its chat) and home chat.json",
    "atlas_entries": "each book’s file: private notes and corrections up to your place",
    "series": "shelf.json: the books you keep together, in your order",
    "series_books": "shelf.json: the books you keep together, in your order",
    "series_links": "each book’s file: who you said is, or is not, somebody from an earlier book",
    "chapter_notes": "each book's file: Mothli's notes on the chapters you finished",
    "recollections": "what Mothli remembers.json",
    "reader_plans": ("your plan.json: any gift, and your plan's kind, status and dates "
                     "(Polar's ids for it are left out)"),
    "reader_tastes": "your plan.json: the book of your free look at Mothli, if you had one",
    "ai_consents": "your answers about AI.json: every answer you gave, and where",
    "plan_subscriptions": ("your plan.json: each plan bought in an app, its store, kind, "
                           "status and dates (the store's purchase ids are left out)"),
    # ADR 0059 part 9: written whether or not bringing a history in is switched on.
    "history_entries": HISTORY_FILE,
    "history_marks": HISTORY_FILE,
}
LEFT_OUT = {
    "users": "you.json holds your name, email and when you joined; the rest is account state",
    "external_identities": "the sign-in service's ids for you: security records",
    "sessions": "sign-in sessions: security records",
    "identity_notices": "notices that a way to sign in was added or removed: security records",
    "account_challenges": "a code emailed to you before Mothli deleted or kept your account at "
                          "your request: security records, kept 72 hours",
    "audit_events": "the security audit trail: internal records",
    "owner_limits": "limits the owner of Mothli sets; not shown anywhere in the app",
    "owner_request_windows": "a request counter, used to slow down floods",
    "polar_events": "the ids and times of Polar's messages about your plan: payment records",
    "polar_checkouts": "when you opened a checkout for the plan: payment records",
    "cost_ledger": "what replies cost: the app does not show it to readers",
    "cost_reservations": "money held while a reply is written: not shown in the app",
    "jobs": "background work: internal records with nothing of yours in them",
    "job_attempts": "background work: internal records",
    "source_objects": "where the book files are stored: the files are downloaded from each book",
    "book_search_documents": "the books' own text, indexed for search, not yours",
    "skimmed_ranges": "pages you turned through quickly: never counted as read",
    "recollection_cursors": "how far Mothli has looked through a chat: internal",
    "chapters": "what Mothli learned from a book's own pages, not yours",
    "ingested_chapters": "what Mothli learned from a book's own pages, not yours",
    "chapter_summaries": "what Mothli learned from a book's own pages, not yours",
    "entities": "what Mothli learned from a book's own pages, not yours",
    "aliases": "what Mothli learned from a book's own pages, not yours",
    "edges": "what Mothli learned from a book's own pages, not yours",
    "events": "what Mothli learned from a book's own pages, not yours",
    "event_participants": "what Mothli learned from a book's own pages, not yours",
    "entity_state": "what Mothli learned from a book's own pages, not yours",
    "entity_corrections": "what Mothli learned from a book's own pages, not yours",
    "themes": "what Mothli learned from a book's own pages, not yours",
    "name_words": "the words of the names Mothli learned from a book's own pages, not yours",
    "chunks": "a book's own text, cut up for search, not yours",
    "chunk_embeddings": "numbers computed from a book's own text, not yours",
    # ADR 0060: the passage index, kept once for each book file by the notes account.
    "passage_sets": "numbers computed from a book's own text, kept once for each book file, "
                    "not yours",
    "passage_chapters": "numbers computed from a book's own text, kept once for each book file, "
                        "not yours",
    "passages": "numbers computed from a book's own text, kept once for each book file, "
                "not yours",
}

EVERYTHING = 10**9          # "no limit" for the functions that keep only the latest turns
_CHUNK = 64 * 1024
_SPOOL = 4 * 1024 * 1024    # past this the zip is written to a temporary file on disk

README = """Your Mothli data
================

This is a copy of what is yours in Mothli, taken on {taken}.
Every file is plain text. The .json files open in any text editor, and other
programs can read them too.

What each file is
-----------------
you.json
    Who you are to Mothli: your name, your email, and when you joined.
shelf.json
    The books on your shelf: title, author, when you added each one, and where
    it came from. Each book points to its own file in the books folder.
books/
    One file for each book: where you are in it and how much of each chapter
    you have read; your highlights, notes and bookmarks, with the words they
    are on; your chat with Mothli about it; Mothli's notes on the chapters you
    finished; who you have met and the story so far, as Mothli keeps them up to
    where you are; and how you like the page to look.
home chat.json
    Your chat with Mothli on your home page.
what Mothli remembers.json
    The little things Mothli remembers about you, and when you said them.
your plan.json
    Any gift of Mothli, and your plan: monthly or yearly, its status as Polar
    gave it, and its dates. Polar sells the plan and keeps its own records of
    your payments. A plan bought in the iPhone or Android app is there too, with
    its store, its status as the store last gave it and its dates; the App
    Store or Google Play sold it and keeps its own records.
your answers about AI.json
    Each time you said yes or no to Mothli sending your reading and your
    questions to its AI companies, which version of that question you answered,
    when, and whether on the web or in an app. The last one is the one that
    counts.
your reading history from other apps.json
    The books, ratings, reviews, highlights and notes you brought in from other
    reading apps, and which app each came from.

What isn't here
---------------
The books themselves. A shelf can be very big, so each book is downloaded on
its own: open the book in Mothli, press Notebook, and choose "Download the
book".

Some of Mothli's words are held back, just as they are in the app. If you
marked pages as not read, or started a book again, what Mothli said about
those pages waits until you read them again. Each file says how many lines it
held back. No spoilers, even here.

Nothing about anyone else is in here. Neither are the keys and security
records that keep your account safe.
"""


class ExportRefused(Exception):
    """A copy that cannot be made now, with a code and a line for the reader."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


class ExportGate:
    """How often copies are made in this web process: one at a time for a reader, a few minutes
    apart, and only a couple at once across readers, so a copy never slows anyone else down."""

    def __init__(self, *, at_once: int = 2, apart_seconds: float = 300,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._at_once, self._apart, self._clock = at_once, apart_seconds, clock
        self._running: set = set()
        self._last: dict = {}
        self._lock = threading.Lock()

    def admit(self, owner_id: OwnerId) -> None:
        with self._lock:
            if owner_id.value in self._running:
                raise ExportRefused(429, "export_in_progress",
                                    "Your copy is still being put together. It'll be ready in a moment.")
            last = self._last.get(owner_id.value)
            if last is not None and self._clock() - last < self._apart:
                raise ExportRefused(429, "export_too_soon",
                                    "You just took a copy. Give it a few minutes, then try again.")
            if len(self._running) >= self._at_once:
                raise ExportRefused(503, "export_busy",
                                    "Lots of readers are taking copies right now. Try again in a minute.")
            self._running.add(owner_id.value)

    def finished(self, owner_id: OwnerId, *, made: bool) -> None:
        with self._lock:
            self._running.discard(owner_id.value)
            if made:
                self._last[owner_id.value] = self._clock()


class _LookOnly:
    """The reader's catalog for a copy: every read passes through; the one write a read can cause
    (``read_map._started``, a read map beginning from the older position record) is held here for
    this copy only, so the copy sees what the app would and changes nothing. Any other write is
    refused."""

    __slots__ = ("_catalog", "_ranges", "_positions")

    def __init__(self, catalog) -> None:
        self._catalog = catalog
        self._ranges: dict = {}
        self._positions: dict = {}

    def __getattr__(self, name):
        if name.startswith(("get_", "list_")) or name == "source_record":
            return getattr(self._catalog, name)
        raise AttributeError(f"a copy does not change anything ({name})")

    def add_read_range(self, book_id, *, incarnation, atom, start, end, source):
        self._ranges.setdefault((str(book_id), str(incarnation)), []).append((atom, start, end))

    def set_read_position(self, book_id, *, incarnation, atom, offset):
        self._positions[(str(book_id), str(incarnation))] = (atom, offset)

    def get_read_position(self, book_id, *, incarnation):
        held = self._positions.get((str(book_id), str(incarnation)))
        return held or self._catalog.get_read_position(book_id, incarnation=incarnation)

    def get_read_map(self, book_id, *, incarnation):
        held = self._catalog.get_read_map(book_id, incarnation=incarnation)
        for atom, start, end in self._ranges.get((str(book_id), str(incarnation)), []):
            held[atom] = Catalog._merged([*held.get(atom, []), (start, end)])
        return held


def _when(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return str(value)


def _came_from(source: str | None) -> str:
    if source and source.startswith("gutenberg:"):
        return f"Mothli's free library (Project Gutenberg book {source.split(':', 1)[1]})"
    return "You added the file yourself"


def _file_name(number: int, title: str) -> str:
    words = re.sub(r"[^A-Za-z0-9 '-]+", " ", title or "").strip()
    words = re.sub(r"\s+", " ", words)[:60].strip() or "Untitled"
    return f"books/{number:02d} {words}.json"


def _said(turn) -> dict:
    return {"who": "you" if turn["role"] == "user" else "Mothli", "said": turn["content"],
            "when": _when(turn["created_at"])}


def _marks(found: dict | None) -> dict:
    """Highlights, notes and bookmarks as the app lists them now, each with the words it is on."""
    marks = (found or {}).get("marks", [])
    words = {mark["id"]: mark.get("selected_text") for mark in marks if mark["kind"] == "highlight"}
    shown = []
    for mark in marks:
        anchor = mark.get("anchor") or {}
        item = {"kind": {"highlight": "highlight", "annotation": "note",
                         "bookmark": "bookmark"}[mark["kind"]],
                "chapter": anchor.get("atom"), "place": anchor.get("cfi"),
                "made": _when(mark.get("created_at"))}
        if mark["kind"] == "highlight":
            item.update(words=mark.get("selected_text"), colour=mark.get("color"))
        elif mark["kind"] == "annotation":
            item.update(note=mark.get("body"), words=words.get(mark.get("highlight_id")))
        else:
            item.update(label=mark.get("label"))
        shown.append(item)
    return {"highlights_notes_and_bookmarks": shown}


class _Copy:
    """Builds one reader's zip, synchronously, in a worker thread."""

    def __init__(self, *, settings, dsn: str, storage, owner_id: OwnerId, who: dict,
                 marks_of: Callable[[str], dict | None],
                 looks_of: Callable[[str], dict | None]) -> None:
        self._settings = settings
        self._dsn, self._owner = dsn, owner_id
        self._catalog = HostedCompanionCatalog(dsn, owner_id)
        self._store = HostedBookStore(dsn, owner_id)
        self._look = _LookOnly(self._catalog)
        # A cache of this copy's own: a copy reads every book once and must not push other
        # readers' books out of the shared one.
        self._source = HostedBookSource(storage, self._catalog, SourceParseCache(1))
        self._who = who
        self._marks_of = marks_of
        self._looks_of = looks_of

    def _reading_on(self) -> bool:
        return bool(self._settings.reader_page_context and self._settings.reader_read_map)

    def build(self, out) -> None:
        settings = self._settings
        taken = datetime.now(UTC)
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            def put(name: str, value) -> None:
                archive.writestr(name, json.dumps(value, ensure_ascii=False, indent=2) + "\n")

            archive.writestr("READ ME.txt", README.format(taken=taken.strftime("%d %B %Y")))
            put("you.json", self._who)
            # What Mothli remembers, before any book's map is looked at, exactly as the app's
            # list does it.
            if settings.reader_recollections and self._reading_on():
                remembered = listed(self._look)
                put("what Mothli remembers.json", {
                    "held_back_until_you_read_again": remembered["hidden"],
                    "remembers": [{
                        "what": note["text"], "kind": note["kind"],
                        "when_you_said_it": _when(note["said_at"]),
                        "about_book": note["book"]["title"] if note["book"] else None,
                        "your_words": note["message"]} for note in remembered["recollections"]]})
            shelf, read, points = [], {}, {}
            for number, book in enumerate(self._look.list_books(), start=1):
                name = _file_name(number, book["title"])
                shelf.append({"title": book["title"], "author": book["author"],
                              "added": book["added_at"], "came_from": _came_from(book["source"]),
                              "file": name})
                entry = {"title": book["title"], "author": book["author"],
                         "added": book["added_at"], "came_from": _came_from(book["source"]),
                         "how_it_looks": {key: value for key, value in
                                          (self._looks_of(book["book_id"]) or {}).items()
                                          if key != "preference_version"},
                         **_marks(self._marks_of(book["book_id"]))}
                if self._reading_on():
                    entry.update(self._reading(book, read, points))
                put(name, entry)
            put("shelf.json", {"books": shelf, "series": self._catalog.list_series()})
            put("your plan.json", self._plan())
            put("your answers about AI.json", self._consents())
            self._history(archive)
            if (settings.reader_conversation_stream and self._reading_on()):
                turns = home_turns(self._look, read, points=points, limit=EVERYTHING)
                stored = self._look.get_turns(None, incarnation=HOME)
                put("home chat.json", {
                    "held_back_until_you_read_again": len(stored) - len(turns),
                    "chat": [_said(turn) for turn in turns]})

    def _history(self, archive: zipfile.ZipFile) -> None:
        """The reader's history from other apps, written as it is read, a page of entries at a
        time: up to 64 MiB of their words is never one string in memory."""
        with archive.open(HISTORY_FILE, "w") as raw, \
                io.TextIOWrapper(raw, encoding="utf-8", newline="\n") as out:
            out.write('{\n  "books": [')
            for number, book in enumerate(HostedHistory(self._dsn, self._owner).export_books()):
                out.write(("," if number else "") + "\n" + textwrap.indent(
                    json.dumps(book, ensure_ascii=False, indent=2), "    "))
            out.write("\n  ]\n}\n")

    def _plan(self) -> dict:
        """What ``reader_plans`` holds about the reader's gift and plan, in words:
        never Polar's ids for the customer, the subscription or the price."""
        # The catalog's own transaction: the reader's row only, within this process's limit on
        # companion connections.
        with self._catalog._transaction() as conn:
            row = conn.execute(
                "SELECT gift_until, polar_status, polar_price_id,"
                " first_paid_at, period_ends_at, ends_at, cancel_owed_since, refunded_at"
                " FROM public.reader_plans WHERE owner_id=%s", (self._owner.value,)).fetchone()
        row = row or {}
        gift, status = row.get("gift_until"), row.get("polar_status")
        if gift is None:
            gift_said = None
        elif gift == date(9999, 12, 31):
            gift_said = "Mothli on the house, for good"
        else:
            gift_said = f"Mothli on the house until the end of {gift.isoformat()} (UTC)"
        plan = None
        if status is not None:
            price = row["polar_price_id"]
            kind = ("monthly" if price in _items(self._settings.polar_price_monthly)
                    else "yearly" if price in _items(self._settings.polar_price_yearly)
                    else None)
            plan = {"kind": kind, "status_at_polar": status,
                    "first_paid": _when(row["first_paid_at"]),
                    "this_period_ends": _when(row["period_ends_at"]),
                    "ends": _when(row["ends_at"]),
                    "ended_by_a_refund": _when(row["refunded_at"]),
                    "sold_by": "Polar sells the plan and keeps its own records of your payments."}
        with self._catalog._transaction() as conn:
            bought = conn.execute(
                "SELECT provider, environment, product, status, period_ends_at, auto_renews,"
                " first_paid_at, created_at FROM public.plan_subscriptions WHERE owner_id=%s"
                " ORDER BY created_at, provider", (self._owner.value,)).fetchall()
        in_apps = [{
            "store": "the App Store" if item["provider"] == "apple" else "Google Play",
            "kind": item["product"], "status_at_the_store": item["status"],
            "a_test_purchase": item["environment"] == "sandbox",
            "renews": item["auto_renews"], "this_period_ends": _when(item["period_ends_at"]),
            "first_paid": _when(item["first_paid_at"]), "recorded": _when(item["created_at"]),
            "sold_by": ("The store sells the plan and keeps its own records of your payments; "
                        "you cancel it there.")} for item in bought]
        with self._catalog._transaction() as conn:
            look = conn.execute(
                "SELECT CASE WHEN book.deleted_at IS NULL THEN book.title END AS title,"
                " taste.started_at FROM public.reader_tastes AS taste"
                " LEFT JOIN public.books AS book"
                "   ON book.owner_id=taste.owner_id AND book.id=taste.book_id"
                " WHERE taste.owner_id=%s", (self._owner.value,)).fetchone()
        return {"gift": gift_said, "plan": plan, "bought_in_an_app": in_apps,
                "not_to_renew_since_you_asked_to_delete_your_account":
                    _when(row.get("cancel_owed_since")),
                # Only for a reader who had one (ADR 0066).
                **({"free_look": {"book": "a book you have since removed"
                                          if look["title"] is None else look["title"],
                                  "started": _when(look["started_at"])}}
                   if look else {})}

    _SAID = {"granted": "yes", "declined": "no", "withdrawn": "no longer"}
    _WHERE = {"web": "on the web", "ios": "in the iPhone app", "android": "in the Android app"}

    def _consents(self) -> dict:
        """Every answer the reader gave about AI consent, oldest first (``ai_consents``), in
        words; the last one is the one that holds."""
        with self._catalog._transaction() as conn:
            rows = conn.execute(
                "SELECT decision, consent_version, decided_at, client_kind"
                " FROM public.ai_consents WHERE owner_id=%s ORDER BY seq",
                (self._owner.value,)).fetchall()
        return {"answers": [{"answer": self._SAID[row["decision"]],
                             "version_of_the_question": row["consent_version"],
                             "when": _when(row["decided_at"]),
                             "where": self._WHERE[row["client_kind"]]} for row in rows]}

    def _reading(self, book: dict, read: dict, points: dict) -> dict:
        """Where the reader is in one book, their chat in it and Mothli's chapter notes, through
        the app's own functions; ``read`` gathers the read maps the home chat is judged by."""
        book_id = book["book_id"]
        try:
            point, chapters, state, _manifest, record, held = read_snapshot(
                book_id, self._look, self._settings, self._source)
            shares = chapter_fractions(book_id, self._look, self._settings, self._source)
        except (LookupError, OSError, ValueError, RuntimeError):
            # As the home chat leaves out a book whose source cannot be verified.
            return {"reading": "This book couldn't be opened just now, so where you are, your "
                               "chat and Mothli's notes on it are not in this copy."}
        if held:
            read[book_id] = [record["incarnation"], held]
        points[book_id] = point
        turns = visible_turns(book_id, record, held, self._look, point=point, limit=EVERYTHING)
        stored = self._look.get_turns(book_id, incarnation=record["incarnation"])
        notes = usable_notes(book_id, chapters, self._look)
        kept = [note for note in self._look.get_chapter_notes(book_id)
                if note["version"] == VERSION and note["sentences"]]
        from app.atlas import Window
        window = Window(record["incarnation"], state["position_epoch"], point["atom"],
                        point["offset"], held, min(state["bookmark"], state["read_through"]))
        entries = self._catalog.atlas_entries(book_id, window)
        story = self._story(book_id, state, _manifest)
        return {
            "private_atlas": [
                {"entity_id": a, "together": b or None, **fields}
                for (a, b), (_, fields) in entries.items() if any(fields.values())],
            "people_from_earlier_books": [link for link in self._catalog.series_links(book_id)
                                          if link["atom"] <= point["atom"]],
            **story,
            "where_you_are": {
                "chapter": point["atom"],
                "every_chapter_read_through": state["read_through"],
                "chapters": [{"chapter": share["atom"], "share_read": share["read"]}
                             for share in shares]},
            "chat_with_mothli": [{**_said(turn), "chapter": turn["atom"]} for turn in turns],
            "mothli_notes_on_chapters_you_finished": [
                {"chapter": note["ordinal"], "chapter_title": note["title"],
                 "notes": note["sentences"]} for note in notes],
            "held_back_until_you_read_again": {
                "chat_lines": len(stored) - len(turns),
                "chapter_notes": max(0, len(kept) - len(notes))},
        }


    def _story(self, book_id: str, state: dict, manifest: dict) -> dict:
        """Who Mothli knows and the story so far, as the story screens show them now: the view
        at the reader's place (ADR 0042 section 7), never rows: what the door hands this reader
        of the edition of their file, which holds nothing past their place anyway. Nothing when
        it hands no chapter (before the first finished one, whether or not an edition exists)."""
        try:
            with self._store.book(book_id) as mem:
                if not mem.has_rows():
                    return {}
                memory = ContentSnapshot(mem, manifest)
                eff = clamp(None, min(state["bookmark"], state["finished_through"]),
                            mem.completion_frontier(manifest["atoms"]))
        except (LookupError, StoryMemoryUnavailable):
            return {}
        cast = graph_payload(memory, eff)
        notes = notes_payload(memory, eff)
        quiet = set(memory.view(eff).unremembered())
        return {"what_mothli_keeps_about_the_story": {
            "as_of_chapter": eff,
            "people_you_have_met": [
                {"name": person["canonical_name"], "also_called": person["aliases"],
                 "first_met_in_chapter": person["revealed_at"]}
                for person in cast["characters"]],
            "the_story_so_far": [
                {"chapter": chapter["revealed_at"], "title": chapter["title"],
                 "what_happened": None if chapter["revealed_at"] in quiet else chapter["summary"]}
                for chapter in notes["chapters"]]}}


def build_copy(out, **parts) -> None:
    """Write one reader's copy into ``out`` (a binary file). Blocking: run it in a thread."""
    _Copy(**parts).build(out)


async def make_copy(*, request, owner_id: OwnerId, who: dict):
    """The reader's copy as a spooled file, positioned at its start. The marks come from the
    async repository on the event loop; everything else runs in a worker thread."""
    loop = asyncio.get_running_loop()
    repository = request.app.state.tenant_repository

    def on_the_loop(read):
        return lambda book_id: asyncio.run_coroutine_threadsafe(
            read(owner_id, uuid.UUID(book_id)), loop).result()

    out = tempfile.SpooledTemporaryFile(max_size=_SPOOL)
    try:
        await asyncio.to_thread(
            build_copy, out, settings=request.app.state.settings,
            dsn=request.app.state.companion_dsn, storage=request.app.state.object_storage,
            owner_id=owner_id, who=who,
            marks_of=on_the_loop(repository.list_reader_marks),
            looks_of=on_the_loop(repository.get_reader_preferences))
        out.seek(0)
    except BaseException:
        out.close()
        raise
    return out


def stream(out, done: Callable[[], None]) -> Iterator[bytes]:
    """The finished zip in pieces; the file is closed (and gone) when the last piece is sent, or
    when the reader goes away."""
    try:
        while chunk := out.read(_CHUNK):
            yield chunk
    finally:
        out.close()
        done()
