"""Story memory's two cost levers through the shared ``ChapterExtraction``: trimming a flagged
detail instead of regenerating (``STORY_MEMORY_TRIM_FLAGGED``), and a model per step
(``STORY_MEMORY_EXTRACTION_MODEL`` / ``STORY_MEMORY_REVIEW_MODEL``) with the book's pin kept.

Canned model replies only; no real provider is called.
"""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.content_scope import ContentStore
from app.cost import usd_of
from app.ingest import chapter_extraction as extraction_module
from app.ingest.chapter_extraction import ChapterExtraction
from app.ingest.extraction.chapter_text import segment_for_ingest
from app.ingest.extraction.pipeline import all_entities
from app.ingest.extraction.prompts import extract_system_for, extract_user_prompt
from app.ingest.extraction.schema import Extraction
from app.ingest.extraction.validation import (ExtractionGroundingRejected, ExtractionVerdict,
                                             LocatedExtractionVerdict)
from app.ingest.manifest import source_epub_path
from app.llm.client import LLMClient
from app.llm.versioning import ModelMigrationRequired
from app.main import create_app
from tests.api._epub import epub_ncx
from tests.ingest._grounding import canned_grounding_verdict, review_payload

CHAPTER = "Aldric handed the copper lantern to Berenice. He remained at the forge. "


class DiscardingExecutor:
    def submit(self, fn, *args, **kwargs):
        return None

    def shutdown(self, wait=True, cancel_futures=False):
        return None


@pytest.fixture
def library(tmp_path):
    settings = Settings(
        _env_file=None, allow_stub=True, data_dir=str(tmp_path / "data"),
        openai_api_key=None, anthropic_api_key=None, openai_base_url=None,
        embed_api_key=None, embed_base_url=None, embed_provider="stub",
        embed_model="lexical-stub-256",
    )
    app = create_app(settings, ingest_executor=DiscardingExecutor())
    with TestClient(app) as api:
        def add_book():
            book = epub_ncx([(f"c{n}.xhtml", f"Chapter {n}", f"Chapter {n}", CHAPTER * 6)
                             for n in (1, 2)])
            posted = api.post("/api/books", files={"file": ("b.epub", book, "application/epub+zip")})
            assert posted.status_code == 201
            book_id = posted.json()["book_id"]
            _result, chapters = segment_for_ingest(source_epub_path(settings.data_dir, book_id), book_id)
            return book_id, chapters

        yield SimpleNamespace(app=app, settings=settings, catalog=app.state.catalog,
                              store=ContentStore(app.state.store, settings.data_dir),
                              memory=app.state.store, add_book=add_book)


def ingest(library, client, settings, book_id, chapters, target):
    catalog = library.catalog
    extraction = ChapterExtraction(catalog, client, settings, lambda: None, lambda _delay: None)
    return extraction.ingest_through(
        book_id, chapters, target, store=library.store,
        incarnation=catalog.get_book(book_id)["incarnation"], generation=0,
        require_incarnation=lambda *_a: None, require_worker_incarnation=lambda *_a: None,
        publish_validated=lambda *_a: None, book_lifecycle=lambda _b: _nothing())


class _nothing:
    def __enter__(self):
        return None

    def __exit__(self, *_exc):
        return False


def extraction_value(with_events=True):
    return {
        "chapter_summary": "Aldric handed the copper lantern to Berenice.",
        "entities": [{"canonical_name": name, "type": "character", "aliases": [],
                      "matched_roster": False, "state": None} for name in ("Aldric", "Berenice")],
        "relationships": [],
        "events": ([{"summary": "Aldric handed the lantern to Berenice.",
                     "participants": ["Aldric", "Berenice"]}] if with_events else []),
        "themes": [],
    }


