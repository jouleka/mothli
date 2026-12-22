"""A reader's history from other reading apps: the books they have read or mean to read, and the
highlights and notes they made there.

It is brought in from files the reader exported themselves (a Goodreads or StoryGraph library, a
Kindle clippings file, a Libby export) and read on this server (``app.history_files``), which
keeps what it found and not the file. Nothing here is a book: a title in this list is a record
that the reader knows the book, with an offer to add it when the free library has it. Imported highlights are kept beside the title rather than among Mothli's own marks,
because those are pinned to a place in a book's text and these are not.

Importing is repeatable: the same file brought in twice adds nothing, and a second source for a
book already listed fills in what is missing rather than making a second row."""
import hashlib
import os
import re
import sqlite3
import threading
from collections import Counter
from datetime import UTC, datetime
from difflib import SequenceMatcher

from app.classics import author_key, fold, title_key

STATUSES = ("read", "reading", "want", "abandoned")
MAX_ENTRIES = 50_000
# The other spellings of one title's author a record is compared with, and the free-library lookups
# made for one title, in one import: a file of one title by thousands of authors ("Poems") would
# otherwise compare each with all before it.
NEAR_AUTHORS = 8
# Comparisons of spellings in one import: past them, a record names its entry by the same keys
# only. A reader's own files come nowhere near; one made to compare is cut short.
NEAR_TRIES = 20_000
_SAME_AUTHOR = 0.84
MAX_HIGHLIGHTS = 300_000
# A page of a title's marks (ADR 0059 addendum, 2026-12-10) ends with a cursor: "1.", which versions
# it, and the id of the page's last mark, its fingerprint. Clients treat it as opaque. Both modes
# check it with this pattern before any query.
MARKS_CURSOR = r"^1\.[0-9a-f]{32}$"
MARKS_PAGE, MAX_MARKS_PAGE = 50, 100


def marks_next(marks, more) -> str | None:
    """The cursor after a page of marks, or None when no mark follows it."""
    return f"1.{marks[-1]['id']}" if more else None


