/** The conversation inside a book: the session that holds it, when a new one starts, how the
 * server's copy is merged with what is on screen, and sending a question (the pre-question
 * sequence, the request, the checks and what a failure shows). Moved unchanged from
 * `reader/AskTheBook.tsx`, which now draws it.
 *
 * The conversation is the server's: it hides a turn once the text it was written from is no
 * longer read, so nothing kept here stands in for it. The only thing kept on the device is the
 * reader's unsent draft. */
import { passageReplyOutOfBounds, ReplyRejected, replyOutOfBounds, requestBookmarkOf } from "./checks";
import type { CompanionErrors } from "./errors";
import type { KeptQuestions } from "./keptQuestion";
import { CLEAR_FAILED, NO_REPLY_KEPT, readableAnswer, UNCHECKED_PASSAGE, UNCHECKED_REPLY } from "./lines";
import { type AbortControllerLike, type BookChatApi, type Clock, type Ids, type KeyValueStore, newAbortController, type Owner, type PrepareReadContext } from "./ports";
import type { AskAnswer, BookTurn, ReadFrontier, ReadSkipped } from "./wire";

export type AskExchange = {
  id: string;
  question: string;
  answer: AskAnswer;
  passage?: boolean;
  selectionKey?: string;
  /** Mothli spoke first (a welcome-back recap or a chapter closeout): no reader bubble. */
  fromMothli?: boolean;
  /** The server keeps this exchange. It is on screen only while the server still returns it.
   * The others (a reply about a selected passage, a recap or closeout Mothli opened with, a
   * reply from the older non-streamed path) are kept nowhere and last for this sitting. */
  stored?: boolean;
  /** For a reply that arrived here and that no load has yet found on the server: when it
   * arrived, in ms. The server stores a turn just after sending its last sentence. */
  arrived?: number;
  /** Where it sits in the conversation, in ms since the epoch. */
  at: number;
};
export type AskSnapshot = {
  question: string;
  exchanges: AskExchange[];
  pendingQuestion: string | null;
  /** Sentences of the reply in progress that the server has already checked. */
  streaming: string;
  busy: boolean;
  error: string;
  requestToken: number;
  /** The server's copy of the conversation: not known yet, on screen, or could not be loaded.
   * Until it is known nothing the server keeps is shown. */
  history: "unknown" | "ready" | "failed";
};
export type AskSession = {
  readonly bookId: string;
  bookmark: number;
  readonly owner: string;
  readonly readingPass: string;
  scrollTop: number | null;
  /** Counts loads of the server's conversation, so a late answer to an earlier one is ignored. */
  loadToken: number;
  getSnapshot: () => AskSnapshot;
  subscribe: (listener: () => void) => () => void;
  update: (changes: Partial<AskSnapshot>) => void;
  /** Something the reader had read no longer counts as read ("I haven't read this"): take the
   * whole conversation off the screen now, and drop a reply still on its way. What may be shown
   * comes back from the server at the next load. */
  hide: () => void;
  /** Stops the request for the reply in flight, if any. Called whenever that reply is dropped
   * (a new `requestToken`), and when the session itself is let go (a new reading pass, a rewind,
   * the book closed). A streamed reply the server finishes is stored and would come back at the
   * next load; one stopped before it is done is not stored. */
  abandon: () => void;
  /** The request for the reply in flight. */
  request: AbortControllerLike | null;
  /** What the reader typed for the reply in flight, put back in the box if it never comes. */
  typed: string | null;
  /** The shortcut last sent ("Catch me up"), which Retry sends again; null when the last
   * message was typed, since its words are back in the box, edits and all. */
  lastSent: string | null;
};

/** Everything the book's conversation needs from where it runs. */
export type BookChatPorts = {
  api: BookChatApi;
  store: KeyValueStore;
  clock: Clock;
  ids: Ids;
  owner: Owner;
  /** Whether Mothli is closed to the reader now (`StandingStore.closed`). */
  closed: () => boolean;
  kept: Pick<KeptQuestions, "keep" | "take">;
  errors: CompanionErrors;
  /** Optional, web only: run as each new session is created, before its draft is read. The web
   * drops the whole conversations its earlier versions kept in the browser
   * (`dropStoredConversations`); a host that never stored them leaves this out. */
  dropLegacyConversations?: () => void;
};

