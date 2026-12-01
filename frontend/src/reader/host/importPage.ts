/** The import host (reader-webview.md 1.7, consistency review R14 and C17): the web's own book
 * converters (`import/bookFiles.ts` `prepareBookUpload`: FB2, MOBI/AZW3, zipped books) in a hidden
 * WebView, so the apps turn the same files into the same EPUB bytes as the web. Native maps the
 * picked file with `setBook` (the same per-open token as the reader) and sends `convert`; the page
 * reads it through the scheme handler and answers with the EPUB in `converted` chunks, then the
 * reply. No network but that one file; nothing kept. */
import { prepareBookUpload } from "../../import/bookFiles";
import { readBytes } from "../../import/epubWriter";
import type { Replier } from "./pageChannel";
import { ERROR_CODES, LIMITS, type CommandPayload, type CommandType, type EventPayload, type EventType } from "./protocol";
import { bookUrlAllowed } from "./rangeFile";

export type ImportEmitter = { event<T extends EventType>(type: T, payload: EventPayload<T>): number };

function base64(bytes: Uint8Array): string {
  const to = (bytes as unknown as { toBase64?: () => string }).toBase64;
  if (typeof to === "function") return to.call(bytes);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

export class ImportHostPage {
  private emitter: ImportEmitter | null = null;
  private ready = false;

  constructor(private readonly deps: { origin: string; fetch?: typeof fetch }) {}

  attach(emitter: ImportEmitter): void {
    this.emitter = emitter;
  }

  handle<T extends CommandType>(type: T, payload: CommandPayload<T>, reply: Replier): void {
    if (type === "init") {
      const { mode } = payload as CommandPayload<"init">;
      if (this.ready || mode !== "import") return reply.fail(ERROR_CODES.unsupported, `this page is the import host, not ${mode}`);
      this.ready = true;
      return reply.ok({});
    }
    if (!this.ready) return reply.fail(ERROR_CODES.notOpen, "init first");
    if (type === "ping") return reply.ok({});
    if (type === "convert") {
      void this.convert(payload as CommandPayload<"convert">, reply.id ?? "").then(
        (result) => reply.ok(result),
        (error: unknown) => {
          const message = error instanceof Error ? error.message : String(error);
          this.emitter?.event("error", { scope: "convert", message: message.slice(0, 4000), fatal: false });
          reply.fail(ERROR_CODES.failed, message);
        },
      );
      return;
    }
    if (type === "ackThrough" || type === "replay") return;
    reply.fail(ERROR_CODES.unsupported, `${String(type)} is not served by the import page`);
  }

  private async convert({ url, size, name, type }: CommandPayload<"convert">, id: string) {
    if (!bookUrlAllowed(url, this.deps.origin)) throw new Error("the file must come from this page's /book/ path");
    const response = await (this.deps.fetch ?? fetch)(url, { cache: "no-store", credentials: "omit", redirect: "error" });
    if (response.status !== 200) throw new Error(`The file did not arrive (${response.status}).`);
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes.length !== size) throw new Error(`The file was cut short (${bytes.length} of ${size}).`);
    const epub = await prepareBookUpload(new File([bytes], name, { type }));
    const out = await readBytes(epub);
    const chunks = Math.max(1, Math.ceil(out.length / LIMITS.convertedChunk));
    for (let index = 0; index < chunks; index += 1) {
      const piece = out.subarray(index * LIMITS.convertedChunk, (index + 1) * LIMITS.convertedChunk);
      this.emitter?.event("converted", {
        id, index, last: index === chunks - 1, base64: base64(piece), ...(index === 0 ? { name: epub.name.slice(0, 4000) } : {}),
      });
    }
    return { name: epub.name || "book.epub", bytes: out.length, chunks };
  }
}
