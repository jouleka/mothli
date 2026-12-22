/** Shelf import-failure behavior: the error strip shows the server's human message (not raw
 * status + JSON), and the file input resets so re-selecting the same file retries. */
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const mocks = vi.hoisted(() => ({
  books: vi.fn(),
  importBook: vi.fn(),
  classics: vi.fn(),
  addClassic: vi.fn(),
  recollections: vi.fn(), signedInPlaces: vi.fn(),
  deleteBook: vi.fn(),
  plan: vi.fn(),
}));
vi.mock("../api", () => ({
  api: {
    books: mocks.books,
    deleteBook: mocks.deleteBook,
    importBook: mocks.importBook,
    classics: mocks.classics,
    addClassic: mocks.addClassic,
    recollections: mocks.recollections,
    signedInPlaces: mocks.signedInPlaces,
    plan: mocks.plan,
  },
  ApiError: class ApiError extends Error {
    status = 0;
  },
}));

import { api } from "../api";
import { streakName } from "../journey/journey";
import { firstNotes } from "../ui/firstSession";
import { setMothliStanding } from "../ui/mothliStanding";
import { ENTRY_LABEL } from "../history/words";
import { Shelf } from "./Shelf";
import { keptWithoutPlan } from "./SignIn";
import { planDay } from "./YourPlan";

