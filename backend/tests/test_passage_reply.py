"""The passage index in the reply inside a book (ADR 0060 sections 1 and 7, step 5), with no
database and no model: ``read_window`` (E3), ``retrieve_ask_sources``' ``semantic_limit``, and the
search a reply runs (``reply_sources``) with a stand-in lookup.

The breaks these catch:

- ``read_window`` handing back a character the read map does not hold, however the door's row is
  forged (offsets across a stretch's end, in the unread gap, past the chapter, out of order, not
  numbers, a chapter not read);
- the index's three closest windows not leading, the recent-reading windows out of today's
  order or not straight after them, the index's windows out of the door's order, a
  window counted twice, or more than ten meaning hits read;
- a lookup that fails, is slow, has no index or has nothing usable changing anything retrieval
  is given, or a "who is X?" question using the index at all;
- a lookup holding the reply past its ceiling.
"""

from __future__ import annotations

import json
import random
import sys
import time
from collections import deque
from functools import partial
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import stream_conversation
from app.llm.jev_budget import estimate_jev_input  # noqa: E402
from app.ask import retrieve_ask_sources
from app.catalog.catalog import Catalog
from app.config import Settings
from app.main import create_app
from app.read_map import GAP, read_snapshot, read_window
from app.retrieval_passages import normalize_source, passage_windows, recent_reading
from app.stream_conversation import (INDEX_HITS, INDEX_LEAD, INDEX_SEMANTIC_LIMIT,
                                     IndexLookup, reply_sources, with_index_hits)

sys.path.insert(0, str(Path(__file__).parent / "api"))
sys.path.insert(0, str(Path(__file__).parent / "ingest" / "extraction"))
from _epub import epub_ncx  # noqa: E402
from test_chapter_notes import models  # noqa: E402
from test_ingest import InlineExecutor  # noqa: E402

BOOK_ID = "book-1"


# ---- a read snapshot through the real ``read_snapshot``, over stand-in adapters -----------------

class _Catalog:
    def __init__(self, held, position):
        self.held, self.position = held, position

    def get_state(self, book_id):
        return {"bookmark": 0, "position_epoch": 0, "ingest_progress": 0}

    def get_book(self, book_id):
        return {"book_id": book_id, "incarnation": "one"}

    def get_read_position(self, book_id, *, incarnation):
        return self.position

    def get_read_map(self, book_id, *, incarnation):
        return self.held


class _Source:
    def __init__(self, texts):
        self.texts = texts

    def verified_source(self, book_id, book):
        atoms = [{"ordinal": n, "key": f"c{n}", "title": f"Part {n}", "href": f"c{n}.xhtml"}
                 for n in self.texts]
        chapters = [{"ordinal": n, "key": f"c{n}", "title": f"Part {n}", "text": text}
                    for n, text in self.texts.items()]
        return {"atoms": atoms, "atom_set_version": "v1"}, chapters


def snapshot(texts, ranges, position):
    """(chapters, held, manifest) as ``read_snapshot`` gives them for this read map."""
    held = {atom: Catalog._merged(stretches) for atom, stretches in ranges.items()}
    _point, chapters, _state, manifest, _book, held = read_snapshot(
        BOOK_ID, _Catalog(held, position), None, _Source(texts))
    return chapters, held, manifest


def sentence(chapter, number):
    return f"In part {chapter} the keeper trimmed wick {number} and watched the harbour."


def chapter_text(chapter, lines=130):
    return " ".join(sentence(chapter, n) for n in range(1, lines + 1))


TEXTS = {n: chapter_text(n) for n in (1, 2, 3, 4)}
NORMAL = {n: normalize_source(text) for n, text in TEXTS.items()}


# ---- read_window (E3) ---------------------------------------------------------------------------

