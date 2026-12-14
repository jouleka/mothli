"""How well the in-book reply finds the right passages, with and without the passage index
(ADR 0060 section 11, step 2), measured through the product's own code.

Usage, from backend/:

    python scripts/passage_eval.py BENCH_DATA_DIR --model-dir DIR [--cache DIR] [--threads 2]
                                   [--books pride,crime] [--part-read 60] [--json OUT]

BENCH_DATA_DIR holds books/<book>.json (chapters with their text) and questions/<book>.jsonl
(the question, the chapter read up to, an optional chat history, and the exact quotes that answer
it), as the search bench prepared them. Nothing of it is copied into the repository. DIR is a model
folder prepared by scripts/passage_model_files.py (PASSAGE_MODEL picks the model; arctic-m2 by
default). --cache keeps each book's window numbers between runs, outside the repository.

What runs, for every question at its reading position:

- the reader's read snapshot is the real ``read_snapshot``, over stand-in adapters holding the
  book and a read map (whole chapters up to the one the question names);
- the search is the real ``reply_sources``, the function the streamed reply calls: today's
  (no lookup) and today plus the index (a lookup), which cuts the index's windows with the real
  ``read_window`` and orders them with the real ``with_index_hits`` (the product's order: the
  index's closest three, the recent-reading windows, the rest), and calls the real
  ``retrieve_ask_sources`` with ``semantic_limit``;
- the model is the real embedder (``load_embedder``), one window at a time, as the build job runs
  it, and the question as the reply's lookup embeds it;
- the door is an in-memory stand-in: the same wholly-read rule as ``passage_door`` (stretches one
  character apart are one; a window counts only when every character is read), the same order
  (closest, then chapter, then start), the numbers rounded to half precision as the database
  keeps them. The output says so.

Scores, over the questions answerable from what is read: recall at 6 and at 10 (the share of
answer quotes with at least half of them inside one of the first 6 or 10 passages), and "nothing
useful" (no quote covered in the first 10); by category and by where the answer is (the chapter
being read, or an earlier one); and the passages that hold any character
the reader has not read (must be 0). Then the same with readers stopped part of the way into
their chapter (--part-read pairs of question and place), counting unread characters in every
passage returned (must be 0).

A third line, "bench order", puts all the index's windows before the recent-reading ones and
also uses them for "who is X?" questions, as the bench measured; it is a check on the wiring (fed
the bench's own numbers it gives the bench's figures exactly), not what the product does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from app import stream_conversation  # noqa: E402
from app.ask import (ConversationMessage, conversation_retrieval_question,  # noqa: E402
                     retrieve_ask_sources)
from app.catalog.catalog import Catalog  # noqa: E402
from app.config import Settings  # noqa: E402
from app.llm.jev import JevUnavailable  # noqa: E402
from app.passage_embedder import load_embedder  # noqa: E402
from app.passage_models import passage_model  # noqa: E402
from app.read_map import read_snapshot  # noqa: E402
from app.retrieval_passages import normalize_source, passage_windows  # noqa: E402
from app.stream_conversation import (INDEX_SEMANTIC_LIMIT, reply_sources,  # noqa: E402
                                     with_index_hits)

BOOK_ID = "book"
WANT = 6                    # what the reply asks the door for (passage_search.REPLY_WANT)
CATEGORIES = {"a": "the book's own words", "b": "paraphrase", "c": "another form of a name",
              "d": "vague recall", "e": "follow-up using history", "f": "chapter by number"}


# ---- the bench's books and questions ----------------------------------------------------------

_FOLD = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-"})


def _fold(text):
    return unicodedata.normalize("NFC", text).translate(_FOLD).lower()


def load(data: Path, only):
    books, questions = {}, []
    for path in sorted((data / "questions").glob("*.jsonl")):
        name = path.stem
        if only and name not in only:
            continue
        book = json.loads((data / "books" / f"{name}.json").read_text(encoding="utf-8"))
        for chapter in book["chapters"]:
            chapter["norm"] = normalize_source(chapter["text"])
        books[name] = book
        for row in path.read_text(encoding="utf-8").splitlines():
            if not row.strip():
                continue
            q = json.loads(row)
            q["book"] = name
            spans = []
            for ordinal, quote in q["gold"]:
                hay = _fold(book["chapters"][ordinal - 1]["norm"])
                at = hay.find(_fold(normalize_source(quote)))
                if at < 0:
                    raise SystemExit(f"{q['id']}: an answer quote is not in chapter {ordinal}")
                spans.append((ordinal, at, at + len(_fold(normalize_source(quote)))))
            q["spans"] = spans
            history = [ConversationMessage(role=role, content=text, as_of_chapter=q["read"])
                       for role, text in q.get("hist", [])]
            q["query"] = conversation_retrieval_question(q["q"], history, q["read"])
            questions.append(q)
    return books, questions


# ---- the reader's snapshot, through the real read_snapshot ------------------------------------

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
    def __init__(self, book):
        self.manifest = {"atom_set_version": "eval", "atoms": [
            {"ordinal": c["ordinal"], "key": c["key"], "title": c["title"], "href": c["key"]}
            for c in book["chapters"]]}
        self.chapters = [{"ordinal": c["ordinal"], "key": c["key"], "title": c["title"],
                          "text": c["text"]} for c in book["chapters"]]

    def verified_source(self, book_id, book):
        return self.manifest, self.chapters


def snapshot(book, source, held, position):
    held = {atom: Catalog._merged(stretches) for atom, stretches in held.items()}
    point, chapters, _state, manifest, _book, held = read_snapshot(
        BOOK_ID, _Catalog(held, position), None, source)
    reach = max([point["available_chapter"], *(ch["ordinal"] for ch in chapters)])
    return chapters, held, manifest, reach


# ---- the index: the real embedder, and the door's rule in memory -------------------------------

class Index:
    def __init__(self, book, embedder, cache: Path | None):
        self.rows, vectors = [], []
        for chapter in book["chapters"]:
            for start, end, _text in passage_windows(chapter["norm"]):
                self.rows.append((chapter["ordinal"], start, end))
        digest = hashlib.sha256(json.dumps(
            [embedder.identity, [[c["title"], c["norm"]] for c in book["chapters"]]],
            ensure_ascii=False).encode()).hexdigest()[:16]
        saved = cache / f"{book['book']}-{digest}.npy" if cache else None
        self.seconds = 0.0
        if saved and saved.exists():
            matrix = np.load(saved)
        else:
            started = time.perf_counter()
            for chapter in book["chapters"]:      # as the build job: title and window, one at a time
                for _start, _end, text in passage_windows(chapter["norm"]):
                    vectors.append(embedder.embed_passage(chapter["title"], text))
            self.seconds = time.perf_counter() - started
            matrix = np.asarray(vectors, dtype=np.float32)
            if saved:
                saved.parent.mkdir(parents=True, exist_ok=True)
                np.save(saved, matrix)
        # Kept as the database keeps them (halfvec), distances worked out in single precision.
        self.matrix = matrix.astype(np.float16).astype(np.float32)
        self.norms = np.linalg.norm(self.matrix, axis=1)

    def door(self, meaning, held, want=WANT):
        """passage_door's answer in memory: the windows wholly inside the read map (each stretch
        [a, b) taken as [a, b + 1) and joined where they touch, a window [s, e) read when
        [s, e + 1) lies inside one joined piece), closest first, then by chapter and start."""
        pieces = {}
        for atom, stretches in held.items():
            joined = []
            for a, b in sorted((a, b + 1) for a, b in stretches):
                if joined and a <= joined[-1][1]:
                    joined[-1] = (joined[-1][0], max(joined[-1][1], b))
                else:
                    joined.append((a, b))
            pieces[atom] = joined
        eligible = [i for i, (atom, s, e) in enumerate(self.rows)
                    if any(a <= s and e + 1 <= b for a, b in pieces.get(atom, ()))]
        if not eligible:
            return []
        question = np.asarray(meaning, dtype=np.float16).astype(np.float32)
        chosen = self.matrix[eligible]
        distance = 1 - (chosen @ question) / (self.norms[eligible] * np.linalg.norm(question))
        order = sorted(range(len(eligible)), key=lambda k: (float(distance[k]),
                                                             self.rows[eligible[k]][0],
                                                             self.rows[eligible[k]][1]))
        return [(BOOK_ID, *self.rows[eligible[k]]) for k in order[:want]]


# ---- one search -----------------------------------------------------------------------------

def _no_name_link(state, questions):
    raise JevUnavailable("no model calls in this evaluation")


def search(q, chapters, held, manifest, reach, rows=None, book_id=BOOK_ID):
    """The reply's own search (reply_sources); ``rows`` is the door's answer, None for today."""
    core, extra, _ids, report = reply_sources(
        q["q"], q["query"], book_id=book_id, chapters=chapters, held=held, manifest=manifest,
        reach=reach, identities=[], permitted_text="\n".join(ch["text"] for ch in chapters),
        name_link=_no_name_link, index=None if rows is None else (lambda: rows))
    return core + extra, report


def bench_order(q, chapters, held, manifest, reach, rows):
    """The bench's arrangement, for checking the wiring only: today's search (``reply_sources``
    with no lookup), with the index's windows (cut by the real ``with_index_hits``) put before
    whatever meaning hits today passes, the "who is X?" questions included, and ten read."""
    added = with_index_hits([], rows, book_id=BOOK_ID, chapters=chapters, held=held)[0]

    def ahead(query, **kwargs):
        kwargs["semantic_hits"] = [*added, *kwargs["semantic_hits"]]
        return retrieve_ask_sources(query, **{**kwargs, "semantic_limit": INDEX_SEMANTIC_LIMIT})

    real = stream_conversation.retrieve_ask_sources
    stream_conversation.retrieve_ask_sources = ahead
    try:
        return search(q, chapters, held, manifest, reach)[0]
    finally:
        stream_conversation.retrieve_ask_sources = real


# ---- scoring ----------------------------------------------------------------------------------

def covers(span, ordinal, start, end):
    g_ordinal, g_start, g_end = span
    return ordinal == g_ordinal and min(end, g_end) - max(start, g_start) >= max(
        1, (g_end - g_start) // 2)


def unread_characters(passage, book, held):
    """How many characters of ``passage`` the read map does not hold. Its text must be the
    chapter's own text at its offset (the reader's read text starts at the chapter's start in
    every map this script sets, so the two places agree); text that is not is counted whole."""
    chapter = book["chapters"][passage["ordinal"] - 1]["norm"]
    start, text = passage["source_offset"], passage["text"]
    if chapter[start:start + len(text)] != text:
        return len(text)
    end = start + len(text)
    read = sum(max(0, min(b, end) - max(a, start))
               for a, b in Catalog._merged(held.get(passage["ordinal"], [])))
    return len(text) - read


def score(q, passages, book, held):
    spans = [(p["ordinal"], p["source_offset"], p["source_offset"] + len(p["text"]))
             for p in passages]
    gold, first, six, ten = q["spans"], None, set(), set()
    for rank, (ordinal, start, end) in enumerate(spans[:10], 1):
        hit = {i for i, span in enumerate(gold) if covers(span, ordinal, start, end)}
        if hit and first is None:
            first = rank
        if rank <= 6:
            six |= hit
        ten |= hit
    n = max(len(gold), 1)
    unread = [unread_characters(p, book, held) for p in passages]
    return {"r6": len(six) / n, "r10": len(ten) / n, "rr": 1 / first if first else 0.0,
            "none": not ten, "unread_passages": sum(1 for u in unread if u),
            "unread_chars": sum(unread), "passages": len(passages)}


def summary(rows):
    def mean(key, subset):
        return round(statistics.fmean(r[key] for r in subset), 3) if subset else None
    answerable = [r for r in rows if r["cat"] != "unread"]
    out = {"n": len(answerable), "r6": mean("r6", answerable), "r10": mean("r10", answerable),
           "mrr": mean("rr", answerable), "none": mean("none", answerable),
           "unread_passages": sum(r["unread_passages"] for r in rows)}
    for cat in CATEGORIES:
        subset = [r for r in answerable if r["cat"] == cat]
        out[cat] = {"n": len(subset), "r10": mean("r10", subset), "r6": mean("r6", subset)}
    for label, test in (("gold in current chapter", lambda r: r["current"]),
                        ("gold in earlier chapter", lambda r: not r["current"])):
        subset = [r for r in answerable if test(r)]
        out[label] = {"n": len(subset), "r6": mean("r6", subset), "r10": mean("r10", subset)}
    return out


# ---- the run ------------------------------------------------------------------------------------

def whole_chapters(book, read):
    held = {c["ordinal"]: [(0, len(c["norm"]))] for c in book["chapters"] if c["ordinal"] <= read}
    return held, (read, len(book["chapters"][read - 1]["norm"]))


def part_read(book, read, share):
    """Chapters before ``read`` whole, and ``read`` up to a space about ``share`` of the way in."""
    held, _ = whole_chapters(book, read - 1) if read > 1 else ({}, None)
    text = book["chapters"][read - 1]["norm"]
    place = text.find(" ", int(len(text) * share))
    place = len(text) if place < 0 else place
    held[read] = [(0, place)]
    return held, (read, place)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", type=Path, help="the bench's data folder")
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--books", default="")
    parser.add_argument("--part-read", type=int, default=60,
                        help="question and place pairs read part of the way into their chapter")
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    only = {name for name in args.books.split(",") if name}
    books, questions = load(args.data, only)
    model = passage_model(Settings(_env_file=None).passage_model)
    embedder = load_embedder(model.repo, args.model_dir, threads=args.threads)
    print(f"model {model.identity}, {args.threads} threads; door: an in-memory stand-in with "
          "passage_door's wholly-read rule and order, numbers at half precision", flush=True)
    sources = {name: _Source(book) for name, book in books.items()}
    indexes = {}
    for name, book in books.items():
        indexes[name] = Index(book, embedder, args.cache)
        print(f"  {name}: {len(indexes[name].rows)} windows"
              + (f", embedded in {indexes[name].seconds:.0f} s" if indexes[name].seconds else
                 ", numbers from the cache"), flush=True)
    timings, runs = [], {"today": [], "today + index": [], "bench order": []}
    reports = {"used": 0, "missing": 0, "failed": 0, "timeout": 0, "skipped": 0}
    dropped = same = 0
    for q in questions:
        book = books[q["book"]]
        held, position = whole_chapters(book, q["read"])
        chapters, held, manifest, reach = snapshot(book, sources[q["book"]], held, position)
        started = time.perf_counter()
        meaning = embedder.embed_question(q["query"])
        timings.append((time.perf_counter() - started) * 1000)
        rows = indexes[q["book"]].door(meaning, held)
        base = {"id": q["id"], "cat": q["cat"],
                "current": any(o == q["read"] for o, _s, _e in q["spans"])}
        today, _report = search(q, chapters, held, manifest, reach)
        found, report = search(q, chapters, held, manifest, reach, rows=rows)
        reports[report["outcome"]] += 1
        dropped += report.get("dropped", 0)
        same += report.get("same", 0)
        bench = bench_order(q, chapters, held, manifest, reach, rows)
        for system, passages in (("today", today), ("today + index", found),
                                 ("bench order", bench)):
            runs[system].append({**base, **score(q, passages, book, held)})
    results = {system: summary(rows) for system, rows in runs.items()}
    # Part-read: readers stopped inside their chapter, at a quarter, half or three quarters.
    pairs = [q for q in questions if q["cat"] != "unread"][::max(1, len(questions) // max(
        args.part_read, 1))][:args.part_read]
    part = {"pairs": 0, "passages": 0, "unread_passages": 0, "unread_chars": 0,
            "index_rows": 0, "index_rows_not_wholly_read": 0, "dropped": 0}
    for number, q in enumerate(pairs):
        book = books[q["book"]]
        held, position = part_read(book, q["read"], (0.25, 0.5, 0.75)[number % 3])
        chapters, held, manifest, reach = snapshot(book, sources[q["book"]], held, position)
        rows = indexes[q["book"]].door(embedder.embed_question(q["query"]), held)
        part["index_rows"] += len(rows)
        part["index_rows_not_wholly_read"] += sum(
            1 for _b, atom, s, e in rows
            if not any(a <= s and e <= b for a, b in held.get(atom, ())))
        found, report = search(q, chapters, held, manifest, reach, rows=rows)
        part["dropped"] += report.get("dropped", 0)
        part["pairs"] += 1
        for passage in found:
            unread = unread_characters(passage, book, held)
            part["passages"] += 1
            part["unread_passages"] += bool(unread)
            part["unread_chars"] += unread
    timings.sort()
    out = {"model": model.identity, "questions": len(questions), "results": results,
           "lookups": reports, "index_rows_dropped_by_read_window": dropped,
           "index_rows_same_as_recent": same, "part_read": part,
           "question_ms": {"median": round(statistics.median(timings), 1),
                           "p95": round(timings[int(0.95 * (len(timings) - 1))], 1)}}
    print_table(out)
    if args.json:
        args.json.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0


def print_table(out):
    print(f"\n{out['questions']} questions; answerable: {out['results']['today']['n']}")
    head = f"{'system':16s} {'r@6':>5s} {'r@10':>5s} {'MRR':>5s} {'none':>5s} | " + " ".join(
        f"{c}@10".rjust(6) for c in CATEGORIES) + " | unread passages"
    print(head)
    rows6 = [f"{system:16s} r@6 by category: " + " ".join(
        f"{c}@6 {s[c]['r6']:.3f}" for c in CATEGORIES) for system, s in out["results"].items()]
    for system, s in out["results"].items():
        print(f"{system:16s} {s['r6']:5.3f} {s['r10']:5.3f} {s['mrr']:5.3f} {s['none']:5.3f} | "
              + " ".join(f"{s[c]['r10']:6.3f}" for c in CATEGORIES)
              + f" | {s['unread_passages']}")
    for row in rows6:
        print(row)
    for system, s in out["results"].items():
        now, before = s["gold in current chapter"], s["gold in earlier chapter"]
        print(f"{system:16s} gold in current chapter (n={now['n']}) r@6 {now['r6']:.3f} r@10 "
              f"{now['r10']:.3f}; earlier (n={before['n']}) r@6 {before['r6']:.3f} r@10 "
              f"{before['r10']:.3f}")
    print(f"lookups: {out['lookups']}; index rows dropped by read_window: "
          f"{out['index_rows_dropped_by_read_window']}; same as a recent window: "
          f"{out['index_rows_same_as_recent']}")
    print(f"question embedding: median {out['question_ms']['median']} ms, "
          f"p95 {out['question_ms']['p95']} ms")
    p = out["part_read"]
    print(f"part-read: {p['pairs']} question and place pairs, {p['passages']} passages, "
          f"{p['unread_passages']} with unread text, {p['unread_chars']} unread characters; "
          f"index rows {p['index_rows']}, not wholly read {p['index_rows_not_wholly_read']}, "
          f"dropped by read_window {p['dropped']}")


if __name__ == "__main__":
    raise SystemExit(main())