/** How many exchanges the conversation holds at most. */
export const EXCHANGE_CAP = 40;
/** How long a reply that has just arrived is trusted before the server's copy must contain it. */
export const STORE_GRACE_MS = 5000;
// The reader's unsent draft is the only thing kept on the device, under the name that used to
// hold the whole conversation. The conversation itself is the server's: see `loadHistory`.
const STORAGE_PREFIX = "litlet.pip.conversation:";
/** Storage key of the reader's unsent draft for a book and reading pass. */
export function draftKey(bookId: string, owner: string, pass: string) {
  return `${STORAGE_PREFIX}${encodeURIComponent(owner)}:${encodeURIComponent(bookId)}:${encodeURIComponent(pass)}`;
}
function storedDraft(store: KeyValueStore, key: string): string {
  try {
    const stored = JSON.parse(store.getItem(key) ?? "null");
    return stored && typeof stored.question === "string" ? stored.question.slice(0, 500) : "";
  } catch {
    return "";
  }
}
function storeDraft(store: KeyValueStore, key: string, question: string) {
  try {
    if (question) store.setItem(key, JSON.stringify({ question }));
    else store.removeItem(key);
  } catch {
    /* Keep reading when storage is unavailable. */
  }
}
/** Earlier web versions kept every book's conversation in the browser, where the server could not
 * hide a turn. Delete those copies, for every book and reading pass, keeping any draft. `keys`
 * lists every key the store holds (the web: `localStorage.key(0)` to `key(length - 1)`). Web
 * only: it is the web's `dropLegacyConversations` port (`companion/web.ts`). */
export function dropStoredConversations(store: KeyValueStore, keys: () => (string | null)[]) {
  try {
    const all = keys();
    for (const key of all) if (key?.startsWith(STORAGE_PREFIX)) storeDraft(store, key, storedDraft(store, key));
  } catch {
    /* Storage is optional. */
  }
}
/** The reply the server keeps for an exchange, as one line; empty when it kept none. */
function keptReply(answer: AskAnswer): string {
  return answer.insufficient_evidence ? "" : answer.claims.map((claim) => claim.text).join(" ");
}
const sameWords = (left: string, right: string) =>
  left.replace(/\s+/g, " ").trim() === right.replace(/\s+/g, " ").trim();
/** The server's turns as exchanges: a question with the reply that follows it. */
export function storedExchanges(turns: BookTurn[], availableChapter: number | undefined, ids: Ids): AskExchange[] {
  const pairs: { question: string | null; reply: string | null; first: BookTurn; passages?: BookTurn["passages"] }[] = [];
  for (const turn of turns) {
    const last = pairs[pairs.length - 1];
    if (turn.role === "user") pairs.push({ question: turn.content, reply: null, first: turn });
    else if (last && last.question !== null && last.reply === null) {
      last.reply = turn.content;
      last.passages = turn.passages;
    }
    else pairs.push({ question: null, reply: turn.content, first: turn, passages: turn.passages }); // its question fell outside what was sent
  }
  return pairs.map(({ question, reply, first, passages }) => {
    const whole = Number.isInteger(first.atom) ? first.atom : 0;
    const asOf = Math.max(0, Math.min(whole, availableChapter ?? whole));
    return {
      id: ids.uuid(),
      question: question ?? "",
      stored: true,
      at: Date.parse(first.created_at ?? "") || 0,
      answer: reply === null
        ? { as_of_chapter: asOf, insufficient_evidence: true, answer_type: "conversation" as const,
            message: NO_REPLY_KEPT, claims: [], citations: [], cost: null }
        : { as_of_chapter: asOf, insufficient_evidence: false, style: "prose" as const,
            ...(passages?.length ? { passages } : {}), claims: [{ text: reply, citation_ids: [] }], citations: [], cost: null },
    };
  });
}
/** What the panel shows once the server has answered: the server's exchanges, and nothing else
 * that the server keeps. An exchange already on screen keeps its place and identity, so a reply
 * that streamed in here is neither drawn twice nor drawn again. */
