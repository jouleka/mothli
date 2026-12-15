"""Background work asks for the provider's Flex lane; nothing a reader waits on ever does.

Every request goes through a stand-in HTTP transport, so the bodies checked are the bytes the SDK
would send to OpenAI. No real provider is called.
"""
import json

import httpx
import pytest

from app.cost.limits import budgeted_completion, reserved_usd_of, usd_of
from app.llm.client import (FLEX_TIMEOUT_SECONDS, FLEX_WAIT_MAX_SECONDS, LLMClient,
                            ProviderUnavailable, Reusable, flex_pauses, with_models)
from app.stream_conversation import SECOND_LOOK_SYSTEM, STREAM_SYSTEM, SentenceVerdict


def _body(model, content, tier):
    return {"id": "t", "object": "chat.completion", "created": 0, "model": model, "service_tier": tier,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}}


def _endpoint(content='{"supported":true}', *, flex=None, served=None):
    """A stand-in OpenAI endpoint keeping every request body and its read timeout. ``flex`` is
    how it answers a Flex request (None: served on Flex), ``served`` the tier it reports."""
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((body, request.extensions["timeout"]["read"]))
        if body.get("service_tier") == "flex" and flex == "busy":
            return httpx.Response(429, json={"error": {"message": "Resource Unavailable",
                                                       "type": "resource_unavailable", "code": None}})
        if body.get("service_tier") == "flex" and flex == "gone":
            return httpx.Response(400, json={"error": {
                "message": "Invalid value for service_tier: 'flex'.", "type": "invalid_request_error",
                "param": "service_tier", "code": None}})
        if body.get("stream"):
            chunks = [{"id": "s", "object": "chat.completion.chunk", "created": 0, "model": body["model"],
                       "choices": [{"index": 0, "delta": {"content": "Fine."}, "finish_reason": None}]},
                      {"id": "s", "object": "chat.completion.chunk", "created": 0, "model": body["model"],
                       "choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 1, "total_tokens": 10}}]
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content="".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n")
        tier = body.get("service_tier") if served is None else None if served == "absent" else served
        return httpx.Response(200, json=_body(body["model"], content, tier))
    return handler, seen


def _client(handler, base_url=None):
    return LLMClient(provider="openai-compatible", api_key="synthetic", env={}, base_url=base_url,
                     max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def _background(handler):
    client = _client(handler)
    assert client.use_flex_for_background() is True
    return client


def test_a_background_call_goes_on_flex_with_the_longer_timeout_and_everything_else_unchanged():
    handler, seen = _endpoint()
    plain = _client(handler)
    plain.complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=SentenceVerdict)
    value, usage = _background(handler).complete(SECOND_LOOK_SYSTEM, "look", tier="large",
                                                 schema=SentenceVerdict)
    assert value == {"supported": True}
    (standard, standard_timeout), (flex, flex_timeout) = seen
    assert standard["service_tier"] == "default" and flex["service_tier"] == "flex"
    assert standard_timeout == 120.0 and flex_timeout == FLEX_TIMEOUT_SECONDS
    # Same model, effort, cap, messages, schema and storage: only the lane differs.
    assert {k: v for k, v in flex.items() if k != "service_tier"} == {
        k: v for k, v in standard.items() if k != "service_tier"}
    assert usage == {"in": 1000, "out": 100, "service_tier": "flex"}


def test_an_unstructured_background_call_goes_on_flex_too():
    handler, seen = _endpoint(content="A note.")
    value, usage = _background(handler).complete("Write notes.", "Chapter.", tier="large")
    assert value == "A note." and usage["service_tier"] == "flex"
    assert seen[0][0]["service_tier"] == "flex"


def test_flex_without_room_sends_the_same_call_standard_at_once():
    handler, seen = _endpoint(flex="busy")
    client = _background(handler)
    look = Reusable('{"passages":["p"],"sentence":"s"}', 14)
    value, usage = client.complete(SECOND_LOOK_SYSTEM, look, tier="large", schema=SentenceVerdict)
    assert value == {"supported": True}
    assert usage == {"in": 1000, "out": 100}          # served standard: priced standard
    (busy, busy_timeout), (retried, retried_timeout) = seen
    assert busy["service_tier"] == "flex" and retried["service_tier"] == "default"
    assert busy_timeout == FLEX_TIMEOUT_SECONDS and retried_timeout == 120.0
    assert {k: v for k, v in busy.items() if k != "service_tier"} == {
        k: v for k, v in retried.items() if k != "service_tier"}
    assert client.provider_status()["completion"]["status"] == "ready"
    # A busy lane is no refusal: the next background call asks for Flex again.
    client.complete("Write notes.", "Chapter.", tier="large")
    assert seen[2][0]["service_tier"] == "flex"


def test_a_provider_that_no_longer_offers_flex_gets_standard_calls_from_then_on():
    handler, seen = _endpoint(content="A note.", flex="gone")
    client = _background(handler)
    assert client.complete("Write notes.", "Chapter.", tier="large")[0] == "A note."
    client.complete("Write notes.", "Chapter.", tier="large")
    assert [body["service_tier"] for body, _ in seen] == ["flex", "default", "default"]


def test_any_other_refusal_of_a_flex_call_is_not_retried():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Invalid value for reasoning_effort.",
                                                   "type": "invalid_request_error",
                                                   "param": "reasoning_effort", "code": None}})
    with pytest.raises(ProviderUnavailable):
        _background(handler).complete("Write notes.", "Chapter.", tier="large")