def test_a_window_wholly_inside_one_read_stretch_is_cut_exactly_from_the_read_text():
    second = (4000, 6000)
    chapters, held, _manifest = snapshot(TEXTS, {1: [(0, len(NORMAL[1]))],
                                                 2: [(0, 3000), second]}, (2, 6000))
    for start, end, text in passage_windows(NORMAL[1]):
        assert read_window(chapters, held, 1, start, end) == text
    assert read_window(chapters, held, 2, 100, 2900) == NORMAL[2][100:2900]
    assert read_window(chapters, held, 2, 4100, 5900) == NORMAL[2][4100:5900]
    assert GAP in next(ch for ch in chapters if ch["ordinal"] == 2)["text"]


@pytest.mark.parametrize("atom,start,end", [
    (2, 2500, 3500),        # across the end of the first stretch
    (2, 3001, 3999),        # wholly in the unread gap
    (2, 3500, 4500),        # across the start of the second stretch
    (2, 5500, 6500),        # across the end of what is read
    (2, 6000, 7000),        # just after what is read
    (3, 0, 100),            # a chapter with nothing read
    (9, 0, 100),            # a chapter the book does not have
    (1, -5, 100), (1, 100, 100), (1, 200, 100), (1, 0, 2**40),
    (1, 0, len(NORMAL[1]) + 1), (1, len(NORMAL[1]), len(NORMAL[1]) + 50),
    (True, 0, 10), (1, 0.0, 10), (1, "0", "10"), (1, None, 10), ("1", 0, 10),
])
def test_anything_not_wholly_inside_a_read_stretch_gives_nothing(atom, start, end):
    chapters, held, _manifest = snapshot(TEXTS, {1: [(0, len(NORMAL[1]))],
                                                 2: [(0, 3000), (4000, 6000)]}, (2, 6000))
    assert read_window(chapters, held, atom, start, end) is None


def test_a_map_that_is_not_the_one_the_snapshot_joined_gives_nothing():
    chapters, held, _manifest = snapshot(TEXTS, {2: [(0, 3000), (4000, 6000)]}, (2, 6000))
    assert read_window(chapters, {2: [(4000, 6000), (0, 3000)]}, 2, 4100, 4200) is None
    assert read_window(chapters, {2: [(0, 3500), (4000, 6000)]}, 2, 4100, 4200) is None
    assert read_window(chapters, {2: [(0, 3000), (3500, 6000)]}, 2, 3600, 3700) is None
    assert read_window(chapters, {2: [(0, 3000, 1)]}, 2, 10, 20) is None
    assert read_window(chapters, {}, 2, 10, 20) is None


def test_on_random_maps_a_window_comes_back_exactly_when_every_character_of_it_is_read():
    """The property E3 stands for: for any map, text comes back only for a window inside one
    merged stretch (stretches one character apart are one, as the read map and the door say),
    and it is then exactly the chapter's text there."""
    rng = random.Random(60)
    length = len(NORMAL[2])
    for _ in range(300):
        stored = []
        for _ in range(rng.randint(1, 5)):
            a = rng.randrange(0, length - 1)
            stored.append((a, min(length, a + rng.randint(1, 3000))))
        chapters, held, _manifest = snapshot(TEXTS, {2: stored}, (2, stored[0][1]))
        merged = Catalog._merged(stored)
        windows = [(s, e) for s, e, _ in passage_windows(NORMAL[2])]
        windows += [tuple(sorted(rng.sample(range(0, length + 50), 2))) for _ in range(20)]
        for start, end in windows:
            inside = any(a <= start and end <= min(b, length) for a, b in merged)
            got = read_window(chapters, held, 2, start, end)
            assert got == (NORMAL[2][start:end] if inside and start < end else None)


# ---- semantic_limit -----------------------------------------------------------------------------

def _seeds(count):
    raw = {f"k{n}": f"Aster kept record {n} of the lighthouse beside the long northern road."
           for n in range(1, count + 1)}
    chapters = [{"chapter_key": key, "revealed_at": n} for n, key in enumerate(raw, 1)]
    hits = [(1.0, text, n, key) for n, (key, text) in enumerate(raw.items(), 1)]
    return raw, chapters, hits


