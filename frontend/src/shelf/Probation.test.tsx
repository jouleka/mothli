/** Probation for a new way of signing in (ADR 0052) on the web: the refusal told in plain words,
 * the notices that ask "Yes, this was me" / "No, remove it", and what the Ways to sign in sheet
 * offers a new way's own session (only "This isn't my account"). */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  waysToSignIn: vi.fn(), signedInPlaces: vi.fn(), confirmNewWay: vi.fn(), notMine: vi.fn(),
  removeWay: vi.fn(), acknowledgeNotice: vi.fn(), pendingWay: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import { ApiError, type AutoLink, type IdentityNotice, type WayOfSigningIn } from "../api";
import { announceNewSignInMethod } from "../pwa/offline";
import { ProbationNotice, probationLine } from "./ProbationNotice";
import { WaysOnArrival } from "./WaysOnArrival";
import { WaysToSignIn } from "./WaysToSignIn";

const AUTO_OFF: AutoLink = { state: "unasked", effective: "off", offered: false, ask: false, notice: false };
const session = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example", email: "wren@gmail.com" },
  expires_at: "2099-01-01T00:00:00+00:00", sign_in_methods: ["google", "apple"], auto_link: AUTO_OFF,
};
const google: WayOfSigningIn = {
  id: "11111111-1111-4111-8111-111111111111", provider: "google-oauth2", email_hint: "w•••@gmail.com",
  linked_at: "2026-03-12T10:00:00Z", last_login_at: null, linked_via: "created", current: true, new: false,
};
const apple: WayOfSigningIn = {
  id: "22222222-2222-4222-8222-222222222222", provider: "apple", email_hint: "w•••@icloud.com",
  linked_at: "2026-12-03T10:00:00Z", last_login_at: null, linked_via: "auto", current: false, new: true,
};
const asking: IdentityNotice = {
  id: "33333333-3333-4333-8333-333333333333", kind: "identity_added", provider: "apple", client_kind: "ios",
  automatic: true, at: "2026-12-03T10:00:00Z", identity_id: apple.id, answer: true,
};
const assign = vi.fn();
const realLocation = window.location;

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.waysToSignIn.mockResolvedValue([google, apple]);
  mocks.signedInPlaces.mockResolvedValue([]);
  assign.mockReset();
  Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
});

afterEach(() => {
  cleanup();
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
});

describe("a refusal on probation", () => {
  test("is said in plain words, with the day when the time-out applies", async () => {
    const now = new Date("2026-12-04T12:00:00Z");
    expect(probationLine("2026-12-10T10:00:00Z", now)).toBe(
      "For your safety, a new way of signing in can’t do this yet. Confirm it from a device you already use, or try again on 10 Dec.");
    expect(probationLine(null, now)).toBe(
      "For your safety, a new way of signing in can’t do this yet. Confirm it from a device you already use.");
    const { baseElement } = render(<ProbationNotice />);
    expect(screen.queryByRole("region")).toBeNull();
    act(() => announceNewSignInMethod(null));
    expect(screen.getByRole("alert").textContent).toContain("Confirm it from a device you already use.");
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "OK" }));
    expect(screen.queryByRole("region")).toBeNull();
  });

  // Catches: a refusal for probation that the app never hears of (the server's code not told).
  test("the server's refusal reaches the notice", async () => {
    const { api } = await vi.importActual<typeof import("../api")>("../api");
    const told = vi.fn();
    window.addEventListener("mothli:new-sign-in-method", told);
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(
      JSON.stringify({ detail: { code: "new_sign_in_method", until: "2026-12-10T10:00:00+00:00" } }),
      { status: 403, headers: { "content-type": "application/json" } }));
    await expect(api.signOutEverywhere()).rejects.toBeInstanceOf(ApiError);
    expect((told.mock.calls[0][0] as CustomEvent).detail).toBe("2026-12-10T10:00:00+00:00");
    window.removeEventListener("mothli:new-sign-in-method", told);
    vi.restoreAllMocks();
  });
});

