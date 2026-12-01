/** ADR 0047 part 7, the web's side: a reader whose answer about AI companies does not let Mothli
 * talk (a no given in an app, or a yes to an older version of the question) sees the consent step
 * in place of each Mothli panel, with the server's list of who receives their reading, and gets
 * Mothli back by agreeing here; a `403 ai_consent_required` from any Mothli route shows the same
 * step instead of an error line, with the question kept and sent once they agree. A reader who has
 * never answered is never asked: the web does not ask them yet, and they see Mothli as before. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  askBookStream: vi.fn(),
  bookConversation: vi.fn(),
  graph: vi.fn(),
  notes: vi.fn(),
  homeConversation: vi.fn(),
  askHome: vi.fn(),
  plan: vi.fn(),
  aiConsent: vi.fn(),
  answerAiConsent: vi.fn(),
  owner: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
vi.mock("../pwa/offline", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../pwa/offline")>()),
  activeOfflineOwner: mocks.owner,
}));

import { ApiError } from "../api";
import { AskTheBook } from "../reader/AskTheBook";
import { HomeChat } from "../shelf/HomeChat";
import { aiConsentNeed, needFromSession, noteAiConsentRequired, setAiConsent } from "./aiConsent";
import {
  CONSENT_AGREE,
  CONSENT_AGREE_AND_ASK,
  CONSENT_FAILED,
  CONSENT_IS_AI,
  CONSENT_LEADS,
  CONSENT_NEVER,
  CONSENT_SENT,
  CONSENT_TITLE,
} from "./MothliConsent";
import { INVITATIONS } from "./MothliPlan";
import { mothliClosed, setMothliStanding } from "./mothliStanding";

const point = { id: "a".repeat(64), atom: 2, offset: 120, position_epoch: 0, available_chapter: 2 };
const reply = (text: string) => ({
  as_of_chapter: 2, insufficient_evidence: false, style: "prose" as const,
  claims: [{ text, citation_ids: [] }], citations: [], cost: null, read_frontier: point,
});
const book = {
  bookId: "b", bookmark: 2, embedded: true, hosted: true, onNavigate: vi.fn(), onClose: vi.fn(),
  prepareReadContext: async () => point,
};
const PROCESSORS = [
  { name: "OpenAI", role: "writer", does: "Its AI model writes Mothli's replies and notes." },
  { name: "TypeSafe", role: "checker", does: "Checks every sentence Mothli writes against what you have read, before you see it." },
];
const consentOf = (decision: string | null, version = 2) => ({
  required_version: 2,
  current: decision ? { decision, version, decided_at: "2026-12-01T10:00:00+00:00", client_kind: "ios" } : null,
  processors: PROCESSORS,
});
const session = (decision: string | null, granted: number | null = null) =>
  ({ required_version: 2, granted_version: granted, decision });
/** What the real client does with a consent refusal: tell the app, then refuse. */
const consentNeeded = async () => {
  noteAiConsentRequired();
  throw new ApiError("consent", 403, "ai_consent_required");
};
const askInBook = (text: string) => {
  fireEvent.change(screen.getByLabelText("Message Mothli"), { target: { value: text } });
  fireEvent.submit(screen.getByLabelText("Message Mothli").closest("form")!);
};

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  setMothliStanding({ state: "paying", why: null }, "reader@example.test");
  setAiConsent(null);
  mocks.owner.mockReturnValue("local");
  mocks.bookConversation.mockReset().mockResolvedValue({ read_frontier: point, turns: [] });
  mocks.askBookStream.mockReset().mockResolvedValue(reply("Aldric was at the forge."));
  mocks.graph.mockReset().mockResolvedValue({ as_of_chapter: 2, characters: [], relationships: [] });
  mocks.notes.mockReset().mockResolvedValue({ as_of_chapter: 2, cast: [], chapters: [] });
  mocks.homeConversation.mockReset().mockResolvedValue({ turns: [] });
  mocks.askHome.mockReset().mockResolvedValue(reply("Your place is chapter two."));
  mocks.aiConsent.mockReset().mockResolvedValue(consentOf("withdrawn"));
  mocks.answerAiConsent.mockReset().mockResolvedValue(consentOf("granted"));
});

describe("what the session says", () => {
  test.each([
    [null, null],
    [session(null), null],                       // never answered: the web does not ask yet
    [session("granted", 2), null],                // a yes to the version asked now
    [session("granted", 3), null],
    [session("granted", 1), "changed"],           // a yes to an older question
    [{ required_version: 2, decision: "granted" }, "changed"],
    [session("declined"), "no"],
    [session("withdrawn"), "no"],
    ["nonsense", null],
  ])("%j -> %s", (value, need) => {
    expect(needFromSession(value)).toBe(need);
  });
});

