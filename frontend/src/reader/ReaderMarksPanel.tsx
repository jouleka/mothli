import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type {
  HighlightMark,
  ReaderMark,
  ReaderMarkAnchor,
  SelectionAction,
} from "../api";
import { api, type BookTurn } from "../api";
import { useMoreRows } from "../ui/useMoreRows";
import { checkedSavedReply, indexPassageTurns } from "../companion/checks";
import { AnswerPassages } from "./AnswerPassages";
import { NotebookExport } from "./NotebookExport";
import type { SceneLookup } from "./LastScene";
import { Icon } from "../ui/Icon";
import type { Copy } from "../ui/useCopy";
import { Moth } from "../ui/Moth";
import { Button } from "../ui/Button";
import { useReaderPopover } from "../ui/useReaderPopover";
import type { SavedCompanionReply } from "./companionNotes";
import "./notebook.css";

export type ReaderSelection = { anchor: ReaderMarkAnchor; text: string };

export function ReaderMarks({
  marks,
  selection,
  lookup,
  currentAnchor,
  exportUrl,
  getMarkdown,
  bookFile,
  status,
  onHighlight,
  onAssist,
  onAnnotate,
  onBookmark,
  onNavigate,
  onDelete,
  onClearSelection,
  onTalkAboutSelection,
  savedReplies = [], sourceBook, sceneLookup,
  keptBackReplies = 0, hasPriorPassages = false,
  onNavigateReply,
  onDeleteReply,
  openRequest = 0,
  openTo = "all",
  chapterName,
  onSourceJump,
}: {
  marks: ReaderMark[];
  selection: ReaderSelection | null;
  /** What the picked text means, or whom it names (`SelectionLookup`). */
  lookup?: ReactNode;
  currentAnchor: ReaderMarkAnchor | null;
  exportUrl: string;
  getMarkdown: () => Promise<Copy>;
  /** Hosted mode: the book's own file, to save (local mode keeps it in Mothli's folder). */
  bookFile?: { url: string; name: string };
  status: string;
  onHighlight: (color: HighlightMark["color"]) => void;
  /** Mothli's help with the picked passage. Left out where the server has none: then "Talk to
   * Mothli" and the passage tools are not offered with a selection. */
  onAssist?: (action: SelectionAction) => void;
  onAnnotate: (body: string) => void;
  onBookmark: (label: string) => void;
  onNavigate: (mark: ReaderMark) => void;
  onDelete: (mark: ReaderMark) => void;
  onClearSelection: () => void;
  onTalkAboutSelection?: () => void;
  savedReplies?: (SavedCompanionReply & { filedPass?: string })[];
  sourceBook?: string;
  sceneLookup?: SceneLookup;
  /** Saved replies not shown because the pages they were written from no longer count as read. */
  keptBackReplies?: number;
  hasPriorPassages?: boolean;
  onNavigateReply?: (reply: SavedCompanionReply) => void;
  onDeleteReply?: (id: string, filedPass?: string) => void;
  openRequest?: number;
  /** The part of the Notebook an open request shows. */
  openTo?: "all" | "mothli" | "resume";
  /** The book's own chapter name for a piece ("Chapter 2"), as the footer counts them. */
  chapterName?: (ordinal: number) => string | null;
  onSourceJump?: () => void;
}) {
  const { open, closing, id, triggerRef, panelRef, toggle, close } =
    useReaderPopover();
  const [note, setNote] = useState("");
  const [label, setLabel] = useState("");
  const [selectionTool, setSelectionTool] = useState<"highlight" | "note" | "understand" | null>(null);
  const [filter, setFilter] = useState<"all" | "mothli" | ReaderMark["kind"]>("all");
  const [query, setQuery] = useState("");
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const busy = /^(saving|deleting)\b/.test(status);
  const needle = query.trim().toLocaleLowerCase();
  const visibleMarks = useMemo(() => !open || filter === "mothli" ? [] : marks.filter(mark =>
    (filter === "all" || mark.kind === filter) &&
    (!needle || `${mark.selected_text ?? ""} ${mark.body ?? ""} ${mark.label ?? ""}`.toLocaleLowerCase().includes(needle)),
  ).sort((a, b) => a.anchor.atom - b.anchor.atom), [marks, open, filter, needle]);

  // A local chapter percentage cannot validate a partial page, an intervening gap or a pass.
  const [verified, setVerified] = useState<{ scope: string; turns: BookTurn[]; failed?: boolean }>();
  const [retry, setRetry] = useState(0);
  const ids = useMemo(() => open
    ? JSON.stringify([...new Set(savedReplies.flatMap(reply => reply.passageIds ?? []))]) : "[]", [open, savedReplies]);
  const check = open && ids !== "[]" && sourceBook && sceneLookup && !document.hidden
    ? JSON.stringify([sourceBook, sceneLookup.scope, ids, retry]) : "";
  useEffect(() => {
    setVerified(undefined);
    if (!check || !sourceBook) return;
    const controller = new AbortController();
    void api.savedAnswers(sourceBook, JSON.parse(ids), controller.signal).then(turns => {
      if (!controller.signal.aborted) setVerified({ scope: check, turns });
    }).catch(() => {
      if (!controller.signal.aborted) setVerified({ scope: check, turns: [], failed: true });
    });
    return () => controller.abort();
  }, [check, sourceBook, ids]);
  const checked = useMemo(() => {
    if (!open) return [];
    const index = indexPassageTurns(check && verified?.scope === check ? verified.turns : []);
    return savedReplies.flatMap(reply => {
      const first = reply.passageIds?.[0];
      return checkedSavedReply(reply, (first && index.get(first)) || [], sourceBook ?? "", sceneLookup?.earlier?.book) ?? [];
    });
  }, [open, savedReplies, verified, check, sourceBook, sceneLookup?.earlier]);
  const visibleReplies = needle ? checked.filter(reply =>
    `${reply.question} ${reply.body}`.toLocaleLowerCase().includes(needle)) : checked;
  const rowScope = JSON.stringify([sourceBook, filter, needle]);
  const pages = useMoreRows(rowScope, visibleMarks.length, "entries");
  const replies = useMoreRows(rowScope, visibleReplies.length, "replies");
  // Never an empty list with no word why: say how many wait for their pages to be read again.
  const keptBackLine = hasPriorPassages
    ? "Replies with passages from an earlier reading stay hidden."
    : keptBackReplies < 1 ? ""
    : savedReplies.length
      ? `${keptBackReplies === 1 ? "1 more is" : `${keptBackReplies} more are`} kept back until you’ve read those pages again.`
      : `${keptBackReplies === 1 ? "1 saved reply is" : `${keptBackReplies} saved replies are`} kept back until you’ve read those pages again.`;

  useEffect(() => {
    if (openRequest > 0 && openTo !== "resume") {
      setQuery("");
      setFilter(openTo);
    }
    if (openRequest > 0 && (!open || closing)) toggle();
    // Only an explicit source-return request reopens the retained notebook view.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openRequest]);

  // A failed save keeps its passage and draft. Only a new passage or a cleared
  // selection starts a new draft; opening another tool does not discard it.
  useEffect(() => {
    setSelectionTool(null);
    setNote("");
  }, [selection?.anchor.cfi, selection?.text]);
  useEffect(() => {
    if (selectionTool === "note") noteRef.current?.focus();
  }, [selectionTool]);
  useEffect(() => {
    if (status === "bookmark saved" || status === "bookmark queued for sync")
      setLabel("");
  }, [status]);
  const saveNote = (event: FormEvent) => {
    event.preventDefault();
    if (!note.trim()) return;
    onAnnotate(note.trim());
  };
  const saveBookmark = (event: FormEvent) => {
    event.preventDefault();
    if (!currentAnchor) return;
    onBookmark(label.trim());
  };

  return (
    <div className="reader-marks">
      <button
        ref={triggerRef}
        type="button"
        className="plain reader-tool marks-trigger"
        title="Notebook"
        aria-label="Notebook"
        aria-expanded={open && !closing}
        aria-controls={id}
        onClick={toggle}
      >
        <Icon name="bookmark" />
        <span>Notebook</span>
      </button>
      {selection && (
        <section className="selection-actions" aria-label="Selection actions">
          <div className="selection-context">
            <q>{selection.text}</q>
            <Button
              variant="ghost"
              className="selection-dismiss icon-button"
              aria-label="Dismiss selected passage"
              disabled={busy}
              onClick={onClearSelection}
            ><Icon name="close" size={16} /></Button>
          </div>
          {lookup}
          <div className="selection-tool-picker" role="group" aria-label="Work with selected text">
            <Button
              variant="ghost"
              aria-expanded={selectionTool === "highlight"}
              aria-controls={`${id}-highlight`}
              disabled={busy}
              onClick={() => setSelectionTool(selectionTool === "highlight" ? null : "highlight")}
            ><span className="selection-highlight-icon" aria-hidden="true">H</span>Highlight</Button>
            <Button
              variant="ghost"
              icon="list"
              aria-expanded={selectionTool === "note"}
              aria-controls={`${id}-note-editor`}
              disabled={busy}
              onClick={() => setSelectionTool(selectionTool === "note" ? null : "note")}
            >Note</Button>
            {onAssist && <>
              <Button variant="ghost" icon="sparkle" disabled={busy}
                onClick={() => onTalkAboutSelection ? onTalkAboutSelection() : onAssist("explain")}
              >Talk to Mothli</Button>
              <Button variant="ghost" className="icon-button" aria-label="More passage tools"
                aria-expanded={selectionTool === "understand"} aria-controls={`${id}-understand`}
                disabled={busy} onClick={() => setSelectionTool(selectionTool === "understand" ? null : "understand")}
              ><Icon name="more" /></Button>
            </>}
          </div>
          {onAssist && selectionTool === "understand" && <div id={`${id}-understand`} className="selection-ai-actions" aria-label="Passage tools">
            <Button disabled={busy} onClick={() => onAssist("define")}>Define</Button>
            <Button disabled={busy} onClick={() => onAssist("translate")}>Translate</Button>
          </div>}
          {selectionTool === "highlight" && <div
            id={`${id}-highlight`}
            className="selection-highlight-actions"
            aria-label="Highlight color"
          >

            {(["yellow", "green", "blue", "pink"] as const).map((color) => (
              <button
                key={color}
                type="button"
                disabled={busy}
                onClick={() => onHighlight(color)}
              >
                <span
                  className={`highlight-swatch ${color}`}
                  aria-hidden="true"
                />
                <span className="sr-only">{color} highlight</span>
              </button>
            ))}
          </div>}
          {selectionTool === "note" && <form id={`${id}-note-editor`} className="selection-note-editor" onSubmit={saveNote}>
            <label htmlFor={`${id}-note`}>Add a note</label>
            <p className="selection-note-help" id={`${id}-note-help`}>It goes in your Notebook, next to this passage.</p>
            <textarea
              ref={noteRef}
              id={`${id}-note`}
              value={note}
              maxLength={10000}
              rows={3}
              placeholder="A thought to keep…"
              aria-describedby={`${id}-note-help`}
              onChange={(event) => setNote(event.currentTarget.value)}
            />
            <Button
              type="submit"
              variant="primary"
              disabled={!note.trim() || busy}
            >
              Keep note
            </Button>
          </form>}
          {!open && (
            <p className="marks-status" role="status" aria-live="polite">
              {status}
            </p>
          )}
        </section>
      )}
      {open && (
        <section
          id={id}
          className="reader-popover marks-panel notebook-simple"
          data-closing={closing || undefined}
          aria-hidden={closing || undefined}
          aria-label="Highlights, notes, and bookmarks"
          tabIndex={-1}
          ref={panelRef}
        >
          <header className="reader-panel-heading">
            <div className="notebook-title"><Icon name="book" /><h2>Notebook</h2></div>
            <Button
              variant="ghost"
              className="icon-button"
              aria-label="Close notebook"
              onClick={() => close()}
            >
              <Icon name="close" />
            </Button>
          </header>
          <label className="notebook-search focus-field">
            <Icon name="search" size={17} />
            <input type="search" aria-label="Search your notebook" placeholder="Find something…" value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          <div className="notebook-filters" role="group" aria-label="Filter notebook">
            {([
              ["all", "All"], ["highlight", "Highlights"],
              ["annotation", "Notes"], ["bookmark", "Bookmarks"], ["mothli", "Mothli"],
            ] as const).map(([value, title]) => (
              <button
                key={value}
                type="button"
                aria-pressed={filter === value}
                onClick={() => setFilter(value)}
              >{title}</button>
            ))}
          </div>
          {filter !== "mothli" && <form className="bookmark-form" onSubmit={saveBookmark}>
            <label className="sr-only" htmlFor={`${id}-label`}>Bookmark label</label>
            <div>
              <input
                id={`${id}-label`}
                value={label}
                maxLength={500}
                placeholder="Label (optional)"
                onChange={(event) => setLabel(event.currentTarget.value)}
              />
              <Button
                type="submit"
                variant="primary"
                disabled={!currentAnchor || busy}
              >
                <Icon name="bookmark" size={16} /> Keep page
              </Button>
            </div>
          </form>}
          <p className="marks-status" role="status" aria-live="polite">
            {status}
          </p>
          {filter !== "mothli" && <section className="notebook-section" aria-label="Your notes and passages">
            {filter === "all" && visibleMarks.length > 0 && <h3>Your pages</h3>}
            {visibleMarks.length ? <ol className="marks-list">
              {visibleMarks.slice(0, pages.limit).map(mark => {
                const chapter = chapterName?.(mark.anchor.atom);
                return <li key={`${mark.kind}-${mark.id}`} data-mark-kind={mark.kind} data-mark-color={mark.kind === "highlight" ? mark.color : undefined}>
                <button type="button" className="plain mark-location" onClick={() => { onSourceJump?.(); onNavigate(mark); close(); }}>
                  <span className="notebook-mark-meta"><Icon name={mark.kind === "bookmark" ? "bookmark" : mark.kind === "annotation" ? "list" : "book"} size={14} />
                    <span>{mark.kind === "annotation" ? "Note" : mark.kind === "highlight" ? "Highlight" : "Bookmark"}{chapter ? ` · ${chapter}` : ""}</span>
                    {mark.pending && <span title="Waiting to sync"><Icon name="cloud" size={14} /><span className="sr-only">Queued for sync</span></span>}
                  </span>
                  <span>{mark.kind === "highlight" ? mark.selected_text : mark.kind === "annotation" ? mark.body : mark.label || "Bookmarked page"}</span>
                </button>
                <Button variant="ghost" className="mark-delete icon-button" aria-label={`Delete ${mark.kind}`} disabled={busy} onClick={() => onDelete(mark)}><Icon name="close" size={15} /></Button>
              </li>;
              })}
            </ol> : (filter !== "all" || (!visibleReplies.length && !keptBackLine && checked.length === savedReplies.length)) && <div className="notebook-empty"><Icon name="book" size={30} /><p>{query.trim() ? "Nothing found." : "Pick any words in the book to highlight them or add a note. They’ll wait for you here."}</p></div>}
            {pages.more}
          </section>}
          {(filter === "all" || filter === "mothli") && <section className="notebook-section notebook-mothli-keeps" aria-label="Saved from Mothli">
            {(visibleReplies.length > 0 || filter === "mothli" || keptBackLine) && <h3><Icon name="sparkle" size={15} /> From Mothli</h3>}
            {visibleReplies.length ? <ol className="marks-list">
              {visibleReplies.slice(0, replies.limit).map(reply => <li key={JSON.stringify([reply.filedPass, reply.id])}>
                <div className="notebook-saved-reply"><span className="notebook-reply-question">{reply.question}</span><p>{reply.body}</p>
                  {reply.passages && sourceBook && <AnswerPassages body={reply.body} passages={reply.passages}
                    bookId={sourceBook} lookup={sceneLookup} />}
                  {onNavigateReply && reply.citations.length > 0 && <Button variant="ghost" icon="book" onClick={() => { onSourceJump?.(); onNavigateReply(reply); close(); }}>Passage</Button>}
                </div>
                {onDeleteReply && <Button variant="ghost" className="mark-delete icon-button" aria-label="Delete saved reply" onClick={() => onDeleteReply(reply.id, reply.filedPass)}><Icon name="close" size={15} /></Button>}
              </li>)}
            </ol> : filter === "mothli" && !keptBackLine && checked.length === savedReplies.length && <div className="notebook-empty"><Icon name="sparkle" size={30} /><p>{query.trim() ? "Nothing found." : "Keep anything Mothli says with “Keep in Notebook”, and it lands here."}</p></div>}
            {replies.more}
            {savedReplies.length > checked.length && <p className="notebook-kept-back" role="status">
              {check && verified?.scope !== check ? "Checking your place…" : verified?.failed
                ? <>I couldn’t check your saved replies. <button className="plain" type="button" onClick={() => setRetry(n => n + 1)}>Retry</button></>
                : "Some replies need their original conversation and read pages."}
            </p>}
            {keptBackLine && <p className="notebook-kept-back">{keptBackLine}</p>}
          </section>}
          <NotebookExport jsonUrl={exportUrl} getMarkdown={getMarkdown} />
          {bookFile && (
            <a className="plain marks-export" href={bookFile.url} download={bookFile.name}>
              <Icon name="download" size={16} /> Download the book
            </a>
          )}
        </section>
      )}
      {!open && !selection && status && (
        <p className={`reader-feedback${KEPT[status] ? " reader-feedback--kept" : ""}`} role="status" aria-live="polite" key={status}>
          {KEPT[status] ? (
            <>
              <Moth size={22} />
              <span className="m-hand">{KEPT[status]}</span>
            </>
          ) : status}
        </p>
      )}
    </div>
  );
}

/** What Mothli says when something is kept, in place of the plain status. */
const KEPT: Record<string, string> = {
  "highlight saved": "Highlighted! It’s in your notebook.",
  "note saved": "Noted. I’ll keep that for you.",
  "bookmark saved": "Bookmarked. Your place is safe with me.",
  "highlight queued for sync": "Highlighted! I’ll sync it once you’re back online.",
  "note queued for sync": "Noted! I’ll sync it once you’re back online.",
  "bookmark queued for sync": "Bookmarked! I’ll sync it once you’re back online.",
  "offline changes synced": "All caught up! What you kept offline is in your notebook.",
};
