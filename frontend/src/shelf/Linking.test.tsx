/** Linking by address on the web (ADR 0054): "Welcome back" before anything of the account,
 * with "This isn't my account" first; the create page and "I already use Mothli"; confirming by
 * a fresh emailed code; the deleting line; and the owner's notice when a link was never entered. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  acceptEntry: vi.fn(), notMine: vi.fn(), createAccount: vi.fn(), cancelPendingSignIn: vi.fn(),
  pendingSignIn: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import type { IdentityNotice } from "../api";
import { forgetSite, knowSite } from "../public/PublicPage";
import { PendingSignIn, pendingMarker } from "./PendingSignIn";
import { SignInGate } from "./SignIn";
import { noticeLine } from "./waysWords";
import { WelcomeBack, welcomeLine, type Linked } from "./WelcomeBack";

const linked: Linked = {
  identity_id: "44444444-4444-4444-8444-444444444444", method: "email",
  email_hint: "j•••@gmail.com", account_created_at: "2026-03-12T10:00:00Z", books: 14,
  conversations: 9, other_methods: ["google"], devices: 2,
};
const assign = vi.fn();
const realLocation = window.location;

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  assign.mockReset();
  Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
});

afterEach(() => {
  cleanup();
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
  history.replaceState(null, "", "/");
  forgetSite();
});

describe("Welcome back", () => {
  // Catches: the device count left out when the account has no other way of signing in.
  test("always says how many devices the account is signed in on", () => {
    expect(welcomeLine({ ...linked, other_methods: [], devices: 1 })).toBe(
      "This Mothli account uses j•••@gmail.com. It was started on 12 Mar 2026 and has 14 books and 9 " +
      "conversations. It is signed in on 1 device. Is this your account?");
    expect(welcomeLine({ ...linked, other_methods: [], devices: 0 })).toContain("It is signed in on 0 devices.");
  });

  test("says what the account is, in the design's words", () => {
    expect(welcomeLine(linked)).toBe(
      "This Mothli account uses j•••@gmail.com. It was started on 12 Mar 2026 and has 14 books and 9 " +
      "conversations. It also signs in with Google, on 2 devices. Is this your account?");
  });

  // Catches: the account entered (the shelf drawn) before the person has answered.
  test("comes before anything of the account, focused on “This isn’t my account”", async () => {
    const { baseElement } = render(
      <SignInGate session={{ entry: "pending", linked } as never}><p>The shelf</p></SignInGate>);
    expect(screen.queryByText("The shelf")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "This isn’t my account" }));
    expect(await axeAA(baseElement)).toHaveNoViolations();
  });

  test("“Yes, that’s mine” enters the account", async () => {
    mocks.acceptEntry.mockResolvedValue(undefined);
    render(<WelcomeBack linked={linked} />);
    fireEvent.click(screen.getByRole("button", { name: "Yes, that’s mine" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  test("“This isn’t my account” disconnects it and offers a new account of their own", async () => {
    mocks.notMine.mockResolvedValue({ status: "removed" });
    mocks.createAccount.mockResolvedValue({ status: "created" });
    render(<WelcomeBack linked={linked} />);
    fireEvent.click(screen.getByRole("button", { name: "This isn’t my account" }));
    expect(await screen.findByText(/We’ve disconnected Email from that account and told its owner/)).toBeTruthy();
    expect(mocks.notMine).toHaveBeenCalledWith(linked.identity_id);
    fireEvent.click(screen.getByRole("button", { name: "Create a new account" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  // Catches: the other account's preview ways taken from a session still waiting for "Welcome
  // back", or this browser's own reader's preview ways cleared by "This isn't my account".
  test("takes no preview ways from that account, and keeps this browser's own", async () => {
    localStorage.setItem("mothli.preview-methods", JSON.stringify(["apple"]));
    render(<SignInGate session={{ entry: "pending", linked, preview_methods: ["email"] } as never}>
      <p>The shelf</p></SignInGate>);
    expect(JSON.parse(localStorage.getItem("mothli.preview-methods") ?? "null")).toEqual(["apple"]);
    cleanup();
    mocks.notMine.mockResolvedValue({ status: "removed" });
    render(<WelcomeBack linked={linked} />);
    fireEvent.click(screen.getByRole("button", { name: "This isn’t my account" }));
    await screen.findByText(/We’ve disconnected Email/);
    expect(JSON.parse(localStorage.getItem("mothli.preview-methods") ?? "null")).toEqual(["apple"]);
  });

  // Catches: a create ticket whose way linked again meanwhile treated as a failure to retry, or
  // anything but "sign in again" (the server never enters the account it belongs to).
  test("a new account the server refuses because the way is in an account sends them to sign in again", async () => {
    const { ApiError } = await import("../api");
    mocks.notMine.mockResolvedValue({ status: "removed" });
    mocks.createAccount.mockRejectedValue(new ApiError("identity_known", 409, "identity_known"));
    render(<WelcomeBack linked={linked} />);
    fireEvent.click(screen.getByRole("button", { name: "This isn’t my account" }));
    fireEvent.click(await screen.findByRole("button", { name: "Create a new account" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/?signin=again"));
  });
});

describe("a sign-in that did not go straight in", () => {
  test("reads the server's markers, and nothing else", () => {
    expect(pendingMarker("?signin=new-match")).toEqual({ kind: "new-match", on: null });
    expect(pendingMarker("?signin=deleting&on=2027-01-04")).toEqual({ kind: "deleting", on: "2027-01-04" });
    expect(pendingMarker("?signin=deleting&on=tomorrow")).toEqual({ kind: "deleting", on: null });
    expect(pendingMarker("?signin=somewhere")).toBeNull();
  });

  test("a possible account: create one, or sign in the usual way and add it", async () => {
    mocks.pendingSignIn.mockResolvedValue({ kind: "new", method: "apple", email_hint: "j•••@example.com" });
    mocks.cancelPendingSignIn.mockResolvedValue(undefined);
    render(<PendingSignIn marker={{ kind: "new-match", on: null }} />);
    expect(await screen.findByText("There may already be a Mothli account for j•••@example.com.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "I already use Mothli" }));
    expect(await screen.findByText("Sign in the way you usually do. Then add Apple under Account › Ways to sign in."))
      .toBeTruthy();
    expect(mocks.createAccount).not.toHaveBeenCalled();
  });

  test("a hidden address: this Apple ID isn’t connected yet", async () => {
    mocks.pendingSignIn.mockResolvedValue({ kind: "new", method: "apple", email_hint: null });
    mocks.createAccount.mockResolvedValue({ status: "created" });
    render(<PendingSignIn marker={{ kind: "new", on: null }} />);
    expect(await screen.findByText("This Apple ID isn’t connected to a Mothli account yet.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create a new account" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  test("a weak address: a fresh code to it first", async () => {
    mocks.pendingSignIn.mockResolvedValue({ kind: "confirm", method: "apple", email_hint: "j•••@gmail.com" });
    render(<PendingSignIn marker={{ kind: "confirm-email", on: null }} />);
    expect(await screen.findByText("To connect Apple to your Mothli account, enter the code we’ll email to j•••@gmail.com."))
      .toBeTruthy();
    expect(screen.getByRole("link", { name: "Email me a code" }).getAttribute("href")).toBe("/api/auth/login?confirm=1");
  });

  test("the account for that address waits to be deleted", () => {
    render(<PendingSignIn marker={{ kind: "deleting", on: "2027-01-04" }} />);
    expect(screen.getByRole("status").textContent).toContain("waiting to be deleted on 4 Jan");
  });

  test("the welcome reads the marker once and takes it out of the address", () => {
    knowSite({ operator: null, plan: null, writer: null });
    Object.defineProperty(window, "location", { configurable: true, value: realLocation });
    history.replaceState(null, "", "/?signin=deleting&on=2027-01-04");
    render(<SignInGate session={null}><p>The shelf</p></SignInGate>);
    expect(screen.getAllByText(/waiting to be deleted on 4 Jan/).length).toBeGreaterThan(0);
    expect(window.location.search).toBe("");
  });
});

test("the owner is told of a link that was never entered, or disowned (wording 16)", () => {
  const notice: IdentityNotice = {
    id: "n", kind: "identity_removed", provider: "apple", client_kind: null, automatic: true,
    at: "2026-12-03T10:00:00Z", reason: "not_accepted", email_hint: "j•••@gmail.com",
  };
  const now = new Date("2026-12-04T10:00:00Z");
  expect(noticeLine(notice, now)).toBe(
    "Someone signed in with Apple using j•••@gmail.com on 3 Dec and didn’t continue. Nothing changed. If this " +
    "wasn’t you, you can turn off connecting new ways to sign in automatically in Ways to sign in.");
  expect(noticeLine({ ...notice, reason: "not_mine" }, now)).toContain("and said this isn’t their account.");
});