describe("a notice about a new way", () => {
  test("asks yes or no, never OK; yes confirms it", async () => {
    mocks.confirmNewWay.mockResolvedValue({ status: "confirmed" });
    const { baseElement } = render(<WaysOnArrival session={{ ...session, notices: [asking] }} />);
    const region = screen.getByRole("region", { name: "About how you sign in" });
    expect(within(region).queryByRole("button", { name: /^OK/ })).toBeNull();
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(within(region).getByRole("button", { name: "Yes, this was me" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "About how you sign in" })).toBeNull());
    expect(mocks.confirmNewWay).toHaveBeenCalledWith(apple.id);
    expect(mocks.acknowledgeNotice).not.toHaveBeenCalled();
  });

  test("no removes it, then offers signing out everywhere", async () => {
    mocks.removeWay.mockResolvedValue({ status: "removed", this_session_ended: false });
    render(<WaysOnArrival session={{ ...session, notices: [asking] }} />);
    fireEvent.click(screen.getByRole("button", { name: "No, remove it" }));
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(within(sheet).getByText(/sign out everywhere too/)).toBeTruthy();
    expect(within(sheet).getByRole("button", { name: "Sign out everywhere" })).toBeTruthy();
    expect(mocks.removeWay).toHaveBeenCalledWith(apple.id);
  });

  test("no from a session that must sign in again first offers that", async () => {
    mocks.removeWay.mockRejectedValue(new ApiError("reauth", 403, "reauth_required"));
    render(<WaysOnArrival session={{ ...session, notices: [asking] }} />);
    fireEvent.click(screen.getByRole("button", { name: "No, remove it" }));
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(await within(sheet).findByRole("link", { name: "Sign in again" })).toBeTruthy();
  });
});

describe("the sheet", () => {
  test("from a device the reader already uses, a new way can be confirmed", async () => {
    mocks.confirmNewWay.mockResolvedValue({ status: "confirmed" });
    render(<WaysToSignIn methods={["google", "apple"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    expect(await screen.findByText("(new, not confirmed yet)", { exact: false })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Yes, Apple was me" }));
    await waitFor(() => expect(mocks.confirmNewWay).toHaveBeenCalledWith(apple.id));
  });

  // Catches: the server's refusal to remove an older way while a newer one is unconfirmed,
  // or to let the session that added a way vouch for it, shown as a bare failure.
  test("says why an older way cannot go yet, and why this device cannot vouch", async () => {
    mocks.removeWay.mockRejectedValue(new ApiError("newer", 409, "confirm_newer_first"));
    mocks.confirmNewWay.mockRejectedValue(new ApiError("elsewhere", 409, "confirm_elsewhere"));
    render(<WaysToSignIn methods={["google", "apple"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove Google (w•••@gmail.com)" }));
    fireEvent.click(within(screen.getByRole("group", { name: /^Remove Google/ })).getByRole("button", { name: "Remove" }));
    expect((await screen.findByRole("alert")).textContent).toContain("hasn’t been confirmed yet");
    fireEvent.click(screen.getByRole("button", { name: "Yes, Apple was me" }));
    expect((await screen.findAllByText(/after signing in again the way you used before/)).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Sign in again" })).toBeTruthy();
  });

  // Catches: one way singled out (the first in screen order, or Google when nothing is known)
  // for "signing in again", instead of the account's own ways.
  test("never names one way to sign in again with, and offers the account's own", async () => {
    mocks.confirmNewWay.mockRejectedValue(new ApiError("elsewhere", 409, "confirm_elsewhere"));
    render(<WaysToSignIn methods={["google", "apple"]} autoLink={AUTO_OFF} stepUpWays={["apple", "email"]}
      onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Yes, Apple was me" }));
    await screen.findAllByText(/the way you used before/);
    expect(screen.queryByText(/signing in again with/)).toBeNull();
    const offered = screen.getAllByRole("link", { name: /^Sign in again/ }).map((link) => link.getAttribute("href"));
    expect(offered).toEqual([
      expect.stringContaining("method=apple"), expect.stringContaining("method=email")]);
    expect(offered.some((href) => href?.includes("method=google"))).toBe(false);
  });

  // Catches: a session on probation offered changes the server refuses (add, remove, the
  // setting, signing others out), or not offered the one thing it may do.
  test("a “yes” that needs a fresh sign-in offers one", async () => {
    mocks.confirmNewWay.mockRejectedValue(new ApiError("reauth", 403, "reauth_required"));
    render(<WaysOnArrival session={{ ...session, notices: [asking] }} />);
    fireEvent.click(screen.getByRole("button", { name: "Yes, this was me" }));
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(await within(sheet).findByRole("link", { name: "Sign in again" })).toBeTruthy();
  });

  // Catches: "This isn't my account" offered here, where the server always refuses it
  // (`409 not_pending`): it belongs to "Welcome back" alone (ADR 0054).
  test("on probation offers nothing to change, not even “This isn’t my account”", async () => {
    mocks.waysToSignIn.mockResolvedValue([{ ...google, current: false }, { ...apple, current: true }]);
    render(<WaysToSignIn methods={["google", "apple"]} autoLink={{ ...AUTO_OFF, offered: true }}
      probation={{ until: "2026-12-10T10:00:00Z" }} onClose={() => {}} />);
    await screen.findByText("(new, not confirmed yet)", { exact: false });
    expect(screen.getByText(/You signed in a new way/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Add/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out everywhere" })).toBeNull();
    expect(screen.queryByRole("button", { name: /was me/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "This isn’t my account" })).toBeNull();
    expect(mocks.notMine).not.toHaveBeenCalled();
  });
});