def test_six_meaning_hits_are_read_unless_a_caller_asks_for_more():
    raw, chapters, hits = _seeds(12)
    common = dict(bookmark=12, chapters=chapters, read_chapter=raw.get, semantic_hits=hits,
                  atoms={}, candidate_pool=True)
    six = retrieve_ask_sources("zzz", **common)
    ten = retrieve_ask_sources("zzz", **common, semantic_limit=10)
    assert {s["chapter_key"] for s in six} == {f"k{n}" for n in range(1, 7)}
    assert {s["chapter_key"] for s in ten} == {f"k{n}" for n in range(1, 11)}
    assert retrieve_ask_sources("zzz", **common, semantic_limit=6) == six
    for wrong in (11, -1, True, 6.0, "10"):
        with pytest.raises(ValueError):
            retrieve_ask_sources("zzz", **common, semantic_limit=wrong)


def test_the_reply_asks_for_no_more_meaning_hits_than_retrieval_accepts():
    """The break it catches: ``MAX_SEMANTIC_HITS`` lowered in ``ask.py`` without the reply's
    ``INDEX_SEMANTIC_LIMIT``, so every reply with the index on raises ``ValueError`` (and falls
    back to today's search) instead of reading its index hits."""
    import app.ask as ask
    import app.stream_conversation as stream

    assert INDEX_SEMANTIC_LIMIT == ask.MAX_SEMANTIC_HITS == stream.MAX_SEMANTIC_HITS
    assert INDEX_HITS <= INDEX_SEMANTIC_LIMIT
    raw, chapters, hits = _seeds(12)
    assert len(retrieve_ask_sources("zzz", bookmark=12, chapters=chapters, read_chapter=raw.get,
                                    semantic_hits=hits, atoms={}, candidate_pool=True,
                                    semantic_limit=INDEX_SEMANTIC_LIMIT)) >= INDEX_SEMANTIC_LIMIT


def test_a_meaning_hit_past_the_bookmark_is_dropped_whatever_the_limit():
    """E4 is unchanged with ten: a hit naming a chapter not reached is never loaded or used."""
    raw, chapters, hits = _seeds(3)
    loaded = []
    forged = [(1.0, "Future evidence of the lighthouse.", 9, "future"),
              (1.0, raw["k1"], 2, "k1")]                       # read text under another chapter
    sources = retrieve_ask_sources(
        "lighthouse", bookmark=3, chapters=chapters,
        read_chapter=lambda key: loaded.append(key) or raw.get(key),
        semantic_hits=forged + hits, atoms={}, candidate_pool=True, semantic_limit=10)
    assert "future" not in loaded and all(s["ordinal"] <= 3 for s in sources)
    assert all("Future evidence" not in s["text"] for s in sources)


# ---- the reply's search with a lookup -----------------------------------------------------------

READ = {1: [(0, len(NORMAL[1]))], 2: [(0, len(NORMAL[2]))], 3: [(0, 7000)]}
POSITION = (3, 7000)


@pytest.fixture()
def spy(monkeypatch):
    """Every call ``reply_sources`` makes to retrieval, with what it was given."""
    calls = []

    def recorded(query, **kwargs):
        calls.append({"query": query, **kwargs})
        return retrieve_ask_sources(query, **kwargs)

    monkeypatch.setattr(stream_conversation, "retrieve_ask_sources", recorded)
    return calls


def search(question="What did the keeper watch over?", index=None, ranges=READ,
           position=POSITION):
    chapters, held, manifest = snapshot(TEXTS, ranges, position)

    def name_link(state, questions):
        raise AssertionError("no name link in these tests")

    return reply_sources(question, question, book_id=BOOK_ID, chapters=chapters, held=held,
                         manifest=manifest, reach=max(ch["ordinal"] for ch in chapters),
                         identities=[], permitted_text="\n".join(ch["text"] for ch in chapters),
                         name_link=name_link, index=index), chapters


