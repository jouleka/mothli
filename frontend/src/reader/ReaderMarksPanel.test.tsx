import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";
import { api, type ReaderMark } from "../api";
import { notebookFile } from "./NotebookExport";
import { ReaderMarks } from "./ReaderMarksPanel";
import { bookFileName } from "./ReaderPage";

const mark: ReaderMark = {
  id: "m",
  kind: "highlight",
  anchor: { cfi: "epubcfi(/6/2)", atom: 1 },
  color: "yellow",
  selected_text: "A <dangerous> passage",
  body: null,
  label: null,
  version: 1,
  created_at: "now",
  updated_at: "now",
};
const props = {
  chapterName: (ordinal: number) => `Chapter ${ordinal}`,
  marks: [mark],
  selection: null,
  currentAnchor: { cfi: "epubcfi(/6/2)", atom: 1 },
  exportUrl: "/export",
  getMarkdown: vi.fn(),
  status: "saved",
  onAssist: vi.fn(),
  onHighlight: vi.fn(),
  onAnnotate: vi.fn(),
  onBookmark: vi.fn(),
  onNavigate: vi.fn(),
  onDelete: vi.fn(),
  onClearSelection: vi.fn(),
};

describe("ReaderMarks", () => {
  test("finds saved words within the selected notebook filter", () => {
    render(<ReaderMarks {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search your notebook" }), { target: { value: "missing" } });
    expect(screen.queryByRole("button", { name: /highlight · chapter 1/i })).toBeNull();
    expect(screen.getByText("Nothing found.")).toBeTruthy();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search your notebook" }), { target: { value: "DANGEROUS" } });
    expect(screen.getByRole("button", { name: /highlight · chapter 1/i })).toBeTruthy();
  });
  test("selection actions preserve text, save a color and note, and pass axe", async () => {
    const onHighlight = vi.fn();
    const onAnnotate = vi.fn();
    const onAssist = vi.fn();
    const onTalkAboutSelection = vi.fn();
    const { container } = render(
      <ReaderMarks
        {...props}
        selection={{ anchor: mark.anchor, text: "A <dangerous> passage" }}
        onHighlight={onHighlight}
        onAnnotate={onAnnotate}
        onAssist={onAssist}
        onTalkAboutSelection={onTalkAboutSelection}
      />,
    );
    expect(screen.queryByRole("button", { name: /^explain$/i })).toBeNull();
    expect(screen.queryByRole("textbox", { name: /add a note/i })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^highlight$/i }));
    fireEvent.click(screen.getByRole("button", { name: /yellow highlight/i }));
    expect(onHighlight).toHaveBeenCalledWith("yellow");
    fireEvent.click(screen.getByRole("button", { name: /^talk to mothli$/i }));
    expect(onTalkAboutSelection).toHaveBeenCalledOnce();
    expect(onAssist).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /^note$/i }));
    fireEvent.change(screen.getByLabelText(/add a note/i), {
      target: { value: "Remember this." },
    });
    fireEvent.click(screen.getByRole("button", { name: /keep note/i }));
    expect(onAnnotate).toHaveBeenCalledWith("Remember this.");
    expect(container.querySelector("script")).toBeNull();
    expect(await axeAA(container)).toHaveNoViolations();
  });

  test("lists portable marks, navigates, exports, and restores focus on Escape", () => {
    const onNavigate = vi.fn();
    render(<ReaderMarks {...props} onNavigate={onNavigate} />);
    const opener = screen.getByRole("button", { name: /^notebook$/i });
    fireEvent.click(opener);
    expect(screen.queryByRole("link", { name: "Data file (.json)" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Export pages" }));
    const data = screen.getByRole("link", { name: "Data file (.json)" });
    expect([data.getAttribute("href"), data.getAttribute("download")]).toEqual(["/export", "mothli-notebook.json"]);
    fireEvent.click(
      screen.getByRole("button", { name: /highlight · chapter 1/i }),
    );
    expect(onNavigate).toHaveBeenCalledWith(mark);
    expect(
      screen.queryByRole("region", { name: /highlights, notes/i }),
    ).toBeNull();
    fireEvent.click(opener);
    fireEvent.keyDown(
      screen.getByRole("region", { name: /highlights, notes/i }),
      { key: "Escape" },
    );
    expect(opener).toBe(document.activeElement);
  });

  test("retains a note draft after a save failure and exposes its status beside the selection", () => {
    const selection = { anchor: mark.anchor, text: "A passage" };
    const { rerender } = render(
      <ReaderMarks {...props} status="" selection={selection} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /^note$/i }));
    const note = screen.getByRole("textbox", {
      name: /add a note/i,
    }) as HTMLTextAreaElement;
    fireEvent.change(note, { target: { value: "A note worth keeping" } });
    fireEvent.click(screen.getByRole("button", { name: /keep note/i }));
    rerender(
      <ReaderMarks
        {...props}
        selection={selection}
        status="note could not be saved"
      />,
    );
    expect(note.value).toBe("A note worth keeping");
    expect(screen.getByRole("status").textContent).toBe(
      "note could not be saved",
    );
  });

  test("keeps reader notes and saved Mothli replies distinct, with passage navigation", () => {
    const reply = {id: "reply", body: "A checked reply.", question: "Why?", citations: [{id:1, ordinal:1, chapter_key:"one", href:"one.xhtml", title:"One", excerpt:"A passage"}], asOfChapter: 1};
    const navigate = vi.fn();
    const sourceJump = vi.fn();
    const { rerender } = render(<ReaderMarks {...props} savedReplies={[reply]} onNavigateReply={navigate} onSourceJump={sourceJump} />);
    fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
    expect(screen.getByRole("region", { name: "Your notes and passages" }).textContent).toContain("A <dangerous> passage");
    expect(screen.getByRole("region", { name: "Saved from Mothli" }).textContent).toContain("A checked reply.");
    fireEvent.click(screen.getByRole("button", { name: "Passage" }));
    expect(navigate).toHaveBeenCalledWith(reply);
    expect(sourceJump).toHaveBeenCalledOnce();
    rerender(<ReaderMarks {...props} savedReplies={[reply]} onNavigateReply={navigate} openRequest={1} />);
    expect(screen.getByRole("region", { name: "Saved from Mothli" })).toBeTruthy();
  });
  // Catches: a hosted reader with no way to save a book's own file (their copy of their data
  // leaves the books out and sends them here); a link to a file local mode keeps in its folder.
  test("hosted: the notebook offers the book's own file; local: it does not", () => {
    const { rerender } = render(<ReaderMarks {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
    expect(screen.queryByRole("link", { name: "Download the book" })).toBeNull();
    rerender(<ReaderMarks {...props} bookFile={{ url: "/api/books/b1/epub", name: "The Lamp Book.epub" }} />);
    const link = screen.getByRole("link", { name: "Download the book" });
    expect(link.getAttribute("href")).toBe("/api/books/b1/epub");
    expect(link.getAttribute("download")).toBe("The Lamp Book.epub");
  });
  test("the Markdown is saved once and says so, without the author when the book list does not answer", async () => {
    vi.useFakeTimers();
    const files: Blob[] = [];
    const saved: string[] = [];
    vi.stubGlobal("URL", { ...URL, createObjectURL: (file: Blob) => `blob:${files.push(file)}`, revokeObjectURL: () => {} });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
    const books = vi.spyOn(api, "books").mockReturnValue(new Promise(() => {}));
    try {
      render(<ReaderMarks {...props} getMarkdown={() => notebookFile("b", bookFileName("The Lamp Book"), { title: "The Lamp Book", chapters: [], marks: [mark] })} />);
      fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
      fireEvent.click(screen.getByRole("button", { name: "Export pages" }));
      const markdown = screen.getByRole("button", { name: "Markdown (.md)" });
      fireEvent.click(markdown);
      fireEvent.click(markdown);
      expect(screen.getByText("Getting your copy ready…")).toBeTruthy();
      await act(() => vi.advanceTimersByTimeAsync(2_000));
      expect(screen.getByText("Done. Your copy is in your downloads.")).toBeTruthy();
      expect(saved).toEqual(["The Lamp Book - notes.md"]);
      books.mockResolvedValue([{ book_id: "b", author: "Ada Writer" }] as Awaited<ReturnType<typeof api.books>>);
      fireEvent.click(markdown);
      await act(() => vi.advanceTimersByTimeAsync(0));
      vi.useRealTimers();
      const texts = await Promise.all(files.map((file) => new Promise<string>((done) => {
        const reader = new FileReader();
        reader.onload = () => done(reader.result as string);
        reader.readAsText(file);
      })));
      expect(texts.map((text) => text.split("\n")[2])).toEqual([
        expect.stringMatching(/^Highlights and notes from Mothli/), "by Ada Writer"]);
    } finally {
      vi.useRealTimers();
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });
  test("a saved book is named after its title, safely", () => {
    expect(bookFileName("The Lamp Book")).toBe("The Lamp Book.epub");
    expect(bookFileName("What? A/B: \"C\"")).toBe("What A B C.epub");
    expect(bookFileName("   ")).toBe("book.epub");
  });
});

test("a past reading pass never promises that a revoked passage will reopen", () => {
  render(<ReaderMarks {...props} keptBackReplies={1} hasPriorPassages />);
  fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
  expect(screen.getByText(/from an earlier reading stay hidden/)).toBeTruthy();
  expect(screen.queryByText(/until you’ve read/)).toBeNull();
});

test("a fresh Notebook request clears a stale search, while Back preserves it", () => {
  const savedReplies = [{ id: "r", question: "Who?", body: "Mr Knightley", citations: [], asOfChapter: 1 }];
  const { rerender } = render(<ReaderMarks {...props} savedReplies={savedReplies} />);
  fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "no matches" } });
  rerender(<ReaderMarks {...props} savedReplies={savedReplies} openRequest={1} openTo="mothli" />);
  expect(screen.getByText("Mr Knightley")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "knight" } });
  fireEvent.click(screen.getByRole("button", { name: "Close notebook" }));
  rerender(<ReaderMarks {...props} savedReplies={savedReplies} openRequest={2} openTo="resume" />);
  expect(screen.getByDisplayValue("knight")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Mothli" }).getAttribute("aria-pressed")).toBe("true");
});

