/** The browser's side of the reader core's ports (`ports.ts`): the app's `api` client,
 * `localStorage`, the offline outbox, `window`'s timers and events, and the EPUB download. Each
 * browser object is looked up when used, never captured, so a test that replaces one (fake timers,
 * a stubbed `fetch`, a mocked `api`) still reaches it. This file is web-only; the rest of the core
 * never imports it. `ReaderPage.tsx` passes it. */
import { api, ApiError } from "../../api";
import { activeOfflineOwner, flushOfflineMutations, queuePosition } from "../../pwa/offline";
import { browserStore } from "../browserStore";
import type { ApiFailure, ReaderUi } from "./ports";
import type { SessionPorts } from "./session";

export function webReaderPorts(ui: ReaderUi): SessionPorts {
  return {
    // The object itself, so a route a test adds or removes later is seen, as before.
    api,
    isApiFailure: (reason): reason is ApiFailure => reason instanceof ApiError,
    store: browserStore,
    outbox: {
      owner: () => activeOfflineOwner(),
      queuePosition: (bookId, url, body) => queuePosition(bookId, url, body),
      flush: () => flushOfflineMutations(),
    },
    lifecycle: {
      onPageHide(listener) {
        window.addEventListener("pagehide", listener);
        return () => window.removeEventListener("pagehide", listener);
      },
      onOnline(listener) {
        window.addEventListener("online", listener);
        return () => window.removeEventListener("online", listener);
      },
      onOfflineSync(listener) {
        const onSync = (event: Event) => listener(
          (event as CustomEvent<{ bookId?: string; failed?: boolean }>).detail,
        );
        window.addEventListener("litlet:offline-sync", onSync);
        return () => window.removeEventListener("litlet:offline-sync", onSync);
      },
      onUncaughtError(listener) {
        const noteOpeningError = (event: ErrorEvent | PromiseRejectionEvent) =>
          listener("reason" in event ? event.reason : event.error ?? event.message);
        window.addEventListener("error", noteOpeningError);
        window.addEventListener("unhandledrejection", noteOpeningError);
        return () => {
          window.removeEventListener("error", noteOpeningError);
          window.removeEventListener("unhandledrejection", noteOpeningError);
        };
      },
    },
    timers: {
      setTimeout: (callback, ms) => window.setTimeout(callback, ms),
      clearTimeout: (handle) => window.clearTimeout(handle as number | undefined),
    },
    download: (bookId, signal) =>
      fetch(api.epubUrl(bookId), { signal }).then(
        async (response) => {
          if (!response.ok)
            throw new ApiError(
              "its pages didn’t arrive. Check your connection and try again.",
              response.status,
            );
          return new File([await response.blob()], "book.epub", {
            type: "application/epub+zip",
          });
        },
      ),
    ui,
  };
}