def verdict(user, *, paths=(), claims=(), future=False, segments=None):
    value = canned_grounding_verdict(user, unsupported_claims=claims, references_future=future)
    by_id = {field["id"]: field for field in review_payload(user)["fields"]}
    for audit in value["field_audits"]:
        if by_id[audit["field_id"]]["path"] in paths:
            for assertion in audit["assertions"]:
                if segments is None or assertion["segment_id"] in segments:
                    assertion.update(support="unsupported", source_ids=[])
    return value


# ---- trimming --------------------------------------------------------------------------------

def scripted(library, monkeypatch, flags):
    """The stub client answering every extraction with ``extraction_value`` and review ``n``
    with ``flags[n]`` (a verdict's keyword arguments, or clean once they run out)."""
    client = library.app.state.client
    calls = []

    def complete(system, user, *, tier, schema):
        calls.append((schema, str(system), str(user)))
        if schema is Extraction:
            return extraction_value(), {"in": 11, "out": 3}
        reviews = sum(1 for call in calls if call[0] is not Extraction)
        return verdict(user, **(flags[reviews - 1] if reviews <= len(flags) else {})), {"in": 13, "out": 2}
    monkeypatch.setattr(client, "complete", complete)
    return client, calls


def test_trimming_removes_a_flagged_event_with_no_second_extraction_or_review(library, monkeypatch):
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [{"paths": {"/events/0/summary"}}])
    seen = []
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    extraction = ChapterExtraction(library.catalog, client, settings, lambda: None,
                                   lambda _d: None, observe=seen.append)
    extraction.ingest_through(
        book_id, chapters, 1, store=library.store,
        incarnation=library.catalog.get_book(book_id)["incarnation"], generation=0,
        require_incarnation=lambda *_a: None, require_worker_incarnation=lambda *_a: None,
        publish_validated=lambda *_a: None, book_lifecycle=lambda _b: _nothing())
    assert [call[0] for call in calls] == [Extraction, LocatedExtractionVerdict]
    assert seen == [{"event": "cleared", "ordinal": 1, "repair": False,
                     "trimmed": ["/events/0/summary"]}]
    with library.memory.book(book_id) as mem:
        assert mem._audit_all("events") == []                 # the flagged event is not kept
        assert {row["canonical_name"] for row in mem._audit_all("entities")} == {"Aldric", "Berenice"}
    phases = [row["phase"] for row in library.catalog.get_costs(book_id)]
    assert phases == ["extraction-review", "extraction"]       # nothing paid for twice
    assert library.catalog.get_cost_reservations(book_id) == []


@pytest.mark.parametrize("flag", [
    {"paths": {"/chapter_summary"}},
    {"paths": {"/entities/0/identity"}},
    {"paths": {"/events/0/summary"}, "future": True},
    {"claims": [{"field_id": None, "claim": "An unlocated claim about the lantern."}]},
    # A trimmable flag, and a claim about a field it does not flag (the summary, id 0).
    {"paths": {"/events/0/summary"},
     "claims": [{"field_id": 0, "claim": "The summary invents the handing over."}]},
])
def test_what_cannot_be_trimmed_takes_the_regenerate_path(library, monkeypatch, flag):
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [flag])
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    ingest(library, client, settings, book_id, chapters, 1)
    assert [call[0] for call in calls] == [Extraction, LocatedExtractionVerdict,
                                           Extraction, LocatedExtractionVerdict]
    assert extraction_module._REPAIR_FEEDBACK_START in calls[2][2]
    assert calls[2][1] == calls[0][1] + "\n\n" + extraction_module._GROUNDING_REPAIR_INSTRUCTION
    with library.memory.book(book_id) as mem:
        assert len(mem._audit_all("events")) == 1               # the fresh extraction, untrimmed
    phases = [row["phase"] for row in library.catalog.get_costs(book_id)]
    assert phases == ["extraction-review", "extraction-partial", "extraction-review", "extraction"]


