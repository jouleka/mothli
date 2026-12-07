"""The public pages' server half (ADR 0045 step 8), without a database: who runs Mothli, from the
settings; the plan's two prices, read from Paddle's catalog by Mothli's own price ids only; one
public read, ``GET /api/site``, signed out; and the browser's security policy, unchanged. Paddle
is stood in for everywhere: nothing here calls it."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.hosted.site import FAILED_SECONDS, FRESH_SECONDS, PlanFigures
from tests.hosted.test_billing import (
    CHECKOUT_URL,
    KEY,
    OPERATOR,
    paddle_settings,
)
from tests.hosted.test_companion_stream_settings import _SignedIn
from tests.hosted.test_paddle_messages_postgres import MONTHLY, SECRET, YEARLY, YEARLY_NEW
from tests.hosted.test_platform_pays import _Tenant

ROOT = Path(__file__).resolve().parents[3]
BILLING_DSN = "postgresql://unused.invalid/b"
PADDLE = dict(paddle_webhook_secret=SECRET, paddle_price_monthly=MONTHLY,
              paddle_price_yearly=f"{YEARLY_NEW},{YEARLY}", hosted_billing_dsn=BILLING_DSN)
KEYED = {**PADDLE, "paddle_api_key": KEY, **OPERATOR}


FREEMIUS = {**OPERATOR, "hosted_billing_dsn": BILLING_DSN, "freemius_mode": "sandbox",
            "freemius_secret_key": "test", "freemius_api_key": "test"}
FIGURES = {"currency": "USD", "monthly": "1299", "yearly": "7999"}


def test_sandbox_sales_require_provider_parameters_but_paused_webhooks_do_not():
    assert not paddle_settings(**FREEMIUS).freemius_checkout_enabled
    with pytest.raises(ValidationError, match="FREEMIUS_SANDBOX_TOKEN"):
        paddle_settings(**FREEMIUS, freemius_checkout_enabled=True)


# ---- the operator's details ---------------------------------------------------------------------

def test_the_operators_details_are_plain_text_and_one_address_and_named_when_refused() -> None:
    """The break it catches: the template's placeholder, markup, a second line or something that
    is not an address published as who runs Mothli; a refusal printing the value. Spaces around
    a value are not printed."""
    settings = paddle_settings(operator_legal_name="  Example Reading Ltd ",
                               operator_country="Ireland",
                               operator_contact_email=" hello@reader.example ")
    assert settings.operator_legal_name == "Example Reading Ltd"
    assert settings.operator_contact_email == "hello@reader.example"
    assert settings.operator_published()
    assert not paddle_settings().operator_published()
    assert not paddle_settings(**{**OPERATOR, "operator_country": ""}).operator_published()
    for change, named in (
            ({"operator_legal_name": "OWNER_MUST_FILL_IN"}, "OPERATOR_LEGAL_NAME"),
            ({"operator_legal_name": "<b>Example</b>"}, "OPERATOR_LEGAL_NAME"),
            ({"operator_legal_name": "Example\nReading"}, "OPERATOR_LEGAL_NAME"),
            ({"operator_legal_name": "x" * 201}, "OPERATOR_LEGAL_NAME"),
            ({"operator_country": "owner_must_fill_in"}, "OPERATOR_COUNTRY"),
            ({"operator_country": "I"}, "OPERATOR_COUNTRY"),
            ({"operator_contact_email": "OWNER_MUST_FILL_IN"}, "OPERATOR_CONTACT_EMAIL"),
            ({"operator_contact_email": "OWNER_MUST_FILL_IN@reader.example"},
             "OPERATOR_CONTACT_EMAIL"),
            ({"operator_contact_email": "hello@reader"}, "OPERATOR_CONTACT_EMAIL"),
            ({"operator_contact_email": "hello@reader.example, b@reader.example"},
             "OPERATOR_CONTACT_EMAIL"),
            ({"operator_contact_email": "mailto:hello@reader.example"}, "OPERATOR_CONTACT_EMAIL")):
        with pytest.raises(ValidationError) as refused:
            paddle_settings(**{**OPERATOR, **change})
        assert named in str(refused.value), change
        value = next(iter(change.values()))
        assert value not in str(refused.value) or value == "I", change


def test_the_api_key_needs_the_operators_details() -> None:
    """The break it catches: a server that can take payments whose terms would not say who runs
    it. Each of the three is required with PADDLE_API_KEY; none is required without it."""
    assert paddle_settings(**KEYED).paddle_api_key is not None
    assert paddle_settings(**PADDLE).operator_published() is False
    for missing in OPERATOR:
        with pytest.raises(ValidationError) as refused:
            paddle_settings(**{**KEYED, missing: ""})
        assert "PADDLE_API_KEY requires OPERATOR_LEGAL_NAME" in str(refused.value), missing
        assert KEY not in str(refused.value)


def test_the_template_names_the_operators_details_commented_out() -> None:
    """The break it catches: the three settings missing from the deployment template, or set
    there with placeholders that a copied template would publish."""
    template = (ROOT / "deploy" / "app.env.example").read_text(encoding="utf-8")
    for setting in ("OPERATOR_LEGAL_NAME", "OPERATOR_COUNTRY", "OPERATOR_CONTACT_EMAIL"):
        assert f"\n# {setting}=OWNER_MUST_FILL_IN\n" in template, setting
        assert f"\n{setting}=" not in template, setting


# ---- the prices, from Paddle's catalog ----------------------------------------------------------

class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_figures_are_kept_for_a_while_and_a_failure_for_less() -> None:
    """The break it catches: every visit to the front page calling Paddle (a visitor could make
    the server hammer the shared account); a failure kept as long as a good answer, or a good
    answer kept for ever (a price changed in Paddle never shown)."""
    clock = Clock()
    figures = PlanFigures(clock)
    load = Mock(return_value=FIGURES)
    assert figures.cached(load) == FIGURES
    clock.now += FRESH_SECONDS - 1
    assert figures.cached(load) == FIGURES and load.call_count == 1
    clock.now += 1
    load.return_value = None
    assert figures.cached(load) is None and load.call_count == 2
    clock.now += FAILED_SECONDS - 1
    assert figures.cached(load) is None and load.call_count == 2
    clock.now += 1
    load.return_value = FIGURES
    assert figures.cached(load) == FIGURES and load.call_count == 3
    assert FAILED_SECONDS < FRESH_SECONDS <= 3600


def test_a_visitor_never_waits_on_another_visitors_read() -> None:
    """The break it catches: visitors queueing behind one slow read of Paddle (each holding one
    of the server's threads for up to the client's timeout)."""
    figures = PlanFigures(Clock())
    assert figures._lock.acquire(blocking=False)
    try:
        called = []
        assert figures.cached(lambda: called.append(1)) is None
        assert called == []
    finally:
        figures._lock.release()


# ---- the public read, through the hosted app ----------------------------------------------------

def site_answer(tmp_path, answer=None, **values):
    """``GET /api/site`` through the hosted app, signed out; Paddle stood in by ``answer``.
    Returns the response and the stand-in's recorder."""
    from app.main import create_app
    from tests.hosted.test_companion_stream_settings import hosted_settings

    recorder = Mock(return_value=FIGURES if answer is None else answer())
    app = create_app(hosted_settings(tmp_path, **values), auth_repository=_SignedIn(),
                     tenant_repository=_Tenant(), oidc_client=object())
    with TestClient(app, base_url="https://reader.example") as client:
        with patch("app.hosted.freemius.catalog", recorder):
            responses = [client.get("/api/site"), client.get("/api/site")]
    return responses, recorder


