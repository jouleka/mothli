/** The Notebook's "Export pages": one control, and the kinds of file it can make under it. */
import { useEffect, useId, useRef, useState } from "react";
import { api, type Atom, type ReaderMark } from "../api";
import { notebookMarkdown } from "../companion/notebookMarkdown";
import { Icon } from "../ui/Icon";
import { saveFile } from "../ui/saveFile";
import { compare } from "../vendor/foliate-js/epubcfi.js";

/** Highlights and notes as Markdown (ADR 0068), made here from what the page holds. The author is
 * asked for now, since the reader core does not keep it; without an answer the file has none. */
export async function saveNotebook(bookId: string, name: string, book: { title: string; chapters: Atom[]; marks: ReaderMark[] }) {
  const author = await api.books()
    .then((books) => books.find((held) => held.book_id === bookId)?.author, () => null);
  saveFile(new Blob([notebookMarkdown({ ...book, author }, compare)], { type: "text/markdown;charset=utf-8" }), name);
}

export function NotebookExport({ jsonUrl, onMarkdown }: { jsonUrl: string; onMarkdown: () => void }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const kinds = useRef<HTMLDivElement>(null);
  // The control is the last thing in a panel that scrolls: its choices would open out of sight.
  useEffect(() => {
    if (open) kinds.current?.scrollIntoView?.({ block: "nearest" });
  }, [open]);
  return (
    <>
      <button type="button" className="plain marks-export" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <Icon name="download" size={16} /> Export pages
      </button>
      <div ref={kinds} id={id} className="notebook-export-kinds" role="group" aria-label="Export pages as" hidden={!open}>
        <button type="button" className="plain marks-export" onClick={onMarkdown}>Markdown (.md)</button>
        <a className="plain marks-export" href={jsonUrl} download="mothli-notebook.json">Data file (.json)</a>
      </div>
    </>
  );
}
