import type { Atom, CharacterScene } from "../api";
import { normalizeHref } from "./offset";
import { atomAtRange } from "./readFrontier";

type Section = { id: string; createDocument(): Promise<Document> };
type SceneView = { book: { sections: Section[] }; getCFI(index: number, range: Range): string };

/** The extractor joins body text nodes with a space. Retain the DOM offsets of each word so
 * quotations across emphasis, repeated spaces and non-BMP characters resolve to real EPUB CFIs. */
function quoteRanges(doc: Document, quote: string, prefix: string, name: string): Range[] {
  if (!doc.body) return [];
  const words: string[] = [];
  const nodes: { text: Text; offset: number; start: number }[] = [];
  const walker = doc.createTreeWalker(doc.body, 4);
  let length = 0;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest("script,style,noscript")) continue;
    const text = node as Text;
    for (const match of text.data.matchAll(/\S+/gu)) {
      nodes.push({ text, offset: match.index, start: length });
      words.push(match[0]);
      length += match[0].length + 1;
    }
  }
  const source = words.join(" ");
  nodes.reverse();
  const ranges: Range[] = [];
  for (let i = source.indexOf(quote); i >= 0; i = source.indexOf(quote, i + 1)) {
    const start = i + prefix.length;
    const end = start + name.length;
    const first = nodes.find((word) => word.start <= start);
    const last = nodes.find((word) => word.start < end);
    if (!first || !last || source.slice(start, end) !== name) continue;
    const range = doc.createRange();
    range.setStart(first.text, first.offset + start - first.start);
    range.setEnd(last.text, last.offset + end - last.start);
    ranges.push(range);
  }
  return ranges;
}

export async function sceneCFI(view: SceneView, atoms: Atom[], scene: CharacterScene, signal: AbortSignal) {
  const files = new Set(scene.files.map(normalizeHref));
  files.add(normalizeHref(scene.href));
  // Anchored chapters may continue into the head of the next chapter's file.
  const nextHref = atoms[scene.atom]?.href;
  if (nextHref?.includes("#")) files.add(normalizeHref(nextHref));
  const pages: { index: number; id: string; doc: Document; anchored: boolean }[] = [];
  for (const [index, section] of view.book.sections.entries()) {
    if (!files.has(normalizeHref(section.id))) continue;
    if (signal.aborted) return null;
    const anchored = atoms.some((atom) => atom.href.includes("#") && normalizeHref(atom.href) === normalizeHref(section.id));
    pages.push({ index, id: section.id, doc: await section.createDocument(), anchored });
  }
  const found = (quote: string, prefix: string) => pages.flatMap(({ index, id, doc, anchored }) =>
    quoteRanges(doc, quote, prefix, scene.name)
      .filter((range) => !anchored || atomAtRange(atoms, id, range, "start") === scene.atom - 1)
      .map((range) => ({ index, range })));
  let hits = found(scene.quote, scene.prefix);
  // A sentence said twice: the long exact context around the name tells them apart, or nothing.
  if (hits.length > 1) hits = found(scene.before + scene.name + scene.after, scene.before);
  // A chapter kept in several files: a quotation that runs over the end of one is in neither
  // whole. The half the name is in is: up to the name, or from it. The other half may be said
  // again elsewhere, so both are looked for and only one place between them is a place.
  if (!hits.length && pages.length > 1) {
    hits = [...found(scene.prefix + scene.name, scene.prefix), ...found(scene.quote.slice(scene.prefix.length), "")];
  }
  if (signal.aborted || hits.length !== 1) return null; // Never jump to a plausible duplicate.
  return view.getCFI(hits[0].index, hits[0].range);
}
