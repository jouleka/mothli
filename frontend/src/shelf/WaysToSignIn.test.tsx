/** "Ways to sign in" (ADR 0051): nothing of it for an account the server names none for, the
 * sheet's ways, adding with the server's markers and the plain confirmation, removing, the
 * setting, where the reader is signed in, signing out everywhere, the one-time question and the
 * notices kept until seen. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  recollections: vi.fn(), plan: vi.fn(), logout: vi.fn(), deleteAccount: vi.fn(), exportAccount: vi.fn(),
  waysToSignIn: vi.fn(), pendingWay: vi.fn(), confirmWay: vi.fn(), cancelWay: vi.fn(), removeWay: vi.fn(),
  setAutoLink: vi.fn(), autoLinkSeen: vi.fn(), signedInPlaces: vi.fn(), endSignedInPlace: vi.fn(),
  signOutEverywhere: vi.fn(), acknowledgeNotice: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import { ApiError, type AutoLink, type IdentityNotice, type WayOfSigningIn } from "../api";
import { Account } from "./Account";
import { WaysOnArrival } from "./WaysOnArrival";
import { WaysToSignIn } from "./WaysToSignIn";
import { addressHint, confirmLine, noticeLine, shortDay, stepUpHref, waysMarker } from "./waysWords";

const B = "•••";
const base = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example", email: "wren@gmail.com" },
  expires_at: "2099-01-01T00:00:00+00:00",
};
const AUTO_OFF: AutoLink = { state: "unasked", effective: "off", offered: false, ask: false, notice: false };
const withWays = { ...base, sign_in_methods: ["google", "apple"], notices: [], auto_link: AUTO_OFF };
const google: WayOfSigningIn = {
  id: "11111111-1111-4111-8111-111111111111", provider: "google-oauth2", email_hint: `w${B}@gmail.com`,
  linked_at: "2026-03-12T10:00:00+00:00", last_login_at: null, linked_via: "created", current: true,
};
const apple: WayOfSigningIn = {
  id: "22222222-2222-4222-8222-222222222222", provider: "apple", email_hint: `x${B}@privaterelay.appleid.com`,
  linked_at: "2026-12-03T10:00:00+00:00", last_login_at: null, linked_via: "added", current: false,
};
const pending = {
  status: "pending" as const,
  account: { name: "Wren Example", provider: "google-oauth2", email_hint: `w${B}@gmail.com` },
  new_identity: { provider: "apple", email_hint: `x${B}@privaterelay.appleid.com` },
  expires_at: "2099-01-01T00:00:00+00:00",
};
const places = [
  { id: "a", kind: "web", device_label: "Web", created_at: "2026-12-01T00:00:00Z", last_seen_at: "2026-12-03T00:00:00Z", current: true },
  { id: "b", kind: "ios", device_label: "iPhone", created_at: "2026-12-01T00:00:00Z", last_seen_at: "2026-12-02T00:00:00Z", current: false },
];
const assign = vi.fn();
const realLocation = window.location;
/** The page as the server's return leaves it (the real address, so the marker can be read and
 * taken out of it). */
function arriveAt(path: string) {
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
  window.history.replaceState(null, "", path);
}

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.recollections.mockResolvedValue({ recollections: [], hidden: 0 });
  mocks.plan.mockRejectedValue(new ApiError("Not Found", 404));
  mocks.waysToSignIn.mockResolvedValue([google]);
  mocks.signedInPlaces.mockResolvedValue(places);
  mocks.acknowledgeNotice.mockResolvedValue(undefined);
  assign.mockReset();
  Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  cleanup();
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
});

