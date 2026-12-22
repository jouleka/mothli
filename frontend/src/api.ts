import type { CharacterScene, Reminder } from "./companion/reminder";
export type { CharacterScene } from "./companion/reminder";
/** The backend client (ADR 0007 D-A11 routes). The client NEVER computes the spoiler frontier —
 * it reports (cfi, offset) and renders whatever the clamped server routes return. */

import { randomUuid } from "./reader/uuid";
import {
  acknowledgePosition,
  activeOfflineOwner,
  announceNewSignInMethod,
  announcePendingDeletion,
  announceSignedOut,
  BOOK_GONE_EVENT,
  applyPendingMarks,
  discardPositionBeforeEpoch,
  forgetBookOnDevice,
  pendingPosition,
  positionRequestBody,
  purgeOfflineTenant,
  queueMarkCreate,
  queueMarkDelete,
  queueMarkUpdate,
  queuePosition,
  trackPositionDelivery,
} from "./pwa/offline";
import { MOTHLI_PLAN, noteMothliPlan } from "./ui/mothliStanding";
import { AI_CONSENT_REQUIRED, noteAiConsentRequired } from "./ui/aiConsent";
import type { Earlier, PersonHistory, Refresher, SeriesEdit, SeriesShelf } from "./series/model";
import type {
  AskAnswer, BookTurn, ConversationMessage, HomeTurn, ReadFrontier, SelectionAction, SelectionAssistAnswer,
} from "./companion/wire";

// The companion's wire shapes live with the companion core (companion/wire.ts), unchanged.
export type {
  AskAnswer, AskCitation, AskClaim, AskCost, BookTurn, ConversationMessage, HomeTurn, ReadFrontier, ReadSkipped, SelectionAction, SelectionAssistAnswer, SuggestedBook,
} from "./companion/wire";

export type Book = { book_id: string; title: string; author: string | null; source?: string };
/** A public-domain book from the curated catalogue; `book_id` is set once it is on the shelf. */
export type Classic = { id: string; title: string; author: string; language: string; book_id: string | null };
/** One page of the public-domain catalogue. `total` is its whole size, `matches` this search's. */
export type ClassicsCatalog = {
  enabled: boolean;
  source: string;
  source_url: string;
  total: number;
  matches: number;
  languages: { code: string; count: number }[];
  genres: { id: string; label: string }[];
  moods: { id: string; label: string }[];
  books: Classic[];
  covers?: boolean;
};
/** A title in the reader's history from other reading apps. Its id is a string in both modes
 * (hosted: a public UUID; local: a number written as a string), ADR 0059 part 6. */
export type HistoryEntry = {
  id: string;
  title: string;
  author: string;
  status: "read" | "reading" | "want" | "abandoned" | null;
  rating: number | null;
  finished_on: string | null;
  added_on: string | null;
  /** The free-library book this title is, when there is one; `book_id` once it is on the shelf. */
  classic_id: string | null;
  isbn?: string | null;
  book_id: string | null;
  sources: string[];
  highlights: number;
  has_review: boolean;
};
export type HistoryPage = {
  books: number;
  highlights: number;
  with_highlights: number;
  free: number;
  by_status: Record<"read" | "reading" | "want" | "abandoned", number>;
  matches: number;
  entries: HistoryEntry[];
};
/** A highlight or note of a title. In a page of marks its id is its fingerprint (32 hex), the same
 * on every page and after every re-import; asked without `marks_limit`, an ordinal ("0", "1", …). */
export type HistoryMark = { id: string; text: string; note: string | null; location: string | null; made_at: string | null; source: string };
/** `GET /api/history/{id}?marks_limit=N` (N 1..100; the web asks for 50): the first N marks
 * (ADR 0059 addendum, 2026-12-10). The heading counts `highlights`, never `marks.length`. */
export type HistoryDetail = HistoryEntry & {
  review: string | null;
  isbn: string | null;
  marks: HistoryMark[];
  /** An opaque cursor for `historyMarks`, or null when there are no more marks. */
  marks_next: string | null;
};
/** `GET /api/history/{id}/marks?after=C&limit=N` (N 1..100, 50): the marks after cursor C. A 404
 * means the title is gone; a client stops when `next` is null. */
export type HistoryMarksPage = { marks: HistoryMark[]; next: string | null };
export type HistoryImported = { books_added: number; books_updated: number; highlights_added: number; skipped: number };
/** What one uploaded export held (`found`) and what of it was new, ADR 0059 part 6. */
export type HistoryUploaded = HistoryImported & { source: string; found: { books: number; highlights: number } };
/** Local only: what a source read on the server (a Kobo or Apple Books database, Readwise) held. */
export type HistorySources = HistoryImported & { sources: { source: string; books: number; highlights: number }[] };
export type ClassicsSearch = {
  q?: string;
  language?: string;
  genre?: string;
  mood?: string;
  offset?: number;
  limit?: number;
};
/** A row of books on the library's front page: the most read, a mood, or a genre. */
export type ClassicShelf = { kind: "popular" | "mood" | "genre"; id: string; title: string; books: Classic[] };
export type ClassicDetail = Classic & {
  genres: { id: string; label: string }[];
  minutes: number | null;
  blurb: string;
  source_url: string;
};
export type AiRuntime = {
  mode: "demo" | "live";
  provider: string;
  models: { extraction: string; synthesis: string };
  completion_status: "ready" | "unchecked" | "degraded";
  embedding_mode: "demo" | "live";
  local_testing?: boolean;
  reasoning?: { extraction: string; selection: string; synthesis: string; review: string } | null;
};
export type BookType = "novel" | "anthology" | "drama" | "poetry" | "nonfiction" | "reference" | "unknown";
export type BookProfile = {
  book_type: BookType;
  confidence: number;
  detector_version: string;
  signals: string[];
};
export type Atom = { ordinal: number; href: string; title: string; part_label: string; char_len: number; chapter_number?: number | null; content_role?: string | null;
  /** The book's own chapter number (as Mothli counts them); null for a piece in no chapter. */
  content_number?: number | null };
export type Manifest = {
  book_id: string;
  atom_set_version: string;
  mode: string;
  content_language: string;
  book_profile: BookProfile;
  atoms: Atom[];
  content_chapters?: number;
  content_count?: number;
};
export type Position = {
  read_gap_seconds?: number | null;
  bookmark: number; cfi: string | null; ingest_progress?: number; position_epoch: number; atoms?: number;
  /** With the read map: the chapter the reader is in now (1-based), 0 when nothing is read. */
  place_chapter?: number;
  completed_chapter?: number; current_offset?: number; high_water_offset?: number;
  position_version?: number; last_opened_at?: string; updated_at?: string; queued?: boolean;
};
export type PutPosition = {
  read_gap_seconds?: number | null;
  bookmark: number; current_chapter: number; chapter_progress: number; position_epoch: number;
  cfi?: string | null; completed_chapter?: number; current_offset?: number;
  high_water_offset?: number; position_version?: number; applied?: boolean; conflict?: string | null;
  queued?: boolean;
};
/** A person in the story memory: a number locally, a UUID in hosted mode. */
export type EntityId = number | string;
// a bookmark-bounded surface form -> its entity, so a clicked name opens the one card (LIT-30)
export type CastMember = { name: string; entity_id: EntityId };
export type CatchMeUp = {
  // recap = the flowing "story so far" (hero); now = the tight "right now" one-liner (sidebar);
  // cast = the bookmark-bounded names the recap renders as clickable name affordances (LIT-29/30)
  recap: string | null; now: string | null; as_of_chapter: number;
  cast_size: number; open_threads: number; cast: CastMember[]; cached: boolean;
};
/** How much of each chapter the reader has read, 0 to 1. */
export type ReadMap = { chapters: { atom: number; read: number }[] };
/** What another reading app recorded about a book, for the reader to accept or not. */
export type ReadOffer = {
  kind: "finished" | "progress" | "skipped"; sources: string[]; finished_on: string | null;
  chapter: number | null; atoms: number[];
  /** For "skipped": the chapters in words, e.g. "chapters 1 and 2". */
  chapters?: string;
  /** For "skipped": those of them the reader turned through quickly here. */
  skimmed?: number[];
};
/** Chapters before the reader's place not read in full here, and which of them were skimmed. */
export type SkippedChapters = { atoms: number[]; chapters: string; skimmed?: number[] };
/** One thing Mothli remembers about the reader, from something the reader said. ``book`` is set
 * when it is about one book; ``message`` is the reader's own words, when the server may show them. */