export function mergeWithServer(server: AskExchange[], shown: AskExchange[], loadStarted: number): AskExchange[] {
  const mine = shown.filter((exchange) => exchange.stored);
  const used = new Set<AskExchange>();
  const kept = server.map((incoming) => {
    const match = mine.find((exchange) =>
      !used.has(exchange) &&
      sameWords(exchange.question, incoming.question) &&
      sameWords(keptReply(exchange.answer), keptReply(incoming.answer)));
    if (!match) return incoming;
    used.add(match);
    // Even identical prose can come back with revoked or replaced source ids.
    if (match.answer.passages || incoming.answer.passages) return { ...incoming, id: match.id };
    return match.arrived === undefined ? match : { ...match, arrived: undefined };
  });
  // The one exception: a reply that arrived here moments ago, which the server may not have
  // stored when it answered this load. After that the server's word stands.
  const justArrived = mine.filter((exchange) =>
    !used.has(exchange) && !exchange.answer.passages?.length && exchange.arrived !== undefined && exchange.arrived >= loadStarted - STORE_GRACE_MS);
  const sitting = shown.filter((exchange) => !exchange.stored);
  return [...kept, ...justArrived, ...sitting].sort((left, right) => left.at - right.at).slice(-EXCHANGE_CAP);
}

export function createAskSession(
  { store, owner: activeOwner, dropLegacyConversations }: Pick<BookChatPorts, "store" | "owner" | "dropLegacyConversations">,
  bookId: string,
  bookmark: number,
  owner: string,
  readingPass: string,
): AskSession {
  dropLegacyConversations?.();
  const key = draftKey(bookId, owner, readingPass);
  let snapshot: AskSnapshot = {
    question: storedDraft(store, key),
    exchanges: [],
    pendingQuestion: null,
    streaming: "",
    busy: false,
    error: "",
    requestToken: 0,
    history: "unknown",
  };
  const listeners = new Set<() => void>();
  const session: AskSession = {
    bookId,
    bookmark,
    owner,
    readingPass,
    scrollTop: null,
    loadToken: 0,
    typed: null,
    lastSent: null,
    getSnapshot: () => snapshot,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    request: null,
    abandon: () => {
      session.request?.abort();
      session.request = null;
    },
    update: (changes) => {
      // A new request token means the reply in flight is no longer wanted (Cancel, hide, or a
      // new question): stop its request. A reply that had already finished was stored by the
      // server and stays stored; it is the reader's, and comes back at the next load.
      if (changes.requestToken !== undefined && changes.requestToken !== snapshot.requestToken) {
        session.abandon();
        // What the reader typed for it goes back in the box, unless they have typed another.
        if (session.typed && !("question" in changes) && !snapshot.question)
          changes = { ...changes, question: session.typed };
        session.typed = null;
      }
      snapshot = { ...snapshot, ...changes };
      if ("question" in changes && owner === activeOwner()) storeDraft(store, key, snapshot.question);
      listeners.forEach((listener) => listener());
    },
    hide: () => {
      session.loadToken += 1;
      session.scrollTop = null;
      session.update({
        exchanges: [],
        pendingQuestion: null,
        streaming: "",
        busy: false,
        error: "",
        requestToken: snapshot.requestToken + 1,
        history: "unknown",
      });
    },
  };
  return session;
}

/** The session for this book, reader, reading pass and chapter counter. Advancing the read
 * boundary never discards the discussion. Rewinding or resetting creates a new in-memory session
 * so late results cannot reveal a later boundary; the new session shows nothing until the
 * server's conversation has been loaded for it. */
