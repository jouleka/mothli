import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";
import { ApiError } from "../api";
import { firstNotes, noteFirst } from "../ui/firstSession";
import { ReadingHistory } from "./ReadingHistory";

const mocks = vi.hoisted(() => ({
  history: vi.fn(),
  historyEntry: vi.fn(),
  historyMarks: vi.fn(),
  uploadHistory: vi.fn(),
  forgetHistory: vi.fn(),
  addClassic: vi.fn(),
  importHistoryDatabases: vi.fn(),
  importReadwise: vi.fn(),
  importBook: vi.fn(),
  setHistoryBook: vi.fn(),
  historyGlimpse: vi.fn(),
  books: vi.fn(),
  exportLibrary: vi.fn(),
}));
vi.mock("../api", async (original) => ({ ...(await original<typeof import("../api")>()), api: mocks }));

const nothing = {
  books: 0,
  highlights: 0,
  with_highlights: 0,
  free: 0,
  by_status: { read: 0, reading: 0, want: 0, abandoned: 0 },
  matches: 0,
  entries: [],
};
const austen = {
  id: "1",
  title: "Pride and Prejudice",
  author: "Jane Austen",
  status: "read" as const,
  rating: 5,
  finished_on: "2021-05-03",
  added_on: "2021-04-01",
  classic_id: "1342",
  book_id: null,
  sources: ["goodreads", "kindle"],
  highlights: 1,
  has_review: true,
};
const hugo = {
  id: "2",
  title: "The Seven Husbands of Evelyn Hugo",
  author: "Taylor Jenkins Reid",
  status: "want" as const,
  rating: null,
  finished_on: null,
  added_on: "2023-08-01",
  classic_id: null,
  book_id: null,
  sources: ["goodreads"],
  highlights: 0,
  has_review: false,
};
// A card's accessible name: everything it shows, in order, with commas (the cover is hidden).
const AUSTEN_CARD = "Pride and Prejudice, Jane Austen, Read May 3, 2021, 5 out of 5 stars, 1 highlight, Free to read here";
const HUGO_CARD = "The Seven Husbands of Evelyn Hugo, Taylor Jenkins Reid, Want to read";
const full = {
  books: 2,
  highlights: 1,
  with_highlights: 1,
  free: 1,
  by_status: { read: 1, reading: 0, want: 1, abandoned: 0 },
  matches: 2,
  entries: [austen, hugo],
};
const detail = {
  ...austen,
  review: "Still the best.",
  isbn: "9780141439518",
  marks: [{ id: "0", text: "It is a truth universally acknowledged", note: "The famous opening", location: "Location 62-64", made_at: "2024-03-01T21:13:02", source: "kindle" }],
};

// Nothing is read in the browser: these only need to be files.
const GOODREADS = "Title,Author\nPride and Prejudice,Jane Austen\n";
const CLIPPINGS = "Pride and Prejudice (Austen, Jane)\r\n==========\r\n";
const counted = (source: string, books: number, highlights: number, added = { books, highlights }) => ({
  source, found: { books, highlights }, books_added: added.books, books_updated: 0, highlights_added: added.highlights, skipped: 0,
});
const refusal = (status: number, code: string, message: string) => new ApiError(message, status, code);

beforeEach(() => {
  mocks.historyMarks.mockReset().mockResolvedValue({ marks: [], next: null });
  mocks.history.mockReset().mockResolvedValue(nothing);
  mocks.historyEntry.mockReset().mockResolvedValue(detail);
  mocks.uploadHistory.mockReset().mockResolvedValue(counted("goodreads", 2, 0));
  mocks.forgetHistory.mockReset().mockResolvedValue(undefined);
  mocks.addClassic.mockReset();
  mocks.importHistoryDatabases.mockReset();
  mocks.importReadwise.mockReset();
  mocks.importBook.mockReset();
  mocks.setHistoryBook.mockReset().mockResolvedValue({});
  mocks.historyGlimpse.mockReset().mockResolvedValue({ mark: null });
  mocks.books.mockReset().mockResolvedValue([]);
});

/** The import part of the page, whose status line is not the one beside "Take my list with me". */
const importer = () => within(document.querySelector<HTMLElement>(".rh-desk")!);