beforeEach(() => {
  localStorage.clear();
  mocks.books.mockReset().mockResolvedValue([]);
  mocks.importBook.mockReset();
  mocks.classics.mockReset().mockRejectedValue(new Error("no catalogue"));
  mocks.addClassic.mockReset();
  mocks.recollections.mockReset().mockRejectedValue(new Error("not kept"));
  mocks.signedInPlaces.mockReset().mockResolvedValue([]);
  mocks.plan.mockReset().mockRejectedValue(new Error("no plan here"));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function selectFile(input: HTMLInputElement) {
  const f = new File([new Uint8Array([1, 2, 3])], "junk.epub", {
    type: "application/epub+zip",
  });
  fireEvent.change(input, { target: { files: [f] } });
}

describe("Shelf import failure", () => {
  test("shows the server's message, not raw status + JSON", async () => {
    mocks.importBook.mockRejectedValue(
      new Error("not a readable EPUB: BadZipFile"),
    );
    const { container } = render(<Shelf onOpen={() => {}} />);
    const input = container.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    selectFile(input);
    await screen.findByText(/not a readable EPUB/);
    // no raw Error-toString scaffolding in the user-facing strip
    expect(screen.queryByText(/^⚠ Error:/)).toBeNull();
  });

  // NOTE: the input-value reset (re-selecting the SAME file must re-fire onChange) is not
  // representable in jsdom — a file input's .value is always "" there — so that behavior is
  // covered by live browser verification, not a unit test.
});

describe("a server without Mothli's chat", () => {
  const signedIn = {
    user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
    expires_at: "2099-01-01T00:00:00+00:00",
  };

  // Catches: the home chat (or its invitation) shown on a hosted server that said it has no chat,
  // or the home conversation asked for there, where it can only fail.
  test("shows no home chat and asks nothing about one", async () => {
    const homeConversation = vi.fn(async () => ({ turns: [] }));
    (api as Record<string, unknown>).homeConversation = homeConversation;
    try {
      const { container } = render(<Shelf onOpen={() => {}} session={{ ...signedIn, chat: false }} />);
      await screen.findByText("Make yourself at home.");
      expect(homeConversation).not.toHaveBeenCalled();
      expect(screen.queryByLabelText("Ask Mothli about your books")).toBeNull();
      expect(screen.queryByText(/Ask me “wait, who was that\?”/)).toBeNull();
      // Reading stays: a book can still be added.
      expect(container.querySelector('input[type="file"]')).toBeTruthy();
    } finally {
      delete (api as Record<string, unknown>).homeConversation;
    }
  });

  test("a server with the chat still has the home chat, as before", async () => {
    const homeConversation = vi.fn(async () => ({ turns: [] }));
    (api as Record<string, unknown>).homeConversation = homeConversation;
    try {
      render(<Shelf onOpen={() => {}} session={{ ...signedIn, chat: true }} />);
      await waitFor(() => expect(homeConversation).toHaveBeenCalled());
      expect(await screen.findByText(/Ask me “wait, who was that\?”/)).toBeTruthy();
    } finally {
      delete (api as Record<string, unknown>).homeConversation;
    }
  });
});

// The plan walk of 23 November 2026.
describe("what the shelf offers, by where the reader stands", () => {
  const signedIn = {
    user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
    expires_at: "2099-01-01T00:00:00+00:00",
    chat: true,
  };
  const ASK_A_NAME = "Ask me about a name or a scene and I’ll answer from the pages you’ve read.";
  const ASK_WHO = "Ask me “wait, who was that?” whenever you like. I’ll write back in the margin.";
  beforeEach(() => {
    (api as Record<string, unknown>).homeConversation = vi.fn(async () => ({ turns: [] }));
  });
  afterEach(() => {
    delete (api as Record<string, unknown>).homeConversation;
    setMothliStanding(null);
    sessionStorage.clear();
  });

  // Catches: a chat promised beside the invitation to a reader who cannot have one (M2), new
  // (ADR 0046: Mothli is the plan from the first question) or ended.
  test("a reader without the plan is not offered a chat by the book card, the empty shelf or Meet Mothli", async () => {
    for (const standing of [{ state: "new", why: null }, { state: "ended", why: "plan" }]) {
      setMothliStanding(standing);
      mocks.books.mockResolvedValue([{ book_id: "b1", title: "The Lantern", author: "Ada Example" }]);
      const withBook = render(<Shelf onOpen={() => {}} session={signedIn} />);
      expect(await screen.findByText("This one is ready when you are.")).toBeTruthy();
      expect(screen.queryByText(ASK_A_NAME)).toBeNull();
      withBook.unmount();
      mocks.books.mockResolvedValue([]);
      const empty = render(<Shelf onOpen={() => {}} session={signedIn} />);
      expect(await screen.findByText("Make yourself at home.")).toBeTruthy();
      expect(screen.queryByText(ASK_WHO)).toBeNull();
      expect(screen.getByText("I only ever know the pages you’ve read, so I can’t spoil anything.")).toBeTruthy();
      const guide = document.getElementById("companion-guide")!;
      expect(Array.from(guide.querySelectorAll("li")).map((item) => item.textContent)).toEqual([
        "Read your book, at your pace.", "Keep the good bits in your notebook."]);
      empty.unmount();
    }
  });

  test("a reader who can talk is still offered it, as before", async () => {
    setMothliStanding({ state: "paying", why: null });
    mocks.books.mockResolvedValue([{ book_id: "b1", title: "The Lantern", author: "Ada Example" }]);
    const withBook = render(<Shelf onOpen={() => {}} session={signedIn} />);
    expect(await screen.findByText(ASK_A_NAME)).toBeTruthy();
    withBook.unmount();
    mocks.books.mockResolvedValue([]);
    render(<Shelf onOpen={() => {}} session={signedIn} />);
    expect(await screen.findByText(ASK_WHO)).toBeTruthy();
    expect(Array.from(document.getElementById("companion-guide")!.querySelectorAll("li")).map((item) => item.textContent))
      .toEqual(["Read your book, at your pace.", "Ask me “wait, who was that?”", "Keep the good bits in your notebook."]);
  });

  // Catches: the account kept but not the plan, and the reader told nothing on the shelf (M1).
  test("after Keep my plan kept only the account, the shelf says so once", async () => {
    sessionStorage.setItem("mothli.kept-without-plan", "2099-12-03T10:00:00+00:00");
    const first = render(<Shelf onOpen={() => {}} session={signedIn} />);
    const said = keptWithoutPlan(planDay("2099-12-03T10:00:00+00:00"));
    expect((await screen.findByText(said)).closest("[role=status]")?.textContent).toBe(said);
    expect(said).toMatch(/^Your account is back! I couldn’t keep your plan just now, so it still ends on \d{1,2} December 2099\. You can keep it from Your account in a little while\.$/);
    first.unmount();
    render(<Shelf onOpen={() => {}} session={signedIn} />);
    await screen.findByText("Make yourself at home.");
    expect(screen.queryByText(said)).toBeNull();
  });

  test("a hosted shelf loads the book's own artwork on demand", async () => {
    mocks.books.mockResolvedValue([{ book_id: "b1", title: "The Lantern", author: "Ada Example" }]);
    const { container } = render(<Shelf onOpen={() => {}} session={signedIn} />);
    await screen.findByRole("button", { name: "The Lantern, Ada Example" });
    expect(container.querySelector(".cover-art")?.getAttribute("src")).toBe("/api/books/b1/cover");
    expect(container.querySelector(".ml-book .cover-title")?.textContent).toBe("The Lantern");
  });

  // Catches: the streak said one way here and another on the reading page (L8).
  test("the streak is said in the same words as on the reading page", async () => {
    const today = new Date();
    const key = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    localStorage.setItem("mothli.journey.days", JSON.stringify([key]));
    mocks.books.mockResolvedValue([{ book_id: "b1", title: "The Lantern", author: "Ada Example" }]);
    render(<Shelf onOpen={() => {}} session={signedIn} />);
    expect(await screen.findByText(streakName(1))).toBeTruthy();
    expect(streakName(1)).toBe("1-day streak");
    expect(streakName(3)).toBe("3-day streak");
  });
});

describe("Shelf a11y", () => {
  // Catches: the "paste your own AI key" settings coming back. Readers cannot pay with their own
  // AI account (ADR 0043), so there is no such screen, signed in or not.
  test("offers no connection settings for a reader's own AI key", async () => {
    const user = userEvent.setup();
    const session = {
      user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
      expires_at: "2099-01-01T00:00:00+00:00",
    };
    render(<Shelf onOpen={() => {}} session={session} />);
    await user.click(screen.getByRole("button", { name: "Library settings and account" }));
    await screen.findByRole("button", { name: "Your account" });
    expect(screen.queryByRole("button", { name: /Connection settings/i })).toBeNull();
  });

  test("each book is a real button (keyboard-openable, not a click-only div)", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue([
      { book_id: "kar", title: "The Brothers Karamazov", author: "Dostoevsky" },
    ]);
    const onOpen = vi.fn();
    render(<Shelf onOpen={onOpen} />);
    const spine = await screen.findByRole("button", {
      name: /brothers karamazov/i,
    });
    spine.focus();
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenCalledWith("kar");
  });

  test("an FB2 file is converted and uploaded as an EPUB", async () => {
    mocks.books.mockResolvedValue([]);
    mocks.importBook.mockResolvedValue({ book_id: "b" });
    const { container } = render(<Shelf onOpen={() => {}} />);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const fb2 = new File(
      ["<FictionBook><description><title-info><book-title>Short</book-title></title-info></description><body><section><p>Only this.</p></section></body></FictionBook>"],
      "short.fb2",
      { type: "" },
    );
    fireEvent.change(input, { target: { files: [fb2] } });
    await waitFor(() => expect(mocks.importBook).toHaveBeenCalled());
    const uploaded = mocks.importBook.mock.calls[0][0] as File;
    expect(uploaded.name).toBe("short.epub");
    expect(uploaded.type).toBe("application/epub+zip");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("a broken FB2 file is explained instead of uploaded", async () => {
    mocks.books.mockResolvedValue([]);
    const { container } = render(<Shelf onOpen={() => {}} />);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["not a book"], "broken.fb2")] } });
    expect((await screen.findByRole("alert")).textContent).toContain("not a readable FB2");
    expect(mocks.importBook).not.toHaveBeenCalled();
  });

  test("the import busy state is announced to assistive tech (role=status)", async () => {
    let release!: () => void;
    mocks.books.mockResolvedValue([]);
    mocks.importBook.mockReturnValue(
      new Promise<{ book_id: string }>((res) => {
        release = () => res({ book_id: "b" });
      }),
    );
    const { container } = render(<Shelf onOpen={() => {}} />);
    const input = container.querySelector(
      'input[type="file"]',
    ) as HTMLInputElement;
    const f = new File([new Uint8Array([1, 2, 3])], "b.epub", {
      type: "application/epub+zip",
    });
    fireEvent.change(input, { target: { files: [f] } });
    const status = await screen.findByRole("status");
    expect(status.textContent).toMatch(/adding a book/i);
    await act(async () => {
      release();
    });
    await waitFor(() =>
      expect(
        (
          screen.getByRole("button", {
            name: /add a book/i,
          }) as HTMLButtonElement
        ).disabled,
      ).toBe(false),
    );
  });

  // Catches: an upload that looks frozen (nothing but a dimmed button), or a new book that
  // appears on the shelf without anything marking it as the one just added.
  test("while a book is added Mothli says what it's doing, and the new book lands on the shelf", async () => {
    let release!: () => void;
    mocks.books.mockResolvedValue([{ book_id: "b1", title: "The Lantern", author: "Ada Example" }]);
    mocks.importBook.mockReturnValue(new Promise<{ book_id: string }>((res) => {
      release = () => res({ book_id: "b2" });
    }));
    const { container } = render(<Shelf onOpen={() => {}} />);
    await screen.findByRole("button", { name: /The Lantern/ });
    fireEvent.change(container.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File([new Uint8Array([1, 2, 3])], "b.epub", { type: "application/epub+zip" })] },
    });
    await waitFor(() => expect(container.querySelector(".errand-card")?.textContent).toContain("Got it! Opening the cover…"));
    mocks.books.mockResolvedValue([
      { book_id: "b1", title: "The Lantern", author: "Ada Example" },
      { book_id: "b2", title: "The Orchard", author: "Ben Example" },
    ]);
    await act(async () => release());
    const added = await screen.findByRole("button", { name: /The Orchard/ });
    expect(added.closest(".ml-book")?.classList.contains("is-arriving")).toBe(true);
    expect(screen.getByRole("button", { name: /The Lantern/ }).closest(".ml-book")?.classList.contains("is-arriving")).toBe(false);
    expect(container.querySelector(".errand-card")).toBeNull();
  });

  test("no axe violations", async () => {
    mocks.books.mockResolvedValue([
      { book_id: "kar", title: "The Brothers Karamazov", author: "Dostoevsky" },
    ]);
    const { container } = render(<Shelf onOpen={() => {}} />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /karamazov/i })).toBeTruthy(),
    );
    expect(await axeAA(container)).toHaveNoViolations();
  });
});

