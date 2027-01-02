"""Service configuration (ADR 0007 D-A7): pydantic-settings over the git-ignored repo-root ``.env``,
loaded via an ABSOLUTE ``__file__``-derived path (never a CWD lookup), fail-loud by default.

The fail-loud predicate is delegated to ``LLMClient``: at startup ``deps.build_state`` constructs the
client with ``allow_stub=settings.allow_stub``; if no real LLM provider resolves and ``ALLOW_STUB`` is
not set, the client RAISES and the app refuses to start (default-deny — a silent stub deploy would
produce garbage extractions). The key never leaves the process; settings are never logged wholesale.
"""
import base64
import binascii
import re
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.passage_models import DEFAULT_MODEL as DEFAULT_PASSAGE_MODEL
from app.passage_models import passage_model

# app/config.py -> app -> backend -> repo root (D-A7: parents[2], verified against the layout)
ENV_FILE = str(Path(__file__).resolve().parents[2] / ".env")
POLAR_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_POLAR_SECRET = re.compile(r"whsec_[A-Za-z0-9+/=_-]{16,500}")
# The operator's details are printed on the public pages as they are: one line of text with no
# markup characters, and an address of the plain local@domain.tld shape. The deployment
# template's placeholder is refused, so a copied template never publishes it as a name.
_OPERATOR_TEXT = re.compile(r"[^\x00-\x1f\x7f<>{}\\]{2,}")
_OPERATOR_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*"
                             r"\.[A-Za-z]{2,63}")
_PLACEHOLDER = "OWNER_MUST_FILL_IN"
# ADR 0058: the stores' settings, each store all or nothing, and what each value must look like.
APPLE_SETTINGS = ("APPLE_IAP_ISSUER_ID", "APPLE_IAP_KEY_ID", "APPLE_IAP_KEY_PATH",
                  "APPLE_BUNDLE_ID", "APPLE_PRODUCT_MONTHLY", "APPLE_PRODUCT_YEARLY")
GOOGLE_SETTINGS = ("GOOGLE_PLAY_CREDENTIALS_PATH", "GOOGLE_PLAY_PACKAGE",
                   "GOOGLE_PLAY_SUBSCRIPTION", "GOOGLE_PLAY_BASE_MONTHLY",
                   "GOOGLE_PLAY_BASE_YEARLY")
_KEY_PATH = (re.compile(r"/[A-Za-z0-9._/-]{1,250}"), "an absolute path to the key file")
_STORE_PRODUCT = (re.compile(r"[A-Za-z0-9._-]{1,100}"),
                  "a product id as the store shows it (letters, digits, . _ -)")
_STORE_RULES = {
    "APPLE_IAP_ISSUER_ID": (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-"
                                       r"[0-9a-f]{12}"),
                            "the issuer id App Store Connect shows (a UUID in small letters)"),
    "APPLE_IAP_KEY_ID": (re.compile(r"[A-Z0-9]{10}"),
                         "the key id App Store Connect shows (10 capital letters and digits)"),
    "APPLE_IAP_KEY_PATH": _KEY_PATH,
    "APPLE_BUNDLE_ID": (re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"), "the app's bundle id"),
    "APPLE_PRODUCT_MONTHLY": _STORE_PRODUCT,
    "APPLE_PRODUCT_YEARLY": _STORE_PRODUCT,
    "GOOGLE_PLAY_CREDENTIALS_PATH": _KEY_PATH,
    "GOOGLE_PLAY_PACKAGE": (re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+"),
                            "the app's package name"),
    "GOOGLE_PLAY_SUBSCRIPTION": (re.compile(r"[a-z0-9][a-z0-9._]{0,39}"),
                                 "the subscription's product id as Play Console shows it"),
    "GOOGLE_PLAY_BASE_MONTHLY": (re.compile(r"[a-z0-9][a-z0-9-]{0,62}"),
                                 "a base plan id as Play Console shows it"),
    "GOOGLE_PLAY_BASE_YEARLY": (re.compile(r"[a-z0-9][a-z0-9-]{0,62}"),
                                "a base plan id as Play Console shows it"),
}


def _items(value: str) -> tuple[str, ...]:
    """A comma-separated setting's values, stripped, empty ones dropped."""
    return tuple(item.strip() for item in value.split(",") if item.strip())


