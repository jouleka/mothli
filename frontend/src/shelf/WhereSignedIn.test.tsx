/** "Where you're signed in": the account's entry (wherever the server lists the sessions, Google
 * alone included), the sheet's sessions with signing out on another device and everywhere, and
 * nothing else of the old "Ways to sign in" (no ways, no adding, no removing, no setting). On
 * arrival: never the one-time question about connecting new ways automatically, the notices kept
 * until seen, and the server's marker. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  recollections: vi.fn(), plan: vi.fn(), logout: vi.fn(), deleteAccount: vi.fn(), exportAccount: vi.fn(),
  signedInPlaces: vi.fn(), endSignedInPlace: vi.fn(), signOutEverywhere: vi.fn(), acknowledgeNotice: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import { ApiError, type IdentityNotice } from "../api";
import { Account } from "./Account";
import { WaysOnArrival } from "./WaysOnArrival";
import { WhereSignedIn } from "./WhereSignedIn";
import { noticeLine, shortDay, stepUpHref, waysMarker } from "./waysWords";

const TITLE = "Where you’re signed in";
/** A session from a server with its defaults: Google only, nothing about ways at all. */
const base = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example", email: "wren@gmail.com" },
  expires_at: "2099-01-01T00:00:00+00:00",
};
/** A session from an older server that still names its ways and asks the one-time question. */
const asking = { state: "unasked", effective: "off", offered: true, ask: true, notice: false };
const withWays = { ...base, sign_in_methods: ["google", "apple"], notices: [], auto_link: asking };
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
const settle = () => act(() => new Promise((settled) => setTimeout(settled, 0)));

/** Nothing of what was taken away, anywhere on the page. */
function expectNothingOfTheWays() {
  expect(screen.queryByRole("link", { name: /^Add / })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Add / })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByText(/Add a way to sign in/)).toBeNull();
  expect(screen.queryByText(/Connect new ways to sign in/)).toBeNull();
  expect(screen.queryByText(/Ways to sign in/)).toBeNull();
  expect(screen.queryByRole("alertdialog")).toBeNull();
}

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.recollections.mockResolvedValue({ recollections: [], hidden: 0 });
  mocks.plan.mockRejectedValue(new ApiError("Not Found", 404));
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
  test("say each change as the design writes them, and read only the marker that opens the sheet", () => {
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
    expect(shortDay("2025-03-12T10:00:00Z", now)).toBe("12 Mar 2025");
    expect(stepUpHref("google")).toBe("/api/auth/login?intent=reauth&method=google&return_to=%2F%3Fways%3Dopen");
    expect(stepUpHref(null)).toBe("/api/auth/login?intent=reauth&return_to=%2F%3Fways%3Dopen");
    expect(waysMarker("?ways=open")).toBe("open");
    expect(waysMarker("?ways=confirm")).toBeNull();
    expect(waysMarker("?ways=https://elsewhere")).toBeNull();
  });
});

describe("the account's entry", () => {
  // Catches: the entry hidden where only Google is open (the server's defaults), as it was when
  // it hung on other ways being open or on connecting automatically.
  test("is there with only Google open, opens the sheet, and gives focus back on close", async () => {
    const { baseElement } = render(<Account session={base} onClose={() => {}} />);
    const entry = await screen.findByRole("button", { name: TITLE });
    expect(screen.getByText("The devices you’re signed in on. Sign out on any of them, or everywhere.")).toBeTruthy();
    fireEvent.click(entry);
    const sheet = await screen.findByRole("dialog", { name: TITLE });
    expect(await within(sheet).findByText("iPhone")).toBeTruthy();
    expectNothingOfTheWays();
    expect(await axeAA(baseElement)).toHaveNoViolations();
    fireEvent.click(within(sheet).getByRole("button", { name: "Close" }));
    const back = await screen.findByRole("dialog", { name: "Your account" });
    await waitFor(() => expect(document.activeElement).toBe(within(back).getByRole("button", { name: TITLE })));
  });

  test("is the same for an account whose session still names its ways and the setting", async () => {
    render(<Account session={{ ...withWays, auto_link: { ...asking, ask: false, effective: "on" } }} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: TITLE }));
    await within(await screen.findByRole("dialog", { name: TITLE })).findByText("iPhone");
    expectNothingOfTheWays();
  });

  // Catches: a door to a sheet whose list the server refuses for this account.
  test("is not there where the server lists no sessions (404)", async () => {
    mocks.signedInPlaces.mockRejectedValue(new ApiError("Not Found", 404, "ways_closed"));
    render(<Account session={base} onClose={() => {}} />);
    await screen.findByRole("dialog", { name: "Your account" });
    await settle();
    expect(screen.queryByRole("button", { name: TITLE })).toBeNull();
  });

  test("stays for a passing failure, and the sheet says what went wrong", async () => {
    mocks.signedInPlaces.mockRejectedValue(new TypeError("offline"));
    render(<Account session={base} onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: TITLE }));
    const sheet = await screen.findByRole("dialog", { name: TITLE });
    expect((await within(sheet).findByRole("alert")).textContent)
      .toBe("I couldn’t look up where you’re signed in just now. Try again in a moment.");
    expect(within(sheet).getByRole("button", { name: "Sign out everywhere" })).toBeTruthy();
  });
});

