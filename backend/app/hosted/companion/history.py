"""``HostedHistory``: one hosted reader's history from other reading apps (ADR 0059 parts 5 and 8).

The rows of ``history_entries`` and ``history_marks`` (migration 0055), read and written as local
mode's ``app.history.ReadingHistory`` does, for the routes in ``app.hosted.tenant.history``, the
home chat and the reader's profile. Bound to one owner at construction like every companion
adapter: each call is one short transaction with ``app.owner_id`` set, and every statement names
the owner as well. Logs nothing.

An entry leaves as ``{"id": public_id, ...}``: the internal ``entry_id`` and ``mark_id`` never do.
A mark's id is its place in the entry's list in the detail's old form, and its fingerprint in a
page of marks (ADR 0059 addendum, 2026-12-10).
"""

from __future__ import annotations

import time
import uuid
from datetime import date

from app.classics import author_key, fold, title_key
from app.history import NEAR_AUTHORS, STATUSES, Spending, cursor_mark, marks_next, near_author
from app.history_files import HistoryFileError, ParsedHistory, fingerprint
from app.hosted.audit import record_event
from app.hosted.companion import OwnerBoundAdapter
from app.home_conversation import shelf_lines

# Per reader, as local's MAX_ENTRIES; marks and stored words have no local counterpart.
MAX_ENTRIES = 50_000
MAX_MARKS = 100_000
MAX_STORED_BYTES = 64 * 1024 * 1024
_CHUNK = 2_000
_EXPORT_PAGE = 1_000
# What one import or forget may hold the database for, whatever the deadline left: a statement,
# and a wait for a lock (the reader's history lock, or a row another transaction holds).
_STATEMENT_TIMEOUT = "15s"
_LOCK_TIMEOUT = "5s"

# The home chat's share of imported books (part 8): at most this many lines and bytes of them.
FIT_LINES = 40
FIT_BYTES = 4_096
FIT_TITLE = 120
FIT_AUTHOR = 80

# What the home chat and the profile read of an entry; the page and the detail add its count of marks.
_LIST_COLUMNS = """
    entry.public_id, entry.title, entry.author, entry.status, entry.rating,
    to_char(entry.finished_on, 'YYYY-MM-DD') AS finished_on,
    to_char(entry.added_on, 'YYYY-MM-DD') AS added_on,
    entry.classic_id, entry.isbn, entry.sources, entry.shelf_book_id,
    entry.review IS NOT NULL AS has_review
"""
_ENTRY_COLUMNS = _LIST_COLUMNS + """,
    (SELECT count(*) FROM public.history_marks AS mark
     WHERE mark.owner_id = entry.owner_id AND mark.entry_id = entry.entry_id) AS highlight_count
"""
_NEWEST = "ORDER BY COALESCE(entry.finished_on, entry.added_on) DESC NULLS LAST, entry.entry_id DESC"
# The read view heads each year a book was finished in, so those years must each be one run, and
# the undated ones ("Sometime before") come last, together (local's ``list`` orders them alike).
_FINISHED = ("ORDER BY entry.finished_on DESC NULLS LAST, entry.added_on DESC NULLS LAST,"
             " entry.entry_id DESC")

