/** The book page as the session drives it (reader-webview.md 4.3): the calls `ReaderSession` makes
 * on its page and nothing more. Two things implement it:
 *
 * - `ReaderEngine` (`engine.ts`), in the same page: the web (`createReaderCore`, `index.ts`). The
 *   engine and the session then share one `ReadingState` object, so the web's order of effects is
 *   the one it always had.
 * - `BridgedPage` (`host/bridgedPage.ts`), across the bridge protocol (`host/protocol.ts`): the
 *   mobile apps, whose page is the WebView host page (`host/page.ts`) running `ReaderEngine`.
 *
 * Types only. */
import type { HighlightMark } from "../../api";
import type { ReaderPreferences } from "../readerPreferenceState";
import type { FoliateModules, PageReporting } from "./engine";
import type { ResumeTarget } from "./placing";
import type { OpeningStage } from "./ports";

/** One open attempt's book on the page, as the session sees it. */
export interface OpenedPage {
  /** The book's spine section ids and each one's manifest atom (-1: none); empty on a page that
   * places the book itself (mobile). */
  sectionIds: string[];
  sectionAtom: number[];
  release(): void;
  updateHistory(): void;
}

export interface ReaderPagePort {
  begin(): OpenedPage;
  loadFoliate(): Promise<FoliateModules>;
  open(
    opened: OpenedPage,
    file: Blob,
    modules: FoliateModules,
    reporting: PageReporting,
    preferences: ReaderPreferences,
    onStage: (stage: OpeningStage) => void,
  ): Promise<boolean>;
  place(opened: OpenedPage, target: ResumeTarget): Promise<void>;
  ready(opened: OpenedPage): void;
  close(opened: OpenedPage, initializing: boolean): void;
  goTo(target: number | string): Promise<void> | undefined;
  /** Start over (review S5): the page forgets the jump guard's memory, takes the new reading pass
   * and shows the book's first page. The web's engine shares the session's state, so for it this
   * is `goTo(0)`; across the bridge it is the protocol's `resetPass`. */
  resetPass(epoch: number): Promise<void> | undefined;
  deselect(): void;
  addHighlight(mark: HighlightMark): Promise<unknown> | undefined;
  deleteHighlight(mark: HighlightMark): Promise<unknown> | undefined;
  applyPreferences(preferences: ReaderPreferences): void;
}
