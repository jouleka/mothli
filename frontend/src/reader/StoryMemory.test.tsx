import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";

const mocks = vi.hoisted(() => ({ graph: vi.fn(), entities: vi.fn(), character: vi.fn(), notes: vi.fn(), ingest: vi.fn() }));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import { blank } from "./atlasModel";
import { ApiError, type Atlas, entitiesFromGraph, type EntityId } from "../api";
import { CATCHING_UP, PeoplePanel, StoryPanel, titleWords, toneFor } from "./StoryMemory";
import type { SceneLookup } from "./LastScene";
import { firstNotes, noteFirst } from "../ui/firstSession";

// Hosted ids are UUIDs (ADR 0042 part 4); local ids are numbers.
const MARA = "6f1c2a7e-0b7d-4c55-9e3b-1d2f3a4b5c6d";
const CORVUS = "0a9b8c7d-6e5f-4a3b-8c2d-1e0f9a8b7c6d";

const person = (entity_id: EntityId, canonical_name: string, revealed_at: number) =>
  ({ entity_id, canonical_name, type: "character", revealed_at, aliases: [] });
const graph = (as_of_chapter: number, characters: ReturnType<typeof person>[]) =>
  ({ as_of_chapter, characters, relationships: [] });
const card = (entity_id: EntityId, name: string, ties: { entity_id: EntityId; name: string }[] = []) => ({
  as_of_chapter: 3, entity_id, name, type: "character", aliases: [], first_seen: 3, status: null,
  ties: ties.map((tie) => ({ ...tie, rel_type: "friend", label: "walks with", direction: "out" as const })),
});
const progress = (status: string) => ({ ingest_progress: 3, status, flags: [], error: null });
const missing = () => new ApiError("unknown book", 404);

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.ingest.mockResolvedValue(progress("idle"));
  // An older server's cast, as `api.entities` answers it; new tests answer entities themselves.
  mocks.entities.mockImplementation(async (book: string, bookmark: number) => entitiesFromGraph(await mocks.graph(book, bookmark)));
});

// Catches: the line about names on the page shown with no one in the cast, or a second time; or
// under a list that puts it out of sight.
test("the first cast a reader sees says, once, that names on the page can be pressed", async () => {
  localStorage.clear();
  noteFirst("began");
  const line = /^On the page, the names I know carry a dotted line/;
  mocks.graph.mockResolvedValueOnce(graph(1, [])).mockResolvedValue(graph(3, [person(MARA, "Mara", 3)]));
  const empty = render(<PeoplePanel bookId="b" bookmark={1} onAsk={() => {}} />);
  await waitFor(() => expect(mocks.graph).toHaveBeenCalled());
  await act(async () => {});
  expect(screen.queryByText(line)).toBeNull();
  expect(firstNotes().has("done:cast")).toBe(false);
  empty.unmount();
  const first = render(<PeoplePanel bookId="b" bookmark={3} onAsk={() => {}} />);
  expect((await screen.findByText(line)).previousElementSibling?.textContent).toBe("1 person in your cast");
  expect(firstNotes().has("done:cast")).toBe(true);
  first.unmount();
  render(<PeoplePanel bookId="b" bookmark={3} onAsk={() => {}} />);
  await screen.findByRole("button", { name: /Mara/ });
  expect(screen.queryByText(line)).toBeNull();
});

