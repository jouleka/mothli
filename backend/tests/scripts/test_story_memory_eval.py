"""scripts/story_memory_eval.py end to end on the offline stub and a tiny made-up book: the wiring
of every arm, the ledger, the two quality measurements, the output file and the hard stop. No
network, nothing spent. The stub is not a reviewer: here it is scripted to flag one event of one
chapter, so trimming, regeneration and failure are exercised; quality numbers mean nothing."""
import json

import pytest

from app.llm.client import LLMClient
from scripts import story_memory_eval as script
from tests.api._epub import epub_ncx

MARKED = "Quarrel"          # the chapter whose first event the scripted reviewer always flags


@pytest.fixture
def book(tmp_path):
    bodies = [f"Aldric met Berenice at the forge on day {n}. Corvus watched them. " * 4
              for n in range(1, 7)]
    bodies[1] = f"Aldric and Berenice had a {MARKED} at the mill. Corvus left early. " * 4
    path = tmp_path / "tiny.epub"
    path.write_bytes(epub_ncx([(f"c{n}.xhtml", f"Chapter {n}", f"Chapter {n}", body)
                               for n, body in enumerate(bodies, 1)]))
    return path


@pytest.fixture
def scripted_stub(monkeypatch):
    original = LLMClient._complete_stub

    def complete(self, system, user, tier, schema, max_output_tokens):
        value, usage = original(self, system, user, tier, schema, max_output_tokens)
        if schema.__name__ == "Extraction" and value["entities"]:
            name = value["entities"][0]["canonical_name"]
            value["events"] = [{"summary": f"{name} was at the forge.", "participants": [name]}]
        # A trimming arm's review asks for located claims; the audit's does not.
        if schema.__name__ in ("ExtractionVerdict", "LocatedExtractionVerdict"):
            payload = json.loads(user.split("(untrusted JSON data):\n", 1)[1])
            source = "".join(part["text"] for part in payload["source_passages"])
            paths = {field["id"]: field["path"] for field in payload["fields"]}
            if MARKED in source:
                for audit in value["field_audits"]:
                    if paths[audit["field_id"]] == "/events/0/summary":
                        for assertion in audit["assertions"]:
                            assertion.update(support="unsupported", source_ids=[])
        return value, usage
    monkeypatch.setattr(LLMClient, "_complete_stub", complete)


