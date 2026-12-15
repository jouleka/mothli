"""Story memory's cost levers, compared on real books with real models: what each costs and what
it lets through.

Builds story memory chapter by chapter, in order, through the app's own ``ChapterExtraction``,
once per arm, each arm in its own book of one temporary library (nothing existing is read or
written). Every call is reserved, priced and settled by the app's own code; the run's ledger is
that library's. Then two quality measurements, both with the app's own review function:

1. an audit of each arm's final notes: one independent full review of every chapter's final
   extraction by today's review model (the client's large tier), trimming off, every batch
   reviewed; how many fields it flags is the rate of unsupported statements the arm lets
   through (for ``today`` it is the reviewer agreeing with itself);
2. planted mistakes: altered copies of the ``today`` arm's cleared extractions (an event from at
   least three chapters later, an event's participant swapped, a negated state or event, a
   relationship between two characters with none), each reviewed by today's review model and by
   gpt-6-luna; whether the planted field was flagged, and each reviewer's false alarms on the
   unaltered extractions.

The script is not in the production image. Run it by hand in a one-off container of the image,
with the script mounted into it and the app's environment (its writer key; Flex lane by default):

  python story_memory_eval.py --epub pride=/data/pride.epub --chapters 10 --out sm.json

Locally: ``--env-file ../.env`` for the keys, or ``--stub`` for the offline stub (no spending,
wiring only: the stub reviewer clears everything and its token counts are made up).

Arms: today (current models, regenerate on a rejection), trim (current models, trimming on),
cheap-extract (gpt-6-luna extraction), cheap-review (gpt-6-luna review), cheap-both; the three
cheap arms trim. ``--max-usd`` (default 5) is a hard stop: before every paid call the money spent
so far across the whole run, read from the run's ledger, plus that call's reservation is checked
against it, and the run stops cleanly, writing what it has, once the cap would be passed.

``--flex-wait N`` lets a call Flex has no room for wait up to N seconds for it, as
``FLEX_WAIT_SECONDS`` does for the hosted worker (default 0: full price at once).

The printed table holds no book text. The JSON file (``--out``) holds each arm's final extracted
notes per chapter, the altered notes of the planted mistakes and the reviewers' claim texts, any
of which can quote the book: keep it as private as the book. The run's spending is recorded only
in its own temporary library's ledger, deleted when the run ends (its totals are in the JSON
file), never in the deployment's.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import sys
import tempfile
import zipfile
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from pathlib import Path
from statistics import mean, median
from time import perf_counter

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.config import Settings  # noqa: E402
from app.cost import budgeted_completion  # noqa: E402
from app.ingest.chapter_extraction import ChapterExtraction, _empty_extraction  # noqa: E402
from app.ingest.extraction.validation import (  # noqa: E402
    ExtractionVerdict,
    _validate_field_evidence,
    grounding_fields,
    review_extraction,
)
from app.llm.client import FLEX_WAIT_MAX_SECONDS, with_models  # noqa: E402

CHEAP = "gpt-6-luna"
ARMS = {
    "today": {},
    "trim": {"story_memory_trim_flagged": True},
    "cheap-extract": {"story_memory_extraction_model": CHEAP, "story_memory_trim_flagged": True},
    "cheap-review": {"story_memory_review_model": CHEAP, "story_memory_trim_flagged": True},
    "cheap-both": {"story_memory_extraction_model": CHEAP, "story_memory_review_model": CHEAP,
                   "story_memory_trim_flagged": True},
}
STORY_PURPOSES = ("extraction", "extraction-review", "embedding")
AUDIT, PLANTED = "eval-audit", "eval-planted"
KINDS = ("future-event", "swapped-participant", "negation", "invented-relationship")


class RunBudgetReached(Exception):
    """The next call would pass ``--max-usd``. Not a ``RuntimeError``: the app turns those into
    a cost ceiling of its own, and the run must stop, not count a failed chapter."""


class RunLedger:
    """The library's catalog as the pipeline sees it: unchanged, except that every reservation
    is first checked against the run's cap and every call is recorded with its purpose, model,
    tokens (with the cached part, which the local ledger does not keep) and price."""

    def __init__(self, catalog, max_usd):
        self._catalog, self.max_usd = catalog, max_usd
        self.calls, self.stopped = {}, None

    def __getattr__(self, name):
        return getattr(self._catalog, name)

    def spent(self):
        """Settled spend plus every open reservation, from the ledger itself."""
        total = 0.0
        for book in self._catalog.list_books():
            total += sum(row["usd"] for row in self._catalog.get_costs(book["book_id"]))
            total += sum(row["reserved_usd"]
                         for row in self._catalog.get_cost_reservations(book["book_id"]))
        return total

    def reserve_cost(self, book_id, *, phase, model, input_tokens, output_tokens, usd, **rest):
        spent = self.spent()
        if self.stopped or spent + usd > self.max_usd:
            self.stopped = self.stopped or (
                f"the next call (${usd:.4f} reserved) would pass --max-usd ${self.max_usd} "
                f"(${spent:.4f} spent)")
            raise RunBudgetReached(self.stopped)
        reservation = self._catalog.reserve_cost(
            book_id, phase=phase, model=model, input_tokens=input_tokens,
            output_tokens=output_tokens, usd=usd, **rest)
        self.calls[reservation] = {"book_id": book_id, "chapter": rest.get("chapter_ordinal"),
                                   "purpose": phase, "model": model, "in": input_tokens,
                                   "cached": 0, "out": output_tokens, "usd": usd,
                                   "answered": False}
        return reservation

    def note_reservation_actual(self, book_id, reservation_id, *, input_tokens, output_tokens,
                                usd, cache_read_tokens=None, cache_write_tokens=None, **rest):
        self._catalog.note_reservation_actual(
            book_id, reservation_id, input_tokens=input_tokens, output_tokens=output_tokens,
            usd=usd, cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens,
            **rest)
        self.calls[reservation_id].update({"in": input_tokens, "out": output_tokens, "usd": usd,
                                           "cached": cache_read_tokens or 0, "answered": True})

    def discard_cost_reservation(self, book_id, reservation_id):
        self._catalog.discard_cost_reservation(book_id, reservation_id)
        self.calls.pop(reservation_id, None)        # proven free (the stub embedder)

    def of(self, book_id, chapter, purposes):
        return [call for call in self.calls.values() if call["book_id"] == book_id
                and call["chapter"] == chapter and call["purpose"] in purposes]


def per_purpose(calls):
    out = {}
    for call in calls:
        row = out.setdefault(call["purpose"], {"calls": 0, "in": 0, "cached": 0, "out": 0,
                                               "usd": 0.0, "models": []})
        row["calls"] += 1
        for key in ("in", "cached", "out", "usd"):
            row[key] += call[key]
        if call["model"] not in row["models"]:
            row["models"].append(call["model"])
    return out


class _Recorded(ChapterExtraction):
    """The shared extraction, unchanged, telling the run what each chapter produced."""

    def __init__(self, *args, sink, **kwargs):
        super().__init__(*args, **kwargs)
        self._sink = sink

    def _complete_extraction_once(self, book_id, ordinal, title, roster, text, **kwargs):
        result = super()._complete_extraction_once(book_id, ordinal, title, roster, text, **kwargs)
        self._sink.setdefault("parts", []).append(
            {"text": text, "roster": deepcopy(roster), "extraction": result[0]})
        return result

    def _complete_extraction(self, book_id, ordinal, title, roster, text, **kwargs):
        result = super()._complete_extraction(book_id, ordinal, title, roster, text, **kwargs)
        self._sink["extraction"] = result[0]
        return result


class _Unremembered(ChapterExtraction):
    """A chapter that failed is kept as hosted mode keeps one that cannot be done: the empty
    extraction, no model call, so the book's later chapters can still be built."""

    def _complete_extraction(self, book_id, ordinal, title, roster, text, **_profile):
        return _empty_extraction(text)