class Settings(BaseSettings):
    # A refused setting is reported by name only: the message reaches the log, and values are secrets.
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore",
                                      hide_input_in_errors=True)

    # LLM / embeddings (all optional — the client auto-detects; embed_* are independent, D19)
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    openai_base_url: str | None = None
    embed_provider: str | None = None
    embed_base_url: str | None = None
    embed_api_key: str | None = None
    embed_model: str | None = None
    llm_cheap_model: str | None = None
    llm_large_model: str | None = None
    llm_transport: Literal["api", "codex-local"] = "api"

    # Local typed decisions; prose and extraction keep their configured generative provider.
    jev_enabled: bool = False
    typesafe_api_key: SecretStr | None = None
    jev_windows_credential: bool = False
    # 1.14.0 is the one version in use. 1.13.0 is still accepted so an older environment file
    # starts; on the repo's review controls it sent more correct answers to the slow review.
    jev_model: Literal["jev-1.13.0", "jev-1.14.0"] = "jev-1.14.0"
    jev_timeout_seconds: float = Field(default=5.0, gt=0, le=15)
    jev_selection_enabled: bool = True
    jev_evidence_enabled: bool = True
    jev_partial_evidence_enabled: bool = False
    jev_extraction_enabled: bool = False
    jev_identity_enabled: bool = False
    jev_recap_enabled: bool = False  # Experimental: conservative routing added latency in live QA.
    jev_min_probability: float = Field(default=0.95, ge=0.9, le=1)
    jev_min_confidence: float = Field(default=0.85, ge=0.8, le=1)
    reader_conversation_pipeline: bool = False
    reader_page_context: bool = False
    reader_memory_ingest: bool = True  # Local source-first preview can defer paid memory backfill.
    reader_conversation_jev: bool = False
    reader_conversation_routing: bool = False
    # One spoken reply instead of separate cited paragraphs. Same evidence and spoiler checks.
    reader_conversation_prose: bool = False
    # Streamed replies: one plain-prose writer, each sentence checked by Jev before it is shown.
    # Unset, it follows READER_CONVERSATION_JEV: on wherever that path is on. Set false to keep
    # the reviewed, non-streamed replies.
    reader_conversation_stream: bool | None = None
    # Both follow streamed replies when unset, the only path that uses them (and so the Jev
    # conversation setting). Set false to turn either off on its own.
    reader_story_notes: bool | None = None  # give replies Mothli's checked notes on finished chapters
    reader_read_map: bool | None = None     # Mothli follows what was actually read, not the furthest point
    # What Mothli remembers about the reader between conversations: a few short notes distilled
    # from the reader's own messages. Follows the read map when unset, which it needs: a note
    # about a book is used only while what was read when the reader said it is still read.
    reader_recollections: bool | None = None
    reader_conversation_draft_effort: Literal["low", "medium"] = "medium"
    reader_conversation_review_effort: Literal["low", "medium"] = "medium"
    # One model call in a page conversation. The provider default (120 s) is far past the
    # point where a reader has given up; codex-local keeps its own subprocess timeout.
    reader_conversation_timeout_seconds: float = Field(default=30.0, gt=0, le=120)

    # service
    deployment_mode: Literal["local", "hosted"] = "local"
    data_dir: str = str(Path(__file__).resolve().parents[2] / "data")
    frontend_dist_dir: str | None = None
    expose_api_docs: bool = False
    trusted_hosts: str = "localhost,127.0.0.1,testserver"
    allow_stub: bool = False                      # D-A7 default-deny
    vector_backend: Literal["vec0", "bruteforce"] = "vec0"
    store_max_handles: int = Field(default=16, ge=1)
    segmentation_cache_max_entries: int = Field(default=8, ge=1)
    recap_cache_max_entries: int = Field(default=128, ge=1)
    recap_failure_max_entries: int = Field(default=128, ge=1)
    recap_max_inflight: int = Field(default=8, ge=1)
    epub_max_upload_bytes: int = Field(default=128 * 1024 * 1024, ge=1, lt=2 ** 63)
    # "Pick a classic" downloads a public-domain book from Project Gutenberg when a reader asks for
    # one. Turn off for an offline or air-gapped install; nothing is fetched otherwise.
    classics_enabled: bool = True
    # The catalogue is every book that is public domain in the United States. Set this above 0 to
    # also require that every contributor died more than that many years ago (70 covers most
    # countries, 100 covers all of them); books with no recorded death year are then left out.
    classics_min_years_since_death: int = Field(default=0, ge=0, le=200)
    cost_max_input_tokens_per_call: int = Field(default=60_000, ge=1, lt=2 ** 63)
    cost_max_output_tokens_per_call: int = Field(default=4_096, ge=1, lt=2 ** 63)
    # Long-book ingestion can consume the old 2M default before reader preparation starts.
    # Dollar/per-call/background caps still apply; an explicit deployment override wins.
    cost_max_input_tokens_per_book: int = Field(default=8_000_000, ge=1, lt=2 ** 63)
    cost_max_output_tokens_per_book: int = Field(default=500_000, ge=1, lt=2 ** 63)
    cost_max_usd_per_book: float = Field(default=5.0, gt=0, allow_inf_nan=False)

    # Hosted authentication (LIT-40). DSNs and client secrets use SecretStr so validation errors,
    # reprs, and diagnostics cannot accidentally print credentials.
    hosted_auth_dsn: SecretStr | None = None
    hosted_tenant_dsn: SecretStr | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    oidc_scopes: str = "openid profile email"
    # The ways of signing in this server accepts, by method (ADR 0050): any of google, apple and
    # email, separated by commas. An ID token from any other connection at the provider is refused
    # before the identity is looked up, on the web and in the apps. Only google until the owner
    # opens the others.
    sign_in_methods: str = "google"
    # ADR 0053: methods closed to new readers (no new accounts, links or additions; their
    # identities keep signing in), set by the owner when closing a method readers use; and methods
    # stopped in an emergency (everything through them refused at once, sessions included), which
    # wins over every other setting.
    sign_in_methods_existing: str = ""
    sign_in_stopped: str = ""
    # ADR 0051: further ways of signing in for named accounts only (their own tests on the live
    # service): account ids, comma separated, and the methods open to them besides the above.
    sign_in_preview_owners: str = ""
    sign_in_preview_methods: str = ""
    # ADR 0051: connecting a new way of signing in to an account by a matching, proven address
    # (built in a later step). off: never; preview: into the preview accounts only; on: for all.
    auto_link: Literal["off", "preview", "on"] = "off"
    # ADR 0057: off (the default): a new way whose provider-verified address is one an account
    # already has joins that account at once, settled, with an ordinary session: no "Welcome
    # back", no probation, no confirm-by-code, no per-account setting or question. on: the
    # ceremony of ADR 0051 to 0056, kept reachable until it is deleted.
    link_ceremony: Literal["off", "on"] = "off"
    # How an account that has not been asked behaves once AUTO_LINK is not off: ask (asked once,
    # off until the reader answers), on (on, with a one-time notice), or off (never asked).
    auto_link_existing: Literal["ask", "on", "off"] = "ask"
    # ADR 0052: how long a way of signing in joined without the reader's own confirmation (by a
    # later step's automatic link) stays on probation, unless confirmed from an older one.
    auto_link_probation_days: int = Field(default=7, ge=1, le=90)
    # ADR 0054: whether an emailed-code sign-in started in the apps may link automatically
    # (owner decision; off, the apps get the choice screen there), and the key that turns an
    # address into the digest the per-address cap counts (32 random bytes, base64; made by
    # deploy/setup.sh; required while AUTO_LINK is not off).
    auto_link_native_email: bool = False
    link_address_key: SecretStr | None = None
    # ADR 0056: the notices mail account (separate from the one that sends sign-in codes): the
    # address it sends from, on the mail domain, and its sending-only key. Both or neither;
    # AUTO_LINK=on needs both.
    identity_mail_from: str = ""
    identity_mail_api_key: SecretStr | None = None
    oidc_signing_algorithms: str = "RS256"
    oidc_request_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    oidc_clock_skew_seconds: int = Field(default=60, ge=0, le=300)
    # How long a reader may spend at the sign-in service (resetting a password by email, finding
    # a phone for a code) before coming back: 30 minutes (ADR 0020, 2026-11-24).
    oidc_attempt_ttl_seconds: int = Field(default=1800, ge=60, le=1800)
    # A reader stays signed in on their own device for 30 days at most, and is signed out after
    # 14 days without touching Mothli (ADR 0020, 2026-11-24). Idle may not exceed absolute.
    session_absolute_ttl_seconds: int = Field(
        default=30 * 24 * 60 * 60, ge=300, le=30 * 24 * 60 * 60
    )
    session_idle_ttl_seconds: int = Field(default=14 * 24 * 60 * 60, ge=60, le=30 * 24 * 60 * 60)
    # Native clients, the iOS and Android apps (ADR 0047). Off until OIDC_NATIVE_CLIENT_ID is set:
    # without it /api/auth/native/* does not exist and no bearer token is read. It is the client
    # id of a second, public application at the same provider and issuer as the web one; its ID
    # tokens are verified against it, never against OIDC_CLIENT_ID.
    oidc_native_client_id: str | None = None
    # Only the digest of a random 128-bit demo pass. Unset on ordinary deployments.
    android_demo_pass_hash: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{96}$", repr=False)
    # 32 random bytes, base64 (`openssl rand -base64 32`): signs the stateless native sign-in
    # attempts. Required with OIDC_NATIVE_CLIENT_ID.
    native_attempt_key: SecretStr | None = None
    # A native session's lifetimes, as the web's: 30 days at most, 14 untouched.
    native_session_absolute_ttl_seconds: int = Field(
        default=30 * 24 * 60 * 60, ge=300, le=30 * 24 * 60 * 60
    )
    native_session_idle_ttl_seconds: int = Field(
        default=14 * 24 * 60 * 60, ge=60, le=30 * 24 * 60 * 60
    )
    # How long after authenticating at the provider a native session counts as recent, for the
    # steps that need it (deleting the account from the app).
    recent_auth_seconds: int = Field(default=600, ge=60, le=3600)
    # Old app builds (ADR 0047): a request carrying X-Mothli-Client with a build below its
    # platform's minimum, or an Expo update id listed here (comma separated), is answered 426
    # client_update_required. 0 and empty refuse nothing. The web sends no such header.
    mobile_min_build_ios: int = Field(default=0, ge=0, le=2**31 - 1)
    mobile_min_build_android: int = Field(default=0, ge=0, le=2**31 - 1)
    mobile_blocked_updates: str = ""
    # What GET /api/client/config tells the apps about the newest build and where to get it.
    mobile_latest_build_ios: int = Field(default=0, ge=0, le=2**31 - 1)
    mobile_latest_build_android: int = Field(default=0, ge=0, le=2**31 - 1)
    mobile_store_url_ios: str = ""
    mobile_store_url_android: str = ""
    # AI consent (ADR 0047, migration 0046). The version of the consent text and of the list of
    # AI companies it names: raise it whenever either changes (a new writer included), and every
    # reader is asked again. An app's request to Mothli needs the reader's yes to this version.
    ai_consent_version: int = Field(default=1, ge=1, le=1_000_000)
    # Off until the web's own consent screen ships: until then a web reader who has never been
    # asked goes on as before, and only a "no" (given in an app) stops Mothli for them. On, a
    # reader without a yes to the current version gets no Mothli and no background work anywhere.
    ai_consent_required_on_web: bool = False
    # The largest request body the edge in front of the server lets through (Cloudflare's free
    # and pro plans: 100 MB), so the apps refuse a bigger EPUB before uploading it.
    edge_max_upload_bytes: int = Field(default=100_000_000, ge=1024 * 1024, lt=2**63)
    hosted_runtime_cache_max_entries: int = Field(default=256, ge=1, le=100_000)
    hosted_runtime_lock_max_entries: int = Field(default=256, ge=1, le=100_000)
    hosted_runtime_shutdown_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    hosted_storage_backend: Literal["filesystem", "s3"] | None = None
    hosted_storage_filesystem_root: str | None = None
    hosted_storage_filesystem_key: SecretStr | None = None
    hosted_s3_bucket: str | None = None
    hosted_s3_region: str = "us-east-1"
    hosted_s3_endpoint_url: str | None = None
    hosted_s3_allow_insecure_http: bool = False
    hosted_s3_access_key_id: SecretStr | None = None
    hosted_s3_secret_access_key: SecretStr | None = None
    hosted_s3_sse_algorithm: Literal["AES256", "aws:kms"] = "AES256"
    hosted_s3_kms_key_id: str | None = None
    hosted_s3_expected_bucket_owner: str | None = None
    # The origins the platform's writer address (OPENAI_BASE_URL) may point at in hosted mode: the
    # owner's writer key is sent there with every reply. (Readers' own keys, and the master key
    # that wrapped them, were removed: ADR 0043.)
    hosted_provider_allowed_origins: str = (
        "https://api.openai.com,https://api.anthropic.com"
    )
    # The most database connections the hosted companion adapters hold at once in one process
    # (ADR 0041 section 2): a burst of page reports cannot exceed Postgres max_connections.
    hosted_companion_db_connections: int = Field(default=20, ge=1, le=1000)
    # The most connections the sign-in and tenant repositories hold at once in one process
    # (``app.hosted.connections``); past it a call waits its turn. Without it one reader's page
    # of covers held every connection PostgreSQL has (2 January 2027).
    hosted_request_db_connections: int = Field(default=30, ge=1, le=1000)
    # The owner pays for the companion's AI in hosted mode (ADR 0041 section 6): per reader per
    # UTC day and per UTC month (used where the reader's owner_limits row leaves its own cap
    # NULL), and for the whole platform per UTC day, whatever any reader does. A paying reader's
    # two hidden guards, the owner's numbers (ADR 0045 section 4, decided 23 November 2026):
    # $1.00 a day and $4.00 a month, about 47 and 190 replies at 2.1 cents. Never shown.
    hosted_reader_usd_per_day: float = Field(default=1.00, ge=0, le=1000, allow_inf_nan=False)
    hosted_reader_usd_per_month: float = Field(default=4.00, ge=0, le=10000, allow_inf_nan=False)
    hosted_platform_usd_per_day: float = Field(default=15.00, ge=0, le=100000, allow_inf_nan=False)
    # ADR 0045 step 3 (section 4, decided 23 November 2026): a subscriber's first paid month,
    # about 300 replies. For the 30 days after their first Polar plan began, once per account,
    # their chat since then is held to this in place of the month above; the day stays. A gift
    # has none. Never shown to a reader.
    hosted_first_paid_month_usd: float = Field(default=6.30, ge=0, le=10000, allow_inf_nan=False)
    # The soft brake (the owner, 27 November 2026), in place of a wall at the month: past the
    # month above (in the first paid month, past the first paid month's), a paying reader's day
    # drops to this, still a full reading evening; only the month's ceiling, measured the same
    # way, stops them until the month (or the 30 days) ends. A ceiling below the allowance it
    # follows counts as that allowance, so no reader is ever held tighter than by the month
    # alone. Never shown to a reader.
    hosted_reader_usd_per_day_past_month: float = Field(default=0.25, ge=0, le=1000,
                                                        allow_inf_nan=False)
    hosted_reader_usd_month_ceiling: float = Field(default=8.00, ge=0, le=10000,
                                                   allow_inf_nan=False)
    # ADR 0041 section 6, amended 20 November 2026: a reader's allowance counts only their
    # conversation. Mothli's background work for a reader (their chapter notes, what it remembers
    # of them) is Mothli's cost: the budget of all readers' background work together per UTC day,
    # and the guards against abuse per reader per UTC day and month, which a reader who is really
    # reading never meets (60 chapters marked read on day one use about $0.42 of the $1.00 day).
    # Past either the work waits for the next UTC day without a word to the reader.
    hosted_background_usd_per_day: float = Field(default=3.00, ge=0, le=100000,
                                                 allow_inf_nan=False)
    hosted_reader_background_usd_per_day: float = Field(default=1.00, ge=0, le=1000,
                                                        allow_inf_nan=False)
    hosted_reader_background_usd_per_month: float = Field(default=5.00, ge=0, le=10000,
                                                          allow_inf_nan=False)
    # ADR 0045 section 5, step 6, and ADR 0046: background work by where a reader stands with
    # their plan. As above for paying readers; none once a plan they had has stopped. A new reader
    # (never a plan or a gift) gets a bounded warm-up so their first session is not cold:
    # background work within this many days of sign-up, up to this many chapters of story memory
    # their reading is the first to build, and up to this much of chapter notes, all counted over
    # the whole time they are new. Past any of the three it stops, silently, until they pay.
    # Never shown to a reader.
    hosted_warmup_days: int = Field(default=30, ge=0, le=365)
    hosted_warmup_new_chapters: int = Field(default=25, ge=0, le=100000)
    hosted_warmup_notes_usd: float = Field(default=0.50, ge=0, le=1000, allow_inf_nan=False)
    # ADR 0042 sections 3 and 6, ADR 0044: story memory in hosted mode, built by the worker's
    # story_memory jobs for every reader's book, one chapter ahead of their reading, once per book
    # file. HOSTED_STORY_MEMORY turns the feature on at all.
    hosted_story_memory: bool = False
    # ADR 0059: reading history brought in from other reading apps. Off, the /api/history routes
    # answer 404 and the home chat is given no imported books (``history_import``). Local mode
    # ignores it: its history is always there.
    hosted_history_import: bool = False
    # ADR 0066: the free taste. A reader who never had a plan or a gift may open the cast, the
    # cards and the story so far in one book, for its first three chapters. It pays for nothing:
    # it shows what the warm-up above has built. Off, every route and the session answer as
    # before it. Local mode ignores it.
    hosted_free_taste: bool = False
    # ADR 0044 section 5: Mothli pays for story memory, recorded against the notes account and
    # never against a reader. Its day ceiling, for everyone (used where the notes account's
    # owner_limits row leaves its own day cap NULL, so a fresh deployment needs no step), and the
    # guards against abuse, which a reader who is really reading never meets: how many new
    # chapters one reader's runs may be the first to build in a UTC day and in a UTC month, and
    # of how many new files a month they may be the first to build chapter 1. Settings, to be
    # raised if a real reader ever reaches one.
    hosted_story_memory_usd_per_day: float = Field(default=10.00, ge=0, le=100000,
                                                   allow_inf_nan=False)
    hosted_story_memory_new_chapters_per_day: int = Field(default=30, ge=0, le=100000)
    hosted_story_memory_new_chapters_per_month: int = Field(default=300, ge=0, le=1000000)
    hosted_story_memory_new_files_per_month: int = Field(default=5, ge=0, le=100000)
    # Story memory's cost levers, in both modes, all off by default (today's behaviour exactly).
    # The model of its per-chapter extraction call and of its review calls, each on its own; no
    # other call (the chat, chapter notes, identity review) changes model. Unset, extraction is
    # the client's cheap tier and review its large tier, as before. A book already pinned to
    # another extraction model keeps building with its pinned model (``ChapterExtraction``),
    # so one book never mixes extractors; the review model may change mid-book. A name must be
    # one the app's price list knows, so every call is priced and capped.
    story_memory_extraction_model: str | None = None
    story_memory_review_model: str | None = None
    # When the review flags only prunable details (an entity's state, a relationship, an event,
    # a theme), remove them and keep the rest, without a fresh extraction and a second review.
    story_memory_trim_flagged: bool = False
    # How long, in seconds, a background call Flex has no room for (a 429 that is not "out of
    # quota") may wait for room on Flex, in growing pauses (5 s, 10 s, 20 s ...), before it is
    # sent on the standard lane at full price. 0: standard at once, as before. Only the hosted
    # worker's calls ask for Flex, so only they wait; its job lease grows by this much
    # (``app.hosted.companion.jobs.flex_lease``). At most ``FLEX_WAIT_MAX_SECONDS`` (120).
    flex_wait_seconds: int = Field(default=0, ge=0, le=120)
    # ADR 0060: the passage index, built once per book file by the worker's passage_index jobs
    # with a small model run on this server (no AI company, nothing paid per use). All off: no
    # job is asked for, the model is never loaded, and every reply is built as before.
    # HOSTED_PASSAGE_INDEX builds it; HOSTED_PASSAGE_SEARCH (later, step 5) uses it in a book's
    # reply; HOSTED_PASSAGE_SHELF (later, step 6) in the home reply. Each needs the one before.
    hosted_passage_index: bool = False
    hosted_passage_search: bool = False
    hosted_passage_shelf: bool = False
    # Which model (a key of ``app.passage_models.MODELS``), where the image keeps its checked
    # files, and how many processor threads it uses to build and to embed a question.
    passage_model: str = DEFAULT_PASSAGE_MODEL
    passage_model_dir: str = ""
    passage_index_threads: int = Field(default=1, ge=1, le=16)
    passage_question_threads: int = Field(default=2, ge=1, le=16)
    # The guard against abuse: how many new sets one reader's runs may be the first to make in a
    # UTC day. Building costs only processor time; a reader who is really reading never meets it.
    hosted_passage_new_files_per_day: int = Field(default=10, ge=0, le=100000)
    # Polar product IDs, current first. Keep earlier IDs to recognize existing subscriptions.
    hosted_billing_dsn: SecretStr | None = None
    polar_environment: Literal["sandbox", "production"] = "sandbox"
    polar_webhook_secret: SecretStr | None = None
    polar_price_monthly: str = ""
    polar_price_yearly: str = ""
    polar_api_key: SecretStr | None = None
    polar_checkout_url: str = ""
    polar_checkout_enabled: bool = False
    # ADR 0045 step 8: who runs Mothli, for the public pages (the terms, privacy, refunds and
    # contact pages a visitor and Polar's reviewers read signed out). The legal name and country
    # of the operator, and the address readers write to. Never written in the app: with any of
    # the three missing, the pages say Mothli is not open for sign-ups here, and the server
    # refuses POLAR_API_KEY (a deployment that can take payments must publish its terms).
    operator_legal_name: str = ""
    operator_country: str = ""
    operator_contact_email: str = ""
    # ADR 0058: the same plan bought in the apps, through Apple's in-app purchase and Google
    # Play Billing (app/hosted/store_purchases.py). Each store is off until all of its settings
    # are set, and then independently on; one half set is refused. The two key files are read
    # from their paths when the web process starts (a missing or unreadable one stops it), never
    # here: the worker and the purge read app.env too and hold neither file.
    # Apple: the App Store Server API's In-App Purchase key (App Store Connect > Users and
    # Access > Integrations > In-App Purchase): its issuer id, its key id, the .p8 file's path;
    # the app's bundle id; and Mothli's two auto-renewable subscription product ids.
    apple_iap_issuer_id: str = ""
    apple_iap_key_id: str = ""
    apple_iap_key_path: str = ""
    apple_bundle_id: str = ""
    apple_product_monthly: str = ""
    apple_product_yearly: str = ""
    # Google: the service account's JSON key's path (the account is invited in Play Console with
    # the financial-data and orders permissions), the app's package name, Mothli's subscription
    # product id and its two base plans.
    google_play_credentials_path: str = ""
    google_play_package: str = ""
    google_play_subscription: str = ""
    google_play_base_monthly: str = ""
    google_play_base_yearly: str = ""
    # Whether a test purchase is honoured, in both stores: one made in Apple's sandbox
    # (TestFlight, App Review, sandbox testers, development builds) or by a Play licence tester
    # (Google's ``testPurchase``). On by default: App Review buys in the sandbox against the
    # production server, so it must be on while a build is in review. Off: such a purchase is
    # refused as invalid and one stored before ends at the next check (ADR 0058).
    store_test_purchases: Literal["on", "off"] = "on"

    @model_validator(mode="after")
    def validate_hosted_auth(self):
        # Hosted mode with neither of the platform's AI accounts (no writer key and no TypeSafe
        # key; a line left empty counts as none) runs without Mothli's chat, whatever the chat's
        # switches say: the server starts, readers read, and the app is told there is no chat
        # (``companion_chat``), so it shows none. One account without the other is refused below.
        # Story memory, paid through the same accounts, is off with it (ADR 0044 step 6: the
        # deployment template turns it on).
        if self.deployment_mode == "hosted" and not (
                self.openai_api_key or self.anthropic_api_key
                or (self.typesafe_api_key and self.typesafe_api_key.get_secret_value())):
            self.openai_api_key = self.anthropic_api_key = self.typesafe_api_key = None
            self.jev_enabled = self.reader_conversation_jev = False
            self.reader_conversation_stream = False
            self.hosted_story_memory = False
            self.hosted_passage_index = self.hosted_passage_search = False
            self.hosted_passage_shelf = False
        if not self.reader_memory_ingest and (self.deployment_mode != "local" or not self.reader_page_context):
            raise ValueError("deferred memory ingestion requires local page context")
        if self.reader_conversation_stream is None:
            self.reader_conversation_stream = self.reader_conversation_jev
        if self.reader_conversation_stream and not self.reader_conversation_jev:
            raise ValueError("READER_CONVERSATION_STREAM requires READER_CONVERSATION_JEV")
        # Hosted mode has no reply but the streamed one (the non-streamed reply was removed, ADR
        # 0043): the chat's paid settings with streaming off would pay for notes and story memory
        # while no reader could ever be answered.
        if (self.deployment_mode == "hosted" and self.reader_conversation_jev
                and not self.reader_conversation_stream):
            raise ValueError(
                "hosted mode answers readers only with streamed replies: READER_CONVERSATION_JEV "
                "is on and READER_CONVERSATION_STREAM is false; remove READER_CONVERSATION_STREAM "
                "(it follows READER_CONVERSATION_JEV) or set it to true")
        if self.reader_conversation_prose and not self.reader_conversation_jev:
            raise ValueError("prose replies require the local conversation Jev pipeline")
        if self.reader_conversation_routing and not self.reader_conversation_jev:
            raise ValueError("turn routing requires the local conversation Jev pipeline")
        # Hosted mode may run the conversation with Jev for the streamed chat inside a book, on
        # the conditions checked below with the rest of hosted mode (ADR 0041 part 5).
        if self.reader_conversation_jev and (not self.reader_page_context or not self.jev_enabled):
            raise ValueError("conversation Jev experiment requires local page context and Jev")
        # After the Jev check, so a server missing page context is told that, not about the map.
        if self.reader_read_map is None:
            self.reader_read_map = self.reader_conversation_stream
        if self.reader_story_notes is None:
            self.reader_story_notes = self.reader_conversation_stream
        # Hosted mode may keep the read map without streamed replies: it sends nothing to any
        # model (ADR 0041 part 1). Locally it still needs them.
        hosted = self.deployment_mode == "hosted"
        if self.reader_read_map and not (self.reader_page_context
                                         and (self.reader_conversation_stream or hosted)):
            raise ValueError("READER_READ_MAP requires READER_PAGE_CONTEXT and streamed replies")
        # ADR 0041 parts 6 and 7: chapter notes and recollections run in hosted mode as durable
        # jobs, with the streamed chat's conditions (they call the same paid writer and checks).
        # Unset, recollections follow the read map, and in hosted mode the chat as well.
        if hosted and self.reader_recollections and not self.reader_conversation_jev:
            raise ValueError("recollections in hosted mode require READER_CONVERSATION_JEV")
        if hosted and self.reader_story_notes and not self.reader_conversation_jev:
            raise ValueError("chapter notes in hosted mode require READER_CONVERSATION_JEV")
        if self.reader_recollections is None:
            self.reader_recollections = bool(self.reader_read_map
                                             and (self.reader_conversation_jev or not hosted))
        if self.reader_recollections and not self.reader_read_map:
            raise ValueError("READER_RECOLLECTIONS requires READER_READ_MAP")
        if self.llm_transport == "codex-local" and self.deployment_mode != "local":
            raise ValueError("codex-local is only supported for local testing")
        # ADR 0042: hosted story memory, which local mode does not use (it builds story memory
        # itself); the extraction is paid by the owner, as the chat is.
        if self.hosted_story_memory and not hosted:
            raise ValueError("HOSTED_STORY_MEMORY is a hosted-mode setting")
        if self.hosted_story_memory and not self.reader_conversation_jev:
            raise ValueError("story memory in hosted mode requires READER_CONVERSATION_JEV")
        # Story memory's per-step models: unset, or exactly a chat model of the app's price list
        # (an unpriced name would be charged nothing and so pass every spend ceiling; an
        # embedding or checker entry, or a name merely containing a priced one, is no chat
        # model). The offline stub's names only with the stub provider (tests, dry runs).
        from app.cost import priced_chat_model
        from app.llm.client import detect_provider
        stub = detect_provider(self.llm_env()) == "stub"
        for label, value in (("STORY_MEMORY_EXTRACTION_MODEL", self.story_memory_extraction_model),
                             ("STORY_MEMORY_REVIEW_MODEL", self.story_memory_review_model)):
            if value is not None and not (priced_chat_model(value) or (
                    stub and re.fullmatch(r"stub-[a-z]+", value))):
                raise ValueError(f"{label} must be a model name the app's price list knows")
        # ADR 0060 section 12: the passage index serves only hosted replies.
        passage_model(self.passage_model)
        for label, on in (("HOSTED_PASSAGE_INDEX", self.hosted_passage_index),
                          ("HOSTED_PASSAGE_SEARCH", self.hosted_passage_search),
                          ("HOSTED_PASSAGE_SHELF", self.hosted_passage_shelf)):
            if on and not hosted:
                raise ValueError(f"{label} is a hosted-mode setting")
        if self.hosted_passage_shelf and not self.hosted_passage_search:
            raise ValueError("HOSTED_PASSAGE_SHELF requires HOSTED_PASSAGE_SEARCH")
        if self.hosted_passage_search and not self.hosted_passage_index:
            raise ValueError("HOSTED_PASSAGE_SEARCH requires HOSTED_PASSAGE_INDEX")
        if self.hosted_passage_index and not self.reader_conversation_jev:
            raise ValueError("the passage index requires READER_CONVERSATION_JEV")
        if self.hosted_passage_index and not self.passage_model_dir:
            raise ValueError("HOSTED_PASSAGE_INDEX requires PASSAGE_MODEL_DIR")
        # ADR 0045 step 3: Polar's messages. A line left empty is no secret.
        if self.polar_webhook_secret is not None \
                and not self.polar_webhook_secret.get_secret_value():
            self.polar_webhook_secret = None
        for label, value in (("POLAR_PRICE_MONTHLY", self.polar_price_monthly),
                             ("POLAR_PRICE_YEARLY", self.polar_price_yearly)):
            if any(not POLAR_ID.fullmatch(item) for item in _items(value)):
                raise ValueError(f"{label} must be Polar product UUIDs, separated by commas")
        if set(_items(self.polar_price_monthly)) & set(_items(self.polar_price_yearly)):
            raise ValueError("POLAR_PRICE_MONTHLY and POLAR_PRICE_YEARLY share a price id")
        if self.polar_webhook_secret is not None:
            if not hosted:
                raise ValueError("POLAR_WEBHOOK_SECRET is a hosted-mode setting")
            if not _POLAR_SECRET.fullmatch(self.polar_webhook_secret.get_secret_value()):
                raise ValueError("POLAR_WEBHOOK_SECRET must be the notification destination's "
                                 "secret key as Polar shows it (whsec_...)")
            missing = [name for name, value in (
                ("HOSTED_BILLING_DSN", self.hosted_billing_dsn),
                ("POLAR_PRICE_MONTHLY or POLAR_PRICE_YEARLY", self.polar_prices()))
                if not value]
            if missing:
                raise ValueError("Polar's messages require " + ", ".join(missing))
        # ADR 0045 step 4: Polar's API. A line left empty is no key.
        if self.polar_api_key is not None and not self.polar_api_key.get_secret_value():
            self.polar_api_key = None
        if self.polar_checkout_enabled and self.polar_api_key is None:
            raise ValueError("POLAR_CHECKOUT_ENABLED requires POLAR_API_KEY")
        if self.polar_api_key is not None:
            if not re.fullmatch(r"polar_oat_[A-Za-z0-9_-]{16,500}",
                                self.polar_api_key.get_secret_value()):
                raise ValueError("POLAR_API_KEY must be a Polar organization token")
            if self.polar_webhook_secret is None:
                raise ValueError("POLAR_API_KEY requires POLAR_WEBHOOK_SECRET")
            if not self.polar_checkout_url:
                raise ValueError("POLAR_API_KEY requires POLAR_CHECKOUT_URL")
        # ADR 0045 step 8: the operator's details, as the public pages print them.
        self.operator_legal_name = self.operator_legal_name.strip()
        self.operator_country = self.operator_country.strip()
        self.operator_contact_email = self.operator_contact_email.strip()
        for label, value, longest in (("OPERATOR_LEGAL_NAME", self.operator_legal_name, 200),
                                      ("OPERATOR_COUNTRY", self.operator_country, 100)):
            if value and (len(value) > longest or not _OPERATOR_TEXT.fullmatch(value)
                          or _PLACEHOLDER in value.upper()):
                raise ValueError(f"{label} must be plain text of at most {longest} characters "
                                 "on one line, as it should appear on Mothli's terms")
        if self.operator_contact_email and (
                len(self.operator_contact_email) > 254
                or not _OPERATOR_EMAIL.fullmatch(self.operator_contact_email)
                or _PLACEHOLDER in self.operator_contact_email.upper()):
            raise ValueError("OPERATOR_CONTACT_EMAIL must be one email address that readers "
                             "can write to")
        if self.polar_api_key is not None and not self.operator_published():
            raise ValueError("POLAR_API_KEY requires OPERATOR_LEGAL_NAME, OPERATOR_COUNTRY and "
                             "OPERATOR_CONTACT_EMAIL (a server that can take payments must "
                             "publish who runs it in its terms)")
        self._check_stores()
        if self.deployment_mode != "hosted":
            return self

        hosts = self.trusted_host_values()
        if not hosts or "*" in hosts:
            raise ValueError("hosted mode requires an explicit TRUSTED_HOSTS allowlist")
        if self.polar_checkout_url:
            page = urlsplit(self.polar_checkout_url)
            if (page.scheme != "https" or not page.hostname or page.username or page.password
                    or page.port is not None or page.path not in ("", "/") or page.query
                    or page.fragment or "?" in self.polar_checkout_url
                    or "#" in self.polar_checkout_url
                    or any(character.isspace() for character in self.polar_checkout_url)
                    or page.hostname not in {host.casefold() for host in hosts}):
                raise ValueError("POLAR_CHECKOUT_URL must be this app's own front page: "
                                 "https://, a host in TRUSTED_HOSTS, no path, query or fragment")

        required = {
            "HOSTED_AUTH_DSN": self.hosted_auth_dsn,
            "HOSTED_TENANT_DSN": self.hosted_tenant_dsn,
            "OIDC_ISSUER": self.oidc_issuer,
            "OIDC_CLIENT_ID": self.oidc_client_id,
            "OIDC_CLIENT_SECRET": self.oidc_client_secret,
            "OIDC_REDIRECT_URI": self.oidc_redirect_uri,
        }
        missing = [name for name, value in required.items() if value is None or value == ""]
        if missing:
            raise ValueError("hosted mode requires " + ", ".join(missing))
        # ADR 0041 section 7: the owner pays, so nothing but the owner's own paid API accounts.
        # (The settings that wrote one file shared by every reader were removed, ADR 0043.)
        refused = {
            "ALLOW_STUB": self.allow_stub,
            "JEV_WINDOWS_CREDENTIAL": self.jev_windows_credential,
        }
        on = [name for name, value in refused.items() if value]
        if on:
            raise ValueError("hosted mode refuses " + ", ".join(on))
        # ADR 0041 part 5: the streamed chat inside a book, paid by the owner, only with the
        # platform's own writer and Jev keys, the read map (hosted keeps no confirmed anchor), and
        # caps the operator has set rather than inherited (no unbounded owner-paid AI).
        if self.reader_conversation_jev:
            needed = {
                "READER_READ_MAP": self.reader_read_map,
                "TYPESAFE_API_KEY": (self.typesafe_api_key is not None
                                     and bool(self.typesafe_api_key.get_secret_value())),
                "OPENAI_API_KEY or ANTHROPIC_API_KEY": bool(self.openai_api_key
                                                            or self.anthropic_api_key),
                "HOSTED_READER_USD_PER_DAY": "hosted_reader_usd_per_day" in self.model_fields_set,
                "HOSTED_PLATFORM_USD_PER_DAY": "hosted_platform_usd_per_day" in self.model_fields_set,
            }
            missing = [name for name, value in needed.items() if not value]
            if missing:
                raise ValueError("the streamed chat in hosted mode requires " + ", ".join(missing))
        if self.openai_base_url:
            parsed = urlsplit(self.openai_base_url.strip())
            allowed = {item.strip().rstrip("/").casefold()
                       for item in self.hosted_provider_allowed_origins.split(",") if item.strip()}
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                    or parsed.password or f"https://{parsed.netloc.casefold()}" not in allowed):
                raise ValueError(
                    "OPENAI_BASE_URL must be an HTTPS address whose origin is in "
                    "HOSTED_PROVIDER_ALLOWED_ORIGINS")

        assert self.oidc_issuer is not None
        assert self.oidc_redirect_uri is not None
        for label, value in (
            ("OIDC_ISSUER", self.oidc_issuer),
            ("OIDC_REDIRECT_URI", self.oidc_redirect_uri),
        ):
            parsed = urlsplit(value)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"{label} must be an HTTPS URL without user information")
            if parsed.fragment or (label == "OIDC_ISSUER" and parsed.query):
                raise ValueError(f"{label} may not contain a query or fragment")
        if self.oidc_issuer.endswith("//"):
            raise ValueError("OIDC_ISSUER may end with at most one slash")
        if "openid" not in self.oidc_scopes.split():
            raise ValueError("OIDC_SCOPES must include openid")
        algorithms = self.oidc_signing_algorithm_values()
        if not algorithms or "none" in {item.lower() for item in algorithms}:
            raise ValueError("OIDC_SIGNING_ALGORITHMS must pin at least one signed algorithm")
        if self.session_idle_ttl_seconds > self.session_absolute_ttl_seconds:
            raise ValueError("SESSION_IDLE_TTL_SECONDS may not exceed absolute session lifetime")
        self._check_native_clients()
        self._check_sign_in_methods()
        if self.hosted_storage_backend == "filesystem":
            if not self.hosted_storage_filesystem_root or self.hosted_storage_filesystem_key is None:
                raise ValueError(
                    "filesystem object storage requires HOSTED_STORAGE_FILESYSTEM_ROOT and "
                    "HOSTED_STORAGE_FILESYSTEM_KEY"
                )
        elif self.hosted_storage_backend == "s3":
            if not self.hosted_s3_bucket:
                raise ValueError("S3 object storage requires HOSTED_S3_BUCKET")
            if (self.hosted_s3_access_key_id is None) != (
                self.hosted_s3_secret_access_key is None
            ):
                raise ValueError("S3 static access key id and secret must be configured together")
            if self.hosted_s3_sse_algorithm == "aws:kms" and not self.hosted_s3_kms_key_id:
                raise ValueError("S3 aws:kms encryption requires HOSTED_S3_KMS_KEY_ID")
            if self.hosted_s3_sse_algorithm == "AES256" and self.hosted_s3_kms_key_id:
                raise ValueError("S3 AES256 encryption cannot use HOSTED_S3_KMS_KEY_ID")
            if self.hosted_s3_endpoint_url:
                endpoint = urlsplit(self.hosted_s3_endpoint_url)
                allowed_schemes = {"https"}
                if self.hosted_s3_allow_insecure_http:
                    allowed_schemes.add("http")
                if (
                    endpoint.scheme not in allowed_schemes
                    or not endpoint.hostname
                    or endpoint.username
                    or endpoint.password
                    or endpoint.query
                    or endpoint.fragment
                ):
                    raise ValueError("HOSTED_S3_ENDPOINT_URL must be an allowed origin URL")
        return self

    def _check_native_clients(self) -> None:
        """ADR 0047: native sign-in is off unless OIDC_NATIVE_CLIENT_ID is set, and then needs a
        well-formed signing key and its own client id (a web ID token must never pass as a
        native one, nor the reverse). Errors name the setting, never its value."""
        if self.oidc_native_client_id is not None and not self.oidc_native_client_id.strip():
            self.oidc_native_client_id = None
        if self.native_attempt_key is not None and not self.native_attempt_key.get_secret_value():
            self.native_attempt_key = None
        if self.native_session_idle_ttl_seconds > self.native_session_absolute_ttl_seconds:
            raise ValueError("NATIVE_SESSION_IDLE_TTL_SECONDS may not exceed "
                             "NATIVE_SESSION_ABSOLUTE_TTL_SECONDS")
        for label, url in (("MOBILE_STORE_URL_IOS", self.mobile_store_url_ios),
                           ("MOBILE_STORE_URL_ANDROID", self.mobile_store_url_android)):
            if url:
                parsed = urlsplit(url)
                if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                        or parsed.password or len(url) > 2048
                        or any(ch.isspace() or ord(ch) < 32 for ch in url)):
                    raise ValueError(f"{label} must be an https:// address")
        if any(not re.fullmatch(r"[A-Za-z0-9-]{1,64}", item)
               for item in self.mobile_blocked_update_values()):
            raise ValueError("MOBILE_BLOCKED_UPDATES must be update ids separated by commas")
        if self.oidc_native_client_id is None:
            return
        if (len(self.oidc_native_client_id) > 255
                or any(ch.isspace() or ord(ch) < 33 for ch in self.oidc_native_client_id)):
            raise ValueError("OIDC_NATIVE_CLIENT_ID must be the native application's client id")
        if self.oidc_native_client_id == self.oidc_client_id:
            raise ValueError("OIDC_NATIVE_CLIENT_ID must differ from OIDC_CLIENT_ID")
        if self.native_attempt_key is None:
            raise ValueError("OIDC_NATIVE_CLIENT_ID requires NATIVE_ATTEMPT_KEY")
        if self.native_attempt_key_bytes() is None:
            raise ValueError("NATIVE_ATTEMPT_KEY must be 32 random bytes, base64 "
                             "(openssl rand -base64 32)")

    def _check_sign_in_methods(self) -> None:
        """ADR 0050: SIGN_IN_METHODS names known methods only, at least one."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        items = _items(self.sign_in_methods)
        if not items:
            raise ValueError("SIGN_IN_METHODS must name at least one way of signing in")
        unknown = [item for item in items if item not in METHOD_CONNECTIONS]
        if unknown:
            raise ValueError("SIGN_IN_METHODS may name only " + ", ".join(METHOD_CONNECTIONS))
        named = {"SIGN_IN_METHODS": set(items)}
        for name, value in (("SIGN_IN_PREVIEW_METHODS", self.sign_in_preview_methods),
                            ("SIGN_IN_METHODS_EXISTING", self.sign_in_methods_existing),
                            ("SIGN_IN_STOPPED", self.sign_in_stopped)):
            values = _items(value)
            if any(item not in METHOD_CONNECTIONS for item in values):
                raise ValueError(f"{name} may name only " + ", ".join(METHOD_CONNECTIONS))
            named[name] = set(values)
        # ADR 0053: a method is in one state; only SIGN_IN_STOPPED may name any of them (it wins).
        states = ("SIGN_IN_METHODS", "SIGN_IN_METHODS_EXISTING", "SIGN_IN_PREVIEW_METHODS")
        for index, first in enumerate(states):
            for second in states[index + 1:]:
                if named[first] & named[second]:
                    raise ValueError(f"{first} and {second} may not name the same method: "
                                     + ", ".join(sorted(named[first] & named[second])))
        try:
            self.sign_in_preview_owner_values()
        except ValueError:
            raise ValueError("SIGN_IN_PREVIEW_OWNERS must be account ids separated by commas") \
                from None
        # ADR 0056: the notices mail account, both settings or neither.
        self.identity_mail_from = self.identity_mail_from.strip()
        mail_key = (None if self.identity_mail_api_key is None
                    else self.identity_mail_api_key.get_secret_value().strip())
        if self.identity_mail_from and (
                len(self.identity_mail_from) > 254
                or not _OPERATOR_EMAIL.fullmatch(self.identity_mail_from)
                or _PLACEHOLDER in self.identity_mail_from.upper()):
            raise ValueError("IDENTITY_MAIL_FROM must be one email address on the mail domain")
        if mail_key is not None and (not re.fullmatch(r"[A-Za-z0-9_.-]{16,200}", mail_key)
                                     or _PLACEHOLDER in mail_key.upper()):
            raise ValueError("IDENTITY_MAIL_API_KEY must be the notices account's key, as the "
                             "provider shows it")
        if bool(self.identity_mail_from) != bool(mail_key):
            raise ValueError("IDENTITY_MAIL_FROM and IDENTITY_MAIL_API_KEY go together: set both "
                             "or neither")
        # ADR 0051, 0054, 0055, 0056: AUTO_LINK=on needs, besides linking itself, the notices'
        # mail (here); the check that every session records its way of signing in (migration
        # 0052, ck_sessions_identity) and a recorded run of the hourly sweep are checked against
        # the database when the web starts (auth/repository.py check_runtime_role).
        # `preview` is for the preview accounts. ADR 0057: the mail is needed only with the
        # ceremony (LINK_CEREMONY=on), whose "No, remove it" it points to; without it the
        # courtesy email goes when the account is set and nothing is sent when it is not.
        if self.auto_link == "on" and self.link_ceremony == "on" and not mail_key:
            raise ValueError("AUTO_LINK=on with LINK_CEREMONY=on needs the notices mail account: "
                             "IDENTITY_MAIL_FROM and IDENTITY_MAIL_API_KEY")
        if self.auto_link != "off" and self.link_address_key_bytes() is None:
            raise ValueError("AUTO_LINK needs LINK_ADDRESS_KEY: 32 random bytes, base64 "
                             "(deploy/setup.sh makes it)")

    def _ordered(self, value: str, *, stopped: bool = True) -> tuple[str, ...]:
        """The methods named in ``value`` in the screens' order, less the stopped ones."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        named = set(_items(value))
        if stopped:
            named -= set(_items(self.sign_in_stopped))
        return tuple(method for method in METHOD_CONNECTIONS if method in named)

    def sign_in_preview_method_values(self) -> tuple[str, ...]:
        """Preview methods, less the stopped ones."""
        return self._ordered(self.sign_in_preview_methods)

    def sign_in_existing_values(self) -> tuple[str, ...]:
        """ADR 0053: methods closed to new readers, less the stopped ones."""
        return self._ordered(self.sign_in_methods_existing)

    def sign_in_stopped_values(self) -> tuple[str, ...]:
        return self._ordered(self.sign_in_stopped, stopped=False)

    def stopped_connections(self) -> frozenset[str]:
        """The provider connections of the stopped methods (``apple``, ``google-oauth2``…)."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        return frozenset(METHOD_CONNECTIONS[method] for method in self.sign_in_stopped_values())

    def method_state(self, method: str | None, owner_id: uuid.UUID | None = None) -> str:
        """ADR 0053: a method's state, for one account when ``owner_id`` is given: ``stopped``,
        ``open``, ``existing_only``, ``preview`` (a preview method, for a preview account) or
        ``not_open`` (anything else, a connection that is no method included). Stopped wins,
        then open, then closed to new readers, then preview."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        if method not in METHOD_CONNECTIONS:
            return "not_open"
        if method in self.sign_in_stopped_values():
            return "stopped"
        if method in self.sign_in_method_values():
            return "open"
        if method in self.sign_in_existing_values():
            return "existing_only"
        if method in self.sign_in_preview_method_values() and owner_id is not None \
                and owner_id in self.sign_in_preview_owner_values():
            return "preview"
        return "not_open"

    def sign_in_preview_owner_values(self) -> frozenset[uuid.UUID]:
        return frozenset(uuid.UUID(item) for item in _items(self.sign_in_preview_owners))

    def sign_in_methods_for(self, owner_id: uuid.UUID | None) -> tuple[str, ...]:
        """The methods open to one account for new ways in (ADR 0051): everyone's, and for a
        preview account the preview methods too, in the screens' order, never a stopped one or
        one closed to new readers (ADR 0053). ``None``: before the account is known."""
        from app.hosted.auth.addresses import METHOD_CONNECTIONS

        named = set(self.sign_in_method_values())
        if owner_id is not None and owner_id in self.sign_in_preview_owner_values():
            named |= set(self.sign_in_preview_method_values())
        return tuple(method for method in METHOD_CONNECTIONS if method in named)

    def preview_methods_for(self, owner_id: uuid.UUID) -> tuple[str, ...]:
        """ADR 0053: for a preview account only, the preview methods not open to everyone (its
        devices show them on the sign-in screen, marked "Preview"); none for anyone else."""
        if owner_id not in self.sign_in_preview_owner_values():
            return ()
        return tuple(method for method in self.sign_in_preview_method_values()
                     if method not in self.sign_in_method_values())

    def ways_open_for(self, owner_id: uuid.UUID) -> bool:
        """Whether the account's "Ways to sign in" exists (ADR 0051): a way besides Google is open
        to it, or connecting new ways automatically applies to it. Never with the defaults."""
        return set(self.sign_in_methods_for(owner_id)) != {"google"} \
            or self.auto_link_open_for(owner_id)

    def auto_link_open_for(self, owner_id: uuid.UUID) -> bool:
        """Whether connecting new ways automatically applies to this account at all."""
        return self.auto_link == "on" or (
            self.auto_link == "preview" and owner_id in self.sign_in_preview_owner_values())

    def sign_in_method_values(self) -> tuple[str, ...]:
        """The open methods, in the order the sign-in screens show them (Google, Apple, email),
        less the stopped ones (ADR 0053)."""
        return self._ordered(self.sign_in_methods)

    def link_address_key_bytes(self) -> bytes | None:
        """LINK_ADDRESS_KEY decoded, or None when it is not exactly 32 bytes of base64."""
        if self.link_address_key is None:
            return None
        try:
            key = base64.b64decode(self.link_address_key.get_secret_value().strip(),
                                   validate=True)
        except (binascii.Error, ValueError):
            return None
        return key if len(key) == 32 else None

    def native_attempt_key_bytes(self) -> bytes | None:
        """NATIVE_ATTEMPT_KEY decoded, or None when it is not exactly 32 bytes of base64."""
        if self.native_attempt_key is None:
            return None
        try:
            key = base64.b64decode(self.native_attempt_key.get_secret_value().strip(),
                                   validate=True)
        except (binascii.Error, ValueError):
            return None
        return key if len(key) == 32 else None

    def native_sign_in(self) -> bool:
        """Whether the native apps may sign in here (ADR 0047)."""
        return self.deployment_mode == "hosted" and self.oidc_native_client_id is not None

    def mobile_blocked_update_values(self) -> frozenset[str]:
        return frozenset(_items(self.mobile_blocked_updates))

    def companion_chat(self) -> bool:
        """Whether readers can talk with Mothli on this server: the streamed, checked chat inside a
        book and on the home screen, with the page context and read map it needs. Hosted mode tells
        the app at sign-in (``GET /api/auth/session``), so it shows no chat where there is none."""
        return bool(self.reader_conversation_stream and self.reader_page_context
                    and self.reader_read_map)

    def history_import(self) -> bool:
        """Whether a hosted reader may bring in, see and forget a history from other reading apps
        (ADR 0059 part 7). Hosted mode tells the clients at sign-in (``GET /api/auth/session``)."""
        return self.deployment_mode == "hosted" and self.hosted_history_import

    def polar_prices(self) -> frozenset[str]:
        """Mothli's own Polar price ids, monthly and yearly, old and current: a message about
        any other price is not Mothli's (ADR 0045 step 3)."""
        return frozenset(_items(self.polar_price_monthly) + _items(self.polar_price_yearly))

    def _store_values(self, store: str) -> dict[str, str]:
        names = APPLE_SETTINGS if store == "apple" else GOOGLE_SETTINGS
        return {name: getattr(self, name.lower()).strip() for name in names}

    def store_on(self, store: str) -> bool:
        """Whether purchases in this store (``apple`` or ``google``) are honoured here (ADR
        0058): hosted mode, and every one of its settings set."""
        return self.deployment_mode == "hosted" and all(self._store_values(store).values())

    def stores_on(self) -> tuple[str, ...]:
        return tuple(store for store in ("apple", "google") if self.store_on(store))

    def _check_stores(self) -> None:
        """ADR 0058: a store is off with none of its settings, on with all of them; anything in
        between is refused, by name. The values' shapes are checked; the key files are read by
        the web process at startup (``store_purchases.load_store_clients``)."""
        for store in ("apple", "google"):
            values = self._store_values(store)
            for name, value in values.items():
                setattr(self, name.lower(), value)
            given = [name for name, value in values.items() if value]
            if not given:
                continue
            missing = [name for name, value in values.items() if not value]
            if missing:
                raise ValueError(f"{given[0]} requires " + ", ".join(missing)
                                 + " (a store is on with all of its settings, or none)")
            if self.deployment_mode != "hosted":
                raise ValueError(f"{given[0]} is a hosted-mode setting")
            for name, value in values.items():
                rule = _STORE_RULES[name]
                if not rule[0].fullmatch(value):
                    raise ValueError(f"{name} must be {rule[1]}")
        if self.apple_product_monthly and self.apple_product_monthly == self.apple_product_yearly:
            raise ValueError("APPLE_PRODUCT_MONTHLY and APPLE_PRODUCT_YEARLY are the same")
        if self.google_play_base_monthly and \
                self.google_play_base_monthly == self.google_play_base_yearly:
            raise ValueError("GOOGLE_PLAY_BASE_MONTHLY and GOOGLE_PLAY_BASE_YEARLY are the same")

    def operator_published(self) -> bool:
        """Whether all three of the operator's details are set, so the public pages can be
        published in full (ADR 0045 step 8)."""
        return bool(self.operator_legal_name and self.operator_country
                    and self.operator_contact_email)

    def oidc_signing_algorithm_values(self) -> tuple[str, ...]:
        return tuple(item.strip() for item in self.oidc_signing_algorithms.split(",") if item.strip())

    def trusted_host_values(self) -> tuple[str, ...]:
        return tuple(item.strip() for item in self.trusted_hosts.split(",") if item.strip())

    def llm_env(self) -> dict:
        """The env mapping handed to ``LLMClient(env=...)`` — settings values only (the process env is
        deliberately NOT consulted twice; one source of truth)."""
        pairs = {
            "OPENAI_API_KEY": self.openai_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_api_key,
            "OPENAI_BASE_URL": self.openai_base_url,
            "EMBED_PROVIDER": self.embed_provider,
            "EMBED_BASE_URL": self.embed_base_url,
            "EMBED_API_KEY": self.embed_api_key,
            "EMBED_MODEL": self.embed_model,
            "LLM_CHEAP_MODEL": self.llm_cheap_model,
            "LLM_LARGE_MODEL": self.llm_large_model,
            "LLM_TRANSPORT": self.llm_transport,
        }
        return {k: v for k, v in pairs.items() if v}
