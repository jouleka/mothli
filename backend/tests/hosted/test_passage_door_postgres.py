"""The passage index's door and shelf (ADR 0060 sections 1 to 3, migration 0060), on real
PostgreSQL with pgvector, through the tenant role.

The safety rule: the door hands a reader only windows of their own live books that lie wholly
inside their read map, and windows not read in full take no part in the ranking, so nothing
outside the read map can change which windows are proposed. Every test here would fail if that
were broken. Rows are seeded directly (the index is built by the worker, tested elsewhere); the
meanings are four numbers, chosen by hand.
"""

from __future__ import annotations

import random
import uuid

import psycopg
import pytest
from psycopg import sql

from app.catalog.catalog import Catalog
from app.hosted.companion.passage_search import PassageIndexDoor, passage_hits
from app.hosted.tenant.models import OwnerId
from app.retrieval_passages import PASSAGE_INDEX_VERSION, passage_windows
from tests.hosted import test_tenant_postgres as tenant_gate

pytestmark = pytest.mark.postgres

admin_dsn = tenant_gate.admin_dsn
database = tenant_gate.database
tenant_dsn = tenant_gate.tenant_dsn

MODEL = "test-model:0123456789abcdef"
FILE, SPLIT = "a" * 64, "b" * 64
DOOR = "passage_door(uuid[],text,text,halfvec,integer)"
SHELF = "passage_shelf(uuid[],text,text)"

# One chapter's windows, as a 4,000-character chapter is cut: [0,1500) [1250,2750) [2500,4000).
W1, W2, W3 = (0, 1500), (1250, 2750), (2500, 4000)
CLOSE, MIDDLE, FAR = [1, 0, 0, 0], [0.8, 0.6, 0, 0], [0, 1, 0, 0]


def _reader(conn) -> uuid.UUID:
    owner = uuid.uuid4()
    conn.execute("INSERT INTO users (id, display_name) VALUES (%s, 'Reader')", (owner,))
    return owner


def _book(conn, owner, *, file=FILE, split=SPLIT, deleted=False) -> tuple[uuid.UUID, uuid.UUID]:
    book, incarnation = uuid.uuid4(), uuid.uuid4()
    conn.execute(
        "INSERT INTO books (owner_id, id, incarnation, title, schema_version, source_kind,"
        " file_hash, split_hash, deleted_at) VALUES (%s, %s, %s, 'A book', 1, 'upload', %s, %s,"
        " CASE WHEN %s THEN now() END)",
        (owner, book, incarnation, file, split, deleted))
    return book, incarnation


def _notes(conn) -> uuid.UUID:
    return conn.execute("SELECT account_id FROM notes_account").fetchone()[0]


def _set(conn, *, file=FILE, split=SPLIT, windows=PASSAGE_INDEX_VERSION, model=MODEL,
         dimensions=4, ready=True, failed=False) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO passage_sets (owner_id, file_hash, split_hash, windows, model, dimensions,"
        " ready_at, failed_at) VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END,"
        " CASE WHEN %s THEN now() END) RETURNING id",
        (_notes(conn), file, split, windows, model, dimensions, ready, failed)).fetchone()[0]


def _chapter(conn, set_id, atom, rows, *, length=4000) -> None:
    notes = _notes(conn)
    conn.execute("INSERT INTO passage_chapters (owner_id, set_id, atom, length)"
                 " VALUES (%s, %s, %s, %s)", (notes, set_id, atom, length))
    for (start, end), meaning in rows:
        conn.execute("INSERT INTO passages (owner_id, set_id, atom, start_offset, end_offset,"
                     " meaning) VALUES (%s, %s, %s, %s, %s, %s::halfvec)",
                     (notes, set_id, atom, start, end, str(list(meaning))))


