import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { reportReaderPagePress } from "./readerPagePress";
import { NameCard } from "./NameCard";

const mocks = vi.hoisted(() => ({ character: vi.fn() }));
vi.mock("../api", () => ({ api: { character: mocks.character } }));

const dmitri = { entity_id: 2, canonical_name: "Dmitri Karamazov", aliases: ["Mitya"], type: "character", revealed_at: 2 };
const anchor = { left: 100, top: 100, right: 160, bottom: 120 };

beforeEach(() => {
  mocks.character.mockReset();
});

describe("the card for a tapped name", () => {
  test("says who it is from what is already known, then adds connections", async () => {
    mocks.character.mockResolvedValue({
      as_of_chapter: 20,
      entity_id: 2,
      name: "Dmitri Karamazov",
      type: "character",
      aliases: ["Mitya"],
      first_seen: 2,
      status: null,
      ties: [{ entity_id: 1, name: "Fyodor Pavlovich", rel_type: "family", label: "his father", direction: "out" }],
    });
    render(<NameCard bookId="kar" bookmark={36} person={dmitri} anchor={anchor} onAsk={() => {}} onMore={() => {}} onClose={() => {}} />);
    const card = screen.getByRole("dialog", { name: "Dmitri Karamazov" });
    expect(card.textContent).toContain("Also called Mitya.");
    expect(card.textContent).toContain("You met them in chapter 2.");
    expect(mocks.character).toHaveBeenCalledWith("kar", 2, 36);
    await waitFor(() => expect(card.textContent).toContain("his father"));
  });

  test("takes the keyboard focus, and again when a second name is tapped", () => {
    mocks.character.mockRejectedValue(new Error("offline"));
    const card = (at: typeof anchor) => (
      <><button>page</button><NameCard bookId="kar" bookmark={36} person={dmitri} anchor={at} onAsk={() => {}} onMore={() => {}} onClose={() => {}} /></>
    );
    const { rerender } = render(card(anchor));
    expect(document.activeElement).toBe(screen.getByRole("dialog"));
    screen.getByText("page").focus();
    rerender(card({ ...anchor, top: 300, bottom: 320 }));
    expect(document.activeElement).toBe(screen.getByRole("dialog"));
  });

  test("a place says when it first came up and asks where it last came up, without a history", async () => {
    mocks.character.mockRejectedValue(new Error("offline"));
    const lodge = { entity_id: 9, canonical_name: "Briony Lodge", aliases: [], type: "place", revealed_at: 3 };
    const scene = { atom: 3, quote: "At the Lodge.", prefix: "At the ", name: "Lodge", href: "c3", files: [], full_page: false, before: "", after: "" };
    const sceneLookup = { scope: "s", find: vi.fn(async () => ({ label: "Chapter 3", scene, cfi: "c" })), open: vi.fn(), history: vi.fn(), locate: vi.fn() };
    render(<NameCard bookId="b" bookmark={4} person={lodge} sceneLookup={sceneLookup} anchor={anchor} onAsk={() => {}} onMore={() => {}} onClose={() => {}} />);
    expect(screen.getByRole("dialog").textContent).toContain("First came up in chapter 3.");
    await userEvent.setup().click(screen.getByRole("button", { name: "Where did this last come up?" }));
    await screen.findByText("At the Lodge.");
    expect(screen.getByRole("button", { name: "Jump to scene" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Earlier appearances" })).toBeNull();
    expect(sceneLookup.history).not.toHaveBeenCalled();
  });

  test("never shows details stamped later than the reader's place", async () => {
    mocks.character.mockResolvedValue({
      as_of_chapter: 90,
      entity_id: 2,
      name: "Dmitri Karamazov",
      type: "character",
      aliases: [],
      first_seen: 2,
      status: null,
      ties: [{ entity_id: 7, name: "A later secret", rel_type: "other", label: "spoiler", direction: "out" }],
    });
    render(<NameCard bookId="kar" bookmark={36} person={dmitri} anchor={anchor} onAsk={() => {}} onMore={() => {}} onClose={() => {}} />);
    await waitFor(() => expect(mocks.character).toHaveBeenCalled());
    expect(screen.getByRole("dialog").textContent).not.toContain("spoiler");
  });

  test("keeps inside presses and dismisses for page presses, shell presses and the close button", async () => {
    mocks.character.mockRejectedValue(new Error("offline"));
    const close = vi.fn();
    render(<><div data-testid="book" /><NameCard bookId="kar" bookmark={36} person={dmitri}
      anchor={anchor} onAsk={() => {}} onMore={() => {}} onClose={close} /></>);
    const card = screen.getByRole("dialog");
    fireEvent.pointerDown(card);
    expect(close).not.toHaveBeenCalled();
    reportReaderPagePress(screen.getByTestId("book"));
    expect(close).toHaveBeenCalledTimes(1);
    fireEvent.pointerDown(document.body);
    expect(close).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("button", { name: "Close character card" }));
    expect(close).toHaveBeenCalledTimes(3);
  });

  test("hands off to Mothli or the cast page, and closes on Escape", async () => {
    const user = userEvent.setup();
    mocks.character.mockRejectedValue(new Error("offline"));
    const onAsk = vi.fn();
    const onMore = vi.fn();
    const onClose = vi.fn();
    render(<NameCard bookId="kar" bookmark={36} person={dmitri} anchor={anchor} onAsk={onAsk} onMore={onMore} onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "Ask Mothli about Dmitri" }));
    expect(onAsk).toHaveBeenCalledWith("Dmitri Karamazov");
    await user.click(screen.getByRole("button", { name: "More" }));
    expect(onMore).toHaveBeenCalledWith(2);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

test("a title alone never becomes the name on the card or in the question", async () => {
  mocks.character.mockRejectedValue(new Error("offline"));
  const ask = vi.fn();
  const person = { ...dmitri, canonical_name: "Mr Knightley", aliases: ["Mr."] };
  render(<NameCard bookId="emma" bookmark={3} person={person} anchor={anchor} calledAs="Mr."
    onAsk={ask} onMore={vi.fn()} onClose={vi.fn()} />);
  await userEvent.setup().click(screen.getByRole("button", { name: "Ask Mothli about Mr Knightley" }));
  expect(ask).toHaveBeenCalledWith("Mr Knightley");
});
