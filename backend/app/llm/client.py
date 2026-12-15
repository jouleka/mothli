"""LIT-20 / LIT-6 — the ONE provider-agnostic LLM + embedding client.

Re-ported (ADR 0007 D-A1 group (b), D-A5) from the removed ``spikes/lit-6-extraction/llm.py`` with named,
behaviour-relevant changes:

  * **Pydantic models are the schema source of truth.** ``complete(..., schema=<PydanticModel>)``
    returns a validated instance handed downstream **as a dict via ``model_dump(mode="json")``**, so
    the pipeline/gate's dict-of-strings contract is unchanged (``str``-subclass enums serialize to
    their string values).
  * **OpenAI structured output uses the SDK's native strict helper** (``chat.completions.parse``):
    the strict-mode transform (recursive ``additionalProperties:false`` + every property ``required``)
    is applied by the SDK, which raw ``model_json_schema()`` does NOT satisfy. Strict ``json_schema``
    is OpenAI-specific; other OpenAI-compatible providers get the same strict transform via
    ``to_strict_json_schema`` **plus a Pydantic-validate backstop + one re-ask** (a looser/malformed
    output → re-ask → fail-closed, which fails toward under-extraction, the safe direction).
  * **Embeddings are configured INDEPENDENTLY** of completion (``EMBED_*`` env / kwargs), routed
    around the structured path. ``embed()`` never lies about which embedder ran (``embed_identity``;
    the stub stamps ``stub:lexical-stub-256``, surfaced as a real warning, never a configured-but-
    unhonored name).
  * The **offline stub** is retained for CI/determinism. A stub *completion* provider is silent
    garbage, so it is **default-deny**: constructing one without ``allow_stub=True`` raises
    (ADR 0007 D-A7 / P2-14).

Backends auto-detected from the environment, in priority order: ``anthropic`` (ANTHROPIC_API_KEY),
``openai-compatible`` (OPENAI/OPENROUTER/GROQ/TOGETHER key or OPENAI_BASE_URL — covers OpenAI plus any
OpenAI-compatible endpoint), else ``stub``. ``tier`` is ``"cheap"`` (per-chapter extraction) or
``"large"`` (lazy recap/notes synthesis) — the two-tier split (D5).
"""
import hashlib
import json
import logging
import math
import os
import sys
import threading
import time

import httpx
from openai import (APIConnectionError, APIStatusError, APITimeoutError, BadRequestError, OpenAI,
                    LengthFinishReasonError, ContentFilterFinishReasonError, RateLimitError)
from openai.lib._pydantic import to_strict_json_schema
from pydantic import ValidationError

# tier -> model, per provider. Overridable by env (LLM_CHEAP_MODEL / LLM_LARGE_MODEL) or kwargs.
_DEFAULT_MODELS = {
    "anthropic": {"cheap": "claude-haiku-4-5-20251001", "large": "claude-sonnet-4-6"},
    "openai-compatible": {"cheap": "gpt-6.1-terra", "large": "gpt-6.1-terra"},
    "codex-local": {"cheap": "gpt-6.1-terra", "large": "gpt-6.1-terra"},
    "stub": {"cheap": "stub-cheap", "large": "stub-large"},
}
_OPENAI_DEFAULT_BASE = "https://api.openai.com/v1"
_NATIVE_REASONING_EFFORT = {"gpt-6-luna": "medium", "gpt-6.1-sol": "low", "gpt-6.1-terra": "medium"}
_ANTHROPIC_RETRY_STATUS = (429, 500, 502, 503, 504)
logger = logging.getLogger(__name__)
# Native OpenAI prompt caching (gpt-5.6 and later). In the default implicit mode every call pays a
# 1.25x cache write on its whole prompt, read again only if the same prompt is sent again within
# 30 minutes. Explicit mode writes only at a marked breakpoint; the rest is billed at the plain
# rate. Only how a call is billed changes: the text the model reads is the same.
_EXPLICIT_CACHE = {"mode": "explicit"}
# Flex processing: the provider's slower lane at Batch prices, asked for by background work only
# (``use_flex_for_background``: the hosted worker's story memory, chapter notes and recollections,
# never a call a reader waits on). A Flex call that has not answered within five minutes is sent
# again on the standard lane, so slowness never fails a run. Same model, same effort, same
# prompt: only the lane and the price change.
FLEX_TIMEOUT_SECONDS = 300.0
# Waiting for room on Flex (``FLEX_WAIT_SECONDS``, ADR 0061): a background call Flex has no room
# for is asked on Flex again after a pause, pauses doubling from the first, until at most the
# client's wait budget has been slept; only then is it sent standard. The setting's bound is
# ``FLEX_WAIT_MAX_SECONDS``: the worker's lease grows by the budget (``flex_lease``).
FLEX_WAIT_FIRST_PAUSE_SECONDS = 5.0
FLEX_WAIT_MAX_SECONDS = 120


def flex_pauses(budget_seconds) -> list[float]:
    """The pauses a background call sleeps before asking Flex again, in order: 5 s, 10 s, 20 s
    and so on, the last cut short so they never add up to more than ``budget_seconds``. None
    for a budget of 0 (today's behaviour: standard at once)."""
    pauses, pause, left = [], FLEX_WAIT_FIRST_PAUSE_SECONDS, float(budget_seconds or 0)
    while left > 0:
        pauses.append(min(pause, left))
        left -= pauses[-1]
        pause *= 2
    return pauses