def test_a_regenerated_extraction_may_itself_be_trimmed(library, monkeypatch):
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [{"paths": {"/chapter_summary"}},
                                                    {"paths": {"/events/0/participants"}}])
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    ingest(library, client, settings, book_id, chapters, 1)
    assert [call[0] for call in calls] == [Extraction, LocatedExtractionVerdict,
                                           Extraction, LocatedExtractionVerdict]
    with library.memory.book(book_id) as mem:
        assert mem._audit_all("events") == []


def test_a_chapter_in_parts_trims_one_part_and_repairs_another(library, monkeypatch):
    """A chapter split in two parts: the first part's flagged event is trimmed; the second
    part's flagged summary rejects that part alone, which is written again and cleared. The
    chapter keeps the first part trimmed and the second part's fresh extraction."""
    book_id, chapters = library.add_book()
    text = chapters[0]["text"]
    half = text.index(CHAPTER, len(text) // 2)
    parts = [text[:half], text[half:]]
    assert "".join(parts) == text and all("Aldric" in part and "Berenice" in part for part in parts)
    original = ChapterExtraction._extraction_chunks

    def two_parts(self, title, roster, source, book_type, content_language):
        system, chunks, limit = original(self, title, roster, source, book_type, content_language)
        return system, (parts if source == text else chunks), limit
    monkeypatch.setattr(ChapterExtraction, "_extraction_chunks", two_parts)
    monkeypatch.setattr(extraction_module, "_PIECES_AT_ONCE", 1)        # the order is asserted
    client, calls = scripted(library, monkeypatch, [{"paths": {"/events/0/summary"}},
                                                    {"paths": {"/chapter_summary"}}])
    seen = []
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    extraction = ChapterExtraction(library.catalog, client, settings, lambda: None,
                                   lambda _d: None, observe=seen.append)
    extraction.ingest_through(
        book_id, chapters, 1, store=library.store,
        incarnation=library.catalog.get_book(book_id)["incarnation"], generation=0,
        require_incarnation=lambda *_a: None, require_worker_incarnation=lambda *_a: None,
        publish_validated=lambda *_a: None, book_lifecycle=lambda _b: _nothing())
    assert [call[0] for call in calls] == [Extraction, LocatedExtractionVerdict] * 3
    sources = [review_payload(user)["source_passages"] for schema, _s, user in calls
               if schema is LocatedExtractionVerdict]
    texts = ["".join(part["text"] for part in passages) for passages in sources]
    assert texts[1] == texts[2] != texts[0]                     # the second part, twice
    assert extraction_module._REPAIR_FEEDBACK_START in calls[4][2]
    assert extraction_module._REPAIR_FEEDBACK_START not in calls[2][2]
    assert seen == [{"event": "cleared", "ordinal": 1, "repair": False,
                     "trimmed": ["/events/0/summary"]},
                    {"event": "rejected", "ordinal": 1, "repair": False},
                    {"event": "cleared", "ordinal": 1, "repair": True, "trimmed": []}]
    with library.memory.book(book_id) as mem:
        assert len(mem._audit_all("events")) == 1               # the second part's event only
    assert library.catalog.get_cost_reservations(book_id) == []


def test_a_trimmed_state_leaves_the_earlier_chapters_state_current(library, monkeypatch):
    """Not a change of behaviour, pinned: trimming a chapter's flagged state writes no state for
    that chapter, so a reader there sees the state of the chapter before (out of date, not
    false), where a rewrite might have given the new one."""
    book_id, chapters = library.add_book()
    client = library.app.state.client
    extractions, reviews = [], []

    def complete(system, user, *, tier, schema):
        if schema is Extraction:
            extractions.append(user)
            value = extraction_value(with_events=False)
            value["entities"][0]["state"] = ("holds the copper lantern" if len(extractions) == 1
                                             else "remained at the forge")
            return value, {"in": 11, "out": 3}
        reviews.append(user)
        paths = {"/entities/0/state"} if len(reviews) == 2 else set()
        return verdict(user, paths=paths), {"in": 13, "out": 2}
    monkeypatch.setattr(client, "complete", complete)
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    ingest(library, client, settings, book_id, chapters, 2)
    assert len(extractions) == 2 and len(reviews) == 2         # nothing written twice
    with library.memory.book(book_id) as mem:
        aldric = next(row["entity_id"] for row in mem._audit_all("entities")
                      if row["canonical_name"] == "Aldric")
        state = mem.view(2).current_state(aldric)
        status = state["status_json"]
        status = json.loads(status) if isinstance(status, str) else status
        assert state["revealed_at"] == 1 and status == {"note": "holds the copper lantern"}


@pytest.mark.parametrize("setting", [None, False])
def test_with_trimming_off_calls_and_prompts_are_todays(library, monkeypatch, setting):
    """Today's sequence, built here independently of the code: extraction, review, the repair
    extraction (same prompt, the fixed repair instruction, the criticism), and its review, which
    locates its claims (the last pass keeps what is supported)."""
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [{"paths": {"/events/0/summary"}}])
    settings = library.settings if setting is None else library.settings.model_copy(
        update={"story_memory_trim_flagged": setting})
    ingest(library, client, settings, book_id, chapters, 1)
    with library.memory.book(book_id) as mem:
        language, book_type = mem.content_language(), mem.book_profile()["book_type"]
    system = extract_system_for(book_type, language)
    prompt = extract_user_prompt(chapters[0]["title"], [], chapters[0]["text"],
                                 book_type=book_type, content_language=language)
    assert [call[0] for call in calls] == [
        Extraction, ExtractionVerdict, Extraction, LocatedExtractionVerdict]
    assert calls[0][1:] == (system, prompt)
    assert calls[2][1] == system + "\n\n" + extraction_module._GROUNDING_REPAIR_INSTRUCTION
    flagged_text = extraction_value()["events"][0]["summary"]
    assert calls[2][2] == (prompt + extraction_module._REPAIR_FEEDBACK_START
                           + json.dumps({"criticism": [f"/events/0/summary: {flagged_text}"]})
                           + extraction_module._REPAIR_FEEDBACK_END)
    assert calls[1][2] == calls[3][2]                             # the same review prompt
    with library.memory.book(book_id) as mem:
        assert len(mem._audit_all("events")) == 1