@pytest.mark.parametrize("schema", [None, SentenceVerdict])
def test_a_flex_answer_to_a_call_that_did_not_ask_for_flex_is_still_refused(schema):
    handler, _ = _endpoint(content='{"supported":true}', served="flex")
    with pytest.raises(ProviderUnavailable) as error:
        _client(handler).complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=schema)
    assert error.value.kind == "unsupported_service_tier"


@pytest.mark.parametrize("schema", [None, SentenceVerdict])
@pytest.mark.parametrize("served", ["default", "priority", "scale", "absent"])
def test_a_flex_call_accepts_any_reported_lane_and_prices_it_standard_unless_flex(schema, served):
    handler, _ = _endpoint(content='{"supported":true}', served=served)
    client = _background(handler)
    value, usage = client.complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=schema)
    assert value in ({"supported": True}, '{"supported":true}')
    assert "service_tier" not in usage                     # priced at standard rates
    assert usd_of("gpt-6.1-terra", usage) == pytest.approx(1000 * 1.00e-6 + 100 * 5.00e-6)
    assert client.provider_status()["completion"]["status"] == "ready"


def test_a_slow_flex_call_is_sent_once_more_on_the_standard_lane_with_the_standard_timeout():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((body, request.extensions["timeout"]["read"]))
        if body["service_tier"] == "flex":
            raise httpx.ReadTimeout("no answer within the flex timeout", request=request)
        return httpx.Response(200, json=_body(body["model"], '{"supported":true}', "default"))
    client = _background(handler)
    value, usage = client.complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=SentenceVerdict)
    assert value == {"supported": True} and usage == {"in": 1000, "out": 100}
    (slow, slow_timeout), (retried, retried_timeout) = seen
    assert slow["service_tier"] == "flex" and slow_timeout == FLEX_TIMEOUT_SECONDS == 300.0
    assert retried["service_tier"] == "default" and retried_timeout == 120.0
    assert {k: v for k, v in slow.items() if k != "service_tier"} == {
        k: v for k, v in retried.items() if k != "service_tier"}
    assert client.provider_status()["completion"]["status"] == "ready"
    # Slowness is no refusal: the next background call asks for Flex again.
    client.complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=SentenceVerdict)
    assert seen[2][0]["service_tier"] == "flex"


def test_a_standard_retry_that_also_times_out_fails_as_any_timeout_does_today():
    def handler(request):
        raise httpx.ReadTimeout("no answer", request=request)
    client = _background(handler)
    with pytest.raises(ProviderUnavailable) as error:
        client.complete("Write notes.", "Chapter.", tier="large")
    assert error.value.kind == "network"