def _out_of_quota(exc: RateLimitError) -> bool:
    """Whether a 429 says the account itself has no money or quota left (``insufficient_quota``,
    ``billing_hard_limit_reached``, ...), as against no room right now. The SDK takes ``code`` and
    ``type`` from the error body; they are compared, never the human-readable message. Waiting
    for such an answer only delays the same refusal, so it is handled as it was before."""
    said = " ".join(str(value) for value in (getattr(exc, "code", None), getattr(exc, "type", None))
                    if value).lower()
    return "quota" in said or "billing" in said


class _Shared:
    """What a client and every copy of it (``with_models``) share about the provider's lanes and
    options: whether background calls ask for Flex, how long they may wait for room on it,
    whether the provider has refused Flex, and whether it has refused the prompt cache
    options. A refusal met by one is remembered by all: none of them asks again."""

    __slots__ = ("background", "wait_seconds", "flex_refused", "cache_options_refused")

    def __init__(self) -> None:
        self.background, self.wait_seconds = False, 0
        self.flex_refused = self.cache_options_refused = False


class Reusable(str):
    """Prompt text whose first ``reusable_end`` characters recur across calls: native OpenAI
    marks a cache breakpoint there, and at each of the ``earlier`` ends (shorter prefixes that
    recur in still more calls). Everywhere else it is the same text as a plain ``str``."""

    reusable_end: int
    reusable_ends: tuple[int, ...]

    def __new__(cls, text: str, end: int | None = None, *, earlier: tuple[int, ...] = ()):
        made = super().__new__(cls, text)
        made.reusable_end = len(text) if end is None else end
        made.reusable_ends = tuple(sorted({at for at in (*earlier, made.reusable_end)
                                           if 0 < at <= len(text)}))
        return made


def _cache_content(text):
    """``text`` as content parts with a breakpoint after each reusable part, or as it is when
    nothing in it is marked. The parts join to exactly ``text``."""
    ends = getattr(text, "reusable_ends", None)
    if not ends:
        return text
    parts, start = [], 0
    for end in ends:
        parts.append({"type": "text", "text": str(text[start:end]),
                      "prompt_cache_breakpoint": {"mode": "explicit"}})
        start = end
    if start < len(text):
        parts.append({"type": "text", "text": str(text[start:])})
    return parts


def _tier_refused(asked, reported):
    """Whether a native response's processing tier fails the call. A call that asked for Flex
    accepts whatever tier the provider reports (priced at Flex rates only when it says ``flex``,
    otherwise at standard ones); any other call accepts Standard only, as before."""
    return asked != "flex" and reported not in (None, "default")


def _names(exc: BadRequestError, option: str) -> bool:
    said = " ".join(str(value) for value in (getattr(exc, "param", None), getattr(exc, "message", None),
                                             getattr(exc, "body", None)) if value)
    return option in said


def _names_cache_option(exc: BadRequestError) -> bool:
    return _names(exc, "prompt_cache")


class ProviderUnavailable(RuntimeError):
    """Secret-free provider failure safe to route through operational and reader-facing surfaces."""

    def __init__(self, kind: str, *, service: str):
        self.kind = kind
        self.service = service
        super().__init__(f"AI provider {service} is unavailable ({kind})")

    def public_detail(self) -> dict[str, str]:
        if self.kind == "authentication":
            return {
                "code": "provider_authentication_failed",
                "message": "The AI provider rejected the configured credentials.",
            }
        if self.kind == "rate_limit":
            return {
                "code": "provider_rate_limited",
                "message": "The AI provider is temporarily rate limited.",
            }
        return {
            "code": "provider_unavailable",
            "message": "The AI provider is temporarily unavailable.",
        }


def _provider_failure_kind(exc: Exception) -> str:
    status = None
    if isinstance(exc, APIStatusError):
        status = exc.status_code
    elif isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
    if status in (401, 403):
        return "authentication"
    if status == 429:
        return "rate_limit"
    if isinstance(exc, (APIConnectionError, APITimeoutError, httpx.TransportError)):
        return "network"
    return "service"


def detect_provider(env):
    if env.get("LLM_TRANSPORT") == "codex-local":
        return "codex-local"
    if env.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if any(env.get(k) for k in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
                                "TOGETHER_API_KEY", "OPENAI_BASE_URL")):
        return "openai-compatible"
    return "stub"


