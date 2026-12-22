"""The global catalog.db service (ADR 0002 D14, ADR 0007 D-A2/Inv 12).

The catalog is the ONE shared writer that is not per-book isolated, so it is owned by a single
`check_same_thread=False` connection serialized by a global lock, in WAL with `busy_timeout`. The
integer `bookmark` (and `ingest_progress`) is a MONOTONIC high-water mark made atomic IN SQL
(`UPDATE ... SET bookmark = MAX(bookmark, ?)`), so a backward update (re-reading — LIT-17) never lowers
the spoiler frontier EVEN if a second Catalog instance/process touches the file (the in-process lock
alone would lose that race — catalog-review HIGH). The bookmark is int-and-range-guarded (defense in
depth with the DAL) so a malformed/negative value can never be persisted and later fed to `view()`.

cfi semantics: the integer bookmark is THIS layer's canonical monotonic authority; `cfi` is stored as
the LATEST reported reader position (resume UX) and may move backward on a re-read — it is NOT the ADR
D-A10 "high-water CFI". The future LIT-12/13 frontier layer that derives an integer from a CFI MUST take
`max(cfi_to_bookmark(cfi), stored_bookmark)` (never lower the stored high-water) — exactly D-A10's rule.
"""
import math
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))


def _now():
    return datetime.now(timezone.utc).isoformat()


# The home conversation's spend while it belongs to no book (an empty shelf). The ledger keys every
# entry by book, and a book id is always "bk…", so this reserved id can never be one. It has a
# ledger of its own (``home_cost_ledger`` and ``home_cost_reservations``: no book to refer to) and
# is held to the same per-book ceilings, as if it were one book.
HOME_SPEND = "home"


def _spend_tables(book_id):
    """(ledger, reservations) that hold ``book_id``'s spend."""
    if book_id == HOME_SPEND:
        return "home_cost_ledger", "home_cost_reservations"
    return "cost_ledger", "cost_reservations"


def _baseline_sql():
    with open(os.path.join(_HERE, "schema", "catalog.sql"), encoding="utf-8") as f:
        return f.read()


def gathered(rows):
    """``[{series_id, name, revision, books: [{book_id, number}]}]`` from one row a book, in order."""
    series = {}
    for row in rows:
        one = series.setdefault(str(row["series_id"]), {
            "series_id": str(row["series_id"]), "name": row["name"], "revision": row["revision"], "books": []})
        one["books"].append({"book_id": str(row["book_id"]), "number": row["number"]})
    return list(series.values())