# ---- the last pass keeps what its review supports -----------------------------------------------

def last_pass(library, monkeypatch, change, *flags):
    """Chapter 1 refused once, written again as ``change`` makes it, reviewed with ``flags``."""
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [{"paths": {"/chapter_summary"}}, *flags])
    value = extraction_value()
    change(value)
    monkeypatch.setitem(globals(), "extraction_value", lambda: value)
    ingest(library, client, library.settings, book_id, chapters, 1)
    asked = [[field["path"] for field in review_payload(user)["fields"]]
             for schema, _system, user in calls if schema is not Extraction]
    return book_id, calls, asked


def two_sentences(value):
    value["chapter_summary"] = "Mr. Aldric fell asleep; he snored. Aldric handed the lantern to Berenice."


def test_a_refused_sentence_is_left_out_and_the_rest_reviewed_again(library, monkeypatch):
    book_id, calls, asked = last_pass(library, monkeypatch, two_sentences,
                                      {"paths": {"/chapter_summary"}, "segments": (1, 2)})
    assert [call[0] for call in calls] == [Extraction, ExtractionVerdict, Extraction,
                                           LocatedExtractionVerdict, ExtractionVerdict]
    assert asked[2] == ["/chapter_summary"]                     # what changed, and only that
    with library.memory.book(book_id) as mem:
        assert [row["summary"] for row in mem._audit_all("chapter_summaries")] == [
            "Aldric handed the lantern to Berenice."]
        assert len(mem._audit_all("events")) == 1
    assert library.catalog.get_cost_reservations(book_id) == []