describe("the step, in place of each panel", () => {
  test("the chat in a book: the reasons, what is sent, to whom, and Mothli back on a yes", async () => {
    setAiConsent(session("withdrawn"));
    expect(mothliClosed()).toBe(true);
    const { container } = render(<AskTheBook {...book} />);
    expect(screen.getByRole("heading", { name: CONSENT_TITLE })).toBeTruthy();
    expect(screen.getByText(CONSENT_LEADS.no!)).toBeTruthy();
    expect(screen.getByText(CONSENT_IS_AI)).toBeTruthy();
    for (const item of CONSENT_SENT) expect(screen.getByText(item)).toBeTruthy();
    expect(screen.getByText(CONSENT_NEVER)).toBeTruthy();
    expect(await screen.findByText("OpenAI")).toBeTruthy();
    expect(screen.getByText("TypeSafe")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Your privacy" }).getAttribute("href")).toBe("/privacy");
    // Nothing of the conversation is asked for while Mothli waits, and no plan invitation.
    expect(mocks.bookConversation).not.toHaveBeenCalled();
    expect(screen.queryByText(INVITATIONS.new)).toBeNull();
    expect(await axeAA(container)).toHaveNoViolations();

    fireEvent.click(screen.getByRole("button", { name: CONSENT_AGREE }));
    await waitFor(() => expect(mocks.answerAiConsent).toHaveBeenCalledWith(2, "granted"));
    await waitFor(() => expect(aiConsentNeed()).toBeNull());
    await waitFor(() => expect(mocks.bookConversation).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { name: CONSENT_TITLE })).toBeNull();
  });

  test("a yes to an older question says the list changed", async () => {
    setAiConsent(session("granted", 1));
    render(<AskTheBook {...book} initialTab="people" />);
    expect(screen.getByText(CONSENT_LEADS.changed!)).toBeTruthy();
    expect(mocks.graph).not.toHaveBeenCalled();
  });

  test("the home chat", async () => {
    setAiConsent(session("declined"));
    render(<HomeChat />);
    expect(await screen.findByRole("heading", { name: CONSENT_TITLE })).toBeTruthy();
    expect(mocks.homeConversation).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: CONSENT_AGREE }));
    await waitFor(() => expect(mocks.homeConversation).toHaveBeenCalled());
  });

  test("a yes that does not go through says so and asks for the question again", async () => {
    setAiConsent(session("withdrawn"));
    mocks.answerAiConsent.mockRejectedValueOnce(new ApiError("version", 422, "ai_consent_version"));
    render(<AskTheBook {...book} />);
    fireEvent.click(await screen.findByRole("button", { name: CONSENT_AGREE }));
    expect(await screen.findByText(CONSENT_FAILED)).toBeTruthy();
    expect(aiConsentNeed()).toBe("no");
    await waitFor(() => expect(mocks.aiConsent).toHaveBeenCalledTimes(2));
  });
});

describe("a refusal from the server", () => {
  test("a question in a book: kept, with the step under it, never an error line; sent on a yes", async () => {
    mocks.askBookStream.mockImplementationOnce(consentNeeded);
    render(<AskTheBook {...book} />);
    await waitFor(() => expect(mocks.bookConversation).toHaveBeenCalled());
    askInBook("Who is Aldric?");
    expect(await screen.findByRole("heading", { name: CONSENT_TITLE })).toBeTruthy();
    expect(screen.getByText("Who is Aldric?")).toBeTruthy();
    expect(screen.queryByText(/couldn’t get a reply|Try again\?|Retry/)).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: CONSENT_AGREE_AND_ASK }));
    expect(await screen.findByText("Aldric was at the forge.")).toBeTruthy();
    expect(mocks.askBookStream).toHaveBeenCalledTimes(2);
    expect(mocks.askBookStream.mock.calls[1][1]).toBe("Who is Aldric?");
  });

  test("a stored conversation refused shows the step, not an error", async () => {
    mocks.bookConversation.mockImplementationOnce(consentNeeded);
    render(<AskTheBook {...book} />);
    expect(await screen.findByRole("heading", { name: CONSENT_TITLE })).toBeTruthy();
    expect(screen.queryByText(/can’t reach|couldn’t/)).toBeNull();
  });
});

describe("a reader who has never answered", () => {
  test("sees Mothli exactly as before: no step, nothing asked about consent", async () => {
    setAiConsent(session(null));
    render(<AskTheBook {...book} />);
    expect(await screen.findByText(/Hi! I’ve been reading along with you/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: CONSENT_TITLE })).toBeNull();
    expect(mocks.aiConsent).not.toHaveBeenCalled();
    expect(mothliClosed()).toBe(false);
  });
});