def _read(conn, owner, book, incarnation, atom, start, end, source="read") -> None:
    conn.execute("INSERT INTO read_ranges (owner_id, book_id, book_incarnation, atom,"
                 " start_offset, end_offset, source) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 (owner, book, incarnation, atom, start, end, source))


def _door(dsn, owner, books, meaning=CLOSE, *, want=60, windows=PASSAGE_INDEX_VERSION,
          model=MODEL):
    with psycopg.connect(dsn) as conn, conn.transaction():
        if owner is not None:
            conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return [tuple(row) for row in conn.execute(
            "SELECT book_id, atom, start_offset, end_offset FROM passage_door(%s::uuid[], %s,"
            " %s, %s::halfvec, %s)",
            (None if books is None else list(books), windows, model, str(list(meaning)),
             want)).fetchall()]


def _shelf(dsn, owner, books, *, windows=PASSAGE_INDEX_VERSION, model=MODEL):
    with psycopg.connect(dsn) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.owner_id', %s, true)", (str(owner),))
        return [tuple(row) for row in conn.execute(
            "SELECT book_id, atom, length FROM passage_shelf(%s::uuid[], %s, %s)",
            (None if books is None else list(books), windows, model)).fetchall()]


@pytest.fixture()
def shelf(database):
    """Reader A with one book of the file, a ready set of chapter 1 (three windows, the third
    the closest to the question) and chapter 2 (one window)."""
    with psycopg.connect(database) as conn:
        owner = _reader(conn)
        book, incarnation = _book(conn, owner)
        set_id = _set(conn)
        _chapter(conn, set_id, 1, [(W1, FAR), (W2, MIDDLE), (W3, CLOSE)])
        _chapter(conn, set_id, 2, [((0, 900), MIDDLE)], length=900)
    return {"owner": owner, "book": book, "incarnation": incarnation, "set": set_id}


def test_only_windows_read_in_full_come_back_even_when_an_unread_one_matches_best(
        database, tenant_dsn, shelf) -> None:
    """The break it catches: the best-matching window returned though its end is unread, or a
    window that straddles the edge of a read stretch proposed because most of it is read."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 0, 2750)           # W1 and W2 in full; W3 half read
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W2), (book, 1, *W1)]
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM read_ranges")
        _read(conn, owner, book, inc, 1, 0, 2749)           # one character short of W2's end
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W1)]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 2749, 4000)        # now W3 and W2 are read too
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W3), (book, 1, *W2), (book, 1, *W1)]


def test_the_read_map_is_merged_as_the_companion_merges_it(database, tenant_dsn, shelf) -> None:
    """The break it catches: two stretches one character apart (the space between two pages)
    not counted as one, so a read window is never offered; or a real gap bridged."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 0, 700)
        _read(conn, owner, book, inc, 1, 701, 1500, source="told")  # one character apart
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W1)]
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM read_ranges WHERE source = 'told'")
        _read(conn, owner, book, inc, 1, 702, 1500, source="import")  # two apart: a gap
    assert _door(tenant_dsn, owner, [book]) == []


def test_a_stretch_or_window_at_the_largest_offset_does_not_overflow(
        database, tenant_dsn, shelf) -> None:
    """The break it catches: ``end + 1`` taken in INTEGER, so a stored stretch (or a window)
    ending at 2^31 - 1 raises "integer out of range" and every question on the book falls back;
    or a fix that clamps the end and so counts the last character as read when it is not."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    top = 2**31 - 1
    with psycopg.connect(database) as conn:
        _chapter(conn, shelf["set"], 3, [((top - 1500, top), CLOSE), ((0, 1500), FAR)],
                 length=top)
        _read(conn, owner, book, inc, 3, 0, top)
    assert _door(tenant_dsn, owner, [book]) == [(book, 3, top - 1500, top), (book, 3, 0, 1500)]
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE read_ranges SET end_offset=%s WHERE atom=3", (top - 1,))
    assert _door(tenant_dsn, owner, [book]) == [(book, 3, 0, 1500)]
    with psycopg.connect(database) as conn:           # two stretches one character apart, at the top
        conn.execute("UPDATE read_ranges SET end_offset=%s WHERE atom=3", (top - 1000,))
        _read(conn, owner, book, inc, 3, top - 999, top, source="told")
    assert _door(tenant_dsn, owner, [book]) == [(book, 3, top - 1500, top), (book, 3, 0, 1500)]


def test_a_part_read_chapter_gives_its_read_windows_and_skimmed_pages_count_for_nothing(
        database, tenant_dsn, shelf) -> None:
    """The break it catches: a chapter treated as all or nothing, or skimmed pages counted."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 2, 0, 900)
        _read(conn, owner, book, inc, 1, 1250, 2750)
        conn.execute("INSERT INTO skimmed_ranges (owner_id, book_id, book_incarnation, atom,"
                     " start_offset, end_offset) VALUES (%s, %s, %s, 1, 0, 4000)",
                     (owner, book, inc))
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W2), (book, 2, 0, 900)]