def test_a_refused_other_name_goes_alone_and_a_refused_person_with_what_names_them(
        library, monkeypatch):
    def named(value):
        value["entities"][0]["aliases"] = ["Berenice's smith"]
    book_id, _calls, asked = last_pass(
        library, monkeypatch, named,
        {"paths": {"/entities/0/identity", "/entities/1/identity"}})
    assert asked[2] == ["/entities/0/identity"]
    with library.memory.book(book_id) as mem:
        assert [row["canonical_name"] for row in mem._audit_all("entities")] == ["Aldric"]
        assert mem._audit_all("aliases") == [] and mem._audit_all("events") == []


def test_a_batch_that_saw_the_future_is_reviewed_again_whole(library, monkeypatch):
    _book, _calls, asked = last_pass(
        library, monkeypatch, lambda _value: None,
        {"paths": {"/events/0/summary"}, "future": True})
    assert asked[2] == [path for path in asked[1] if not path.startswith("/events/")]


@pytest.mark.parametrize("flags", [
    [{"paths": {"/chapter_summary"}}],                                        # no sentence left
    [{"claims": [{"field_id": None, "claim": "About no field."}]}],
    [{"future": True}],
    [{"paths": {"/chapter_summary"}, "segments": (1, 2)}, {"paths": {"/chapter_summary"}}],
])
def test_the_last_pass_publishes_nothing_its_review_did_not_support(library, monkeypatch, flags):
    with pytest.raises(ExtractionGroundingRejected):
        last_pass(library, monkeypatch, two_sentences, *flags)
    [book_id] = [book["book_id"] for book in library.catalog.list_books()]
    with library.memory.book(book_id) as mem:
        assert mem._audit_all("chapters") == [] and mem._audit_all("entities") == []
    assert library.catalog.get_cost_reservations(book_id) == []


# ---- a model per step ------------------------------------------------------------------------