const library = [
  { book_id: "lantern", title: "The Lantern", author: "Ursula Le Guin" },
  { book_id: "atlas", title: "Atlas of Quiet Places", author: "Ada North" },
  { book_id: "sea", title: "A Sea of Stars", author: "Maya West" },
];
const ownerA = "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67";
const ownerB = "ae7eb4ca-c15e-4b0e-9476-15e671a005b9";

describe("Library interactions", () => {
  test("opens the book on display when its cover is pressed", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue(library);
    const onOpen = vi.fn();
    render(<Shelf onOpen={onOpen} />);
    await user.click(await screen.findByRole("button", { name: "Open featured book" }));
    expect(onOpen).toHaveBeenCalledWith("lantern");
  });

  test("keeps utilities in a keyboard-dismissible disclosure and restores focus", async () => {
    const user = userEvent.setup();
    const session = {
      user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
      expires_at: "2099-01-01T00:00:00+00:00",
    };
    render(<Shelf onOpen={() => {}} session={session} />);
    const toggle = screen.getByRole("button", { name: "Library settings and account" });
    expect(screen.queryByRole("button", { name: "Your account" })).toBeNull();
    await user.click(toggle);
    const account = await screen.findByRole("button", { name: "Your account" });
    account.focus();
    await user.keyboard("{Escape}");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: "Your account" })).toBeNull();
    expect(document.activeElement).toBe(toggle);
  });

  test("introduces the companion on demand without opening a book", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    render(<Shelf onOpen={onOpen} />);
    const toggle = screen.getByRole("button", { name: "Meet Mothli" });
    expect(screen.queryByRole("region", { name: "Meet Mothli" })).toBeNull();
    await user.click(toggle);
    expect(screen.getByRole("region", { name: "Meet Mothli" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Meet Mothli" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Close companion introduction" }));
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(toggle);
    expect(onOpen).not.toHaveBeenCalled();
  });

  // Catches: anything of hosted sign-in reaching local mode, where there are no accounts.
  test("local mode has no account, no sign-in and no sign-out", async () => {
    const user = userEvent.setup();
    render(<Shelf onOpen={() => {}} />);
    await user.click(screen.getByRole("button", { name: "Library settings and account" }));
    const menu = document.getElementById("library-utilities")!;
    expect(within(menu).queryByRole("button", { name: "Your account" })).toBeNull();
    expect(within(menu).queryByRole("link")).toBeNull();
    expect(within(menu).queryByText(/sign (in|out)/i)).toBeNull();
    // No account, so no copy of one either.
    expect(screen.queryByRole("button", { name: "Take a copy of my data" })).toBeNull();
    expect(screen.queryByText(/copy of (my|your) data/i)).toBeNull();
  });

  test("hosted: the reader's account opens from the menu and focus comes back to it", async () => {
    const user = userEvent.setup();
    const session = {
      user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
      expires_at: "2099-01-01T00:00:00+00:00",
    };
    render(<Shelf onOpen={() => {}} session={session} />);
    const toggle = screen.getByRole("button", { name: "Library settings and account" });
    await user.click(toggle);
    expect(screen.queryByRole("button", { name: /erase offline books/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Your account" }));
    const sheet = await screen.findByRole("dialog", { name: "Your account" });
    expect(within(sheet).getByRole("button", { name: "Sign out" })).toBeTruthy();
    await user.click(within(sheet).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(toggle));
  });

  // ADR 0059: absent means off (today's production sends no field), unlike `chat`.
  test.each([
    ["local mode", undefined, true],
    ["a hosted session that says history_import: true", { history_import: true }, true],
    ["a hosted session that says nothing", {}, false],
    ["a hosted session that says history_import: false", { history_import: false }, false],
  ])("reading history from other apps: %s", async (_name, said, offered) => {
    const user = userEvent.setup();
    const session = said && {
      user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
      expires_at: "2099-01-01T00:00:00+00:00",
      ...said,
    };
    render(<Shelf onOpen={() => {}} onHistory={() => {}} session={session} />);
    await user.click(await screen.findByRole("button", { name: "Library settings and account" }));
    const menu = document.getElementById("library-utilities")!;
    const header = Array.from(document.querySelectorAll(".ml-top-tools > button")).filter((button) => button.textContent === ENTRY_LABEL);
    expect(header).toHaveLength(offered ? 1 : 0);
    expect(within(menu).queryAllByRole("button", { name: ENTRY_LABEL })).toHaveLength(offered ? 1 : 0);
  });

  test("on a phone the way into the reading history is in the settings popover", async () => {
    const user = userEvent.setup();
    const onHistory = vi.fn();
    render(<Shelf onOpen={() => {}} onHistory={onHistory} />);
    const toggle = screen.getByRole("button", { name: "Library settings and account" });
    await user.click(toggle);
    const menu = document.getElementById("library-utilities")!;
    const entry = within(menu).getByRole("button", { name: ENTRY_LABEL });
    expect(entry.className).toContain("ui-button--ghost");
    expect(entry.className).toContain("ml-history-entry");
    await user.click(entry);
    expect(onHistory).toHaveBeenCalledTimes(1);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
  });

  // Catches: the entry splitting the reader's name from "Your account", which belong together.
  test("the popover's reading history comes after the reader's name and Your account", async () => {
    const user = userEvent.setup();
    const session = {
      user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
      expires_at: "2099-01-01T00:00:00+00:00",
      history_import: true,
    };
    render(<Shelf onOpen={() => {}} onHistory={() => {}} session={session} />);
    await user.click(screen.getByRole("button", { name: "Library settings and account" }));
    const menu = document.getElementById("library-utilities")!;
    expect(Array.from(menu.children).map((child) => child.textContent)).toEqual([
      "Your reading space", expect.stringMatching(/online/), "Wren Example", "Your account", ENTRY_LABEL,
    ]);
  });

  // Catches: the popover's entry showing beside the header's on a wide screen, or not on a phone.
  test("the popover's entry is hidden wider than 720 px, where the header has its own", () => {
    // The source, whitespace folded: jsdom applies no media query, so the lead's browser walk is
    // what shows the rule at work; this keeps it from being dropped or turned around.
    const css = readFileSync(join(__dirname, "shelf-redesign.css"), "utf8").replace(/\s+/g, " ");
    expect(css).toContain("@media not all and (max-width: 720px) { .ml-utilities .ml-history-entry { display: none; } }");
    // beside the rule that hides the header's button at that width
    const apart = css.indexOf("@media not all and (max-width: 720px)") - css.indexOf(".ml-guide-toggle { display: none; }");
    expect(apart).toBeGreaterThan(0);
    expect(apart).toBeLessThan(800);
    expect(css.match(/ml-history-entry/g)).toHaveLength(1);
  });

  test("shows loading before books arrive and offers a working retry after an error", async () => {
    const user = userEvent.setup();
    let reject!: (error: Error) => void;
    mocks.books
      .mockReturnValueOnce(
        new Promise((_, fail) => {
          reject = fail;
        }),
      )
      .mockResolvedValueOnce(library);
    render(<Shelf onOpen={() => {}} />);
    expect(
      screen.getByLabelText("Loading your library").getAttribute("aria-busy"),
    ).toBe("true");
    expect(screen.queryByText("Make yourself at home.")).toBeNull();
    await act(async () => {
      reject(new Error("Your library is temporarily unavailable."));
    });
    expect(screen.getByRole("alert").textContent).toContain(
      "temporarily unavailable",
    );
    expect(screen.queryByLabelText("Loading your library")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("button", {
        name: "The Lantern, Ursula Le Guin",
      }),
    ).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("searches titles and authors, explains no matches, and clears the filter", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue(library);
    render(<Shelf onOpen={() => {}} />);
    await screen.findByRole("button", { name: "The Lantern, Ursula Le Guin" });
    const search = screen.getByRole("searchbox", {
      name: "Search your library",
    });
    await user.type(search, "LE GUIN");
    expect(
      screen.getByRole("button", { name: "The Lantern, Ursula Le Guin" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", {
        name: "Atlas of Quiet Places, Ada North",
      }),
    ).toBeNull();
    await user.clear(search);
    await user.type(search, "quiet places");
    expect(
      screen.getByRole("button", { name: "Atlas of Quiet Places, Ada North" }),
    ).toBeTruthy();
    await user.clear(search);
    await user.type(search, "missing book");
    expect(
      screen.getByRole("heading", { name: "No books found" }),
    ).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Show all books" }));
    expect((search as HTMLInputElement).value).toBe("");
    expect(
      screen.getByRole("button", { name: "A Sea of Stars, Maya West" }),
    ).toBeTruthy();
  });

  test("keeps books usable in list view and orders them by the chosen title or author", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    mocks.books.mockResolvedValue(library);
    render(<Shelf onOpen={onOpen} />);
    await screen.findByRole("button", { name: "The Lantern, Ursula Le Guin" });
    const list = screen.getByRole("button", { name: "List view" });
    await user.click(list);
    expect(list.getAttribute("aria-pressed")).toBe("true");
    expect(
      screen
        .getByRole("button", { name: "Grid view" })
        .getAttribute("aria-pressed"),
    ).toBe("false");
    const collection = screen.getByRole("region", { name: /Your books/i });
    const titles = () =>
      within(collection)
        .getAllByRole("button", {
          name: /^(The Lantern,|Atlas of Quiet Places,|A Sea of Stars,)/,
        })
        .map((button) => button.getAttribute("aria-label"));
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Sort books" }),
      "title",
    );
    expect(titles()).toEqual([
      "A Sea of Stars, Maya West",
      "Atlas of Quiet Places, Ada North",
      "The Lantern, Ursula Le Guin",
    ]);
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Sort books" }),
      "author",
    );
    expect(titles()).toEqual([
      "Atlas of Quiet Places, Ada North",
      "A Sea of Stars, Maya West",
      "The Lantern, Ursula Le Guin",
    ]);
    screen
      .getByRole("button", { name: "Atlas of Quiet Places, Ada North" })
      .focus();
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenCalledWith("atlas");
  });

  test("rejects an invalid dropped file without starting an import", async () => {
    const { container } = render(<Shelf onOpen={() => {}} />);
    await screen.findByRole("heading", { name: "Make yourself at home." });
    const dataTransfer = {
      types: ["Files"],
      files: [new File(["pdf"], "book.pdf", { type: "application/pdf" })],
    };
    const main = container.firstElementChild!;
    fireEvent.dragEnter(main, { dataTransfer });
    expect(screen.getByText("Drop your next read here.")).toBeTruthy();
    fireEvent.drop(main, { dataTransfer });
    expect(screen.getByRole("alert").textContent).toContain(
      "PDFs aren’t supported yet",
    );
    expect(screen.queryByText("Drop your next read here.")).toBeNull();
    expect(mocks.importBook).not.toHaveBeenCalled();
  });

  test("only offers complete downloads in the offline filter and shows save results visibly", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    mocks.books.mockResolvedValue(library);
    localStorage.setItem("litlet.offline.owner", ownerA);
    const stored = new Map<string, Response>([
      ["/api/books/lantern/epub", new Response("partial")],
      ["/api/books/sea/epub", new Response("epub")],
      ["/api/books/sea/manifest", new Response("{}")],
    ]);
    vi.stubGlobal("caches", {
      match: vi.fn(async (path: string, options: { cacheName: string }) =>
        options.cacheName === `litlet-reader-owner-${ownerA}`
          ? stored.get(path)
          : undefined,
      ),
      open: vi.fn(async () => ({
        put: async (path: string, response: Response) => {
          stored.set(path, response);
        },
        match: async (path: string) => stored.get(path),
      })),
    });
    const fetch = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response("{}", { status: 200 }));
    render(<Shelf onOpen={onOpen} />);
    await screen.findByRole("button", { name: "refresh offline copy" });
    await user.click(screen.getByRole("button", { name: "Available offline" }));
    expect(
      screen.getByRole("button", { name: "A Sea of Stars, Maya West" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "The Lantern, Ursula Le Guin" }),
    ).toBeNull();
    await user.click(screen.getByRole("button", { name: /All books/i }));
    const lantern = screen
      .getByRole("button", { name: "The Lantern, Ursula Le Guin" })
      .closest("article")!;
    fetch.mockRejectedValueOnce(new TypeError("Connection unavailable"));
    await user.click(
      within(lantern).getByRole("button", { name: "save for offline reading" }),
    );
    expect(
      await screen.findByText(
        "the book could not be saved for offline reading",
      ),
    ).toBeTruthy();
    expect(
      within(lantern).queryByRole("button", { name: "refresh offline copy" }),
    ).toBeNull();
    await user.click(
      within(lantern).getByRole("button", { name: "save for offline reading" }),
    );
    expect(
      await screen.findByText("The Lantern is ready for offline reading."),
    ).toBeTruthy();
    expect(
      within(lantern).getByRole("button", { name: "refresh offline copy" })
        .textContent,
    ).toContain("Saved offline");
    expect(onOpen).not.toHaveBeenCalled();
  });

  test("reads and writes recently opened books only for the current owner", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    mocks.books.mockResolvedValue(library);
    localStorage.setItem("litlet.offline.owner", ownerA);
    localStorage.setItem(
      `litlet.library-recent:${ownerA}`,
      JSON.stringify(["lantern"]),
    );
    localStorage.setItem(
      `litlet.library-recent:${ownerB}`,
      JSON.stringify(["sea"]),
    );
    const { rerender } = render(<Shelf onOpen={onOpen} />);
    await screen.findByRole("button", { name: "The Lantern, Ursula Le Guin" });
    await user.click(screen.getByRole("button", { name: "Recently opened" }));
    expect(
      screen.getByRole("button", { name: "The Lantern, Ursula Le Guin" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "A Sea of Stars, Maya West" }),
    ).toBeNull();
    localStorage.setItem("litlet.offline.owner", ownerB);
    rerender(<Shelf onOpen={onOpen} />);
    expect(
      screen.getByRole("button", { name: "A Sea of Stars, Maya West" }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "The Lantern, Ursula Le Guin" }),
    ).toBeNull();
    await user.click(
      screen.getByRole("button", { name: "A Sea of Stars, Maya West" }),
    );
    expect(localStorage.getItem(`litlet.library-recent:${ownerA}`)).toBe(
      JSON.stringify(["lantern"]),
    );
    expect(localStorage.getItem(`litlet.library-recent:${ownerB}`)).toBe(
      JSON.stringify(["sea"]),
    );
    expect(onOpen).toHaveBeenCalledWith("sea");
  });
});