describe("the words", () => {
  test("say each change, the confirmation and an address as the design writes them", () => {
    const now = new Date("2026-12-10T12:00:00Z");
    const notice: IdentityNotice = {
      id: "n", kind: "identity_added", provider: "apple", client_kind: "ios", automatic: false,
      at: "2026-12-03T10:00:00Z",
    };
    expect(noticeLine(notice, now)).toBe("Apple was added as a way to sign in on 3 Dec, on an iPhone.");
    expect(noticeLine({ ...notice, kind: "identity_removed", client_kind: "web" }, now))
      .toBe("Apple was removed as a way to sign in on 3 Dec, on the web.");
    expect(noticeLine({ ...notice, kind: "signed_out_everywhere", provider: null }, now))
      .toBe("You signed out everywhere on 3 Dec, on an iPhone. Your ways to sign in are as they were.");
    expect(confirmLine(pending)).toBe(
      `Add this Apple ID (x${B}@privaterelay.appleid.com) as a way to sign in to the Mothli account of ` +
      `Wren Example (Google, w${B}@gmail.com)? Only continue if this Apple ID is yours. Anyone who can ` +
      "sign in with it will see your books and conversations.");
    expect(addressHint("jurgen@gmail.com")).toBe(`j${B}@gmail.com`);
    expect(addressHint("nobody")).toBeNull();
    expect(shortDay("2025-03-12T10:00:00Z", now)).toBe("12 Mar 2025");
    expect(stepUpHref("google")).toBe("/api/auth/login?intent=reauth&method=google&return_to=%2F%3Fways%3Dopen");
    expect(waysMarker("?ways=confirm")).toBe("confirm");
    expect(waysMarker("?ways=https://elsewhere")).toBeNull();
  });
});

describe("with the server's defaults", () => {
  // Catches: anything of Ways to sign in shown, or asked of the server, for an account whose
  // session names none of it (every account, with the defaults).
  test("nothing is shown or asked", async () => {
    arriveAt("/?ways=confirm");
    render(<><Account session={base} onClose={() => {}} /><WaysOnArrival session={base} /></>);
    await act(() => new Promise((settled) => setTimeout(settled, 0)));
    expect(screen.queryByRole("button", { name: "Ways to sign in" })).toBeNull();
    expect(screen.queryByRole("dialog", { name: "Ways to sign in" })).toBeNull();
    expect(screen.queryByRole("region", { name: "About how you sign in" })).toBeNull();
    expect(mocks.waysToSignIn).not.toHaveBeenCalled();
    expect(mocks.pendingWay).not.toHaveBeenCalled();
  });
});

