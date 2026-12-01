/** This browser's `localStorage` as the reader's key-value store (`core/ports.ts`). The default of
 * every reader module that keeps something on the device, so the web behaves exactly as before; a
 * host without `localStorage` passes its own store instead. `localStorage` is looked up on each
 * call, never captured, so a test that replaces it, or a browser that blocks it (the access itself
 * throws), behaves as it did when the modules used `localStorage` directly. */
import type { ListableStore } from "./core/ports";

export const browserStore: ListableStore = {
  getItem: (key) => localStorage.getItem(key),
  setItem: (key, value) => localStorage.setItem(key, value),
  removeItem: (key) => localStorage.removeItem(key),
  get length() {
    return localStorage.length;
  },
  key: (index) => localStorage.key(index),
};