def test_the_public_read_gives_the_operator_and_the_prices_signed_out(tmp_path) -> None:
    """The break it catches: the read needing a session (the front page and the terms would be
    empty for a visitor or a reviewer); the prices not the ones Paddle's catalog holds; the
    server asking Paddle for anything but Mothli's two prices sold now, or asking again on the
    next visit; a secret, an id, the token or the billing address in the answer."""
    responses, recorder = site_answer(tmp_path, **FREEMIUS)
    for response in responses:
        assert response.status_code == 200, response.text
        assert response.json() == {
            "operator": {"legal_name": "Example Reading Ltd", "country": "Ireland",
                         "contact_email": "hello@reader.example"},
            "plan": {"currency": "USD", "monthly": "1299", "yearly": "7999"}, "writer": None,
            "sign_in_methods": ["google"], "sign_in_methods_existing": []}
        assert "no-store" in response.headers["cache-control"]
        for secret in (KEY, SECRET, BILLING_DSN, "unused.invalid", "apikey", "ntfset", MONTHLY,
                       YEARLY_NEW, YEARLY, "test_", CHECKOUT_URL):
            assert secret not in response.text, secret
    recorder.assert_called_once()


def test_without_paddle_or_without_the_operator_the_read_says_so_and_calls_nothing(
        tmp_path) -> None:
    """The break it catches: a figure where Paddle is not set up, or Paddle called without a key;
    an operator published with a detail missing."""
    for values in ({}, PADDLE):
        responses, recorder = site_answer(tmp_path, **values)
        assert responses[0].json() == {"operator": None, "plan": None, "writer": None,
                                       "sign_in_methods": ["google"],
                                       "sign_in_methods_existing": []}, values
        assert recorder.call_count == 0
    responses, recorder = site_answer(tmp_path, **OPERATOR)
    assert responses[0].json()["operator"]["legal_name"] == "Example Reading Ltd"
    assert responses[0].json()["plan"] is None and recorder.call_count == 0