describe("the sheet", () => {
  test("opens from the account, lists the ways and the places, and offers each open way to add", async () => {
    mocks.waysToSignIn.mockResolvedValue([google, apple]);
    const { baseElement } = render(<Account session={withWays} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Ways to sign in" }));
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(await within(sheet).findByText(`· x${B}@privaterelay.appleid.com`, { exact: false })).toBeTruthy();
    expect(within(sheet).getByText("(you signed in with this here)", { exact: false })).toBeTruthy();
    expect(within(sheet).getByRole("link", { name: "Add Apple" }).getAttribute("href"))
      .toBe("/api/auth/login?intent=add_identity&method=apple");
    expect(within(sheet).getByRole("link", { name: "Add Google" })).toBeTruthy();
    expect(within(sheet).queryByRole("link", { name: "Add Email" })).toBeNull();
    expect(await within(sheet).findByText("iPhone")).toBeTruthy();
    expect(within(sheet).queryByRole("checkbox")).toBeNull();          // the setting is not offered
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    const back = await screen.findByRole("dialog", { name: "Your account" });
    await waitFor(() => expect(document.activeElement).toBe(within(back).getByRole("button", { name: "Ways to sign in" })));
  });

  test("never offers to remove the only way", async () => {
    render(<WaysToSignIn methods={["google"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    await screen.findByText("Google");
    expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
  });

  // Catches: a way removed without a fresh sign-in where the server asks for one, or the reader
  // left without a way to give one.
  test("a removal that needs a fresh sign-in offers one, with the way this session used", async () => {
    mocks.waysToSignIn.mockResolvedValue([google, apple]);
    mocks.removeWay.mockRejectedValue(new ApiError("reauth", 403, "reauth_required"));
    render(<WaysToSignIn methods={["google", "apple"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: `Remove Apple (x${B}@privaterelay.appleid.com)` }));
    fireEvent.click(within(screen.getByRole("group", { name: /^Remove Apple/ })).getByRole("button", { name: "Remove" }));
    const again = await screen.findByRole("link", { name: "Sign in again" });
    expect(again.getAttribute("href")).toBe(stepUpHref("google"));
    expect(mocks.removeWay).toHaveBeenCalledWith(apple.id);
  });

  test("removing the way this session used signs this browser out", async () => {
    mocks.waysToSignIn.mockResolvedValue([google, apple]);
    mocks.removeWay.mockResolvedValue({ status: "removed", this_session_ended: true });
    render(<WaysToSignIn methods={["google"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: `Remove Google (w${B}@gmail.com)` }));
    // A second step names the way and says this device will be signed out; nothing before it.
    const step = screen.getByRole("group", { name: /^Remove Google/ });
    expect(step.textContent).toContain("you’ll be signed out here");
    expect(mocks.removeWay).not.toHaveBeenCalled();
    fireEvent.click(within(step).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  test("signing out everywhere asks once more, then ends every session and goes to the welcome", async () => {
    mocks.signOutEverywhere.mockResolvedValue({ ended: 2 });
    render(<WaysToSignIn methods={["google"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    expect(screen.getByText("Sign out on every device, this one too? Your ways to sign in stay as they are.")).toBeTruthy();
    expect(mocks.signOutEverywhere).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  test("another place can be signed out; this one is not offered", async () => {
    mocks.endSignedInPlace.mockResolvedValue(undefined);
    render(<WaysToSignIn methods={["google"]} autoLink={AUTO_OFF} onClose={() => {}} />);
    const out = await screen.findAllByRole("button", { name: /^Sign out on/ });
    expect(out).toHaveLength(1);
    fireEvent.click(out[0]);
    await waitFor(() => expect(screen.queryByText("iPhone")).toBeNull());
    expect(mocks.endSignedInPlace).toHaveBeenCalledWith("b");
  });

  test("the setting is a plain switch where it exists", async () => {
    const offered: AutoLink = { state: "off", effective: "off", offered: true, ask: false, notice: false };
    mocks.setAutoLink.mockResolvedValue({ ...offered, state: "on", effective: "on" });
    render(<WaysToSignIn methods={["google"]} autoLink={offered} onClose={() => {}} />);
    const box = screen.getByRole("checkbox", { name: "Connect new ways to sign in automatically when the email matches" });
    expect((box as HTMLInputElement).checked).toBe(false);
    fireEvent.click(box);
    await waitFor(() => expect((box as HTMLInputElement).checked).toBe(true));
    expect(mocks.setAutoLink).toHaveBeenCalledWith("on");
  });
});

describe("adding a way, after the server's return", () => {
  // Catches: a way joined without the reader's plain yes, or a yes that does not name both sides.
  test("the confirmation names the account and the new way, and adds it only on yes", async () => {
    arriveAt("/?ways=confirm");
    mocks.pendingWay.mockResolvedValue(pending);
    mocks.confirmWay.mockResolvedValue({ status: "added", identity: apple });
    const { baseElement } = render(<WaysOnArrival session={withWays} />);
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(window.location.search).toBe("");                       // read once
    expect(await within(sheet).findByText(confirmLine(pending))).toBeTruthy();
    expect(mocks.confirmWay).not.toHaveBeenCalled();
    expect(await axeAA(baseElement)).toHaveNoViolations();
    mocks.waysToSignIn.mockResolvedValue([google, apple]);
    fireEvent.click(within(sheet).getByRole("button", { name: "Add Apple" }));
    await waitFor(() => expect(within(sheet).queryByText(confirmLine(pending))).toBeNull());
    expect(mocks.confirmWay).toHaveBeenCalledTimes(1);
    expect(await within(sheet).findByText(`· x${B}@privaterelay.appleid.com`, { exact: false })).toBeTruthy();
  });

  test("cancel drops it", async () => {
    arriveAt("/?ways=confirm");
    mocks.pendingWay.mockResolvedValue(pending);
    mocks.cancelWay.mockResolvedValue(undefined);
    render(<WaysOnArrival session={withWays} />);
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    fireEvent.click(await within(sheet).findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(within(sheet).queryByText(confirmLine(pending))).toBeNull());
    expect(mocks.cancelWay).toHaveBeenCalledTimes(1);
    expect(mocks.confirmWay).not.toHaveBeenCalled();
  });

  // Catches: a marker anyone can link to telling the reader to do something that matters
  // (delete an account, remove a way): why a way was not added is said neutrally.
  test.each([
    ["in-use", "That way of signing in couldn’t be added here."],
    ["limit", "That way of signing in couldn’t be added here."],
    ["closed", "This way of signing in isn’t available yet."],
    ["already", "That way of signing in is already one of yours here."],
    ["failed", "I couldn’t add that just now. Try again in a moment."],
  ])("the marker %s says why not", async (marker, line) => {
    arriveAt(`/?ways=${marker}`);
    render(<WaysOnArrival session={withWays} />);
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    expect(within(sheet).getByText(line, { exact: false })).toBeTruthy();
    expect(mocks.pendingWay).not.toHaveBeenCalled();
  });

  test("the marker reauth offers the fresh sign-in", async () => {
    arriveAt("/?ways=reauth");
    render(<WaysOnArrival session={withWays} />);
    const sheet = await screen.findByRole("dialog", { name: "Ways to sign in" });
    await within(sheet).findByText("Google");
    expect(within(sheet).getByRole("link", { name: "Sign in again" }).getAttribute("href")).toBe(stepUpHref("google"));
  });
});

describe("on arrival", () => {
  test("asks once whether to connect new ways automatically; Not now is no", async () => {
    const asking: AutoLink = { state: "unasked", effective: "off", offered: true, ask: true, notice: false };
    mocks.setAutoLink.mockResolvedValue({ ...asking, state: "off", ask: false });
    const { baseElement } = render(<WaysOnArrival session={{ ...withWays, auto_link: asking }} />);
    const question = screen.getByRole("alertdialog", { name: "Connect new ways to sign in automatically?" });
    expect(within(question).getByText(/w•••@gmail\.com/)).toBeTruthy();
    expect(document.activeElement).toBe(within(question).getByRole("button", { name: "Not now" }));
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(within(question).getByRole("button", { name: "Not now" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(mocks.setAutoLink).toHaveBeenCalledWith("off");
  });

  test("each notice stays until the reader says OK, and OK tells the server", async () => {
    const notices: IdentityNotice[] = [{
      id: "33333333-3333-4333-8333-333333333333", kind: "identity_added", provider: "apple", client_kind: "ios",
      automatic: false, at: "2026-12-03T10:00:00Z",
    }];
    const { baseElement } = render(<WaysOnArrival session={{ ...withWays, notices }} />);
    const region = screen.getByRole("region", { name: "About how you sign in" });
    const line = noticeLine(notices[0]);
    expect(within(region).getByText(line)).toBeTruthy();
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(within(region).getByRole("button", { name: `OK: ${line}` }));
    expect(screen.queryByRole("region", { name: "About how you sign in" })).toBeNull();
    expect(mocks.acknowledgeNotice).toHaveBeenCalledWith(notices[0].id);
  });

  test("the notice that new ways now connect automatically is shown once", async () => {
    const told: AutoLink = { state: "unasked", effective: "on", offered: true, ask: false, notice: true };
    mocks.autoLinkSeen.mockResolvedValue({ ...told, notice: false });
    render(<WaysOnArrival session={{ ...withWays, auto_link: told }} />);
    const region = screen.getByRole("region", { name: "About how you sign in" });
    expect(within(region).getByText(/We now connect a new way to sign in/)).toBeTruthy();
    fireEvent.click(within(region).getByRole("button", { name: "OK" }));
    expect(screen.queryByRole("region", { name: "About how you sign in" })).toBeNull();
    expect(mocks.autoLinkSeen).toHaveBeenCalledTimes(1);
  });
});
