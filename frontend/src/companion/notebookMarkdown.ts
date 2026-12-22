/** The Notebook as one Markdown file (ADR 0068): the book's title and author, then the reader's
 * highlights and notes in reading order under their chapters. Plain CommonMark, so any notes app
 * reads it. The web and the apps make the same file from the marks and chapters they already hold. */

export type NotebookMark = {
  kind: "highlight" | "annotation" | "bookmark"; id: string; created_at: string;
  anchor: { cfi: string; atom: number; quote?: { exact: string } };
  selected_text: string | null; body: string | null; highlight_id?: string | null;
};
export type NotebookChapter = { title: string; part_label: string; content_number?: number | null };

/** The day on the reader's own calendar. */
function day(at: Date): string {
  return [at.getFullYear(), at.getMonth() + 1, at.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
}

/** Words as they were written: nothing in them is formatting. `#tag` stays, as no heading; `#`s at
 * the end do not close one. */
function words(text: string): string {
  return text.trim()
    .replace(/[ \t\r\n]+/g, " ")
    .replace(/[\\`*_[\]<>~$|]|==|%%|&(?=#?\w+;)/g, "\\$&")
    .replace(/(^|\s)(#+)$/, "$1\\$2")
    .replace(/^(\d{1,9})([.)])(?=\s|$)/, "$1\\$2")
    .replace(/^(?:#{1,6}(?=\s|$)|[-+](?=[\s-]|$)|=)/, "\\$&");
}

/** One or more paragraphs with their line breaks, each line after `mark`. */
function lines(text: string, mark = ""): string {
  const written = text.trim().split(/\r\n?|[\n\u2028\u2029]/).map(words);
  return written.map((line, at) => line && written[at + 1] ? `${mark}${line}  ` : `${mark}${line}`.trimEnd()).join("\n");
}

function heading(chapter: NotebookChapter | undefined): string {
  const name = chapter?.title.trim() || (chapter?.content_number ? `Chapter ${chapter.content_number}` : "Other pages");
  return words([chapter?.part_label.trim(), name].filter(Boolean).join(" · "));
}

/** `chapters` is the book's manifest, in order; `compare` puts two places of one chapter (CFIs) in
 * the order of the text. */
export function notebookMarkdown(
  book: { title: string; author?: string | null; chapters: NotebookChapter[]; marks: NotebookMark[] },
  compare: (a: string, b: string) => number,
  now = new Date(),
): string {
  const marks = book.marks.filter((mark) => mark.kind !== "bookmark").sort((a, b) =>
    a.anchor.atom - b.anchor.atom || compare(a.anchor.cfi, b.anchor.cfi)
    || Date.parse(a.created_at) - Date.parse(b.created_at));
  // A note belongs under the highlight of its own words; any other quotes the words it is on.
  const highlights = marks.filter((mark) => mark.kind === "highlight");
  const under = new Map<NotebookMark, NotebookMark[]>();
  const passages = marks.filter((mark) => {
    const home = mark.kind === "annotation" && highlights.find((highlight) =>
      highlight.id === mark.highlight_id || highlight.anchor.cfi === mark.anchor.cfi);
    if (home) under.set(home, [...(under.get(home) ?? []), mark]);
    return !home;
  });

  const out = [`# ${words(book.title)}`];
  if (book.author?.trim()) out.push(`by ${words(book.author)}`);
  out.push(`Highlights and notes from Mothli, exported ${day(now)}.`);
  let chapter: number | null = null;
  for (const passage of passages) {
    if (passage.anchor.atom !== chapter) {
      chapter = passage.anchor.atom;
      out.push(`## ${heading(book.chapters[chapter - 1])}`);
    }
    const quote = passage.selected_text ?? passage.anchor.quote?.exact;
    if (quote) out.push(lines(quote, "> "));
    const dated = [passage, ...(under.get(passage) ?? [])];
    dated.forEach((mark, at) => {
      if (mark.body) out.push(lines(mark.body));
      // One date for what was written on one day.
      const made = day(new Date(mark.created_at));
      if (!dated[at + 1] || day(new Date(dated[at + 1].created_at)) !== made) out.push(made);
    });
  }
  return `${out.join("\n\n")}\n`;
}