describe("the cast and the story with hosted ids", () => {
  test("a UUID goes through the cast, a person's card and a tie to the next card", async () => {
    mocks.graph.mockResolvedValue(graph(3, [person(MARA, "Mara", 3), person(CORVUS, "Corvus", 3)]));
    mocks.character.mockImplementation(async (_book: string, id: EntityId) =>
      id === MARA ? card(MARA, "Mara", [{ entity_id: CORVUS, name: "Corvus" }]) : card(CORVUS, "Corvus"));
    const { container } = render(<PeoplePanel bookId="b" bookmark={3} onAsk={() => {}} />);
    // Same chapter: the server's own order stands (a UUID says nothing about who came first).
    const names = (await screen.findAllByRole("button", { name: /Chapter 3/ })).map((item) => item.textContent);
    expect(names).toEqual(["NewMMaraChapter 3", "NewCCorvusChapter 3"]);
    const tones = [...container.querySelectorAll(".memory-avatar")].map((item) => item.className);
    expect(tones).toEqual([`memory-avatar memory-avatar--${toneFor(MARA)}`,
                           `memory-avatar memory-avatar--${toneFor(CORVUS)}`]);
    expect(tones.join(" ")).not.toMatch(/undefined|NaN/);
    fireEvent.click(screen.getByRole("button", { name: /Mara/ }));
    await screen.findByRole("heading", { name: "Mara" });
    expect(mocks.character).toHaveBeenLastCalledWith("b", MARA, 3);
    fireEvent.click(await screen.findByRole("button", { name: /Corvus/ }));
    await screen.findByRole("heading", { name: "Corvus" });
    expect(mocks.character).toHaveBeenLastCalledWith("b", CORVUS, 3);
  });

  test("a UUID in the story so far opens that person", async () => {
    mocks.notes.mockResolvedValue({
      as_of_chapter: 3, cast: [{ name: "Mara", entity_id: MARA }],
      chapters: [{ chapter_key: "k3", revealed_at: 3, title: "Down the Lamp-Hole", summary: "Mara falls.",
                   new_characters: [{ entity_id: MARA, name: "Mara" }], events: [] }],
    });
    const opened = vi.fn();
    render(<StoryPanel bookId="b" bookmark={3} onOpenPerson={opened} onAskChapter={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Mara/ }));
    expect(opened).toHaveBeenCalledWith(MARA);
  });

  test("searches only the notes up to the bookmark and keeps the latest marker on its own chapter", async () => {
    const chapter = (n: number, title: string, event: string) => ({
      chapter_key: String(n), revealed_at: n, title, summary: "A short note.", events: [event], new_characters: [],
    });
    mocks.notes.mockResolvedValue({ as_of_chapter: 2, cast: [], chapters: [
      chapter(1, "Letters", "The ship sailed."), chapter(2, "Mist", "It snowed."), chapter(3, "Later", "The ship returned."),
    ] });
    const { container } = render(<StoryPanel bookId="b" bookmark={2} onOpenPerson={vi.fn()} onAskChapter={vi.fn()} />);
    const search = await screen.findByRole("searchbox", { name: "Search chapter notes" });
    fireEvent.change(search, { target: { value: "SHIP" } });
    expect(screen.getByText("Letters")).toBeTruthy();
    expect(screen.queryByText("Later")).toBeNull();
    expect(container.querySelector(".is-latest")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(screen.getByText("The ship sailed.")).toBeTruthy();
    fireEvent.change(search, { target: { value: "" } });
    expect(container.querySelector(".is-latest")?.textContent).toContain("Mist");
  });

  test("keeps a future character out of the list and search", async () => {
    mocks.graph.mockResolvedValue(graph(1, [person(MARA, "Mara", 1), person(CORVUS, "Corvus", 2)]));
    render(<PeoplePanel bookId="b" bookmark={1} onAsk={vi.fn()} />);
    const search = await screen.findByRole("searchbox", { name: "Find a person" });
    expect(screen.queryByText("Corvus")).toBeNull();
    fireEvent.change(search, { target: { value: "Corvus" } });
    expect(screen.getByText("Nobody by that name yet.")).toBeTruthy();
  });

  test("a hosted id always gets the same colour, and a number keeps the colour it had", () => {
    expect(toneFor(MARA)).toBe(toneFor(`${MARA}`));
    // The local formula, unchanged: tones[|7n + 3| mod 5].
    expect([1, 2, 3, 4, 5, -1].map(toneFor)).toEqual(["wing", "dusk", "sky", "moss", "rose", "sky"]);
  });
});

