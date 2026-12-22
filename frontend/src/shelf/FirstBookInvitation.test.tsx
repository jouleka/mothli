/** A new reader's first book: Mothli's one invitation about it on the shelf, shown once, with an
 * equal way to just keep reading. The plan sheet is a stand-in here (its own tests are
 * PlanSheet.test.tsx). */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  books: vi.fn(),
  importBook: vi.fn(),
  classics: vi.fn(),
  plan: vi.fn(),
  homeConversation: vi.fn(),
  manifest: vi.fn(),
  owner: vi.fn(),
}));
vi.mock("../api", () => ({
  api: {
    books: mocks.books,
    importBook: mocks.importBook,
    classics: mocks.classics,
    plan: mocks.plan,
    homeConversation: mocks.homeConversation,
    manifest: mocks.manifest,
  },
  ApiError: class ApiError extends Error {
    status = 0;
  },
}));
vi.mock("../pwa/offline", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../pwa/offline")>()),
  activeOfflineOwner: mocks.owner,
}));
vi.mock("./PlanSheet", async (importOriginal) => {
  const { createElement: h } = await import("react");
  const { createPortal } = await import("react-dom");
  return {
    ...(await importOriginal<typeof import("./PlanSheet")>()),
    PlanSheet: ({ onClose, onJoined }: { onClose: () => void; onJoined?: (plan: unknown) => void }) =>
      createPortal(
        h("div", { role: "dialog", "aria-modal": "true", "aria-label": "The plan" },
          h("button", { type: "button", onClick: () => onJoined?.({ state: "paying" }) }, "Pay"),
          h("button", { type: "button", onClick: onClose }, "Close the sheet")),
        document.body),
  };
});

import { keepQuestion } from "../ui/keptQuestion";
import { type MothliStanding, setMothliStanding } from "../ui/mothliStanding";
import { firstNotes, noteFirst } from "../ui/firstSession";
import { FIRST_BOOK_AFTER_TITLE, KEEP_READING_FREE } from "./FirstBookInvitation";
import { Shelf } from "./Shelf";

const session = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
  expires_at: "2099-01-01T00:00:00+00:00",
  chat: true,
};
const PRIDE = { book_id: "p1", title: "Pride and Prejudice", author: "Jane Austen" };
const invitation = () => document.querySelector<HTMLElement>("section.ml-first-invite");
/* By class rather than by role: a role query over the whole shelf is slow enough to time out. */
const findInvitation = () =>
  waitFor(() => {
    const card = invitation();
    if (!card) throw new Error("no invitation yet");
    return card;
  });
const talkButtons = () =>
  Array.from(document.querySelectorAll("button")).filter((button) => button.textContent === "Talk with Mothli");
const shelf = () => render(<Shelf onOpen={() => {}} session={session} />);
/** The shelf has settled: its books are listed. */
const settled = () => screen.findByRole("button", { name: "Pride and Prejudice, Jane Austen" });

beforeEach(() => {
  localStorage.clear();
  mocks.owner.mockReturnValue("reader-a");
  mocks.books.mockReset().mockResolvedValue([PRIDE]);
  mocks.importBook.mockReset().mockResolvedValue({});
  mocks.classics.mockReset().mockRejectedValue(new Error("no catalogue"));
  mocks.plan.mockReset().mockRejectedValue(new Error("no plan here"));
  mocks.homeConversation.mockReset().mockResolvedValue({ turns: [] });
  mocks.manifest.mockReset().mockResolvedValue({ content_language: "en", atoms: [] });
  setMothliStanding({ state: "new", why: null });
});
afterEach(() => {
  setMothliStanding(null);
});