def window_rows(atom, book=BOOK_ID):
    return [(book, atom, start, end) for start, end, _ in passage_windows(NORMAL[atom])]


def recent_of(chapters):
    """Today's four recent-reading windows, worked out here on their own."""
    latest, text = recent_reading(chapters)
    return [(1.0, window, latest["ordinal"], latest["key"])
            for _, _, window in reversed(deque(passage_windows(text), maxlen=4))]


def same_call(first, second):
    """Two retrieval calls given the same things (the chapter reader compared by what it reads)."""
    def plain(call):
        return {key: ([value(ch["chapter_key"]) for ch in call["chapters"]]
                      if key == "read_chapter" else value) for key, value in call.items()}
    return plain(first) == plain(second)


def test_three_index_windows_lead_then_the_recent_ones_then_the_rest_in_the_doors_order(spy):
    """The lead's decision 4: the door's closest ``INDEX_LEAD`` windows first, then the four
    recent-reading windows in today's order, then the rest of the index's, never more than ten."""
    rows = window_rows(2)[::-1] + window_rows(1)
    (core, extra, _ids, report), chapters = search(index=lambda: rows)
    [call] = spy
    recent = recent_of(chapters)
    expected = [(1.0, NORMAL[2][s:e], 2, "c2") for _b, _a, s, e in rows[:INDEX_HITS]]
    assert INDEX_LEAD == 3 and len(recent) == 4
    assert call["semantic_hits"] == expected[:3] + recent + expected[3:]
    assert len(call["semantic_hits"]) == 10 and call["semantic_limit"] == INDEX_SEMANTIC_LIMIT
    assert report == {"outcome": "used", "returned": len(rows), "added": INDEX_HITS,
                      "dropped": 0, "same": 0}
    assert len(core) + len(extra) <= stream_conversation.MAX_PASSAGES


def test_a_window_that_is_a_recent_one_is_left_out_and_never_more_than_ten_are_read(spy):
    (_core, _extra, _ids, _report), chapters = search()
    recent = recent_of(chapters)
    by_text = {text: (s, e) for s, e, text in passage_windows(NORMAL[3])}
    repeated = [(BOOK_ID, 3, *by_text[text]) for _s, text, _o, _k in recent if text in by_text]
    assert repeated                                 # the recent windows the index also has
    rows = repeated + window_rows(1) + window_rows(2)
    (_core, _extra, _ids, report), _chapters = search(index=lambda: rows)
    call = spy[-1]
    # The repeated windows were the door's closest, yet none leads: each is dropped, not moved,
    # and the recent windows keep their own order after the three that do lead.
    added = [(1.0, NORMAL[1][s:e], 1, "c1") for _b, _a, s, e in window_rows(1)[:INDEX_HITS]]
    assert call["semantic_hits"] == added[:3] + recent + added[3:]
    assert len(call["semantic_hits"]) == 10
    assert report["same"] == len(repeated) and report["added"] == INDEX_HITS
    texts = [text for _s, text, _o, _k in call["semantic_hits"]]
    assert len(set(texts)) == len(texts)


