/** Exact body-text anchors; page fractions never authorize conversation source text. */
import type { Atom, ReadAnchor, ReadFrontier } from "../api";
import { normalizeHref } from "./offset";
import { compare } from "../vendor/foliate-js/epubcfi.js";

const normalize = (text: string) => text.replace(/\s+/gu, " ").trim();

/** A page of a chapter's file that is in no chapter. It is not a place in the book: nothing of it
 * is reported, like a page of a file that holds no chapter at all. */
export const NO_CHAPTER = -1;
// A file that opens with Project Gutenberg's header: the server keeps everything ahead of the
// book's first chapter anchor out of every chapter (chapter_text.py, _anchor_texts, by this test).
const GUTENBERG_FRONT = /START OF (?:THE|THIS) PROJECT GUTENBERG|Project Gutenberg(?:'s|’s)? (?:e-?book|etext)/i;

/** Reading minutes from the end of this page to the next chapter in the same file, at the reader
 * engine's own 1600 characters a minute. Null when the file ends with this chapter, which is all
 * the engine's estimate, made for whole files, gets right. */
export function minutesToNextChapter(atoms: Atom[], atom: number, page: Range): number | null {
  const [file, fragment] = (atoms[atom + 1]?.href ?? "").split("#");
  if (!fragment || normalizeHref(file) !== normalizeHref(atoms[atom]?.href ?? "")) return null;
  const doc = page.endContainer.ownerDocument;
  let next: Element | null | undefined;
  try { next = doc?.getElementById(decodeURIComponent(fragment)); } catch { return null; }
  if (!doc || !next) return null;
  const rest = doc.createRange();
  rest.setEndBefore(next);
  if (rest.comparePoint(page.endContainer, page.endOffset) > 0) return 0;
  rest.setStart(page.endContainer, page.endOffset);
  return rest.toString().length / 1600;
}

/** The chapter (index into ``atoms``) at one edge of a page, NO_CHAPTER, or null when it cannot be told. */
export function atomAtRange(atoms: Atom[], sectionHref: string, range: Range, edge: "start" | "end"): number | null {
  const section = normalizeHref(sectionHref);
  const candidates = atoms.map((atom, index) => ({atom, index})).filter(
    ({atom}) => normalizeHref(atom.href) === section);
  if (!candidates.length) return null;
  if (candidates.length === 1 && !candidates[0].atom.href.includes("#")) return candidates[0].index;
  const boundary = range.cloneRange();
  boundary.collapse(edge === "start");
  const doc = boundary.startContainer.ownerDocument;
  if (!doc?.body || !doc.body.contains(boundary.startContainer)) return null;
  let selected: number | null = null;
  let first: Element | null = null;
  // One scan per lookup even when the entire book is in a single file. Never retain a
  // stale index across DOM changes. A duplicate on a different element is ambiguous.
  const anchors = new Map<string, Element | null>();
  for (const node of doc.querySelectorAll("[id],a[name]")) {
    const name = node.getAttribute("name");
    if (node.id) anchors.set(node.id, anchors.has(node.id) ? null : node);
    if (name && name !== node.id) anchors.set(name, anchors.has(name) ? null : node);
  }
  for (const {atom, index} of candidates) {
    const fragment = atom.href.includes("#") ? atom.href.slice(atom.href.indexOf("#") + 1) : "";
    let element: Element = doc.body;
    if (fragment) {
      let id: string;
      try { id = decodeURIComponent(fragment); } catch { return null; }
      const match = anchors.get(id);
      if (!match) return null;
      element = match;
    }
    first ??= element;
    if (boundary.comparePoint(element, 0) <= 0) selected = index;
  }
  if (selected !== null || !first || !candidates.every(({atom}) => atom.href.includes("#"))) return selected;
  // Text ahead of this file's first chapter anchor is the end of the previous chapter, which
  // began in the preceding file: the server assigns it to that chapter too.
  if (candidates[0].index > 0) return candidates[0].index - 1;
  // Ahead of the book's first chapter it opens chapter one, unless it is Gutenberg's front matter.
  const head = doc.createRange();
  head.setStart(doc.body, 0);
  head.setEndBefore(first);
  return GUTENBERG_FRONT.test(head.toString().slice(0, 8000)) ? NO_CHAPTER : 0;
}

export function pageAnchor(range: Range, atom: number, cfi: string, epoch: number,
                           edge: "start" | "end" = "start"): ReadAnchor | null {
  const boundary = range.cloneRange();
  boundary.collapse(edge === "start");
  const doc = boundary.startContainer.ownerDocument;
  if (!doc?.body || !doc.body.contains(boundary.startContainer)) return null;
  let node: Node | null = boundary.startContainer;
  let offset = boundary.startOffset;
  const eligible = (value: Node) => value.nodeType === 3 && !!value.textContent?.trim()
    && !value.parentElement?.closest("script,style,noscript");
  if (!eligible(node)) {
    const walker = doc.createTreeWalker(doc.body, 4);
    let previous: Node | null = null;
    node = null;
    for (let next = walker.nextNode(); next; next = walker.nextNode()) {
      if (!eligible(next)) continue;
      if (boundary.comparePoint(next, 0) >= 0) { node = next; offset = 0; break; }
      previous = next;
    }
    if (!node && previous) { node = previous; offset = previous.textContent?.length ?? 0; }
  }
  if (!node) return null;
  const text = node.textContent ?? "";
  // DOM offsets are UTF-16; normalize only the quote and count its prefix on the server.
  if (offset > 0 && /[\uD800-\uDBFF]/u.test(text[offset - 1]) && /[\uDC00-\uDFFF]/u.test(text[offset] ?? "")) offset--;
  const before = Array.from(text.slice(0, offset)).slice(-144).join("");
  const after = Array.from(text.slice(offset)).slice(0, 144).join("");
  const quote = normalize(before + after);
  const prefix = normalize(before);
  if (!quote || !quote.startsWith(prefix)) return null;
  return {atom:atom + 1, quote, prefix, cfi, position_epoch:epoch};
}

/** Serialize writes and retain the furthest queued CFI across fast forward/backward turns. */
export class ReadFrontierReporter {
  private pending: ReadAnchor | null = null;
  private active: Promise<ReadFrontier | null> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private closed = false;
  constructor(private put: (anchor: ReadAnchor) => Promise<ReadFrontier | null>) {}
  schedule(anchor: ReadAnchor) {
    if (this.closed) return;
    if (!this.pending || this.pending.position_epoch !== anchor.position_epoch
        || compare(anchor.cfi, this.pending.cfi) >= 0) this.pending = anchor;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { void this.flush().catch(() => {}); }, 350);
  }
  async flush(): Promise<ReadFrontier | null> {
    clearTimeout(this.timer);
    let latest: ReadFrontier | null = null;
    while (!this.closed) {
      if (this.active) {
        latest = await this.active;
        // Another caller may have begun the trailing write while we awaited this
        // one. Recheck the active barrier before treating an empty queue as saved.
        continue;
      }
      if (!this.pending) return latest;
      const candidate = this.pending;
      this.pending = null;
      const delivery = this.put(candidate);
      this.active = delivery;
      try { latest = await delivery; }
      catch (error) {
        if (!this.closed && !this.pending) this.pending = candidate;
        throw error; // Explicit retry only; never spin on a failed delivery.
      }
      finally { if (this.active === delivery) this.active = null; }
    }
    return latest;
  }
  dispose() { this.closed = true; clearTimeout(this.timer); this.pending = null; }
}