def test_an_empty_read_map_another_readers_book_or_a_removed_book_gives_nothing(
        database, tenant_dsn, shelf) -> None:
    """The break it catches: windows handed out with nothing read, a reader reaching another
    reader's book by its id (or their read map), or a removed book still served."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    assert _door(tenant_dsn, owner, [book]) == []
    assert _door(tenant_dsn, owner, None) == []
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 0, 4000)
        other = _reader(conn)
        theirs, their_inc = _book(conn, other)                 # the same file, nothing read
        gone, gone_inc = _book(conn, owner, deleted=True)
        _read(conn, owner, gone, gone_inc, 1, 0, 4000)
    assert _door(tenant_dsn, other, [book]) == []              # A's book, by its id
    assert _door(tenant_dsn, other, [theirs]) == []            # their copy: they read nothing
    assert _door(tenant_dsn, other, None) == []
    assert _door(tenant_dsn, owner, [gone]) == []
    assert _shelf(tenant_dsn, other, [book]) == []
    assert _shelf(tenant_dsn, owner, [gone]) == []
    with psycopg.connect(database) as conn:
        _read(conn, other, theirs, their_inc, 1, 0, 1500)
    assert _door(tenant_dsn, other, None) == [(theirs, 1, *W1)]  # their own map, not A's
    assert len(_door(tenant_dsn, owner, [book])) == 3


def test_no_owner_setting_or_the_notes_account_gets_nothing(database, tenant_dsn, shelf) -> None:
    """The break it catches: the door answering a session with no reader, or the reserved
    account that owns the index."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 0, 4000)
        notes = _notes(conn)
        mine, mine_inc = _book(conn, notes)
        _read(conn, notes, mine, mine_inc, 1, 0, 4000)
    assert _door(tenant_dsn, None, [book]) == []
    assert _door(tenant_dsn, notes, None) == []
    assert _shelf(tenant_dsn, notes, None) == []


def test_a_wrong_model_window_version_split_or_question_size_finds_nothing(
        database, tenant_dsn, shelf) -> None:
    """The break it catches: another model's numbers compared with this one's, windows cut
    another way, a copy split another way given this split's offsets, or a question of another
    size (an error or a wrong ranking)."""
    owner, book, inc = shelf["owner"], shelf["book"], shelf["incarnation"]
    with psycopg.connect(database) as conn:
        _read(conn, owner, book, inc, 1, 0, 4000)
        split, split_inc = _book(conn, owner, split="c" * 64)   # same file, split another way
        _read(conn, owner, split, split_inc, 1, 0, 4000)
    assert _door(tenant_dsn, owner, [book], model="test-model:fedcba9876543210") == []
    assert _door(tenant_dsn, owner, [book], windows="full-source-v2") == []
    assert _door(tenant_dsn, owner, [split]) == []
    assert _door(tenant_dsn, owner, [book], [1, 0, 0]) == []
    assert _shelf(tenant_dsn, owner, [split]) == []
    assert len(_door(tenant_dsn, owner, [book])) == 3


def test_a_set_still_building_serves_only_its_finished_chapters_and_a_failed_set_nothing(
        database, tenant_dsn) -> None:
    """The break it catches (the lead's decision 7): a chapter being written seen half-written
    (some windows, or windows before its row); a failed set still served; or a building set's
    finished chapters withheld until the whole book is in."""
    with psycopg.connect(database) as conn:
        owner = _reader(conn)
        book, inc = _book(conn, owner)
        set_id = _set(conn, ready=False)
        _chapter(conn, set_id, 1, [(W1, CLOSE)])
        _read(conn, owner, book, inc, 1, 0, 4000)
        _read(conn, owner, book, inc, 2, 0, 4000)
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W1)]
    assert _shelf(tenant_dsn, owner, [book]) == [(book, 1, 4000)]
    with psycopg.connect(database) as writer:                    # chapter 2, not committed yet
        _chapter(writer, set_id, 2, [(W1, CLOSE), (W2, CLOSE)])
        assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W1)]
        assert _shelf(tenant_dsn, owner, [book]) == [(book, 1, 4000)]
    assert _door(tenant_dsn, owner, [book]) == [(book, 1, *W1), (book, 2, *W1), (book, 2, *W2)]
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET failed_at = now() WHERE id = %s", (set_id,))
    assert _door(tenant_dsn, owner, [book]) == []
    assert _shelf(tenant_dsn, owner, [book]) == []
    # A long chapter stored in part (its first batches committed, its row not yet in, as a run
    # that stopped mid-chapter leaves it): served to nobody, though read in full and closest.
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE passage_sets SET failed_at = NULL WHERE id = %s", (set_id,))
        _read(conn, owner, book, inc, 3, 0, 4000)
        for start, end in (W1, W2):
            conn.execute("INSERT INTO passages (owner_id, set_id, atom, start_offset,"
                         " end_offset, meaning) VALUES (%s, %s, 3, %s, %s, '[1,0,0,0]')",
                         (_notes(conn), set_id, start, end))
    assert _door(tenant_dsn, owner, [book], want=60) == [
        (book, 1, *W1), (book, 2, *W1), (book, 2, *W2)]
    assert _door(tenant_dsn, owner, None) == _door(tenant_dsn, owner, [book])
    assert [row[1] for row in _shelf(tenant_dsn, owner, [book])] == [1, 2]
    with psycopg.connect(database) as conn:                 # its last batch, with its row
        _chapter(conn, set_id, 3, [(W3, CLOSE)])
    assert {row[1:] for row in _door(tenant_dsn, owner, [book])} >= {(3, *W1), (3, *W3)}
    assert [row[1] for row in _shelf(tenant_dsn, owner, [book])] == [1, 2, 3]