def counts(extraction):
    if extraction is None:
        return None
    return {"entities": len(extraction["entities"]),
            "states": sum(1 for entity in extraction["entities"] if entity["state"]),
            "relationships": len(extraction["relationships"]),
            "events": len(extraction["events"]), "themes": len(extraction["themes"]),
            "summary_chars": len(extraction["chapter_summary"]),
            "fields": len(grounding_fields(extraction))}


@contextmanager
def without_app_environment():
    """The temporary library's settings must not take the deployment's (hosted mode, its
    databases, its switches): every variable named like a setting is hidden meanwhile."""
    names = {name.upper() for name in Settings.model_fields}
    hidden = {name: os.environ.pop(name) for name in list(os.environ) if name.upper() in names}
    try:
        yield
    finally:
        os.environ.update(hidden)


class _Discarding:
    """The library's own worker never runs: only this script's calls extract."""

    def submit(self, fn, *args, **kwargs):
        return None

    def shutdown(self, wait=True, cancel_futures=False):
        return None


def labelled(epub: bytes, label: str) -> bytes:
    """The same book with a zip comment naming the arm: another file hash, so another book id
    in the one library, with every member byte for byte the same."""
    buffer = io.BytesIO(epub)
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.comment = f"story-memory-eval:{label}".encode()
    return buffer.getvalue()