describe("the first book's invitation", () => {
  // Catches: the pitch drifting into price, numbers, technology or guilt.
  test("speaks of the reader's book in Mothli's voice, with no price, number or technology", async () => {
    const { container } = shelf();
    const card = await findInvitation();
    // A named region on the shelf, read out by its own words.
    expect(screen.getByRole("region", { name: /^Ooh, Pride and Prejudice\s*!/ })).toBe(card);
    expect(card.querySelector("p")?.textContent).toBe(`Ooh, Pride and Prejudice! ${FIRST_BOOK_AFTER_TITLE}`);
    expect(card.textContent).not.toMatch(/\d|\$|€|£/);
    expect(card.textContent).not.toMatch(/\bAI\b|the chat|model|trial|credits?|unlimited|only|left|hurry/i);
    expect(within(card).getByRole("button", { name: "Talk with Mothli" })).toBeTruthy();
    expect(within(card).getByRole("button", { name: KEEP_READING_FREE })).toBeTruthy();
    // Nothing is blocked: the books and the reading are all still there.
    expect(screen.getByRole("button", { name: "Start reading" })).toBeTruthy();
    expect(await axeAA(container)).toHaveNoViolations();
  });

  // Catches: a reader who said no being asked again, here or next visit.
  test("Keep reading for free closes it for good, and focus carries on to the book", async () => {
    const first = shelf();
    await findInvitation();
    fireEvent.click(screen.getByRole("button", { name: KEEP_READING_FREE }));
    expect(invitation()).toBeNull();
    await waitFor(() => expect(document.activeElement?.textContent).toBe("Start reading"));
    first.unmount();
    shelf();
    await settled();
    expect(invitation()).toBeNull();
  });

  // Catches: two invitations on a new reader's first visit (the card and the home chat's).
  test("the first visit has one invitation: one Talk with Mothli, the home box still there", async () => {
    shelf();
    const card = await findInvitation();
    await screen.findByLabelText("Ask Mothli about your books");
    expect(talkButtons()).toHaveLength(1);
    expect(card.contains(talkButtons()[0])).toBe(true);
    fireEvent.click(within(card).getByRole("button", { name: KEEP_READING_FREE }));
    // Closed: the home chat shows its own invitation again, as before.
    await waitFor(() => expect(talkButtons()).toHaveLength(1));
    expect(invitation()).toBeNull();
  });

  test("a question typed at home is kept as usual, and the card goes, used up", async () => {
    const first = shelf();
    await findInvitation();
    fireEvent.change(await screen.findByLabelText("Ask Mothli about your books"), { target: { value: "Who is Mr Darcy?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(invitation()).toBeNull());
    expect(await screen.findByText("Who is Mr Darcy?")).toBeTruthy();
    first.unmount();
    localStorage.removeItem(Object.keys(localStorage).find((key) => key.startsWith("mothli.keptQuestion:"))!);
    shelf();
    await settled();
    expect(invitation()).toBeNull();
  });

  test("Escape closes it too", async () => {
    shelf();
    const card = await findInvitation();
    fireEvent.keyDown(card, { key: "Escape" });
    expect(invitation()).toBeNull();
  });

  // Catches: the card shown again because the reader neither joined nor said no.
  test("it is shown once, even when the reader pressed nothing", async () => {
    const first = shelf();
    await findInvitation();
    first.unmount();
    shelf();
    await settled();
    expect(invitation()).toBeNull();
  });

  test("once is per reader: another reader on this device still sees theirs", async () => {
    const first = shelf();
    await findInvitation();
    first.unmount();
    mocks.owner.mockReturnValue("reader-b");
    shelf();
    expect(await findInvitation()).toBeTruthy();
  });

  test("the first button opens the plan sheet; closing it without joining closes the card", async () => {
    shelf();
    const card = await findInvitation();
    fireEvent.click(within(card).getByRole("button", { name: "Talk with Mothli" }));
    // Escape inside the sheet is the sheet's, not the card's.
    fireEvent.keyDown(await screen.findByRole("dialog", { name: "The plan" }), { key: "Escape" });
    expect(invitation()).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close the sheet" }));
    await waitFor(() => expect(invitation()).toBeNull());
    expect(screen.queryByRole("dialog", { name: "The plan" })).toBeNull();
  });

  test("joining takes the card away", async () => {
    shelf();
    const card = await findInvitation();
    fireEvent.click(within(card).getByRole("button", { name: "Talk with Mothli" }));
    fireEvent.click(await screen.findByRole("button", { name: "Pay" }));
    fireEvent.click(screen.getByRole("button", { name: "Close the sheet" }));
    await waitFor(() => expect(invitation()).toBeNull());
  });

  // Catches: a sign-up pitch to a reader who has or had Mothli, or where the server told nothing.
  test.each([
    [{ state: "paying", why: null }],
    [{ state: "ended", why: "plan" }],
    [null],
  ] as [MothliStanding | null][])("never for a reader standing %j", async (standing) => {
    setMothliStanding(standing);
    shelf();
    await settled();
    expect(invitation()).toBeNull();
    expect(screen.queryByText(KEEP_READING_FREE)).toBeNull();
  });

  test("never on a server without Mothli's chat", async () => {
    render(<Shelf onOpen={() => {}} session={{ ...session, chat: false }} />);
    await settled();
    expect(invitation()).toBeNull();
  });

  test("not on an empty shelf; it comes with the first book the reader adds", async () => {
    mocks.books.mockResolvedValue([]);
    const { container } = shelf();
    await screen.findByText("Make yourself at home.");
    expect(screen.queryByText(KEEP_READING_FREE)).toBeNull();
    mocks.books.mockResolvedValue([PRIDE]);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File([new Uint8Array([1])], "pride.epub", { type: "application/epub+zip" })] } });
    });
    expect(await findInvitation()).toBeTruthy();
  });

  // Catches: the card laid over a question the reader asked anyway and is kept for them.
  test.each([["home"], [{ book: "p1" }]] as const)("not over a kept question (%j), and not used up", async (scope) => {
    keepQuestion(scope, "Who is Mr Darcy?");
    const first = shelf();
    await settled();
    expect(invitation()).toBeNull();
    first.unmount();
    localStorage.removeItem(Object.keys(localStorage).find((key) => key.startsWith("mothli.keptQuestion:"))!);
    shelf();
    expect(await findInvitation()).toBeTruthy();
  });
});