_UPSERT = """
INSERT INTO public.history_entries AS entry
  (owner_id, title_key, author_key, title, author, search_text, isbn, status, rating,
   finished_on, added_on, review, sources)
SELECT %(owner)s, row.title_key, row.author_key, row.title, row.author, row.search_text, row.isbn,
       row.status, row.rating, row.finished_on, row.added_on, row.review, ARRAY[%(source)s]
FROM unnest(%(title_key)s::text[], %(author_key)s::text[], %(title)s::text[], %(author)s::text[],
            %(search_text)s::text[], %(isbn)s::text[], %(status)s::text[],
            %(rating)s::double precision[], %(finished_on)s::date[], %(added_on)s::date[],
            %(review)s::text[])
  AS row(title_key, author_key, title, author, search_text, isbn, status, rating, finished_on,
         added_on, review)
ON CONFLICT (owner_id, title_key, author_key) DO UPDATE SET
  isbn = COALESCE(entry.isbn, EXCLUDED.isbn),
  status = CASE WHEN EXCLUDED.status = 'read' AND entry.status IN ('want', 'reading') THEN 'read'
                ELSE COALESCE(entry.status, EXCLUDED.status) END,
  rating = COALESCE(entry.rating, EXCLUDED.rating),
  finished_on = COALESCE(entry.finished_on, EXCLUDED.finished_on),
  added_on = COALESCE(entry.added_on, EXCLUDED.added_on),
  review = COALESCE(entry.review, EXCLUDED.review),
  sources = CASE WHEN %(source)s = ANY(entry.sources) THEN entry.sources
                 ELSE entry.sources || ARRAY[%(source)s] END
WHERE (entry.isbn IS NULL AND EXCLUDED.isbn IS NOT NULL)
   OR (entry.status IS NULL AND EXCLUDED.status IS NOT NULL)
   OR (EXCLUDED.status = 'read' AND entry.status IN ('want', 'reading'))
   OR (entry.rating IS NULL AND EXCLUDED.rating IS NOT NULL)
   OR (entry.finished_on IS NULL AND EXCLUDED.finished_on IS NOT NULL)
   OR (entry.added_on IS NULL AND EXCLUDED.added_on IS NOT NULL)
   OR (entry.review IS NULL AND EXCLUDED.review IS NOT NULL)
   OR NOT (%(source)s = ANY(entry.sources))
RETURNING entry.entry_id, entry.title_key, entry.author_key, entry.title, entry.author,
          (xmax = 0) AS inserted
"""

_ADD_MARKS = """
INSERT INTO public.history_marks
  (owner_id, entry_id, fingerprint, text, note, location, position, made_at, source)
SELECT %(owner)s, mark.entry_id, mark.fingerprint, mark.text, mark.note, mark.location,
       mark.position, mark.made_at, %(source)s
FROM unnest(%(entry_id)s::bigint[], %(fingerprint)s::text[], %(text)s::text[], %(note)s::text[],
            %(location)s::text[], %(position)s::double precision[], %(made_at)s::text[])
  AS mark(entry_id, fingerprint, text, note, location, position, made_at)
ON CONFLICT DO NOTHING
RETURNING 1
"""


def _public_id(value) -> uuid.UUID | None:
    """An entry's outside id, or None for one that cannot name any entry of anyone's."""
    try:
        return uuid.UUID(value) if isinstance(value, str) and len(value) <= 36 else None
    except ValueError:
        return None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _keys(title, author) -> tuple[str, str]:
    return title_key(title)[:200], author_key(author)[:100]


def _entry(row) -> dict:
    """An entry as local's ``ReadingHistory`` gives it, before ``with_shelf``."""
    return {"id": str(row["public_id"]), "title": row["title"], "author": row["author"],
            "status": row["status"], "rating": row["rating"], "finished_on": row["finished_on"],
            "added_on": row["added_on"], "classic_id": row["classic_id"], "isbn": row["isbn"],
            "sources": list(row["sources"]),
            "own_book_id": str(row["shelf_book_id"]) if row["shelf_book_id"] else None,
            "highlights": row.get("highlight_count"), "has_review": row["has_review"]}


def _octets(*values) -> int:
    return sum(len(value.encode()) for value in values if value)


def fit_history(elsewhere: list[dict]) -> list[dict]:
    """The imported books the hosted home chat is given: titles clipped to 120 characters and
    authors to 80, then, in order, as many as keep their lines (as ``shelf_lines`` renders them)
    within 40 lines and 4,096 UTF-8 bytes. The checker keeps this passage whole, so an unbounded
    history could crowd out every passage of read text."""
    fitted, used = [], 0
    for entry in elsewhere:
        if len(fitted) == FIT_LINES:
            break
        clipped = {**entry, "title": entry["title"][:FIT_TITLE],
                   "author": (entry["author"] or "")[:FIT_AUTHOR]}
        size = len(shelf_lines([], [clipped])[0].encode()) + 1
        if used + size > FIT_BYTES:
            break
        fitted.append(clipped)
        used += size
    return fitted


