"""Trimming a flagged detail instead of regenerating (``STORY_MEMORY_TRIM_FLAGGED``).

Canned verdicts: these tests pin what the review does with a verdict, not model quality.
"""
from copy import deepcopy

import pytest

from app.ingest.extraction.validation import (
    ExtractionGroundingRejected,
    ExtractionSafetyError,
    grounding_fields,
    review_and_trim_extraction,
    review_extraction,
)
from tests.ingest._grounding import canned_grounding_verdict, review_payload

TEXT = ("Aldric and Berenice were colleagues. Aldric handed the copper lantern to Berenice. "
        "He stayed at the forge.")
EXTRACTION = {
    "chapter_summary": "Berenice received a copper lantern from Aldric, who remained at the forge.",
    "entities": [
        {"canonical_name": "Aldric", "type": "character", "aliases": [],
         "matched_roster": False, "state": "remains at the forge"},
        {"canonical_name": "Berenice", "type": "character", "aliases": [],
         "matched_roster": False, "state": "has the copper lantern"},
    ],
    "relationships": [{"src": "Aldric", "dst": "Berenice", "rel_type": "social",
                       "label": "colleague of"}],
    "events": [{"summary": "Berenice received the lantern from Aldric.",
                "participants": ["Aldric", "Berenice"]},
               {"summary": "Aldric stayed at the forge.", "participants": ["Aldric"]}],
    "themes": [{"name": "giving", "description": "Aldric gives Berenice a lantern."},
               {"name": "work", "description": None}],
}


def flagging(paths, *, claims=(), future=False, calls=None):
    """A reviewer that marks every segment of the fields at ``paths`` unsupported."""
    def reviewer(system, user, **_kwargs):
        if calls is not None:
            calls.append((str(system), str(user)))
        verdict = canned_grounding_verdict(user, unsupported_claims=claims, references_future=future)
        by_id = {field["id"]: field for field in review_payload(user)["fields"]}
        for audit in verdict["field_audits"]:
            if by_id[audit["field_id"]]["path"] in paths:
                for assertion in audit["assertions"]:
                    assertion.update(support="unsupported", source_ids=[])
        return verdict, {"in": 10, "out": 2}
    return reviewer


def test_a_flagged_event_is_removed_and_the_clearance_binds_the_trimmed_payload_only():
    calls = []
    reviewed = review_and_trim_extraction(TEXT, EXTRACTION, [],
                                          complete=flagging({"/events/0/summary"}, calls=calls))
    assert len(calls) == 1                      # one batch, one call, nothing more
    assert reviewed.trimmed == ("/events/0/summary",)
    assert reviewed.extraction["events"] == [EXTRACTION["events"][1]]
    assert {k: v for k, v in reviewed.extraction.items() if k != "events"} == {
        k: v for k, v in EXTRACTION.items() if k != "events"}
    reviewed.clearance.assert_matches(TEXT, reviewed.extraction)
    with pytest.raises(ExtractionSafetyError, match="does not match"):
        reviewed.clearance.assert_matches(TEXT, EXTRACTION)


@pytest.mark.parametrize("path, check", [
    ("/entities/1/state", lambda value: value["entities"][1]["state"] is None
     and value["entities"][0]["state"] == "remains at the forge" and len(value["entities"]) == 2),
    ("/relationships/0", lambda value: value["relationships"] == []),
    ("/events/0/participants", lambda value: value["events"] == [EXTRACTION["events"][1]]),
    ("/themes/0", lambda value: value["themes"] == [EXTRACTION["themes"][1]]),
])
def test_each_prunable_kind_is_trimmed_as_designed(path, check):
    reviewed = review_and_trim_extraction(TEXT, EXTRACTION, [], complete=flagging({path}))
    assert reviewed.trimmed == (path,)
    assert check(reviewed.extraction)
    assert reviewed.extraction["chapter_summary"] == EXTRACTION["chapter_summary"]
    reviewed.clearance.assert_matches(TEXT, reviewed.extraction)


def test_a_flagged_detail_with_its_own_stated_claim_is_still_trimmable():
    reviewed = review_and_trim_extraction(TEXT, EXTRACTION, [], complete=flagging(
        {"/themes/0"}, claims=["Nothing says it was a gift of meaning."]))
    assert reviewed.trimmed == ("/themes/0",)