describe("The free library", () => {
  const catalogue = {
    enabled: true,
    source: "Project Gutenberg",
    source_url: "https://www.gutenberg.org/",
    total: 77713,
    matches: 77713,
    languages: [{ code: "en", count: 61513 }],
    genres: [],
    moods: [],
    books: [{ id: "158", title: "Emma", author: "Jane Austen", language: "en", book_id: null }],
  };

  test("is not offered when the server has no catalogue", async () => {
    render(<Shelf onOpen={() => {}} onBrowse={() => {}} />);
    await screen.findByRole("heading", { name: "Make yourself at home." });
    expect(screen.queryByRole("button", { name: /browse the/i })).toBeNull();
  });

  test("an empty shelf points to it", async () => {
    const user = userEvent.setup();
    const onBrowse = vi.fn();
    mocks.classics.mockResolvedValue(catalogue);
    render(<Shelf onOpen={() => {}} onBrowse={onBrowse} />);
    await user.click(await screen.findByRole("button", { name: "Nothing to hand? Browse the free library" }));
    expect(onBrowse).toHaveBeenCalled();
    expect(mocks.classics).toHaveBeenCalledWith({ limit: 1 });
  });

  // Catches: a cover on the empty shelf adding a second copy, or the book opening on "Already
  // partway through?"; or a refusal leaving the reader with nothing said and nothing to press.
  test("one press on an empty shelf's book adds it and opens it from its beginning", async () => {
    mocks.classics.mockResolvedValue(catalogue);
    mocks.addClassic.mockRejectedValueOnce(new Error("The library is not answering.")).mockResolvedValue({ book_id: "holmes" });
    const onOpen = vi.fn();
    render(<Shelf onOpen={onOpen} onBrowse={() => {}} />);
    const cover = await screen.findByRole("button", { name: "Start reading The Adventures of Sherlock Holmes, Arthur Conan Doyle" });
    cover.focus();
    fireEvent.click(cover);
    expect(await screen.findByText(/The library is not answering/)).toBeTruthy();
    expect(document.activeElement).toBe(cover);
    expect((cover as HTMLButtonElement).disabled).toBe(false);
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(cover);
    fireEvent.click(cover);
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith("holmes", "start"));
    expect(mocks.addClassic.mock.calls).toEqual([["1661"], ["1661"]]);
    expect(firstNotes().has("began")).toBe(true);   // an empty shelf is a new reader's
  });

  test("a shelf with books has a tile for it, saying how many books there are", async () => {
    const user = userEvent.setup();
    const onBrowse = vi.fn();
    mocks.classics.mockResolvedValue(catalogue);
    mocks.books.mockResolvedValue([{ book_id: "bk1", title: "Emma", author: "Jane Austen" }]);
    const { container } = render(<Shelf onOpen={() => {}} onBrowse={onBrowse} />);
    const tile = (await screen.findByText("Browse the library", { selector: ".ml-book-add-title" })).closest("button")!;
    expect(tile.textContent).toContain("77,713 free books to choose from");
    await user.click(tile);
    expect(onBrowse).toHaveBeenCalled();
    expect(await axeAA(container)).toHaveNoViolations();
  });
});