def test_forged_rows_are_dropped_and_counted_and_cut_nothing_unread(spy):
    """Rows the door could never give, as if it had: another book's, a chapter not read, the
    unread part of the chapter being read, a window across the reader's place, offsets out of
    range or not numbers. Only the one true row is used."""
    true = window_rows(1)[0]
    unread_three = [(BOOK_ID, 3, s, e) for s, e, _ in passage_windows(NORMAL[3]) if e > 7000]
    forged = [("another-book", 1, *true[2:]), *window_rows(4), *unread_three,
              (BOOK_ID, 3, 6500, 7500), (BOOK_ID, 1, -1, 10), (BOOK_ID, 1, 10, 5),
              (BOOK_ID, 1, 0, 10**9), (BOOK_ID, 99, 0, 10), (BOOK_ID, "1", 0, 10),
              (BOOK_ID, 1, None, 10), ("too", "short"), None, 7]
    (core, extra, _ids, report), chapters = search(index=lambda: forged + [true])
    [call] = spy
    assert call["semantic_hits"] == [(1.0, NORMAL[1][true[2]:true[3]], 1, "c1"),
                                     *recent_of(chapters)]
    assert report["dropped"] == len(forged) and report["added"] == 1
    unread = NORMAL[3][7000:] + NORMAL[4]
    for source in core + extra:
        assert source["text"] not in unread
        assert all(sentence(4, n) not in source["text"] for n in range(1, 131))
    later = [sentence(3, n) for n in range(1, 131) if sentence(3, n) not in NORMAL[3][:7000]]
    assert later and not [text for text in later
                          for source in core + extra if text in source["text"]]


def _boom():
    raise RuntimeError("the door is down")


def _slow():
    raise TimeoutError()


@pytest.mark.parametrize("index,outcome", [
    (lambda: None, "missing"), (lambda: [], "used"), (_boom, "failed"), (_slow, "timeout"),
    (lambda: [("another-book", 1, 0, 1000), (BOOK_ID, 4, 0, 1000)], "used"),
    (lambda: 5, "failed"),
])
def test_a_lookup_with_nothing_usable_leaves_retrieval_exactly_as_today(spy, index, outcome):
    today, _chapters = search()
    found, _chapters = search(index=index)
    assert same_call(spy[0], spy[1]) and "semantic_limit" not in spy[1]
    assert found[:3] == today[:3] and found[3]["outcome"] == outcome


def test_a_who_question_never_asks_the_index_and_is_searched_as_today(spy):
    asked = []
    today, _chapters = search("who is the keeper?")
    found, _chapters = search("who is the keeper?", index=lambda: asked.append(1) or [])
    assert asked == [] and same_call(spy[0], spy[1])
    assert found[:3] == today[:3] and found[3] == {"outcome": "skipped"}


def test_with_index_hits_adds_nothing_and_no_options_when_every_row_is_dropped():
    chapters, held, _manifest = snapshot(TEXTS, READ, POSITION)
    hits = recent_of(chapters)
    got, options, counts = with_index_hits(hits, window_rows(4), book_id=BOOK_ID,
                                           chapters=chapters, held=held)
    assert got is hits and options == {} and counts["dropped"] == len(window_rows(4))


def test_a_slow_lookup_is_left_behind_at_its_ceiling(monkeypatch):
    monkeypatch.setattr(stream_conversation, "INDEX_LOOKUP_SECONDS", 0.05)
    started = time.perf_counter()
    lookup = IndexLookup(lambda query: time.sleep(1) or [], "q")
    with pytest.raises(TimeoutError):
        lookup.rows()
    assert time.perf_counter() - started < 0.5 and lookup.elapsed_ms() >= 50
    quick = IndexLookup(lambda query: [("b", 1, 0, 1)], "q")
    assert quick.rows() == [("b", 1, 0, 1)]


# ---- the whole streamed reply, locally, with a stand-in lookup ----------------------------------

def lamp_line(chapter, number):
    return f"{('Mara', 'Corvus', 'Vex')[chapter - 1]} moved lamp {number} in part {chapter}."


