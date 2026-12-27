/** Where a book opens (reader-webview.md 4.3): the saved spot, or the chapter the bookmark names.
 * Pure; moved unchanged from `ReaderPage.tsx`'s placing step. */
import type { Atom } from "../../api";
import { normalizeHref } from "../offset";

export type ResumeTarget =
  | { exact: string }
  /** A section href with the atom's fragment, or 0 (the book's first section). */
  | { goTo: string | number };

const EXTERNAL_HREF = /^(?:[a-z][a-z\d+.-]*:|\/\/)/i;
/** The engine decodes a file's name to find it: one with a bare "%" would open a blank page. */
const opens = (href: string) => { try { decodeURI(href); return true; } catch { return false; } };

/** The first of the book's own chapters: a book nobody has begun opens there, past the cover, the
 * publisher's or free library's notice and the contents, which are a page turn back. A chapter of
 * pictures alone has no number, only its name. -1 from a server that did not number the chapters. */
export const firstChapter = (atoms: Atom[]) => atoms.findIndex(({ content_number, title }) =>
  content_number != null || (content_number === null && /^chapter\b/i.test(title)));

/** The furthest piece the reader has been in as the book opens: opening on the first chapter is no
 * leap. A saved spot says where they were, so there the bookmark alone counts. */
export const furthestAtOpening = (saved: { cfi?: string | null; bookmark: number }, fromChapterStart: boolean, atoms: Atom[]) =>
  saved.cfi && !fromChapterStart ? saved.bookmark : Math.max(saved.bookmark, firstChapter(atoms));

/** The saved CFI when there is one (and a retry did not ask for the chapter's start). Older imports
 * may have a completed-chapter bookmark without a CFI: resume at the next unread atom only when the
 * whole-spine map validates its file; never guess a spine index. */
export function resumeTarget(
  saved: { cfi?: string | null; bookmark: number },
  fromChapterStart: boolean,
  atoms: Atom[],
  mode: string,
  sectionAtom: number[],
  sectionIds: string[],
): ResumeTarget {
  const exactSpot = saved.cfi && !fromChapterStart ? saved.cfi : null;
  if (exactSpot) return { exact: exactSpot };
  const atomIndex =
    Number.isSafeInteger(saved.bookmark) && saved.bookmark > 0
      ? Math.min(saved.bookmark, atoms.length - 1)
      : firstChapter(atoms);
  const href = atoms[atomIndex]?.href;
  const section =
    href && !EXTERNAL_HREF.test(href)
      ? sectionAtom.findIndex(
          (mappedAtom) =>
            mappedAtom >= 0 &&
            (mappedAtom === atomIndex ||
              (mode === "anchor-driven" &&
                normalizeHref(atoms[mappedAtom].href) ===
                  normalizeHref(href))),
        )
      : -1;
  const sectionHref = sectionIds[section];
  const fragment = href?.includes("#")
    ? href.slice(href.indexOf("#"))
    : "";
  const target =
    sectionHref && !EXTERNAL_HREF.test(sectionHref) && opens(sectionHref)
      ? `${sectionHref.split("#")[0]}${fragment}`
      : 0;
  return { goTo: target };
}