test("a long Notebook searches to the end without mounting every row or scanning closed marks", () => {
  const anchor = vi.fn(() => mark.anchor);
  const marks = Array.from({length: 100}, (_, i) => ({...mark, id: String(i),
    get anchor() { return anchor(); }, selected_text: i === 99 ? "Darcy" : "A passage"}));
  const { container } = render(<ReaderMarks {...props} marks={marks} />);
  expect(anchor).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
  expect(container.querySelectorAll(".mark-location")).toHaveLength(24);
  fireEvent.click(screen.getByRole("button", {name:/show more entries/i}));
  expect(document.activeElement).toBe(container.querySelectorAll(".mark-location")[24]);
  fireEvent.change(screen.getByRole("searchbox"), {target:{value:"darcy"}});
  expect(screen.getByText("Darcy")).toBeTruthy();
  expect(screen.queryByRole("button", {name:/show more entries/i})).toBeNull();
});

test("deleting a saved answer identifies its own reading pass even when local IDs repeat", () => {
  const reply = { id: "same", question: "Who?", body: "An answer", citations: [], asOfChapter: 1 };
  const onDeleteReply = vi.fn();
  render(<ReaderMarks {...props} savedReplies={[{...reply, filedPass:"0"}, {...reply, filedPass:"2"}]} onDeleteReply={onDeleteReply} />);
  fireEvent.click(screen.getByRole("button", { name: "Notebook" }));
  fireEvent.click(screen.getAllByRole("button", { name: "Delete saved reply" })[1]);
  expect(onDeleteReply).toHaveBeenCalledWith("same", "2");
});