describe("A book's own cover", () => {
  test("is laid over the cloth cover, and the cloth stays when the book has none", async () => {
    mocks.books.mockResolvedValue([
      { book_id: "bk1", title: "Emma", author: "Jane Austen" },
      { book_id: "bk2", title: "Dracula", author: "Bram Stoker" },
    ]);
    const { container } = render(<Shelf onOpen={() => {}} />);
    await screen.findByRole("button", { name: "Emma, Jane Austen" });
    const [emma, dracula] = Array.from(container.querySelectorAll<HTMLImageElement>(".ml-book .cover-art"));
    expect(emma.getAttribute("src")).toBe("/api/books/bk1/cover");
    expect(emma.getAttribute("alt")).toBe("");
    const cloth = emma.closest(".book-cover")!;
    expect(cloth.getAttribute("data-art")).toBe("loading");
    fireEvent.load(emma);
    expect(cloth.getAttribute("data-art")).toBe("shown");
    expect(cloth.querySelector(".cover-title")!.textContent).toBe("Emma");

    const plain = dracula.closest(".book-cover")!;
    fireEvent.error(dracula);
    expect(plain.getAttribute("data-art")).toBe("none");
    expect(plain.querySelector(".cover-art")).toBeNull();
    expect(plain.querySelector(".cover-title")!.textContent).toBe("Dracula");
  });
});