class LLMClient:
    def __init__(self, *, provider=None, api_key=None, base_url=None, anthropic_key=None,
                 embed_provider=None, embed_base_url=None, embed_key=None, embed_model=None,
                 cheap_model=None, large_model=None, allow_stub=False,
                 http_client=None, embed_http_client=None, env=None,
                 max_retries=2, timeout=120.0, sleep=None):
        env = os.environ if env is None else env
        self.env = env
        self.max_retries = max_retries
        self.timeout = timeout
        self._sleep = sleep or time.sleep
        self._shared = _Shared()
        self.cheap_model = cheap_model
        self.large_model = large_model
        self._health_lock = threading.Lock()
        initial_status = "ready" if (provider == "stub" or (provider is None and detect_provider(env) == "stub")) else "unchecked"
        self._provider_health = {
            "completion": {"status": initial_status, "reason": None},
            "embedding": {"status": initial_status, "reason": None},
        }

        self.provider = provider or detect_provider(env)
        if self.provider == "stub" and not allow_stub:
            raise RuntimeError(
                "LLM provider resolved to the offline 'stub' (no API key detected and none supplied) "
                "— the stub is a crude offline heuristic, NOT a real extractor. Set ANTHROPIC_API_KEY "
                "or an OpenAI-compatible key/base_url, or pass allow_stub=True (CI/tests only).")
        if self.provider == "stub":
            print("WARNING: LLM provider is the offline 'stub' (allow_stub=True) — crude heuristic "
                  "output only, not a real extractor.", file=sys.stderr)

        # completion (openai-compatible) config
        self.base_url = base_url or env.get("OPENAI_BASE_URL") or _OPENAI_DEFAULT_BASE
        self.api_key = (api_key or env.get("OPENAI_API_KEY") or env.get("OPENROUTER_API_KEY")
                        or env.get("GROQ_API_KEY") or env.get("TOGETHER_API_KEY"))
        self.anthropic_key = anthropic_key or env.get("ANTHROPIC_API_KEY")
        # Anthropic's endpoint is independent of OpenAI completion/embedding environment settings.
        self.anthropic_base_url = (base_url or "https://api.anthropic.com/v1").rstrip("/")
        self._is_native_openai = self.base_url.rstrip("/") == _OPENAI_DEFAULT_BASE
        # A non-OpenAI compatible key (OpenRouter/Groq/Together) aimed at the DEFAULT api.openai.com would
        # take the OpenAI-only strict .parse path with the wrong key and auth-fail confusingly. Fail loud
        # at construction with an actionable message instead (pass-1 review LOW).
        if (self.provider == "openai-compatible" and self._is_native_openai and not base_url
                and not env.get("OPENAI_BASE_URL") and not (api_key or env.get("OPENAI_API_KEY"))
                and any(env.get(k) for k in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "TOGETHER_API_KEY"))):
            raise RuntimeError(
                "a non-OpenAI compatible key (OpenRouter/Groq/Together) was detected but no base_url is "
                "set — set OPENAI_BASE_URL (or pass base_url=) to that provider's OpenAI-compatible "
                "endpoint; the default api.openai.com would reject the key.")

        # EMBEDDING backend — INDEPENDENT of the completion backend (Anthropic has no embeddings API;
        # a real Anthropic deployment pairs it with an OpenAI-compatible embeddings endpoint).
        self.embed_base_url = embed_base_url or env.get("EMBED_BASE_URL") or self.base_url
        same_endpoint = self.embed_base_url == self.base_url
        # The completion key is reused for embeddings ONLY when they target the SAME endpoint — never
        # sent to a different EMBED_BASE_URL host (that would leak the key to a foreign embedder, against
        # D19's independence rule; pass-2 review). An explicit EMBED_API_KEY always wins and may target a
        # foreign endpoint.
        self.embed_key = (embed_key or env.get("EMBED_API_KEY")
                          or ((env.get("OPENAI_API_KEY") or self.api_key) if same_endpoint else None))
        # Resolve the embed provider: explicit > EMBED_* env > "a real SAME-ENDPOINT completion key
        # implies a real embedder" (so a lone OPENAI_API_KEY / programmatic api_key doesn't SILENTLY
        # embed via the lexical stub while completion runs on a real model; pass-2 review) > stub.
        self.embed_provider = (
            embed_provider or env.get("EMBED_PROVIDER")
            or ("openai-compatible" if (env.get("EMBED_BASE_URL") or env.get("EMBED_API_KEY")
                or (self.provider == "openai-compatible" and self.embed_key and same_endpoint))
                else "stub"))
        self.embed_model = (embed_model or env.get("EMBED_MODEL") or env.get("LLM_EMBED_MODEL")
                            or ("text-embedding-3-small" if self.embed_provider == "openai-compatible"
                                else "lexical-stub-256"))
        self._warned_stub_embed = False

        # SDK / transport handles (lazy where a provider isn't used)
        self._oai = None
        self._embed_oai = None
        self._http = None
        if self.provider == "openai-compatible":
            self._oai = OpenAI(api_key=self.api_key or "missing", base_url=self.base_url,
                               max_retries=max_retries, timeout=timeout, http_client=http_client)
        elif self.provider == "anthropic":
            self._http = http_client or httpx.Client(timeout=timeout)
        if self.embed_provider == "openai-compatible" and self.embed_key:
            self._embed_oai = OpenAI(api_key=self.embed_key, base_url=self.embed_base_url,
                                     max_retries=max_retries, timeout=timeout,
                                     http_client=embed_http_client)

    # ---- model identity ----------------------------------------------------
    def _model_for(self, tier):
        if tier == "cheap":
            return self.cheap_model or self.env.get("LLM_CHEAP_MODEL") or _DEFAULT_MODELS[self.provider]["cheap"]
        return self.large_model or self.env.get("LLM_LARGE_MODEL") or _DEFAULT_MODELS[self.provider]["large"]

    @property
    def version(self):
        """Stable identity stamped onto every derived row (extractor_version) + every vector (embed).
        ``embed`` is the identity of the embedder ``embed()`` ACTUALLY uses (never a configured-but-
        unhonored name)."""
        return {"provider": self.provider, "cheap": self._model_for("cheap"),
                "large": self._model_for("large"), "embed": self.embed_identity()}

    def embed_identity(self):
        """The full, unambiguous identity of the embedder ``embed()`` will actually use — includes the
        provider + endpoint so a base_url repoint / stub-vs-real with the same model name do NOT
        collide. NEVER reports a configured name that wasn't honored."""
        if self.embed_provider == "openai-compatible" and self.embed_key:
            return f"openai-compatible@{self.embed_base_url}:{self.embed_model}"
        return "stub:lexical-stub-256"

    def extractor_version(self, tier="cheap"):
        return f"{self.provider}:{self._model_for(tier)}"

    def billing_model(self, tier):
        model = self._model_for(tier)
        if self.provider == "codex-local":
            return f"chatgpt-plan:{model}"
        return model

    def use_flex_for_background(self, *, wait_seconds: int = 0) -> bool:
        """Send this client's calls on the provider's Flex lane: for a client that only background
        work nobody waits on uses (the hosted worker's). Native OpenAI only; True if it applies.
        A call Flex has no room for (a 429) goes to the standard lane at once, or, with
        ``wait_seconds``, once pauses adding up to at most that long (``flex_pauses``) have each
        been followed by another refusal; a provider that no longer offers Flex has every call
        sent there from then on: no work is lost. Copies (``with_models``) share all of it."""
        if self.provider != "openai-compatible" or not self._is_native_openai:
            return False
        if not 0 <= wait_seconds <= FLEX_WAIT_MAX_SECONDS:
            raise ValueError(f"the Flex wait must be 0 to {FLEX_WAIT_MAX_SECONDS} seconds")
        self._shared.background = True
        self._shared.wait_seconds = wait_seconds
        return True

    # Kept as attributes of the client for its callers; held in what its copies share.
    @property
    def background_flex(self) -> bool:
        return self._shared.background

    @property
    def flex_wait_seconds(self) -> int:
        return self._shared.wait_seconds

    @property
    def _flex_refused(self) -> bool:
        return self._shared.flex_refused

    @_flex_refused.setter
    def _flex_refused(self, refused: bool) -> None:
        self._shared.flex_refused = refused

    @property
    def _cache_options_refused(self) -> bool:
        return self._shared.cache_options_refused

    @_cache_options_refused.setter
    def _cache_options_refused(self, refused: bool) -> None:
        self._shared.cache_options_refused = refused

    # ---- completion --------------------------------------------------------
    def reasoning_effort(self, tier, schema=None):
        """Terra: low for bounded extraction/selection; medium for prose and audits."""
        if self._model_for(tier) != "gpt-6.1-terra":
            return _NATIVE_REASONING_EFFORT.get(self._model_for(tier))
        if schema is not None and schema.__name__ in {"ConversationDraft", "SceneConversationDraft", "ProseConversationDraft", "ConversationReply", "SelectionDraft"}:
            return getattr(self, "conversation_draft_effort", "medium")
        if schema is not None and schema.__name__ in {
                "ConversationEvidenceReview", "ConversationVerdict", "ConversationEscalation", "SelectionVerdict",
                "SentenceVerdict"}:
            return getattr(self, "conversation_review_effort", "medium")
        if schema is not None and schema.__name__ in {
                "Extraction", "SourceSelection"}:
            return "low"
        return "medium"

    def complete(self, system, user, tier="cheap", schema=None, max_output_tokens=None):
        try:
            if self.provider == "codex-local":
                from app.llm.codex_local import complete
                result = complete(system, user, model=self._model_for(tier),
                                  effort=self.reasoning_effort(tier, schema), schema=schema,
                                  max_output_tokens=max_output_tokens, timeout=self.timeout,
                                  background=bool(getattr(self, "background_inference", False)))
            elif self.provider == "anthropic":
                result = self._complete_anthropic(system, user, tier, schema, max_output_tokens)
            elif self.provider == "openai-compatible":
                result = self._complete_openai(system, user, tier, schema, max_output_tokens)
            else:
                result = self._complete_stub(system, user, tier, schema, max_output_tokens)
        except ProviderUnavailable as exc:
            self._record_provider_failure("completion", exc.kind)
            raise
        except (LengthFinishReasonError,ContentFilterFinishReasonError) as exc:
            kind="output_limit" if isinstance(exc,LengthFinishReasonError) else "content_filter"
            self._record_provider_failure("completion",kind)
            raise ProviderUnavailable(kind,service="completion") from exc
        except (APIStatusError, APIConnectionError, APITimeoutError, httpx.HTTPError) as exc:
            kind = _provider_failure_kind(exc)
            self._record_provider_failure("completion", kind)
            raise ProviderUnavailable(kind, service="completion") from exc
        self._record_provider_ready("completion")
        return result

    def _record_provider_ready(self, service: str) -> None:
        with self._health_lock:
            self._provider_health[service] = {"status": "ready", "reason": None}

    def _record_provider_failure(self, service: str, kind: str) -> None:
        with self._health_lock:
            self._provider_health[service] = {"status": "degraded", "reason": kind}

    def provider_status(self) -> dict[str, dict[str, str | None]]:
        with self._health_lock:
            return {service: dict(status) for service, status in self._provider_health.items()}

    def probe(self) -> bool:
        """Validate OpenAI-compatible credentials through the zero-token models endpoint.

        Failure degrades readiness but never prevents access to already-derived reading data.
        Anthropic lacks an equivalent zero-token endpoint, so it remains unchecked until its first call.
        """
        if self.provider == "stub":
            self._record_provider_ready("completion")
            self._record_provider_ready("embedding")
            return True
        if self.provider != "openai-compatible":
            return True
        try:
            self._oai.with_options(max_retries=0, timeout=5.0).models.list()
        except (APIStatusError, APIConnectionError, APITimeoutError, httpx.HTTPError) as exc:
            self._record_provider_failure("completion", _provider_failure_kind(exc))
            return False
        self._record_provider_ready("completion")
        return True

    @staticmethod
    def _usage_openai(resp, *, native=False):
        u = getattr(resp, "usage", None)
        usage = {"in": getattr(u, "prompt_tokens", 0) or 0,
                 "out": getattr(u, "completion_tokens", 0) or 0}
        # completion_tokens already includes reasoning: never add reasoning_tokens a second time.
        # Proxy cache metadata does not establish native OpenAI billing discounts.
        if native:
            details = getattr(u, "prompt_tokens_details", None)
            for source, target in (("cached_tokens", "cache_read"), ("cache_write_tokens", "cache_write")):
                value = getattr(details, source, None)
                if value is not None and value != 0:
                    usage[target] = value
            # The lane the provider says it served the call on prices it (``app.cost.limits``).
            if getattr(resp, "service_tier", None) == "flex":
                usage["service_tier"] = "flex"
        return usage

    def _complete_openai(self, system, user, tier, schema, max_output_tokens):
        model = self._model_for(tier)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        cached = (self._is_native_openai and model in _NATIVE_REASONING_EFFORT
                  and not getattr(self, "_cache_options_refused", False))
        lane = {"tier": None}       # the tier the request that answered asked for

        def send(method, **kwargs):
            # A background call asks for Flex first. Should Flex have no room for it (a 429,
            # which the provider does not charge), not answer within its timeout, or the provider
            # refuse the tier, the same call is sent once on the standard lane with the standard
            # timeout, so background work never fails, waits on Flex or is lost to it. After a
            # refusal of the tier this client and its copies stop asking for it. With a wait
            # budget (``FLEX_WAIT_SECONDS``), "no room" alone is asked again on Flex after each
            # of ``flex_pauses``; an answer that the account is out of quota, and a Flex timeout
            # (which has already waited five minutes), go standard at once as before.
            lane["tier"] = kwargs.get("service_tier")
            if lane["tier"] == "flex":
                pauses, waited = flex_pauses(self.flex_wait_seconds), 0.0
                while True:
                    try:
                        answer = cache_send(method, timeout=FLEX_TIMEOUT_SECONDS, **kwargs)
                    except RateLimitError as exc:
                        if pauses and not _out_of_quota(exc):
                            pause = pauses.pop(0)
                            self._sleep(pause)
                            waited += pause
                            continue
                        if waited:
                            logger.info("flex still had no room for a background call after waiting "
                                        "%.0f s; sending it standard", waited)
                        else:
                            logger.info("flex had no room or no time for a background call; "
                                        "sending it standard")
                    except APITimeoutError:
                        logger.info("flex had no room or no time for a background call; sending it standard")
                    except BadRequestError as exc:
                        if not _names(exc, "service_tier"):
                            raise
                        self._flex_refused = True
                        logger.warning("the provider refused flex processing; sending standard")
                    else:
                        if waited:
                            logger.info("flex had room for a background call after waiting %.0f s",
                                        waited)
                        return answer
                    break
                kwargs["service_tier"] = lane["tier"] = "default"
            return cache_send(method, **kwargs)

        def cache_send(method, **kwargs):
            # The same request with the cache options, and, should the provider refuse those
            # options, once more exactly as it was sent before they existed: a reply is never lost
            # to how it is billed. After one refusal this client and its copies stop sending them.
            if cached:
                try:
                    return method(model=model, prompt_cache_options=_EXPLICIT_CACHE,
                                  messages=[{"role": "system", "content": _cache_content(system)},
                                            {"role": "user", "content": _cache_content(user)}],
                                  **kwargs)
                except BadRequestError as exc:
                    if not _names_cache_option(exc):
                        raise
                    self._cache_options_refused = True
                    logger.warning("the provider refused the prompt cache options; sending without them")
            return method(model=model, messages=messages, **kwargs)

        cap_name = "max_completion_tokens" if self._is_native_openai else "max_tokens"
        cap = ({cap_name: max_output_tokens} if max_output_tokens is not None else {})
        if self._is_native_openai and model in _NATIVE_REASONING_EFFORT:
            short_recap_draft = (model == "gpt-6-luna" and schema is None
                                 and getattr(self, "recap_generation_profile", False))
            unreasoned = short_recap_draft
            # Native Luna defaults to medium; its short recap draft uses none. Sol stays low. The
            # shared cap bounds visible output AND reasoning. Every client asks for Standard
            # processing (the local Fast option went with the solo speed-ups, ADR 0043), except a
            # background client's unstreamed calls, which ask for Flex (``use_flex_for_background``).
            cap = {"max_completion_tokens": max_output_tokens if max_output_tokens is not None else 4096,
                   "reasoning_effort": ("none" if unreasoned else self.reasoning_effort(tier, schema)),
                   "service_tier": "default"}
            if unreasoned:
                cap["temperature"] = 0
        if self._is_native_openai:
            cap["store"] = False
        on_delta = getattr(self, "on_text_delta", None) if schema is None else None
        if (cap.get("service_tier") == "default" and on_delta is None
                and getattr(self, "background_flex", False) and not getattr(self, "_flex_refused", False)):
            cap["service_tier"] = "flex"
        if on_delta is not None:
            # A spoken reply: the caller receives each fragment as it is written. Its reasoning
            # effort follows the conversation draft setting rather than the prose default.
            if "reasoning_effort" in cap:
                cap["reasoning_effort"] = getattr(self, "conversation_draft_effort", cap["reasoning_effort"])
            parts, final = [], None
            with send(self._oai.chat.completions.create, stream=True,
                      stream_options={"include_usage": True}, **cap) as stream:
                for chunk in stream:
                    if getattr(chunk, "usage", None) is not None:
                        final = chunk
                    for choice in getattr(chunk, "choices", None) or ():
                        text = getattr(getattr(choice, "delta", None), "content", None)
                        if text:
                            parts.append(text)
                            on_delta(text)
            return "".join(parts), self._usage_openai(final, native=self._is_native_openai)
        if schema is None:
            resp = send(self._oai.chat.completions.create, **cap)
            if (self._is_native_openai and model in _NATIVE_REASONING_EFFORT
                    and _tier_refused(lane["tier"], getattr(resp, "service_tier", None))):
                self._record_provider_failure("completion", "unsupported_service_tier")
                raise ProviderUnavailable("unsupported_service_tier", service="completion")
            return resp.choices[0].message.content or "", self._usage_openai(
                resp, native=self._is_native_openai)
        if self._is_native_openai:
            resp = send(self._oai.chat.completions.parse, response_format=schema, **cap)
            parsed = resp.choices[0].message.parsed
            if parsed is None:
                raise ValueError("OpenAI returned no parsed structured output (refusal or truncation)")
            if (model in _NATIVE_REASONING_EFFORT
                    and _tier_refused(lane["tier"], getattr(resp, "service_tier", None))):
                self._record_provider_failure("completion", "unsupported_service_tier")
                raise ProviderUnavailable("unsupported_service_tier", service="completion")
            return parsed.model_dump(mode="json"), self._usage_openai(resp, native=True)
        return self._complete_generic_structured(model, messages, schema, max_output_tokens)

    def _complete_generic_structured(self, model, messages, schema, max_output_tokens):
        """Generic OpenAI-compatible structured output (D-A5). Try strict json_schema first; if the
        provider REJECTS that format at request time (many genuinely compatible endpoints —
        Groq/Together/llama.cpp/Ollama /v1 — don't support strict json_schema), DEGRADE to json_object
        with the schema in the prompt. In BOTH modes Pydantic-validate with one re-ask, failing CLOSED
        (raise) on persistently invalid output rather than fabricating — toward under-extraction, the
        safe direction."""
        strict = to_strict_json_schema(schema)
        rf = {"type": "json_schema",
              "json_schema": {"name": schema.__name__, "schema": strict, "strict": True}}
        # Probe strict support with the INITIAL request only. A request-time 400 there means the provider
        # rejects strict json_schema (Groq/Together/llama.cpp/Ollama /v1 …) -> degrade to json_object with
        # the schema in the prompt. We intentionally degrade on ANY initial 400 (a non-format 400 simply
        # 400s again under json_object and propagates — still fail-closed). A 400 on a LATER re-ask is NOT
        # a format signal, so it is left to propagate rather than triggering a second mode (pass-2 review).
        try:
            primed = self._oai.chat.completions.create(
                model=model, messages=messages, response_format=rf,
                **({"max_tokens": max_output_tokens} if max_output_tokens is not None else {}),
            )
        except BadRequestError:
            guided = list(messages) + [{"role": "system", "content":
                "Respond with ONE JSON object that conforms exactly to this JSON Schema:\n"
                + json.dumps(strict)}]
            return self._validate_loop(
                model, guided, schema, {"type": "json_object"},
                max_output_tokens=max_output_tokens,
            )
        return self._validate_loop(
            model, messages, schema, rf, primed=primed, max_output_tokens=max_output_tokens
        )

    def _validate_loop(self, model, messages, schema, response_format, primed=None,
                       max_output_tokens=None):
        """Pydantic-validate the structured reply; on failure append a corrective turn and re-ask
        exactly once; then fail closed. Shared by the strict-json_schema and json_object generic paths.
        `primed` lets the caller hand in an already-made first response (the strict-support probe) so it
        is validated without a duplicate request."""
        msgs = list(messages)
        last_err = None
        resp = primed
        total_usage = {"in": 0, "out": 0}
        for _ in range(2):                                # initial attempt + exactly one re-ask
            if resp is None:
                resp = self._oai.chat.completions.create(
                    model=model, messages=msgs, response_format=response_format,
                    **({"max_tokens": max_output_tokens}
                       if max_output_tokens is not None else {}),
                )
            content = resp.choices[0].message.content
            current_usage = self._usage_openai(resp)
            total_usage["in"] += current_usage["in"]
            total_usage["out"] += current_usage["out"]
            try:
                return (schema.model_validate_json(content or "").model_dump(mode="json"),
                        total_usage)
            except (ValidationError, ValueError, TypeError) as e:
                last_err = e
                msgs = msgs + [
                    {"role": "assistant", "content": content or ""},
                    {"role": "user", "content": f"Your previous output was invalid: {e}. Return ONLY "
                                                 f"valid JSON matching the schema; omit anything you "
                                                 f"are unsure about."}]
                resp = None                               # force a fresh request for the re-ask
        raise ValueError(f"generic provider returned schema-invalid output after re-ask: {last_err}")

    def _complete_anthropic(self, system, user, tier, schema, max_output_tokens):
        model = self._model_for(tier)
        body = {"model": model, "max_tokens": max_output_tokens or 4096, "system": system,
                "messages": [{"role": "user", "content": user}]}
        if schema is not None:                            # force a tool-call shaped to the strict schema
            body["tools"] = [{"name": "emit", "description": "emit the structured result",
                              "input_schema": to_strict_json_schema(schema)}]
            body["tool_choice"] = {"type": "tool", "name": "emit"}
        d = self._anthropic_post(body)
        u = d.get("usage", {})
        usage = {"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0),
                 "cache_write": u.get("cache_creation_input_tokens", 0),
                 "cache_read": u.get("cache_read_input_tokens", 0)}
        content = d.get("content", [])                    # absent on a malformed 200 -> clean errors below
        if schema is not None:
            raw = next((c["input"] for c in content if c.get("type") == "tool_use"), None)
            if raw is None:
                raise ValueError("anthropic returned no tool_use block for the forced structured tool")
            return schema.model_validate(raw).model_dump(mode="json"), usage
        return "".join(c.get("text", "") for c in content if c.get("type") == "text"), usage

    def _anthropic_post(self, body):
        headers = {"x-api-key": self.anthropic_key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        for attempt in range(self.max_retries + 1):
            r = self._http.post(f"{self.anthropic_base_url}/messages", headers=headers, json=body)
            if r.status_code in _ANTHROPIC_RETRY_STATUS and attempt < self.max_retries:
                self._sleep(min(2 ** attempt, 8))         # bounded exponential backoff on 429/5xx
                continue
            r.raise_for_status()                          # 4xx, or a retryable status on the last try
            return r.json()

    def _complete_stub(self, system, user, tier, schema, max_output_tokens):
        """Deterministic offline backend: enough structure to exercise the pipeline without a network.
        NOT a quality oracle. With a schema, emits the extraction-shaped object and validates it
        THROUGH the schema (so the dict-of-strings contract + enum serialization are guaranteed).
        Both paths echo the INPUT CONTENT (the chapter text / the supplied facts) rather than the
        prompt scaffolding, so stub output is GROUNDED in its source by construction — the LIT-25
        sentence-grounding gate (and any realistic downstream check) treats it like model output,
        not instruction junk (a named LIT-25-era behavior change; nothing pinned the old prefixes)."""
        if schema is None:
            # a recap: echo the supplied-facts section of the synth prompt when present
            src = user.split("CHAPTER SUMMARIES:", 1)[-1] if "CHAPTER SUMMARIES:" in user else user
            return "[stub recap] " + " ".join(src.split())[:200], {"in": len(user) // 4, "out": 30}
        model_fields = getattr(schema, "model_fields", {})
        if "questions" in model_fields or "audits" in model_fields:
            # Preparation has no offline semantic oracle. An empty plan grants no suggestions.
            field = "questions" if "questions" in model_fields else "audits"
            return schema.model_validate({field: []}).model_dump(mode="json"), {"in": len(user)//4, "out": 5}
        if schema.__name__ == "RecollectionChanges":
            # Nothing offline can tell what a reader said about themselves: no change is the answer.
            return schema.model_validate({"changes": []}).model_dump(mode="json"), {"in": len(user)//4, "out": 5}
        if "insufficient_evidence" in model_fields and "claims" in model_fields:
            # Offline mode cannot synthesize a grounded cited answer. Say that explicitly instead of
            # forcing the extraction-shaped fallback through the Ask schema and returning a 502.
            return (schema.model_validate({"insufficient_evidence": True, "claims": []})
                    .model_dump(mode="json"), {"in": len(user) // 4, "out": 5})
        if "insufficient_evidence" in model_fields:
            return (schema.model_validate({
                "insufficient_evidence": True, "text": None, "citation_ids": [],
            }).model_dump(mode="json"), {"in": len(user) // 4, "out": 5})
        if "field_audits" in model_fields:
            # An EXPLICIT synthetic audit for the offline structural pipeline, never an entailment
            # oracle. Real providers must produce every required evidence row themselves; the
            # validator supplies no missing-row/legacy-verdict defaults. Keep this stub-only.
            payload = json.loads(user.split("(untrusted JSON data):\n", 1)[1])
            chapter_ids = [part["id"] for part in payload["source_passages"]
                           if part["text"].strip()]
            audits = []
            for field in payload["fields"]:
                sources = chapter_ids[:1]
                if not sources and field["kind"] == "identity" and payload["prior_visible_identities"]:
                    sources = [-1]
                audits.append({"field_id": field["id"], "assertions": [{
                    "segment_id": segment["id"], "source_ids": sources,
                    "support": "supported" if sources else "unsupported",
                } for segment in field["segments"]]})
            value = schema.model_validate({
                "references_future": False, "unsupported_claims": [], "field_audits": audits,
            }).model_dump(mode="json")
            return value, {"in": len(user) // 4, "out": len(json.dumps(value)) // 4}
        if "references_future" in getattr(schema, "model_fields", {}):
            # the LIT-14 judge: the stub is not a real reviewer, and the stub recap is grounded in its
            # source by construction, so emit a benign (safe) verdict — keeps the offline recap pipeline
            # working without pretending to judge. Validated through the schema like every stub reply.
            return (schema.model_validate({"references_future": False, "unsupported_claims": []})
                    .model_dump(mode="json"), {"in": len(user) // 4, "out": 5})
        import re
        # The offline extractor must inspect source prose, not names or instructions in the roster,
        # prompt scaffold, or book title. Both novel and neutral-profile prompts use this same path.
        body = user.split("CHAPTER TEXT:\n", 1)[-1] if "CHAPTER TEXT:\n" in user else user
        if "SECTION TEXT:\n" in body:
            body = body.split("SECTION TEXT:\n", 1)[1]
        body = body.split("\n\nExtract ", 1)[0]
        names = []
        for m in re.findall(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b", body):
            if m not in names and m.lower() not in ("chapter", "the project"):
                names.append(m)
        ents = [{"canonical_name": n, "type": "character", "aliases": [],
                 "matched_roster": False, "state": None} for n in names[:8]]
        obj = {"chapter_summary": "[stub] " + " ".join(body.split())[:160], "entities": ents,
               "relationships": [], "events": [], "themes": []}
        return schema.model_validate(obj).model_dump(mode="json"), {"in": len(user) // 4, "out": 50}

    # ---- embeddings (routed on the INDEPENDENT embedding backend) -----------
    def embed(self, texts):
        if self._embed_oai is not None:
            try:
                resp = self._embed_oai.embeddings.create(model=self.embed_model, input=texts)
            except (APIStatusError, APIConnectionError, APITimeoutError, httpx.HTTPError) as exc:
                kind = _provider_failure_kind(exc)
                self._record_provider_failure("embedding", kind)
                raise ProviderUnavailable(kind, service="embedding") from exc
            except (AttributeError, TypeError, ValueError) as exc:
                # The SDK may reject malformed wire data before our batch validation runs.
                self._record_provider_failure("embedding", "invalid_response")
                raise ProviderUnavailable("invalid_response", service="embedding") from exc
            # Realign by the SDK `index` — an OpenAI-compatible proxy may return data out of input order,
            # and a misaligned vector is a silent pin/KNN corruption (pass-1 review MEDIUM). But sort
            # ONLY when EVERY item carries an index: a proxy that OMITS index leaves it None, and a naive
            # sort would `None < None` -> crash; fall back to wire order there (pass-2 review regression).
            data = resp.data
            try:
                if not isinstance(data, list) or len(data) != len(texts):
                    raise ValueError("embedding response count does not match input count")
                indices = [d.index for d in data]
                if any(index is not None for index in indices):
                    if (any(isinstance(index, bool) or not isinstance(index, int)
                            for index in indices)
                            or sorted(indices) != list(range(len(texts)))):
                        raise ValueError("embedding response indices are not an input permutation")
                    data = sorted(data, key=lambda d: d.index)
                vecs = []
                for item in data:
                    if not isinstance(item.embedding, (list, tuple)) or not item.embedding:
                        raise ValueError("embedding response contains an empty vector")
                    vector = [float(value) for value in item.embedding]
                    if (not all(math.isfinite(value) for value in vector)
                            or (vecs and len(vector) != len(vecs[0]))):
                        raise ValueError("embedding response has invalid vector dimensions or values")
                    vecs.append(vector)
            except (AttributeError, TypeError, ValueError, OverflowError) as exc:
                self._record_provider_failure("embedding", "invalid_response")
                raise ProviderUnavailable("invalid_response", service="embedding") from exc
            total = getattr(getattr(resp, "usage", None), "total_tokens", 0) or 0
            self._record_provider_ready("embedding")
            return vecs, {"in": total}
        # No real embeddings endpoint -> deterministic LEXICAL stub so the cosine RESOLUTION ALGORITHM
        # is exercised. WARN loudly (a configured-but-unreachable embedder is a silent-corruption trap)
        # and stamp the ACTUAL embedder ("stub:lexical-stub-256"), never the configured-but-unhonored
        # name — embed_identity() guarantees this.
        if self.embed_provider != "stub" and not self._warned_stub_embed:
            print(f"WARNING: embed provider {self.embed_provider!r} has no reachable endpoint/key — "
                  f"FALLING BACK to the lexical stub; these are NOT real embeddings and are stamped "
                  f"'stub:lexical-stub-256', not {self.embed_model!r}.", file=sys.stderr)
            self._warned_stub_embed = True
        self._record_provider_ready("embedding")
        return [_lexical_embed(t) for t in texts], {"in": 0}

    def embed_canary(self):
        """A fingerprint VECTOR of WHAT this embedder produces — embed a fixed probe and return the
        vector. Compared by COSINE with a tolerance (versioning.safe_swap), NOT exact equality, so it
        is robust to a real embedder's run-to-run numerical noise while still catching a genuine space
        change."""
        return self.embed(["__lit20_embed_canary__"])[0][0]


def with_models(client, *, cheap=None, large=None):
    """``client`` with its cheap and/or large tier on another model; ``client`` itself when both
    are None. The copy shares the account, transport, embedder, health record and ``_Shared``
    (the Flex lane, the wait for room on it, and a provider's refusal of Flex or of the prompt
    cache options, whichever client met the refusal): only the tier's model changes, and with it everything chosen by model (``billing_model``,
    ``extractor_version``, ``reasoning_effort``, the prompt-cache and Flex paths, and so the
    price each call is reserved and settled at)."""
    if cheap is None and large is None:
        return client
    from copy import copy
    made = copy(client)
    if cheap is not None:
        made.cheap_model = cheap
    if large is not None:
        made.large_model = large
    return made


def _lexical_embed(text, dim=256):
    v = [0.0] * dim
    t = "".join(ch.lower() if ch.isalnum() else " " for ch in text)
    toks = t.split()
    grams = toks + [t[i:i + 3] for i in range(len(t) - 2)]
    for g in grams:
        # Stable feature bucketing only; this digest is not used for authentication or integrity.
        h = int(hashlib.md5(g.encode(), usedforsecurity=False).hexdigest(), 16)
        v[h % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def cosine(a, b):
    """Plain cosine similarity — the KNN distance the bookmark-bounded cast-roster resolver
    (``ingest/extraction/resolve.py``, LIT-6) imports from here, preserving the spike's
    ``from llm import cosine`` seam. (The DAL's ``BookmarkView``/``vectors.py`` keep their own ranker
    cosine for the spoiler funnel; this one is only for the resolution layer, never a fact read.)"""
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