class HostedHistory(OwnerBoundAdapter):
    __slots__ = ()

    def _bound(self, conn) -> None:
        """What an import or a forget may hold the database for, however long the reader's
        history: a statement, and a wait for a lock."""
        conn.execute("SELECT set_config('statement_timeout', %s, true),"
                     " set_config('lock_timeout', %s, true)", (_STATEMENT_TIMEOUT, _LOCK_TIMEOUT))

    def _lock(self, conn) -> None:
        """Two imports, or an import and a forget, of one reader never interleave."""
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text || ':history', 59))",
                     (self._owner.value,))

    # ---- reading it back ----------------------------------------------------------------------

    def page(self, *, status=None, only=None, query="", offset=0, limit=60) -> dict:
        """The history page: the reader's totals, how many entries match, and one page of them."""
        owner = self._owner.value
        where, values = ["entry.owner_id = %s"], [owner]
        if status in STATUSES:
            where.append("entry.status = %s")
            values.append(status)
        if only == "highlights":
            where.append("EXISTS (SELECT 1 FROM public.history_marks AS mark WHERE mark.owner_id ="
                         " entry.owner_id AND mark.entry_id = entry.entry_id)")
        elif only == "free":
            where.append("entry.classic_id IS NOT NULL")
        for word in fold(query).split()[:6]:
            where.append("position(%s IN entry.search_text) > 0")
            values.append(word)
        clause = " AND ".join(where)
        order = _FINISHED if status == "read" else _NEWEST
        with self._transaction() as conn:
            counted = conn.execute(
                "SELECT COALESCE(status, '') AS status, count(*) AS n FROM public.history_entries"
                " WHERE owner_id = %s GROUP BY 1", (owner,)).fetchall()
            marks = conn.execute(
                "SELECT count(*) AS highlights, count(DISTINCT entry_id) AS with_highlights"
                " FROM public.history_marks WHERE owner_id = %s", (owner,)).fetchone()
            free = conn.execute("SELECT count(*) AS n FROM public.history_entries"
                                " WHERE owner_id = %s AND classic_id IS NOT NULL",
                                (owner,)).fetchone()["n"]
            matches = conn.execute(f"SELECT count(*) AS n FROM public.history_entries AS entry"
                                   f" WHERE {clause}", values).fetchone()["n"]
            # The page's entries are found first and their marks counted after, so a deep page
            # does not count the marks of every entry it skips.
            rows = conn.execute(
                f"SELECT {_ENTRY_COLUMNS} FROM (SELECT entry.entry_id"
                f"   FROM public.history_entries AS entry WHERE {clause}"
                f"   {order} OFFSET %s LIMIT %s) AS page"
                f" JOIN public.history_entries AS entry"
                f"   ON entry.owner_id = %s AND entry.entry_id = page.entry_id {order}",
                (*values, offset, limit, owner)).fetchall()
        by_status = {row["status"]: row["n"] for row in counted}
        return {"books": sum(by_status.values()), "highlights": marks["highlights"],
                "with_highlights": marks["with_highlights"], "free": free,
                "by_status": {name: by_status.get(name, 0) for name in STATUSES},
                "matches": matches, "entries": [_entry(row) for row in rows]}

    def list(self, limit=500):
        """Local's contract for the home chat and the profile: the newest ``min(limit, 500)``
        entries, as ``(how many, entries)``, without each one's count of marks, which neither
        reads (``highlights`` is None)."""
        with self._transaction() as conn:
            rows = conn.execute(
                f"SELECT {_LIST_COLUMNS} FROM public.history_entries AS entry"
                f" WHERE entry.owner_id = %s {_NEWEST} LIMIT %s",
                (self._owner.value, min(limit, 500))).fetchall()
        return len(rows), [_entry(row) for row in rows]

    def _found(self, conn, public):
        return conn.execute(
            f"SELECT {_ENTRY_COLUMNS}, entry.entry_id, entry.review"
            f" FROM public.history_entries AS entry"
            f" WHERE entry.owner_id = %s AND entry.public_id = %s",
            (self._owner.value, public)).fetchone()

    def entry(self, entry_id):
        """One entry as the page lists it, or None for an id that is not this reader's."""
        public = _public_id(entry_id)
        if public is None:
            return None
        with self._transaction() as conn:
            row = self._found(conn, public)
        return None if row is None else _entry(row)

    def detail(self, entry_id, marks_limit=None):
        """One entry with its review and every mark, or None for an id that is not this reader's.
        With ``marks_limit``, its first page of marks and ``marks_next`` instead, read in the same
        transaction as the entry and its count."""
        public = _public_id(entry_id)
        if public is None:
            return None
        with self._transaction() as conn:
            row = self._found(conn, public)
            if row is None:
                return None
            if marks_limit is not None:
                marks, more = self._marks_after(conn, row["entry_id"], None, marks_limit)
                return {**_entry(row), "review": row["review"], "marks": marks,
                        "marks_next": marks_next(marks, more)}
            marks = conn.execute(
                "SELECT text, note, location, made_at, source FROM public.history_marks"
                " WHERE owner_id = %s AND entry_id = %s ORDER BY position NULLS LAST, mark_id",
                (self._owner.value, row["entry_id"])).fetchall()
        return {**_entry(row), "review": row["review"],
                "marks": [{"id": str(number), **mark} for number, mark in enumerate(marks)]}

    def marks(self, entry_id, after, limit):
        """The page of a title's marks after the cursor ``after``, as ``{marks, next}``, or None for
        a title that is not this reader's or a cursor that names no mark of it. One transaction, so
        a page sees an import whole or not at all."""
        public, fingerprint = _public_id(entry_id), cursor_mark(after)
        if public is None or fingerprint is None:
            return None
        owner = self._owner.value
        with self._transaction() as conn:
            anchor = conn.execute(
                "SELECT mark.entry_id, mark.position, mark.mark_id"
                " FROM public.history_entries AS entry JOIN public.history_marks AS mark"
                "   ON (mark.owner_id, mark.entry_id) = (entry.owner_id, entry.entry_id)"
                " WHERE entry.owner_id = %s AND entry.public_id = %s AND mark.owner_id = %s"
                "   AND mark.fingerprint = %s",
                (owner, public, owner, fingerprint)).fetchone()
            if anchor is None:
                return None
            marks, more = self._marks_after(conn, anchor["entry_id"], anchor, limit)
        return {"marks": marks, "next": marks_next(marks, more)}

    def _marks_after(self, conn, entry_id, anchor, limit):
        """At most ``limit`` marks after ``anchor`` (its ``position`` and ``mark_id``; None for the
        start) in the detail's order, and whether more follow. Keyset, never OFFSET: at most
        limit + 1 rows in two steps, each an ordered scan of ``ix_history_marks_owner_entry`` — the
        placed marks, then, when they run short, the unplaced ones."""
        owner, rows = self._owner.value, []
        columns = ("SELECT fingerprint AS id, text, note, location, made_at, source"
                   " FROM public.history_marks WHERE owner_id = %s AND entry_id = %s")
        if anchor is None or anchor["position"] is not None:
            after, values = ("", ()) if anchor is None else (
                " AND (position, mark_id) > (%s, %s)", (anchor["position"], anchor["mark_id"]))
            rows = conn.execute(
                f"{columns} AND position IS NOT NULL{after} ORDER BY position, mark_id LIMIT %s",
                (owner, entry_id, *values, limit + 1)).fetchall()
        if len(rows) <= limit:
            after, values = ("", ()) if anchor is None or anchor["position"] is not None else (
                " AND mark_id > %s", (anchor["mark_id"],))
            # Ordered by position too, though it is null throughout: that is the index's order, so
            # the planner reads it with no Sort.
            rows += conn.execute(
                f"{columns} AND position IS NULL{after} ORDER BY position, mark_id LIMIT %s",
                (owner, entry_id, *values, limit + 1 - len(rows))).fetchall()
        return rows[:limit], len(rows) > limit

    def glimpse(self):
        """One passage the reader once marked, picked at random, without sorting them all: a
        random mark id between the first and the last, then the first glimpse at or after it."""
        owner = self._owner.value
        with self._transaction() as conn:
            span = conn.execute("SELECT min(mark_id) AS low, max(mark_id) AS high"
                                " FROM public.history_marks WHERE owner_id = %s AND glimpse",
                                (owner,)).fetchone()
            if span["low"] is None:
                return None
            row = conn.execute(
                "SELECT mark.text, entry.public_id, entry.title, entry.author"
                " FROM public.history_marks AS mark JOIN public.history_entries AS entry"
                "   ON (entry.owner_id, entry.entry_id) = (mark.owner_id, mark.entry_id)"
                " WHERE mark.owner_id = %s AND mark.glimpse"
                "   AND mark.mark_id >= %s::bigint + floor(random() * (%s::bigint - %s + 1))::bigint"
                " ORDER BY mark.mark_id LIMIT 1",
                (owner, span["low"], span["high"], span["low"])).fetchone()
        if row is None:
            return None
        return {"text": row["text"], "entry_id": str(row["public_id"]), "title": row["title"],
                "author": row["author"]}

    # ---- changing it --------------------------------------------------------------------------

    def set_own_copy(self, entry_id, book_id) -> bool:
        """Record that a live book on this reader's shelf is their copy of this title."""
        public = _public_id(entry_id)
        book = _public_id(book_id)
        if public is None or book is None:
            return False
        with self._transaction() as conn:
            done = conn.execute(
                "UPDATE public.history_entries SET shelf_book_id = %s"
                " WHERE owner_id = %s AND public_id = %s AND EXISTS (SELECT 1 FROM public.books"
                "   WHERE owner_id = %s AND id = %s AND deleted_at IS NULL)",
                (book, self._owner.value, public, self._owner.value, book)).rowcount
        return done == 1

    def forget(self, entry_id=None) -> int:
        """Remove one entry with its marks, or everything brought in; audited, without content."""
        owner = self._owner.value
        if entry_id is not None:
            public = _public_id(entry_id)
            if public is None:
                return 0
        with self._transaction() as conn:
            self._bound(conn)
            self._lock(conn)
            if entry_id is None:
                conn.execute("DELETE FROM public.history_marks WHERE owner_id = %s", (owner,))
                gone = conn.execute("DELETE FROM public.history_entries WHERE owner_id = %s",
                                    (owner,)).rowcount
                record_event(conn, owner_id=owner, actor_kind="owner", action="history.forget_all",
                             target_kind="history", target_id=None, result="succeeded")
                return gone
            gone = conn.execute("DELETE FROM public.history_entries WHERE owner_id = %s"
                                " AND public_id = %s", (owner, public)).rowcount
            if gone:
                record_event(conn, owner_id=owner, actor_kind="owner", action="history.forget",
                             target_kind="history_entry", target_id=public, result="succeeded")
            return gone

    def import_parsed(self, parsed: ParsedHistory, *, match=None,
                      deadline: float | None = None) -> dict:
        """Merge one parsed file in one transaction, as local's ``import_batch`` merges: the same
        book or highlight again adds nothing, and another app's record of a book fills what is
        empty. ``match(title, author)`` names the free-library book for a new entry. Past
        ``deadline`` (a ``time.monotonic()`` value) nothing is kept: ``HistoryFileError("too_slow")``."""
        owner, source = self._owner.value, parsed.source
        steps = 0

        def on_time(every: int = 500) -> None:
            nonlocal steps
            steps += 1
            if deadline is not None and steps % every == 0 and time.monotonic() > deadline:
                raise HistoryFileError("too_slow")
        counts = {"books_added": 0, "books_updated": 0, "highlights_added": 0, "skipped": 0}
        books = [(_keys(book["title"], book["author"]), book) for book in parsed.books]
        marks = [(_keys(mark["title"], mark["author"]), mark) for mark in parsed.highlights]
        wanted = sorted({keys[0] for keys, _ in books + marks if keys[0]})
        with self._transaction() as conn:
            self._bound(conn)
            self._lock(conn)
            known = conn.execute(
                "SELECT entry_id, title_key, author_key, review IS NOT NULL AS reviewed"
                " FROM public.history_entries WHERE owner_id = %s AND title_key = ANY(%s)"
                " ORDER BY title_key, author_key",
                (owner, wanted)).fetchall()
            held = conn.execute(
                "SELECT (SELECT count(*) FROM public.history_entries WHERE owner_id = %s) AS entries,"
                " (SELECT count(*) FROM public.history_marks WHERE owner_id = %s) AS marks,"
                " (SELECT COALESCE(sum(octet_length(review)), 0) FROM public.history_entries"
                "   WHERE owner_id = %s)"
                " + (SELECT COALESCE(sum(octet_length(text) + COALESCE(octet_length(note), 0)), 0)"
                "   FROM public.history_marks WHERE owner_id = %s) AS stored",
                (owner, owner, owner, owner)).fetchone()
            ids = {(row["title_key"], row["author_key"]): row["entry_id"] for row in known}
            reviewed = {(row["title_key"], row["author_key"]) for row in known if row["reviewed"]}
            # Each title's first few authors, the spellings a record of it is compared with.
            authors: dict[str, list[str]] = {}
            for title_part, author_part in ids:
                near = authors.setdefault(title_part, [])
                if len(near) < NEAR_AUTHORS:
                    near.append(author_part)
            room = {"entries": MAX_ENTRIES - held["entries"], "marks": MAX_MARKS - held["marks"],
                    "bytes": MAX_STORED_BYTES - held["stored"]}
            # New keys of this file; once inserted, (entry_id, title, author) for the library match.
            fresh: dict[tuple[str, str], tuple | None] = {}

            placed_as: dict[tuple[str, str], tuple[str, str] | None] = {}
            spending = Spending()

            def place(keys):
                """The entry key a record belongs to, as local's ``_entry_for`` finds it: the same
                keys, or the same title with the surname spelt a little differently; a new key
                while the reader has room for it. None when it is left out. Asked once per key."""
                on_time()
                if keys in placed_as:
                    return placed_as[keys]
                placed_as[keys] = found = _place(keys)
                return found

            def _place(keys):
                title_part, author_part = keys
                if not title_part:
                    return None
                if keys in ids or keys in fresh:
                    return keys
                near = authors.setdefault(title_part, [])
                for other in near:
                    if not spending.try_once():
                        break
                    if author_part and other and near_author(author_part, other):
                        return title_part, other
                if room["entries"] <= 0:
                    return None
                room["entries"] -= 1
                if len(near) < NEAR_AUTHORS:
                    near.append(author_part)
                fresh[keys] = None
                return keys

            rows: dict[tuple[str, str], dict] = {}
            from_books: set[tuple[str, str]] = set()
            for keys, book in books:
                keys = place(keys)
                review = book["review"]
                if review and keys is not None and keys not in reviewed:
                    if _octets(review) > room["bytes"]:
                        # What does not fit is skipped and counted, as a book or a mark is.
                        review = None
                        counts["skipped"] += 1
                    else:
                        room["bytes"] -= _octets(review)
                        reviewed.add(keys)
                if keys is None:
                    counts["skipped"] += 1
                    continue
                from_books.add(keys)
                row = rows.get(keys)
                if row is None:
                    rows[keys] = {"title": book["title"], "author": book["author"] or "",
                                  "isbn": book["isbn"], "status": book["status"],
                                  "rating": book["rating"] if book["rating"] and
                                  0 < book["rating"] <= 5 else None,
                                  "finished_on": _day(book["finished_on"]),
                                  "added_on": _day(book["added_on"]), "review": review}
                    continue
                # Two records of one book in one file (spelt a little differently): the first
                # stands and the second fills its gaps, as local's merge row by row would.
                for field, value in (("isbn", book["isbn"]), ("status", book["status"]),
                                     ("rating", book["rating"] if book["rating"] and
                                      0 < book["rating"] <= 5 else None),
                                     ("finished_on", _day(book["finished_on"])),
                                     ("added_on", _day(book["added_on"])), ("review", review)):
                    if row[field] is None and value is not None:
                        row[field] = value
                if book["status"] == "read" and row["status"] in ("want", "reading"):
                    row["status"] = "read"
            placed = []
            for keys, mark in marks:
                keys = place(keys)
                if keys is None:
                    counts["skipped"] += 1
                    continue
                placed.append((keys, mark))
                rows.setdefault(keys, {"title": mark["title"], "author": mark["author"] or "",
                                       "isbn": None, "status": None, "rating": None,
                                       "finished_on": None, "added_on": None, "review": None})

            wrote = False
            ordered = list(rows.items())
            for at in range(0, len(ordered), _CHUNK):
                on_time(every=1)
                chunk = ordered[at:at + _CHUNK]
                for found in conn.execute(_UPSERT, {
                        "owner": owner, "source": source,
                        "title_key": [keys[0] for keys, _ in chunk],
                        "author_key": [keys[1] for keys, _ in chunk],
                        "title": [row["title"] for _, row in chunk],
                        "author": [row["author"] for _, row in chunk],
                        "search_text": [fold(f"{row['title']} {row['author']}")[:2000]
                                        for _, row in chunk],
                        **{field: [row[field] for _, row in chunk]
                           for field in ("isbn", "status", "rating", "finished_on", "added_on",
                                         "review")}}).fetchall():
                    wrote = True
                    keys = (found["title_key"], found["author_key"])
                    ids[keys] = found["entry_id"]
                    if found["inserted"]:
                        counts["books_added"] += 1
                        fresh[keys] = (found["entry_id"], found["title"], found["author"])
                    elif keys in from_books:
                        counts["books_updated"] += 1

            # Before the marks' foreign-key checks and the library match's join: numbers that
            # predate this reader's history make each of them read all of it (migration 0055).
            conn.execute("SELECT public.history_statistics_refresh()")
            new_marks, seen = [], set()
            if placed:
                existing = {(row["entry_id"], row["fingerprint"]) for row in conn.execute(
                    "SELECT entry_id, fingerprint FROM public.history_marks"
                    " WHERE owner_id = %s AND entry_id = ANY(%s)",
                    (owner, sorted({ids[keys] for keys, _ in placed}))).fetchall()}
                for keys, mark in placed:
                    on_time()
                    key = (ids[keys], fingerprint(mark["text"], mark["note"]))
                    if key in existing or key in seen:
                        continue
                    size = _octets(mark["text"], mark["note"])
                    if room["marks"] <= 0 or size > room["bytes"]:
                        counts["skipped"] += 1
                        continue
                    room["marks"] -= 1
                    room["bytes"] -= size
                    seen.add(key)
                    new_marks.append((key, mark))
            for at in range(0, len(new_marks), _CHUNK):
                on_time(every=1)
                chunk = new_marks[at:at + _CHUNK]
                added = len(conn.execute(_ADD_MARKS, {
                    "owner": owner, "source": source,
                    "entry_id": [key[0] for key, _ in chunk],
                    "fingerprint": [key[1] for key, _ in chunk],
                    "text": [mark["text"] for _, mark in chunk],
                    "note": [mark["note"] for _, mark in chunk],
                    "location": [mark["location"] for _, mark in chunk],
                    "position": [mark["position"] for _, mark in chunk],
                    "made_at": [mark["made_at"] for _, mark in chunk]}).fetchall())
                counts["highlights_added"] += added
                wrote = wrote or added > 0
            if counts["highlights_added"]:
                # And now for the marks: a page's cursor finds its mark through the unique
                # fingerprint index only once the numbers know this reader's marks (0056).
                conn.execute("SELECT public.history_statistics_refresh()")

            if match is not None:
                matched = []
                for keys, found in fresh.items():
                    if found is None or not spending.ask(keys[0]):
                        continue
                    on_time()
                    if classic := match(found[1], found[2]):
                        matched.append((found[0], classic))
                if matched:
                    conn.execute(
                        "UPDATE public.history_entries AS entry SET classic_id = found.classic_id"
                        " FROM unnest(%s::bigint[], %s::text[]) AS found(entry_id, classic_id)"
                        " WHERE entry.owner_id = %s AND entry.entry_id = found.entry_id",
                        ([entry for entry, _ in matched], [classic for _, classic in matched],
                         owner))
            if deadline is not None and time.monotonic() > deadline:
                raise HistoryFileError("too_slow")
            if wrote:
                record_event(conn, owner_id=owner, actor_kind="owner", action="history.import",
                             target_kind="history", target_id=None, result="succeeded",
                             reason_code=source)
        return counts

    # ---- the reader's copy --------------------------------------------------------------------

    def export_books(self):
        """Every entry with its marks, in the words of the reader's copy (part 9), 1,000 entries
        a transaction (keyset on ``entry_id``), so a long history is never held whole."""
        owner, after = self._owner.value, 0
        while True:
            with self._transaction() as conn:
                rows = conn.execute(
                    "SELECT entry_id, title, author, isbn, status, rating,"
                    " to_char(added_on, 'YYYY-MM-DD') AS added,"
                    " to_char(finished_on, 'YYYY-MM-DD') AS finished, review, sources"
                    " FROM public.history_entries WHERE owner_id = %s AND entry_id > %s"
                    " ORDER BY entry_id LIMIT %s", (owner, after, _EXPORT_PAGE)).fetchall()
                if not rows:
                    return
                marks: dict[int, list] = {}
                for mark in conn.execute(
                        "SELECT entry_id, text, note, location, made_at, source"
                        " FROM public.history_marks WHERE owner_id = %s AND entry_id = ANY(%s)"
                        " ORDER BY entry_id, position NULLS LAST, mark_id",
                        (owner, [row["entry_id"] for row in rows])).fetchall():
                    marks.setdefault(mark["entry_id"], []).append(
                        {"text": mark["text"], "note": mark["note"], "where": mark["location"],
                         "made": mark["made_at"], "came_from": mark["source"]})
            for row in rows:
                yield {"title": row["title"], "author": row["author"], "isbn": row["isbn"],
                       "status": row["status"], "rating": row["rating"], "added": row["added"],
                       "finished": row["finished"], "review": row["review"],
                       "came_from": list(row["sources"]),
                       "highlights": marks.get(row["entry_id"], [])}
            after = rows[-1]["entry_id"]

    def library_pages(self):
        """Every entry with its review, for the reader's list as a file (ADR 0068), 1,000 a
        transaction as in ``export_books``."""
        after = 0
        while True:
            with self._transaction() as conn:
                rows = conn.execute(
                    f"SELECT {_LIST_COLUMNS}, entry.entry_id, entry.review,"
                    " to_char(entry.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS created_on"
                    " FROM public.history_entries AS entry"
                    " WHERE entry.owner_id = %s AND entry.entry_id > %s"
                    " ORDER BY entry.entry_id LIMIT %s",
                    (self._owner.value, after, _EXPORT_PAGE)).fetchall()
            if not rows:
                return
            yield [{**_entry(row), "review": row["review"], "created_on": row["created_on"]}
                   for row in rows]
            after = rows[-1]["entry_id"]