def native_client(seen):
    """A native OpenAI client whose transport answers locally and records each request."""
    def handler(request):
        body = json.loads(request.content)
        name = body["response_format"]["json_schema"]["name"]
        user = body["messages"][1]["content"]
        user = user if isinstance(user, str) else "".join(part["text"] for part in user)
        seen.append({"schema": name, "model": body["model"],
                     "effort": body.get("reasoning_effort"), "tier": body.get("service_tier")})
        value = extraction_value() if name == "Extraction" else verdict(user)
        return httpx.Response(200, json={
            "id": "t", "object": "chat.completion", "created": 0, "model": body["model"],
            "service_tier": body.get("service_tier"),
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(value)}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
                      "prompt_tokens_details": {"cached_tokens": 400}}})
    return LLMClient(provider="openai-compatible", api_key="synthetic", env={},
                     embed_provider="stub", embed_model="lexical-stub-256", max_retries=0,
                     http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def repin(mem, extractor):
    """Stand in for a book begun under another extractor (pins are otherwise never rewritten)."""
    with mem._writer():
        mem._conn.execute("UPDATE book_meta SET extractor_model=? WHERE book_id=?",
                          (extractor, mem._book_id))


USAGE = {"in": 1000, "out": 200, "cache_read": 400}


def test_each_step_goes_to_its_model_and_is_priced_by_it(library):
    book_id, chapters = library.add_book()
    seen = []
    client = native_client(seen)
    assert client.use_flex_for_background()                     # the hosted worker's lane
    settings = library.settings.model_copy(update={
        "story_memory_extraction_model": "gpt-6-luna",
        "story_memory_review_model": "gpt-6.1-sol"})
    ingest(library, client, settings, book_id, chapters, 1)
    assert [(s["schema"], s["model"], s["effort"], s["tier"]) for s in seen] == [
        ("Extraction", "gpt-6-luna", "medium", "flex"),
        ("ExtractionVerdict", "gpt-6.1-sol", "low", "flex")]
    rows = library.catalog.get_costs(book_id)
    review = next(row for row in rows if row["phase"] == "extraction-review")
    receipt = next(row for row in rows if row["phase"] == "extraction")
    assert review["model"] == "gpt-6.1-sol"
    assert review["usd"] == pytest.approx(usd_of("gpt-6.1-sol", {**USAGE, "service_tier": "flex"}))
    assert receipt["model"] == "openai-compatible:gpt-6-luna"
    assert receipt["usd"] == pytest.approx(usd_of("gpt-6-luna", {**USAGE, "service_tier": "flex"}))
    with library.memory.book(book_id) as mem:                   # an unpinned book pins it
        assert mem.pinned_identity()["extractor_model"] == "openai-compatible:gpt-6-luna"
        assert {row["extractor_version"] for row in mem._audit_all("entities")} == {
            "openai-compatible:gpt-6-luna"}
    # The client itself is unchanged: the chat and everything else keep their models.
    assert client._model_for("cheap") == client._model_for("large") == "gpt-6.1-terra"


def test_unset_the_calls_are_the_clients_own_models(library):
    book_id, chapters = library.add_book()
    seen = []
    ingest(library, native_client(seen), library.settings, book_id, chapters, 1)
    assert [(s["schema"], s["model"], s["effort"]) for s in seen] == [
        ("Extraction", "gpt-6.1-terra", "low"), ("ExtractionVerdict", "gpt-6.1-terra", "medium")]


def test_a_pinned_book_keeps_its_extractor_while_its_review_model_may_change(library):
    book_id, chapters = library.add_book()
    seen = []
    client = native_client(seen)
    ingest(library, client, library.settings, book_id, chapters, 1)   # pinned to terra
    seen.clear()
    settings = library.settings.model_copy(update={
        "story_memory_extraction_model": "gpt-6-luna", "story_memory_review_model": "gpt-6-luna"})
    ingest(library, client, settings, book_id, chapters, 2)
    assert [(s["schema"], s["model"]) for s in seen] == [
        ("Extraction", "gpt-6.1-terra"), ("ExtractionVerdict", "gpt-6-luna")]
    receipts = [row for row in library.catalog.get_costs(book_id) if row["phase"] == "extraction"]
    assert [row["model"] for row in receipts] == ["openai-compatible:gpt-6.1-terra"] * 2
    assert receipts[1]["usd"] == pytest.approx(usd_of("gpt-6.1-terra", USAGE))
    with library.memory.book(book_id) as mem:
        assert mem.pinned_identity()["extractor_model"] == "openai-compatible:gpt-6.1-terra"
        assert {row["extractor_version"] for row in mem._audit_all("entities")} == {
            "openai-compatible:gpt-6.1-terra"}
        assert all_entities(mem.view(2))


def test_a_book_pinned_by_the_setting_keeps_that_model_after_another_is_configured(library):
    book_id, chapters = library.add_book()
    seen = []
    client = native_client(seen)
    luna = library.settings.model_copy(update={"story_memory_extraction_model": "gpt-6-luna"})
    ingest(library, client, luna, book_id, chapters, 1)
    seen.clear()
    terra = library.settings.model_copy(update={"story_memory_extraction_model": "gpt-6.1-terra"})
    ingest(library, client, terra, book_id, chapters, 2)
    assert [s["model"] for s in seen if s["schema"] == "Extraction"] == ["gpt-6-luna"]


def test_unset_a_book_pinned_to_another_extractor_still_needs_its_migration(library):
    """Today's rule is kept when the setting is unset: the configured client must match the pin."""
    book_id, chapters = library.add_book()
    seen = []
    client = native_client(seen)
    luna = library.settings.model_copy(update={"story_memory_extraction_model": "gpt-6-luna"})
    ingest(library, client, luna, book_id, chapters, 1)
    seen.clear()
    with pytest.raises(ModelMigrationRequired):
        ingest(library, client, library.settings, book_id, chapters, 2)
    assert seen == []


@pytest.mark.parametrize("pin", ["codex-local:gpt-6.1-terra",          # another provider
                                 "openai-compatible:gpt-7-unpriced"])   # an unpriced model
def test_a_pin_the_setting_cannot_follow_is_refused_as_before(library, pin):
    """Another provider's pin, or an unpriced model's, is never followed silently."""
    book_id, chapters = library.add_book()
    seen = []
    client = native_client(seen)
    ingest(library, client, library.settings, book_id, chapters, 1)
    with library.memory.book(book_id) as mem:
        repin(mem, pin)
    seen.clear()
    settings = library.settings.model_copy(update={"story_memory_extraction_model": "gpt-6-luna"})
    with pytest.raises(ModelMigrationRequired):
        ingest(library, client, settings, book_id, chapters, 2)
    assert seen == []


def test_a_pinned_model_the_provider_no_longer_serves_fails_like_an_outage(library):
    from app.llm.client import ProviderUnavailable

    book_id, chapters = library.add_book()
    seen = []
    ingest(library, native_client(seen), library.settings, book_id, chapters, 1)
    with library.memory.book(book_id) as mem:
        repin(mem, "openai-compatible:gpt-4o")
        before = {table: mem._audit_all(table) for table in ("events", "entities", "chapters")}

    def gone(request):
        return httpx.Response(404, json={"error": {"message": "The model does not exist",
                                                   "code": "model_not_found"}})
    client = LLMClient(provider="openai-compatible", api_key="synthetic", env={},
                       embed_provider="stub", embed_model="lexical-stub-256", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(gone)))
    settings = library.settings.model_copy(update={"story_memory_extraction_model": "gpt-6-luna"})
    with pytest.raises(ProviderUnavailable):
        ingest(library, client, settings, book_id, chapters, 2)
    with library.memory.book(book_id) as mem:
        assert {table: mem._audit_all(table) for table in before} == before
        assert mem.pinned_identity()["extractor_model"] == "openai-compatible:gpt-4o"
    failed = [row for row in library.catalog.get_costs(book_id) if row["chapter_ordinal"] == 2]
    assert [row["model"] for row in failed] == ["gpt-4o"]       # tried, and charged, as the pin
    assert library.catalog.get_cost_reservations(book_id) == []
    assert library.catalog.get_state(book_id)["ingest_progress"] == 1