export function retainSession(
  retained: { current: AskSession | null },
  place: { bookId: string; bookmark: number; owner: string; readingPass: string },
  ports: Pick<BookChatPorts, "store" | "owner" | "dropLegacyConversations">,
): AskSession {
  const { bookId, bookmark, owner, readingPass: pass } = place;
  if (
    !retained.current ||
    retained.current.bookId !== bookId ||
    retained.current.owner !== owner ||
    retained.current.readingPass !== pass ||
    retained.current.bookmark > bookmark
  ) {
    // The old session's reply in flight will never be shown: stop it, so it is not stored.
    retained.current?.abandon();
    retained.current = createAskSession(ports, bookId, bookmark, owner, pass);
  }
  const session = retained.current;
  session.bookmark = bookmark;
  return session;
}

/** Which session a call works on, and whether it is still the one on screen. */
export type BookChatContext = {
  session: AskSession;
  /** The session is still the panel's and the reader is still the one signed in. */
  isCurrent: () => boolean;
  bookId: string;
};

/** Load the server's copy of the conversation and show it (on open, for a new reading pass,
 * whenever what counts as read was changed by hand, and when the reader joins the plan).
 * Returns whether it loaded. */
export async function loadHistory(ports: BookChatPorts, { session, isCurrent, bookId }: BookChatContext): Promise<boolean> {
  const { api, errors } = ports;
  if (!isCurrent() || ports.closed()) return false;
  const token = ++session.loadToken;
  const current = () => isCurrent() && session.loadToken === token;
  const started = ports.clock.now();
  let answer: { read_frontier?: ReadFrontier; turns: BookTurn[] } = { turns: [] };
  try {
    if (api.bookConversation) answer = await api.bookConversation(bookId);
  } catch (reason) {
    // Mothli needs the plan: the invitation stands in the conversation's place.
    if (!current() || errors.needsPlan(reason)) return false;
    // 404: this server keeps no conversation for a book (hosted mode), so there is none to show.
    if (!(errors.isApiFailure(reason) && reason.status === 404)) {
      // Not reachable: show none of it, even what was on screen a moment ago.
      session.update({
        history: "failed",
        exchanges: session.getSnapshot().exchanges.filter((exchange) => !exchange.stored),
      });
      return false;
    }
  }
  if (!current()) return false;
  session.update({
    history: "ready",
    exchanges: mergeWithServer(
      storedExchanges(answer.turns ?? [], answer.read_frontier?.available_chapter, ports.ids),
      session.getSnapshot().exchanges,
      started,
    ),
  });
  return true;
}

/** "Start a fresh chat": empty the panel now, clear the server's record, then show what the
 * server has (the turns again if the clear did not get through, with a line saying so). */
export function clearConversation(ports: BookChatPorts, context: BookChatContext): Promise<void> {
  const { session, isCurrent, bookId } = context;
  session.loadToken += 1; // a load already on its way must not bring it back
  session.update({
    question: "",
    exchanges: [],
    pendingQuestion: null,
    streaming: "",
    busy: false,
    error: "",
    requestToken: session.getSnapshot().requestToken + 1,
    history: "ready",
  });
  session.scrollTop = null;
  // The conversation is the server's record: clear it there, then show what
  // the server has. If the clear did not get through, that is the turns again.
  return (async () => {
    let cleared = true;
    try {
      await ports.api.clearConversation?.(bookId);
    } catch {
      cleared = false;
    }
    if (!isCurrent()) return;
    const loaded = await loadHistory(ports, context);
    if (!cleared && loaded && isCurrent()) session.update({ error: CLEAR_FAILED });
  })();
}

/** Cancel: the reply in flight is dropped and its request stopped; the words go back in the box. */
export function cancelReply(session: AskSession): void {
  session.update({
    busy: false,
    pendingQuestion: null,
    streaming: "",
    requestToken: session.getSnapshot().requestToken + 1,
  });
}

/** A picked passage to talk about (local mode). */
export type PassageScope = { text: string; anchor: { atom: number; cfi: string } };