@pytest.fixture()
def lamp_env(tmp_path):
    settings = Settings(_env_file=None, allow_stub=True, reader_page_context=True,
                        reader_conversation_pipeline=True, data_dir=str(tmp_path / "data"))
    app = create_app(settings, ingest_executor=InlineExecutor())
    settings.reader_conversation_jev = settings.reader_conversation_stream = True
    settings.reader_read_map = True
    epub = epub_ncx([(f"c{n}.xhtml", f"Part {n}", f"Part {n}",
                      " ".join(lamp_line(n, i) for i in range(1, 121))) for n in (1, 2, 3)],
                    title="The Lamp Book", author="Ada Writer")
    with TestClient(app) as api:
        bid = api.post("/api/books", files={"file": ("b.epub", epub,
                                                     "application/epub+zip")}).json()["book_id"]
        assert api.put(f"/api/books/{bid}/read-chapters",
                       json={"atoms": [1, 2], "read": True}).status_code == 200
        yield api, bid, app


def ask(api, bid, question="What did Corvus do?"):
    point = api.get(f"/api/books/{bid}/read-frontier").json()
    response = api.post(f"/api/books/{bid}/ask/stream",
                        json={"question": question, "read_frontier": point})
    assert response.status_code == 200, response.text
    api.delete(f"/api/books/{bid}/conversation")
    return [json.loads(row[6:]) for row in response.text.splitlines() if row.startswith("data: ")]


_real_stream = stream_conversation.stream_read_prefix


def with_lookup(monkeypatch, lookup):
    """The local route's reply, handed ``lookup`` as hosted mode hands its own (the route imports
    ``stream_read_prefix`` when it runs)."""
    monkeypatch.setattr(stream_conversation, "stream_read_prefix",
                        partial(_real_stream, passages=lookup))


def records(caplog):
    return [json.loads(r.getMessage()) for r in caplog.records
            if r.getMessage().startswith('{"event": "conversation-stream"')]


def test_a_reply_without_the_index_or_with_one_that_fails_is_the_same_reply(lamp_env, monkeypatch,
                                                                           caplog):
    api, bid, app = lamp_env
    caplog.set_level("INFO", logger="mothli.conversation")
    seen = models(app, monkeypatch, reply=lamp_line(2, 3))
    today = ask(api, bid)
    for lookup in (lambda query: None, lambda query: _boom(), lambda query: []):
        with_lookup(monkeypatch, lookup)
        ask(api, bid)
    assert len(set(seen["reply"])) == 1 and len(seen["reply"]) == 4
    checked = [json.dumps(state["passages"]) for state in seen["checked"]]
    assert len(set(checked)) == 1
    logged = records(caplog)
    assert "passage_index" not in logged[0] and "passage_index" not in logged[0]["stages_ms"]
    assert [r["passage_index"]["outcome"] for r in logged[1:]] == ["missing", "failed", "used"]
    assert all("passage_index" in r["stages_ms"] for r in logged[1:])
    assert "passage_index" not in today[-1]["answer"]["timing"]["stages_ms"]


def test_a_message_that_moves_on_is_looked_up_on_its_own_as_well_as_with_the_conversation():
    asked = {"who raised him?": [(1, 1), (2, 2)], "earlier talk\nwho raised him?": [(3, 3), (1, 1), (4, 4)]}
    assert stream_conversation.index_queries(asked.get, *asked) == [(1, 1), (3, 3), (2, 2), (4, 4)]
    assert stream_conversation.index_queries(lambda text: None, *asked) is None
    # The second search failing, or coming late, does not lose what the first one found.
    assert stream_conversation.index_queries(
        lambda text: asked[text] if text in list(asked)[:1] else _boom(), *asked) == [(1, 1), (2, 2)]
    own = []
    late = IndexLookup(lambda text: own.append((1, 1)) or time.sleep(1), "q", own)
    assert late.rows() == [(1, 1)]


def test_the_windows_that_tell_the_answer_come_first_and_unjudged_ones_keep_their_order():
    windows = [(1.0, f"text {n}", n, f"k{n}") for n in range(30)]

    def run(state, questions):
        assert (state["message"], state["conversation"]) == ("Who wrote?", "About Jane.")
        if "text 12" in state["passages"].values():
            raise RuntimeError("too slow")          # one batch of three is lost
        sure = {"text 5": .6, "text 25": .9, "text 3": .4}
        return {key: {"noul": sure.get(state["passages"][key], 0)} for key in questions}

    got = [w[2] for w in stream_conversation.most_telling(windows, "Who wrote?", "About Jane.", run)]
    assert got == [25, 5, *(n for n in range(30) if n not in (25, 5))]


