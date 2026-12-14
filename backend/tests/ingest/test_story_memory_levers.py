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
from app.ingest.extraction.validation import ExtractionVerdict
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


def verdict(user, *, paths=(), claims=(), future=False):
    value = canned_grounding_verdict(user, unsupported_claims=claims, references_future=future)
    by_id = {field["id"]: field for field in review_payload(user)["fields"]}
    for audit in value["field_audits"]:
        if by_id[audit["field_id"]]["path"] in paths:
            for assertion in audit["assertions"]:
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
        reviews = sum(1 for call in calls if call[0] is ExtractionVerdict)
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
    assert [call[0] for call in calls] == [Extraction, ExtractionVerdict]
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
    {"claims": ["An unlocated claim about the lantern."]},
])
def test_what_cannot_be_trimmed_takes_the_regenerate_path(library, monkeypatch, flag):
    book_id, chapters = library.add_book()
    client, calls = scripted(library, monkeypatch, [flag])
    settings = library.settings.model_copy(update={"story_memory_trim_flagged": True})
    ingest(library, client, settings, book_id, chapters, 1)
    assert [call[0] for call in calls] == [Extraction, ExtractionVerdict, Extraction, ExtractionVerdict]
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
    assert [call[0] for call in calls] == [Extraction, ExtractionVerdict, Extraction, ExtractionVerdict]
    with library.memory.book(book_id) as mem:
        assert mem._audit_all("events") == []


@pytest.mark.parametrize("setting", [None, False])
def test_with_trimming_off_calls_and_prompts_are_todays(library, monkeypatch, setting):
    """Today's sequence, built here independently of the code: extraction, review, the repair
    extraction (same prompt, the fixed repair instruction, the criticism), review."""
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
    assert [call[0] for call in calls] == [Extraction, ExtractionVerdict, Extraction, ExtractionVerdict]
    assert calls[0][1:] == (system, prompt)
    assert calls[2][1] == system + "\n\n" + extraction_module._GROUNDING_REPAIR_INSTRUCTION
    flagged_text = extraction_value()["events"][0]["summary"]
    assert calls[2][2] == (prompt + extraction_module._REPAIR_FEEDBACK_START
                           + json.dumps({"criticism": [f"/events/0/summary: {flagged_text}"]})
                           + extraction_module._REPAIR_FEEDBACK_END)
    assert calls[1][2] == calls[3][2]                             # the same review prompt
    with library.memory.book(book_id) as mem:
        assert len(mem._audit_all("events")) == 1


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
@pytest.mark.parametrize("value", ["", " gpt-6-luna", "gpt-7-unknown", "claude-haiku-4-5-20251001"])
def test_a_step_model_must_be_a_priced_name(tmp_path, field, value):
    with pytest.raises(ValueError, match=field.upper()):
        Settings(_env_file=None, data_dir=str(tmp_path), **{field: value})
    assert getattr(Settings(_env_file=None, data_dir=str(tmp_path), **{field: "gpt-6-luna"}),
                   field) == "gpt-6-luna"