describe("the sheet", () => {
  test("lists each device, marks this one, and offers signing out on the others and everywhere", async () => {
    render(<WhereSignedIn onClose={() => {}} />);
    const sheet = screen.getByRole("dialog", { name: TITLE });
    expect(within(sheet).getByRole("heading", { level: 2 }).textContent).toBe(TITLE);
    await within(sheet).findByText("iPhone");
    expect(within(sheet).getByText("Web")).toBeTruthy();
    expect(within(sheet).getByText("(this one)", { exact: false })).toBeTruthy();
    const out = within(sheet).getAllByRole("button", { name: /^Sign out on/ });
    expect(out.map((button) => button.getAttribute("aria-label")))
      .toEqual([`Sign out on iPhone, last used ${shortDay(places[1].last_seen_at)}`]);
    expect(within(sheet).getByRole("button", { name: "Sign out everywhere" })).toBeTruthy();
    expectNothingOfTheWays();
  });

  test("another device can be signed out; this one is not offered", async () => {
    mocks.endSignedInPlace.mockResolvedValue(undefined);
    render(<WhereSignedIn onClose={() => {}} />);
    const out = await screen.findAllByRole("button", { name: /^Sign out on/ });
    fireEvent.click(out[0]);
    await waitFor(() => expect(screen.queryByText("iPhone")).toBeNull());
    expect(mocks.endSignedInPlace).toHaveBeenCalledWith("b");
    expect(screen.getByText("Web")).toBeTruthy();
  });

  test("signing out everywhere asks once more, then ends every session and goes to the welcome", async () => {
    mocks.signOutEverywhere.mockResolvedValue({ ended: 2 });
    render(<WhereSignedIn onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    expect(screen.getByRole("group", { name: "Sign out on every device, this one too?" })).toBeTruthy();
    expect(mocks.signOutEverywhere).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Go back" }));
    expect(screen.queryByRole("group")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  test("a sign-out that fails says so and keeps the device listed", async () => {
    mocks.endSignedInPlace.mockRejectedValue(new TypeError("offline"));
    render(<WhereSignedIn onClose={() => {}} />);
    fireEvent.click((await screen.findAllByRole("button", { name: /^Sign out on/ }))[0]);
    expect((await screen.findByRole("alert")).textContent)
      .toBe("I couldn’t do that just now. Check your connection and try again.");
    expect(screen.getByText("iPhone")).toBeTruthy();
  });

  test("Escape closes it", async () => {
    const onClose = vi.fn();
    render(<WhereSignedIn onClose={onClose} />);
    await screen.findByText("iPhone");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("on arrival", () => {
  // Catches: the one-time question about connecting new ways automatically, or its notice,
  // shown because an older server's session still says to.
  test("never asks whether to connect new ways automatically, whatever the session says", async () => {
    const { rerender } = render(<WaysOnArrival session={withWays} />);
    await settle();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.queryByText(/Connect new ways to sign in automatically/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Not now" })).toBeNull();
    const told = { ...asking, ask: false, notice: true, effective: "on" };
    rerender(<WaysOnArrival session={{ ...withWays, auto_link: told }} />);
    await settle();
    expect(screen.queryByText(/We now connect a new way to sign in/)).toBeNull();
    expect(screen.queryByRole("region", { name: "About how you sign in" })).toBeNull();
  });

  test("with the server's defaults, nothing is shown or asked, whatever the address says", async () => {
    arriveAt("/?ways=open");
    render(<WaysOnArrival session={base} />);
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("region")).toBeNull();
    expect(mocks.signedInPlaces).not.toHaveBeenCalled();
  });

  test("the marker open opens the sheet, and is read once", async () => {
    arriveAt("/?ways=open");
    render(<WaysOnArrival session={withWays} />);
    const sheet = await screen.findByRole("dialog", { name: TITLE });
    expect(window.location.search).toBe("");
    await within(sheet).findByText("iPhone");
    expectNothingOfTheWays();
  });

  // Catches: an older server's marker after adding a way opening anything, or staying in the
  // address to say it again on a reload.
  test.each(["confirm", "already", "in-use", "reauth", "failed"])("the marker %s opens nothing, and goes", async (marker) => {
    arriveAt(`/?ways=${marker}&keep=1`);
    render(<WaysOnArrival session={withWays} />);
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(window.location.search).toBe("?keep=1");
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

  test("a notice's other button opens the sheet", async () => {
    const notices: IdentityNotice[] = [{
      id: "33333333-3333-4333-8333-333333333333", kind: "signed_out_everywhere", provider: null, client_kind: "web",
      automatic: false, at: "2026-12-03T10:00:00Z",
    }];
    render(<WaysOnArrival session={{ ...withWays, notices }} />);
    fireEvent.click(screen.getByRole("button", { name: TITLE }));
    expect(await screen.findByRole("dialog", { name: TITLE })).toBeTruthy();
  });
});
