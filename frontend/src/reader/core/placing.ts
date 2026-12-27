/** Where a book opens (reader-webview.md 4.3): the saved spot, or the chapter the bookmark names.
 * Pure; moved unchanged from `ReaderPage.tsx`'s placing step. */
import type { Atom } from "../../api";
import { normalizeHref } from "../offset";

export type ResumeTarget =
  | { exact: string }
  /** A section href with the atom's fragment, or 0 (the book's first section). */
  | { goTo: string | number };

const EXTERNAL_HREF = /^(?:[a-z][a-z\d+.-]*:|\/\/)/i;
/** The engine decodes a file's name to find it: one that is not the same decoded opens a blank page. */
const opens = (href: string) => { try { return decodeURI(href) === href; } catch { return false; } };

/** The first of the book's own chapters: a book nobody has begun opens there, past the cover, the
 * publisher's or free library's notice and the contents, which are a page turn back. -1 from a
 * server that did not number the chapters. */
export const firstChapter = (atoms: Atom[]) => atoms.findIndex((atom) => atom.content_number != null);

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