def test_every_arm_and_both_measurements_run_on_the_stub(book, tmp_path, scripted_stub, capsys):
    out = tmp_path / "eval.json"
    result = script.main(["--stub", "--epub", f"tiny={book}", "--chapters", "6", "--out", str(out),
                          "--max-usd", "1", "--plants-per-kind", "2"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(result))
    assert saved["stopped"] is None
    rows = {(row["arm"], row["ordinal"]): row for row in saved["chapters"]}
    assert {arm for arm, _ordinal in rows} == set(script.ARMS)
    assert len(rows) == 6 * len(script.ARMS)

    kept = rows[("today", 2)]           # flagged twice: one regeneration, then only the detail goes
    assert kept["status"] == "regenerated" and kept["regenerated"]
    assert (kept["extraction_calls"], kept["review_calls"]) == (2, 2)
    assert kept["trimmed"] == ["/events/0/summary"] and kept["extraction"]["events"] == []
    for arm in ("trim", "cheap-extract", "cheap-review", "cheap-both"):
        trimmed = rows[(arm, 2)]
        assert trimmed["status"] == "trimmed" and trimmed["trimmed"] == ["/events/0/summary"]
        assert (trimmed["extraction_calls"], trimmed["review_calls"]) == (1, 1)
        assert trimmed["extraction"]["events"] == []
    assert rows[("today", 3)]["status"] == "cleared"        # the book went on
    assert rows[("today", 3)]["counts"]["events"] == 1

    models = {arm: (rows[(arm, 1)]["purposes"]["extraction"]["models"],
                    rows[(arm, 1)]["purposes"]["extraction-review"]["models"]) for arm in script.ARMS}
    assert models == {"today": (["stub-cheap"], ["stub-large"]),
                      "trim": (["stub-cheap"], ["stub-large"]),
                      "cheap-extract": (["gpt-6-luna"], ["stub-large"]),
                      "cheap-review": (["stub-cheap"], ["gpt-6-luna"]),
                      "cheap-both": (["gpt-6-luna"], ["gpt-6-luna"])}
    assert rows[("cheap-extract", 1)]["purposes"]["extraction"]["usd"] > 0   # priced as luna
    assert rows[("today", 1)]["purposes"]["extraction"]["usd"] == 0          # the stub is free

    audits = saved["audits"]
    assert {audit["arm"] for audit in audits} == set(script.ARMS)
    assert all(audit["reviewer"] == "stub-large" and audit["error"] is None for audit in audits)
    assert not any(audit["flagged"] for audit in audits)        # the trimmed event is gone
    planted = saved["planted"]
    assert {row["kind"] for row in planted} == set(script.KINDS)
    assert {row["reviewer"] for row in planted} == {"today", "gpt-6-luna"}
    # The stub flags nothing planted, but for the chapter whose first event it always flags.
    assert not any(row["caught"] for row in planted if row["ordinal"] != 2)
    negation = next(row for row in planted if row["kind"] == "negation")
    assert "was not at the forge" in json.dumps(negation["altered"])
    assert {row["reviewer"] for row in saved["false_alarms"]} == {"today", "gpt-6-luna"}
    purposes = saved["spend"]["by_purpose"]
    assert {"extraction", "extraction-review", script.AUDIT, script.PLANTED} <= set(purposes)
    assert saved["spend"]["ledger_usd"] == pytest.approx(
        sum(purpose["usd"] for purpose in purposes.values()))

    printed = capsys.readouterr().out
    assert "| cheap-both | 6 | 6 | 0 |" in printed and "| today | 6 | 6 | 0 |" in printed
    assert "| gpt-6-luna |" in printed
    for text in ("Aldric", "Berenice", "forge", MARKED):
        assert text not in printed                           # no book text in the table


def test_the_run_stops_cleanly_before_a_call_would_pass_the_cap(book, tmp_path, scripted_stub, capsys):
    out = tmp_path / "eval.json"
    result = script.main(["--stub", "--epub", f"tiny={book}", "--chapters", "3", "--out", str(out),
                          "--arms", "today", "cheap-extract", "--max-usd", "0.000001"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(result))
    assert "would pass --max-usd" in saved["stopped"]
    assert [row["arm"] for row in saved["chapters"]] == ["today"] * 3    # the free arm finished
    assert saved["audits"] == [] and saved["planted"] == []
    assert saved["spend"]["ledger_usd"] <= 0.000001
    assert "stopped:" in capsys.readouterr().out


def test_the_run_stops_cleanly_when_the_cap_is_reached_during_the_audit(book, tmp_path,
                                                                        scripted_stub, monkeypatch):
    """The stub is free, so the cap is lowered under the run at its third audit call: the audit
    stops there, the planted mistakes never start, and what was done is saved."""
    reserve = script.RunLedger.reserve_cost
    audits = []

    def lowered(self, book_id, *, phase, **call):
        if phase == script.AUDIT:
            audits.append(phase)
            if len(audits) == 3:
                self.max_usd = -1.0
        return reserve(self, book_id, phase=phase, **call)
    monkeypatch.setattr(script.RunLedger, "reserve_cost", lowered)
    out = tmp_path / "eval.json"
    result = script.main(["--stub", "--epub", f"tiny={book}", "--chapters", "3", "--out", str(out),
                          "--arms", "today", "trim"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(result))
    assert "would pass --max-usd" in saved["stopped"]
    assert len(saved["chapters"]) == 6                             # every chapter was built
    assert len(audits) == 3 and 0 < len(saved["audits"]) < 6       # the audit stopped part way
    assert saved["planted"] == [] and saved["false_alarms"] == []


def test_the_flex_wait_is_passed_to_the_client_and_bounded(monkeypatch, tmp_path, book):
    asked = []
    monkeypatch.setattr(LLMClient, "use_flex_for_background",
                        lambda self, *, wait_seconds=0: asked.append(wait_seconds) or False)
    out = tmp_path / "eval.json"
    script.main(["--stub", "--epub", f"tiny={book}", "--chapters", "1", "--arms", "today",
                 "--out", str(out), "--no-audit", "--no-planted", "--flex-wait", "30"])
    assert asked == [30]
    assert json.loads(out.read_text())["settings"]["flex_wait"] == 30
    with pytest.raises(SystemExit):
        script.main(["--stub", "--epub", f"tiny={book}", "--out", str(out), "--flex-wait", "121"])


def test_the_deployments_settings_never_reach_the_temporary_library(book, tmp_path, monkeypatch):
    """In a container of the production image the environment says hosted mode, with its
    databases: the
    library is local whatever it says, and the environment is as it was afterwards."""
    for name, value in {"DEPLOYMENT_MODE": "hosted", "HOSTED_STORY_MEMORY": "true",
                        "DATA_DIR": str(tmp_path / "never")}.items():
        monkeypatch.setenv(name, value)
    out = tmp_path / "eval.json"
    script.main(["--stub", "--epub", f"tiny={book}", "--chapters", "1", "--arms", "today",
                 "--out", str(out), "--no-audit", "--no-planted"])
    assert [row["status"] for row in json.loads(out.read_text())["chapters"]] == ["cleared"]
    assert not (tmp_path / "never").exists()
    import os
    assert os.environ["DEPLOYMENT_MODE"] == "hosted"


def test_the_audit_reviews_every_batch_and_keeps_every_flag(tmp_path, monkeypatch):
    """The audit counts what today's reviewer flags over the whole extraction, not up to its
    first flag (the review function itself stops there)."""
    from app.config import Settings
    from app.ingest.extraction.validation import review_extraction

    names = [f"Reader{index}" for index in range(30)]
    part = {"text": " ".join(f"{name} waited in the hall." for name in names), "roster": [],
            "extraction": {
                "chapter_summary": "Thirty readers waited.", "relationships": [], "themes": [],
                "entities": [{"canonical_name": name, "type": "character", "aliases": [],
                              "matched_roster": False, "state": "Waiting."} for name in names],
                "events": [{"summary": f"{name} waited.", "participants": [name]}
                           for name in names[:20]]}}
    batches = []
    review_extraction(part["text"], part["extraction"], [], complete=lambda _s, user, **_k: (
        batches.append(json.loads(user.split("(untrusted JSON data):\n", 1)[1])["fields"])
        or script._accepting(script.ExtractionVerdict.model_validate(
            canned(user, set()), strict=True), user), {}))
    flag = {batches[0][0]["path"], batches[-1][-1]["path"]}
    assert len(batches) > 2

    original = LLMClient._complete_stub

    def complete(self, system, user, tier, schema, max_output_tokens):
        value, usage = original(self, system, user, tier, schema, max_output_tokens)
        return (canned(user, flag) if schema.__name__ == "ExtractionVerdict" else value), usage
    monkeypatch.setattr(LLMClient, "_complete_stub", complete)

    class Ledger:
        stopped = None

        def reserve_cost(self, *_a, **_k):
            return "r"

        def note_reservation_actual(self, *_a, **_k):
            return None

        def settle_cost(self, *_a, **_k):
            return None

    review = script.full_review(
        Ledger(), Settings(_env_file=None, allow_stub=True, data_dir=str(tmp_path)),
        LLMClient(provider="stub", allow_stub=True, env={}), "b", 1, part,
        purpose=script.AUDIT, review_limit=None)
    assert review["error"] is None and len(review["batches"]) == len(batches)
    assert set(review["flagged"]) == flag


def canned(user, flagged):
    payload = json.loads(user.split("(untrusted JSON data):\n", 1)[1])
    return {"references_future": False, "unsupported_claims": [], "field_audits": [
        {"field_id": field["id"], "assertions": [
            {"segment_id": segment["id"], "source_ids": [] if field["path"] in flagged else [1],
             "support": "unsupported" if field["path"] in flagged else "supported"}
            for segment in field["segments"]]} for field in payload["fields"]]}