export type Recollection = {
  /** A row number in local mode; in hosted mode a UUID, the only id a hosted URL carries. */
  id: number | string;
  kind: "about" | "taste" | "plan" | "feeling";
  text: string;
  said_at: string;
  book: { book_id: string; title: string } | null;
  message: string | null;
};
export type RecollectionList = { recollections: Recollection[]; hidden: number };
export type ReadAnchor = { atom: number; quote: string; prefix: string; cfi: string; position_epoch: number };
export const ASK_TIMEOUT_MS = 60_000;
// null until the server has answered once: whether it offers replies sentence by sentence.
let streamedReplies: boolean | null = null;
/** A reply the reader stopped, or one the panel dropped: the request was aborted on purpose. */
export const ASK_STOPPED = "ask_stopped";
/** One controller for a question: aborted when the reply takes too long, or when the caller's
 * ``signal`` fires (the reader pressed Cancel, or the reply was dropped from the screen). Stopping
 * the request matters: a streamed reply the server finishes is stored, and would come back. */
function askController(signal?: AbortSignal) {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), ASK_TIMEOUT_MS);
  const stop = () => controller.abort();
  if (signal?.aborted) controller.abort();
  else signal?.addEventListener("abort", stop, { once: true });
  return {
    signal: controller.signal,
    failed: (error: unknown): unknown =>
      signal?.aborted ? new ApiError("The reply was stopped.", 499, ASK_STOPPED)
      : controller.signal.aborted ? new ApiError("The reply is taking longer than expected.", 504, "ask_timeout")
      : error,
    done: () => {
      window.clearTimeout(timeout);
      signal?.removeEventListener("abort", stop);
    },
  };
}
export type ChapterCloseout = AskAnswer & { chapter: number };
// a character's tie to another entity, phrased by `direction` relative to the queried character (LIT-30)
export type Tie = { entity_id: EntityId; name: string; rel_type: string; label: string; direction: "in" | "out" };
export type Character = {
  partial?: boolean;
  as_of_chapter: number; entity_id: EntityId; name: string; type: string;
  aliases: string[]; first_seen: number; status: unknown; ties: Tie[];
  /** Newer servers: what Mothli last noted about a place, group or thing (null for people), and
   * the people in its events, most shared first (empty for people). */
  note?: string | null; related?: { entity_id: EntityId; name: string }[];
};
/** A person, place, group ("faction") or thing ("object") known as of the reader's place. */
export type StoryEntity = {
  entity_id: EntityId; name: string; type: string; aliases: string[]; first_seen: number; note: string | null;
};
export type AtlasTie = {
  src_entity: EntityId; dst_entity: EntityId; label: string; rel_type: string;
  revealed_at: number; invalid_at: number | null; shared_event?: string;
};
export type PencilMark = {
  entity_id: EntityId; together: EntityId | null; revision: number;
  nickname: string; note: string; description: string; hidden: boolean; incorrect: boolean;
};
export type Atlas = StoryEntities & { max_chapter: number; relationships: AtlasTie[]; personal: PencilMark[] };
export type StoryEntities = { gaps?: boolean; as_of_chapter: number; entities: StoryEntity[] };
/** One chapter of a name's appearances on the pages the reader has read, latest chapter first. */
export type EncounterChapter = { atom: number; mentions: number; events: string[]; scenes: CharacterScene[] };
export type Encounters = {
  chapters: EncounterChapter[]; next: number | null; first: { atom: number; scene: CharacterScene } | null;
};
/** A name with no card, looked for on the read pages: `matched` is what of the text was searched. */
export type Mentions = { chapters: Omit<EncounterChapter, "events">[]; next: number | null; matched: string[] };
export type FreeTaste = {
  status: "open" | "read" | "waiting" | "unavailable";
  book_id: string | null;
  through: number | null;
};
/** An older server's cast (`/graph`) as entities: people only. */
export function entitiesFromGraph(graph: Graph): StoryEntities {
  return { as_of_chapter: graph.as_of_chapter, entities: (graph.characters ?? [])
    .filter((node) => !node.type || node.type === "character")
    .map((node) => ({ entity_id: node.entity_id, name: node.canonical_name, type: "character",
      aliases: node.aliases ?? [], first_seen: node.revealed_at, note: null })) };
}
export type IngestStatus = { ingest_progress: number; status: string; flags: string[]; error: string | null };
export type GraphNode = {
  entity_id: EntityId;
  canonical_name: string;
  type: string;
  revealed_at: number;
  aliases?: string[];
};
export type GraphEdge = {
  edge_id: EntityId; src_entity: EntityId; dst_entity: EntityId;
  rel_type: string; label: string; revealed_at: number; invalid_at: number | null;
};
export type Graph = { as_of_chapter: number; characters: GraphNode[]; relationships: GraphEdge[] };
// the codex "story broken down" (LIT-31): a chapter + its highlights (who first appears, its events)
export type ChapterNote = {
  chapter_key: string; revealed_at: number; title: string; summary: string;
  new_characters: { entity_id: EntityId; name: string }[]; events: string[];
  /** Hosted only: Mothli could not make notes on this chapter, so its summary is empty. */
  unremembered?: boolean;
  recovery?: "available" | "waiting" | "unavailable" | "recovered";
  recovered_summary?: string;
};
export type Notes = { as_of_chapter: number; cast: CastMember[]; chapters: ChapterNote[] };
export type ReaderPreferences = {
  font_size: "small" | "book" | "large" | "x-large";
  line_height: "compact" | "comfortable" | "relaxed";
  measure: "narrow" | "balanced" | "wide";
  theme: "paper" | "sepia" | "night" | "system";
  margins: "compact" | "balanced" | "generous";
  typeface: "publisher" | "serif" | "sans";
  preference_version: number;
};
export type BookSearchHit = {
  ordinal: number; href: string; title: string; part_label: string; snippet: string; score: number;
};
export type BookSearch = { as_of_chapter: number; hits: BookSearchHit[] };
export type ReaderMarkAnchor = {
  cfi: string;
  atom: number;
  quote?: { exact: string; prefix: string; suffix: string };
};
type ReaderMarkBase = {
  id: string; anchor: ReaderMarkAnchor; version: number; created_at: string; updated_at: string;
  highlight_id?: string | null;
  pending?: boolean;
};
export type HighlightMark = ReaderMarkBase & {
  kind: "highlight"; color: "yellow" | "green" | "blue" | "pink"; selected_text: string;
  body: null; label: null;
};
export type AnnotationMark = ReaderMarkBase & {
  kind: "annotation"; body: string; color: null; selected_text: null; label: null;
};
export type BookmarkMark = ReaderMarkBase & {
  kind: "bookmark"; label: string | null; color: null; selected_text: null; body: null;
};
export type ReaderMark = HighlightMark | AnnotationMark | BookmarkMark;
export type ReaderMarks = { as_of_chapter: number; marks: ReaderMark[] };
/** For the waiting screen of a reader who asked to delete their account: whether their plan
 * won't renew (cancelled, or its cancel on its way), and the day it is paid for until. */
