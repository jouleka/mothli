import type { Atom, CharacterScene } from "../api";
import { normalizeHref } from "./offset";
import { atomAtRange } from "./readFrontier";

type Section = { id: string; createDocument(): Promise<Document> };
type SceneView = { book: { sections: Section[] }; getCFI(index: number, range: Range): string };

/** The extractor joins body text nodes with a space. Retain the DOM offsets of each word so
 * quotations across emphasis, repeated spaces and non-BMP characters resolve to real EPUB CFIs. */
function quoteRanges(doc: Document, scene: CharacterScene): Range[] {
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
  for (let i = source.indexOf(scene.quote); i >= 0; i = source.indexOf(scene.quote, i + 1)) {
    const start = i + scene.prefix.length;
    const end = start + scene.name.length;
    const first = nodes.find((word) => word.start <= start);
    const last = nodes.find((word) => word.start < end);
    if (!first || !last || source.slice(start, end) !== scene.name) continue;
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
  let cfi: string | null = null;
  for (const [index, section] of view.book.sections.entries()) {
    if (!files.has(normalizeHref(section.id))) continue;
    if (signal.aborted) return null;
    const anchored = atoms.some((atom) => atom.href.includes("#") && normalizeHref(atom.href) === normalizeHref(section.id));
    const doc = await section.createDocument();
    for (const range of quoteRanges(doc, scene)) {
      if (signal.aborted) return null;
      if (anchored && atomAtRange(atoms, section.id, range, "start") !== scene.atom - 1) continue;
      if (cfi) return null; // Never jump to a plausible duplicate.
      cfi = view.getCFI(index, range);
    }
  }
  return cfi;
}
