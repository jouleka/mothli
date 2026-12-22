/** The Notebook's "Export pages": one control, and the kinds of file it can make under it. */
import { useEffect, useId, useRef, useState } from "react";
import { api, type Atom, type ReaderMark } from "../api";
import { notebookMarkdown } from "../companion/notebookMarkdown";
import { Icon } from "../ui/Icon";
import { useCopy, type Copy } from "../ui/useCopy";
import { compare } from "../vendor/foliate-js/epubcfi.js";

const AUTHOR_WAIT_MS = 2_000;

/** Highlights and notes as Markdown (ADR 0068), made here from what the page holds, and named after
 * the book's own file. The author is asked for now, since the reader core does not keep it; without
 * an answer in a moment the file has none. */
export async function notebookFile(bookId: string, bookFile: string, book: { title: string; chapters: Atom[]; marks: ReaderMark[] }): Promise<Copy> {
  const author = await Promise.race([
    api.books().then((books) => books.find((held) => held.book_id === bookId)?.author, () => null),
    new Promise<null>((resolve) => window.setTimeout(() => resolve(null), AUTHOR_WAIT_MS)),
  ]);
  return {
    blob: new Blob([notebookMarkdown({ ...book, author }, compare)], { type: "text/markdown;charset=utf-8" }),
    name: bookFile.replace(/\.epub$/, " - notes.md"),
  };
}

export function NotebookExport({ jsonUrl, getMarkdown }: { jsonUrl: string; getMarkdown: () => Promise<Copy> }) {
  const [open, setOpen] = useState(false);
  const markdown = useCopy(getMarkdown);
  const id = useId();
  const kinds = useRef<HTMLDivElement>(null);
  // The control is the last thing in a panel that scrolls: what it opens or says would be out of sight.
  useEffect(() => {
    if (open) kinds.current?.scrollIntoView?.({ block: "nearest" });
  }, [open, markdown.line, markdown.problem]);
  return (
    <>
      <button type="button" className="plain marks-export" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <Icon name="download" size={16} /> Export pages
      </button>
      <div ref={kinds} id={id} className="notebook-export-kinds" role="group" aria-label="Export pages as" hidden={!open}>
        <button type="button" className="plain marks-export" aria-busy={markdown.making || undefined} onClick={() => void markdown.take()}>Markdown (.md)</button>
        <a className="plain marks-export" href={jsonUrl} download="mothli-notebook.json">Data file (.json)</a>
        <p className="marks-status" role="status">{markdown.line}</p>
        {markdown.problem && <p className="marks-status" role="alert">{markdown.problem}</p>}
      </div>
    </>
  );
}
