/** Everything the companion core needs from where it runs. The core never touches React, the DOM,
 * `window`, `localStorage`, `fetch`, `crypto` or the clock itself: the web passes its own
 * (`companion/web.ts`), and a mobile app passes its own. See README.md. Every port here is
 * synchronous except the API calls and `PrepareReadContext`, which return promises. */
import type {
  AskAnswer,
  BookTurn,
  ConversationMessage,
  ReadFrontier,
  SelectionAction,
  SelectionAssistAnswer,
} from "./wire";

/** Small string storage (the web: `localStorage`). Synchronous: a write is seen by the next read.
 * Any method may throw, as `localStorage` can; the core catches exactly where the web always did. */
export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

/** What the core needs of an abort signal: the host's own (browsers, Node and React Native all
 * have `AbortController`), described here so the core needs no browser types. */
export interface AbortSignalLike {
  readonly aborted: boolean;
  addEventListener(type: "abort", listener: () => void, options?: { once?: boolean }): void;
}
export interface AbortControllerLike {
  readonly signal: AbortSignalLike;
  abort(): void;
}
/** A new controller from the host's global `AbortController`, looked up when called (exactly what
 * `new AbortController()` does). */
export function newAbortController(): AbortControllerLike {
  return new (globalThis as unknown as { AbortController: new () => AbortControllerLike }).AbortController();
}

/** Milliseconds since the epoch (the web: `Date.now()`). */
export interface Clock {
  now(): number;
}

/** A fresh unique id for an exchange on screen (the web: `randomUuid()` in `reader/uuid.ts`). */
export interface Ids {
  uuid(): string;
}

/** Who is signed in on this device, as the offline store names them (the web:
 * `activeOfflineOwner()`, "local" when nobody is). Asked each time, since it can change. */
export type Owner = () => string;

/** The reader's barrier before a question (and the book-end note): delivers every pending
 * position, page anchor and page read, then returns the server's read frontier, `null` when the
 * read map is off, or throws. The web: `ReaderPage`'s `prepareReadContext`; mobile:
 * `readerSession.prepareReadContext` (reader-webview.md 3.5). */
export type PrepareReadContext = () => Promise<ReadFrontier | null>;

/** What the server answered with when a call failed: the web's `ApiError` (`status`, `code`,
 * `message`). */
export type ApiFailure = Error & { status: number; code?: string | null };
/** Tells a server failure from any other error (the web: `reason instanceof ApiError`). */
export type IsApiFailure = (reason: unknown) => reason is ApiFailure;

/** The routes the in-book conversation calls (the web: `api`). Optional ones may be absent. */
export interface BookChatApi {
  /** `POST /api/books/{id}/ask/stream`; `null` where the server offers no streamed replies. */
  askBookStream?(
    id: string, question: string, bookmark: number,
    readFrontier: ReadFrontier, onSentence: (text: string) => void, signal?: AbortSignalLike,
  ): Promise<AskAnswer | null>;
  /** `POST /api/books/{id}/ask` (local mode only). */
  askBook(
    id: string, question: string, bookmark?: number, history?: ConversationMessage[],
    readFrontier?: ReadFrontier, signal?: AbortSignalLike,
  ): Promise<AskAnswer>;
  /** `POST /api/books/{id}/selection-action` (local mode only). */
  selectionAction: (
    id: string,
    value: { action: SelectionAction; text: string; atom: number; cfi: string; question?: string; history?: ConversationMessage[] },
  ) => Promise<SelectionAssistAnswer>;
  /** `GET /api/books/{id}/conversation`. */
  bookConversation?: (id: string) => Promise<{ read_frontier?: ReadFrontier; turns: BookTurn[] }>;
  /** `DELETE /api/books/{id}/conversation`. */
  clearConversation?: (id: string) => Promise<void>;
}

/** The route the home conversation's send calls (`POST /api/reader/ask/stream`). */
export interface HomeChatApi {
  askHome(question: string, onSentence: (text: string) => void, signal?: AbortSignalLike): Promise<AskAnswer>;
}

/** The routes the book-end note calls. */
export type BookEndNoteApi = Pick<BookChatApi, "askBookStream" | "bookConversation">;