def test_a_spoken_reply_never_goes_on_flex_even_from_a_background_client():
    handler, seen = _endpoint()
    client = _background(handler)
    client.on_text_delta = lambda text: None
    assert client.complete(Reusable(STREAM_SYSTEM), "Reply now.", tier="large")[0] == "Fine."
    assert seen[0][0]["service_tier"] == "default" and seen[0][1] == 120.0


def test_only_the_native_openai_client_takes_flex():
    handler, seen = _endpoint(content="Fine.")
    compatible = _client(handler, base_url="https://compatible.example/v1")
    assert compatible.use_flex_for_background() is False
    compatible.complete("Write notes.", "Chapter.", tier="large")
    assert "service_tier" not in seen[0][0]
    assert LLMClient(env={"LLM_TRANSPORT": "codex-local"}).use_flex_for_background() is False
    assert LLMClient(env={"ANTHROPIC_API_KEY": "synthetic"}).use_flex_for_background() is False
    assert LLMClient(provider="stub", allow_stub=True, env={}).use_flex_for_background() is False


# -- what the ledger records -------------------------------------------------------------------

def test_flex_is_priced_at_the_flex_rates_and_standard_is_unchanged():
    usage = {"in": 10_000, "out": 2_000, "cache_read": 6_000, "cache_write": 1_000}
    standard = usd_of("gpt-6.1-terra", usage)
    assert standard == pytest.approx(3_000 * 1.00e-6 + 6_000 * 0.05e-6 + 1_000 * 1.25e-6 + 2_000 * 5.00e-6)
    flex = usd_of("gpt-6.1-terra", {**usage, "service_tier": "flex"})
    assert flex == pytest.approx(3_000 * 0.50e-6 + 6_000 * 0.025e-6 + 1_000 * 0.625e-6 + 2_000 * 2.50e-6)
    assert flex == pytest.approx(standard / 2)
    for model in ("gpt-6-luna", "gpt-6.1-sol"):
        assert usd_of(model, {**usage, "service_tier": "flex"}) == pytest.approx(usd_of(model, usage) / 2)
    # Long context keeps its premiums on Flex as on Standard (pricing page: $1.00 in, $3.75 out).
    long = {"in": 300_000, "out": 1_000, "service_tier": "flex"}
    assert usd_of("gpt-6.1-terra", long) == pytest.approx(300_000 * 1.00e-6 + 1_000 * 3.75e-6)
    # Another tier name, or a subscription identity, is never priced as Flex.
    assert usd_of("gpt-6.1-terra", {**usage, "service_tier": "default"}) == standard
    assert usd_of("chatgpt-plan:gpt-6.1-terra", {**usage, "service_tier": "flex"}) == 0.0


class _Ledger:
    def __init__(self):
        self.reserved, self.actual, self.settled = [], [], []

    def reserve_cost(self, book_id, **call):
        self.reserved.append(call)
        return "r1"

    def note_reservation_actual(self, book_id, reservation_id, **actual):
        self.actual.append(actual)

    def settle_cost(self, book_id, reservation_id, **kwargs):
        self.settled.append(reservation_id)


class _Settings:
    cost_max_input_tokens_per_call = 200_000
    cost_max_output_tokens_per_call = 4096
    cost_max_input_tokens_per_book = 10_000_000
    cost_max_output_tokens_per_book = 10_000_000
    cost_max_usd_per_book = 100.0


@pytest.mark.parametrize("flex", [None, "busy"])
def test_the_ledger_reserves_standard_and_records_what_the_lane_served_costs(flex):
    handler, _ = _endpoint(content="A note.", flex=flex)
    ledger = _Ledger()
    result = budgeted_completion(ledger, _Settings(), _background(handler), "book", phase="notes-write",
                                 system="Write notes.", user="Chapter. " * 200, tier="large")
    (reserved,) = ledger.reserved
    assert reserved["usd"] == reserved_usd_of("gpt-6.1-terra", {"in": reserved["input_tokens"],
                                                               "out": reserved["output_tokens"]})
    (actual,) = ledger.actual
    standard = 1000 * 1.00e-6 + 100 * 5.00e-6
    expected = standard / 2 if flex is None else standard
    assert actual["usd"] == pytest.approx(expected) and result.usd == pytest.approx(expected)
    assert result.usage == {"in": 1000, "out": 100}
    assert ledger.settled == ["r1"]


