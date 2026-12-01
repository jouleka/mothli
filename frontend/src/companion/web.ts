/** The browser's side of the companion core's ports: `localStorage`, `Date`, `crypto` and the
 * signed-in owner. Each is looked up when used, never captured, so a test that replaces one (fake
 * timers, a storage that throws, a mocked owner) still reaches it. The web's error rules, which
 * recognise its `ApiError`, are made in `ui/companionPause.ts`. This file is web-only; the core in
 * this folder never imports it. */
import { activeOfflineOwner } from "../pwa/offline";
import { randomUuid } from "../reader/uuid";
import type { Clock, Ids, KeyValueStore, Owner } from "./ports";

export const browserStore: KeyValueStore = {
  getItem: (key) => localStorage.getItem(key),
  setItem: (key, value) => localStorage.setItem(key, value),
  removeItem: (key) => localStorage.removeItem(key),
};

/** Every key in this browser's storage, in order (for the book chat's `dropLegacyConversations`,
 * wired in `reader/AskTheBook.tsx` so the shelf's bundle does not carry the book chat). */
export const browserStorageKeys = () => Array.from({ length: localStorage.length }, (_, index) => localStorage.key(index));

export const browserClock: Clock = { now: () => Date.now() };

export const browserIds: Ids = { uuid: () => randomUuid() };

export const browserOwner: Owner = () => activeOfflineOwner();