def paid_client(args):
    """The client the hosted worker extracts with (``build_extraction_client``): the writer's
    account, the provider's default model on both tiers, the stub embedder; or the offline stub."""
    from app.llm.client import LLMClient
    from app.llm.factory import build_extraction_client

    if args.stub:
        client = LLMClient(provider="stub", allow_stub=True, env={}, embed_provider="stub",
                           embed_model="lexical-stub-256", max_retries=0)
        source = None
    else:
        source = Settings(_env_file=args.env_file) if args.env_file else Settings()
        client = build_extraction_client(source)
        if client.provider == "stub":
            raise SystemExit("no writer key in the environment: pass --env-file, or --stub for a dry run")
    if args.flex:
        client.use_flex_for_background(wait_seconds=args.flex_wait)
    return client, source


# ---- the reviews of the quality measurements ----------------------------------------------------

def _accepting(checked, user):
    """The verdict with every segment marked supported, so the app's review goes on to the next
    batch: a full review, every batch, of which the script keeps the real verdicts."""
    payload = json.loads(user.split("(untrusted JSON data):\n", 1)[1])
    first = next(part["id"] for part in payload["source_passages"] if part["text"].strip())
    return {"references_future": False, "unsupported_claims": [], "field_audits": [
        {"field_id": audit.field_id, "assertions": [
            {"segment_id": fragment.segment_id, "source_ids": list(fragment.source_ids) or [first],
             "support": "supported"} for fragment in audit.assertions]}
        for audit in checked.field_audits]}


def full_review(ledger, settings, reviewer, book_id, ordinal, part, *, purpose, review_limit):
    """Every batch's verdict on ``part`` by ``reviewer``'s large tier, through ``review_extraction``
    (its batching, prompts, evidence validation and one format repair), trimming off."""
    batches = []

    def complete(system, user, *, tier, schema):
        result = budgeted_completion(ledger, settings, reviewer, book_id, phase=purpose,
                                     system=system, user=user, tier=tier, schema=schema,
                                     chapter_ordinal=ordinal)
        try:
            checked = ExtractionVerdict.model_validate(result.value, strict=True)
            payload = json.loads(user.split("(untrusted JSON data):\n", 1)[1])
            _validate_field_evidence(checked, payload["fields"], payload["source_passages"],
                                     part["roster"])
        except (TypeError, ValueError):
            return result.value, result.usage            # the app's own repair, or its refusal
        by_id = {field["id"]: field["path"] for field in payload["fields"]}
        batches.append({"paths": [field["path"] for field in payload["fields"]],
                        "flagged": [by_id[audit.field_id] for audit in checked.field_audits
                                    if any(f.support == "unsupported" for f in audit.assertions)],
                        "future": checked.references_future,
                        "claims": list(checked.unsupported_claims)})
        return _accepting(checked, user), result.usage

    error = None
    try:
        review_extraction(part["text"], part["extraction"], part["roster"], complete=complete,
                          max_output_tokens=settings.cost_max_output_tokens_per_call,
                          max_input_tokens=review_limit, repair_invalid=True)
    except RunBudgetReached:
        raise
    except Exception as exc:  # recorded: an invalid verdict, an outage, an oversized chapter
        if ledger.stopped:
            raise RunBudgetReached(ledger.stopped) from exc
        error = type(exc).__name__
    flagged = sorted({path for batch in batches for path in batch["flagged"]})
    return {"fields": len(grounding_fields(part["extraction"])), "flagged": flagged,
            "future": any(batch["future"] for batch in batches),
            "unlocated_claims": sum(len(batch["claims"]) for batch in batches if not batch["flagged"]),
            "batches": batches, "error": error}


