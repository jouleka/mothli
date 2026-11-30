/** The server's manifest for a fixture EPUB, as the golden runner's fake server serves it: one atom
 * per chapter file of the spine, its href the file's path in the zip as the server's segmenter joins
 * it (`backend/app/ingest/segmentation/epub_segmenter.py:307`) (Standard Ebooks names them `letter-N` and `chapter-N`; the front and
 * back matter are pieces in no chapter, as the server's builder leaves them), with each atom's text
 * length. Reads the zip with Node's own inflate; the files are untrusted data and are only parsed. */
import { inflateRawSync } from "node:zlib";
import type { GoldenAtom } from "./fakeServer";

/** Every file in a zip, inflated. */
export function zipEntries(zip: Buffer): Map<string, Buffer> {
  let end = zip.length - 22;
  while (end >= 0 && zip.readUInt32LE(end) !== 0x06054b50) end -= 1;
  if (end < 0) throw new Error("not a zip");
  const count = zip.readUInt16LE(end + 10);
  let at = zip.readUInt32LE(end + 16);
  const out = new Map<string, Buffer>();
  for (let i = 0; i < count; i += 1) {
    if (zip.readUInt32LE(at) !== 0x02014b50) throw new Error("bad central directory");
    const method = zip.readUInt16LE(at + 10);
    const compressed = zip.readUInt32LE(at + 20);
    const nameLength = zip.readUInt16LE(at + 28);
    const extra = zip.readUInt16LE(at + 30);
    const comment = zip.readUInt16LE(at + 32);
    const local = zip.readUInt32LE(at + 42);
    const name = zip.toString("utf8", at + 46, at + 46 + nameLength);
    const dataAt = local + 30 + zip.readUInt16LE(local + 26) + zip.readUInt16LE(local + 28);
    const data = zip.subarray(dataAt, dataAt + compressed);
    if (compressed > 64 * 1024 * 1024) throw new Error("entry too large");
    out.set(name, method === 0 ? data : method === 8 ? inflateRawSync(data) : Buffer.alloc(0));
    at += 46 + nameLength + extra + comment;
  }
  return out;
}

const text = (xhtml: string) => xhtml.replace(/<head[\s\S]*?<\/head>/i, "").replace(/<[^>]+>/g, " ").replace(/&[a-z#0-9]+;/gi, " ").replace(/\s+/g, " ").trim();

export function goldenManifest(zip: Buffer): { atoms: GoldenAtom[]; spine: string[] } {
  const files = zipEntries(zip);
  const container = files.get("META-INF/container.xml")?.toString("utf8") ?? "";
  const opfPath = /full-path="([^"]+)"/.exec(container)?.[1];
  if (!opfPath) throw new Error("no package document");
  const opf = files.get(opfPath)!.toString("utf8");
  const base = opfPath.includes("/") ? opfPath.slice(0, opfPath.lastIndexOf("/") + 1) : "";
  const items = new Map<string, string>();
  for (const match of opf.matchAll(/<item\b[^>]*>/g)) {
    const id = /\bid="([^"]+)"/.exec(match[0])?.[1];
    const href = /\bhref="([^"]+)"/.exec(match[0])?.[1];
    if (id && href) items.set(id, href);
  }
  const spine = [...opf.matchAll(/<itemref\b[^>]*idref="([^"]+)"/g)].map((match) => items.get(match[1])!).filter(Boolean);
  const chapters = spine.filter((href) => /(?:^|\/)(?:letter|chapter)-\d+\.xhtml$/.test(href));
  const atoms = chapters.map((href, index) => {
    const body = files.get(base + href)?.toString("utf8") ?? "";
    const heading = /<h[1-6][^>]*>([\s\S]*?)<\/h[1-6]>/i.exec(body)?.[1];
    return {
      ordinal: index + 1,
      href: base + href,
      title: heading ? text(heading).slice(0, 80) : `Part ${index + 1}`,
      part_label: "",
      char_len: text(body).length,
    };
  });
  return { atoms, spine };
}
