/** What a relocation does on the host side (reader-webview.md 3.6): the reporters, the reader's
 * place on screen and "where you stopped", from the plain data the page computed
 * (`Relocation`, `host/protocol.ts`).
 *
 * Host-side half: no DOM. The web runs it in the engine's relocate handler, in the same turn
 * (`engine.ts`), so its order of effects is exactly the one it had in `ReaderPage.tsx:1128-1211`;
 * the mobile app runs it from the page's `relocate` events in `seq` order (`host/bridgedPage.ts`).
 * Same function, same order, so the request list is the same (7.4 suite 2). */
import { saveLastPassage } from "../lastPassage";
import type { ReadAnchor } from "../../api";
import type { Relocation } from "../host/protocol";
import type { PageReporting } from "./engine";
import type { AnchorSource, KeyValueStore, ReaderUi } from "./ports";

/** The page anchors of the last admitted page: answered at once by the web's engine, later by the
 * mobile page (`AnchorSource`). */
export type PageAnchors = (edge: "start" | "end") => ReadAnchor | null;

/** One open's targets for its relocations. `displayedCfi` is the open's memory of the CFI on
 * screen (a name card closes when it changes). */
export type RelocationEffects = {
  reporting: PageReporting;
  ui: Pick<ReaderUi, "setFinishCandidate" | "setNameCard" | "setCurrentAtom" | "setCurrentAnchor" | "setMinutesLeft">;
  store: KeyValueStore;
  /** Whether a reading-pass change is being decided, read when the effect runs. */
  paused(): boolean;
  /** The reading pass (`position_epoch`) the session is in, read when the effect runs. */
  epoch(): number;
  /** `shown`: the last relocation applied and everything it was applied with (`appliedKey`), to
   * tell the same page announced again with nothing else changed. A new open starts a new one;
   * the host's `place` starts one for every page it opens the book in (a restore included). */
  displayed: { cfi: string | null; shown?: string };
};

/** A relocation as it was applied: the whole relocation (its place, geometry, admission, report,
 * anchors and their reading pass, text) with the session's reading pass, whether reporting is
 * paused, who is signed in and the book. Equal only when the page is announced again and nothing
 * else changed: a new pass, a held jump allowed, a new layout (a preference change: the place is
 * then sent again, as before), a page in between or another reader all make it differ. */
function appliedKey(r: Relocation, fx: RelocationEffects): string {
  return JSON.stringify([fx.epoch(), fx.paused(), fx.reporting.owner(), fx.reporting.bookId, r]);
}

/** Run one relocation's effects, in the web's order (`ReaderPage.tsx:1130-1210`). */
export function applyRelocation(r: Relocation, anchors: PageAnchors | AnchorSource | null, fx: RelocationEffects): void {
  const { reporting, ui } = fx;
  // The page on screen announced again with nothing else changed (foliate's snap at the end of a
  // touch): the reader has not left it. Nothing is left, counted or sent again, so the page is not
  // reported read and then, at the next turn, skimmed; nor its place sent twice. Anything else that
  // changed (`appliedKey`) applies the relocation as before.
  const shown = appliedKey(r, fx);
  if (r.cfi !== null && !r.blank && shown === fx.displayed.shown) return;
  fx.displayed.shown = shown;
  reporting.pagesRead.leave(); // the page that was on screen is gone, however the reader left it
  ui.setFinishCandidate(null);
  // On touchend the paginator snaps to its current page and can announce the very same position
  // again after the character card has opened.
  if (r.cfi !== fx.displayed.cfi) ui.setNameCard(null);
  fx.displayed.cfi = r.cfi;
  reporting.setBlank?.(r.blank);
  // A blank page while a section loads is not a place: nothing reported, anchored or counted.
  if (r.blank) return;
  const a = r.admitted;
  // Not admitted: front matter, a far landing without confirmation, or no place at all. Nothing is
  // reported, anchored or remembered.
  if (!a) return;
  ui.setCurrentAtom(a.atom);
  ui.setCurrentAnchor(a.currentAnchor);
  ui.setMinutesLeft(a.minutesLeft);
  if (a.lastPassageText != null)
    saveLastPassage(reporting.owner(), reporting.bookId, a.lastPassageText, undefined, fx.store);
  if (a.page) {
    // `PageReporting.setAnchors` is typed for the web's synchronous source; the session takes any
    // `AnchorSource` (`ports.ts`), which the mobile page's answers later.
    reporting.setAnchors(anchors as PageAnchors | null);
    if (a.page.start) reporting.readReporter.schedule(a.page.start);
    reporting.pagesRead.show(a.page.start, a.page.end, a.page.words, r.geometry);
  }
  if (a.finishCandidate && !fx.paused()) ui.setFinishCandidate(a.finishCandidate);
  if (a.report) reporting.report(a.report.cfi, a.report.offset, a.report.completedChapter, r.geometry);
}