/** One question, as the panel asks it at the moment it is sent. */
export type BookAsk = BookChatContext & {
  bookmark: number;
  /** Hosted mode: replies come only as a stream; a reply that cannot stream is a failed reply. */
  hosted: boolean;
  selection?: PassageScope | null;
  prepareReadContext?: PrepareReadContext;
  /** Just before a reply is shown: its id, and any offer to count skipped chapters (which belongs
   * to this sitting, not to the saved conversation). */
  onOffers?: (exchangeId: string, offers: ReadSkipped[] | undefined) => void;
  /** Just after a reply is shown. */
  onShown?: () => void;
};

/** A message that got no reply goes back in the box, unless the reader has typed another. */
function giveBackTyped(session: AskSession) {
  const typed = session.typed;
  session.typed = null;
  if (typed && !session.getSnapshot().question) session.update({ question: typed });
}

/** Send a question: what was typed (the default), or a shortcut. `bookScope`: about the book even
 * while a passage is picked. */
export async function sendQuestion(
  ports: BookChatPorts,
  ask: BookAsk,
  value = ask.session.getSnapshot().question.trim(),
  bookScope = false,
): Promise<void> {
  const { api, errors } = ports;
  const { session, isCurrent, bookId, bookmark, hosted, selection, prepareReadContext } = ask;
  if (!isCurrent() || value.length < 2 || session.getSnapshot().busy) return;
  // Like any messaging app, what was typed leaves the box the moment it's sent; a shortcut
  // ("Catch me up") leaves whatever the reader had typed alone.
  const fromBox = value === session.getSnapshot().question.trim();
  // Mothli needs the plan: nothing is asked. The question is kept on screen as theirs, with the
  // invitation under it, and sent once they join.
  if (ports.closed()) {
    ports.kept.keep({ book: bookId }, value);
    if (fromBox) session.update({ question: "" });
    return;
  }
  const requestToken = session.getSnapshot().requestToken + 1;
  session.update({
    ...(fromBox ? { question: "" } : {}),
    busy: true,
    error: "",
    pendingQuestion: value,
    streaming: "",
    requestToken,
  });
  session.typed = fromBox ? value : null;
  session.lastSent = fromBox ? null : value;
  const request = newAbortController();
  session.request = request;
  const isCurrentRequest = () =>
    isCurrent() && session.getSnapshot().requestToken === requestToken;
  const scopeSelection = bookScope ? null : selection;
  const selectionKey = scopeSelection
    ? `${scopeSelection.anchor.cfi}:${scopeSelection.text}`
    : undefined;
  try {
    let result: AskAnswer;
    let kept = false; // whether the server stores this exchange: only a streamed reply is
    if (scopeSelection) {
      const selected = await api.selectionAction(bookId, {
        action: "explain",
        text: scopeSelection.text,
        atom: scopeSelection.anchor.atom,
        cfi: scopeSelection.anchor.cfi,
        question: value,
        history: session
          .getSnapshot()
          .exchanges.filter(
            (exchange) =>
              exchange.selectionKey === selectionKey &&
              !exchange.answer.insufficient_evidence,
          )
          .flatMap((exchange) => [
            {
              role: "user" as const,
              content: exchange.question.slice(0, 2000),
              as_of_chapter: exchange.answer.as_of_chapter,
            },
            {
              role: "assistant" as const,
              content: readableAnswer(exchange.answer).slice(0, 2000),
              as_of_chapter: exchange.answer.as_of_chapter,
            },
          ])
          .slice(-8),
      });
      result = {
        as_of_chapter: selected.as_of_chapter,
        acknowledgment: selected.acknowledgment,
        insufficient_evidence: selected.insufficient_evidence,
        ...(selected.message ? {answer_type: "conversation" as const, message: selected.message} : {}),
        claims: selected.text
          ? [{ text: selected.text, citation_ids: [1] }]
          : [],
        citations: selected.citation ? [selected.citation] : [],
        cost: selected.cost,
      };
      if (passageReplyOutOfBounds(selected.citation, scopeSelection.anchor))
        throw new ReplyRejected(UNCHECKED_PASSAGE);
    } else {
      const readPoint = prepareReadContext ? await prepareReadContext() : null;
      if (!isCurrentRequest()) return;
      const requestBookmark = requestBookmarkOf(bookmark, readPoint);
      // Sentence by sentence when the server offers it; each one arrives already checked.
      // The server writes from its own record of the conversation, so none is sent.
      const streamed = readPoint && api.askBookStream
        ? await api.askBookStream(bookId, value, requestBookmark, readPoint, (sentence) => {
            if (isCurrentRequest())
              session.update({ streaming: [session.getSnapshot().streaming, sentence].filter(Boolean).join(" ") });
          }, request.signal)
        : null;
      if (!isCurrentRequest()) return;
      // Hosted mode has nothing else to ask: shown as any reply that could not be had.
      if (hosted && streamed === null) throw new Error("no streamed reply");
      kept = streamed !== null;
      // The older, non-streamed path keeps nothing on the server and still reads the earlier
      // conversation from the request: it is sent what is on this panel now.
      const earlier = () => session
        .getSnapshot()
        .exchanges.filter(
          (exchange) =>
            !exchange.passage &&
            !!exchange.question &&
            exchange.answer.as_of_chapter <= requestBookmark &&
            !exchange.answer.insufficient_evidence,
        )
        .flatMap((exchange) => [
          {
            role: "user" as const,
            content: exchange.question.slice(0, 2000),
            as_of_chapter: exchange.answer.as_of_chapter,
          },
          {
            role: "assistant" as const,
            content: readableAnswer(exchange.answer).slice(0, 2000),
            as_of_chapter: exchange.answer.as_of_chapter,
          },
        ])
        .slice(-8);
      result = streamed ?? (readPoint
        ? await api.askBook(bookId, value, requestBookmark, earlier(), readPoint, request.signal)
        : await api.askBook(bookId, value, requestBookmark, earlier(), undefined, request.signal));
      if (replyOutOfBounds(result, requestBookmark, readPoint, bookId))
        throw new ReplyRejected(UNCHECKED_REPLY);
    }
    if (!isCurrentRequest()) return;
    // An offer to count skipped chapters belongs to this sitting, not to the saved conversation.
    const { offers, earlier_passages: earlier, ...shown } = result;
    if (earlier?.length) shown.passages = [...(shown.passages ?? []), ...earlier];
    const exchangeId = ports.ids.uuid();
    const now = ports.clock.now();
    ask.onOffers?.(exchangeId, offers);
    session.update({
      exchanges: [
        ...session.getSnapshot().exchanges,
        {
          id: exchangeId,
          question: value,
          answer: shown,
          passage: !!scopeSelection,
          selectionKey,
          at: now,
          ...(kept ? { stored: true, arrived: now } : {}),
        },
      ].slice(-EXCHANGE_CAP),
      pendingQuestion: null,
    });
    session.typed = null;
    ask.onShown?.();
  } catch (reason) {
    // Mothli needs the plan: the question is kept on screen, with the invitation where the
    // reply would be, never an error line; it is sent once the reader joins.
    if (isCurrentRequest() && errors.needsPlan(reason)) {
      session.typed = null;
      ports.kept.keep({ book: bookId }, value);
    } else if (isCurrentRequest()) giveBackTyped(session);
    if (isCurrentRequest() && !errors.needsPlan(reason)) {
      const message = errors.askErrorLine(reason, !!scopeSelection);
      session.update({ error: message });
    }
  } finally {
    if (session.request === request) session.request = null;
    if (isCurrentRequest())
      session.update({ busy: false, pendingQuestion: null, streaming: "" });
  }
}

/** The reader is on the plan: the question kept for them is sent, once, exactly as if they had
 * just asked it. It is taken out of keeping in the same step, so nothing sends it again; removed,
 * there is nothing to take. Where the server told nothing (`paying` false), it waits. */
export function sendKeptQuestion(ports: BookChatPorts, ask: BookAsk, paying: boolean): void {
  if (!paying || !ask.isCurrent() || ask.session.getSnapshot().busy) return;
  const waiting = ports.kept.take({ book: ask.bookId });
  if (waiting) void sendQuestion(ports, ask, waiting, true);
}
