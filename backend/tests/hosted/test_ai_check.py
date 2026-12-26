"""The check that Mothli's AI accounts still answer (``app.hosted.ai_check``), over the real
clients with a stand-in network: no account is called and nothing is paid."""

from __future__ import annotations

import json

import httpx
import pytest

from app.hosted.ai_check import PAUSES, check
from app.llm.client import LLMClient
from app.llm.jev import JevClient

WRITER, CHECKER = "writer (openai-compatible)", "checker (typesafe)"


def wrote(request):
    return httpx.Response(200, json={
        "id": "test", "object": "chat.completion", "created": 0,
        "model": json.loads(request.content)["model"], "service_tier": "default",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": "OK"}}],
        "usage": {"prompt_tokens": 30, "completion_tokens": 5, "total_tokens": 35}})


def judged(_request):
    return httpx.Response(200, json={
        "model": "jev-1.13.0", "answers": {"ok": {"type": "noul", "noul": 0.99}},
        "usage": {"input_tokens": 10, "output_tokens": 3}})


def refused(status, code):
    return lambda _request: httpx.Response(status, json={
        "error": {"message": "refused sk-canary", "type": code, "code": code}})


def ran(writer, checker):
    """(what ``check`` found, the calls each account got, the pauses slept)."""
    calls, slept = {WRITER: [], CHECKER: []}, []

    def network(name, handler):
        def answer(request):
            calls[name].append(json.loads(request.content))
            return handler(request)
        return httpx.MockTransport(answer)

    client = LLMClient(provider="openai-compatible", api_key="synthetic", env={}, max_retries=0,
                       http_client=httpx.Client(transport=network(WRITER, writer)))
    client.jev = JevClient(api_key="synthetic", transport=network(CHECKER, checker))
    return check(client, slept.append), calls, slept


def test_both_accounts_answer_one_small_call_each():
    found, calls, slept = ran(wrote, judged)
    assert found == (f"{WRITER}: answers; {CHECKER}: answers", True)
    assert [len(made) for made in calls.values()] == [1, 1] and slept == []
    assert calls[WRITER][0]["max_completion_tokens"] == 256


@pytest.mark.parametrize("writer,checker,line", [
    (refused(429, "insufficient_quota"), judged, f"{WRITER}: no credit left; {CHECKER}: answers"),
    (refused(401, "invalid_api_key"), judged, f"{WRITER}: the key is refused; {CHECKER}: answers"),
    (wrote, refused(402, "no_credits"), f"{WRITER}: answers; {CHECKER}: no credit left"),
])
def test_a_refused_account_is_named_at_once_and_never_asked_again(writer, checker, line):
    """The free models endpoint still answers for an account with no credit (16 December 2026)."""
    found, calls, slept = ran(writer, checker)
    assert found == (line, False)
    assert [len(made) for made in calls.values()] == [1, 1] and slept == []


def test_an_outage_is_asked_three_times_and_a_lost_or_garbled_answer_is_no_alert():
    found, calls, slept = ran(refused(503, "server_error"), judged)
    assert found == (f"{WRITER}: no usable answer (service); {CHECKER}: answers", False)
    assert len(calls[WRITER]) == 3 and slept == list(PAUSES)

    answers = iter([refused(429, "rate_limit_exceeded"),
                    lambda _request: httpx.Response(200, text="<html>a proxy's page</html>"), wrote])
    found, _calls, slept = ran(lambda request: next(answers)(request), judged)
    assert found[1] is True and slept == list(PAUSES)