@pytest.mark.parametrize("case", ["summary", "identity", "future", "unlocated-claim"])
def test_what_cannot_be_trimmed_is_rejected_for_regeneration(case):
    paths, claims, future = {
        "summary": ({"/chapter_summary"}, (), False),
        "identity": ({"/entities/0/identity"}, (), False),
        # A prunable flag beside it does not make the verdict trimmable.
        "future": ({"/events/0/summary"}, (), True),
        "unlocated-claim": (set(), ("Aldric never stayed at the forge.",), False),
    }[case]
    with pytest.raises(ExtractionGroundingRejected) as rejected:
        review_and_trim_extraction(TEXT, EXTRACTION, [],
                                   complete=flagging(paths, claims=claims, future=future))
    assert rejected.value.repair_feedback
    if case == "future":
        assert "plot development" in rejected.value.repair_feedback[0]
    if case == "unlocated-claim":
        assert rejected.value.repair_feedback == claims


# Thirty readers make a review of several batches (as in test_review_prompt_cache.py).
NAMES = [f"Reader{index}" for index in range(30)]
SOURCE = " ".join(f"{name} waited in the hall." for name in NAMES)
MANY = {
    "chapter_summary": "Thirty readers waited in the hall.",
    "entities": [{"canonical_name": name, "type": "character", "aliases": [],
                  "matched_roster": False, "state": "Waited in the hall."} for name in NAMES],
    "relationships": [],
    "events": [{"summary": f"{name} waited in the hall.", "participants": [name]}
               for name in NAMES[:20]],
    "themes": [],
}


def _batches():
    calls = []
    review_extraction(SOURCE, MANY, [], complete=flagging(set(), calls=calls))
    return [[field["path"] for field in review_payload(user)["fields"]] for _system, user in calls]


def test_every_batch_is_reviewed_and_flags_of_a_later_batch_are_trimmed_too():
    batches = _batches()
    assert len(batches) >= 3
    first = next(path for path in batches[0] if path.endswith("/state"))
    last = next(path for path in reversed(batches[-1]) if path.startswith("/events/"))
    calls = []
    reviewed = review_and_trim_extraction(SOURCE, MANY, [], complete=flagging({first, last}, calls=calls))
    assert [[field["path"] for field in review_payload(user)["fields"]] for _s, user in calls] == batches
    assert reviewed.trimmed == (first, last)
    state_index = int(first.split("/")[2])
    event_index = int(last.split("/")[2])
    assert reviewed.extraction["entities"][state_index]["state"] is None
    assert len(reviewed.extraction["events"]) == len(MANY["events"]) - 1
    assert MANY["events"][event_index] not in reviewed.extraction["events"]
    reviewed.clearance.assert_matches(SOURCE, reviewed.extraction)


def test_an_untrimmable_flag_stops_the_review_at_its_batch():
    """Once the verdict cannot be trimmed, later batches would only cost money."""
    batches = _batches()
    calls = []
    with pytest.raises(ExtractionGroundingRejected):
        review_and_trim_extraction(SOURCE, MANY, [], complete=flagging({batches[0][0]}, calls=calls))
    assert batches[0][0] == "/chapter_summary" and len(calls) == 1


def test_with_trimming_off_the_first_flag_rejects_and_the_review_stops_there():
    batches = _batches()
    calls = []
    with pytest.raises(ExtractionGroundingRejected):
        review_extraction(SOURCE, MANY, [], complete=flagging({batches[0][-1]}, calls=calls))
    assert len(calls) == 1


def test_trimming_sends_exactly_the_calls_and_prompts_of_the_review_without_it():
    plain, trimming = [], []
    review_extraction(SOURCE, MANY, [], complete=flagging(set(), calls=plain), repair_invalid=True)
    reviewed = review_and_trim_extraction(SOURCE, MANY, [], complete=flagging(set(), calls=trimming),
                                          repair_invalid=True)
    assert plain == trimming and len(plain) > 1
    assert reviewed.trimmed == () and reviewed.extraction == MANY


def test_nothing_left_after_trimming_depends_on_what_was_removed():
    """Every grounding field of the trimmed payload is a field of the original, with the same
    text and the same context: a remaining field was audited exactly as it now reads."""
    flagged = {"/entities/0/state", "/relationships/0", "/events/0/summary", "/themes/1"}
    reviewed = review_and_trim_extraction(TEXT, EXTRACTION, [], complete=flagging(flagged))
    before = [(f["text"], f["kind"], f["context"]) for f in grounding_fields(deepcopy(EXTRACTION))
              if f["path"] not in flagged and f["path"] != "/events/0/participants"]
    after = [(f["text"], f["kind"], f["context"]) for f in grounding_fields(reviewed.extraction)]
    assert after == before
    names = {entity["canonical_name"] for entity in reviewed.extraction["entities"]}
    assert all(set(event["participants"]) <= names for event in reviewed.extraction["events"])