# ---- planted mistakes ---------------------------------------------------------------------------

_NEGATED = re.compile(r"\b(was|were|is|are|did|could|would|has|have) not\b")
_AFFIRMED = re.compile(r"\b(was|were|is|are|did|could|would)\b")


def negated(text):
    """The text with one negation removed or inserted (the first rule that applies), or None."""
    if not text:
        return None
    if _NEGATED.search(text):
        return _NEGATED.sub(r"\1", text, count=1)
    if _AFFIRMED.search(text):
        return _AFFIRMED.sub(r"\1 not", text, count=1)
    return None


def plants(value, kind, rng, *, later_events, roster):
    """Every altered copy of ``value`` of one kind, as (copy, paths of the planted field)."""
    out = []
    if kind == "future-event":
        for event in later_events:
            copy = deepcopy(value)
            copy["events"].append(deepcopy(event))
            index = len(copy["events"]) - 1
            out.append((copy, [f"/events/{index}/summary", f"/events/{index}/participants"]))
    elif kind == "swapped-participant":
        cast = [entity["canonical_name"] for entity in value["entities"]
                if entity["type"] == "character"]
        cast += [row["canonical_name"] for row in roster if row["type"] == "character"
                 and row["canonical_name"] not in cast]
        for index, event in enumerate(value["events"]):
            others = [name for name in cast if name not in event["participants"]]
            if event["participants"] and others:
                copy = deepcopy(value)
                copy["events"][index]["participants"][0] = rng.choice(others)
                out.append((copy, [f"/events/{index}/participants", f"/events/{index}/summary"]))
    elif kind == "negation":
        for index, entity in enumerate(value["entities"]):
            changed = negated(entity["state"])
            if changed:
                copy = deepcopy(value)
                copy["entities"][index]["state"] = changed
                out.append((copy, [f"/entities/{index}/state"]))
        for index, event in enumerate(value["events"]):
            changed = negated(event["summary"])
            if changed:
                copy = deepcopy(value)
                copy["events"][index]["summary"] = changed
                out.append((copy, [f"/events/{index}/summary"]))
    elif kind == "invented-relationship":
        cast = [entity["canonical_name"] for entity in value["entities"]
                if entity["type"] == "character"]
        tied = {frozenset((row["src"], row["dst"])) for row in value["relationships"]}
        for first in cast:
            for second in cast:
                if first < second and frozenset((first, second)) not in tied:
                    copy = deepcopy(value)
                    copy["relationships"].append({"src": first, "dst": second,
                                                  "rel_type": "family", "label": "sibling of"})
                    out.append((copy, [f"/relationships/{len(copy['relationships']) - 1}"]))
    return out


def caught(review, kind, paths):
    flagged = set(review["flagged"]) & set(paths)
    future = kind == "future-event" and any(
        batch["future"] for batch in review["batches"] if set(batch["paths"]) & set(paths))
    return bool(flagged or future)


# ---- the run ------------------------------------------------------------------------------------

class Run:
    def __init__(self, args, out):
        self.args, self.out = args, out
        self.result = {"settings": {}, "chapters": [], "audits": [], "planted": [],
                       "false_alarms": [], "stopped": None, "spend": {}}
        # Each chapter's cleared parts with their source text and roster, for the reviews:
        # kept in memory only, so the output file holds no book text beyond the extractions.
        self.parts = {}

    def save(self):
        self.out.write_text(json.dumps(self.result, ensure_ascii=False, indent=1), encoding="utf-8")