describe("Your reading history", () => {
  test("starts by asking where you have been reading, and shows what to fetch from each app", async () => {
    const user = userEvent.setup();
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    expect(screen.getByRole("heading", { level: 1, name: "Your reading history" })).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "Where have you been reading?" })).toBeTruthy();
    expect(screen.getByText("Tell me where you’ve been reading.")).toBeTruthy();
    const apps = within(screen.getByRole("list", { name: "Reading apps" }));
    expect(apps.getAllByRole("button").map((button) => button.textContent)).toEqual([
      "GGoodreadsYour list, ratings, reviews",
      "KKindleHighlights and notes",
      "KKoboLibrary, progress, highlights",
      "AApple BooksLibrary, progress, highlights",
      "SStoryGraphYour list, ratings, reviews",
      "RReadwiseEvery highlight, in one go",
      "LLibbyHighlights and loans",
      "SSomewhere elseKOReader, Calibre, your own list",
    ]);
    // nothing is asked for until an app is picked; the drop zone is always there
    expect(screen.getByText("Drop your files here")).toBeTruthy();
    expect(screen.queryByRole("region", { name: /How to bring/ })).toBeNull();
    expect(screen.queryByLabelText("Your Readwise access token")).toBeNull();

    const kindle = apps.getByRole("button", { name: /Kindle/ });
    await user.click(kindle);
    expect(kindle.getAttribute("aria-pressed")).toBe("true");
    const how = within(screen.getByRole("region", { name: "How to bring your Kindle history" }));
    expect(how.getByRole("heading", { name: "On a Kindle e-reader" })).toBeTruthy();
    expect(how.getByRole("heading", { name: "In the Kindle app on a phone or tablet" })).toBeTruthy();
    expect(how.getByText(/My Clippings.txt/)).toBeTruthy();
    expect(screen.getByText("Drop your Kindle file here")).toBeTruthy();

    await user.click(apps.getByRole("button", { name: /Kobo/ }));
    expect(screen.getByText(/KoboReader.sqlite/)).toBeTruthy();
    expect(screen.queryByText(/My Clippings.txt/)).toBeNull();
    await user.click(apps.getByRole("button", { name: /Apple Books/ }));
    expect(screen.getByText(/Apple gives no way to do this from an iPhone or iPad/)).toBeTruthy();
    await user.click(apps.getByRole("button", { name: /Somewhere else/ }));
    expect(screen.getByText(/Google Play Books isn’t possible yet/)).toBeTruthy();
    expect(screen.getByText("Drop your file here")).toBeTruthy();

    expect(screen.getByText(/any book files you have without copy\s+protection \(EPUB, FB2, MOBI or AZW3\)/)).toBeTruthy();
    expect(screen.getByText(/usually copy-protected,\s+and those files can’t be opened here or anywhere else but their own app/)).toBeTruthy();
    expect(await axeAA(container)).toHaveNoViolations();
  });

  test("sends each export to the server, one after another, and says what each held or why not", async () => {
    const user = userEvent.setup({ applyAccept: false });
    let first!: (value: unknown) => void;
    mocks.uploadHistory
      .mockImplementationOnce(() => new Promise((resolve) => { first = resolve; }))
      .mockResolvedValueOnce(counted("kindle", 0, 1))
      .mockRejectedValueOnce(refusal(422, "unknown_format", "Mothli couldn’t tell which app this file came from."));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    const input = await screen.findByLabelText("Choose export files");
    const chosen = [
      new File([GOODREADS], "goodreads_library_export.csv", { type: "text/csv" }),
      new File([CLIPPINGS], "My Clippings.txt", { type: "text/plain" }),
      new File(["dear diary"], "diary.txt", { type: "text/plain" }),
    ];
    await user.upload(input, chosen);
    // nothing is read in the browser: each export waits for the import
    const files = within(await screen.findByRole("list", { name: "Chosen files" }));
    expect(files.getAllByText("Read when you import.")).toHaveLength(3);

    mocks.history.mockResolvedValue(full);
    await user.click(screen.getByRole("button", { name: "Import 3 files" }));
    // the second file waits for the first
    expect(mocks.uploadHistory).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Importing… 0 of 3" })).toBeTruthy();
    first(counted("goodreads", 2, 0));
    const outcome = await importer().findByRole("status");
    expect(outcome.textContent).toContain("Brought in 2 new books and 1 new highlight.");
    expect(outcome.textContent).toContain("1 book on your list is free to read here.");
    expect(mocks.uploadHistory.mock.calls.map((call) => call[0])).toEqual(chosen);
    const lines = within(screen.getByRole("list", { name: "Chosen files" }));
    expect(lines.getByText("Goodreads: 2 books")).toBeTruthy();
    expect(lines.getByText("Kindle: 1 highlight")).toBeTruthy();
    const refused = lines.getByText("Mothli couldn’t tell which app this file came from.").closest("li")!;
    expect(refused.getAttribute("data-bad")).toBe("true");
    expect(within(refused).getByText("diary.txt")).toBeTruthy();
    expect(lines.getByText("Goodreads: 2 books").closest("li")!.getAttribute("data-bad")).toBe("false");
    // nothing is left to import; the list appears beneath, and the outcome stays on screen
    expect(screen.queryByRole("button", { name: /^Import / })).toBeNull();
    expect(await screen.findByRole("button", { name: AUSTEN_CARD })).toBeTruthy();
    expect(importer().getByRole("status")).toBeTruthy();
  });

  test("an import that stops part-way says so and that it is safe to run again", async () => {
    const user = userEvent.setup({ applyAccept: false });
    noteFirst("began");
    mocks.uploadHistory.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.upload(await screen.findByLabelText("Choose export files"), new File([GOODREADS], "g.csv"));
    await user.click(await screen.findByRole("button", { name: "Import 1 file" }));
    expect((await screen.findByRole("alert")).textContent).toContain("you can run it again safely");
    // Nothing came in: "Bring in your Goodreads list" is not ticked on Home, until it does.
    expect(firstNotes().has("done:list")).toBe(false);
    mocks.uploadHistory.mockResolvedValue(counted("goodreads", 2, 0));
    await user.click(screen.getByRole("button", { name: "Import 1 file" }));
    await waitFor(() => expect(firstNotes().has("done:list")).toBe(true));
  });

  // Catches: a refusal about the server (busy, too many imports) treated as one about the file,
  // or the rest of the files sent on regardless.
  test("a refusal that is not about the file stops the import with the server's line", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mocks.uploadHistory.mockRejectedValueOnce(
      refusal(429, "too_many_imports", "You’ve brought in a lot of files in the last hour. Please try again a little later."),
    );
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted />);
    await user.upload(await screen.findByLabelText("Choose export files"), [new File([GOODREADS], "a.csv"), new File([GOODREADS], "b.csv")]);
    await user.click(await screen.findByRole("button", { name: "Import 2 files" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "You’ve brought in a lot of files in the last hour. Please try again a little later.",
    );
    expect(mocks.uploadHistory).toHaveBeenCalledTimes(1);
    expect(screen.getAllByText("Read when you import.")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Import 2 files" })).toBeTruthy();
  });

  test("lists what was brought in, with filters, and says which books are free to read here", async () => {
    const user = userEvent.setup();
    mocks.history.mockImplementation(async (search: { status?: string; only?: string } = {}) =>
      search.only === "free" ? { ...full, matches: 1, entries: [austen] } : full,
    );
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    const row = await screen.findByRole("button", { name: AUSTEN_CARD });
    expect(within(row).getByText("Free to read here")).toBeTruthy();
    expect(within(row).getByText("Read May 3, 2021")).toBeTruthy();
    expect(within(row).getByText("1 highlight")).toBeTruthy();
    expect(within(row).getByRole("img", { name: "5 out of 5 stars" })).toBeTruthy();
    expect(screen.getByText(/2 books and 1 highlight so far/)).toBeTruthy();
    // the open book counts what came across, and each count is a way in
    const glance = within(screen.getByRole("list", { name: "At a glance" }));
    expect(glance.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([
      "1 book read", "1 to read", "1 passage marked", "1 free to read here",
    ]);
    // with a history, the import desk waits behind a button
    expect(screen.queryByRole("heading", { name: "Where have you been reading?" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Bring more in" }));
    expect(screen.getByRole("heading", { name: "Where have you been reading?" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close import" }));
    expect(screen.queryByRole("heading", { name: "Where have you been reading?" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Set aside/ })).toBeNull();
    expect(await axeAA(container)).toHaveNoViolations();

    await user.click(screen.getByRole("button", { name: /Free to read here 1/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /Evelyn Hugo/ })).toBeNull());
    expect(mocks.history).toHaveBeenLastCalledWith({ status: "", only: "free", q: "", offset: 0, limit: 60 });
    await user.click(screen.getByRole("button", { name: /Want to read 1/ }));
    await waitFor(() => expect(mocks.history).toHaveBeenLastCalledWith({ status: "want", only: "", q: "", offset: 0, limit: 60 }));
  });

  test("the reader can take their list with them, and a shelf alone is a list too", async () => {
    const user = userEvent.setup();
    const take = { name: "Take my list with me" };
    let { unmount } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await waitFor(() => expect(mocks.books).toHaveBeenCalled());
    expect(screen.queryByRole("button", take)).toBeNull();
    unmount();

    mocks.history.mockResolvedValueOnce(full);
    ({ unmount } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />));
    expect(await screen.findByRole("button", take)).toBeTruthy();
    unmount();

    mocks.books.mockResolvedValue([{ book_id: "b", title: "Emma", author: "Jane Austen" }]);
    mocks.exportLibrary.mockReset().mockRejectedValue(new ApiError("Too many at once.", 503, "export_busy"));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", take));
    expect((await screen.findByText("Too many at once.")).getAttribute("role")).toBe("alert");
  });

  // Catches: a card whose name is only its title and author, so a screen reader never hears its
  // status, date, stars, highlights or whether it is on the shelf.
  test("each card's name says everything the card shows, and its cover stays hidden", async () => {
    const shelved = { ...hugo, id: "7", title: "Circe", author: "", status: "reading" as const, rating: 4.5, highlights: 3, book_id: "bkcirce" };
    mocks.history.mockResolvedValue({ ...full, entries: [austen, hugo, shelved] });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    const grid = within(await screen.findByRole("list", { name: "Books in your history" }));
    expect(grid.getAllByRole("button").map((button) => button.getAttribute("aria-label"))).toEqual([
      AUSTEN_CARD,
      HUGO_CARD,
      "Circe, Reading, 4.5 out of 5 stars, 3 highlights, On your shelf",
    ]);
    // every word a card shows is in its name: nothing visible is left out
    for (const card of grid.getAllByRole("button")) {
      const name = card.getAttribute("aria-label")!;
      for (const part of card.querySelectorAll(".fl-card-title, .fl-card-author, .rh-card-facts > span:not(.rh-stars), .rh-tag")) {
        expect(name).toContain(part.textContent!.trim());
      }
      expect(card.querySelector(".fl-cover > .book-cover")!.getAttribute("aria-hidden")).toBe("true");
    }
  });

  test("a title opens with its review and highlights, and a free book can be added and read", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    mocks.history.mockResolvedValue(full);
    mocks.addClassic.mockResolvedValue({ book_id: "bkpride" });
    render(<ReadingHistory onBack={() => {}} onOpen={onOpen} />);
    await user.click(await screen.findByRole("button", { name: AUSTEN_CARD }));
    const sheet = screen.getByRole("dialog", { name: "Pride and Prejudice" });
    expect(await within(sheet).findByText("Still the best.")).toBeTruthy();
    expect(within(sheet).getByText("It is a truth universally acknowledged")).toBeTruthy();
    expect(within(sheet).getByText("The famous opening")).toBeTruthy();
    expect(within(sheet).getByText("Location 62-64 · Mar 1, 2024 · Kindle")).toBeTruthy();
    expect(within(sheet).getByText("Read · May 3, 2021 · Goodreads, Kindle")).toBeTruthy();
    await user.click(within(sheet).getByRole("button", { name: "Add it free" }));
    expect(mocks.addClassic).toHaveBeenCalledWith("1342");
    await user.click(await within(sheet).findByRole("button", { name: "Read it again" }));
    expect(onOpen).toHaveBeenCalledWith("bkpride");
  });

  test("a book we do not have can be read from the reader's own file, added right there", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const onOpen = vi.fn();
    mocks.history.mockResolvedValue(full);
    mocks.historyEntry.mockResolvedValue({ ...hugo, review: null, isbn: null, marks: [] });
    mocks.importBook.mockResolvedValue({ book_id: "bkhugo" });
    render(<ReadingHistory onBack={() => {}} onOpen={onOpen} />);
    await user.click(await screen.findByRole("button", { name: HUGO_CARD }));
    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText(/you can read your own/)).toBeTruthy();
    expect(within(sheet).getByText(/Only copy-protected files can’t be opened/)).toBeTruthy();
    expect(within(sheet).queryByRole("button", { name: "Add it free" })).toBeNull();
    expect(within(sheet).getByRole("button", { name: "Add my copy" })).toBeTruthy();

    const file = new File(["PK epub bytes"], "evelyn-hugo.epub", { type: "application/epub+zip" });
    await user.upload(within(sheet).getByLabelText("Choose your copy of The Seven Husbands of Evelyn Hugo"), file);
    await user.click(await within(sheet).findByRole("button", { name: "Start reading" }));
    expect(mocks.importBook).toHaveBeenCalledTimes(1);
    expect(mocks.setHistoryBook).toHaveBeenCalledWith("2", "bkhugo");
    expect(onOpen).toHaveBeenCalledWith("bkhugo");
  });

  test("a file already on the shelf is tied to the title, and a copy-protected or unreadable one says why", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mocks.history.mockResolvedValue(full);
    mocks.historyEntry.mockResolvedValue({ ...hugo, review: null, isbn: null, marks: [] });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: /Evelyn Hugo/ }));
    const sheet = screen.getByRole("dialog");
    const picker = within(sheet).getByLabelText("Choose your copy of The Seven Husbands of Evelyn Hugo");

    mocks.importBook.mockRejectedValueOnce(new Error("This book is copy-protected (DRM), so it can’t be opened here."));
    await user.upload(picker, new File(["x"], "locked.epub", { type: "application/epub+zip" }));
    expect((await within(sheet).findByRole("alert")).textContent).toContain("copy-protected");
    expect(within(sheet).getByRole("button", { name: "Add my copy" })).toBeTruthy();

    await user.upload(picker, new File(["x"], "scan.pdf", { type: "application/pdf" }));
    expect((await within(sheet).findByRole("alert")).textContent).toMatch(/PDF/);

    mocks.importBook.mockRejectedValueOnce(new Error("book already imported as 'bkold'"));
    await user.upload(picker, new File(["x"], "evelyn.epub", { type: "application/epub+zip" }));
    expect(await within(sheet).findByRole("button", { name: "Start reading" })).toBeTruthy();
    expect(mocks.setHistoryBook).toHaveBeenCalledWith("2", "bkold");
  });

  test("a title can be removed from the history", async () => {
    const user = userEvent.setup();
    mocks.history.mockResolvedValue(full);
    mocks.historyEntry.mockResolvedValue({ ...hugo, review: null, isbn: null, marks: [] });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: /Evelyn Hugo/ }));
    const sheet = screen.getByRole("dialog");
    await user.click(within(sheet).getByRole("button", { name: "Remove from my history" }));
    expect(within(sheet).getByText(/Conversations you’ve already had with Mothli aren’t changed\./)).toBeTruthy();
    await user.click(within(sheet).getByRole("button", { name: "Yes, remove" }));
    expect(mocks.forgetHistory).toHaveBeenCalledWith("2");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("books dropped with the exports go on the shelf in the same import", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mocks.importBook
      .mockResolvedValueOnce({ book_id: "bk1" })
      .mockRejectedValueOnce(new Error("book already imported as 'bk0'"))
      .mockRejectedValueOnce(new Error("This book is copy-protected (DRM), so it can’t be opened here."));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.upload(await screen.findByLabelText("Choose export files"), [
      new File([GOODREADS], "goodreads_library_export.csv"),
      new File(["x"], "one.epub", { type: "application/epub+zip" }),
      new File(["x"], "two.epub", { type: "application/epub+zip" }),
      new File(["x"], "locked.epub", { type: "application/epub+zip" }),
      new File(["x"], "scan.pdf", { type: "application/pdf" }),
    ]);
    const files = within(await screen.findByRole("list", { name: "Chosen files" }));
    expect(files.getAllByText("A book. It goes on your shelf when you import.")).toHaveLength(3);
    expect(files.getByText(/PDF/)).toBeTruthy();
    mocks.history.mockResolvedValue(full);
    await user.click(screen.getByRole("button", { name: "Import 1 file and 3 books for your shelf" }));
    const outcome = await importer().findByRole("status");
    expect(outcome.textContent).toContain("Put 2 books on your shelf.");
    expect(outcome.textContent).toContain("Brought in 2 new books.");
    // the one that could not be added stays listed, with the reason
    const left = within(screen.getByRole("list", { name: "Chosen files" }));
    expect(left.getByText("locked.epub")).toBeTruthy();
    expect(left.getByText(/copy-protected/)).toBeTruthy();
    expect(left.queryByText("one.epub")).toBeNull();
    expect(left.getByText("Goodreads: 2 books")).toBeTruthy();
  });

  test("everything imported can be removed, after asking", async () => {
    const user = userEvent.setup();
    mocks.history.mockResolvedValue(full);
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: "Remove everything I imported" }));
    expect(screen.getByText(/Your Mothli books and notes are not touched, and conversations you’ve already had with Mothli aren’t changed\./)).toBeTruthy();
    expect(mocks.forgetHistory).not.toHaveBeenCalled();
    mocks.history.mockResolvedValue(nothing);
    await user.click(screen.getByRole("button", { name: "Yes, remove it all" }));
    expect(mocks.forgetHistory).toHaveBeenCalledWith();
    expect(await screen.findByRole("heading", { name: "Where have you been reading?" })).toBeTruthy();
  });

  test("a Kobo or Apple Books database is recognised and read on the server with the other files", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const database = new File([new TextEncoder().encode("SQLite format 3\u0000"), new Uint8Array(64)], "KoboReader.sqlite");
    mocks.importHistoryDatabases.mockResolvedValue({
      books_added: 40, books_updated: 1, highlights_added: 300, skipped: 0, sources: [{ source: "kobo", books: 41, highlights: 300 }],
    });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.upload(await screen.findByLabelText("Choose export files"), [database, new File([GOODREADS], "g.csv")]);
    expect(await screen.findByText("A Kobo or Apple Books database. It is read when you import.")).toBeTruthy();
    mocks.history.mockResolvedValue(full);
    await user.click(screen.getByRole("button", { name: "Import 1 file and 1 reader database" }));
    const outcome = await importer().findByRole("status");
    expect(outcome.textContent).toContain("Brought in 42 new books and 300 new highlights.");
    expect(outcome.textContent).toContain("Filled in details for 1 book you already had.");
    expect(mocks.importHistoryDatabases).toHaveBeenCalledWith([database]);
  });

  test("a database the server cannot read says why", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const database = new File([new TextEncoder().encode("SQLite format 3\u0000")], "AEAnnotation.sqlite");
    mocks.importHistoryDatabases.mockRejectedValue(new Error("That is the Apple Books highlights file. Bring the library file from the BKLibrary folder with it."));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.upload(await screen.findByLabelText("Choose export files"), database);
    await user.click(await screen.findByRole("button", { name: "Import 1 reader database" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Bring the library file from the BKLibrary folder");
  });

  test("Readwise highlights come with one pasted token, which is cleared afterwards", async () => {
    const user = userEvent.setup();
    mocks.importReadwise.mockResolvedValue({
      books_added: 12, books_updated: 0, highlights_added: 480, skipped: 0, sources: [{ source: "readwise", books: 12, highlights: 480 }],
    });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: /Readwise/ }));
    const field = screen.getByLabelText("Your Readwise access token") as HTMLInputElement;
    expect(field.type).toBe("password");
    const go = screen.getByRole("button", { name: "Bring from Readwise" }) as HTMLButtonElement;
    expect(go.disabled).toBe(true);
    await user.type(field, "  abcDEF1234567890abcDEF1234567890  ");
    mocks.history.mockResolvedValue(full);
    await user.click(go);
    expect(mocks.importReadwise).toHaveBeenCalledWith("abcDEF1234567890abcDEF1234567890");
    expect((await importer().findByRole("status")).textContent).toContain("Brought in 12 new books and 480 new highlights.");
    expect(field.value).toBe("");
  });

  test("a token Readwise refuses is explained", async () => {
    const user = userEvent.setup();
    mocks.importReadwise.mockRejectedValue(new Error("Readwise didn’t accept that access token. Copy it again from readwise.io/access_token."));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: /Readwise/ }));
    await user.type(screen.getByLabelText("Your Readwise access token"), "x".repeat(32));
    await user.click(screen.getByRole("button", { name: "Bring from Readwise" }));
    expect((await screen.findByRole("alert")).textContent).toContain("didn’t accept that access token");
  });

  test("greets a returning reader with something they once underlined, which opens its book", async () => {
    const user = userEvent.setup();
    mocks.history.mockResolvedValue(full);
    mocks.historyGlimpse.mockResolvedValue({
      mark: { text: "It is a truth universally acknowledged", entry_id: "1", title: "Pride and Prejudice", author: "Jane Austen" },
    });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    expect(await screen.findByText("Something you once underlined")).toBeTruthy();
    expect(screen.getByText("It is a truth universally acknowledged")).toBeTruthy();
    const greeting = screen.getByText("Something you once underlined").closest("figure") as HTMLElement;
    await user.click(within(greeting).getByRole("button", { name: "Pride and Prejudice, Jane Austen" }));
    expect(await screen.findByRole("dialog", { name: "Pride and Prejudice" })).toBeTruthy();
    expect(mocks.historyEntry).toHaveBeenCalledWith("1", 50);
  });

  test("finished books sit under the year they were finished", async () => {
    const user = userEvent.setup();
    const older = { ...hugo, id: "3", title: "Dracula", author: "Bram Stoker", status: "read" as const, finished_on: "2020-10-31" };
    const undated = { ...hugo, id: "4", title: "Circe", author: "Madeline Miller", status: "read" as const, finished_on: null };
    mocks.history.mockImplementation(async (search: { status?: string } = {}) =>
      search.status === "read" ? { ...full, matches: 3, entries: [austen, older, undated] } : full,
    );
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await screen.findByRole("button", { name: AUSTEN_CARD });
    expect(screen.queryByRole("heading", { level: 3, name: "2021" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "1 book read" }));
    expect(await screen.findByRole("heading", { level: 3, name: "2021" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 3, name: "2020" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 3, name: "Sometime before" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Read 1/ }).getAttribute("aria-pressed")).toBe("true");
  });
});