# -- waiting for room on Flex (FLEX_WAIT_SECONDS, ADR 0061) --------------------------------------

def _busy(times, *, code=None, kind="resource_unavailable"):
    """A stand-in endpoint whose Flex lane answers the first ``times`` Flex requests with a 429
    (``code``/``kind`` as the error body's ``code``/``type``), then serves them; standard
    requests are always served. ``times=None``: Flex never has room."""
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["service_tier"])
        refusals = sum(1 for tier in seen if tier == "flex")
        if body["service_tier"] == "flex" and (times is None or refusals <= times):
            return httpx.Response(429, json={"error": {"message": "Refused.", "type": kind,
                                                       "param": None, "code": code}})
        return httpx.Response(200, json=_body(body["model"], '{"supported":true}',
                                              body["service_tier"]))
    return handler, seen


def _waiting(handler, wait=None):
    """A background client like the hosted worker's (no SDK retries), sleeping into a list."""
    slept = []
    client = LLMClient(provider="openai-compatible", api_key="synthetic", env={}, max_retries=0,
                       sleep=slept.append,
                       http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    on = client.use_flex_for_background() if wait is None else client.use_flex_for_background(
        wait_seconds=wait)
    assert on is True
    return client, slept


def _look(client):
    return client.complete(SECOND_LOOK_SYSTEM, "look", tier="large", schema=SentenceVerdict)


def test_the_pauses_grow_and_never_add_up_to_more_than_the_budget():
    assert flex_pauses(0) == [] and flex_pauses(None) == []
    assert flex_pauses(3) == [3.0]
    assert flex_pauses(30) == [5.0, 10.0, 15.0]
    assert flex_pauses(35) == [5.0, 10.0, 20.0]
    assert flex_pauses(FLEX_WAIT_MAX_SECONDS) == [5.0, 10.0, 20.0, 40.0, 45.0]
    for budget in range(0, FLEX_WAIT_MAX_SECONDS + 1):
        assert sum(flex_pauses(budget)) == budget


def test_by_default_no_call_waits_and_everything_is_as_before(caplog):
    handler, seen = _busy(None)
    client, slept = _waiting(handler)
    assert client.flex_wait_seconds == 0
    with caplog.at_level("INFO", logger="app.llm.client"):
        value, usage = _look(client)
    assert value == {"supported": True} and usage == {"in": 1000, "out": 100}
    assert seen == ["flex", "default"] and slept == []
    assert [record.getMessage() for record in caplog.records] == [
        "flex had no room or no time for a background call; sending it standard"]


def test_flex_refused_once_then_accepted_waits_once_and_is_served_at_half_price(caplog):
    handler, seen = _busy(1)
    client, slept = _waiting(handler, wait=30)
    with caplog.at_level("INFO", logger="app.llm.client"):
        value, usage = _look(client)
    assert value == {"supported": True}
    assert usage == {"in": 1000, "out": 100, "service_tier": "flex"}     # priced at Flex rates
    assert seen == ["flex", "flex"] and slept == [5.0]
    assert [record.getMessage() for record in caplog.records] == [
        "flex had room for a background call after waiting 5 s"]


def test_flex_refused_until_the_budget_is_spent_goes_standard_as_before(caplog):
    handler, seen = _busy(None)
    client, slept = _waiting(handler, wait=30)
    with caplog.at_level("INFO", logger="app.llm.client"):
        value, usage = _look(client)
    assert value == {"supported": True} and usage == {"in": 1000, "out": 100}
    assert slept == [5.0, 10.0, 15.0] and sum(slept) <= 30
    assert seen == ["flex", "flex", "flex", "flex", "default"]
    assert [record.getMessage() for record in caplog.records] == [
        "flex still had no room for a background call after waiting 30 s; sending it standard"]
    # Waiting is no refusal: the next background call asks for Flex again.
    _look(client)
    assert seen[5] == "flex"


@pytest.mark.parametrize("code,kind", [("insufficient_quota", "insufficient_quota"),
                                       ("billing_hard_limit_reached", "invalid_request_error"),
                                       (None, "insufficient_quota")])
def test_a_429_that_says_the_account_is_out_of_quota_never_waits(code, kind):
    handler, seen = _busy(None, code=code, kind=kind)
    client, slept = _waiting(handler, wait=30)
    assert _look(client)[0] == {"supported": True}
    assert seen == ["flex", "default"] and slept == []


def test_a_quota_429_after_waiting_goes_standard_at_once():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["service_tier"])
        if body["service_tier"] == "flex":
            quota = len(seen) > 1
            return httpx.Response(429, json={"error": {
                "message": "Refused.", "param": None,
                "type": "insufficient_quota" if quota else "resource_unavailable",
                "code": "insufficient_quota" if quota else None}})
        return httpx.Response(200, json=_body(body["model"], '{"supported":true}', "default"))
    client, slept = _waiting(handler, wait=30)
    _look(client)
    assert seen == ["flex", "flex", "default"] and slept == [5.0]


