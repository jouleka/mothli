/** A random version-4 UUID wherever the reader runs. `crypto.randomUUID` is missing outside secure
 * contexts (a local server reached by its network address over http), in older browsers (Safari
 * before 15.4) and in Hermes (the phone apps' session, `core/README.md`); then the bytes come from
 * `crypto.getRandomValues`, or `Math.random` where even that is missing. Never for secrets: these
 * name a device's writer and a mark. Moved unchanged from `positionClient.ts`, where it was written
 * for the same environments. */
export function randomUuid(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = new Uint8Array(16);
  globalThis.crypto?.getRandomValues?.(bytes);
  if (!bytes.some(Boolean)) for (let index = 0; index < bytes.length; index += 1) bytes[index] = Math.random() * 256;
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