test("a Goodreads ISBN requests edition artwork only when the reader enables lookup", async () => {
  mocks.history.mockResolvedValue({ ...full, entries: [{ ...hugo, isbn: "9781501161933" }] });
  const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
  const toggle = await screen.findByRole("checkbox", { name: /Open Library/ });
  expect(container.querySelector(".cover-art")).toBeNull();
  await userEvent.click(toggle);
  expect(container.querySelector(".cover-art")?.getAttribute("src")).toBe("/api/history/covers/isbn/9781501161933");
  await userEvent.click(toggle);
  expect(container.querySelector(".cover-art")).toBeNull();
});

describe("On mothli.com (hosted, ADR 0059)", () => {
  const LOCAL_LINE = "Your files are read by your own Mothli and go nowhere else.";
  const HOSTED_LINE =
    "Mothli reads your file, keeps your list, ratings, reviews, highlights and notes, and doesn’t keep the file. When you talk with Mothli on your home page, it sees each book’s title and author, whether and when you finished it, and your rating; never your reviews, highlights or notes. A reading list can say a lot about you: only you see yours, and you can forget any of it here.";

  test("no Kobo or Apple Books card, no database files, no Readwise token: Readwise comes as its CSV", async () => {
    const user = userEvent.setup();
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted maxUploadBytes={8 * 1024 * 1024} />);
    const apps = within(await screen.findByRole("list", { name: "Reading apps" }));
    expect(apps.getAllByRole("button").map((button) => button.querySelector(".rh-source-name")!.textContent)).toEqual([
      "Goodreads", "Kindle", "StoryGraph", "Readwise", "Libby", "Somewhere else",
    ]);
    const accept = (screen.getByLabelText("Choose export files") as HTMLInputElement).accept;
    expect(accept).not.toMatch(/sqlite|\.db\b/);
    expect(accept).toContain(".tsv");
    expect(accept).toContain("text/tab-separated-values");

    await user.click(apps.getByRole("button", { name: /Readwise/ }));
    const how = within(screen.getByRole("region", { name: "How to bring your Readwise history" }));
    expect(how.getByText(/readwise\.io\/export/)).toBeTruthy();
    expect(how.getByText(/Choose CSV/)).toBeTruthy();
    expect(how.getByText("Bring that file.")).toBeTruthy();
    expect(screen.queryByLabelText("Your Readwise access token")).toBeNull();
    expect(screen.queryByText(/access_token/)).toBeNull();
    expect(screen.getByText("Drop your Readwise file here")).toBeTruthy();

    await user.click(apps.getByRole("button", { name: /Libby/ }));
    expect(screen.getByText(/Pick “Spreadsheet”/)).toBeTruthy();

    // the line beneath says what mothli.com keeps; local's "go nowhere else" is not said here
    const honest = container.querySelector(".rh-honest")!.textContent!.replace(/\s+/g, " ");
    expect(honest).toContain(HOSTED_LINE);
    expect(honest).not.toContain(LOCAL_LINE);
    expect(await axeAA(container)).toHaveNoViolations();
  });

  test("local keeps its own line, its database cards and the .sqlite files", async () => {
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await screen.findByRole("list", { name: "Reading apps" });
    const honest = container.querySelector(".rh-honest")!.textContent!.replace(/\s+/g, " ");
    expect(honest).toContain(LOCAL_LINE);
    expect(honest).not.toContain("doesn’t keep the file");
    const accept = (screen.getByLabelText("Choose export files") as HTMLInputElement).accept;
    expect(accept).toContain(".sqlite");
    expect(accept).toContain(".tsv");
  });

  test("a database or a file over the server's limit says why at once and is never sent", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const database = new File([new TextEncoder().encode("SQLite format 3\u0000"), new Uint8Array(64)], "KoboReader.sqlite");
    const big = new File([new Uint8Array(2049)], "huge.csv", { type: "text/csv" });
    const fits = new File([new Uint8Array(2048)], "fits.csv", { type: "text/csv" });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted maxUploadBytes={2048} />);
    await user.upload(await screen.findByLabelText("Choose export files"), [database, big, fits]);
    const files = within(await screen.findByRole("list", { name: "Chosen files" }));
    expect(files.getByText(/^Kobo and Apple Books databases can’t be brought in here\./)).toBeTruthy();
    expect(files.getByText("This file is larger than Mothli can read at once (1 MB), so nothing was brought in.")).toBeTruthy();
    expect(files.getAllByText("Read when you import.")).toHaveLength(1);
    mocks.history.mockResolvedValue(full);
    await user.click(screen.getByRole("button", { name: "Import 1 file" }));
    await importer().findByRole("status");
    expect(mocks.uploadHistory).toHaveBeenCalledTimes(1);
    expect(mocks.uploadHistory).toHaveBeenCalledWith(fits);
    expect(mocks.importHistoryDatabases).not.toHaveBeenCalled();
  });

  test("the server's own line for a file it refused is shown as it came", async () => {
    const user = userEvent.setup({ applyAccept: false });
    localStorage.clear();
    noteFirst("began");
    mocks.uploadHistory.mockRejectedValueOnce(
      refusal(413, "file_too_large", "This file is larger than Mothli can read at once (8 MB), so nothing was brought in."),
    );
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted />);
    await user.upload(await screen.findByLabelText("Choose export files"), new File(["x"], "notes.html", { type: "text/html" }));
    await user.click(await screen.findByRole("button", { name: "Import 1 file" }));
    const line = await screen.findByText("This file is larger than Mothli can read at once (8 MB), so nothing was brought in.");
    expect(line.closest("li")!.getAttribute("data-bad")).toBe("true");
    // nothing was brought in, so there is no outcome to tell
    expect(importer().queryByRole("status")).toBeNull();
    expect(firstNotes().has("done:list")).toBe(false);
  });

  // Catches: an edge's HTML 413 stopping the run, or its body shown to the reader.
  test("a 413 from in front of the server is that file's too-large line, and the next file still goes", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mocks.uploadHistory
      .mockRejectedValueOnce(new ApiError("<html><body>413 Request Entity Too Large</body></html>", 413))
      .mockResolvedValueOnce(counted("goodreads", 2, 0));
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted maxUploadBytes={8 * 1024 * 1024} />);
    await user.upload(await screen.findByLabelText("Choose export files"), [new File(["x"], "a.csv"), new File(["y"], "b.csv")]);
    await user.click(await screen.findByRole("button", { name: "Import 2 files" }));
    expect(await screen.findByText("This file is larger than Mothli can read at once (8 MB), so nothing was brought in.")).toBeTruthy();
    expect(await screen.findByText("Goodreads: 2 books")).toBeTruthy();
    expect(screen.queryByText(/Request Entity Too Large/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("no Open Library checkbox and no ISBN cover address, even with ISBNs", async () => {
    mocks.history.mockResolvedValue({ ...full, entries: [{ ...hugo, isbn: "9781501161933" }] });
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted />);
    await screen.findByRole("button", { name: /Evelyn Hugo/ });
    expect(screen.queryByRole("checkbox", { name: /Open Library/ })).toBeNull();
    expect(container.innerHTML).not.toContain("/covers/isbn/");
  });

  // Catches: a reader left on a broken page after the history is switched off.
  // W4: the reader is told, in one line, and goes back when they choose.
  test("a 404 from the history says it is switched off, with the way back; local shows its retry instead", async () => {
    const user = userEvent.setup();
    mocks.history.mockRejectedValue(new ApiError("Not Found", 404));
    const onBack = vi.fn();
    const hosted = render(<ReadingHistory onBack={onBack} onOpen={() => {}} hosted />);
    expect((await screen.findByRole("alert")).textContent).toContain("Reading history is switched off for now.");
    expect(screen.queryByText("Couldn’t reach your reading history just now.")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Where have you been reading?" })).toBeNull();
    expect(onBack).not.toHaveBeenCalled();
    // what had focus went with the screen: the way back takes it
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Back to your books" })));
    await user.click(screen.getByRole("button", { name: "Back to your books" }));
    expect(onBack).toHaveBeenCalledTimes(1);
    hosted.unmount();

    const local = vi.fn();
    render(<ReadingHistory onBack={local} onOpen={() => {}} />);
    expect(await screen.findByText("Couldn’t reach your reading history just now.")).toBeTruthy();
    expect(local).not.toHaveBeenCalled();
  });

  // Catches: imported text treated as markup or put into an address.
  test("imported text is shown as text, never as markup or an address", async () => {
    const user = userEvent.setup();
    const hostile = {
      ...hugo,
      id: "5f0c7a52-3f7e-4b55-9d40-0a1d7b1f2c11",
      title: '<img src=x onerror="alert(1)">Title',
      author: "javascript:alert(1)",
      isbn: "9781501161933",
    };
    mocks.history.mockResolvedValue({ ...full, entries: [hostile] });
    mocks.historyEntry.mockResolvedValue({
      ...hostile, review: "<script>alert(2)</script>", marks: [{ id: "0", text: "<b>bold</b>", note: "<i>n</i>", location: "<u>1</u>", made_at: null, source: "<svg/onload=alert(3)>" }],
    });
    mocks.historyGlimpse.mockResolvedValue({ mark: { text: "<em>glimpse</em>", entry_id: hostile.id, title: hostile.title, author: hostile.author } });
    const { container } = render(<ReadingHistory onBack={() => {}} onOpen={() => {}} hosted />);
    await user.click(await screen.findByRole("button", { name: `${hostile.title}, ${hostile.author}, Want to read` }));
    const sheet = screen.getByRole("dialog");
    expect(await within(sheet).findByText("<script>alert(2)</script>")).toBeTruthy();
    expect(within(sheet).getByText("<b>bold</b>")).toBeTruthy();
    expect(within(sheet).getByText("<u>1</u> · <svg/onload=alert(3)>")).toBeTruthy();
    expect(screen.getByText("<em>glimpse</em>")).toBeTruthy();
    expect(container.querySelector("script, b, i, u, em, svg[onload], img[onerror]")).toBeNull();
    for (const element of container.querySelectorAll("[src], [href]")) {
      expect(element.getAttribute("src") ?? element.getAttribute("href")).not.toMatch(/javascript:|alert|onerror/);
    }
    expect(mocks.historyEntry).toHaveBeenCalledWith(hostile.id, 50);
  });
});

