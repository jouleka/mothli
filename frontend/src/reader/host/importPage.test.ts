/** The import host (reader-webview.md 1.7, R14): a file read through the scheme handler URL comes
 * back as `converted` chunks that reassemble to exactly the bytes the web's converter makes from
 * the same file, each chunk small enough for a page message. Real browsers run the same check on the
 * built `import.html` in the golden runner. */
import { describe, expect, test } from "vitest";
import { prepareBookUpload } from "../../import/bookFiles";
import { readBytes } from "../../import/epubWriter";
import { ImportHostPage } from "./importPage";
import type { Replier } from "./pageChannel";
import { EVENT_PAYLOADS, LIMITS, type EventPayload } from "./protocol";

const ORIGIN = "https://reader.mothli.invalid";
const URL_ = `${ORIGIN}/book/AAAAAAAAAAAAAAAAAAAAAA`;
const paragraphs = Array.from({ length: 1500 }, (_, i) =>
  `<p>Paragraph ${i}: You will rejoice to hear that no disaster has accompanied the commencement of an enterprise which you have regarded with such evil forebodings.</p>`).join("");
const FB2 = `<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><author><first-name>Mary</first-name><last-name>Shelley</last-name></author>
<book-title>Frankenstein</book-title><lang>en</lang></title-info></description>
<body><section><title><p>Letter 1</p></title>${paragraphs}</section>
<section><title><p>Letter 2</p></title><p onclick="alert(1)">How slowly the time passes here.</p></section></body></FictionBook>`;
const bytes = new TextEncoder().encode(FB2);

function harness(answer: (url: string) => Response = () => new Response(bytes, { status: 200 })) {
  const events: EventPayload<"converted">[] = [];
  const errors: string[] = [];
  const page = new ImportHostPage({ origin: ORIGIN, fetch: (async (url: string) => answer(url)) as unknown as typeof fetch });
  page.attach({
    event: (type, payload) => {
      if (type === "converted") events.push(EVENT_PAYLOADS.converted(payload, "$") as EventPayload<"converted">);
      if (type === "error") errors.push((payload as EventPayload<"error">).message);
      return 0;
    },
  });
  const call = (type: string, payload: unknown) => new Promise<{ ok: boolean; value: unknown }>((resolve) => {
    const reply: Replier = {
      watermark: 0, id: "n2",
      ok: (value) => resolve({ ok: true, value }), okNow: (value) => resolve({ ok: true, value }),
      fail: (code, message) => resolve({ ok: false, value: `${code}: ${message}` }),
    };
    page.handle(type as never, payload as never, reply);
  });
  return { events, errors, call };
}

describe("the import host", () => {
  test("an FB2 book comes back as the web converter's EPUB, byte for byte, in chunks a page message can carry", async () => {
    const { events, call } = harness();
    expect(await call("init", { platform: "ios", reducedMotion: false, mode: "import" })).toEqual({ ok: true, value: {} });
    const result = await call("convert", { url: URL_, size: bytes.length, name: "frankenstein.fb2", type: "" });
    expect(result.ok ? "ok" : result.value).toBe("ok");
    const web = await readBytes(await prepareBookUpload(new File([bytes], "frankenstein.fb2", { type: "" })));
    const joined = new Uint8Array(events.reduce((total, event) => total + atob(event.base64).length, 0));
    let at = 0;
    for (const event of events) {
      const piece = Uint8Array.from(atob(event.base64), (c) => c.charCodeAt(0));
      joined.set(piece, at);
      at += piece.length;
    }
    expect(events.length).toBeGreaterThan(1);
    expect(events.map((event) => [event.id, event.index, event.last])).toEqual(events.map((_, i) => ["n2", i, i === events.length - 1]));
    expect(Math.max(...events.map((event) => event.base64.length))).toBeLessThanOrEqual(Math.ceil(LIMITS.convertedChunk / 3) * 4);
    expect(joined).toEqual(web);
    expect(result.value).toEqual({ name: "frankenstein.epub", bytes: web.length, chunks: events.length });
  });

  test("files from anywhere but the handler's /book/ path, short reads and unreadable files are refused", async () => {
    const { call, errors } = harness();
    await call("init", { platform: "android", reducedMotion: false, mode: "import" });
    expect((await call("convert", { url: "https://evil.invalid/book/AAAAAAAAAAAAAAAAAAAAAA", size: 5, name: "a.fb2", type: "" })).ok).toBe(false);
    expect((await call("convert", { url: URL_, size: bytes.length + 1, name: "a.fb2", type: "" })).value).toMatch(/cut short/);
    const kfx = harness(() => new Response(new Uint8Array([1, 2, 3]), { status: 200 }));
    await kfx.call("init", { platform: "android", reducedMotion: false, mode: "import" });
    expect((await kfx.call("convert", { url: URL_, size: 3, name: "a.mobi", type: "" })).ok).toBe(false);
    expect(errors.length + kfx.errors.length).toBeGreaterThan(0);
  });

  test("it is only the import page: a reader init is refused, and nothing runs before init", async () => {
    const { call } = harness();
    expect((await call("convert", { url: URL_, size: 1, name: "a.fb2", type: "" })).value).toMatch(/NotOpen/);
    expect((await call("init", { platform: "ios", reducedMotion: false, mode: "reader" })).value).toMatch(/Unsupported/);
  });
});