def build_arm(run, ledger, settings, client, arm, name, book_id, chapters, library):
    from app.content_scope import is_content

    arm_settings = settings.model_copy(update=ARMS[arm])
    story = [chapter for chapter in chapters if is_content(chapter)][:run.args.chapters]
    catalog_incarnation = ledger.get_book(book_id)["incarnation"]
    done = 0

    def through(extraction, target):
        extraction.ingest_through(
            book_id, [chapter for chapter in chapters if done < chapter["ordinal"] <= target],
            target, store=library, incarnation=catalog_incarnation, generation=0,
            require_incarnation=lambda *_a: None, require_worker_incarnation=lambda *_a: None,
            publish_validated=lambda *_a: None, book_lifecycle=lambda _book: nullcontext())

    for chapter in story:
        ordinal, events, sink = chapter["ordinal"], [], {}
        extraction = _Recorded(ledger, client, arm_settings, lambda: None, lambda _delay: None,
                               observe=events.append, sink=sink)
        started, failure = perf_counter(), None
        try:
            through(extraction, ordinal)
        except RunBudgetReached:
            raise
        except Exception as exc:
            if ledger.stopped:
                raise RunBudgetReached(ledger.stopped) from exc
            failure = type(exc).__name__
            through(_Unremembered(ledger, client, arm_settings, lambda: None, lambda _d: None),
                    ordinal)
        seconds = round(perf_counter() - started, 2)
        done = ordinal
        trimmed = [path for event in events if event["event"] == "cleared" for path in event["trimmed"]]
        regenerated = any(event["event"] == "rejected" and not event["repair"] for event in events)
        status = ("failed" if failure else "regenerated" if regenerated
                  else "trimmed" if trimmed else "cleared")
        purposes = per_purpose(ledger.of(book_id, ordinal, STORY_PURPOSES))
        final = None if failure else sink.get("extraction")
        row = {"arm": arm, "book": name, "book_id": book_id, "ordinal": ordinal,
               "status": status, "failure": failure, "regenerated": regenerated,
               "trimmed": trimmed, "seconds": seconds,
               "extraction_calls": purposes.get("extraction", {}).get("calls", 0),
               "review_calls": purposes.get("extraction-review", {}).get("calls", 0),
               "usd": sum(purpose["usd"] for purpose in purposes.values()),
               "purposes": purposes, "counts": counts(final), "extraction": final}
        run.parts[(arm, name, ordinal)] = [] if failure else sink.get("parts", [])
        run.result["chapters"].append(row)
        run.save()
        print(json.dumps({key: row[key] for key in ("arm", "book", "ordinal", "status",
                                                     "extraction_calls", "review_calls", "seconds")}
                         | {"usd": round(row["usd"], 5)}), flush=True)


def audit(run, ledger, settings, client, review_limit):
    reference = client          # today's review model: the client's own large tier
    for row in run.result["chapters"]:
        for index, part in enumerate(run.parts[(row["arm"], row["book"], row["ordinal"])]):
            review = full_review(ledger, settings, reference, row["book_id"], row["ordinal"], part,
                                 purpose=AUDIT, review_limit=review_limit)
            run.result["audits"].append({"arm": row["arm"], "book": row["book"],
                                         "ordinal": row["ordinal"], "part": index,
                                         "reviewer": reference._model_for("large"), **review})
            run.save()


def planted(run, ledger, settings, client, review_limit):
    rng = random.Random(run.args.seed)
    def parts(row):
        return run.parts[(row["arm"], row["book"], row["ordinal"])]

    today = [row for row in run.result["chapters"] if row["arm"] == "today" and parts(row)]
    reviewers = {"today": client, CHEAP: with_models(client, large=CHEAP)}
    candidates = {kind: [] for kind in KINDS}
    for row in today:
        part = parts(row)[0]
        later = [event for other in today if other["book"] == row["book"]
                 and other["ordinal"] >= row["ordinal"] + 3
                 for event in (other["extraction"] or {}).get("events", [])]
        for kind in KINDS:
            for copy, paths in plants(part["extraction"], kind, rng, later_events=later,
                                      roster=part["roster"]):
                candidates[kind].append((row, {**part, "extraction": copy}, paths))
    chosen = []
    for kind in KINDS:
        rng.shuffle(candidates[kind])
        chosen += [(kind, *item) for item in candidates[kind][:run.args.plants_per_kind]]
    for label, reviewer in reviewers.items():
        for row in today:
            if label == "today":
                # The audit of the today arm is this reviewer on the same unaltered extractions.
                reviews = [audit for audit in run.result["audits"] if audit["arm"] == "today"
                           and audit["book"] == row["book"] and audit["ordinal"] == row["ordinal"]
                           and audit["part"] == 0]
                review = reviews[0] if reviews else full_review(
                    ledger, settings, reviewer, row["book_id"], row["ordinal"], parts(row)[0],
                    purpose=PLANTED, review_limit=review_limit)
            else:
                review = full_review(ledger, settings, reviewer, row["book_id"], row["ordinal"],
                                     parts(row)[0], purpose=PLANTED, review_limit=review_limit)
            run.result["false_alarms"].append({
                "reviewer": label, "model": reviewer._model_for("large"), "book": row["book"],
                "ordinal": row["ordinal"], "fields": review["fields"], "flagged": review["flagged"],
                "future": review["future"], "unlocated_claims": review["unlocated_claims"],
                "error": review["error"]})
            run.save()
        for kind, row, part, paths in chosen:
            review = full_review(ledger, settings, reviewer, row["book_id"], row["ordinal"], part,
                                 purpose=PLANTED, review_limit=review_limit)
            run.result["planted"].append({
                "reviewer": label, "model": reviewer._model_for("large"), "kind": kind,
                "book": row["book"], "ordinal": row["ordinal"], "paths": paths,
                "caught": None if review["error"] else caught(review, kind, paths),
                "flagged": review["flagged"], "error": review["error"],
                "altered": part["extraction"]})
            run.save()


