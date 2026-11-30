/** What a relocation (a page laid out and shown) means for the reader's place: the pure part of
 * the relocation pipeline (reader-webview.md 3.4, 4.3), moved unchanged from `ReaderPage.tsx`. The
 * engine (`engine.ts`) works out the chapter at each edge of the page from its `Range`; everything
 * after that is decided here, with no DOM. SPOILER-RELEVANT: see `guard.ts` and `offset.ts`. */
import type { Atom } from "../../api";
import { admitRelocation } from "../guard";
import { finalPageOffset, offsetForAtom } from "../offset";

/** The jump guard's memory (`guard.ts`), kept by the session across relocations. */
export type GuardState = {
  /** The atom of the last accepted report (follows the reader backward). */
  lastAtom: number;
  /** The furthest atom ever accepted (returning there is never a jump). */
  maxAtom: number;
  /** Set by an explicit confirmation, spent by one relocation. */
  allowJump: boolean;
  /** The server keeps a read map for this book. */
  mapped: boolean;
};

/** A chapter that begins partway down a page shares that page with the last lines of the one
 * before. When that one is already finished, the page is where the next chapter starts, however
 * often it is laid out again or the book reopened (2026-11-20: "take me to chapter 31" said
 * "Chapter 30, about 11 minutes left"). It claims nothing new: the chapters before it are
 * finished already. `endAtom` is asked only when it can matter (it reads the page's `Range`);
 * `null` when the relocation carried no range. */
export function sharedPageAtom(atom: number, finished: number, endAtom: (() => number | null) | null): number {
  if (endAtom && atom >= 0 && atom < finished) {
    const end = endAtom();
    if (end != null && end >= finished) return finished;
  }
  return atom;
}

/** Whether the relocation into `atom` is admitted by the jump guard; when it is, the guard moves
 * on to it (and an explicit confirmation is spent). A far landing without explicit confirmation
 * never reports. */
export function admitInto(atom: number, guard: GuardState): boolean {
  const verdict = admitRelocation(atom, guard.lastAtom, guard.maxAtom, guard.allowJump, guard.mapped);
  if (!verdict.admit) return false;
  if (verdict.spendToken) guard.allowJump = false;
  guard.lastAtom = atom;
  guard.maxAtom = Math.max(guard.maxAtom, atom);
  return true;
}

/** What an admitted page reports: the "Finish book" offer's offset on the book's final page, and
 * the conservative position offset. Entering atom N proves only atoms 0..N-1 complete: even the
 * last visible page remains inside its atom, so claiming atom+1 here could unlock spoilers before
 * the next section. */
export function pageReport(atoms: Atom[], mode: string, atom: number, page: number, pages: number) {
  return {
    finalOffset: finalPageOffset(atoms, mode, atom, page, pages),
    offset: offsetForAtom(atoms, atom, page, pages),
  };
}