export type PlanEnding = {
  wont_renew: boolean;
  ends: string | null;
  /** Optional: the reader's plans from Apple or Google, live or with a payment being retried,
   * where the server says (see `Plan.sources`). Deleting the account cancels none of them. */
  sources?: PlanSource[];
};

/** The seller recorded for this subscription. */
export type PlanProvider = "polar" | "apple" | "google";
/** One of the reader's live plans, by where it was bought (a gift is one too). And one that is
 * not live: a plan from Apple or Google whose paid time and grace are over while the store still
 * retries the payment is listed with `retrying` true and no `next_date`. It pays for nothing, so
 * the plan's `state` is then not `paying` unless something else pays. */
export type PlanSource = {
  provider: PlanProvider | "gift";
  plan: "monthly" | "yearly" | "gift" | null;
  renews: boolean;
  next_date: string | null;
  retrying: boolean;
  /** Where the reader changes or cancels it; null where there is nothing to manage. */
  manage_at: "web" | "app_store" | "google_play" | null;
};

export type Plan = {
  state: "new" | "ended" | "paying";
  why: "plan" | null;
  plan: "monthly" | "yearly" | "gift" | null;
  next_date: string | null;
  /** A live Polar plan of the reader's own, which they can cancel, keep or manage. */
  subscribed: boolean;
  cancel_scheduled: boolean;
  payment_retrying: boolean;
  /** Whether this server can cancel, keep and manage a plan at all. */
  manage: boolean;
  checkout: { provider: "polar" } | null;
  /** Optional (older servers leave them out): who pays for Mothli now, and every live plan by
   * where it was bought. `subscribed`, `cancel_scheduled` and
   * `payment_retrying` above stay about the Polar plan alone. */
  paid_by?: "gift" | PlanProvider | null;
  sources?: PlanSource[];
  /** What the Mothli apps are told about buying in their store. A browser is always answered
   * null (older servers leave it out). */
  store?: null;
};
/** Hosted: what `GET` and `PUT /api/consent/ai` answer (ADR 0047). */
export type AiConsent = {
  required_version: number;
  current: { decision: "granted" | "declined" | "withdrawn"; version: number; decided_at: string; client_kind: string } | null;
  /** Who would receive the reader's reading, by name, and what each does. */
  processors: { name: string; role: "writer" | "checker"; does: string }[];
};
/** Hosted (ADR 0051): where the reader is signed in. No network detail is kept or shown. */
export type SignedInPlace = {
  id: string;
  kind: "web" | "ios" | "android";
  device_label: "Web" | "iPhone" | "Android";
  created_at: string;
  last_seen_at: string;
  current: boolean;
};
/** Hosted (ADR 0051): a change to how the account signs in, shown until acknowledged. */
export type IdentityNotice = {
  id: string;
  kind: "identity_added" | "identity_removed" | "signed_out_everywhere";
  provider: string | null;
  client_kind: "web" | "ios" | "android" | null;
  automatic: boolean;
  at: string;
  /** ADR 0052: the way of signing in it is about, and whether it is answered ("Yes, this was
   * me" / "No, remove it") rather than acknowledged. */
  identity_id?: string | null;
  answer?: boolean;
  /** ADR 0054: why a way was removed, and the masked address it was used with. */
  reason?: "removed" | "not_mine" | "not_accepted" | "operator" | null;
  email_hint?: string | null;
};
/** What a session on probation is told where probation shuts the door (ADR 0052). */
export const NEW_SIGN_IN_METHOD = "new_sign_in_method";
/** What a change that needs a fresh sign-in answers when this session's is not. */
export const REAUTH_REQUIRED = "reauth_required";

/** What every hosted route answers while the reader's account waits to be erased. */
export const PENDING_DELETION = "account_pending_deletion";

export class ApiError extends Error {
  status: number;
  code: string | null;

