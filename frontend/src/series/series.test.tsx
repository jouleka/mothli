/** Books that belong together, on the web: the order and the gaps, what a reader is asked before a
 * sequel, and that a maybe is never told as a fact. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, ApiError, type Book } from "../api";
import { axeAA } from "../test-a11y";
import { EarlierHistory, EarlierNote, useEarlier } from "./Earlier";
import { currentVolume, quoted, renumbered, reordered, silences, slots, slotsNearby, suggestedName, timeline, withAdded, worthOffering,
  type Earlier, type EarlierBook, type HistoryBook, type Refresher, type Series } from "./model";
import { RefresherOffer, RefresherSheet } from "./Refresher";
import { SeriesEditor } from "./SeriesEditor";
import { SeriesThread } from "./SeriesThread";

const place = (state: "new" | "reading" | "finished", chapter = 0) => ({ state, chapter, chapters: 12 });
const lamps = (...books: Series["books"]): Series => ({ series_id: "s", name: "Lamps", revision: 3, books });
const shelfBook = (book_id: string, title: string) => ({ book_id, title, author: "Ada" }) as Book;
const books = [shelfBook("a", "The First Lamp"), shelfBook("b", "The Second Lamp"), shelfBook("c", "Other")];
const first: EarlierBook = { book_id: "a", title: "The First Lamp", number: 1, chapters: 12, read: 12, through: 12, state: "finished", remembered: 12 };
const told: Refresher = { series: { series_id: "s", name: "Lamps", number: 2 }, books: [{ ...first,
  last: [{ chapter: 12, text: "The lamp went out." }], story: [{ chapter: 11, text: "Wick lit it." }, { chapter: 12, text: "The lamp went out." }],
  people: [{ entity_id: 1, name: "Mara", note: "At sea.", met: { chapter: 1, text: "Mara finds the lamp." }, ties: [{ label: "Sister.", name: "Wick" }, { label: "Mara keeps his lamp", name: "Tam" }] }] }] };
const match = (how: "name" | "likely" | "reader" | "apart") => ({ book_id: "a", entity_id: 9, name: "Mara", how,
  note: how === "apart" ? null : "At sea.", met: how === "apart" ? null : { chapter: 1, text: "Mara finds the lamp." } });
const looking = (how: Parameters<typeof match>[0], decide = vi.fn(async () => {})) => ({
  bookId: "b", decide, book: (id: string) => (id === "a" ? first : undefined), of: (id: unknown) => (id === 1 ? [match(how)] : []) });

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

test("a thread shows what is read, where the reader is, and the volumes that are not on the shelf", () => {
  const series = lamps({ book_id: "a", number: 1, place: place("finished", 12) }, { book_id: "b", number: 4, place: place("reading", 3) },
    { book_id: "c", number: null, place: place("new") });
  expect(slots(series).map((slot) => slot.label + (slot.kind === "book" ? ` ${slot.words}` : ""))).toEqual(
    ["Book 1 Finished", "Books 2–3", "Book 4 Chapter 3 of 12", "Side story Not started"]);
  expect(currentVolume(series)?.book_id).toBe("b");
  // Beginning at volume 3 says so; a prequel numbered 0 is no gap.
  expect(slots(lamps({ book_id: "a", number: 3, place: place("new") }))[0].label).toBe("Books 1–2");
  expect(slots(lamps({ book_id: "a", number: 0 }, { book_id: "b", number: 1 })).every((slot) => slot.kind === "book")).toBe(true);
  const many = slots(lamps(...Array.from({ length: 12 }, (_, n) => ({ book_id: `${n}`, number: n + 1, place: place(n < 8 ? "finished" : "new") }))));
  expect(slotsNearby(many, 6).map((slot) => slot.label)).toEqual(["Book 7", "Book 8", "Book 9", "Book 10", "Book 11", "Book 12"]);
});

test("order and numbers: a moved book takes the place's number, one given a number goes where it belongs, an added one lands by its own", () => {
  const rows = [{ book_id: "a", number: 1 }, { book_id: "side", number: null }, { book_id: "b", number: 2 }];
  expect(reordered(rows, 2, 0)).toEqual([{ book_id: "b", number: 1 }, { book_id: "a", number: 2 }, { book_id: "side", number: null }]);
  expect(reordered(rows, 0, -1)).toEqual(rows);
  const given = (at: number, number: number | null) => renumbered(rows, at, number).map((row) => `${row.book_id}${row.number ?? ""}`).join(" ");
  expect(given(2, 1)).toBe("b1 a2 side");
  expect(given(0, 4)).toBe("side b2 a4");
  expect(given(2, 0)).toBe("b0 a1 side");
  expect(given(1, 1)).toBe("side1 a2 b3");
  expect(given(0, null)).toBe("a side b2");
  expect(withAdded([rows[0], { book_id: "c", number: 3 }], [{ book_id: "b", number: 2 }]).map((row) => row.book_id)).toEqual(["a", "b", "c"]);
  expect(suggestedName(["Anne of Green Gables", "Anne of Avonlea"])).toBe("Anne");
  expect(suggestedName(["Emma", "Persuasion"])).toBe("");
  expect(suggestedName(["The Lamp Room, Night One", "The Lamp Room, Night Two"])).toBe("The Lamp Room");
});

test("a quote begins at a sentence that still holds the name, and says where it is cut", () => {
  expect(quoted("up there.” Down, down. “Dinah’ll miss me”", "Dinah")).toBe("Down, down. “Dinah’ll miss me”…");
  expect(quoted("the dear Dinah sat. Then rain fell.", "Dinah")).toBe("…the dear Dinah sat. Then rain fell.");
  expect(quoted("“Who?” said Dinah.", "Dinah")).toBe("“Who?” said Dinah.");
});

test("a history is in the order it happened, says nothing twice and names a chapter once", () => {
  const book = { ties: [{ label: "Sisters.", chapter: 12, name: "Wick", shared_event: "They wake." }, { label: "Rivals", chapter: 3, name: "Tam" },
    { label: "Old rivals", chapter: 9, name: "Tam" },
    { label: "No longer rivals", chapter: 11, name: "Tam" }],
    events: [{ chapter: 2, text: "She arrives." }, { chapter: 3, text: "A quarrel." }, { chapter: 12, text: "They wake." }] } as unknown as HistoryBook;
  expect(timeline(book, ["She arrives."]).map((line) => [line.when, line.tie?.label ?? null, line.text])).toEqual([
    ["Chapter 3", "Rivals", null], [null, null, "A quarrel."], ["Chapter 11", "No longer rivals", null], ["Chapter 12", "Sisters", "They wake."]]);
});

test("volumes there is nothing to tell of share a line when they stand alike", () => {
  const book = (title: string, state: EarlierBook["state"], remembered = 0) =>
    ({ book_id: title, number: 1, title, state, remembered, through: 3, chapters: 9 }) as EarlierBook;
  expect(silences([book("One", "finished"), book("Two", "finished"), book("Three", "unread")])).toEqual([
    "I don’t have notes on these yet: One, Two.", "You haven’t read Three here, so I can’t remind you of it."]);
  expect(silences([book("One", "unread"), book("Two", "unread"), book("Three", "finished")])).toEqual([
    "You haven’t read these here, so I can’t remind you of them: One, Two.", "I don’t have notes on Three yet."]);
});

test("the books on a thread open, and each says aloud what its ribbon shows", async () => {
  const open = vi.fn();
  const { container } = render(<SeriesThread series={lamps({ book_id: "a", number: 1, place: place("finished", 12) }, { book_id: "b", number: 3, place: place("new") })}
    books={new Map(books.map((book) => [book.book_id, book]))} recent={[]} cover={() => <i />} onBook={open} heading onSeries={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "The Second Lamp, Book 3, Next" }));
  expect(open).toHaveBeenCalledWith("b");
  expect(container.textContent).toContain("Book 2 isn’t on your shelf");
  await axeAA(container);
});

test("a series is made from picked books, and one changed elsewhere is not written over", async () => {
  const saved = { series: [], suggestions: [] };
  const save = vi.spyOn(api, "saveSeries").mockRejectedValueOnce(new ApiError("stale", 409)).mockResolvedValue(saved);
  const done = vi.fn();
  render(<SeriesEditor books={books} taken={new Set(["c"])} cover={() => null} onSaved={done} onClose={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Other" })).toBeNull();           // it belongs to another series
  fireEvent.click(screen.getByRole("button", { name: "The Second Lamp" }));
  const keep = screen.getByRole("button", { name: "Keep them together" }) as HTMLButtonElement;
  expect(keep.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "The First Lamp" }));
  expect(document.activeElement).toBe(screen.getByLabelText("Which book is The First Lamp?"));
  fireEvent.click(screen.getByRole("button", { name: "Move The First Lamp earlier" }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: " Lamps " } });
  fireEvent.click(keep);
  await screen.findByText(/changed somewhere else/);
  expect(save).toHaveBeenCalledWith(null, { name: "Lamps", revision: 0, books: [{ book_id: "a", number: 1 }, { book_id: "b", number: 2 }] });
  expect(done).not.toHaveBeenCalled();
  fireEvent.click(keep);
  await waitFor(() => expect(done).toHaveBeenCalledWith(saved));
});

test("taking a series apart asks once and says the books stay", async () => {
  const apart = vi.spyOn(api, "dissolveSeries").mockResolvedValue(undefined as never);
  const gone = vi.fn();
  render(<SeriesEditor series={lamps({ book_id: "a", number: 1 }, { book_id: "b", number: 2 })} books={books} taken={new Set()}
    cover={() => null} onSaved={vi.fn()} onDissolved={gone} onClose={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: /Take this series apart/ }));
  expect(apart).not.toHaveBeenCalled();
  screen.getByText(/Your books stay on your shelf/);
  fireEvent.click(screen.getByRole("button", { name: "Take the series apart" }));
  await waitFor(() => expect(gone).toHaveBeenCalled());
  expect(apart).toHaveBeenCalledWith("s");
});

test("before a sequel: three ways on, and nothing offered when nothing is remembered", () => {
  const open = vi.fn(), start = vi.fn();
  render(<RefresherOffer refresher={told} onOpen={open} onStart={start} onDismiss={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Catch me up" }));
  fireEvent.click(screen.getByRole("button", { name: "Remind me who’s who" }));
  fireEvent.click(screen.getByRole("button", { name: "Start reading" }));
  expect(open.mock.calls).toEqual([["story"], ["people"]]);
  expect(start).toHaveBeenCalledTimes(1);
  expect(worthOffering({ ...told, books: [{ ...told.books[0], last: [] }] })).toBe(false);
});

test("the reminder says how far it reaches, and closes with Escape", async () => {
  const close = vi.fn();
  const partly = { ...told, books: [{ ...told.books[0], state: "partly" as const, through: 5, read: 5, remembered: 5 }] };
  const { container, rerender } = render(<RefresherSheet refresher={partly} onClose={close} />);
  const sheet = screen.getByRole("dialog");
  within(sheet).getByText("You read up to chapter 5 of 12, so I stop there too.");
  within(sheet).getByText("Where things stood");
  within(sheet).getByText("Wick (sister) · Tam (Mara keeps his lamp)");
  expect(within(sheet).queryByText("Wick lit it.")).toBeNull();
  fireEvent.click(within(sheet).getByRole("button", { name: "Chapter by chapter" }));
  within(sheet).getByText("Wick lit it.");
  await axeAA(container);
  fireEvent.keyDown(sheet, { key: "Escape" });
  expect(close).toHaveBeenCalledTimes(1);
  rerender(<RefresherSheet refresher={told} onClose={close} />);
  within(screen.getByRole("dialog")).getByText("How it ended");
});

test("a maybe is asked and tells nothing; a sure one is told; a no can be taken back", async () => {
  const likely = looking("likely");
  const { container, rerender } = render(<EarlierNote id={1} earlier={likely} full />);
  expect(container.textContent).toContain("Is this the Mara from Book 1?");
  expect(container.textContent).not.toMatch(/finds the lamp|At sea|What happened there/);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "No" })); });
  expect(likely.decide).toHaveBeenCalledWith(1, match("likely"), false);
  rerender(<EarlierNote id={1} earlier={looking("name")} />);
  expect(container.textContent).toContain("Previously, in Book 1Chapter 1. Mara finds the lamp.");
  const apart = looking("apart");
  rerender(<EarlierNote id={1} earlier={apart} full />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Change that" })); });
  expect(apart.decide).toHaveBeenCalledWith(1, match("apart"), null);
  rerender(<EarlierNote id={2} earlier={looking("name")} full />);
  expect(container.textContent).toBe("");
});

test("a page of an earlier volume is checked again when it is opened, and one that is gone is not", async () => {
  const scene = { atom: 2, quote: "Mara sat.", prefix: "", name: "Mara", href: "c", files: [], full_page: true, before: "", after: "", chapter: 2 };
  const book = { ...first, entity_id: 9, name: "Mara", how: "name" as const, note: null, ties: [], events: [], scenes: [scene] };
  const history = vi.spyOn(api, "personHistory").mockResolvedValueOnce({ books: [book] }).mockResolvedValueOnce({ books: [{ ...book, scenes: [] }] });
  const epub = vi.spyOn(globalThis, "fetch");
  render(<EarlierHistory id={1} earlier={looking("name")} />);
  expect(history).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "What happened there" }));
  fireEvent.click(await screen.findByRole("button", { name: /Open the page/ }));
  await screen.findByText("That page isn’t available any more.");
  expect(epub).not.toHaveBeenCalled();
});

test("a book in no series is asked about once; one that is, again when the reading changes", async () => {
  const none: Earlier = { series: null, books: [], people: [] };
  const ask = vi.spyOn(api, "earlier").mockResolvedValue(none);
  const seen: unknown[] = [];
  function Probe({ book, version }: { book: string; version: string }) { seen.push(useEarlier(book, version, true)); return null; }
  const { rerender } = render(<Probe book="x" version="1" />);
  expect(seen[0]).toBeNull();                                                  // not known yet
  await waitFor(() => expect(seen.at(-1)).toBeUndefined());
  rerender(<Probe book="x" version="2" />);
  expect(ask).toHaveBeenCalledTimes(1);
  ask.mockResolvedValue({ series: told.series, books: [first], people: [] });
  rerender(<Probe book="b" version="2" />);
  await waitFor(() => expect((seen.at(-1) as { bookId: string }).bookId).toBe("b"));
  rerender(<Probe book="b" version="3" />);
  await waitFor(() => expect(ask).toHaveBeenCalledTimes(3));
});

test("checking a possible namesake shows only their own earlier story and makes no decision", async () => {
  const maybe = looking("likely");
  const book = { ...first, ...match("likely"), ties: [], events: [{ chapter: 1, text: "Mara apologizes." }], scenes: [] };
  vi.spyOn(api, "personHistory").mockResolvedValue({ books: [book,
    { ...book, book_id: "b", how: "name", events: [{ chapter: 2, text: "A different Mara." }] }] });
  render(<EarlierNote id={1} earlier={maybe} full />);
  fireEvent.click(screen.getByRole("button", { name: "Look back at Book 1 first" }));
  await screen.findByText("Mara apologizes.");
  expect(screen.queryByText("A different Mara.")).toBeNull();
  expect(maybe.decide).not.toHaveBeenCalled();
});