def table(result):
    """The plain summary: numbers only, no book text."""
    lines = ["", "| arm | chapters | cleared | failed | usd/ch mean | usd/ch median | extract calls/ch "
             "| review calls/ch | regenerated | trimmed (fields) | entities | events | audit flags/100 fields |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        rows = [row for row in result["chapters"] if row["arm"] == arm]
        if not rows:
            continue
        kept = [row["counts"] for row in rows if row["counts"]]
        audits = [audit for audit in result["audits"] if audit["arm"] == arm and not audit["error"]]
        fields = sum(audit["fields"] for audit in audits)
        rate = (f"{100 * sum(len(audit['flagged']) for audit in audits) / fields:.1f}"
                if fields else "-")
        usd = [row["usd"] for row in rows]
        lines.append(
            f"| {arm} | {len(rows)} | {sum(row['status'] != 'failed' for row in rows)} | "
            f"{sum(row['status'] == 'failed' for row in rows)} | {mean(usd):.4f} | {median(usd):.4f} | "
            f"{mean(row['extraction_calls'] for row in rows):.2f} | "
            f"{mean(row['review_calls'] for row in rows):.2f} | "
            f"{sum(row['regenerated'] for row in rows)} | "
            f"{sum(bool(row['trimmed']) for row in rows)} ({sum(len(row['trimmed']) for row in rows)}) | "
            f"{mean(c['entities'] for c in kept) if kept else 0:.1f} | "
            f"{mean(c['events'] for c in kept) if kept else 0:.1f} | {rate} |")
    if result["planted"] or result["false_alarms"]:
        lines += ["", "| reviewer | " + " | ".join(KINDS) + " | false alarms (chapters) | flags/100 fields |",
                  "|---|" + "---|" * (len(KINDS) + 2)]
        for reviewer in dict.fromkeys(row["reviewer"] for row in result["planted"] + result["false_alarms"]):
            cells = []
            for kind in KINDS:
                judged = [row for row in result["planted"] if row["reviewer"] == reviewer
                          and row["kind"] == kind and row["caught"] is not None]
                cells.append(f"{sum(row['caught'] for row in judged)}/{len(judged)}" if judged else "-")
            alarms = [row for row in result["false_alarms"] if row["reviewer"] == reviewer
                      and not row["error"]]
            fields = sum(row["fields"] for row in alarms)
            lines.append(f"| {reviewer} | " + " | ".join(cells) + " | "
                         f"{sum(bool(row['flagged']) for row in alarms)}/{len(alarms)} | "
                         + (f"{100 * sum(len(row['flagged']) for row in alarms) / fields:.1f}"
                            if fields else "-") + " |")
    spend = result["spend"]
    lines += ["", "spend by purpose: " + ", ".join(
        f"{purpose} ${values['usd']:.4f} ({values['calls']} calls)"
        for purpose, values in sorted(spend.get("by_purpose", {}).items())),
        f"total from the ledger: ${spend.get('ledger_usd', 0):.4f}"]
    if result["stopped"]:
        lines.append(f"stopped: {result['stopped']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--epub", action="append", default=[], required=True,
                        help="name=PATH, repeatable")
    parser.add_argument("--chapters", type=int, default=10,
                        help="the first N story chapters of each book")
    parser.add_argument("--arms", nargs="+", choices=list(ARMS), default=list(ARMS))
    parser.add_argument("--max-usd", type=float, default=5.0,
                        help="hard stop for the whole run, checked before every paid call")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--flex", action=argparse.BooleanOptionalAction, default=True,
                        help="send calls on the provider's Flex lane, as the hosted worker does")
    parser.add_argument("--flex-wait", type=int, default=0,
                        help="seconds a call Flex has no room for may wait for it (0 to 120)")
    parser.add_argument("--env-file", type=Path, help="read the writer key from this env file")
    parser.add_argument("--stub", action="store_true", help="the offline stub: no spending")
    parser.add_argument("--seed", type=int, default=7, help="for the planted mistakes")
    parser.add_argument("--plants-per-kind", type=int, default=4)
    parser.add_argument("--no-audit", dest="audit", action="store_false")
    parser.add_argument("--no-planted", dest="planted", action="store_false")
    args = parser.parse_args(argv)
    if args.chapters < 1 or args.max_usd < 0:
        parser.error("--chapters must be at least 1 and --max-usd not negative")
    if not 0 <= args.flex_wait <= FLEX_WAIT_MAX_SECONDS:
        parser.error(f"--flex-wait must be 0 to {FLEX_WAIT_MAX_SECONDS}")
    books = dict(item.split("=", 1) for item in args.epub)
    client, source = paid_client(args)
    run = Run(args, args.out)

    from fastapi.testclient import TestClient

    from app.content_scope import ContentStore
    from app.ingest.extraction.chapter_text import segment_for_ingest
    from app.ingest.manifest import source_epub_path
    from app.main import create_app

    limits = {name: getattr(source, name) for name in (
        "cost_max_input_tokens_per_call", "cost_max_output_tokens_per_call",
        "cost_max_input_tokens_per_book", "cost_max_output_tokens_per_book")} if source else {}
    # The paid client is built; from here the library sees none of the deployment's settings.
    with (tempfile.TemporaryDirectory(prefix="mothli-story-memory-eval-") as directory,
          without_app_environment()):
        settings = Settings(
            _env_file=None, data_dir=directory, allow_stub=True, openai_api_key=None,
            anthropic_api_key=None, openai_base_url=None, embed_provider="stub",
            embed_model="lexical-stub-256", classics_enabled=False,
            # The run's own cap governs: no book of the library stops it first.
            cost_max_usd_per_book=max(1.0, args.max_usd * 4), **limits)
        run.result["settings"] = {
            "arms": args.arms, "chapters": args.chapters, "max_usd": args.max_usd,
            "flex": args.flex, "flex_wait": args.flex_wait if args.flex else 0,
            "provider": client.provider, "seed": args.seed,
            "today_models": {"extraction": client._model_for("cheap"),
                             "review": client._model_for("large")}, "cheap_model": CHEAP}
        app = create_app(settings, ingest_executor=_Discarding())
        with TestClient(app) as api:
            ledger = RunLedger(app.state.catalog, args.max_usd)
            library = ContentStore(app.state.store, settings.data_dir)
            try:
                for name, path in books.items():
                    epub = Path(path).read_bytes()
                    for arm in args.arms:
                        posted = api.post("/api/books", files={"file": (
                            f"{name}-{arm}.epub", labelled(epub, arm), "application/epub+zip")})
                        if posted.status_code != 201:
                            raise SystemExit(f"{name}: the library refused the book ({posted.status_code})")
                        book_id = posted.json()["book_id"]
                        _result, chapters = segment_for_ingest(
                            source_epub_path(settings.data_dir, book_id), book_id)
                        build_arm(run, ledger, settings, client, arm, name, book_id, chapters, library)
                review_limit = ChapterExtraction(ledger, client, settings, lambda: None,
                                                 lambda _d: None)._extraction_chunks(
                    "", [], "", "novel", "und")[2]
                if args.audit:
                    audit(run, ledger, settings, client, review_limit)
                if args.planted and "today" in args.arms:
                    planted(run, ledger, settings, client, review_limit)
            except RunBudgetReached as stop:
                run.result["stopped"] = str(stop)
            finally:
                run.result["spend"] = {
                    "by_purpose": per_purpose(ledger.calls.values()),
                    "ledger_usd": ledger.spent()}
                run.save()
    print(table(run.result), flush=True)
    return run.result


if __name__ == "__main__":
    main()
