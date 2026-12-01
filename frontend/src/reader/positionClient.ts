/** Storage: the device keeps its writer id and sequence in a key-value store, this browser's
 * `localStorage` unless a host passes its own (reader-webview.md 4.1, review R10). */
import { browserStore } from "./browserStore";
import type { KeyValueStore } from "./core/ports";
import { randomUuid as newClientId } from "./uuid";

const CLIENT_ID_KEY = "litlet.position.client-id";
const CLIENT_SEQUENCE_KEY = "litlet.position.client-sequence";
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

let memoryClientId: string | null = null;
let memorySequence = 0;

export function positionClientId(store: KeyValueStore = browserStore): string {
  try {
    const stored = store.getItem(CLIENT_ID_KEY);
    if (stored && UUID_PATTERN.test(stored)) return stored;
    const created = newClientId();
    store.setItem(CLIENT_ID_KEY, created);
    return created;
  } catch {
    memoryClientId ??= newClientId();
    return memoryClientId;
  }
}

export function nextPositionClientSequence(store: KeyValueStore = browserStore): number {
  try {
    const stored = Number(store.getItem(CLIENT_SEQUENCE_KEY) ?? 0);
    const next = Number.isSafeInteger(stored) && stored >= 0 ? stored + 1 : 1;
    store.setItem(CLIENT_SEQUENCE_KEY, String(next));
    return next;
  } catch {
    memorySequence += 1;
    return memorySequence;
  }
}
