/** The book file on the page without its bytes in the page (reader-webview.md 2.3): a `Blob`-shaped
 * object whose reads go to the scheme handler with HTTP `Range` (the primary path on both
 * platforms), or through `readBytes` requests over the bridge (iOS's measured fallback). foliate's
 * `makeBook` and zip.js use only `size`, `name`, `type`, `slice(a, b)` and `arrayBuffer()`
 * (`vendor/foliate-js/view.js:8-11`, `29-35`).
 *
 * No credentials ever: the handler maps one per-open token to one file (2.3), and the page sends no
 * cookies (`credentials: "omit"`) and caches nothing (`cache: "no-store"`). */
import { LIMITS, type BookSource } from "./protocol";

export type ByteSource = {
  size: number;
  name: string;
  type: string;
  read(offset: number, length: number): Promise<ArrayBuffer>;
};

/** The Blob-shaped file `makeBook` reads. */
export type RangeFile = {
  readonly size: number;
  readonly name: string;
  readonly type: string;
  slice(start?: number, end?: number): RangeFile;
  arrayBuffer(): Promise<ArrayBuffer>;
};

export function rangeFile(source: ByteSource): RangeFile {
  const make = (start: number, end: number): RangeFile => ({
    size: end - start,
    name: source.name,
    type: source.type,
    slice: (a = 0, b = end - start) => {
      const from = Math.min(end, start + Math.max(0, a < 0 ? end - start + a : a));
      const to = Math.min(end, start + Math.max(0, b < 0 ? end - start + b : b));
      return make(from, Math.max(from, to));
    },
    arrayBuffer: () => (end > start ? source.read(start, end - start) : Promise.resolve(new ArrayBuffer(0))),
  });
  return make(0, source.size);
}

/** The book URL must be the one path the scheme handler serves, on this page's own origin (fail
 * closed: anything else is refused before a request is made). */
export function bookUrlAllowed(url: string, origin: string): boolean {
  let parsed: URL;
  try {
    parsed = new URL(url, origin);
  } catch {
    return false;
  }
  return parsed.origin === origin && /^\/book\/[A-Za-z0-9_-]{16,128}$/.test(parsed.pathname) && !parsed.search && !parsed.hash;
}

/** Reads with `fetch` + `Range`; each read must come back `206` with exactly the bytes asked for. */
export function fetchSource(book: BookSource, fetchImpl: typeof fetch = fetch): ByteSource {
  return {
    size: book.size,
    name: book.name,
    type: book.type,
    async read(offset, length) {
      const response = await fetchImpl(book.url, {
        headers: { Range: `bytes=${offset}-${offset + length - 1}` },
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
      });
      if (response.status !== 206) throw new Error(`The book's bytes did not arrive (${response.status}).`);
      const bytes = await response.arrayBuffer();
      if (bytes.byteLength !== length) throw new Error(`The book's bytes were cut short (${bytes.byteLength} of ${length}).`);
      return bytes;
    },
  };
}

function decodeBase64(text: string): Uint8Array {
  const from = (Uint8Array as unknown as { fromBase64?: (s: string) => Uint8Array }).fromBase64;
  if (from) return from(text);
  const binary = atob(text);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

/** iOS's fallback: the bytes through the bridge, in pieces of at most 1 MiB (W0 A3). */
export function bridgeSource(book: BookSource, readBytes: (offset: number, length: number) => Promise<{ base64: string }>): ByteSource {
  return {
    size: book.size,
    name: book.name,
    type: book.type,
    async read(offset, length) {
      const out = new Uint8Array(length);
      const pieces: Promise<void>[] = [];
      for (let at = 0; at < length; at += LIMITS.readBytes) {
        const piece = Math.min(LIMITS.readBytes, length - at);
        pieces.push(readBytes(offset + at, piece).then(({ base64 }) => {
          const bytes = decodeBase64(base64);
          if (bytes.length !== piece) throw new Error(`The book's bytes were cut short (${bytes.length} of ${piece}).`);
          out.set(bytes, at);
        }));
      }
      await Promise.all(pieces);
      return out.buffer;
    },
  };
}