def test_freemius_unreachable_or_refusing_gives_no_figure_and_is_not_asked_again_at_once(
        tmp_path) -> None:
    """The break it catches: a failure shown as an error to a visitor, as a wrong or stale
    number, or every visit retried against Paddle."""
    responses, recorder = site_answer(tmp_path, lambda: None, **FREEMIUS)
    for response in responses:
        assert response.status_code == 200 and response.json()["plan"] is None
    recorder.assert_called_once()


# ---- the AI company the privacy page names ----------------------------------------------------

def test_the_privacy_page_is_told_the_ai_company_this_server_really_uses(tmp_path) -> None:
    """The break it catches: the privacy page offering two possibilities, or naming a company
    the server does not send to; a key, a model or a full address in the answer; a company named
    where the chat is not open here. Chosen by the same rule as the model client: an Anthropic
    key wins, an OpenAI key goes to OpenAI unless OPENAI_BASE_URL points elsewhere."""
    from app.hosted.site import writer
    from tests.hosted.test_companion_stream_settings import CHAT, hosted_settings
    from tests.hosted.test_platform_pays import KEY_CANARY

    anthropic = {**CHAT, "openai_api_key": None, "anthropic_api_key": KEY_CANARY}
    for values, named in (
            (CHAT, "OpenAI"),
            ({**CHAT, "openai_base_url": "https://api.openai.com/v1/"}, "OpenAI"),
            (anthropic, "Anthropic"),
            ({**CHAT, "anthropic_api_key": KEY_CANARY}, "Anthropic"),
            ({**CHAT, "openai_base_url": "https://llm.example/v1",
              "hosted_provider_allowed_origins": "https://llm.example"}, "llm.example"),
            ({}, None)):
        settings = hosted_settings(tmp_path, **values)
        assert writer(settings) == named, values
    for values in (CHAT, anthropic, {}):
        responses, _recorder = site_answer(tmp_path, **values)
        answer = responses[0]
        assert answer.json()["writer"] == writer(hosted_settings(tmp_path, **values))
        assert KEY_CANARY not in answer.text and "/v1" not in answer.text


# ---- the proxy and the browser's rules ----------------------------------------------------------

# The policy as it stood before step 8. The public pages need nothing more: no Paddle script, no
# analytics, no fonts or images from elsewhere.
POLICY_BEFORE_STEP_8 = (
    "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'self'; "
    "frame-src 'self' blob:; "
    "form-action 'self'; script-src 'self'; script-src-attr 'none'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data: blob:; media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:")


def test_the_security_policy_is_unchanged_by_the_public_pages() -> None:
    """The break it catches: the policy widened for the public pages."""
    from app.main import _CONTENT_SECURITY_POLICY

    assert _CONTENT_SECURITY_POLICY == POLICY_BEFORE_STEP_8


def test_the_proxy_serves_the_app_at_each_public_pages_address_and_nowhere_else() -> None:
    """The break it catches: a public page's address answered 404 by the proxy (a reviewer
    following the footer finds nothing), or the app served in place of every missing file. The
    addresses are the app's own list (frontend/src/public/pages.ts)."""
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    matched = re.findall(r"^\t\t@pages path (.+)$", caddyfile, flags=re.M)
    assert len(matched) == 1
    assert "\t\trewrite @pages /index.html\n" in caddyfile
    assert "try_files" not in caddyfile
    pages = (ROOT / "frontend" / "src" / "public" / "pages.ts").read_text(encoding="utf-8")
    listed = set(re.findall(r'^\s+(?:\w+): "(/[a-z]+)",$', pages, flags=re.M))
    assert set(matched[0].split()) == listed == {"/terms", "/privacy", "/refunds", "/contact"}


def test_the_answer_shape_is_what_the_frontend_reads() -> None:
    """The break it catches: the server and the page disagreeing on the answer's names."""
    site_ts = (ROOT / "frontend" / "src" / "public" / "site.ts").read_text(encoding="utf-8")
    for name in ("legal_name", "country", "contact_email", "currency", "monthly", "yearly"):
        assert re.search(rf"\b{name}\b", site_ts), name