test("the shelf links to the reading history brought in from other apps", async () => {
  const user = userEvent.setup();
  const onHistory = vi.fn();
  render(<Shelf onOpen={() => {}} onHistory={onHistory} />);
  await user.click(await screen.findByRole("button", { name: ENTRY_LABEL }));
  expect(onHistory).toHaveBeenCalled();
});

describe("the current book's progress line with the read map", () => {
  test("a reader in chapter 3 with no chapter finished is told chapter 3, not 'ready to begin'", async () => {
    const book = { book_id: "b1", title: "Pride and Prejudice", author: "Jane Austen", source: "upload", added_at: "2026-11-15" };
    mocks.books.mockResolvedValue([book]);
    const api = (await import("../api")).api as unknown as Record<string, unknown>;
    api.position = vi.fn().mockResolvedValue({ bookmark: 0, place_chapter: 3, cfi: "epubcfi(/6/8)", position_epoch: 0, atoms: 61 });
    api.manifest = vi.fn().mockRejectedValue(new Error("not needed"));
    render(<Shelf onOpen={() => {}} />);
    expect(await screen.findByText("In chapter 3 of 61")).toBeTruthy();
    expect(screen.queryByText(/Ready to begin/)).toBeNull();
    delete api.position;
    delete api.manifest;
  });
});