def test_the_shelf_lists_the_finished_chapters_of_the_readers_books(
        database, tenant_dsn, shelf) -> None:
    owner, book = shelf["owner"], shelf["book"]
    with psycopg.connect(database) as conn:
        other_book, _ = _book(conn, owner, file="d" * 64)     # no set for this file
    assert _shelf(tenant_dsn, owner, [book]) == [(book, 1, 4000), (book, 2, 900)]
    assert _shelf(tenant_dsn, owner, None) == [(book, 1, 4000), (book, 2, 900)]
    assert _shelf(tenant_dsn, owner, [other_book]) == []
    assert _shelf(tenant_dsn, owner, [book], model="test-model:fedcba9876543210") == []


def test_the_door_answers_at_most_sixty_and_never_a_negative_count(
        database, tenant_dsn) -> None:
    with psycopg.connect(database) as conn:
        owner = _reader(conn)
        book, inc = _book(conn, owner)
        set_id = _set(conn)
        for atom in range(1, 31):
            _chapter(conn, set_id, atom, [(W1, CLOSE), (W2, FAR), (W3, MIDDLE)])
            _read(conn, owner, book, inc, atom, 0, 4000)
    assert len(_door(tenant_dsn, owner, [book], want=1000)) == 60
    assert len(_door(tenant_dsn, owner, [book], want=5)) == 5
    assert _door(tenant_dsn, owner, [book], want=-3) == []


def test_the_tenant_role_executes_the_two_functions_and_reads_no_index_table(
        database, tenant_dsn, admin_dsn, shelf) -> None:
    """The break it catches: a reader's session reading shared index rows directly, or any
    role given the functions without the role script's grant (PUBLIC)."""
    with psycopg.connect(tenant_dsn) as conn:
        for table in ("passage_sets", "passage_chapters", "passages"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(sql.SQL("SELECT 1 FROM {}").format(sql.Identifier(table)))
    bare = f"passage_bare_{uuid.uuid4().hex}"
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(bare)))
    try:
        with psycopg.connect(database) as conn:
            for function in (DOOR, SHELF):
                assert conn.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE')",
                                    (bare, function)).fetchone()[0] is False
            definers = conn.execute(
                "SELECT p.oid::regprocedure::text, p.prosecdef, p.provolatile, p.proconfig"
                " FROM pg_proc AS p WHERE p.proname IN ('passage_door', 'passage_shelf')"
                " ORDER BY 1").fetchall()
        assert [row[0] for row in definers] == [DOOR, SHELF]
        assert all(row[1] and row[2] == "s" and row[3] == [
            "search_path=pg_catalog, public, pg_temp"] for row in definers)
    finally:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(bare)))