def test_the_proxy_serves_the_guides_as_plain_files_for_everyone() -> None:
    """The break it catches: the guides and comparisons (frontend/src/public/guides, written out
    by ``npm run build`` as ``guides/x.html`` and ``compare/x.html``) answered 404, sent to the
    backend, or answered with the app's own page in place of a missing one."""
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    matched = re.findall(r"^\t\t@content path (.+)$", caddyfile, flags=re.M)
    assert len(matched) == 1
    assert {"/guides", "/compare", "/guides/*", "/compare/*"} <= set(matched[0].split())
    assert "\t\trewrite @content {path}.html\n" in caddyfile
    # In the static handler, after the public pages' own rewrite; never in the backend's part.
    static = caddyfile.split("\thandle {\n", 1)[1].split("\n\t}\n", 1)[0]
    assert "@content path" in static and "file_server" in static
    readable = caddyfile.split("\t@readable {\n", 1)[1].split("\n\t}\n", 1)[0]
    assert "/guides" not in readable and "/compare" not in readable


def test_the_proxy_serves_the_library_book_pages_as_plain_files_for_everyone() -> None:
    """The break it catches: the free library's book pages (frontend/src/public/library, written
    out by ``npm run build`` as ``library.html`` and ``library/<slug>.html``, with the author and
    collection pages under ``library/authors/`` and ``library/collections/``) answered 404, sent to
    the backend, or answered with the app's own page; a book's cover caught by the same rewrite
    (``/library/x.webp.html``) and never shown; or a page whose cover file is missing."""
    import json

    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    matched = re.findall(r"^\t\t@content path (.+)$", caddyfile, flags=re.M)
    assert len(matched) == 1
    assert set(matched[0].split()) == {"/guides", "/compare", "/library", "/guides/*", "/compare/*", "/library/*"}
    assert "\t\trewrite @content {path}.html\n" in caddyfile
    static = caddyfile.split("\thandle {\n", 1)[1].split("\n\t}\n", 1)[0]
    assert "@content path" in static and "file_server" in static
    readable = caddyfile.split("\t@readable {\n", 1)[1].split("\n\t}\n", 1)[0]
    assert "/library" not in readable
    # The author and collection pages are two levels down (/library/authors/jane-austen): a
    # prefix match ("/library/*", not a one-segment glob) is what takes them in.
    assert "/library/*" in matched[0].split()
    shelves = (ROOT / "frontend" / "src" / "public" / "library" / "shelves.ts").read_text(encoding="utf-8")
    assert "export const AUTHORS_PATH = `${LIBRARY_PATH}/authors`;" in shelves
    assert "export const COLLECTIONS_PATH = `${LIBRARY_PATH}/collections`;" in shelves
    # The pages' covers are under /book-covers/, which nothing rewrites.
    model = (ROOT / "frontend" / "src" / "public" / "library" / "model.ts").read_text(encoding="utf-8")
    assert 'coverPath = (book: Book) => `/book-covers/${book.pg}.webp`' in model
    assert not any(path.startswith("/book-covers") for path in matched[0].split())
    covers = ROOT / "frontend" / "public" / "book-covers"
    books = sorted((ROOT / "frontend" / "src" / "public" / "library" / "classics").glob("*.json"))
    assert books  # (a folder named books/ would be git-ignored, and the site would ship none)
    for file in books:
        book = json.loads(file.read_text(encoding="utf-8"))
        assert file.stem == book["slug"] and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", book["slug"])
        if book["cover"]:
            assert (covers / f"{book['pg']}.webp").is_file(), book["slug"]


def test_a_book_page_that_went_sends_its_readers_to_the_edition_kept() -> None:
    """The break it catches: a shared link to a book page that was dropped for another edition of
    the same work (the Christmas Carol page a book club was sent) answering 404, a redirect pointing
    at a page that isn't built, or one sending a page that is still built somewhere else."""
    import json

    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    redirects = re.findall(r"^\t\tredir (/library/\S+) (/library\S*) 301$", caddyfile, flags=re.M)
    assert ("/library/a-christmas-carol-in-prose", "/library/a-christmas-carol") in redirects
    static = caddyfile.split("\thandle {\n", 1)[1].split("\n\t}\n", 1)[0]
    # In the static handler, before the rewrite that would turn the old address into a missing file.
    assert static.index("redir /library/") < static.index("rewrite @content")
    built = {f"/library/{json.loads(file.read_text(encoding='utf-8'))['slug']}"
             for file in (ROOT / "frontend" / "src" / "public" / "library" / "classics").glob("*.json")}
    for old, new in redirects:
        assert old not in built and (new in built or new == "/library"), (old, new)