describe("Removing a book from the shelf", () => {
  const hosted = {
    user: { id: ownerA, display_name: "Wren Example" },
    expires_at: "2099-01-01T00:00:00+00:00",
  };

  // Catches: no way to remove a book; a single stray click removing one; Escape or "Keep it"
  // removing it anyway; focus lost after the sheet closes.
  test("one click opens a second step that keeps the book unless the reader says remove", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue(library);
    render(<Shelf onOpen={() => {}} />);
    const [first] = await screen.findAllByRole("button", { name: "Remove from your shelf" });
    expect(first.getAttribute("aria-describedby")).toBe("book-lantern-title");
    // Reachable by keyboard, a real button.
    first.focus();
    await user.keyboard("{Enter}");
    const sheet = await screen.findByRole("alertdialog", { name: "Remove “The Lantern”?" });
    expect(document.activeElement).toBe(within(sheet).getByRole("button", { name: "Keep it" }));
    await user.keyboard("{Enter}");                       // Enter on the first button keeps it
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(first));
    await user.click(first);
    await screen.findByRole("alertdialog");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await user.click(first);
    await user.click(await screen.findByRole("button", { name: "Close and keep the book" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(mocks.deleteBook).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /The Lantern/ })).toBeTruthy();
  });

  // Catches: the shelf still showing a removed book until a reload, or the recent list and the
  // continue card still pointing at it.
  test("removing takes the book off the shelf at once and says so", async () => {
    const user = userEvent.setup();
    localStorage.setItem("litlet.library-recent:local", JSON.stringify(["lantern", "sea"]));
    mocks.books.mockResolvedValue(library);
    mocks.deleteBook.mockReset().mockImplementation(async () => {
      mocks.books.mockResolvedValue(library.slice(1));
    });
    render(<Shelf onOpen={() => {}} />);
    expect(await screen.findByRole("heading", { name: "The Lantern" })).toBeTruthy();   // continue card
    const [first] = await screen.findAllByRole("button", { name: "Remove from your shelf" });
    await user.click(first);
    await user.click(await screen.findByRole("button", { name: "Remove book" }));
    expect(mocks.deleteBook).toHaveBeenCalledWith("lantern");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.queryByRole("button", { name: /^The Lantern/ })).toBeNull();
    expect(screen.queryByRole("heading", { name: "The Lantern" })).toBeNull();
    expect(screen.getByRole("button", { name: /Atlas of Quiet Places/ })).toBeTruthy();
    expect(await screen.findByText("The Lantern is off your shelf.")).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: /Your books/ })));
    // In the list view too.
    await user.click(screen.getByRole("button", { name: "List view" }));
    expect(screen.getAllByRole("button", { name: "Remove from your shelf" })).toHaveLength(2);
  });

  test("a removal that fails says so and keeps the book", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue(library);
    mocks.deleteBook.mockReset().mockRejectedValue(new Error("offline"));
    render(<Shelf onOpen={() => {}} />);
    const [first] = await screen.findAllByRole("button", { name: "Remove from your shelf" });
    await user.click(first);
    await user.click(await screen.findByRole("button", { name: "Remove book" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "I couldn’t remove it just now. Check your connection and try again.");
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /The Lantern/ }).length).toBeGreaterThan(0);
  });

  // Catches: a confirmation that says something the mode's server does not do.
  test("says what goes and what stays, for the mode the reader is in", async () => {
    const user = userEvent.setup();
    mocks.books.mockResolvedValue(library);
    const local = render(<Shelf onOpen={() => {}} />);
    await user.click((await screen.findAllByRole("button", { name: "Remove from your shelf" }))[0]);
    let sheet = await screen.findByRole("alertdialog");
    const said = (dialog: HTMLElement) =>
      Array.from(dialog.querySelectorAll("h3, li")).map((item) => item.textContent);
    // Local mode, word for word as before: nothing about it changed.
    expect(said(sheet)).toEqual([
      "What goes",
      "Your place in it, and your chat with Mothli about it.",
      "Mothli’s notes on its chapters, and what Mothli remembers from it.",
      "Your highlights, notes, bookmarks and saved replies, which live on this device.",
      "The copy saved for offline reading.",
      "What stays",
      "The book’s file, and what Mothli learned from its pages, in Mothli’s folder on this computer.",
      "What Mothli remembers about you that isn’t about this book.",
    ]);
    expect(within(sheet).getByText(/You can add it again any time/)).toBeTruthy();
    await user.keyboard("{Escape}");
    local.unmount();

    // Hosted mode erases everything about the book's reading (repository.py remove_book): no
    // "kept out of sight" any more, only what the reader would care about, said plainly.
    render(<Shelf onOpen={() => {}} session={hosted} />);
    await user.click((await screen.findAllByRole("button", { name: "Remove from your shelf" }))[0]);
    sheet = await screen.findByRole("alertdialog");
    expect(said(sheet)).toEqual([
      "What goes",
      "The book’s file, from Mothli’s storage.",
      "Your place in it, and your highlights, notes and bookmarks.",
      "Your chat with Mothli about it, and what you said on your home page while you were reading it.",
      "Mothli’s notes on its chapters, what it learned from its pages, and what it remembers from it.",
      "The copy saved for offline reading, and the replies you saved from Mothli, on this device.",
      "What stays",
      "What Mothli remembers about you that isn’t about this book.",
    ]);
    expect(within(sheet).queryByText(/out of sight|never shows or uses/)).toBeNull();
    expect(await axeAA(sheet)).toHaveNoViolations();
  });
});

test("long shelves keep the next book keyboard reachable and search the entire library in both layouts", async () => {
  mocks.books.mockResolvedValue(Array.from({ length: 51 }, (_, i) =>
    ({ book_id: String(i), title: i === 50 ? "Emma" : "Book " + i, author: "Jane Austen" })));
  const { container } = render(<Shelf onOpen={() => {}} />);
  const more = await screen.findByRole("button", { name: /show more books/i });
  expect(container.querySelectorAll(".ml-book-open")).toHaveLength(24);
  more.focus();
  await userEvent.setup().keyboard("{Enter}");
  expect(document.activeElement).toBe(container.querySelectorAll(".ml-book-open")[24]);
  const input = screen.getByPlaceholderText("Search books or authors");
  fireEvent.change(input, { target: { value: " Emma " } });
  expect(container.querySelectorAll(".ml-book-open")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "List view" }));
  expect(container.querySelector(".ml-row-title")?.textContent).toBe("Emma");
  fireEvent.change(input, { target: { value: "" } });
  expect(container.querySelectorAll(".ml-row-open")).toHaveLength(24);
});
