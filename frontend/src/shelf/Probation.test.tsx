/** Probation for a new way of signing in (ADR 0052) on the web: the refusal told in plain words,
 * the notices that ask "Yes, this was me" / "No, remove it", and what "Where you're signed in"
 * offers a new way's own session (nothing to change). */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  signedInPlaces: vi.fn(), confirmNewWay: vi.fn(), removeWay: vi.fn(), acknowledgeNotice: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import { ApiError, type IdentityNotice } from "../api";
import { announceNewSignInMethod } from "../pwa/offline";
import { ProbationNotice, probationLine } from "./ProbationNotice";
import { WaysOnArrival } from "./WaysOnArrival";
import { stepUpHref } from "./waysWords";
import { WhereSignedIn } from "./WhereSignedIn";

const session = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example", email: "wren@gmail.com" },
  expires_at: "2099-01-01T00:00:00+00:00", sign_in_methods: ["google", "apple"],
};
const apple = { id: "22222222-2222-4222-8222-222222222222" };
const places = [
  { id: "a", kind: "web", device_label: "Web", created_at: "2026-12-01T00:00:00Z", last_seen_at: "2026-12-03T00:00:00Z", current: true },
  { id: "b", kind: "ios", device_label: "iPhone", created_at: "2026-12-01T00:00:00Z", last_seen_at: "2026-12-02T00:00:00Z", current: false },
];
const asking: IdentityNotice = {
  id: "33333333-3333-4333-8333-333333333333", kind: "identity_added", provider: "apple", client_kind: "ios",
  automatic: true, at: "2026-12-03T10:00:00Z", identity_id: apple.id, answer: true,
};
const assign = vi.fn();
const realLocation = window.location;

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.signedInPlaces.mockResolvedValue(places);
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
    const sheet = await screen.findByRole("dialog", { name: "Where you’re signed in" });
    expect(within(sheet).getByText(/sign out everywhere too/)).toBeTruthy();
    expect(within(sheet).getByRole("button", { name: "Sign out everywhere" })).toBeTruthy();
    expect(mocks.removeWay).toHaveBeenCalledWith(apple.id);
  });

  // Catches: an answer the server takes only after a fresh sign-in left with no way to give one,
  // or one way singled out instead of the account's own.
  test.each([
    ["no", "No, remove it", new ApiError("reauth", 403, "reauth_required")],
    ["yes", "Yes, this was me", new ApiError("reauth", 403, "reauth_required")],
    ["yes from the device that added it", "Yes, this was me", new ApiError("elsewhere", 409, "confirm_elsewhere")],
  ])("%s, where a fresh sign-in is needed first, offers one with each of the account's ways", async (_, button, refusal) => {
    mocks.removeWay.mockRejectedValue(refusal);
    mocks.confirmNewWay.mockRejectedValue(refusal);
    render(<WaysOnArrival session={{ ...session, methods: ["apple", "email"], notices: [asking] }} />);
    fireEvent.click(screen.getByRole("button", { name: button }));
    const region = screen.getByRole("region", { name: "About how you sign in" });
    const offered = (await within(region).findAllByRole("link", { name: /^Sign in again/ }))
      .map((link) => link.getAttribute("href"));
    expect(offered).toEqual([stepUpHref("apple"), stepUpHref("email")]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("without the account's ways, signing in again leaves the way to the server", async () => {
    mocks.confirmNewWay.mockRejectedValue(new ApiError("reauth", 403, "reauth_required"));
    render(<WaysOnArrival session={{ ...session, notices: [asking] }} />);
    fireEvent.click(screen.getByRole("button", { name: "Yes, this was me" }));
    expect((await screen.findByRole("link", { name: "Sign in again" })).getAttribute("href")).toBe(stepUpHref(null));
  });
});

describe("the sheet", () => {
  // Catches: a session on probation offered sign-outs the server refuses.
  test("on probation lists the devices and offers nothing to change", async () => {
    render(<WhereSignedIn probation={{ until: "2026-12-10T10:00:00Z" }} onClose={() => {}} />);
    await screen.findByText("iPhone");
    expect(screen.getByText(/You signed in a new way/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Sign out/ })).toBeNull();
  });
});