describe("Things to try", () => {
  const card = () => screen.queryByRole("region", { name: "Things to try" });
  const rows = () => within(card()!).getAllByRole("listitem").map((row) =>
    `${row.textContent}${within(row).queryByRole("img", { name: "Done" }) ? " (done)" : ""}`);

  // Catches: two cards for a new reader, or today's invitation changed by the new one.
  test("wait until the invitation is gone; without the taste, nothing about the cast", async () => {
    noteFirst("began");
    shelf();
    await findInvitation();
    await waitFor(() => expect(mocks.manifest).toHaveBeenCalled());
    await act(async () => {});
    expect(card()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: KEEP_READING_FREE }));
    expect(rows()).toEqual(["Look up a word", "Save a line you like"]);
    cleanup();
    setMothliStanding(null);
    render(<Shelf onOpen={() => {}} />);   // local mode: no plans, so nothing to wait for
    await waitFor(() => expect(rows()).toEqual(
      ["Look up a word", "See who’s who in your book", "Press a name on the page", "Save a line you like"]));
  });

  // Catches: the card for a reader who is not new; the plan asked for beside a free taste; a row
  // that leads nowhere; a card that stays with nothing left to do.
  test("with the taste on offer they take the invitation's place, and go when all are ticked", async () => {
    setMothliStanding({ state: "new", why: null, taste: { book_id: null, through: null } });
    const before = shelf();
    await settled();
    await act(async () => {});
    expect(card()).toBeNull();
    expect(firstNotes().size).toBe(0);   // books on the shelf: not a new reader
    before.unmount();
    noteFirst("began");
    noteFirst("done:word");
    const onOpen = vi.fn();
    render(<Shelf onOpen={onOpen} session={session} />);
    await waitFor(() => expect(card()).toBeTruthy());
    expect(invitation()).toBeNull();
    expect(Object.keys(localStorage).filter((key) => key.startsWith("mothli.firstBookInvitation"))).toEqual([]);
    expect(rows()).toEqual(["Look up a word (done)", "See who’s who in your book", "Save a line you like"]);
    expect(card()!.textContent).toContain("1 of 3");
    expect(await axeAA(card()!)).toHaveNoViolations();
    fireEvent.click(within(card()!).getByRole("button", { name: "See who’s who in your book" }));
    expect(onOpen).toHaveBeenCalledWith("p1", "cast");
    act(() => (["done:cast", "done:line"] as const).forEach(noteFirst));
    expect(card()).toBeNull();
  });

  // Catches: one failed request ending the card for good, or Hide not lasting.
  test("a visit with nothing to offer does not end them; Hide does", async () => {
    setMothliStanding({ state: "ended", why: "plan" });
    noteFirst("began");
    noteFirst("done:line");
    mocks.manifest.mockRejectedValueOnce(new Error("busy"));
    const visit = async () => {
      cleanup();
      shelf();
      await settled();
      await act(async () => {});
    };
    await visit();
    expect(card()).toBeNull();
    await visit();
    expect(rows()).toEqual(["Look up a word", "Save a line you like (done)"]);
    fireEvent.click(within(card()!).getByRole("button", { name: "Hide Things to try" }));
    expect(card()).toBeNull();
    await visit();
    expect(card()).toBeNull();
  });
});