def test_windows_in_a_script_of_two_byte_letters_are_judged_too():
    windows = [(1.0, f"{n} " + "я" * 1500, n, f"k{n}") for n in range(36)]
    sizes = []

    def run(state, questions):
        sizes.append(estimate_jev_input("jev", state, questions))
        return {key: {"noul": float(state["passages"][key].startswith("20 "))} for key in questions}
    got = [w[2] for w in stream_conversation.most_telling(windows, "Кто?", "", run)]
    assert got == [20, *(n for n in range(36) if n != 20)]
    assert len(sizes) == stream_conversation.TELLING_CALLS and max(sizes) < 30_000


def test_saying_one_cannot_tell_whether_he_will_is_not_foreshadowing(lamp_env, monkeypatch):
    api, bid, app = lamp_env
    models(app, monkeypatch, reply="We can’t say whether he will. Corvus will betray Mara.")
    shown = [e["text"] for e in ask(api, bid, "Will Corvus sell it?") if e["type"] == "sentence"]
    assert shown == ["We can’t say whether he will."]


def test_nothing_from_the_book_follows_a_not_yet(lamp_env, monkeypatch):
    """A true moment picked beside a question about later is a hint at its answer."""
    api, bid, app = lamp_env
    told = lamp_line(2, 3)
    models(app, monkeypatch, reply="We haven’t got there yet. " + told)
    assert [e["text"] for e in ask(api, bid, "Who sells it?") if e["type"] == "sentence"] == [
        "We haven’t got there yet."]
    models(app, monkeypatch, reply=told + " We haven’t got to the rest yet.")
    assert [e["text"] for e in ask(api, bid, "Who has it, and who sells it?") if e["type"] == "sentence"] == [
        told, "We haven’t got to the rest yet."]


def test_a_reply_with_the_index_reads_its_windows_around_the_recent_ones(lamp_env, monkeypatch,
                                                                         caplog, spy):
    api, bid, app = lamp_env
    caplog.set_level("INFO", logger="mothli.conversation")
    seen = models(app, monkeypatch, reply=lamp_line(2, 3))
    _manifest, source = app.state.worker.verified_source(bid, app.state.catalog.get_book(bid))
    first = normalize_source(source[0]["text"])
    rows = [(bid, 1, s, e) for s, e, _ in passage_windows(first)]
    assert len(rows) >= 3                           # enough to fill the three that lead
    asked = []
    with_lookup(monkeypatch, lambda query: asked.append(query) or rows)
    events = ask(api, bid)
    assert asked == [spy[-1]["query"]]              # the very text the word search is given
    hits = spy[-1]["semantic_hits"]
    recent = len(hits) - len(rows)
    index = [first[s:e] for _b, _a, s, e in rows]
    assert 1 <= recent <= 4 and {atom for _s, _t, atom, _k in hits[3:3 + recent]} == {2}
    assert [text for _s, text, _a, _k in hits[:3] + hits[3 + recent:]] == index
    assert spy[-1]["semantic_limit"] == INDEX_SEMANTIC_LIMIT
    [record] = records(caplog)
    assert record["passage_index"] == {"outcome": "used", "returned": len(rows),
                                       "added": len(rows), "dropped": 0, "same": 0}
    # The lookup's time is the server's alone: "no index yet" answers far sooner than an index
    # that embeds the question, so the reader's payload would tell them whether another reader of
    # the same file has had it built.
    assert record["stages_ms"]["passage_index"] >= 0
    assert "passage_index" not in json.dumps(events[-1]["answer"])
    assert seen["reply"] and lamp_line(3, 1) not in seen["reply"][-1]