@pytest.mark.parametrize("field", ["story_memory_extraction_model", "story_memory_review_model"])
@pytest.mark.parametrize("value", [
    "", " gpt-6-luna", "gpt-7-unknown", "claude-haiku-4-5-20251001",
    # Priced, but not a chat model; or a name merely containing a priced one.
    "jev-1.13.0", "text-embedding-3-small", "my-gpt-4o-x", "gpt-6.1-terra-2", "openai:gpt-6-luna",
    # The offline stub's names, with a real provider configured.
    "stub-cheap", "stub-large", "stub:lexical-stub-256",
])
def test_a_step_model_must_be_a_priced_chat_model(tmp_path, field, value):
    real = {"openai_api_key": "sk-not-a-real-key"}
    with pytest.raises(ValueError, match=field.upper()) as refused:
        Settings(_env_file=None, data_dir=str(tmp_path), **real, **{field: value})
    assert str(refused.value).count(field.upper()) == 1
    if value.strip():
        assert value.strip() not in str(refused.value)              # only the variable's name
    for good in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.1-sol", "gpt-4o"):
        assert getattr(Settings(_env_file=None, data_dir=str(tmp_path), **real, **{field: good}),
                       field) == good


@pytest.mark.parametrize("field", ["story_memory_extraction_model", "story_memory_review_model"])
def test_the_stubs_names_are_accepted_only_with_the_stub_provider(tmp_path, field, monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_BASE_URL", "LLM_TRANSPORT"):
        monkeypatch.delenv(name, raising=False)
    stub = Settings(_env_file=None, data_dir=str(tmp_path), allow_stub=True, **{field: "stub-large"})
    assert getattr(stub, field) == "stub-large"
    with pytest.raises(ValueError, match=field.upper()):
        Settings(_env_file=None, data_dir=str(tmp_path), allow_stub=True,
                 **{field: "stub:lexical-stub-256"})