  constructor(message: string, status: number, code: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

// Both modes answer a book that is not on this reader's shelf with exactly this.
const UNKNOWN_BOOK = "unknown book";
// FastAPI's own answer for a path this server does not have at all.
const NO_SUCH_ROUTE = "Not Found";

async function j<T>(res: Response): Promise<T> {
  if (!res.ok) {
    // Hosted mode: the sign-in has ended. The app shows the sign-in screen (main.tsx).
    if (res.status === 401) announceSignedOut();
    // surface the server's human message (FastAPI's {"detail": ...}), not raw status + JSON
    const text = await res.text();
    let msg = `the server said no (${res.status})`;
    let code: string | null = null;
    try {
      const detail = (JSON.parse(text) as { detail?: unknown }).detail;
      if (res.status === 404 && detail === UNKNOWN_BOOK) {
        const book = /\/api\/books\/([^/?#]+)/.exec(res.url)?.[1];
        if (book) globalThis.dispatchEvent(new CustomEvent(BOOK_GONE_EVENT, { detail: decodeURIComponent(book) }));
      }
      if (typeof detail === "string" && detail) msg = detail;
      if (detail && typeof detail === "object") {
        const structured = detail as { code?: unknown; message?: unknown; erase_after?: unknown };
        if (typeof structured.message === "string" && structured.message) msg = structured.message;
        if (typeof structured.code === "string" && structured.code) code = structured.code;
        // Hosted mode: the account waits to be erased. The app shows the choice to keep it.
        if (res.status === 403 && code === PENDING_DELETION && typeof structured.erase_after === "string")
          announcePendingDeletion(structured.erase_after);
        // Hosted mode: this session's way of signing in is new and on probation (ADR 0052).
        if (res.status === 403 && code === NEW_SIGN_IN_METHOD) {
          const until = (detail as { until?: unknown }).until;
          announceNewSignInMethod(typeof until === "string" ? until : null);
        }
        // Hosted mode: Mothli needs the plan. Every panel shows its invitation (ADR 0045).
        if (res.status === 402 && code === MOTHLI_PLAN)
          noteMothliPlan((detail as { why?: unknown }).why, /\/api\/books\/([^/?#]+)/.exec(res.url)?.[1]);
        // Hosted mode: Mothli needs the reader's OK about AI companies first (ADR 0047). Every
        // panel shows the consent step.
        if (res.status === 403 && code === AI_CONSENT_REQUIRED) noteAiConsentRequired();
      }
    } catch {
      if (text) msg = text;
    }
    throw new ApiError(msg, res.status, code);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** A streamed reply's own error event. One refused because Mothli needs the plan (the reader ended
 * between the gate and the reply's first call) is told to the panels, as a 402 answer is. */
type StreamError = { type: "error"; status: number; message: string; code?: string; why?: unknown };
function streamFailure(event: StreamError): ApiError {
  if (event.status === 402 && event.code === MOTHLI_PLAN) noteMothliPlan(event.why);
  if (event.status === 403 && event.code === AI_CONSENT_REQUIRED) noteAiConsentRequired();
  return new ApiError(event.message, event.status, event.code ?? null);
}

function csrfHeaders(): Record<string, string> {
  const entry = document.cookie.split(";").map((item) => item.trim()).find(
    (item) => item.startsWith("__Host-litlet-csrf="),
  );
  if (!entry) return {};
  const value = entry.slice(entry.indexOf("=") + 1);
  return value ? { "X-CSRF-Token": decodeURIComponent(value) } : {};
}

// The header keeps the portable JSON unchanged for servers without pass-aware marks.
function markHeaders(epoch?: number): Record<string, string> {
  return { "content-type": "application/json", ...csrfHeaders(),
    ...(epoch === undefined ? {} : { "X-Reader-Epoch": String(epoch) }) };
}

/** Routes this server does not have at all, learned from its first "Not Found" this session:
 * hosted mode has none of the reader-key routes, for example. Asked once, then
 * answered here with the same 404, so the console and the server's log are not filled with the
 * same refusal on every page. A 404 that says anything else (a book the reader does not have, a
 * switched-off feature) is never kept: those can change and are asked every time. */
const missingRoutes = new Set<string>();

async function unlessMissing(route: string, request: () => Promise<Response>): Promise<Response> {
  if (missingRoutes.has(route))
    return new Response(JSON.stringify({ detail: NO_SUCH_ROUTE }), {
      status: 404, headers: { "content-type": "application/json" },
    });
  const response = await request();
  if (response.status === 404) {
    const detail = await response.clone().json().then(
      (body: { detail?: unknown } | null) => body?.detail,
      () => null,
    );
    if (detail === NO_SUCH_ROUTE) missingRoutes.add(route);
  }
  return response;
}

/** Tests only: forget what this session learned about the server's routes. */
export function forgetMissingRoutes(): void {
  missingRoutes.clear();
}

function offlineFailure(error: unknown): boolean {
  return error instanceof TypeError || (typeof navigator !== "undefined" && !navigator.onLine);
}

function optimisticBase(anchor: ReaderMarkAnchor) {
  const timestamp = new Date().toISOString();
  return {
    id: `offline-${randomUuid()}`,
    anchor,
    version: 1,
    created_at: timestamp,
    updated_at: timestamp,
    pending: true,
  };
}

const recapRequests = new Map<string, Promise<CatchMeUp>>();
function requestRecap(id: string, bookmark?: number): Promise<CatchMeUp> {
  const owner = activeOfflineOwner();
  const key = JSON.stringify([owner, id, bookmark ?? null]);
  const pending = recapRequests.get(key);
  if (pending) return pending;
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 60_000);
  const request = unlessMissing("catch-me-up", () =>
    fetch(`/api/books/${id}/catch-me-up${bookmark != null ? `?bookmark=${bookmark}` : ""}`, { signal: controller.signal }))
    .then((response) => j<CatchMeUp>(response))
    .then((value) => {
      if (owner !== activeOfflineOwner()) throw new ApiError("Your reading session changed. Reopen the book.", 409, "session_changed");
      return value;
    })
    .catch((error: unknown) => {
      if (controller.signal.aborted) throw new ApiError("The recap is taking longer than expected.", 504, "recap_timeout");
      throw error;
    })
    .finally(() => {
      window.clearTimeout(timeout);
      if (recapRequests.get(key) === request) recapRequests.delete(key);
    });
  recapRequests.set(key, request);
  return request;
}

export const api = {
  aiRuntime: (signal?: AbortSignal) =>
    fetch("/api/health/ai", { signal, cache: "no-store" }).then((r) => j<AiRuntime>(r)),
  checkAiRuntime: (signal?: AbortSignal) =>
    fetch("/api/health/ai/check", { method: "POST", headers: csrfHeaders(), signal, cache: "no-store" })
      .then((r) => j<AiRuntime>(r)),
  books: () => fetch("/api/books").then((r) => j<Book[]>(r)),
  // Books that belong together (ADR 0065). An older server has none of these routes.
  series: () => unlessMissing("series", () => fetch("/api/series", { cache: "no-store" })).then((r) => j<SeriesShelf>(r)),
  saveSeries: (id: string | null, body: SeriesEdit) =>
    fetch(`/api/series${id ? `/${encodeURIComponent(id)}` : ""}`, {
      method: id ? "PUT" : "POST", headers: { "content-type": "application/json", ...csrfHeaders() }, body: JSON.stringify(body),
    }).then((r) => j<SeriesShelf>(r)),
  dissolveSeries: (id: string) =>
    fetch(`/api/series/${encodeURIComponent(id)}`, { method: "DELETE", headers: csrfHeaders() }).then((r) => j<void>(r)),
  notTogether: (book_ids: string[]) =>
    fetch("/api/series/not-together", {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() }, body: JSON.stringify({ book_ids }),
    }).then((r) => j<void>(r)),
  /** The volumes before this one, and who here was met there. */
  earlier: (id: string, signal?: AbortSignal) =>
    unlessMissing("earlier", () => fetch(`/api/books/${id}/earlier`, { signal, cache: "no-store" })).then((r) => j<Earlier>(r)),
  refresher: (id: string, signal?: AbortSignal) =>
    unlessMissing("refresher", () => fetch(`/api/books/${id}/refresher`, { signal, cache: "no-store" })).then((r) => j<Refresher>(r)),
  personHistory: (id: string, entityId: EntityId, together: EntityId | null, signal?: AbortSignal) =>
    fetch(`/api/books/${id}/earlier/${encodeURIComponent(String(entityId))}`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ together }), signal, cache: "no-store",
    }).then((r) => j<PersonHistory>(r)),
  /** The reader's word on a match; `same` null takes it back. */
  samePerson: (id: string, entityId: EntityId, match: { book_id: string; entity_id: EntityId }, same: boolean | null) =>
    fetch(`/api/books/${id}/earlier/${encodeURIComponent(String(entityId))}`, {
      method: "PUT", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ book_id: match.book_id, entity_id: match.entity_id, same }),
    }).then((r) => j<void>(r)),
  classics: (search: ClassicsSearch = {}) => {
    const params = new URLSearchParams();
    if (search.q) params.set("q", search.q);
    if (search.language) params.set("language", search.language);
    if (search.genre) params.set("genre", search.genre);
    if (search.mood) params.set("mood", search.mood);
    if (search.offset) params.set("offset", String(search.offset));
    if (search.limit) params.set("limit", String(search.limit));
    const query = params.toString();
    return fetch(`/api/classics${query ? `?${query}` : ""}`).then((r) => j<ClassicsCatalog>(r));
  },
  classicsFront: (language = "") =>
    fetch(`/api/classics/front${language ? `?language=${encodeURIComponent(language)}` : ""}`).then((r) =>
      j<{ shelves: ClassicShelf[]; covers?: boolean }>(r),
    ),
  classic: (id: string) => fetch(`/api/classics/${encodeURIComponent(id)}`).then((r) => j<ClassicDetail>(r)),
  history: (search: { status?: string; only?: string; q?: string; offset?: number; limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (search.status) params.set("status", search.status);
    if (search.only) params.set("only", search.only);
    if (search.q) params.set("q", search.q);
    if (search.offset) params.set("offset", String(search.offset));
    if (search.limit) params.set("limit", String(search.limit));
    const query = params.toString();
    return fetch(`/api/history${query ? `?${query}` : ""}`, { cache: "no-store" }).then((r) => j<HistoryPage>(r));
  },
  /** A passage the reader once marked, picked at random, to greet them with. */
  historyGlimpse: () =>
    fetch("/api/history/glimpse", { cache: "no-store" }).then((r) =>
      j<{ mark: { text: string; entry_id: string; title: string; author: string } | null }>(r),
    ),
  /** A title with its first page of marks (ADR 0059 addendum); `marks_next` leads to the rest. */
  historyEntry: (id: string, marksLimit = 50) =>
    fetch(`/api/history/${encodeURIComponent(id)}?marks_limit=${marksLimit}`, { cache: "no-store" }).then((r) =>
      j<HistoryDetail>(r),
    ),
  /** The marks after cursor `after` (opaque, from `marks_next` or a page's `next`). */
  historyMarks: (id: string, after: string, limit = 50) =>
    fetch(`/api/history/${encodeURIComponent(id)}/marks?after=${encodeURIComponent(after)}&limit=${limit}`, {
      cache: "no-store",
    }).then((r) => j<HistoryMarksPage>(r)),
  /** One export file, read on the server (ADR 0059): what it held and what of it was new. A refusal
   * carries the server's own line for the reader. The file's name stays on this device. */
  uploadHistory: (file: File) => {
    const form = new FormData();
    form.append("file", file, "export");
    return fetch("/api/history/upload", { method: "POST", headers: csrfHeaders(), body: form }).then((r) =>
      j<HistoryUploaded>(r),
    );
  },
  /** Local only: Kobo's KoboReader.sqlite, or the two Apple Books database files from a Mac. */
  importHistoryDatabases: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file, file.name);
    return fetch("/api/history/import-databases", { method: "POST", headers: csrfHeaders(), body: form }).then((r) =>
      j<HistorySources>(r),
    );
  },
  /** Local only: brings a reader's Readwise highlights with the access token they paste; the token
   * is not kept. */
  importReadwise: (token: string) =>
    fetch("/api/history/readwise", {
      method: "POST",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ token }),
    }).then((r) => j<HistorySources>(r)),
  /** Records that a book on the shelf is the reader's own copy of a title in their history. */
  setHistoryBook: (id: string, bookId: string) =>
    fetch(`/api/history/${encodeURIComponent(id)}/book`, {
      method: "PUT",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ book_id: bookId }),
    }).then((r) => j<HistoryEntry>(r)),
  forgetHistory: (id?: string) =>
    fetch(id === undefined ? "/api/history" : `/api/history/${encodeURIComponent(id)}`, { method: "DELETE", headers: csrfHeaders() }).then((r) => {
      if (!r.ok) throw new Error("Couldn’t remove it.");
    }),
  /** Says which covers the page is about to show, so the server starts fetching them. */
  addClassic: (id: string) =>
    fetch(`/api/classics/${encodeURIComponent(id)}`, { method: "POST", headers: csrfHeaders() }).then(
      (r) => j<{ book_id: string }>(r),
    ),
  importBook: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch("/api/books", { method: "POST", headers: csrfHeaders(), body: fd }).then(
      (r) => j<{ book_id: string }>(r),
    );
  },
  /** Takes the book off the reader's shelf, then forgets it on this device (offline copy, what
   * this browser kept for it). A book already gone is gone: the device is cleared all the same. */
  deleteBook: async (id: string) => {
    try {
      await fetch(`/api/books/${encodeURIComponent(id)}`, { method: "DELETE", headers: csrfHeaders() })
        .then((r) => j<void>(r));
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) throw error;
    }
    await forgetBookOnDevice(id);
  },
  manifest: (id: string) => fetch(`/api/books/${id}/manifest`).then((r) => j<Manifest>(r)),
  epubUrl: (id: string) => `/api/books/${id}/epub`,
  position: async (id: string) => {
    const value = await fetch(`/api/books/${id}/position`).then((r) => j<Position>(r));
    const queued = pendingPosition(id);
    if (!queued || (
      queued.position_epoch != null && Number(queued.position_epoch) !== value.position_epoch
    )) return value;
    const completed = Number(queued.completed_chapter ?? value.completed_chapter ?? value.bookmark);
    const offset = Number(queued.offset ?? value.current_offset ?? 0);
    return {
      ...value,
      bookmark: Math.max(value.bookmark, completed),
      completed_chapter: Math.max(value.completed_chapter ?? value.bookmark, completed),
      current_offset: offset,
      high_water_offset: Math.max(value.high_water_offset ?? 0, offset, Number(queued.high_water_offset ?? 0)),
      cfi: typeof queued.cfi === "string" ? queued.cfi : value.cfi,
      queued: true,
    };
  },
  readerPreferences: (id: string) =>
    fetch(`/api/books/${id}/preferences`).then((r) => j<ReaderPreferences>(r)),
  searchBook: (id: string, query: string, limit = 20) => {
    const params = new URLSearchParams({ q: query, limit: String(limit) });
    return fetch(`/api/books/${id}/search?${params}`).then((r) => j<BookSearch>(r));
  },
  readerMarks: async (id: string) => {
    const value = await fetch(`/api/books/${id}/marks`).then((r) => j<ReaderMarks>(r));
    return { ...value, marks: applyPendingMarks(id, value.marks) };
  },
  readerMarksExportUrl: (id: string) => `/api/books/${id}/marks/export`,
  createHighlight: (
    id: string,
    value: { anchor: ReaderMarkAnchor; color: HighlightMark["color"]; selected_text: string },
    epoch?: number,
  ) => fetch(`/api/books/${id}/highlights`, {
    method: "POST",
    headers: markHeaders(epoch),
    body: JSON.stringify(value),
  }).then((r) => j<HighlightMark>(r)).catch((error) => {
    if (!offlineFailure(error)) throw error;
    const mark: HighlightMark = {
      ...optimisticBase(value.anchor),
      kind: "highlight",
      color: value.color,
      selected_text: value.selected_text,
      body: null,
      label: null,
    };
    return queueMarkCreate(id, "highlights", value, mark, epoch) as HighlightMark;
  }),
  createAnnotation: (
    id: string,
    value: { anchor: ReaderMarkAnchor; body: string; highlight_id?: string },
    epoch?: number,
  ) => fetch(`/api/books/${id}/annotations`, {
    method: "POST",
    headers: markHeaders(epoch),
    body: JSON.stringify(value),
  }).then((r) => j<AnnotationMark>(r)).catch((error) => {
    if (!offlineFailure(error)) throw error;
    const mark: AnnotationMark = {
      ...optimisticBase(value.anchor),
      kind: "annotation",
      body: value.body,
      highlight_id: value.highlight_id ?? null,
      color: null,
      selected_text: null,
      label: null,
    };
    return queueMarkCreate(id, "annotations", value, mark, epoch) as AnnotationMark;
  }),
  createBookmark: (id: string, value: { anchor: ReaderMarkAnchor; label?: string }, epoch?: number) =>
    fetch(`/api/books/${id}/bookmarks`, {
      method: "POST",
      headers: markHeaders(epoch),
      body: JSON.stringify(value),
    }).then((r) => j<BookmarkMark>(r)).catch((error) => {
      if (!offlineFailure(error)) throw error;
      const mark: BookmarkMark = {
        ...optimisticBase(value.anchor),
        kind: "bookmark",
        label: value.label ?? null,
        color: null,
        selected_text: null,
        body: null,
      };
      return queueMarkCreate(id, "bookmarks", value, mark, epoch) as BookmarkMark;
    }),
  updateReaderMark: (id: string, mark: ReaderMark, value: string) => {
    const collection = `${mark.kind}s`;
    const key = mark.kind === "highlight" ? "color" : mark.kind === "annotation" ? "body" : "label";
    const body = { [key]: value };
    return fetch(`/api/books/${id}/${collection}/${mark.id}`, {
      method: "PATCH",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify(body),
    }).then((r) => j<ReaderMark>(r)).catch((error) => {
      if (!offlineFailure(error)) throw error;
      return queueMarkUpdate(id, mark, body);
    });
  },
  deleteReaderMark: (id: string, mark: ReaderMark) =>
    fetch(`/api/books/${id}/${mark.kind}s/${mark.id}`, {
      method: "DELETE",
      headers: csrfHeaders(),
    }).then((r) => j<void>(r)).catch((error) => {
      if (!offlineFailure(error)) throw error;
      queueMarkDelete(id, mark);
    }),
  putReaderPreferences: (id: string, preferences: Omit<ReaderPreferences, "preference_version">) =>
    fetch(`/api/books/${id}/preferences`, {
      method: "PUT",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify(preferences),
      keepalive: true,
    }).then((r) => j<ReaderPreferences>(r)),
  putPosition: (
    id: string,
    cfi: string,
    offset: number,
    completedChapter: number,
    positionEpoch: number,
    baseVersion: number,
    clientId: string,
    clientSequence: number,
  ) => {
    const owner = activeOfflineOwner();
    const url = `/api/books/${id}/position`;
    const body = {
      cfi,
      offset,
      completed_chapter: completedChapter,
      position_epoch: positionEpoch,
      base_version: baseVersion,
      client_id: clientId,
      client_sequence: clientSequence,
    };
    // keepalive: the flush-on-pagehide report must survive the page teardown
    let requestBody: Record<string, unknown> = body;
    return trackPositionDelivery(id, owner, () => {
      if (activeOfflineOwner() !== owner)
        return Promise.reject(new ApiError("the reader session changed before the position could be saved", 409));
      requestBody = positionRequestBody(id, owner, body);
      return fetch(url, {
        method: "PUT",
        headers: { "content-type": "application/json", ...csrfHeaders() },
        body: JSON.stringify(requestBody),
        keepalive: true,
      }).then((r) => j<PutPosition>(r)).then((saved) => {
        acknowledgePosition(id, requestBody, saved, owner);
        return saved;
      }).catch((error) => {
        // Signed out mid-read (hosted): keep the place like an offline one, sent after signing in.
        if (!offlineFailure(error) && !(error instanceof ApiError && error.status === 401)) throw error;
        if (activeOfflineOwner() !== owner)
          throw new ApiError("the reader session changed before the position could be saved", 409);
        return queuePosition(id, url, requestBody) as PutPosition;
      });
    });
  },
  resetPosition: (id: string, positionEpoch: number, fresh = false) => {
    const owner = activeOfflineOwner();
    return fetch(`/api/books/${id}/position/reset`, {
      method: "POST",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ position_epoch: positionEpoch, ...(fresh ? { fresh: true } : {}) }),
    }).then((r) => j<Position>(r)).then((saved) => {
      discardPositionBeforeEpoch(id, saved.position_epoch, owner);
      return saved;
    });
  },
  // bookmark is optional: omitted = the current frontier; set = the scrubber's past point (LIT-15).
  // Either way the server CLAMPS to the high-water — the client never widens its own frontier.
  catchMeUp: requestRecap,
  reminder: (id: string, place: ReadAnchor | { position_epoch: number; bookmark: number }, signal: AbortSignal) =>
    fetch(`/api/books/${id}/reminder`, {
      method: "POST", headers: { "Content-Type": "application/json", ...csrfHeaders() }, body: JSON.stringify(place),
      signal, cache: "no-store",
    }).then(r => j<Reminder>(r)),
  readFrontier: (id: string, anchor?: ReadAnchor) => fetch(`/api/books/${id}/read-frontier`, anchor ? {
    method: "PUT", headers: { "content-type": "application/json", ...csrfHeaders() }, body: JSON.stringify(anchor),
  } : {}).then((r) => j<ReadFrontier>(r)),
  askBook: (id: string, question: string, bookmark?: number, history?: ConversationMessage[], readFrontier?: ReadFrontier, signal?: AbortSignal) => {
    // A reply that has not arrived in a minute is not coming: stop waiting instead of leaving
    // the reader on the thinking dots with no way forward but Cancel.
    const request = askController(signal);
    return fetch(`/api/books/${id}/ask`, {
      method: "POST",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ question, ...(bookmark != null ? { bookmark } : {}), ...(history?.length ? { history } : {}), ...(readFrontier ? {read_frontier:readFrontier} : {}) }),
      signal: request.signal,
    }).then((r) => j<AskAnswer>(r)).catch((error: unknown) => {
      throw request.failed(error);
    }).finally(request.done);
  },
  /**
   * A reply delivered sentence by sentence, each already checked by the server. Resolves with
   * the complete answer, or with null when this server does not offer streamed replies (the
   * caller then asks the ordinary way).
   */
  /** The read map: what the reader has read of this book. 404 while the map is off. */
  readMap: (id: string) => fetch(`/api/books/${id}/read-map`).then((r) => j<ReadMap>(r)),
  /** A page read, or with ``skimmed`` one turned quickly on the way (remembered, never read). */
  readPage: (id: string, start: ReadAnchor, end: ReadAnchor, skimmed = false) => fetch(`/api/books/${id}/read-page`, {
    method: "PUT", headers: { "content-type": "application/json", ...csrfHeaders() },
    body: JSON.stringify(skimmed ? { start, end, skimmed } : { start, end }),
  }).then((r) => j<ReadFrontier & { skipped?: SkippedChapters | null }>(r)),
  readChapters: (id: string, atoms: number[], read: boolean, source: "told" | "import" = "told") =>
    fetch(`/api/books/${id}/read-chapters`, {
      method: "PUT", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ atoms, read, ...(source === "import" ? { source } : {}) }),
    }).then((r) => j<ReadFrontier>(r)),
  readOffer: (id: string) =>
    unlessMissing("read-offer", () => fetch(`/api/books/${id}/read-offer`)).then((r) => j<{ offer: ReadOffer | null }>(r)),
  /** The home conversation. 404 where the server does not have it switched on. */
  homeConversation: () => fetch("/api/reader/conversation").then((r) => j<{ turns: HomeTurn[] }>(r)),
  clearHome: () =>
    fetch("/api/reader/conversation", { method: "DELETE", headers: csrfHeaders() }).then(() => undefined),
  /** What Mothli remembers about the reader, newest first, and how many more are held back until
   * their pages are read again. 404 where the server does not keep any. */
  recollections: () =>
    fetch("/api/reader/recollections", { cache: "no-store" }).then((r) => j<RecollectionList>(r)),
  forgetRecollection: (id: Recollection["id"]) =>
    fetch(`/api/reader/recollections/${encodeURIComponent(String(id))}`, { method: "DELETE", headers: csrfHeaders() }).then((r) => {
      if (!r.ok && r.status !== 404) throw new ApiError("Couldn’t forget that.", r.status);
    }),
  forgetRecollections: () =>
    fetch("/api/reader/recollections", { method: "DELETE", headers: csrfHeaders() }).then((r) => {
      if (!r.ok) throw new ApiError("Couldn’t forget them.", r.status);
    }),
  askHome: async (question: string, onSentence: (text: string) => void, signal?: AbortSignal): Promise<AskAnswer> => {
    const request = askController(signal);
    try {
      const response = await fetch("/api/reader/ask/stream", {
        method: "POST",
        headers: { "content-type": "application/json", ...csrfHeaders() },
        body: JSON.stringify({ question }),
        signal: request.signal,
      });
      if (!response.ok || !response.body) return await j<AskAnswer>(response);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        for (let end = buffer.indexOf("\n\n"); end >= 0; end = buffer.indexOf("\n\n")) {
          const line = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          if (!line.startsWith("data: ")) continue;
          const event = JSON.parse(line.slice(6)) as
            | { type: "sentence"; text: string }
            | { type: "done"; answer: AskAnswer }
            | StreamError;
          if (event.type === "sentence") onSentence(event.text);
          else if (event.type === "done") return event.answer;
          else throw streamFailure(event);
        }
      }
      throw new ApiError("The reply ended early.", 502);
    } catch (error) {
      throw request.failed(error);
    } finally {
      request.done();
    }
  },
  /** The conversation inside a book, as the server may show it now: only turns written from
   * text that is still read. The chat panel shows this and keeps no copy of its own. */
  savedAnswers: async (book: string, ids: string[], signal: AbortSignal) => {
    const turns: BookTurn[] = [];
    for (let start = 0; start < ids.length; start += 100) {
      const response = await fetch(`/api/books/${encodeURIComponent(book)}/answer-passage`, {
        method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
        cache: "no-store", body: JSON.stringify({ ids: ids.slice(start, start + 100) }), signal,
      });
      turns.push(...(await j<{ turns: BookTurn[] }>(response)).turns);
    }
    return turns;
  },
  /** `conversation`: the book whose chat the answer is in, when the passage is in an earlier volume. */
  answerPassage: (book: string, id: string, home: boolean, signal: AbortSignal, conversation?: string) =>
    fetch(`/api/books/${encodeURIComponent(book)}/answer-passage`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      cache: "no-store", body: JSON.stringify({ id, home, conversation }), signal,
    }).then(r => j<{ scene: CharacterScene }>(r)),
  bookConversation: (id: string) =>
    fetch(`/api/books/${id}/conversation`).then((r) => j<{ read_frontier?: ReadFrontier; turns: BookTurn[] }>(r)),
  clearConversation: (id: string) =>
    fetch(`/api/books/${id}/conversation`, { method: "DELETE", headers: csrfHeaders() }).then((r) => {
      if (!r.ok) throw new ApiError("The conversation could not be cleared.", r.status);
    }),
  // No earlier conversation is sent: the server keeps its own record and reads nothing else.
  askBookStream: async (
    id: string, question: string, bookmark: number,
    readFrontier: ReadFrontier, onSentence: (text: string) => void, signal?: AbortSignal,
  ): Promise<AskAnswer | null> => {
    if (streamedReplies === false) return null;
    // Aborting stops the server too: it stores a turn only once the reply is done.
    const request = askController(signal);
    try {
      const response = await fetch(`/api/books/${id}/ask/stream`, {
        method: "POST",
        headers: { "content-type": "application/json", ...csrfHeaders() },
        body: JSON.stringify({ question, bookmark, read_frontier: readFrontier }),
        signal: request.signal,
      });
      if (response.status === 404 || response.status === 405) {
        if (response.status === 405 || /not enabled|not found/i.test(await response.clone().text())) {
          streamedReplies = false;
          return null;
        }
      }
      if (!response.ok || !response.body) return await j<AskAnswer>(response);
      streamedReplies = true;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        for (let end = buffer.indexOf("\n\n"); end >= 0; end = buffer.indexOf("\n\n")) {
          const line = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          if (!line.startsWith("data: ")) continue;
          const event = JSON.parse(line.slice(6)) as
            | { type: "sentence"; text: string }
            | { type: "done"; answer: AskAnswer }
            | StreamError;
          if (event.type === "sentence") onSentence(event.text);
          else if (event.type === "done") return event.answer;
          else throw streamFailure(event);
        }
      }
      throw new ApiError("The reply ended early.", 502);
    } catch (error) {
      throw request.failed(error);
    } finally {
      request.done();
    }
  },
  // Help with a picked passage and the chapter look-back: local mode only. Hosted mode has neither
  // route (ADR 0043), and its screens never ask (ReaderPage's ``passageHelp`` and "Tell me").
  selectionAction: (
    id: string,
    value: { action: SelectionAction; text: string; atom: number; cfi: string; question?: string; history?: ConversationMessage[] },
  ) => {
    if (Array.from(value.text).length > 2000)
      return Promise.reject(new ApiError("Select a shorter passage (up to 2,000 characters).",413,"selection_too_large"));
    return unlessMissing("selection-action", () => fetch(`/api/books/${id}/selection-action`, {
    method: "POST",
    headers: { "content-type": "application/json", ...csrfHeaders() },
    body: JSON.stringify({
      ...value,
      ...(value.action === "translate" ? { target_language: "English" } : {}),
    }),
  })).then((r) => j<SelectionAssistAnswer>(r));
  },
  chapterCloseout: (id: string, chapter: number) =>
    unlessMissing("chapter-closeout", () => fetch(`/api/books/${id}/chapter-closeout`, {
      method: "POST",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ chapter }),
    })).then((r) => j<ChapterCloseout>(r)),
  // a character's bookmark-clamped card (identity + ties); server 404s a future/unknown entity (LIT-30)
  lastScene: (id: string, entityId: EntityId, before: ReadAnchor, signal?: AbortSignal) =>
    fetch(`/api/books/${id}/character/${encodeURIComponent(String(entityId))}/last-scene`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify(before), signal,
    }).then((r) => j<{ scene: CharacterScene | null }>(r)),
  /** Every name the reader can browse as of `bookmark`, all kinds; an older server without the
   * route answers its people (`/graph`). */
  entities: async (id: string, bookmark?: number): Promise<StoryEntities> => {
    const query = bookmark != null ? `?bookmark=${bookmark}` : "";
    const response = await unlessMissing("entities", () => fetch(`/api/books/${id}/entities${query}`));
    if (response.status === 404 || response.status === 405) return entitiesFromGraph(await api.graph(id, bookmark));
    return j<StoryEntities>(response);
  },
  atlas: async (id: string, anchor: ReadAnchor, signal: AbortSignal, bookmark?: number, edit?: PencilMark) => {
    const owner = activeOfflineOwner();
    const result = await fetch(`/api/books/${id}/atlas${edit ? "/personal" : ""}`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ anchor, bookmark, ...edit }), signal, cache: "no-store",
    }).then((r) => j<Atlas>(r));
    if (owner !== activeOfflineOwner()) throw new ApiError("Your reading session changed.", 409);
    return result;
  },
  /** Where a name (and, with `together`, a second person too) comes up on the read pages before
   * `anchor`; `before` continues below that chapter. */
  encounters: (id: string, entityId: EntityId,
    body: { anchor: ReadAnchor; atlas?: boolean; bookmark?: number; together?: EntityId | null; before?: number | null }, signal?: AbortSignal) =>
    fetch(`/api/books/${id}/character/${encodeURIComponent(String(entityId))}/encounters`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ anchor: body.anchor, atlas: body.atlas, bookmark: body.bookmark, together: body.together ?? null, before: body.before ?? null }), signal,
    }).then((r) => j<Encounters>(r)),
  mentions: (id: string, body: { anchor: ReadAnchor; query: string; before?: number | null }, signal?: AbortSignal) =>
    fetch(`/api/books/${id}/mentions`, {
      method: "POST", headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ anchor: body.anchor, query: body.query, before: body.before ?? null }), signal,
    }).then((r) => j<Mentions>(r)),
  character: (id: string, entityId: EntityId, bookmark?: number) =>
    unlessMissing("character", () => fetch(
      `/api/books/${id}/character/${encodeURIComponent(entityId)}${bookmark != null ? `?bookmark=${bookmark}` : ""}`,
    )).then((r) => j<Character>(r)),
  ingest: (id: string) => unlessMissing("ingest", () => fetch(`/api/books/${id}/ingest`)).then((r) => j<IngestStatus>(r)),
  memoryStatus: (id: string, signal: AbortSignal) => fetch(`/api/books/${id}/ingest?details=true`, { signal, cache: "no-store" })
    .then((r) => j<IngestStatus & { message?: string }>(r)),
  retryIngest: (id: string, gap?: number) => fetch(
    `/api/books/${id}/ingest/retry${gap === undefined ? "" : `?gap_atom=${gap}`}`, { method: "POST", headers: csrfHeaders() })
    .then((r) => j<{status: string}>(r)),
  /** Whether the reader's free taste can be had in this book (ADR 0066), and, `start`ing it,
   * their word that this is the one. It is fixed only when the answer is `open`. */
  taste: (id: string, start = false) =>
    fetch(`/api/books/${id}/taste`, start ? { method: "POST", headers: csrfHeaders() } : { cache: "no-store" })
      .then((r) => j<FreeTaste>(r)),
  // the character graph as of `bookmark` (the scrubber's point); server clamps to the high-water
  graph: (id: string, bookmark?: number) =>
    unlessMissing("graph", () => fetch(`/api/books/${id}/graph${bookmark != null ? `?bookmark=${bookmark}` : ""}`)).then(
      (r) => j<Graph>(r),
    ),
  visiblePeople: (id: string, point: ReadFrontier) => unlessMissing("people", () => fetch(`/api/books/${id}/people`,{
    method:"POST",headers:{"content-type":"application/json",...csrfHeaders()},body:JSON.stringify(point),
  })).then((r)=>j<{read_frontier:ReadFrontier;names:string[]}>(r)),
  // the chapter-by-chapter breakdown (summary + highlights) + visible cast, clamped to `bookmark` (LIT-31)
  notes: (id: string, bookmark?: number) =>
    unlessMissing("notes", () => fetch(`/api/books/${id}/notes${bookmark != null ? `?bookmark=${bookmark}` : ""}`)).then(
      (r) => j<Notes>(r),
    ),
  logout: async () => {
    try {
      await fetch("/api/auth/logout", { method: "POST", headers: csrfHeaders() }).then(
        (r) => j<void>(r),
      );
    } finally {
      await purgeOfflineTenant();
    }
  },
  /** Hosted: ask for the account to be erased after 30 days. Signs out on every device at once;
   * the books saved on this one for offline reading go too. Answers the moment of erasure. */
  deleteAccount: async () => {
    const value = await fetch("/api/account/delete", { method: "POST", headers: csrfHeaders() }).then(
      (r) => j<{ erase_after: string }>(r),
    );
    await purgeOfflineTenant();
    return value;
  },
  /** Hosted: undo a pending deletion; an ordinary account again, everything as it was. */
  keepAccount: () =>
    fetch("/api/account/keep", { method: "POST", headers: csrfHeaders() }).then((r) => j<void>(r)),
  /** Hosted: the reader's plan (ADR 0045). */
  plan: () => fetch("/api/billing/plan", { cache: "no-store" }).then((r) => j<Plan>(r)),
  /** Hosted: the reader's answer about AI companies, the version asked about now, and who would
   * receive their reading (ADR 0047). */
  aiConsent: () => fetch("/api/consent/ai", { cache: "no-store" }).then((r) => j<AiConsent>(r)),
  /** Hosted: the reader's answer to the question of `version`; answers as `aiConsent`. */
  answerAiConsent: (version: number, decision: "granted" | "declined" | "withdrawn") =>
    fetch("/api/consent/ai", {
      method: "PUT",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ version, decision }),
    }).then((r) => j<AiConsent>(r)),
  startCheckout: (plan: "monthly" | "yearly") =>
    fetch("/api/billing/checkout", {
      method: "POST",
      headers: { "content-type": "application/json", ...csrfHeaders() },
      body: JSON.stringify({ plan }),
    }).then((r) => j<{ url: string }>(r)),
  cancelPlan: () =>
    fetch("/api/billing/cancel", { method: "POST", headers: csrfHeaders() }).then((r) => j<Plan>(r)),
  /** Hosted: undo a scheduled cancel; answers the plan. */
  keepPlan: () =>
    fetch("/api/billing/keep", { method: "POST", headers: csrfHeaders() }).then((r) => j<Plan>(r)),
  /** Hosted, open to a reader waiting to be erased too: whether their plan won't renew, and the
   * day it is paid for until (ADR 0045 step 7). 404 where this server manages no plans. */
  planEnding: () =>
    fetch("/api/billing/ending", { cache: "no-store" }).then((r) => j<PlanEnding>(r)),
  /** Hosted: a one-time link to Polar's customer portal. Never kept. */
  planPortal: () =>
    fetch("/api/billing/portal", { method: "POST", headers: csrfHeaders() }).then((r) => j<{ url: string }>(r)),
  /** Ends every session the way signed in, this one too when it did (then signed out). */
  removeWay: (id: string) =>
    fetch(`/api/auth/identities/${encodeURIComponent(id)}`, { method: "DELETE", headers: csrfHeaders() })
      .then((r) => j<{ status: "removed"; this_session_ended: boolean }>(r)),
  signedInPlaces: () =>
    fetch("/api/auth/sessions", { cache: "no-store" }).then((r) => j<SignedInPlace[]>(r)),
  endSignedInPlace: (id: string) =>
    fetch(`/api/auth/sessions/${encodeURIComponent(id)}`, { method: "DELETE", headers: csrfHeaders() })
      .then((r) => j<void>(r)),
  /** Every session of the account ends, this one too; the books saved here for offline go. */
  signOutEverywhere: async () => {
    try {
      return await fetch("/api/auth/sessions/revoke-all", { method: "POST", headers: csrfHeaders() })
        .then((r) => j<{ ended: number }>(r));
    } finally {
      await purgeOfflineTenant();
    }
  },
  /** ADR 0052: "Yes, this was me", from a device the reader already uses. */
  confirmNewWay: (id: string) =>
    fetch(`/api/auth/identities/${encodeURIComponent(id)}/confirm`, { method: "POST", headers: csrfHeaders() })
      .then((r) => j<{ status: "confirmed" }>(r)),
  /** ADR 0052: "This isn't my account", from the new way's own session; signs it out. */
  notMine: (id: string) =>
    fetch(`/api/auth/identities/${encodeURIComponent(id)}/not-mine`, { method: "POST", headers: csrfHeaders() })
      .then((r) => j<{ status: "removed" }>(r)),
  /** ADR 0054: "Yes, that's mine", from a session waiting for "Welcome back". */
  acceptEntry: () =>
    fetch("/api/auth/entry/accept", { method: "POST", headers: csrfHeaders() }).then((r) => j<void>(r)),
  /** ADR 0054: what this browser's held sign-in is (the create page or confirming by code). */
  pendingSignIn: () =>
    fetch("/api/auth/pending-sign-in", { cache: "no-store" })
      .then((r) => j<{ kind: "new" | "confirm"; method: string | null; email_hint: string | null }>(r)),
  cancelPendingSignIn: () =>
    fetch("/api/auth/pending-sign-in/cancel", { method: "POST" }).then((r) => j<void>(r)),
  /** ADR 0054: "Create a new account" for the identity that just signed in here. */
  createAccount: () =>
    fetch("/api/auth/create", { method: "POST" }).then((r) => j<{ status: "created" }>(r)),
  acknowledgeNotice: (id: string) =>
    fetch(`/api/auth/notices/${encodeURIComponent(id)}/ack`, { method: "POST", headers: csrfHeaders() })
      .then((r) => j<void>(r)),
  /** Hosted: the reader's copy of their data, one zip, with the name the server gives it. Open
   * to a reader waiting to be erased too. */
  exportAccount: () => downloaded("/api/account/export", "mothli-my-data.zip"),
  /** The reader's history and shelf as one CSV in Goodreads' columns (ADR 0068). */
  exportLibrary: () => downloaded("/api/history/export", "mothli-library.csv"),
};
/** A file the server makes for the reader, with the name it gives it. */
async function downloaded(url: string, fallback: string): Promise<{ blob: Blob; name: string }> {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) await j<never>(response);
  const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1];
  return { blob: await response.blob(), name: name ?? fallback };
}