class Catalog:
    def __init__(self, db_path, schema_version_default=1):
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._schema_version_default = schema_version_default
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute("PRAGMA journal_mode = WAL")   # cross-connection durability for the one shared file
        self._conn.execute("PRAGMA foreign_keys = ON")
        with self._lock:
            self._conn.executescript(_baseline_sql())
            # Preserve notes from the preview schema, which permitted only
            # one revision per position regardless of the read ranges.
            if not any(r["name"] == "revision" and r["pk"] for r in
                       self._conn.execute("PRAGMA table_info(atlas_entries)")):
                self._conn.executescript(
                    "BEGIN IMMEDIATE; ALTER TABLE atlas_entries RENAME TO old_atlas_entries;"
                    + _baseline_sql() +
                    "INSERT INTO atlas_entries SELECT * FROM old_atlas_entries;"
                    "DROP TABLE old_atlas_entries; COMMIT;")
            columns = {r[1] for r in self._conn.execute("PRAGMA table_info(books)")}
            if "incarnation" not in columns:
                self._conn.execute("ALTER TABLE books ADD COLUMN incarnation TEXT")
            for row in self._conn.execute(
                    "SELECT book_id FROM books WHERE incarnation IS NULL OR incarnation=''"
            ).fetchall():
                self._conn.execute(
                    "UPDATE books SET incarnation=? WHERE book_id=?", (uuid.uuid4().hex, row["book_id"])
                )
            if "series_hint" not in columns:       # what the file says of its series (ADR 0065)
                self._conn.execute("ALTER TABLE books ADD COLUMN series_hint TEXT")
            state_columns = {r[1] for r in self._conn.execute("PRAGMA table_info(reading_state)")}
            if "position_epoch" not in state_columns:
                self._conn.execute(
                    "ALTER TABLE reading_state ADD COLUMN position_epoch INTEGER NOT NULL DEFAULT 0"
                )
            if "passage_refs" not in {r[1] for r in self._conn.execute("PRAGMA table_info(conversation_turns)")}:
                self._conn.execute("ALTER TABLE conversation_turns ADD COLUMN passage_refs TEXT")
            if "drew_on" not in {r[1] for r in self._conn.execute("PRAGMA table_info(conversation_turns)")}:
                self._conn.execute("ALTER TABLE conversation_turns ADD COLUMN drew_on TEXT")
            try:
                duplicates = self._conn.execute(
                    "SELECT book_id,chapter_ordinal FROM cost_ledger "
                    "WHERE phase='extraction' AND chapter_ordinal IS NOT NULL "
                    "GROUP BY book_id,chapter_ordinal HAVING COUNT(*) > 1"
                ).fetchall()
                for duplicate in duplicates:
                    rows = self._conn.execute(
                        "SELECT entry_id,model,input_tokens,output_tokens,usd FROM cost_ledger "
                        "WHERE book_id=? AND chapter_ordinal=? AND phase='extraction' ORDER BY entry_id",
                        (duplicate["book_id"], duplicate["chapter_ordinal"]),
                    ).fetchall()
                    receipts = {
                        (row["model"], row["input_tokens"], row["output_tokens"], row["usd"])
                        for row in rows
                    }
                    if len(receipts) != 1:
                        raise RuntimeError(
                            "irreconcilable duplicate extraction costs for "
                            f"{duplicate['book_id']!r} chapter {duplicate['chapter_ordinal']}"
                        )
                    self._conn.execute(
                        "DELETE FROM cost_ledger WHERE book_id=? AND chapter_ordinal=? "
                        "AND phase='extraction' AND entry_id<>?",
                        (duplicate["book_id"], duplicate["chapter_ordinal"], rows[0]["entry_id"]),
                    )
                self._conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_cost_extraction_book_chapter "
                    "ON cost_ledger(book_id,chapter_ordinal) "
                    "WHERE phase='extraction' AND chapter_ordinal IS NOT NULL"
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    @staticmethod
    def _check_int(value, what="bookmark"):
        # int-and-range guard (defense in depth): a non-int/bool/negative/oversized value must never be
        # persisted — it would later be fed to MemoryDB.view() (a leak) or fail deep in the sqlite bind.
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{what} must be an int ordinal, got {value!r}")
        if value < 0 or value >= 2 ** 63:
            raise ValueError(f"{what} must be in [0, 2**63), got {value!r}")

    # ---- shelf ------------------------------------------------------------
    def add_book(self, book_id, *, title, author=None, source=None, source_id=None,
                 file_hash=None, cover_path=None, db_path=None, schema_version=None, series_hint=None):
        """Add a book to the shelf + create its reading_state row (bookmark 0). Raises if the book_id
        already exists — a re-import yields a NEW book_id, never a duplicate (ADR D-A10)."""
        db_path = db_path or f"books/{book_id}/memory.db"
        schema_version = self._schema_version_default if schema_version is None else schema_version
        with self._lock:
            try:
                # Both INSERTs are ONE atomic unit: a failure on EITHER rolls back so we never leave an
                # orphaned shelved book with no reading_state (catalog-review HIGH).
                self._conn.execute(
                    "INSERT INTO books(book_id,title,author,source,source_id,file_hash,cover_path,"
                    "db_path,schema_version,incarnation,added_at,series_hint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (book_id, title, author, source, source_id, file_hash, cover_path, db_path,
                     schema_version, uuid.uuid4().hex, _now(),
                     json.dumps(series_hint) if series_hint else None))
                self._conn.execute("INSERT INTO reading_state(book_id) VALUES (?)", (book_id,))
                self._conn.commit()
            except sqlite3.IntegrityError as e:
                self._conn.rollback()
                raise ValueError(f"book {book_id!r} already in the catalog") from e
            except Exception:
                self._conn.rollback()
                raise

    def get_book(self, book_id):
        with self._lock:
            r = self._conn.execute("SELECT * FROM books WHERE book_id=?", (book_id,)).fetchone()
        return dict(r) if r else None

    def set_schema_version(self, book_id, schema_version):
        """Mirror a successfully opened/migrated per-book store into the recovery catalog metadata.

        A zero-row update is expected during import because memory.db is created before the shelf row.
        """
        self._check_int(schema_version, "schema_version")
        if schema_version == 0:
            raise ValueError("schema_version must be positive")
        with self._lock:
            changed = self._conn.execute(
                "UPDATE books SET schema_version=? WHERE book_id=? AND schema_version<=?",
                (schema_version, book_id, schema_version),
            )
            if changed.rowcount == 0:
                row = self._conn.execute(
                    "SELECT schema_version FROM books WHERE book_id=?",
                    (book_id,),
                ).fetchone()
                if row is not None and row["schema_version"] > schema_version:
                    self._conn.rollback()
                    raise RuntimeError("catalog schema_version is newer than the opened book store")
            self._conn.commit()

    def list_books(self):
        with self._lock:
            rows = self._conn.execute("SELECT * FROM books ORDER BY added_at, book_id").fetchall()
        return [dict(r) for r in rows]

    def shelf_progress(self):
        """How far each book on the shelf has been read, for the reader's list as a file (ADR 0068):
        ``{book_id: {counter, begun, last_read}}``, the chapter counter, whether any of it counts as
        read, and the last day (UTC) a page of it was seen read rather than marked so."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT b.book_id,COALESCE(s.bookmark,0) AS counter,COUNT(r.atom) AS begun,"
                "MAX(CASE WHEN r.source='read' THEN substr(r.updated_at,1,10) END) AS last_read "
                "FROM books b LEFT JOIN reading_state s USING(book_id) LEFT JOIN read_ranges r "
                "ON r.book_id=b.book_id AND r.incarnation=b.incarnation GROUP BY b.book_id").fetchall()
        return {row["book_id"]: {"counter": row["counter"], "begun": row["begun"] > 0,
                                 "last_read": row["last_read"]} for row in rows}

    def update_book_metadata(self, book_id, *, title, author=None):
        """Repair display metadata without replacing a book or disturbing its reading frontier."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title must be a non-empty string")
        if author is not None and not isinstance(author, str):
            raise ValueError("author must be a string or null")
        normalized_title = " ".join(title.split())[:512]
        normalized_author = " ".join(author.split())[:512] if author and author.strip() else None
        with self._lock:
            changed = self._conn.execute(
                "UPDATE books SET title=?, author=? WHERE book_id=?",
                (normalized_title, normalized_author, book_id),
            )
            if changed.rowcount == 0:
                self._conn.rollback()
                raise ValueError(f"unknown book {book_id!r}")
            self._conn.commit()

    def remove_book(self, book_id):
        """Remove the book from the catalog (children first, FK-safe). The per-book memory.db file
        deletion is the LIT-24 lifecycle's job, not the catalog's."""
        with self._lock:
            self._conn.execute("DELETE FROM cost_reservations WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM cost_ledger WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM chapter_notes WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM conversation_turns WHERE book_id=?", (book_id,))
            # Notes tied to this book can never be shown again; the others are about the reader.
            self._conn.execute("DELETE FROM recollections WHERE book_id=?", (book_id,))
            # Nor can what was said of a later volume, or at home, leaning on it.
            for table, which in (("conversation_turns", ""), ("recollections", " AND tied AND book_id IS NOT NULL")):
                self._conn.execute(f"DELETE FROM {table} WHERE EXISTS "
                                   f"(SELECT 1 FROM json_each(drew_on) WHERE key=?){which}", (book_id,))
            self._conn.execute("DELETE FROM recollection_cursors WHERE conversation=?", (book_id,))
            self._conn.execute("DELETE FROM read_ranges WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM skimmed_ranges WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM read_position WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM reading_state WHERE book_id=?", (book_id,))
            self._conn.execute("DELETE FROM books WHERE book_id=?", (book_id,))
            self._drop_empty_series()
            self._conn.commit()

    # ---- series (ADR 0065) --------------------------------------------------
    def _drop_empty_series(self):
        self._conn.execute("DELETE FROM series WHERE series_id NOT IN (SELECT series_id FROM series_books)")

    def list_series(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT series_id,name,revision,book_id,number FROM series JOIN series_books USING(series_id) "
                "ORDER BY created_at,series_id,position").fetchall()
        return gathered(rows)

    def save_series(self, series_id, *, name, books, revision):
        """Make a series (``series_id`` None) or replace one whole. ValueError when it, or one of its
        books, is not as the reader last saw it."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if series_id is None:
                series_id = uuid.uuid4().hex
                self._conn.execute("INSERT INTO series(series_id,name,created_at) VALUES(?,?,?)",
                                   (series_id, name, _now()))
            elif not self._conn.execute(
                    "UPDATE series SET name=?,revision=revision+1 WHERE series_id=? AND revision=?",
                    (name, series_id, revision)).rowcount:
                raise ValueError("series changed")
            self._conn.execute("DELETE FROM series_books WHERE series_id=?", (series_id,))
            try:
                self._conn.executemany(
                    "INSERT INTO series_books(book_id,series_id,position,number) VALUES(?,?,?,?)",
                    [(book_id, series_id, at, number) for at, (book_id, number) in enumerate(books)])
            except sqlite3.IntegrityError as exc:      # not on the shelf, or in another series
                raise ValueError("a book is not free to join") from exc
            # The reader has decided about these: what their files say is not offered again.
            self._conn.executemany("UPDATE books SET series_hint=NULL WHERE book_id=?",
                                   [(book_id,) for book_id, _number in books])
        return series_id

    def delete_series(self, series_id):
        """Take the list apart. Its books, and all that was read of them, stay as they are."""
        with self._lock, self._conn:
            return bool(self._conn.execute("DELETE FROM series WHERE series_id=?", (series_id,)).rowcount)

    def series_hints(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT book_id,series_hint FROM books WHERE series_hint IS NOT NULL").fetchall()
        return {row["book_id"]: json.loads(row["series_hint"]) for row in rows}

    def clear_series_hints(self, book_ids):
        with self._lock, self._conn:
            self._conn.executemany("UPDATE books SET series_hint=NULL WHERE book_id=?",
                                   [(book_id,) for book_id in book_ids])

    def series_links(self, book_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT entity_id,earlier_id,earlier_entity,same,atom FROM series_links WHERE book_id=?",
                (book_id,)).fetchall()
        return [{**row, "same": bool(row["same"])} for row in rows]

    def set_series_link(self, book_id, entity_id, earlier_id, earlier_entity, *, same, atom, instead=()):
        """Keep one word; ``instead``: the other ids the same entry has gone by, whose words it replaces."""
        with self._lock, self._conn:
            self._conn.executemany("DELETE FROM series_links WHERE book_id=? AND entity_id=? AND earlier_id=?",
                                   [(book_id, one, earlier_id) for one in {entity_id, *map(str, instead)}])
            if same is not None:
                self._conn.execute("INSERT INTO series_links VALUES(?,?,?,?,?,?)",
                                   (book_id, entity_id, earlier_id, earlier_entity, same, atom))

    # ---- reading state (monotonic high-water) -----------------------------
    def get_state(self, book_id):
        with self._lock:
            r = self._conn.execute(
                "SELECT bookmark,cfi,ingest_progress,position_epoch,updated_at "
                "FROM reading_state WHERE book_id=?",
                (book_id,)).fetchone()
        return dict(r) if r else None

    def set_position(self, book_id, cfi, bookmark, *, expected_epoch=0):
        """Persist the reader position. bookmark is a MONOTONIC high-water mark made atomic IN SQL
        (MAX(bookmark, ?)) so it never regresses — even if a second instance/process touches the file
        (the in-process lock alone would lose that race). cfi is the latest reported position (resume
        UX; may move backward — see the module-docstring cfi note)."""
        self._check_int(bookmark)
        self._check_int(expected_epoch, "position_epoch")
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reading_state SET bookmark = MAX(bookmark, ?), cfi = ?, updated_at = ? "
                "WHERE book_id = ? AND position_epoch = ?",
                (bookmark, cfi, _now(), book_id, expected_epoch))
            if cur.rowcount == 0:
                epoch_row = self._conn.execute(
                    "SELECT position_epoch FROM reading_state WHERE book_id=?", (book_id,)
                ).fetchone()
                self._conn.rollback()   # release the empty write tx — don't leak the WAL lock (pass-2 HIGH)
                if epoch_row is not None:
                    raise ValueError("position epoch changed; the reading position was reset")
                raise ValueError(f"unknown book {book_id!r}")
            row = self._conn.execute(
                "SELECT bookmark,cfi,ingest_progress,position_epoch "
                "FROM reading_state WHERE book_id=?", (book_id,)
            ).fetchone()
            self._conn.commit()
        return dict(row)

    def set_bookmark(self, book_id, bookmark):
        """Set the chapter counter exactly, lowering it if need be.

        Only the read map calls this: there the counter is derived from what was read, so
        "I haven't read this" can take a chapter back. Lowering never reveals anything.
        """
        self._check_int(bookmark)
        with self._lock:
            self._conn.execute("UPDATE reading_state SET bookmark=?, updated_at=? WHERE book_id=?",
                               (bookmark, _now(), book_id))
            self._conn.commit()

    def get_conversation_frontier(self, book_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT position_epoch,atom,source_offset,source_hash,cfi FROM conversation_frontier "
                "WHERE book_id=?", (book_id,)).fetchone()
        return dict(row) if row else None

    def set_conversation_frontier(self, book_id, *, epoch, atom, offset, source_hash, cfi):
        for value in (epoch, atom, offset):
            self._check_int(value, "source position")
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversation_frontier "
                "SELECT book_id,position_epoch,?,?,?,?,? FROM reading_state "
                "WHERE book_id=? AND position_epoch=? "
                "ON CONFLICT(book_id) DO UPDATE SET atom=excluded.atom, "
                "source_offset=excluded.source_offset,source_hash=excluded.source_hash, "
                "cfi=excluded.cfi,updated_at=excluded.updated_at "
                "WHERE excluded.position_epoch=conversation_frontier.position_epoch AND "
                "(excluded.atom>conversation_frontier.atom OR "
                "(excluded.atom=conversation_frontier.atom AND "
                "excluded.source_offset>conversation_frontier.source_offset))",
                (atom, offset, source_hash, cfi, _now(), book_id, epoch))
            state = self._conn.execute(
                "SELECT position_epoch FROM reading_state WHERE book_id=?", (book_id,)).fetchone()
            if state is None or state["position_epoch"] != epoch:
                self._conn.rollback()
                raise ValueError("position epoch changed; the reading position was reset")
            row = self._conn.execute(
                "SELECT position_epoch,atom,source_offset,source_hash,cfi FROM conversation_frontier "
                "WHERE book_id=?", (book_id,)).fetchone()
            self._conn.commit()
        return dict(row)

    # ---- companion memory ---------------------------------------------------
    def set_chapter_notes(self, book_id, atom, *, source_hash, version, sentences, dropped):
        self._check_int(atom, "chapter")
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO chapter_notes VALUES (?,?,?,?,?,?,?)",
                (book_id, atom, source_hash, version, json.dumps(list(sentences), ensure_ascii=False),
                 dropped, _now()))
            self._conn.commit()

    def get_chapter_notes(self, book_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT atom,source_hash,version,sentences,dropped FROM chapter_notes "
                "WHERE book_id=? ORDER BY atom", (book_id,)).fetchall()
        return [{**dict(row), "sentences": json.loads(row["sentences"])} for row in rows]

    def add_turn(self, book_id, *, incarnation, position_epoch, atom, offset, role, content,
                 reaction=False, request_id=None, drew_on=None, passage_refs=None):
        """``drew_on``: {book_id: [incarnation, read map]} as it was when the turn's prompt was built.

        (atom, offset) is where the reader was when they asked. The full read map governs
        replay, with a further pass and position check on linked exchanges.
        """
        for value in (position_epoch, atom, offset):
            self._check_int(value, "source position")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO conversation_turns(book_id,incarnation,position_epoch,atom,source_offset,"
                "role,content,reaction,request_id,created_at,drew_on,passage_refs) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (book_id, incarnation, position_epoch, atom, offset, role, content, int(bool(reaction)),
                 request_id, _now(), None if drew_on is None else json.dumps(drew_on),
                 json.dumps(passage_refs) if passage_refs else None))
            self._conn.commit()
        return cur.lastrowid

    def get_turns(self, book_id, *, incarnation, reactions=False, after=0):
        """Every stored turn of one conversation, oldest first, whether or not it may be read back.

        Nothing here decides that. The app reads turns back only through ``visible_turns`` (inside a
        book) and ``home_turns`` (across books), which do. ``after`` leaves out turns up to that id.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT turn_id,position_epoch,atom,source_offset,role,content,reaction,created_at,drew_on,passage_refs,request_id "
                "FROM conversation_turns WHERE book_id IS ? AND incarnation=? AND turn_id>?"
                + (" AND reaction=1" if reactions else "") + " ORDER BY turn_id",
                (book_id, incarnation, after)).fetchall()
        return [{**dict(row), "drew_on": None if row["drew_on"] is None else json.loads(row["drew_on"]),
                 "passage_refs": json.loads(row["passage_refs"]) if row["passage_refs"] else []}
                for row in rows]

    # ---- the read map --------------------------------------------------------
    @staticmethod
    def _merged(ranges):
        merged = []
        for start, end in sorted(ranges):
            # One character apart is the single space between the end of a page and the next.
            if merged and start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        return merged

    def add_read_range(self, book_id, *, incarnation, atom, start, end, source):
        """Add [start, end) of one chapter; ranges from the same source that touch become one."""
        for value in (atom, start, end):
            self._check_int(value, "source position")
        if end <= start:
            return
        key = (book_id, incarnation, atom, source)
        with self._lock:
            held = [(row["start_offset"], row["end_offset"]) for row in self._conn.execute(
                "SELECT start_offset,end_offset FROM read_ranges "
                "WHERE book_id=? AND incarnation=? AND atom=? AND source=?", key)]
            self._conn.execute(
                "DELETE FROM read_ranges WHERE book_id=? AND incarnation=? AND atom=? AND source=?", key)
            self._conn.executemany(
                "INSERT INTO read_ranges VALUES (?,?,?,?,?,?,?)",
                [(book_id, incarnation, atom, a, b, source, _now())
                 for a, b in self._merged([*held, (start, end)])])
            self._conn.commit()

    def get_read_map(self, book_id, *, incarnation):
        """{chapter: [(start, end), ...]} over every source, merged and in order."""
        with self._lock:
            return self._read_map(book_id, incarnation)

    def _read_map(self, book_id, incarnation):
        rows = self._conn.execute(
            "SELECT atom,start_offset,end_offset FROM read_ranges "
            "WHERE book_id=? AND incarnation=?", (book_id, incarnation)).fetchall()
        by_atom = {}
        for row in rows:
            by_atom.setdefault(row["atom"], []).append((row["start_offset"], row["end_offset"]))
        return {atom: self._merged(ranges) for atom, ranges in sorted(by_atom.items())}

    def add_skimmed_range(self, book_id, *, incarnation, atom, start, end):
        """Add [start, end) of one chapter as skimmed: seen in passing, not read."""
        for value in (atom, start, end):
            self._check_int(value, "source position")
        if end <= start:
            return
        key = (book_id, incarnation, atom)
        with self._lock:
            held = [(row["start_offset"], row["end_offset"]) for row in self._conn.execute(
                "SELECT start_offset,end_offset FROM skimmed_ranges "
                "WHERE book_id=? AND incarnation=? AND atom=?", key)]
            self._conn.execute(
                "DELETE FROM skimmed_ranges WHERE book_id=? AND incarnation=? AND atom=?", key)
            self._conn.executemany(
                "INSERT INTO skimmed_ranges VALUES (?,?,?,?,?,?)",
                [(book_id, incarnation, atom, a, b, _now()) for a, b in self._merged([*held, (start, end)])])
            self._conn.commit()

    def get_skimmed(self, book_id, *, incarnation):
        """{chapter: [(start, end), ...]} of skimmed text. Never part of the read map."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT atom,start_offset,end_offset FROM skimmed_ranges "
                "WHERE book_id=? AND incarnation=?", (book_id, incarnation)).fetchall()
        by_atom = {}
        for row in rows:
            by_atom.setdefault(row["atom"], []).append((row["start_offset"], row["end_offset"]))
        return {atom: self._merged(ranges) for atom, ranges in sorted(by_atom.items())}

    def clear_read_map(self, book_id, *, atom=None):
        """Forget what was read, and skimmed, of one chapter or of the whole book."""
        with self._lock:
            for table in ("read_ranges", "skimmed_ranges"):
                self._conn.execute(
                    f"DELETE FROM {table} WHERE book_id=?" + (" AND atom=?" if atom is not None else ""),
                    (book_id, *([atom] if atom is not None else [])))
            if atom is None:
                # The row stays: it marks the map as begun, so it is never seeded a second time.
                self._conn.execute(
                    "UPDATE read_position SET atom=0, source_offset=0, updated_at=? WHERE book_id=?",
                    (_now(), book_id))
            self._conn.commit()

    def set_read_position(self, book_id, *, incarnation, atom, offset):
        for value in (atom, offset):
            self._check_int(value, "source position")
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO read_position VALUES (?,?,?,?,?)",
                               (book_id, incarnation, atom, offset, _now()))
            self._conn.commit()

    def read_gap_seconds(self, book_id, *, incarnation):
        """Since a confirmed page, never a shelf opening, skim or bulk mark-read."""
        with self._lock:
            row = self._conn.execute(
                "SELECT unixepoch('now') - unixepoch(MAX(updated_at)) FROM read_ranges "
                "WHERE book_id=? AND incarnation=? AND source='read'",
                (book_id, incarnation)).fetchone()
        return max(0, row[0]) if row[0] is not None else None

    def get_read_position(self, book_id, *, incarnation):
        with self._lock:
            row = self._conn.execute(
                "SELECT atom,source_offset FROM read_position WHERE book_id=? AND incarnation=?",
                (book_id, incarnation)).fetchone()
        return (row["atom"], row["source_offset"]) if row else None

    def clear_turns(self, book_id):
        """Forget one conversation, and with it how far it had been looked at for recollections:
        the next turns stored may be given the ids of the ones deleted here."""
        with self._lock:
            self._conn.execute("DELETE FROM conversation_turns WHERE book_id IS ?", (book_id,))
            self._conn.execute("DELETE FROM recollection_cursors WHERE conversation=?", (book_id or "",))
            self._conn.commit()

    # ---- what Mothli remembers about the reader ---------------------------------
    def get_recollections(self):
        """Every stored note about the reader, oldest first, whether or not it may be used now.

        Nothing here decides that: ``app.recollections`` does, for a prompt and for the reader's list.
        """
        with self._lock:
            rows = self._conn.execute("SELECT * FROM recollections ORDER BY recollection_id").fetchall()
        return [{**dict(row), "tied": bool(row["tied"]),
                 "drew_on": None if row["drew_on"] is None else json.loads(row["drew_on"])} for row in rows]

    def keep_recollections(self, changes, *, cap, cursor=None):
        """Store one batch's checked notes, move the conversation's cursor and apply the cap, at once.

        A change that ``replaces`` a note takes its place; if that note is gone (the reader deleted
        it meanwhile) the change is dropped with it. ``cursor`` is (book_id or None, incarnation,
        turn_id) and never moves back. Over ``cap`` the least recently used go first, the notes
        about who the reader is (``about``, ``taste``) last. Returns how many were stored.
        """
        self._check_int(cap, "cap")
        stored = 0
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                for change in changes:
                    if change.get("replaces") is not None and self._conn.execute(
                            "DELETE FROM recollections WHERE recollection_id=?",
                            (change["replaces"],)).rowcount == 0:
                        continue
                    now = _now()
                    self._conn.execute(
                        "INSERT INTO recollections(kind,text,tied,book_id,drew_on,said,said_at,"
                        "created_at,used_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (change["kind"], change["text"], int(bool(change["tied"])), change["book_id"],
                         None if change["drew_on"] is None else json.dumps(change["drew_on"]),
                         change["said"], change["said_at"], now, now))
                    stored += 1
                if cursor is not None:
                    book_id, incarnation, turn_id = cursor
                    self._check_int(turn_id, "turn")
                    self._conn.execute(
                        "INSERT INTO recollection_cursors VALUES (?,?,?,?) "
                        "ON CONFLICT(conversation,incarnation) DO UPDATE SET "
                        "turn_id=MAX(turn_id,excluded.turn_id),updated_at=excluded.updated_at",
                        (book_id or "", incarnation, turn_id, _now()))
                self._conn.execute(
                    "DELETE FROM recollections WHERE recollection_id IN ("
                    "SELECT recollection_id FROM recollections "
                    "ORDER BY kind IN ('about','taste'), used_at, recollection_id "
                    "LIMIT MAX(0, (SELECT COUNT(*) FROM recollections) - ?))", (cap,))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return stored

    def touch_recollections(self, ids):
        """These notes were just given to a reply."""
        with self._lock:
            self._conn.executemany("UPDATE recollections SET used_at=? WHERE recollection_id=?",
                                   [(_now(), value) for value in ids])
            self._conn.commit()

    def delete_recollection(self, recollection_id):
        with self._lock:
            gone = self._conn.execute("DELETE FROM recollections WHERE recollection_id=?",
                                      (recollection_id,)).rowcount
            self._conn.commit()
        return bool(gone)

    def clear_recollections(self):
        """Forget every note, and count every message stored so far as looked at, so that nothing
        said before this moment becomes a note afterwards."""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                self._conn.execute("DELETE FROM recollections")
                self._conn.execute(
                    "INSERT INTO recollection_cursors "
                    "SELECT COALESCE(book_id,''),incarnation,MAX(turn_id),? FROM conversation_turns "
                    "WHERE incarnation IS NOT NULL GROUP BY COALESCE(book_id,''),incarnation "
                    "ON CONFLICT(conversation,incarnation) DO UPDATE SET "
                    "turn_id=MAX(turn_id,excluded.turn_id),updated_at=excluded.updated_at", (_now(),))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def get_recollection_cursor(self, book_id, *, incarnation):
        """The id of the last turn of this conversation looked at for recollections (0: none)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT turn_id FROM recollection_cursors WHERE conversation=? AND incarnation=?",
                (book_id or "", incarnation)).fetchone()
        return row["turn_id"] if row else 0

    def atlas_entries(self, book_id, window, edit=None, *, check_only=False):
        """Read or replace an overlay under the same position and pass check."""
        from app.atlas import visible_entries

        scope = (book_id, window.incarnation, window.epoch)
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE" if edit else "BEGIN")
            state = self._conn.execute(
                "SELECT bookmark FROM reading_state JOIN books USING(book_id) "
                "WHERE book_id=? AND incarnation=? AND position_epoch=?", scope).fetchone()
            if not state or state["bookmark"] < window.through:
                raise ValueError("reading pass changed")
            if window.mapped:
                window.verify(self._read_map(book_id, window.incarnation))
            if check_only:
                return
            position = (window.atom, window.offset)
            rows = self._conn.execute(
                "SELECT first_id,second_id,atom,source_offset,revision,ranges,fields FROM atlas_entries "
                "WHERE book_id=? AND incarnation=? AND position_epoch=? "
                "AND (atom,source_offset)<=(?,?)",
                (*scope, *position))
            decoded = ({**row, "ranges": json.loads(row["ranges"]),
                        "fields": json.loads(row["fields"])} for row in rows)
            visible, write = visible_entries(decoded, window, edit)
            if write:
                first, second, revision, fields, replaced = write
                key = (*scope, first, second)
                if replaced:
                    self._conn.executemany(
                        "DELETE FROM atlas_entries WHERE book_id=? AND incarnation=? "
                        "AND position_epoch=? AND first_id=? AND second_id=? "
                        "AND atom=? AND source_offset=? AND revision=?",
                        [(*key, *version) for version in replaced])
                self._conn.execute(
                    "INSERT INTO atlas_entries VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (*key, *position, revision, json.dumps(window.held), json.dumps(fields)))
            return visible

    def reset_position(self, book_id, *, expected_epoch):
        """Start a new reading pass without deleting memory or ingest receipts.

        The epoch change makes every delayed position report from the previous pass stale.
        """
        self._check_int(expected_epoch, "position_epoch")
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reading_state SET bookmark=0, cfi=NULL, "
                "position_epoch=position_epoch+1, updated_at=? "
                "WHERE book_id=? AND position_epoch=? AND position_epoch < ?",
                (_now(), book_id, expected_epoch, 2**63 - 1),
            )
            if cur.rowcount == 0:
                epoch_row = self._conn.execute(
                    "SELECT position_epoch FROM reading_state WHERE book_id=?", (book_id,)
                ).fetchone()
                self._conn.rollback()
                if epoch_row is None:
                    raise ValueError(f"unknown book {book_id!r}")
                if epoch_row["position_epoch"] >= 2**63 - 1:
                    raise ValueError("position epoch is exhausted")
                raise ValueError("position epoch changed; the reading position was reset")
            self._conn.execute("DELETE FROM conversation_frontier WHERE book_id=?", (book_id,))
            row = self._conn.execute(
                "SELECT bookmark,cfi,ingest_progress,position_epoch "
                "FROM reading_state WHERE book_id=?", (book_id,)
            ).fetchone()
            self._conn.commit()
        return dict(row)

    def set_ingest_progress(self, book_id, n):
        """Highest chapter ordinal ingested — monotonic max IN SQL (a re-driven/older write can't move
        it back, cross-instance-safe)."""
        self._check_int(n, "ingest_progress")
        with self._lock:
            cur = self._conn.execute(
                "UPDATE reading_state SET ingest_progress = MAX(ingest_progress, ?), updated_at = ? "
                "WHERE book_id = ?", (n, _now(), book_id))
            if cur.rowcount == 0:
                self._conn.rollback()   # release the empty write tx — don't leak the WAL lock (pass-2 HIGH)
                raise ValueError(f"unknown book {book_id!r}")
            self._conn.commit()

    def finalize_ingest(self, book_id, n, *, cost=None, incarnation=None):
        """Idempotently reconcile one committed memory chapter into the catalog.

        Cost insertion and monotonic progress advancement share one ``BEGIN IMMEDIATE`` transaction.
        Retrying a durable memory completion receipt therefore repairs either catalog crash window
        without duplicating the successful extraction cost.
        """
        self._check_int(n, "ingest_progress")
        if cost is not None:
            self._check_cost_value(cost.get("input_tokens", 0), "input_tokens")
            self._check_cost_value(cost.get("output_tokens", 0), "output_tokens")
            usd = cost.get("usd", 0.0)
            self._check_usd(usd)
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                if incarnation is not None:
                    current = self._conn.execute(
                        "SELECT 1 FROM books WHERE book_id=? AND incarnation=?", (book_id, incarnation)
                    ).fetchone()
                    if current is None:
                        raise ValueError(f"stale catalog incarnation for book {book_id!r}")
                if cost is not None:
                    self._conn.execute(
                        "INSERT INTO cost_ledger(book_id,chapter_ordinal,phase,model,input_tokens,"
                        "output_tokens,usd,at) VALUES (?,?, 'extraction',?,?,?,?,?) "
                        "ON CONFLICT(book_id,chapter_ordinal) WHERE phase='extraction' "
                        "AND chapter_ordinal IS NOT NULL DO UPDATE SET model=excluded.model, "
                        "input_tokens=excluded.input_tokens, output_tokens=excluded.output_tokens, "
                        "usd=excluded.usd",
                        (book_id, n, cost.get("model"), cost.get("input_tokens", 0),
                         cost.get("output_tokens", 0), cost.get("usd", 0.0), _now()))
                    # Every successful chunk for this chapter is aggregated into the one durable
                    # receipt above. Remove its now-reconciled reservations in this same transaction.
                    self._conn.execute(
                        "DELETE FROM cost_reservations WHERE book_id=? AND chapter_ordinal=? "
                        "AND phase='extraction'", (book_id, n)
                    )
                cur = self._conn.execute(
                    "UPDATE reading_state SET ingest_progress = MAX(ingest_progress, ?), updated_at = ? "
                    "WHERE book_id = ?", (n, _now(), book_id))
                if cur.rowcount == 0:
                    raise ValueError(f"unknown book {book_id!r}")
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def high_water(self, book_id):
        """The persisted monotonic bookmark (the ceiling the route-layer scrubber clamps to; ADR D-A10)."""
        st = self.get_state(book_id)
        return st["bookmark"] if st else None

    # ---- cost ledger ------------------------------------------------------
    def record_cost(self, book_id, *, phase, model, input_tokens=0, output_tokens=0, usd=0.0,
                    chapter_ordinal=None):
        # usd must be numeric: SQLite affinity would otherwise store a stringified usd as TEXT and SUM()
        # would silently drop it -> under-counted spend (feeds LIT-21 ceilings). Fail loud instead.
        self._check_cost_value(input_tokens, "input_tokens")
        self._check_cost_value(output_tokens, "output_tokens")
        self._check_usd(usd)
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO cost_ledger(book_id,chapter_ordinal,phase,model,input_tokens,"
                    "output_tokens,usd,at) VALUES (?,?,?,?,?,?,?,?)",
                    (book_id, chapter_ordinal, phase, model, input_tokens, output_tokens, usd, _now()))
                self._conn.commit()
            except sqlite3.IntegrityError as e:                 # FK: unknown book — match add_book's contract
                self._conn.rollback()
                raise ValueError(f"unknown book {book_id!r}") from e

    @staticmethod
    def _check_cost_value(value, what):
        if (not isinstance(value, int) or isinstance(value, bool) or value < 0
                or value >= 2 ** 63):
            raise ValueError(f"{what} must be a non-negative SQLite int, got {value!r}")

    @staticmethod
    def _check_usd(value, what="usd"):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < 0):
            raise ValueError(f"{what} must be a finite non-negative number, got {value!r}")

    def reserve_cost(self, book_id, *, phase, model, input_tokens, output_tokens, usd,
                     max_input_tokens, max_output_tokens, max_usd, chapter_ordinal=None,
                     expected_reading_scope=None, max_preparation_usd=None):
        """Atomically reserve a worst-case completion against per-book ceilings.

        Ledger usage and every outstanding reservation participate in the same ``BEGIN IMMEDIATE``
        check, so concurrent calls cannot each observe the same remaining budget. Reservations are
        durable and fail closed across a crash until settled or explicitly reconciled.
        """
        for value, what in ((input_tokens, "input_tokens"), (output_tokens, "output_tokens"),
                            (max_input_tokens, "max_input_tokens"),
                            (max_output_tokens, "max_output_tokens")):
            self._check_cost_value(value, what)
        self._check_usd(usd)
        self._check_usd(max_usd, "max_usd")
        if max_preparation_usd is not None:
            self._check_usd(max_preparation_usd, "max_preparation_usd")
        reservation_id = uuid.uuid4().hex
        ledger_table, held_table = _spend_tables(book_id)
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                if (book_id != HOME_SPEND and
                        self._conn.execute("SELECT 1 FROM books WHERE book_id=?", (book_id,)).fetchone() is None):
                    raise ValueError(f"unknown book {book_id!r}")
                if expected_reading_scope is not None:
                    current = self._conn.execute(
                        "SELECT b.incarnation,s.position_epoch,s.bookmark,s.ingest_progress "
                        "FROM books b JOIN reading_state s USING(book_id) WHERE b.book_id=?", (book_id,)
                    ).fetchone()
                    incarnation, epoch, frontier = expected_reading_scope
                    if (current is None or current[0] != incarnation or current[1] != epoch
                            or current[2] != frontier or current[3] < frontier):
                        raise RuntimeError("reader preparation scope is no longer current")
                if max_preparation_usd is not None:
                    if not phase.startswith("reader-prepare:"):
                        raise ValueError("preparation reservations require their own phase")
                    spent = self._conn.execute(
                        "SELECT COALESCE(SUM(usd),0) FROM cost_ledger WHERE book_id=? "
                        "AND phase LIKE 'reader-prepare:%'", (book_id,)
                    ).fetchone()[0]
                    reserved = self._conn.execute(
                        "SELECT COALESCE(SUM(reserved_usd),0) FROM cost_reservations WHERE book_id=? "
                        "AND phase LIKE 'reader-prepare:%'", (book_id,)
                    ).fetchone()[0]
                    if spent + reserved + usd > max_preparation_usd:
                        raise RuntimeError("reader preparation cost ceiling reached")
                ledger = self._conn.execute(
                    "SELECT COALESCE(SUM(input_tokens),0),COALESCE(SUM(output_tokens),0),"
                    f"COALESCE(SUM(usd),0.0) FROM {ledger_table} WHERE book_id=?", (book_id,)
                ).fetchone()
                pending = self._conn.execute(
                    "SELECT COALESCE(SUM(reserved_input_tokens),0),"
                    "COALESCE(SUM(reserved_output_tokens),0),COALESCE(SUM(reserved_usd),0.0) "
                    f"FROM {held_table} WHERE book_id=?", (book_id,)
                ).fetchone()
                projected = (ledger[0] + pending[0] + input_tokens,
                             ledger[1] + pending[1] + output_tokens,
                             ledger[2] + pending[2] + usd)
                limits = (max_input_tokens, max_output_tokens, max_usd)
                names = ("input-token", "output-token", "USD")
                for name, value, limit in zip(names, projected, limits):
                    if value > limit:
                        raise RuntimeError(
                            f"book {name} cost ceiling reached ({value:g} projected > {limit:g})"
                        )
                self._conn.execute(
                    f"INSERT INTO {held_table}(reservation_id,book_id,chapter_ordinal,phase,model,"
                    "reserved_input_tokens,reserved_output_tokens,reserved_usd,at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (reservation_id, book_id, chapter_ordinal, phase, model, input_tokens,
                     output_tokens, usd, _now()),
                )
                self._conn.commit()
                return reservation_id
            except Exception:
                self._conn.rollback()
                raise

    def note_reservation_actual(self, book_id, reservation_id, *, input_tokens, output_tokens, usd, model=None,
                                cache_read_tokens=None, cache_write_tokens=None):
        """Replace a reservation's estimate with known actual usage while keeping it durable.

        The cache split is accepted for the hosted ledger's sake (migration 0043) and not kept
        locally."""
        self._check_cost_value(input_tokens, "input_tokens")
        self._check_cost_value(output_tokens, "output_tokens")
        self._check_usd(usd)
        if model is not None and (not isinstance(model, str) or not model):
            raise ValueError("actual billing model must be a nonempty string")
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE {_spend_tables(book_id)[1]} SET reserved_input_tokens=?,reserved_output_tokens=?,"
                "reserved_usd=?,actual_input_tokens=?,actual_output_tokens=?,actual_usd=?,model=COALESCE(?,model) "
                "WHERE reservation_id=? AND book_id=?",
                (input_tokens, output_tokens, usd, input_tokens, output_tokens, usd, model,
                 reservation_id, book_id),
            )
            if cur.rowcount != 1:
                self._conn.rollback()
                raise ValueError(f"unknown cost reservation {reservation_id!r}")
            self._conn.commit()

    def settle_cost(self, book_id, reservation_id, *, phase=None):
        """Move one completed/abandoned reservation into the ledger exactly once."""
        ledger_table, held_table = _spend_tables(book_id)
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                row = self._conn.execute(
                    f"SELECT * FROM {held_table} WHERE reservation_id=? AND book_id=?",
                    (reservation_id, book_id),
                ).fetchone()
                if row is None:
                    raise ValueError(f"unknown cost reservation {reservation_id!r}")
                self._conn.execute(
                    f"INSERT INTO {ledger_table}(book_id,chapter_ordinal,phase,model,input_tokens,"
                    "output_tokens,usd,at) VALUES (?,?,?,?,?,?,?,?)",
                    (book_id, row["chapter_ordinal"], phase or row["phase"], row["model"],
                     row["reserved_input_tokens"], row["reserved_output_tokens"],
                     row["reserved_usd"], _now()),
                )
                self._conn.execute(f"DELETE FROM {held_table} WHERE reservation_id=?",
                                   (reservation_id,))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def discard_cost_reservation(self, book_id, reservation_id):
        """Delete a proven-zero reservation: the provider reported zero usage, or refused the call
        outright (a 4xx) before doing any work. Never for a failure whose spend is unknown."""
        with self._lock:
            cur = self._conn.execute(
                f"DELETE FROM {_spend_tables(book_id)[1]} WHERE reservation_id=? AND book_id=?",
                (reservation_id, book_id),
            )
            if cur.rowcount != 1:
                self._conn.rollback()
                raise ValueError(f"unknown cost reservation {reservation_id!r}")
            self._conn.commit()

    def _delete_reservations_locked(self, book_id, reservation_ids):
        for reservation_id in reservation_ids:
            cur = self._conn.execute(
                "DELETE FROM cost_reservations WHERE reservation_id=? AND book_id=?",
                (reservation_id, book_id),
            )
            if cur.rowcount != 1:
                raise ValueError(f"unknown cost reservation {reservation_id!r}")

    def get_cost_reservations(self, book_id):
        with self._lock:
            rows = self._conn.execute(
                "SELECT reservation_id,chapter_ordinal,phase,model,reserved_input_tokens,"
                "reserved_output_tokens,reserved_usd,actual_input_tokens,actual_output_tokens,"
                f"actual_usd,at FROM {_spend_tables(book_id)[1]} WHERE book_id=? ORDER BY at,reservation_id",
                (book_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def cost_reservation_ids(self, book_id, *, phase=None, chapter_ordinal=None):
        clauses, params = ["book_id=?"], [book_id]
        if phase is not None:
            clauses.append("phase=?")
            params.append(phase)
        if chapter_ordinal is not None:
            clauses.append("chapter_ordinal=?")
            params.append(chapter_ordinal)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT reservation_id FROM {_spend_tables(book_id)[1]} WHERE " + " AND ".join(clauses)
                + " ORDER BY at,reservation_id", params
            ).fetchall()
        return [row[0] for row in rows]

    def total_cost(self, book_id):
        with self._lock:
            r = self._conn.execute(f"SELECT COALESCE(SUM(usd), 0.0) FROM {_spend_tables(book_id)[0]} "
                                   "WHERE book_id=?", (book_id,)).fetchone()
        return r[0]

    def get_costs(self, book_id):
        """All cost-ledger entries for a book (insertion order), for cost display / LIT-21 ceilings."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT chapter_ordinal, phase, model, input_tokens, output_tokens, usd, at "
                f"FROM {_spend_tables(book_id)[0]} WHERE book_id=? ORDER BY entry_id", (book_id,)).fetchall()
        return [dict(r) for r in rows]

    def close(self):
        with self._lock:
            self._conn.close()