def cursor_mark(after) -> str | None:
    """The fingerprint a cursor names, or None for one that is not a cursor."""
    return after[2:] if isinstance(after, str) and re.fullmatch(MARKS_CURSOR, after) else None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    match_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    isbn TEXT,
    status TEXT,
    rating REAL,
    finished_on TEXT,
    added_on TEXT,
    review TEXT,
    sources TEXT NOT NULL DEFAULT '',
    classic_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS highlights (
    id INTEGER PRIMARY KEY,
    entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    note TEXT,
    location TEXT,
    position REAL,
    made_at TEXT,
    source TEXT NOT NULL,
    UNIQUE (entry_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS highlights_by_entry ON highlights (entry_id, position, id);
"""
def match_key(title, author):
    return f"{title_key(title)}|{author_key(author)}"


class Spending:
    """What one import may spend on near spellings, across all its batches: comparisons of an
    author with the other spellings of its title (``NEAR_TRIES``), and free-library lookups for
    one title (``NEAR_AUTHORS``)."""

    def __init__(self) -> None:
        self.tries = NEAR_TRIES
        self.asked: Counter = Counter()

    def try_once(self) -> bool:
        self.tries -= 1
        return self.tries >= 0

    def ask(self, title_part: str) -> bool:
        self.asked[title_part] += 1
        return self.asked[title_part] <= NEAR_AUTHORS


def near_author(surname: str, other: str) -> bool:
    """The same surname spelt a little differently (Dostoevsky, Dostoyevsky). Lengths alone rule
    most pairs out, as ``SequenceMatcher.real_quick_ratio`` would, before the full comparison."""
    if 2 * min(len(surname), len(other)) < _SAME_AUTHOR * (len(surname) + len(other)):
        return False
    return SequenceMatcher(None, surname, other).ratio() >= _SAME_AUTHOR


class ReadingHistory:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        if "own_book_id" not in {row["name"] for row in self._conn.execute("PRAGMA table_info(entries)")}:
            self._conn.execute("ALTER TABLE entries ADD COLUMN own_book_id TEXT")
        self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    # ---- bringing things in -------------------------------------------------------------------

    def _entry_for(self, title, author, source, now, counts):
        key = match_key(title, author)
        if key.startswith("|"):
            return None
        row = self._conn.execute("SELECT * FROM entries WHERE match_key = ?", (key,)).fetchone()
        if row is not None:
            return row
        # the same book with the author spelt a little differently (Dostoevsky, Dostoyevsky)
        book, _, surname = key.partition("|")
        # the first few keys for this title: "title|" up to, not including, "title}" (the character
        # after "|"). All of them would compare each record of a one-title file ("Poems") with
        # every one before it.
        spending = counts["spending"]
        same_title = self._conn.execute(
            "SELECT * FROM entries WHERE match_key >= ? AND match_key < ? LIMIT ?",
            (f"{book}|", f"{book}}}", NEAR_AUTHORS)).fetchall() if surname and spending.tries > 0 else ()
        for near in same_title:
            other = near["match_key"].rpartition("|")[2]
            if not spending.try_once():
                break
            if other and near_author(surname, other):
                return near
        if counts["held"] >= MAX_ENTRIES:
            counts["skipped"] += 1
            return None
        counts["held"] += 1
        self._conn.execute(
            "INSERT INTO entries (match_key, title, author, sources, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, title.strip(), (author or "").strip(), source, now))
        counts["books_added"] += 1
        counts["fresh"].add(key)
        return self._conn.execute("SELECT * FROM entries WHERE match_key = ?", (key,)).fetchone()

    def import_batch(self, source, books, highlights, *, match=None, spending=None):
        """Merge one batch. ``match(title, author)`` names the free-library book for a new title;
        one ``Spending`` passed to each batch of an import bounds its near spellings."""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        counts = {"books_added": 0, "books_updated": 0, "highlights_added": 0, "skipped": 0, "fresh": set()}
        with self._lock, self._conn:
            # Counted once, then kept up as entries are added: a count per new entry grows with them.
            counts["held"] = self._conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            counts["spending"] = spending or Spending()
            for book in books:
                row = self._entry_for(book["title"], book.get("author"), source, now, counts)
                if row is None:
                    continue
                changes = {}
                # a fact the reader recorded elsewhere fills a gap; it does not overwrite what is here
                for field in ("isbn", "status", "rating", "finished_on", "added_on", "review"):
                    value = book.get(field)
                    if value not in (None, "") and row[field] in (None, ""):
                        changes[field] = value
                # "read" outranks a wish-list entry for the same book from another app
                if book.get("status") == "read" and row["status"] in ("want", "reading"):
                    changes["status"] = "read"
                sources = [name for name in row["sources"].split(",") if name]
                if source not in sources:
                    changes["sources"] = ",".join([*sources, source])
                if changes:
                    assignments = ", ".join(f"{field} = ?" for field in changes)
                    self._conn.execute(f"UPDATE entries SET {assignments} WHERE id = ?", (*changes.values(), row["id"]))
                    if row["match_key"] not in counts["fresh"]:
                        counts["books_updated"] += 1
            total = self._conn.execute("SELECT COUNT(*) FROM highlights").fetchone()[0]
            for mark in highlights:
                row = self._entry_for(mark["title"], mark.get("author"), source, now, counts)
                if row is None:
                    continue
                if total >= MAX_HIGHLIGHTS:
                    counts["skipped"] += 1
                    continue
                text, note = (mark.get("text") or "").strip(), (mark.get("note") or "").strip() or None
                fingerprint = hashlib.sha256(f"{fold(text)}\x00{fold(note or '')}".encode()).hexdigest()[:32]
                added = self._conn.execute(
                    "INSERT OR IGNORE INTO highlights (entry_id, fingerprint, text, note, location, position, made_at, source)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["id"], fingerprint, text, note, mark.get("location"), mark.get("position"),
                     mark.get("made_at"), source)).rowcount
                counts["highlights_added"] += added
                total += added
                sources = [name for name in row["sources"].split(",") if name]
                if source not in sources:
                    self._conn.execute("UPDATE entries SET sources = ? WHERE id = ?", (",".join([*sources, source]), row["id"]))
            if match is not None:
                for key in sorted(counts["fresh"]):
                    if not counts["spending"].ask(key.partition("|")[0]):
                        continue
                    row = self._conn.execute(
                        "SELECT id, title, author FROM entries WHERE match_key = ?", (key,)).fetchone()
                    found = match(row["title"], row["author"])
                    if found:
                        self._conn.execute("UPDATE entries SET classic_id = ? WHERE id = ?", (found, row["id"]))
        del counts["fresh"], counts["held"], counts["spending"]
        return counts

    # ---- reading it back ----------------------------------------------------------------------

    @staticmethod
    def _public(row):
        entry = {key: row[key] for key in ("id", "title", "author", "status", "rating", "finished_on", "added_on", "classic_id", "isbn")}
        entry["sources"] = [name for name in row["sources"].split(",") if name]
        entry["own_book_id"] = row["own_book_id"]
        entry["highlights"] = row["highlight_count"]
        entry["has_review"] = bool(row["review"])
        return entry

    def summary(self):
        with self._lock:
            by_status = dict(self._conn.execute("SELECT COALESCE(status, ''), COUNT(*) FROM entries GROUP BY 1").fetchall())
            books = sum(by_status.values())
            highlights = self._conn.execute("SELECT COUNT(*) FROM highlights").fetchone()[0]
            marked = self._conn.execute("SELECT COUNT(DISTINCT entry_id) FROM highlights").fetchone()[0]
            free = self._conn.execute("SELECT COUNT(*) FROM entries WHERE classic_id IS NOT NULL").fetchone()[0]
        return {"books": books, "highlights": highlights, "with_highlights": marked, "free": free,
                "by_status": {status: by_status.get(status, 0) for status in STATUSES}}

    def list(self, *, status=None, query="", only=None, offset=0, limit=60):
        where, values = [], []
        if status in STATUSES:
            where.append("e.status = ?")
            values.append(status)
        if only == "highlights":
            where.append("EXISTS (SELECT 1 FROM highlights h WHERE h.entry_id = e.id)")
        elif only == "free":
            where.append("e.classic_id IS NOT NULL")
        words = fold(query).split()[:6]
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        # The read view heads each year a book was finished in, so those years must each be one
        # run and the undated ones come last together; elsewhere, the newest of either day first.
        order = ("e.finished_on DESC NULLS LAST, e.added_on DESC NULLS LAST, e.id DESC"
                 if status == "read" else "COALESCE(e.finished_on, e.added_on, '') DESC, e.id DESC")
        sql = (f"SELECT e.*, (SELECT COUNT(*) FROM highlights h WHERE h.entry_id = e.id) AS highlight_count "
               f"FROM entries e {clause} ORDER BY {order}")
        with self._lock:
            rows = self._conn.execute(sql, values).fetchall()
        if words:
            rows = [row for row in rows if all(word in fold(f"{row['title']} {row['author']}") for word in words)]
        return len(rows), [self._public(row) for row in rows[offset:offset + limit]]

    def _found(self, entry_id):
        return self._conn.execute(
            "SELECT e.*, (SELECT COUNT(*) FROM highlights h WHERE h.entry_id = e.id) AS highlight_count"
            " FROM entries e WHERE e.id = ?", (entry_id,)).fetchone()

    def entry(self, entry_id):
        """One entry as the list gives it, or None."""
        with self._lock:
            row = self._found(entry_id)
        return None if row is None else self._public(row)

    def detail(self, entry_id, marks_limit=None):
        """One entry with its review and every mark; with ``marks_limit``, its first page of marks
        and ``marks_next`` instead, the marks' ids their fingerprints."""
        with self._lock:
            row = self._found(entry_id)
            if row is None:
                return None
            if marks_limit is not None:
                marks, more = self._marks_after(entry_id, None, marks_limit)
                return {**self._public(row), "review": row["review"], "marks": marks,
                        "marks_next": marks_next(marks, more)}
            marks = self._conn.execute(
                "SELECT id, text, note, location, made_at, source FROM highlights WHERE entry_id = ?"
                " ORDER BY position IS NULL, position, id", (entry_id,)).fetchall()
        return {**self._public(row), "review": row["review"],
                "marks": [dict(mark) for mark in marks]}

    def marks(self, entry_id, after, limit):
        """The page of a title's marks after the cursor ``after``, as ``{marks, next}``, or None when
        the title is gone or the cursor names no mark of it."""
        fingerprint = cursor_mark(after)
        with self._lock:
            anchor = fingerprint and self._conn.execute(
                "SELECT position, id FROM highlights WHERE entry_id = ? AND fingerprint = ?",
                (entry_id, fingerprint)).fetchone()
            if not anchor:
                return None
            marks, more = self._marks_after(entry_id, anchor, limit)
        return {"marks": marks, "next": marks_next(marks, more)}

    def _marks_after(self, entry_id, anchor, limit):
        """At most ``limit`` marks after ``anchor`` (``(position, id)``, None for the start) in the
        detail's order, and whether more follow. Keyset, never OFFSET, over ``highlights_by_entry``:
        the placed marks, then, when they run short, the unplaced ones; at most limit + 1 rows."""
        # Named through ``h``: a bare ``id`` in ORDER BY would be the fingerprint the page calls id.
        columns = "SELECT h.fingerprint AS id, h.text, h.note, h.location, h.made_at, h.source FROM highlights h"
        rows = []
        if anchor is None or anchor["position"] is not None:
            after, values = ("", ()) if anchor is None else (
                " AND (h.position, h.id) > (?, ?)", (anchor["position"], anchor["id"]))
            rows = self._conn.execute(
                f"{columns} WHERE h.entry_id = ? AND h.position IS NOT NULL{after}"
                " ORDER BY h.position, h.id LIMIT ?", (entry_id, *values, limit + 1)).fetchall()
        if len(rows) <= limit:
            after, values = ("", ()) if anchor is None or anchor["position"] is not None else (
                " AND h.id > ?", (anchor["id"],))
            rows += self._conn.execute(
                f"{columns} WHERE h.entry_id = ? AND h.position IS NULL{after} ORDER BY h.id LIMIT ?",
                (entry_id, *values, limit + 1 - len(rows))).fetchall()
        return [dict(row) for row in rows[:limit]], len(rows) > limit

    def library_pages(self):
        """Every entry with its review, for the reader's list as a file (ADR 0068)."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM entries ORDER BY id").fetchall()
        yield [{**dict(row), "created_on": row["created_at"][:10]} for row in rows]

    def glimpse(self):
        """One passage the reader once marked, picked at random: something of theirs to greet them with."""
        with self._lock:
            row = self._conn.execute(
                "SELECT h.text, e.id AS entry_id, e.title, e.author FROM highlights h JOIN entries e ON e.id = h.entry_id"
                " WHERE LENGTH(h.text) BETWEEN 40 AND 360 ORDER BY RANDOM() LIMIT 1").fetchone()
        return dict(row) if row else None

    def set_own_copy(self, entry_id, book_id):
        """Records that a book on the shelf is the reader's copy of this title."""
        with self._lock, self._conn:
            return self._conn.execute("UPDATE entries SET own_book_id = ? WHERE id = ?", (book_id, entry_id)).rowcount

    def forget(self, entry_id=None):
        """Remove one title with its highlights, or everything that was imported."""
        with self._lock, self._conn:
            if entry_id is None:
                self._conn.execute("DELETE FROM highlights")
                return self._conn.execute("DELETE FROM entries").rowcount
            return self._conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,)).rowcount