describe("A title's highlights come in pages (ADR 0059 addendum)", () => {
  const mark = (id: string, text = `Passage ${id}`) => ({ id, text, note: null, location: null, made_at: null, source: "kindle" });
  const paged = (marks: ReturnType<typeof mark>[], next: string | null, highlights = 120) => ({
    ...austen, highlights, review: null, isbn: null, marks, marks_next: next,
  });
  async function openAusten(user: ReturnType<typeof userEvent.setup>, props: { hosted?: boolean } = {}) {
    mocks.history.mockResolvedValue(full);
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} {...props} />);
    await user.click(await screen.findByRole("button", { name: AUSTEN_CARD }));
    return screen.getByRole("dialog", { name: "Pride and Prejudice" });
  }
  // the one problem line sits under the highlights, after the last one, where the reader is
  const saidUnderTheList = (sheet: HTMLElement) => {
    const lines = within(sheet).getAllByRole("alert");
    expect(lines).toHaveLength(1);
    const highlights = within(sheet).getByRole("region", { name: "Your highlights and notes" });
    expect(highlights.contains(lines[0])).toBe(true);
    expect(highlights.querySelector(".rh-marks")!.compareDocumentPosition(lines[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  };
  const shown = (sheet: HTMLElement) => Array.from(sheet.querySelectorAll(".rh-marks blockquote")).map((quote) => quote.textContent);

  test("the first page, then the next ones by cursor, one at a time and never a mark twice", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a"), mark("b")], "1.b"));
    let answer!: (page: unknown) => void;
    mocks.historyMarks
      .mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }))
      .mockResolvedValueOnce({ marks: [mark("d")], next: null });
    const sheet = await openAusten(user);
    expect(await within(sheet).findByText("Passage a")).toBeTruthy();
    expect(mocks.historyEntry).toHaveBeenCalledWith("1", 50);
    // the heading counts the whole title, from when it opened, not the marks shown so far
    expect(within(sheet).getByRole("heading", { name: "Your highlights and notes · 120" })).toBeTruthy();
    const more = within(sheet).getByRole("button", { name: "Show more" });
    await user.click(more);
    await user.click(more);
    expect(mocks.historyMarks).toHaveBeenCalledTimes(1);
    expect(mocks.historyMarks).toHaveBeenCalledWith("1", "1.b", 50);
    // a re-import mid-walk: the server may send a mark already shown; it shows once
    answer({ marks: [mark("b"), mark("c")], next: "1.c" });
    await waitFor(() => expect(shown(sheet)).toEqual(["Passage a", "Passage b", "Passage c"]));
    await user.click(within(sheet).getByRole("button", { name: "Show more" }));
    expect(mocks.historyMarks).toHaveBeenLastCalledWith("1", "1.c", 50);
    await waitFor(() => expect(shown(sheet)).toEqual(["Passage a", "Passage b", "Passage c", "Passage d"]));
    // next is null: the end, whatever the count says
    expect(within(sheet).queryByRole("button", { name: "Show more" })).toBeNull();
    expect(within(sheet).getByRole("heading", { name: "Your highlights and notes · 120" })).toBeTruthy();
  });

  test("nearing the end of the highlights brings the next page without a press", async () => {
    const user = userEvent.setup();
    const watched: { callback: IntersectionObserverCallback; target?: Element }[] = [];
    vi.stubGlobal("IntersectionObserver", class {
      entry: { callback: IntersectionObserverCallback; target?: Element };
      constructor(callback: IntersectionObserverCallback) {
        this.entry = { callback };
        watched.push(this.entry);
      }
      observe(target: Element) { this.entry.target = target; }
      disconnect() {}
    });
    try {
      mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
      mocks.historyMarks.mockResolvedValueOnce({ marks: [mark("b")], next: null });
      const sheet = await openAusten(user);
      await within(sheet).findByText("Passage a");
      const watching = watched.at(-1)!;
      expect(watching.target?.textContent).toBe("Show more");
      act(() => watching.callback([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver));
      expect(await within(sheet).findByText("Passage b")).toBeTruthy();
      expect(mocks.historyMarks).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  // A real observer reports the target's state as soon as it is observed, and the sheet re-creates
  // its observer after each page; this one does the same, after a tick, until disconnected.
  function reportingObserver() {
    const made: unknown[] = [];
    vi.stubGlobal("IntersectionObserver", class {
      callback: IntersectionObserverCallback;
      gone = false;
      constructor(callback: IntersectionObserverCallback) {
        this.callback = callback;
        made.push(this);
      }
      observe(target: Element) {
        setTimeout(() => {
          if (!this.gone) this.callback([{ isIntersecting: true, target } as unknown as IntersectionObserverEntry], this as unknown as IntersectionObserver);
        });
      }
      disconnect() { this.gone = true; }
    });
    return made;
  }
  const tick = () => act(() => new Promise((resolve) => setTimeout(resolve, 20)));

  // Catches (F-S1): a failing page asked again without end while "Show more" is in view.
  test("a failed page is asked again only when the reader presses Show more", async () => {
    const user = userEvent.setup();
    reportingObserver();
    try {
      mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
      mocks.historyMarks.mockRejectedValue(new TypeError("Failed to fetch"));
      const sheet = await openAusten(user);
      expect((await within(sheet).findByRole("alert")).textContent).toBe("Couldn’t load more highlights. Try again.");
      for (let i = 0; i < 5; i += 1) await tick();
      expect(mocks.historyMarks).toHaveBeenCalledTimes(1);
      await user.click(within(sheet).getByRole("button", { name: "Show more" }));
      for (let i = 0; i < 5; i += 1) await tick();
      expect(mocks.historyMarks).toHaveBeenCalledTimes(2);
      // once a page comes, nearing the end brings the next one again
      mocks.historyMarks.mockResolvedValueOnce({ marks: [mark("b")], next: "1.b" }).mockResolvedValueOnce({ marks: [mark("c")], next: null });
      await user.click(within(sheet).getByRole("button", { name: "Show more" }));
      await waitFor(() => expect(shown(sheet)).toEqual(["Passage a", "Passage b", "Passage c"]));
      expect(mocks.historyMarks).toHaveBeenCalledTimes(4);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  // Catches: the watcher and a press both asking while a page is on its way (the in-flight guard
  // alone: the button stays pressable while loading, so it keeps focus).
  test("the watcher and a press together ask for one page", async () => {
    const user = userEvent.setup();
    reportingObserver();
    try {
      let answer!: (page: unknown) => void;
      mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
      mocks.historyMarks.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
      const sheet = await openAusten(user);
      await waitFor(() => expect(mocks.historyMarks).toHaveBeenCalledTimes(1));
      const more = within(sheet).getByRole("button", { name: "Show more" });
      expect(more.getAttribute("aria-disabled")).toBe("true");
      await user.click(more);
      await tick();
      expect(mocks.historyMarks).toHaveBeenCalledTimes(1);
      expect(document.activeElement).toBe(more);
      answer({ marks: [mark("b")], next: null });
      await waitFor(() => expect(shown(sheet)).toEqual(["Passage a", "Passage b"]));
    } finally {
      vi.unstubAllGlobals();
    }
  });

  // Catches (F-S3): the last page taking the focused button away and focus with it.
  test("after the last page, focus moves from Show more to the first new highlight", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockResolvedValueOnce({ marks: [mark("a"), mark("b"), mark("c")], next: null });
    const sheet = await openAusten(user);
    within(sheet).getByRole("button", { name: "Show more" }).focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(shown(sheet)).toEqual(["Passage a", "Passage b", "Passage c"]));
    expect(document.activeElement).toBe(within(sheet).getByText("Passage b").closest("li"));
    // and Tab goes on from there, not back to the top of the sheet
    await user.tab();
    expect(document.activeElement).toBe(within(sheet).getByRole("button", { name: "Remove from my history" }));
  });

  // Catches: a page that comes after the sheet closed acting on the screen behind it.
  test("a page that comes after the sheet closed is dropped", async () => {
    const user = userEvent.setup();
    let refuse!: (error: unknown) => void;
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockImplementationOnce(() => new Promise((_, reject) => { refuse = reject; }));
    const sheet = await openAusten(user, { hosted: true });
    await user.click(await within(sheet).findByRole("button", { name: "Show more" }));
    await user.click(within(sheet).getByRole("button", { name: "Close" }));
    await act(async () => refuse(new ApiError("Not Found", 404)));
    await tick();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: AUSTEN_CARD })).toBeTruthy();
  });

  // Catches (F-S2): one title's highlights or cursor landing in another title's sheet.
  test("opening another title while a page is on its way never mixes the two", async () => {
    const user = userEvent.setup();
    let austenPage!: (page: unknown) => void;
    let hugoDetail!: (found: unknown) => void;
    mocks.historyEntry.mockImplementation((id: string) =>
      id === "1" ? Promise.resolve(paged([mark("a")], "1.a")) : new Promise((resolve) => { hugoDetail = resolve; }));
    mocks.historyMarks.mockImplementationOnce(() => new Promise((resolve) => { austenPage = resolve; }));
    const austenSheet = await openAusten(user);
    await user.click(await within(austenSheet).findByRole("button", { name: "Show more" }));
    // a pointer can still reach the cards behind the scrim
    await user.click(screen.getByRole("button", { name: HUGO_CARD }));
    const sheet = screen.getByRole("dialog", { name: "The Seven Husbands of Evelyn Hugo" });
    expect(shown(sheet)).toEqual([]);
    await act(async () => hugoDetail({ ...hugo, highlights: 2, review: null, isbn: null, marks: [mark("h")], marks_next: "1.h" }));
    await act(async () => austenPage({ marks: [mark("b")], next: "1.b" }));
    await tick();
    expect(shown(sheet)).toEqual(["Passage h"]);
    await user.click(within(sheet).getByRole("button", { name: "Show more" }));
    expect(mocks.historyMarks).toHaveBeenLastCalledWith("2", "1.h", 50);
  });

  test("Tab stays inside the sheet", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    const sheet = await openAusten(user);
    await within(sheet).findByText("Passage a");
    const close = within(sheet).getByRole("button", { name: "Close" });
    const last = within(sheet).getByRole("button", { name: "Remove from my history" });
    last.focus();
    await user.tab();
    expect(document.activeElement).toBe(close);
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(last);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: AUSTEN_CARD }));
  });

  // Catches: a client that expects a cursor from a server that answers every mark at once.
  test("an older server's answer, every mark and no cursor, shows them all with no Show more", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue({ ...austen, highlights: 1, review: null, isbn: null, marks: [mark("0"), mark("1"), mark("2")] });
    const sheet = await openAusten(user);
    await waitFor(() => expect(shown(sheet)).toEqual(["Passage 0", "Passage 1", "Passage 2"]));
    expect(within(sheet).getByRole("heading", { name: "Your highlights and notes · 3" })).toBeTruthy();
    expect(within(sheet).queryByRole("button", { name: "Show more" })).toBeNull();
    expect(mocks.historyMarks).not.toHaveBeenCalled();
  });

  test("a page that fails says so and keeps the button to try again", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockRejectedValueOnce(new TypeError("Failed to fetch")).mockResolvedValueOnce({ marks: [mark("b")], next: null });
    const sheet = await openAusten(user);
    await user.click(await within(sheet).findByRole("button", { name: "Show more" }));
    expect((await within(sheet).findByRole("alert")).textContent).toBe("Couldn’t load more highlights. Try again.");
    // said where the reader is, under the highlights and above the button, and said once
    saidUnderTheList(sheet);
    await user.click(within(sheet).getByRole("button", { name: "Show more" }));
    expect(await within(sheet).findByText("Passage b")).toBeTruthy();
    expect(within(sheet).queryByRole("alert")).toBeNull();
  });

  // Catches: a title forgotten in another tab mid-walk leaving a button that can only fail.
  test("a title forgotten mid-walk says so and stops", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockRejectedValueOnce(new ApiError("unknown title", 404));
    const sheet = await openAusten(user);
    await user.click(await within(sheet).findByRole("button", { name: "Show more" }));
    expect((await within(sheet).findByRole("alert")).textContent).toBe("This title is no longer in your reading history.");
    saidUnderTheList(sheet);
    expect(within(sheet).queryByRole("button", { name: "Show more" })).toBeNull();
    expect(within(sheet).getByText("Passage a")).toBeTruthy();
    // nothing is left to add or remove
    expect(within(sheet).queryByRole("button", { name: "Add it free" })).toBeNull();
    expect(within(sheet).queryByRole("button", { name: "Remove from my history" })).toBeNull();
    // the pressed button went; focus stays in the dialog, on the list
    expect(document.activeElement).toBe(sheet.querySelector(".rh-marks"));
    // and with no stop after the list, Tab wraps inside the sheet
    await user.tab();
    expect(document.activeElement).toBe(within(sheet).getByRole("button", { name: "Close" }));
  });

  // W4, in the sheet: the history switched off while a title is open.
  test("switched off while a title is open: one line in the sheet, and the screen says it too", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockRejectedValueOnce(new ApiError("Not Found", 404));
    const sheet = await openAusten(user, { hosted: true });
    await user.click(await within(sheet).findByRole("button", { name: "Show more" }));
    expect((await within(sheet).findByRole("alert")).textContent).toBe("Reading history is switched off for now.");
    saidUnderTheList(sheet);
    // said once: the screen behind holds its line until the sheet closes
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(within(sheet).queryByRole("button", { name: "Add it free" })).toBeNull();
    expect(within(sheet).queryByRole("button", { name: "Remove from my history" })).toBeNull();
    await user.click(within(sheet).getByRole("button", { name: "Close" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Reading history is switched off for now.");
    // the card that opened the sheet is gone; focus lands on the way back, not on the page
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Back to your books" })));
  });

  test("a title whose details come back 404 in hosted says the history is switched off", async () => {
    const user = userEvent.setup();
    mocks.historyEntry.mockRejectedValue(new ApiError("Not Found", 404));
    const sheet = await openAusten(user, { hosted: true });
    expect((await within(sheet).findByRole("alert")).textContent).toBe("Reading history is switched off for now.");
    expect(within(sheet).queryByRole("button", { name: "Add it free" })).toBeNull();
    expect(within(sheet).queryByRole("button", { name: "Remove from my history" })).toBeNull();
  });

  // Catches (R2F-N3): the focused "Add…" or "Remove…" going with the title, and focus with it.
  test("focus on an action that goes with the title stays in the sheet", async () => {
    const user = userEvent.setup();
    let refuse!: (error: unknown) => void;
    mocks.historyEntry.mockImplementationOnce(() => new Promise((_, reject) => { refuse = reject; }));
    const sheet = await openAusten(user);
    within(sheet).getByRole("button", { name: "Add it free" }).focus();
    await act(async () => refuse(new ApiError("unknown title", 404)));
    expect(within(sheet).queryByRole("button", { name: "Add it free" })).toBeNull();
    expect(document.activeElement).toBe(sheet);
    await user.click(within(sheet).getByRole("button", { name: "Close" }));

    // and with highlights shown, on them
    mocks.historyEntry.mockResolvedValue(paged([mark("a")], "1.a"));
    mocks.historyMarks.mockRejectedValueOnce(new ApiError("unknown title", 404));
    await user.click(screen.getByRole("button", { name: AUSTEN_CARD }));
    const again = screen.getByRole("dialog");
    const more = await within(again).findByRole("button", { name: "Show more" });
    const remove = within(again).getByRole("button", { name: "Remove from my history" });
    act(() => more.click());
    remove.focus();
    await within(again).findByRole("alert");
    expect(within(again).queryByRole("button", { name: "Remove from my history" })).toBeNull();
    expect(document.activeElement).toBe(again.querySelector(".rh-marks"));
  });

  test("a title gone from the history still opens the copy on your shelf", async () => {
    const user = userEvent.setup();
    mocks.history.mockResolvedValue({ ...full, entries: [{ ...austen, book_id: "bk1" }, hugo] });
    mocks.historyEntry.mockRejectedValue(new ApiError("unknown title", 404));
    const onOpen = vi.fn();
    render(<ReadingHistory onBack={() => {}} onOpen={onOpen} />);
    await user.click(await screen.findByRole("button", { name: /^Pride and Prejudice/ }));
    const sheet = screen.getByRole("dialog");
    expect((await within(sheet).findByRole("alert")).textContent).toBe("This title is no longer in your reading history.");
    expect(within(sheet).queryByRole("button", { name: "Remove from my history" })).toBeNull();
    await user.click(within(sheet).getByRole("button", { name: "Read it again" }));
    expect(onOpen).toHaveBeenCalledWith("bk1");
  });

  // Catches: the PUT answer (the list's entry, no marks) wiping the sheet's highlights.
  test("adding your own copy updates the list's entry and keeps the sheet's highlights", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mocks.history.mockResolvedValue(full);
    mocks.historyEntry.mockResolvedValue({ ...hugo, highlights: 2, review: "Loved it.", isbn: null, marks: [mark("a")], marks_next: "1.a" });
    mocks.importBook.mockResolvedValue({ book_id: "bkhugo" });
    mocks.setHistoryBook.mockResolvedValue({ ...hugo, highlights: 2, book_id: "bkhugo" });
    render(<ReadingHistory onBack={() => {}} onOpen={() => {}} />);
    await user.click(await screen.findByRole("button", { name: HUGO_CARD }));
    const sheet = screen.getByRole("dialog");
    await within(sheet).findByText("Passage a");
    await user.upload(within(sheet).getByLabelText("Choose your copy of The Seven Husbands of Evelyn Hugo"),
      new File(["PK"], "hugo.epub", { type: "application/epub+zip" }));
    expect(await within(sheet).findByRole("button", { name: "Start reading" })).toBeTruthy();
    expect(within(sheet).getByText("Passage a")).toBeTruthy();
    expect(within(sheet).getByText("Loved it.")).toBeTruthy();
    expect(within(sheet).getByRole("button", { name: "Show more" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "The Seven Husbands of Evelyn Hugo, Taylor Jenkins Reid, Want to read, 2 highlights, On your shelf" })).toBeTruthy();
  });
});