def test_a_flex_timeout_never_waits_again():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["service_tier"])
        if body["service_tier"] == "flex":
            raise httpx.ReadTimeout("no answer within the flex timeout", request=request)
        return httpx.Response(200, json=_body(body["model"], '{"supported":true}', "default"))
    client, slept = _waiting(handler, wait=30)
    assert _look(client) == ({"supported": True}, {"in": 1000, "out": 100})
    assert seen == ["flex", "default"] and slept == []


def test_a_refusal_of_the_tier_never_waits_and_is_remembered():
    handler, seen = _endpoint(content="A note.", flex="gone")
    client, slept = _waiting(handler, wait=30)
    client.complete("Write notes.", "Chapter.", tier="large")
    client.complete("Write notes.", "Chapter.", tier="large")
    assert [body["service_tier"] for body, _ in seen] == ["flex", "default", "default"]
    assert slept == []


def test_the_wait_is_bounded_like_the_setting():
    from app.config import Settings

    handler, _ = _busy(None)
    client = _client(handler)
    for wrong in (-1, FLEX_WAIT_MAX_SECONDS + 1):
        with pytest.raises(ValueError):
            client.use_flex_for_background(wait_seconds=wrong)
    assert client.background_flex is False
    assert Settings(_env_file=None, flex_wait_seconds=FLEX_WAIT_MAX_SECONDS).flex_wait_seconds == 120
    assert Settings(_env_file=None).flex_wait_seconds == 0
    for wrong in (-1, FLEX_WAIT_MAX_SECONDS + 1):
        with pytest.raises(ValueError):
            Settings(_env_file=None, flex_wait_seconds=wrong)


def test_copies_for_another_model_wait_the_same_way_and_share_a_refusal():
    handler, seen = _busy(1)
    client, slept = _waiting(handler, wait=30)
    reviewer = with_models(client, large="gpt-6.1-sol")
    assert reviewer.background_flex is True and reviewer.flex_wait_seconds == 30
    _look(reviewer)
    assert seen == ["flex", "flex"] and slept == [5.0]          # the original's sleep, once

    # A copy made before the provider refused Flex, and the original, both stop asking for it
    # once either has met the refusal.
    gone, sent = _endpoint(content="A note.", flex="gone")
    original, _ = _waiting(gone, wait=30)
    extractor = with_models(original, cheap="gpt-6-luna")
    reviewer = with_models(original, large="gpt-6.1-sol")
    extractor.complete("Write notes.", "Chapter.", tier="cheap")
    original.complete("Write notes.", "Chapter.", tier="large")
    reviewer.complete("Write notes.", "Chapter.", tier="large")
    assert [body["service_tier"] for body, _ in sent] == ["flex", "default", "default", "default"]
    assert original._flex_refused and extractor._flex_refused and reviewer._flex_refused
