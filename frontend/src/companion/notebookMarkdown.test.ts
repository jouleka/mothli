import { expect, test } from "vitest";
import { notebookMarkdown, type NotebookMark } from "./notebookMarkdown";

const mark = (kind: NotebookMark["kind"], id: string, atom: number, place: number, on: number, words: string, body: string | null = null, highlight_id?: string): NotebookMark => ({
  kind, id, highlight_id, created_at: new Date(2026, 10, on, 12).toISOString(), body,
  anchor: { cfi: String(place), atom, quote: { exact: words } }, selected_text: kind === "highlight" ? words : null,
});

test("a Notebook is one file in reading order, each note under its passage, its words not formatting", () => {
  const file = notebookMarkdown({
    title: "C* & Co_ ##",
    author: "村上春樹",
    chapters: [
      { title: "", part_label: "" },
      { title: "The Start", part_label: "Volume I", content_number: 1 },
      { title: "", part_label: "", content_number: 2 },
    ],
    marks: [
      mark("highlight", "late", 3, 1, 9, "<b>Ночь</b> [[link]] costs $5 & &amp; more"),
      mark("annotation", "alone", 2, 20, 2, "just *these* words", "1. first\n# not a title\n\n- x\n---\n#tag == %%"),
      mark("highlight", "early", 2, 10, 3, "Early"),
      mark("annotation", "same-day", 2, 9, 3, "Early", "Under it", "early"),
      mark("annotation", "next-day", 2, 10, 4, "Early", "Later"),
      mark("bookmark", "page", 2, 5, 3, ""),
      mark("highlight", "cover", 1, 1, 3, "To my mother"),
    ],
  }, (a, b) => Number(a) - Number(b), new Date(2026, 11, 22, 12));
  expect(file).toBe(`# C\\* & Co\\_ \\##

by 村上春樹

Highlights and notes from Mothli, exported 2026-12-22.

## Other pages

> To my mother

2026-11-03

## Volume I · The Start

> Early

Under it

2026-11-03

Later

2026-11-04

> just \\*these\\* words

1\\. first${"  "}
\\# not a title

\\- x${"  "}
\\---${"  "}
#tag \\== \\%%

2026-11-02

## Chapter 2

> \\<b\\>Ночь\\</b\\> \\[\\[link\\]\\] costs \\$5 & \\&amp; more

2026-11-09
`);
});