def test_on_random_read_maps_the_door_equals_the_python_merge_and_unread_windows_change_nothing(
        database, tenant_dsn) -> None:
    """The property test of ADR 0060 section 11.3. On random read maps over two chapters cut
    by the real window cutter: the door's windows are exactly those the companion's own merge
    (``Catalog._merged``) says are read in full; deleting every window not read in full leaves
    the answer and its order unchanged (unread text cannot move the ranking); and an unread
    window made the closest match of all is never returned."""
    chapter = " ".join(f"word{i % 97}" for i in range(1000))        # about 6,800 characters
    cut = [(start, end) for start, end, _text in passage_windows(chapter)]
    length = len(chapter)
    generator = random.Random(60)
    for _ in range(25):
        with psycopg.connect(database) as conn:
            owner = _reader(conn)
            file = f"{generator.getrandbits(256):064x}"
            book, inc = _book(conn, owner, file=file)
            set_id = _set(conn, file=file)
            question = [generator.uniform(-1, 1) for _ in range(4)]
            maps = {}
            for atom in (1, 2):
                stretches = []
                for _ in range(generator.randint(0, 4)):
                    start = generator.randrange(0, length - 1)
                    end = min(length, start + generator.randint(1, 3000))
                    source = generator.choice(["read", "told", "import"])
                    stretches.append((start, end, source))
                for start, end, source in stretches:
                    try:
                        with conn.transaction():
                            _read(conn, owner, book, inc, atom, start, end, source)
                    except psycopg.errors.UniqueViolation:
                        pass
                rows = conn.execute("SELECT start_offset, end_offset FROM read_ranges WHERE"
                                    " owner_id = %s AND atom = %s", (owner, atom)).fetchall()
                maps[atom] = Catalog._merged([tuple(row) for row in rows])
                meanings = [[generator.uniform(-1, 1) for _ in range(4)] for _ in cut]
                unread = [window for window in cut
                          if not any(a <= window[0] and window[1] <= b for a, b in maps[atom])]
                for index, window in enumerate(cut):
                    if window in unread[:1]:
                        meanings[index] = question                 # the closest of all
                _chapter(conn, set_id, atom, list(zip(cut, meanings, strict=True)),
                         length=length)
        expected = {(book, atom, start, end) for atom in (1, 2) for start, end in cut
                    if any(a <= start and end <= b for a, b in maps[atom])}
        answer = _door(tenant_dsn, owner, [book], question)
        assert set(answer) == expected and len(answer) == len(expected)
        with psycopg.connect(database) as conn:
            for atom in (1, 2):
                for start, end in cut:
                    if (book, atom, start, end) not in expected:
                        conn.execute("DELETE FROM passages WHERE set_id = %s AND atom = %s AND"
                                     " start_offset = %s", (set_id, atom, start))
        assert _door(tenant_dsn, owner, [book], question) == answer


class _Embedder:
    identity = MODEL
    dimensions = 4

    def __init__(self):
        self.asked = []

    def embed_question(self, question):
        self.asked.append(question)
        return tuple(CLOSE)


class _Settings:
    passage_model = "Snowflake/snowflake-arctic-embed-m-v2.0"


def test_passage_hits_tells_no_index_from_no_hits_and_answers_positions_only(
        database, tenant_dsn, shelf, monkeypatch) -> None:
    """The seam step 5 calls. The break it catches: a reply that cannot tell "this book has no
    index yet" from "nothing read matched", the model asked when there is no index, or text in
    the answer."""
    import app.hosted.companion.passage_search as search

    monkeypatch.setattr(search, "passage_model",
                        lambda key: type("M", (), {"identity": MODEL})())
    owner, book, inc = OwnerId(shelf["owner"]), shelf["book"], shelf["incarnation"]
    embedder = _Embedder()
    with psycopg.connect(database) as conn:
        other_book, _ = _book(conn, shelf["owner"], file="e" * 64)
    assert passage_hits(tenant_dsn, owner, [str(other_book)], "who?", 6,
                        settings=_Settings(), embedder=embedder) is None
    assert embedder.asked == []                                  # no index: nothing embedded
    assert passage_hits(tenant_dsn, owner, [str(book)], "who?", 6, settings=_Settings(),
                        embedder=embedder) == []                 # index, nothing read
    with psycopg.connect(database) as conn:
        _read(conn, shelf["owner"], book, inc, 1, 0, 2750)
    assert passage_hits(tenant_dsn, owner, [str(book)], "who?", 1, settings=_Settings(),
                        embedder=embedder) == [(str(book), 1, *W2)]
    assert passage_hits(tenant_dsn, owner, None, "who?", 6, settings=_Settings(),
                        embedder=embedder) == [(str(book), 1, *W2), (str(book), 1, *W1)]
    assert PassageIndexDoor(tenant_dsn, owner).finished_chapters(
        None, windows=PASSAGE_INDEX_VERSION, model=MODEL) == {str(book): {1: 4000, 2: 900}}
