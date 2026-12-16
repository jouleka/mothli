import { type FormEvent, useEffect, useRef, useState } from "react";
import type { Atom } from "../api";
import { Icon } from "../ui/Icon";
import { Button } from "../ui/Button";
import { useReaderPopover } from "../ui/useReaderPopover";
import { chapterNumber } from "./chapterPlace";
import {
  type ReaderSearchResult,
  type ReaderTocItem,
  safeTocLabel,
  tocContainsAtom,
} from "./readerNavigation";

type SearchState = "idle" | "searching" | "done" | "error";

function TocBranch({
  items,
  atoms,
  currentAtom,
  onNavigate,
  readShare,
  onMarkRead,
}: {
  items: ReaderTocItem[];
  atoms: Atom[];
  currentAtom: number;
  onNavigate: (item: ReaderTocItem) => void;
  readShare?: Record<number, number>;
  onMarkRead?: (atom: number, read: boolean) => void;
}) {
  return (
    <ul>
      {items.map((item) => {
        const current = item.atom === currentAtom;
        const containsCurrent = !current && tocContainsAtom(item, currentAtom);
        // The server only releases titles up to the chapter being read; later ones arrive blank.
        const unreached = item.atom != null && atoms[item.atom] != null && !atoms[item.atom].title && item.atom > currentAtom;
        // With the read map: what Mothli counts as read is the reader's to see and to correct.
        const share = item.atom != null ? readShare?.[item.atom] ?? 0 : 0;
        const read = share >= 0.999;
        return (
          <li key={item.id} data-current-branch={containsCurrent || undefined}>
            {item.href ? (
              <button
                type="button"
                className={unreached ? "plain toc-link toc-link--unreached" : "plain toc-link"}
                aria-current={current ? "location" : undefined}
                onClick={() => onNavigate(item)}
              >
                {safeTocLabel(item, atoms)}
              </button>
            ) : (
              <span className="toc-group">{safeTocLabel(item, atoms)}</span>
            )}
            {/* No "read" label for a piece in no chapter (a cover, Project Gutenberg's own page). */}
            {item.href && item.atom != null && onMarkRead && chapterNumber(atoms, item.atom) != null && (
              <button
                type="button"
                className="plain toc-read"
                aria-pressed={read}
                aria-label={`I’ve read ${safeTocLabel(item, atoms)}`}
                onClick={() => onMarkRead(item.atom as number, !read)}
              >
                {read ? "read" : share > 0 ? "part read" : "not read"}
              </button>
            )}
            {item.children.length > 0 && (
              <TocBranch
                items={item.children}
                atoms={atoms}
                currentAtom={currentAtom}
                onNavigate={onNavigate}
                readShare={readShare}
                onMarkRead={onMarkRead}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function ReaderNavigation({
  toc,
  atoms,
  currentAtom,
  canGoBack,
  canGoForward,
  searchableChapters,
  searchScope,
  searchUnavailable,
  onSearchOpen,
  onBack,
  onForward,
  onNavigate,
  onSearch,
  onSearchNavigate,
  readShare,
  onMarkRead,
}: {
  /** With the read map: the share of each chapter read (by 0-based chapter index). */
  readShare?: Record<number, number>;
  onMarkRead?: (atom: number, read: boolean) => void;
  toc: ReaderTocItem[];
  atoms: Atom[];
  currentAtom: number;
  canGoBack: boolean;
  canGoForward: boolean;
  searchableChapters: number;
  searchScope?: string;
  searchUnavailable?: boolean;
  onSearchOpen?: () => void;
  onBack: () => void;
  onForward: () => void;
  onNavigate: (item: ReaderTocItem) => void;
  onSearch: (query: string) => Promise<ReaderSearchResult[]>;
  onSearchNavigate: (result: ReaderSearchResult) => void;
}) {
  const { open, closing, id, triggerRef, panelRef, toggle, close } =
    useReaderPopover();
  const [query, setQuery] = useState("");
  // Even a late response from an earlier reading pass must never render for one frame.
  const scope = JSON.stringify([searchScope, searchableChapters]);
  const [search, setSearch] = useState<{ scope: string; state: SearchState; results?: ReaderSearchResult[] }>();
  const searchState = search?.scope === scope ? search.state : "idle";
  const results = search?.scope === scope ? search.results ?? [] : [];
  const [view, setView] = useState<"contents" | "search">("contents");
  const searchRequest = useRef(0);

  useEffect(
    () => () => {
      searchRequest.current += 1;
    },
    [scope],
  );

  useEffect(() => setSearch(undefined), [scope]);
  useEffect(() => {
    if (open && view === "search") onSearchOpen?.();
  }, [open, view, onSearchOpen]);

  // Open a long contents list at the reader's place without moving keyboard focus.
  useEffect(() => {
    if (open && view === "contents") {
      panelRef.current?.querySelector('[aria-current="location"]')?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open, view, panelRef, toc]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const value = query.trim();
    if (value.length < 2 || searchableChapters < 1) return;
    const request = ++searchRequest.current;
    setSearch({ scope, state: "searching" });
    try {
      const found = await onSearch(value);
      if (request !== searchRequest.current) return;
      setSearch({ scope, state: "done", results: found.filter(hit => hit.atom >= 0 && hit.atom < searchableChapters) });
    } catch {
      if (request !== searchRequest.current) return;
      setSearch({ scope, state: "error" });
    }
  };

  return (
    <div className="reader-navigation">
      <button
        ref={triggerRef}
        type="button"
        className="plain reader-tool navigation-trigger"
        title="Contents"
        aria-label="contents"
        aria-expanded={open && !closing}
        aria-controls={id}
        onClick={toggle}
      >
        <Icon name="list" />
        <span>Contents</span>
      </button>
      {open && (
        <section
          id={id}
          className="reader-popover navigation-panel"
          data-closing={closing || undefined}
          aria-hidden={closing || undefined}
          role="region"
          aria-label="Book navigation"
          tabIndex={-1}
          ref={panelRef}
        >
          <div className="reader-panel-heading navigation-heading">
            <h2>Book navigation</h2>
            <Button
              variant="ghost"
              className="icon-button"
              aria-label="Close book navigation"
              onClick={() => close()}
            >
              <Icon name="close" />
            </Button>
          </div>
          <div className="history-controls" aria-label="Navigation history">
            <Button
              variant="ghost"
              icon="arrowLeft"
              disabled={!canGoBack}
              onClick={onBack}
            >
              back
            </Button>
            <Button
              variant="ghost"
              disabled={!canGoForward}
              onClick={onForward}
            >
              <span>forward</span> <Icon name="arrowRight" size={16} />
            </Button>
          </div>
          <div
            className="navigation-views"
            role="tablist"
            aria-label="Navigate your book"
            onKeyDown={(event) => {
              if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
              event.preventDefault();
              const next = event.key === "Home" ? "contents" : event.key === "End" ? "search" : view === "contents" ? "search" : "contents";
              setView(next);
              event.currentTarget.querySelector<HTMLButtonElement>(`[data-view="${next}"]`)?.focus();
            }}
          >
            {(["contents", "search"] as const).map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                id={`${id}-${item}-tab`}
                data-view={item}
                aria-controls={`${id}-${item}-panel`}
                aria-selected={view === item}
                tabIndex={view === item ? 0 : -1}
                onClick={() => setView(item)}
              >
                <Icon name={item === "contents" ? "list" : "search"} size={16} />
                {item === "contents" ? "Contents" : "Search pages"}
              </button>
            ))}
          </div>
          <div role="tabpanel" id={`${id}-search-panel`} aria-labelledby={`${id}-search-tab`} hidden={view !== "search"}>
          <form
            className="book-search"
            role="search"
            onSubmit={(event) => void submit(event)}
          >
            <label htmlFor={`${id}-query`}>Find in pages you have read</label>
            <div>
              <input
                id={`${id}-query`}
                type="search"
                value={query}
                minLength={2}
                maxLength={200}
                placeholder="Search completed chapters"
                disabled={searchableChapters < 1}
                onChange={(event) => {
                  searchRequest.current += 1;
                  setQuery(event.currentTarget.value);
                  setSearch(undefined);
                }}
              />
              <Button
                type="submit"
                variant="primary"
                icon="search"
                disabled={
                  query.trim().length < 2 ||
                  searchableChapters < 1 ||
                  searchState === "searching"
                }
              >
                find
              </Button>
            </div>
          </form>
          <p className="navigation-status" role="status" aria-live="polite">
            {searchUnavailable ? "Search is temporarily unavailable." : searchableChapters < 1
              ? "Search becomes available after you finish a chapter."
              : searchState === "searching"
                ? "Searching the pages you have read…"
                : searchState === "error"
                  ? "Search is temporarily unavailable."
                  : searchState === "done"
                    ? `${results.length} result${results.length === 1 ? "" : "s"}.`
                    : ""}
          </p>
          {results.length > 0 && (
            <ol className="book-search-results" aria-label="Search results">
              {results.map((result) => (
                <li key={result.cfi}>
                  <button
                    type="button"
                    className="plain"
                    onClick={() => {
                      onSearchNavigate(result);
                      close();
                    }}
                  >
                    <span>
                      {atoms[result.atom]?.title ||
                        (chapterNumber(atoms, result.atom) == null
                          ? "Section"
                          : `Chapter ${chapterNumber(atoms, result.atom)}`)}
                    </span>
                    <q>
                      {result.excerpt.pre}
                      <mark>{result.excerpt.match}</mark>
                      {result.excerpt.post}
                    </q>
                  </button>
                </li>
              ))}
            </ol>
          )}
          </div>
          <div role="tabpanel" id={`${id}-contents-panel`} aria-labelledby={`${id}-contents-tab`} hidden={view !== "contents"}>
          <nav className="reader-toc" aria-label="Table of contents">
            {toc.length > 0 ? (
              <TocBranch
                items={toc}
                atoms={atoms}
                currentAtom={currentAtom}
                onNavigate={(item) => {
                  onNavigate(item);
                  close();
                }}
                readShare={readShare}
                onMarkRead={onMarkRead}
              />
            ) : (
              <p className="quiet">This book has no table of contents.</p>
            )}
          </nav>
          {atoms.some((atom, index) => index > currentAtom && !atom.title) && (
            <p className="toc-hidden-note m-hand">Titles ahead stay hidden until you reach them.</p>
          )}
          </div>
        </section>
      )}
    </div>
  );
}