describe("a chapter Mothli could not make notes on", () => {
  const UNREMEMBERED = "This chapter slipped past me, so I couldn’t make notes on it. You can still ask me about it whenever you like.";

  test("the story says so kindly in place of its empty summary, and only for that chapter", async () => {
    mocks.notes.mockResolvedValue({ as_of_chapter: 3, cast: [], chapters: [
      { chapter_key: "k2", revealed_at: 2, title: "Two", summary: "Mara sails.", new_characters: [], events: [] },
      { chapter_key: "k3", revealed_at: 3, title: "Three", summary: "", new_characters: [], events: [],
        unremembered: true }] });
    render(<StoryPanel bookId="b" bookmark={3} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await screen.findByText(UNREMEMBERED);
    expect(screen.getAllByText(UNREMEMBERED)).toHaveLength(1);
    expect(screen.getByText("Mara sails.")).toBeTruthy();
  });

  test("a chapter that is not marked keeps its summary, as local mode always does", async () => {
    mocks.notes.mockResolvedValue({ as_of_chapter: 1, cast: [], chapters: [
      { chapter_key: "k1", revealed_at: 1, title: "One", summary: "", new_characters: [], events: [] }] });
    render(<StoryPanel bookId="b" bookmark={1} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await screen.findByRole("heading", { name: "One" });
    expect(screen.queryByText(UNREMEMBERED)).toBeNull();
  });
});

// ADR 0044 step 5: every book has a cast and a story, built as readers reach its chapters, so
// before the first finished chapter the server answers an empty one for every book alike,
// whether or not anyone else has the same file.
const NO_ONE_YET = "No one yet. Keep reading and I’ll keep track of who’s who.";
const FIRST_CHAPTER = "Finish your first chapter and I’ll start keeping notes for you here.";

describe("a book before its first finished chapter", () => {
  test("the cast and the story show the same empty lines every book shows", async () => {
    mocks.graph.mockResolvedValue(graph(0, []));
    mocks.notes.mockResolvedValue({ as_of_chapter: 0, cast: [], chapters: [] });
    render(<PeoplePanel bookId="b" bookmark={0} place={0} onAsk={() => {}} />);
    await screen.findByText(NO_ONE_YET);
    render(<StoryPanel bookId="b" bookmark={0} place={0} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await screen.findByText(FIRST_CHAPTER);
    expect(screen.queryByText(/Try again/)).toBeNull();
    expect(screen.queryByText(CATCHING_UP)).toBeNull();
    // Nothing is behind the reader, so nobody asks whether more is on its way.
    expect(mocks.ingest).not.toHaveBeenCalled();
  });

  test("no line says this book has no notes, not even on a refusal", async () => {
    mocks.graph.mockRejectedValue(missing());
    mocks.notes.mockRejectedValue(missing());
    render(<PeoplePanel bookId="b" bookmark={3} place={3} onAsk={() => {}} />);
    await screen.findByText("I couldn’t gather the cast right now. Try again in a moment.");
    render(<StoryPanel bookId="b" bookmark={3} place={3} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await screen.findByText("I couldn’t open my notes right now. Try again in a moment.");
    expect(screen.queryByText(/for this book yet/)).toBeNull();
    expect(screen.queryByText(CATCHING_UP)).toBeNull();
  });
});

// 2026-11-20: a reader who says they have read 30 chapters waits a while for the notes to
// catch up. Whatever the reason the notes are behind, the screens show what there is and one
// line, the same every time, worked out only from what is shown: how far the notes reach and how
// far the reader is. Nothing is asked of the server for it, so it can say nothing more.
describe("notes still catching up with the reader", () => {
  test("the cast and the story show what there is, and say once that Mothli is catching up", async () => {
    mocks.graph.mockResolvedValue(graph(3, [person(MARA, "Mara", 3)]));
    mocks.notes.mockResolvedValue({ as_of_chapter: 3, cast: [], chapters: [
      { chapter_key: "k3", revealed_at: 3, title: "Three", summary: "Mara falls.", new_characters: [], events: [] }] });
    render(<PeoplePanel bookId="b" bookmark={5} place={5} onAsk={() => {}} />);
    await screen.findByText(CATCHING_UP);
    expect(screen.getByText("Mara")).toBeTruthy();
    render(<StoryPanel bookId="b" bookmark={5} place={5} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await waitFor(() => expect(screen.getAllByText(CATCHING_UP)).toHaveLength(2));
    expect(screen.getByText("Mara falls.")).toBeTruthy();
    expect(mocks.ingest).not.toHaveBeenCalled();
  });

  test("with nothing built yet, the same line takes the place of the empty lines", async () => {
    mocks.graph.mockResolvedValue(graph(0, []));
    mocks.notes.mockResolvedValue({ as_of_chapter: 0, cast: [], chapters: [] });
    render(<PeoplePanel bookId="b" bookmark={30} place={30} onAsk={() => {}} />);
    await screen.findByText(CATCHING_UP);
    expect(screen.queryByText(/No one yet/)).toBeNull();
    render(<StoryPanel bookId="b" bookmark={30} place={30} onOpenPerson={() => {}} onAskChapter={() => {}} />);
    await waitFor(() => expect(screen.getAllByText(CATCHING_UP)).toHaveLength(2));
    expect(screen.queryByText(/Finish your first chapter/)).toBeNull();
  });

  test("the line is the same whatever the server says about building", async () => {
    for (const status of ["running", "waiting", "idle", "error"]) {
      mocks.ingest.mockResolvedValue(progress(status));
      mocks.graph.mockResolvedValue(graph(2, [person(MARA, "Mara", 1)]));
      const { container, unmount } = render(<PeoplePanel bookId="b" bookmark={4} place={4} onAsk={() => {}} />);
      await screen.findByText(CATCHING_UP);
      expect(container.querySelector("[role=status]")?.textContent).toBe(CATCHING_UP);
      unmount();
    }
  });

  test("no line about limits, costs, tomorrow or anyone else, ever", () => {
    expect(CATCHING_UP).not.toMatch(/tomorrow|limit|pay|cost|plan|quota|other|someone|anyone|reader/i);
  });

  test("notes that reach the reader's place say nothing more, even mid-chapter", async () => {
    // The reader is partway into chapter 5 (the views are asked as of 5) but has finished 4.
    mocks.graph.mockResolvedValue(graph(4, [person(MARA, "Mara", 2)]));
    render(<PeoplePanel bookId="b" bookmark={5} place={4} onAsk={() => {}} />);
    await screen.findByText("Mara");
    expect(screen.queryByText(CATCHING_UP)).toBeNull();
  });
});

describe("local mode is as it was", () => {
  test("numbers sort by chapter then id, and the panel alone never shows the catching-up line", async () => {
    for (const status of ["idle", "running", "error"]) {
      mocks.ingest.mockResolvedValue(progress(status));
      mocks.graph.mockResolvedValue(graph(2, [person(7, "Zed", 2), person(3, "Ann", 2), person(9, "Bo", 1)]));
      const { unmount } = render(<PeoplePanel bookId="b" bookmark={4} onAsk={() => {}} />);
      const names = (await screen.findAllByRole("button", { name: /Chapter/ })).map((item) => item.textContent);
      expect(names).toEqual(["BBoChapter 1", "AAnnChapter 2", "ZZedChapter 2"]);
      expect(screen.queryByText(CATCHING_UP)).toBeNull();
      unmount();
    }
  });

  test("a memory that has caught up with the reader asks nothing more", async () => {
    mocks.graph.mockResolvedValue(graph(4, [person(1, "Ann", 1)]));
    mocks.character.mockResolvedValue(card(1, "Ann"));
    render(<PeoplePanel bookId="b" bookmark={4} onAsk={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: /Ann/ }));
    await screen.findByRole("heading", { name: "Ann" });
    expect(mocks.character).toHaveBeenCalledWith("b", 1, 4);
    expect(mocks.ingest).not.toHaveBeenCalled();
  });
});

// 2026-11-27: a book with front matter showed "4 CHAPTER II. The Pool of Tears", the piece's place
// in the file beside the title's own number. Now one number, the book's own, as the footer counts.
describe("chapter numbers in the story so far and the cast", () => {
  const ownNumber = (ordinal: number) => (ordinal > 2 ? `Chapter ${ordinal - 2}` : null);

  test("a card shows the book's own chapter number once, and the title without its own", async () => {
    mocks.notes.mockResolvedValue({ as_of_chapter: 5, cast: [], chapters: [
      { chapter_key: "k3", revealed_at: 3, title: "CHAPTER I. Down the Rabbit-Hole", summary: "A fall.", new_characters: [], events: [] },
      { chapter_key: "k4", revealed_at: 4, title: "CHAPTER II. The Pool of Tears", summary: "Tears.", new_characters: [], events: [] },
      { chapter_key: "k5", revealed_at: 5, title: "", summary: "A race.", new_characters: [], events: [] }] });
    const asked = vi.fn();
    const { container } = render(<StoryPanel bookId="b" bookmark={5} chapterName={ownNumber} onOpenPerson={() => {}} onAskChapter={asked} />);
    await screen.findByText("The Pool of Tears");
    expect([...container.querySelectorAll(".memory-chapter-head")].map((head) => head.textContent)).toEqual([
      "Chapter 3", "Chapter 2The Pool of Tears", "Chapter 1Down the Rabbit-Hole",
    ]);
    expect(container.querySelector(".memory-timeline-dot")).toBeNull();
    expect(screen.queryByText(/^[45]$/)).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: /Talk about this/ })[0]);
    expect(asked).toHaveBeenCalledWith("Chapter 3");
  });

  test("the cast names the chapter someone was met in the same way", async () => {
    mocks.graph.mockResolvedValue(graph(5, [person(MARA, "Mara", 4)]));
    render(<PeoplePanel bookId="b" bookmark={5} chapterName={ownNumber} onAsk={() => {}} />);
    expect(await screen.findByRole("button", { name: /Mara.*Chapter 2/ })).toBeTruthy();
  });

  test("only a title's leading chapter label is taken off", () => {
    expect(titleWords("CHAPTER IV. The Rabbit Sends in a Little Bill")).toBe("The Rabbit Sends in a Little Bill");
    expect(titleWords("Chapter 12: Home")).toBe("Home");
    expect(titleWords("Chapter Ivy Grows")).toBe("Chapter Ivy Grows");
    expect(titleWords("CHAPTER XII")).toBe("CHAPTER XII");
    expect(titleWords("The Chapter House")).toBe("The Chapter House");
  });
});

// Story atlas: places, groups and things in the same Cast tab, a name with no card, and where a
// name came up on the read pages.
describe("places, groups and things", () => {
  const entity = (entity_id: EntityId, name: string, type: string, first_seen: number, extra = {}) =>
    ({ entity_id, name, type, first_seen, aliases: [], note: null, ...extra });
  const atlas = (as_of_chapter: number, entities: ReturnType<typeof entity>[]) => ({ as_of_chapter, entities });
  const scene = (atom: number, quote: string) =>
    ({ atom, quote, prefix: "", name: "Lodge", href: `c${atom}`, files: [], full_page: false, before: "", after: "" });
  const lookup = (more: Partial<SceneLookup> = {}): SceneLookup => ({
    scope: "s", find: vi.fn(async () => ({ label: "Chapter 4", scene: scene(4, "At the Lodge."), cfi: "c" })),
    open: vi.fn(), locate: vi.fn(async (found) => ({ label: `Chapter ${found.atom}`, scene: found, cfi: "c" })), ...more,
  });
  const lodge = entity(10, "Briony Lodge", "place", 3, { aliases: ["the Lodge"] });

  test("the cast mounts one batch but searches all names immediately", async () => {
    const people = Array.from({ length: 300 }, (_, n) => entity(n + 1, "Visitor " + n, "character", 1));
    mocks.entities.mockResolvedValue(atlas(4, people));
    const { container } = render(<PeoplePanel bookId="b" bookmark={4} onAsk={vi.fn()} />);
    const more = await screen.findByRole("button", { name: /More names/ });
    const count = () => container.querySelectorAll(".memory-people li").length;
    expect(count()).toBe(24);
    fireEvent.click(more);
    expect(count()).toBe(48);
    const search = screen.getByRole("searchbox");
    fireEvent.change(search, { target: { value: "Visitor 299" } });
    expect(screen.getByRole("button", { name: /Visitor 299/ })).toBeTruthy();
    fireEvent.change(search, { target: { value: "" } });
    expect(count()).toBe(24);
  });

  test("a hidden alias stays out of Cast search while loading and after a private nickname arrives", async () => {
    const data = atlas(4, [entity(1, "Irene", "character", 2, { aliases: ["Falcon"] })]);
    mocks.entities.mockResolvedValue(data);
    let finish!: (a: Atlas) => void;
    const source = lookup({ atlas: () => new Promise(resolve => { finish = resolve; }) });
    render(<PeoplePanel bookId="b" bookmark={4} onAsk={vi.fn()} sceneLookup={source} />);
    const search = await screen.findByRole("searchbox", { name: "Find a person" });
    fireEvent.change(search, { target: { value: "Falcon" } });
    expect(screen.getByText("Nobody by that name yet.")).toBeTruthy();
    await act(async () => finish({ ...data, max_chapter: 4, relationships: [],
      personal: [{ ...blank(1, null), hidden: true, nickname: "Performer" }] }));
    expect(screen.getByText("Nobody by that name yet.")).toBeTruthy();
    fireEvent.change(search, { target: { value: "Performer" } });
    expect(screen.getByRole("button", { name: /Irene/ })).toBeTruthy();
  });

  test("going directly to a map defers unrelated roster and card requests", async () => {
    const load = vi.fn(async () => ({ ...atlas(4, [lodge]), max_chapter: 4, relationships: [], personal: [] }));
    render(<PeoplePanel bookId="b" bookmark={4} onAsk={vi.fn()} sceneLookup={lookup({ atlas: load })}
      initialConnections focusId={10} />);
    await screen.findByRole("heading", { name: "Briony Lodge" });
    expect(load).toHaveBeenCalledTimes(1);
    expect(mocks.entities).not.toHaveBeenCalled();
    expect(mocks.character).not.toHaveBeenCalled();
  });

  test("chips for the kinds there are, a count that follows them, and one search over all of them", async () => {
    mocks.entities.mockResolvedValue(atlas(4, [entity(1, "Irene Adler", "character", 2), lodge,
      entity(11, "Scotland Yard", "faction", 4), entity(12, "A later key", "object", 5)]));
    render(<PeoplePanel bookId="b" bookmark={4} onAsk={() => {}} />);
    const kinds = await screen.findByRole("group", { name: "Kinds in your cast" });
    expect([...kinds.querySelectorAll("button")].map((chip) => [chip.textContent, chip.getAttribute("aria-pressed")]))
      .toEqual([["People", "true"], ["Places", "false"], ["Groups", "false"]]);
    expect(screen.getByText(/in your cast/).textContent).toBe("1 person in your cast");
    fireEvent.click(screen.getByRole("button", { name: "Places" }));
    expect(screen.getByText(/so far/).textContent).toBe("1 place so far");
    expect(screen.getByRole("button", { name: /Briony Lodge/ })).toBeTruthy();
    expect(screen.queryByText("Irene Adler")).toBeNull();
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a person, place or thing" }), { target: { value: "the lodge" } });
    expect(screen.getByRole("button", { name: /Briony Lodge/ }).textContent).toContain("also called “the Lodge”");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Iren Adlr" } });
    expect(screen.getByText("Closest names I know so far")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Irene Adler/ })).toBeTruthy();
    // A search is over every kind, so no chip is the one shown; a chip leaves the search for its list.
    expect(kinds.querySelector('[aria-pressed="true"]')).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Places" }));
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("");
    expect(screen.getByRole("button", { name: "Places" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "later key" } });
    expect(screen.getByText("Nobody by that name yet.")).toBeTruthy();
  });

  test("a list from a later place is gone the moment the bookmark goes down", async () => {
    mocks.entities.mockResolvedValueOnce(atlas(6, [entity(1, "Irene Adler", "character", 2), lodge]));
    const { rerender } = render(<PeoplePanel bookId="b" bookmark={6} onAsk={() => {}} />);
    await screen.findByRole("group", { name: "Kinds in your cast" });
    mocks.entities.mockReturnValueOnce(new Promise(() => {}));
    rerender(<PeoplePanel bookId="b" bookmark={2} onAsk={() => {}} />);
    expect(screen.queryByText("Irene Adler")).toBeNull();
    expect(screen.getByText("Gathering everyone you’ve met…")).toBeTruthy();
  });

  test("a failed first lookup can be retried without changing the search", async () => {
    mocks.graph.mockResolvedValue(graph(3, [person(1, "Mr. Darcy", 2)]));
    const mentions = vi.fn().mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ chapters: [], next: null, matched: [] });
    render(<PeoplePanel bookId="b" bookmark={3} sceneLookup={lookup({ mentions })} onAsk={() => {}} />);
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "Wikham" } });
    fireEvent.click(screen.getByRole("button", { name: "Look through the pages I’ve read" }));
    await screen.findByText("I couldn’t check your place. Try again.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("I couldn’t find that name on the pages you’ve read.");
    expect(mentions).toHaveBeenCalledTimes(2);
    expect(mentions).toHaveBeenLastCalledWith("Wikham", expect.any(AbortSignal), { before: null });
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  test("no card: Mothli offers the read pages, and says so when the name is not there", async () => {
    mocks.graph.mockResolvedValue(graph(3, [person(1, "Mr. Darcy", 2)]));
    const mentions = vi.fn()
      .mockResolvedValueOnce({ chapters: [{ atom: 2, label: "Chapter 2", mentions: 1, scenes: [scene(2, "Wickham smiled.")] }], next: null, matched: ["Wickham"] })
      .mockResolvedValueOnce({ chapters: [], next: null, matched: [] });
    const scenes = lookup({ mentions });
    const { rerender } = render(<PeoplePanel bookId="b" bookmark={3} sceneLookup={scenes} onAsk={() => {}} />);
    fireEvent.change(await screen.findByRole("searchbox", { name: "Find a person" }), { target: { value: "Wikham" } });
    expect(screen.getByText("I don’t have a card for “Wikham” yet.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Look through the pages I’ve read" }));
    await screen.findByText("Mentions of “Wickham” on pages you’ve read");
    expect(mentions).toHaveBeenCalledWith("Wikham", expect.any(AbortSignal), { before: null });
    expect(screen.getByRole("button", { name: /Chapter 2 · named once/ })).toBeTruthy();
    rerender(<PeoplePanel bookId="b" bookmark={3} sceneLookup={scenes} onAsk={() => {}} />);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Bingly" } });
    fireEvent.click(screen.getByRole("button", { name: "Look through the pages I’ve read" }));
    await screen.findByText("I couldn’t find that name on the pages you’ve read.");
    expect(screen.queryByText(/Wickham/)).toBeNull();
  });

  test("a place's page: its glyph, when it first came up, Mothli's note and the people in it", async () => {
    mocks.entities.mockResolvedValue(atlas(4, [entity(1, "Irene Adler", "character", 2), lodge]));
    mocks.character.mockImplementation(async (_book: string, id: EntityId) => id === 10
      ? { ...card(10, "Briony Lodge"), type: "place", note: "Irene has departed.",
          related: [{ entity_id: 1, name: "Irene Adler" }, { entity_id: 99, name: "Someone later" }] }
      : card(1, "Irene Adler"));
    const asked = vi.fn();
    const { container } = render(<PeoplePanel bookId="b" bookmark={4} focusId={10} sceneLookup={lookup()} onAsk={asked} />);
    await screen.findByRole("heading", { name: "Briony Lodge" });
    expect(container.querySelector(".memory-person-head .memory-avatar svg")).toBeTruthy();
    expect(screen.getByText("First came up in chapter 3")).toBeTruthy();
    expect(screen.getByText("Last I noted: Irene has departed.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Where did this last come up?" })).toBeTruthy();
    expect(screen.queryByText("Someone later")).toBeNull();
    expect(screen.queryByText(/No connections yet/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ask Mothli about Briony Lodge" }));
    expect(asked).toHaveBeenCalledWith("Briony Lodge", "place");
    fireEvent.click(within(screen.getByRole("region", { name: "In my notes with" })).getByRole("button", { name: /Irene Adler/ }));
    await screen.findByText("You met them in chapter 3");
  });

  test("earlier appearances: one row a chapter, noted or not, a page at a time, each opening its scene", async () => {
    mocks.entities.mockResolvedValue(atlas(4, [entity(1, "Irene Adler", "character", 2), lodge]));
    mocks.character.mockResolvedValue({ ...card(10, "Briony Lodge"), type: "place" });
    const history = vi.fn()
      .mockResolvedValueOnce({ next: 3, first: { atom: 3, scene: scene(3, "First, the Lodge.") }, chapters: [
        { atom: 9, label: "Chapter 9", mentions: 6, events: ["A spoiler from past the bookmark."], scenes: [scene(9, "Nine.")] },
        { atom: 4, label: "Chapter 4", mentions: 2, events: ["Irene leaves the Lodge."], scenes: [scene(4, "Four, first."), scene(4, "Four, last.")] }] })
      .mockResolvedValueOnce({ next: null, first: null, chapters: [
        { atom: 3, label: "Chapter 3", mentions: 1, events: [], scenes: [scene(3, "First, the Lodge.")] }] });
    const scenes = lookup({ history });
    const { container } = render(<PeoplePanel bookId="b" bookmark={4} focusId={10} sceneLookup={scenes} onAsk={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Where did this last come up?" }));
    fireEvent.click(await screen.findByRole("button", { name: "Earlier appearances" }));
    const row = await screen.findByRole("button", { name: /Chapter 4 · named 2 times.*In my notes: Irene leaves the Lodge\./ });
    expect(screen.getByRole("button", { name: /Chapter 9 · named 6 times/ }).textContent).not.toContain("spoiler");
    expect([...container.querySelectorAll(".memory-mark")].map((mark) => mark.className))
      .toEqual(["memory-mark", "memory-mark is-noted"]);
    fireEvent.click(screen.getByRole("button", { name: "Show earlier" }));
    await screen.findByRole("button", { name: /Chapter 3 · named once/ });
    expect(history).toHaveBeenLastCalledWith(10, expect.any(AbortSignal), { together: null, before: 3 });
    fireEvent.click(row);
    await waitFor(() => expect(scenes.open).toHaveBeenCalled());
    const [opened, trail] = (scenes.open as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(opened.scene.quote).toBe("Four, first.");
    expect(trail.scenes.map((item: { quote: string }) => item.quote)).toEqual(["Nine.", "Four, last.", "Four, first.", "First, the Lodge."]);
    expect(trail.at).toBe(2);
    fireEvent.click(screen.getByRole("button", { name: "First came up in chapter 3" }));
    await waitFor(() => expect(scenes.open).toHaveBeenLastCalledWith(expect.objectContaining({ label: "Chapter 3" })));
  });

  test("together with someone: the pages that name both, a stale request stopped, and a way back", async () => {
    mocks.entities.mockResolvedValue(atlas(4, [entity(1, "Irene Adler", "character", 2),
      entity(2, "Sherlock Holmes", "character", 1), lodge]));
    mocks.character.mockResolvedValue({ ...card(10, "Briony Lodge"), type: "place" });
    const signals: AbortSignal[] = [];
    const history = vi.fn(async (_id: EntityId, signal: AbortSignal, opts?: { together?: EntityId | null }) => {
      signals.push(signal);
      if (!opts?.together) return new Promise<never>(() => {});
      return { next: null, first: null, chapters: [] };
    });
    render(<PeoplePanel bookId="b" bookmark={4} focusId={10} sceneLookup={lookup({ history })} onAsk={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Where did this last come up?" }));
    fireEvent.click(await screen.findByRole("button", { name: "Earlier appearances" }));
    fireEvent.click(screen.getByRole("button", { name: "Together with…" }));
    fireEvent.change(screen.getAllByRole("searchbox", { name: "Find a person" })[0], { target: { value: "sherlok" } });
    const choices = within(screen.getByRole("group", { name: "People you’ve met" })).getAllByRole("button");
    expect(choices.map((choice) => choice.textContent)).toEqual(["SHSherlock Holmes"]);
    fireEvent.click(choices[0]);
    expect(screen.getByText("Pages that name both Briony Lodge and Sherlock Holmes")).toBeTruthy();
    await screen.findByText("I couldn’t find a page you’ve read that names both.");
    expect(history).toHaveBeenLastCalledWith(10, expect.any(AbortSignal), { together: 2, before: null });
    expect(signals[0].aborted).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Back to all appearances" }));
    expect(screen.getByRole("button", { name: "Together with…" })).toBeTruthy();
  });
});

test("Cast keeps ambiguous first names whole even when search filters out the other match", async () => {
  mocks.graph.mockResolvedValue(graph(3, [person(MARA, "John Knightley", 3), person(CORVUS, "John Smith", 3)]));
  mocks.character.mockResolvedValue(card(MARA, "John Knightley"));
  const ask = vi.fn();
  render(<PeoplePanel bookId="b" bookmark={3} onAsk={ask} />);
  fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "Knightley" } });
  fireEvent.click(await screen.findByRole("button", { name: /John Knightley/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Ask Mothli about John Knightley" }));
  expect(ask).toHaveBeenCalledWith("John Knightley", "character");
});

test("interrupted memory keeps the cast visible, resumes once and refreshes on recovery", async () => {
  const memoryStatus = vi.fn().mockResolvedValueOnce({ ...progress("interrupted"), message: "I couldn’t finish my notes." })
    .mockResolvedValue({ ...progress("idle"), ingest_progress: 4 });
  const retryIngest = vi.fn().mockResolvedValue({ status: "running" });
  const full = [person(MARA, "Mara", 1), person(CORVUS, "Corvus", 4)];
  mocks.graph.mockResolvedValueOnce(graph(3, full.slice(0, 1))).mockResolvedValue(graph(4, full));
  Object.assign(mocks, { memoryStatus, retryIngest });
  try {
    render(<PeoplePanel bookId="b" bookmark={4} place={4} onAsk={() => {}} />);
    await screen.findByText(/My notes reach Chapter 3/);
    expect(screen.getByText("Mara")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Corvus");
    expect(retryIngest).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  } finally {
    Reflect.deleteProperty(mocks, "memoryStatus");
    Reflect.deleteProperty(mocks, "retryIngest");
  }
});

test("a gap recap waits for the server, stays searchable and disappears on rewind", async () => {
  const gap = { chapter_key: "k2", revealed_at: 2, title: "Home", summary: "", events: [],
    new_characters: [], unremembered: true };
  const payload = (recovery: string) => ({ as_of_chapter: 2, cast: [], chapters: [
    { ...gap, chapter_key: "k1", revealed_at: 1, title: "The river", unremembered: false, summary: "Mara sails." },
    { ...gap, recovery, recovered_summary: "Mara visits her father." },
  ] });
  mocks.notes.mockResolvedValueOnce(payload("available")).mockResolvedValueOnce(payload("waiting"))
    .mockResolvedValueOnce(payload("recovered")).mockResolvedValue({ as_of_chapter: 1, chapters: [] });
  const retryIngest = vi.fn().mockResolvedValue({ status: "waiting" });
  Object.assign(mocks, { retryIngest });
  const panel = (bookmark: number, refresh = 0) =>
    <StoryPanel bookId="b" bookmark={bookmark} refresh={refresh} onOpenPerson={vi.fn()} onAskChapter={vi.fn()} />;
  try {
    const view = render(panel(2));
    fireEvent.click(await screen.findByRole("button", { name: "Make a recap" }));
    expect(retryIngest).toHaveBeenCalledWith("b", 2);
    await screen.findByText(/rereading this chapter/);
    expect(screen.queryByText(/visits her father/)).toBeNull();
    view.rerender(panel(2, 1));
    await screen.findByText("Mara visits her father.");
    fireEvent.change(screen.getByLabelText("Search chapter notes"), { target: { value: "father" } });
    expect(screen.getByText("Mara visits her father.")).toBeTruthy();
    expect(screen.queryByText("Mara sails.")).toBeNull();
    view.rerender(panel(1));
    expect(screen.queryByText("Mara visits her father.")).toBeNull();
  } finally {
    Reflect.deleteProperty(mocks, "retryIngest");
  }
});
