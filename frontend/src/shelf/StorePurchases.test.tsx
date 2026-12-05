/** A plan bought in the Mothli app, from Apple or Google Play, as the web shows it: where the
 * reader stands and where to manage it, never a Paddle button, never the plan sheet's prices or a
 * second plan, and, when they delete their account, that the store's plan keeps renewing until
 * they cancel it there. A server that says nothing of stores (no `paid_by`, no `sources`) gets
 * exactly what it got before. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";

const mocks = vi.hoisted(() => ({
  recollections: vi.fn(), logout: vi.fn(), deleteAccount: vi.fn(), exportAccount: vi.fn(),
  plan: vi.fn(), cancelPlan: vi.fn(), keepPlan: vi.fn(), planPortal: vi.fn(), startCheckout: vi.fn(),
  signedInPlaces: vi.fn(), planEnding: vi.fn(), keepAccount: vi.fn(),
}));
vi.mock("../api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api")>()),
  api: mocks,
}));
import type { Plan, PlanSource } from "../api";
import { MothliInvitation } from "../ui/MothliPlan";
import { Account } from "./Account";
import { forgetPaddle } from "./paddle";
import { PLAN_LINES, PlanSheet } from "./PlanSheet";
import { noCounter, paddleScripts, planOf } from "./plan-fakes";
import { PendingDeletion } from "./SignIn";
import { ACCOUNT_PLAN_LINES, heldLines, planDay, storeHolds, storeLines, storePlan, STORE_LINES } from "./YourPlan";

const session = {
  user: { id: "05dbebd1-e9e8-4be8-8172-eb65ca8d2a67", display_name: "Wren Example" },
  expires_at: "2099-01-01T00:00:00+00:00",
};
const DATE = "2099-12-03T10:00:00+00:00";
const day = planDay(DATE);
const APPLE_MANAGE =
  "You subscribed in the Mothli app on your iPhone or iPad. To change or cancel your plan, open your App Store subscriptions.";
const GOOGLE_MANAGE =
  "You subscribed in the Mothli app on your Android device. To change or cancel, open Google Play subscriptions.";

const source = (values: Partial<PlanSource> = {}): PlanSource => ({
  provider: "apple", plan: "monthly", renews: true, next_date: DATE, retrying: false, manage_at: "app_store", ...values,
});
/** A reader paying through a store, as a web session is answered: Paddle's fields empty, no
 * checkout, the store's plan in `sources`. */
const storePayer = (values: Partial<PlanSource> = {}, plan: Partial<Plan> = {}) => {
  const one = source(values);
  return planOf({
    state: "paying", why: null, plan: null, next_date: null, subscribed: false, checkout: null,
    paid_by: one.provider === "gift" ? "gift" : one.provider, sources: [one], ...plan,
  });
};

const assign = vi.fn();
const realLocation = window.location;
beforeEach(() => {
  forgetPaddle();
  mocks.recollections.mockReset().mockResolvedValue({ recollections: [], hidden: 0 });
  mocks.signedInPlaces.mockReset().mockResolvedValue([]);
  mocks.plan.mockReset();
  mocks.planEnding.mockReset().mockResolvedValue({ wont_renew: false, ends: null });
  for (const call of [mocks.cancelPlan, mocks.keepPlan, mocks.planPortal, mocks.startCheckout]) call.mockReset();
  assign.mockReset();
  Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
});
afterEach(() => {
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
  forgetPaddle();
});

async function accountFor(plan: Plan) {
  mocks.plan.mockResolvedValue(plan);
  const view = render(<Account session={session} onClose={() => {}} />);
  const sheet = screen.getByRole("dialog", { name: "Your account" });
  await waitFor(() => expect(within(sheet).queryByText("Looking up your plan…")).toBeNull());
  return { ...view, sheet, part: sheet.querySelector(".ml-account-plan") as HTMLElement };
}
const lines = (part: HTMLElement) => Array.from(part.querySelectorAll("p")).map((line) => line.textContent);
const buttons = (part: HTMLElement) => within(part).queryAllByRole("button").map((button) => button.textContent);

describe("Your plan, bought from a store", () => {
  // Catches: a store payer told nothing true about their plan, offered Paddle's buttons (which
  // can do nothing to a store's plan), or offered the plan sheet (a second plan).
  test.each<[string, Partial<PlanSource>, string[]]>([
    ["Apple, monthly, renewing", {}, [`You’re on the monthly plan. It renews on ${day}.`, APPLE_MANAGE]],
    ["Apple, yearly, renewing", { plan: "yearly" }, [`You’re on the yearly plan. It renews on ${day}.`, APPLE_MANAGE]],
    ["Apple, not renewing", { renews: false }, [`Your plan ends on ${day}.`, APPLE_MANAGE]],
    ["Apple, not renewing, no day", { renews: false, next_date: null }, ["Your plan won’t renew.", APPLE_MANAGE]],
    ["Apple, retrying", { retrying: true },
      ["Your last payment didn’t go through. Apple will try again.", APPLE_MANAGE]],
    ["Google, monthly, renewing", { provider: "google", manage_at: "google_play" },
      [`You’re on the monthly plan. It renews on ${day}.`, GOOGLE_MANAGE]],
    ["Google, yearly, not renewing", { provider: "google", plan: "yearly", renews: false, manage_at: "google_play" },
      [`Your plan ends on ${day}.`, GOOGLE_MANAGE]],
    ["Google, retrying", { provider: "google", retrying: true, manage_at: "google_play" },
      ["Your last payment didn’t go through. Google Play will try again.", GOOGLE_MANAGE]],
  ])("%s", async (_name, values, expected) => {
    const { part } = await accountFor(storePayer(values));
    expect(lines(part)).toEqual(expected);
    expect(buttons(part)).toEqual([]);
    expect(part.textContent).not.toMatch(/Paddle|update your card/i);
    noCounter(part);
  });

  // Catches: an older server's answer (or a check of `checkout` alone) letting a store payer
  // see "See the plan" because the server still gave a checkout.
  test("never offers the plan sheet, even if the server still gives a checkout", async () => {
    const { part } = await accountFor(storePayer({}, { checkout: planOf().checkout, state: "ended", why: "plan" }));
    expect(buttons(part)).toEqual([]);
    expect(lines(part)).toEqual([`You’re on the monthly plan. It renews on ${day}.`, APPLE_MANAGE]);
  });

  test("with only paid_by (no sources), says the plan and where to manage it", async () => {
    const { part } = await accountFor(storePayer({}, { sources: undefined, paid_by: "google" }));
    expect(lines(part)).toEqual([ACCOUNT_PLAN_LINES.onPlan, GOOGLE_MANAGE]);
    expect(buttons(part)).toEqual([]);
  });

  test("under a gift, the gift first, then the store's plan and where to manage it", async () => {
    const { part } = await accountFor(storePayer({}, { plan: "gift", paid_by: "gift" }));
    expect(lines(part)).toEqual(["Mothli is on the house for you. Enjoy!", `You’re on the monthly plan. It renews on ${day}.`, APPLE_MANAGE]);
    expect(buttons(part)).toEqual([]);
  });

  test("beside a Paddle plan, Paddle's lines and buttons stay, and the store's plan is said too", async () => {
    const { part } = await accountFor(storePayer({ plan: "yearly" }, {
      subscribed: true, plan: "monthly", next_date: DATE, paid_by: "paddle",
      sources: [source({ provider: "paddle", manage_at: "web" }), source({ plan: "yearly" })],
    }));
    expect(lines(part)).toEqual([
      `You’re on the monthly plan. It renews on ${day}.`, `You’re on the yearly plan. It renews on ${day}.`, APPLE_MANAGE]);
    expect(buttons(part)).toEqual(["Update payment details", "Cancel my plan"]);
  });

  // Catches: a Paddle payer told they subscribed in an app, and where to cancel there, because
  // the server still lists a store's plan that has ended.
  test("paddle plus a lapsed apple source shows only the Paddle lines", async () => {
    const lapsed = source({ plan: "yearly", renews: false, next_date: "2020-01-03T10:00:00+00:00" });
    const { part } = await accountFor(storePayer({}, {
      subscribed: true, plan: "monthly", next_date: DATE, paid_by: "paddle",
      sources: [source({ provider: "paddle", manage_at: "web" }), lapsed],
    }));
    expect(lines(part)).toEqual([`You’re on the monthly plan. It renews on ${day}.`]);
    expect(buttons(part)).toEqual(["Update payment details", "Cancel my plan"]);
    expect(part.textContent).not.toMatch(/Apple|App Store|Google/);
    // The same by the fields alone: lapsed is never the plan unless that store is the one paying.
    expect(storePlan({ paid_by: "paddle", sources: [lapsed] })).toBeNull();
    expect(storePlan({ paid_by: "paddle", sources: [source({ renews: false, next_date: null })] })).toBeNull();
    expect(storePlan({ paid_by: "gift", sources: [lapsed] })).toBeNull();
    expect(storePlan({ sources: [lapsed] })).toBeNull();
    expect(storePlan({ paid_by: "paddle", sources: [lapsed, source({ provider: "google", plan: "yearly" })] })?.store).toBe("google");
    expect(storePlan({ paid_by: "paddle", sources: [source({ retrying: true, next_date: "2020-01-03T10:00:00+00:00" })] })?.retrying).toBe(true);
    // The store that pays is the plan whatever its fields say.
    expect(storePlan({ paid_by: "apple", sources: [lapsed] })).toEqual(
      { store: "apple", plan: "yearly", renews: false, next_date: "2020-01-03T10:00:00+00:00", retrying: false, pays: true });
    // A store named as paying, with only another store's plan listed: the one that pays.
    expect(storePlan({ paid_by: "apple", sources: [source({ provider: "google" })] }))
      .toEqual({ store: "apple", plan: null, renews: true, next_date: null, retrying: false, pays: true });
  });

  test("passes the accessibility checks", async () => {
    const { baseElement } = await accountFor(storePayer());
    expect(await axeAA(baseElement)).toHaveNoViolations();
  });
});

describe("fields absent: as before", () => {
  // Catches: the new fields changing anything for a server that does not send them.
  test.each<[string, Partial<Plan>, string[], string[]]>([
    ["new", { state: "new" }, [ACCOUNT_PLAN_LINES.new], ["See the plan"]],
    ["paying with Paddle", { state: "paying", subscribed: true, plan: "monthly", next_date: DATE },
      [`You’re on the monthly plan. It renews on ${day}.`], ["Update payment details", "Cancel my plan"]],
    ["paying, nothing more said", { state: "paying", why: null }, [ACCOUNT_PLAN_LINES.onPlan], []],
    ["ended", { state: "ended", why: "plan" }, [ACCOUNT_PLAN_LINES.endedPlan], ["See the plan"]],
  ])("%s", async (_name, values, expected, offered) => {
    const plan = planOf(values);
    expect("sources" in plan || "paid_by" in plan).toBe(false);
    const { part } = await accountFor(plan);
    expect(lines(part)).toEqual(expected);
    expect(buttons(part)).toEqual(offered);
  });

  test("storePlan reads nothing from an answer without stores", () => {
    expect(storePlan(planOf())).toBeNull();
    expect(storePlan(planOf({ paid_by: "paddle", sources: [source({ provider: "paddle", manage_at: "web" })] }))).toBeNull();
    expect(storePlan(planOf({ paid_by: "gift", sources: [source({ provider: "gift", plan: "gift", manage_at: null })] }))).toBeNull();
    expect(storePlan(planOf({ paid_by: null, sources: [] }))).toBeNull();
    // Malformed entries are skipped, not trusted.
    expect(storePlan({ sources: [null, "apple", { provider: "elsewhere" }] as unknown as PlanSource[] })).toBeNull();
    expect(storePlan(null)).toBeNull();
  });

  test("storePlan prefers the store that pays, and storeLines says it", () => {
    const found = storePlan({ paid_by: "google", sources: [source(), source({ provider: "google", plan: "yearly" })] });
    expect(found).toEqual({ store: "google", plan: "yearly", renews: true, next_date: DATE, retrying: false, pays: true });
    expect(storeLines(found!)).toEqual([`You’re on the yearly plan. It renews on ${day}.`, GOOGLE_MANAGE]);
  });
});

/** As the server answers a reader whose store plan's paid time and grace are over while the store
 * still retries the payment: not paying, nobody pays, and the store's plan listed with `retrying`
 * and no day. While that plan is set to renew the server gives no checkout; `checkout` is left as
 * the fake gives it where a test shows the web does not lean on that alone. */
const retriedOnly = (values: Partial<PlanSource> = {}, plan: Partial<Plan> = {}) => planOf({
  state: "ended", why: "plan", plan: null, next_date: null, subscribed: false, paid_by: null, store: null,
  sources: [source({ retrying: true, next_date: null, ...values })], ...plan,
});
const APPLE_FIX =
  "You subscribed in the Mothli app on your iPhone or iPad. To fix the payment, open your App Store subscriptions.";
const GOOGLE_FIX =
  "You subscribed in the Mothli app on your Android device. To fix the payment, open Google Play subscriptions.";
const APPLE_RETRYING = "Your last payment didn’t go through. Apple will try again.";
const GOOGLE_RETRYING = "Your last payment didn’t go through. Google Play will try again.";

describe("a store's plan whose payment is only being retried, still set to renew", () => {
  // Catches: a second plan sold on the web to a reader the store may yet charge (both then
  // charge them); or that reader told "You're on the plan", or nothing of where to fix it.
  test.each([
    ["apple", {}, APPLE_RETRYING, APPLE_FIX],
    ["google", { provider: "google", manage_at: "google_play" } as Partial<PlanSource>, GOOGLE_RETRYING, GOOGLE_FIX],
  ] as const)("%s: the plan has ended, the payment is said with where to fix it, and nothing is sold", async (_store, values, retrying, fix) => {
    expect(STORE_LINES[_store].fix).toBe(fix);
    // With the server's null checkout, and even if a server still gave one.
    for (const checkout of [null, planOf().checkout]) {
      const { part, unmount } = await accountFor(retriedOnly(values, { checkout }));
      expect(lines(part)).toEqual([ACCOUNT_PLAN_LINES.endedPlan, retrying, fix]);
      expect(buttons(part)).toEqual([]);
      expect(part.textContent).not.toMatch(/You’re on the|renews on|Paddle|See the plan/);
      noCounter(part);
      unmount();
    }
  });

  test.each([
    ["apple", {}, APPLE_RETRYING, APPLE_FIX],
    ["google", { provider: "google", manage_at: "google_play" } as Partial<PlanSource>, GOOGLE_RETRYING, GOOGLE_FIX],
  ] as const)("%s: the plan sheet says the same and sells nothing", async (_store, values, retrying, fix) => {
    for (const checkout of [null, planOf().checkout]) {
      const { unmount } = render(<PlanSheet plan={retriedOnly(values, { checkout })} transaction="txn_standin" onClose={() => {}} />);
      const sheet = screen.getByRole("dialog");
      expect(await within(sheet).findByText(ACCOUNT_PLAN_LINES.endedPlan)).toBeTruthy();
      expect(lines(sheet)).toEqual([ACCOUNT_PLAN_LINES.endedPlan, retrying, fix]);
      expect(within(sheet).getByRole("status").textContent).toBe(ACCOUNT_PLAN_LINES.endedPlan);
      expect(within(sheet).queryAllByRole("button").map((button) => button.getAttribute("aria-label") ?? button.textContent))
        .toEqual(["Close"]);
      expect(sheet.textContent).not.toMatch(/already on the plan|isn’t on offer|Choose/);
      expect(paddleScripts()).toHaveLength(0);
      expect(mocks.startCheckout).not.toHaveBeenCalled();
      noCounter(sheet);
      unmount();
    }
  });

  test("the plan sheet passes the accessibility checks", async () => {
    const { baseElement } = render(<PlanSheet plan={retriedOnly({}, { checkout: null })} onClose={() => {}} />);
    await screen.findByText(APPLE_FIX);
    expect(await axeAA(baseElement)).toHaveNoViolations();
  });

  test("under a gift, the gift's lines, then the payment and where to fix it", async () => {
    const { part } = await accountFor(retriedOnly({}, { state: "paying", why: null, plan: "gift", paid_by: "gift", checkout: null }));
    expect(lines(part)).toEqual(["Mothli is on the house for you. Enjoy!", APPLE_RETRYING, APPLE_FIX]);
    expect(buttons(part)).toEqual([]);
  });

  // The store goes on trying to charge them: deleting the account does not stop that.
  test("when deleting, the reader is still told the store's plan is not cancelled, and where", async () => {
    await accountFor(retriedOnly({}, { checkout: null }));
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    const sheet = screen.getByRole("dialog", { name: "Delete your account?" });
    expect(sheet.textContent).toContain("Your plan is with Apple, so deleting your account doesn’t cancel it.");
    expect(within(sheet).getByRole("link", { name: "https://apps.apple.com/account/subscriptions" })).toBeTruthy();
  });
});

describe("a store's plan whose payment is only being retried, no longer set to renew", () => {
  // Catches: a reader who cancelled in the store kept from the plan for as long as the store
  // lists the old one, or told they are on the plan.
  test.each([
    ["apple", { renews: false } as Partial<PlanSource>, APPLE_RETRYING, APPLE_MANAGE],
    ["google", { provider: "google", manage_at: "google_play", renews: false } as Partial<PlanSource>,
      GOOGLE_RETRYING, GOOGLE_MANAGE],
  ] as const)("%s: the plan has ended, the payment is said, and the plan can be seen", async (_store, values, retrying, manage) => {
    const { part } = await accountFor(retriedOnly(values));
    expect(lines(part)).toEqual([ACCOUNT_PLAN_LINES.endedPlan, retrying, manage]);
    expect(buttons(part)).toEqual([ACCOUNT_PLAN_LINES.seePlan]);
    expect(part.textContent).not.toMatch(/You’re on the|renews on|Paddle/);
    noCounter(part);
  });

  test("with no checkout on offer here, the same lines and no button", async () => {
    const { part } = await accountFor(retriedOnly({ renews: false }, { checkout: null }));
    expect(lines(part)).toEqual([ACCOUNT_PLAN_LINES.endedPlan, APPLE_RETRYING, APPLE_MANAGE]);
    expect(buttons(part)).toEqual([]);
  });

  test("the plan sheet asks Paddle for the prices, as after any ended plan", async () => {
    render(<PlanSheet plan={retriedOnly({ renews: false })} onClose={() => {}} />);
    await waitFor(() => expect(paddleScripts()).toHaveLength(1));
    expect(screen.queryByText(STORE_LINES.apple.already)).toBeNull();
    expect(screen.queryByText(PLAN_LINES.already)).toBeNull();
    expect(screen.queryByText(APPLE_FIX)).toBeNull();
  });

  test("the plan sheet never says they are already on the plan", async () => {
    render(<PlanSheet plan={retriedOnly({ renews: false }, { checkout: null })} onClose={() => {}} />);
    expect(await screen.findByText(PLAN_LINES.notOffered)).toBeTruthy();
    expect(screen.queryByText(STORE_LINES.apple.already)).toBeNull();
    expect(screen.queryByText(PLAN_LINES.already)).toBeNull();
  });
});

describe("a store's plan whose payment is only being retried, by the fields", () => {
  test("what holds the web back: a plan that pays, and one retried while it still renews", () => {
    const listed = source({ retrying: true, next_date: null });
    expect(storeHolds(storePlan({ paid_by: null, sources: [listed] }))).toBe(true);
    expect(storeHolds(storePlan({ paid_by: null, sources: [{ ...listed, renews: false }] }))).toBe(false);
    expect(storeHolds(storePlan({ paid_by: "paddle", sources: [listed] }))).toBe(true);
    expect(storeHolds(storePlan({ paid_by: "apple", sources: [source()] }))).toBe(true);
    expect(storeHolds(storePlan({ paid_by: "apple", sources: [source({ renews: false })] }))).toBe(true);
    expect(storeHolds(storePlan({ paid_by: "google" }))).toBe(true);
    expect(storeHolds(storePlan({ paid_by: null, sources: [] }))).toBe(false);
    expect(storeHolds(null)).toBe(false);
    const held = storePlan({ paid_by: null, sources: [listed] })!;
    expect(storeLines(held)).toEqual([APPLE_RETRYING, APPLE_FIX]);
    expect(heldLines({ state: "ended" }, held)).toEqual([ACCOUNT_PLAN_LINES.endedPlan, APPLE_RETRYING, APPLE_FIX]);
    expect(heldLines({ state: "paying" }, held)).toEqual([APPLE_RETRYING, APPLE_FIX]);
    // In the store's grace the plan pays: it is managed there, in the words of any store plan.
    expect(storeLines(storePlan({ paid_by: "apple", sources: [source({ retrying: true })] })!))
      .toEqual([APPLE_RETRYING, APPLE_MANAGE]);
  });

  test("by the fields: it pays for nothing unless the server names that store as paying", () => {
    const listed = source({ retrying: true, next_date: null });
    expect(storePlan({ paid_by: null, sources: [listed] })).toEqual(
      { store: "apple", plan: "monthly", renews: true, next_date: null, retrying: true, pays: false });
    expect(storePlan({ sources: [listed] })?.pays).toBe(false);
    expect(storePlan({ paid_by: "paddle", sources: [listed] })?.pays).toBe(false);
    // In the store's grace the plan is paid until a day, and the store is who pays.
    expect(storePlan({ paid_by: "apple", sources: [source({ retrying: true })] })?.pays).toBe(true);
    expect(storePlan({ paid_by: "apple", sources: [listed] })?.pays).toBe(true);
    expect(storePlan({ sources: [source({ retrying: true })] })?.pays).toBe(true);
    // A source with no plan named (the server may say null) is still read.
    expect(storePlan({ paid_by: "google", sources: [source({ provider: "google", plan: null })] })?.plan).toBeNull();
  });
});

describe("the plan sheet", () => {
  // Catches: a store payer shown prices (or "the plan isn't on offer") and Paddle fetched.
  test.each([["apple", STORE_LINES.apple.already], ["google", STORE_LINES.google.already]] as const)(
    "a %s payer is told they are already on the plan, and nothing is sold", async (provider, said) => {
      expect(said).toBe(provider === "apple"
        ? "Good news: you’re already on the plan through the App Store! There’s nothing more to do."
        : "Good news: you’re already on the plan through Google Play! There’s nothing more to do.");
      render(<PlanSheet plan={storePayer({ provider })} onClose={() => {}} />);
      expect(await screen.findByText(said)).toBeTruthy();
      expect(screen.queryByText(PLAN_LINES.notOffered)).toBeNull();
      expect(screen.queryByRole("button", { name: /Choose/ })).toBeNull();
      expect(paddleScripts()).toHaveLength(0);
      expect(mocks.startCheckout).not.toHaveBeenCalled();
    });

  test("even a payment link's checkout is not opened for a store payer", async () => {
    render(<PlanSheet plan={storePayer({}, { checkout: planOf().checkout })} transaction="txn_standin" onClose={() => {}} />);
    expect(await screen.findByText(STORE_LINES.apple.already)).toBeTruthy();
    expect(paddleScripts()).toHaveLength(0);
  });

  test("opened from an invitation on a stale page, it says so instead of selling", async () => {
    mocks.plan.mockResolvedValue(storePayer({ provider: "google" }));
    render(<MothliInvitation why="plan" />);
    fireEvent.click(screen.getByRole("button", { name: "Keep talking with Mothli" }));
    expect(await screen.findByText(STORE_LINES.google.already)).toBeTruthy();
    expect(paddleScripts()).toHaveLength(0);
  });

  test("without the new fields and without a checkout, it says what it said before", async () => {
    render(<PlanSheet plan={planOf({ checkout: null })} onClose={() => {}} />);
    expect(await screen.findByText(PLAN_LINES.notOffered)).toBeTruthy();
  });
});

describe("deleting the account with a store's plan", () => {
  const steps = () => within(screen.getByRole("dialog", { name: "Delete your account?" }))
    .getAllByRole("listitem").map((item) => item.textContent?.replace(/\s+/g, " "));
  async function confirmFor(plan: Plan) {
    await accountFor(plan);
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    return screen.getByRole("dialog", { name: "Delete your account?" });
  }

  // Catches: a store payer told (as a Paddle payer is) that deleting stops the plan renewing.
  test.each([
    ["apple", "Your plan is with Apple, so deleting your account doesn’t cancel it. It keeps renewing until you cancel it in your App Store subscriptions: https://apps.apple.com/account/subscriptions",
      "https://apps.apple.com/account/subscriptions"],
    ["google", "Your plan is with Google Play, so deleting your account doesn’t cancel it. It keeps renewing until you cancel it in your Google Play subscriptions: https://play.google.com/store/account/subscriptions",
      "https://play.google.com/store/account/subscriptions"],
  ] as const)("%s: it keeps renewing until cancelled in the store, with the store's address", async (provider, said, address) => {
    const sheet = await confirmFor(storePayer({ provider }));
    expect(steps()).toHaveLength(4);
    expect(steps()[1]).toBe(said);
    expect(steps().join(" ")).not.toContain("Your plan won’t renew, so you won’t be charged again.");
    const link = within(sheet).getByRole("link", { name: address });
    expect(link.getAttribute("href")).toBe(address);
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(await axeAA(sheet)).toHaveNoViolations();
  });

  test("a store's plan that already won't renew is said plainly, with no link", async () => {
    const sheet = await confirmFor(storePayer({ renews: false }));
    expect(steps()[1]).toBe("Your plan is with Apple and won’t renew, so you won’t be charged again.");
    expect(within(sheet).queryByRole("link", { name: /apple\.com/ })).toBeNull();
  });

  test("a Paddle payer keeps today's words, and no store is mentioned", async () => {
    await confirmFor(planOf({ state: "paying", plan: "yearly", subscribed: true, next_date: DATE }));
    expect(steps()[1]).toMatch(/^Your plan won’t renew, so you won’t be charged again\./);
    expect(steps().join(" ")).not.toMatch(/Apple|Google/);
  });
});

describe("the waiting screen", () => {
  test("with a store's plan named by the server, it says the plan keeps renewing and where to cancel", async () => {
    mocks.planEnding.mockResolvedValue({ wont_renew: false, ends: null, sources: [source()] });
    render(<PendingDeletion eraseAfter="2099-12-18T00:00:00+00:00" />);
    expect(await screen.findByRole("link", { name: "https://apps.apple.com/account/subscriptions" })).toBeTruthy();
    expect(document.body.textContent).toContain("Your plan is with Apple, so deleting your account doesn’t cancel it.");
    expect(screen.queryByRole("button", { name: "Keep my plan" })).toBeNull();
    cleanup();
  });

  test("without it, nothing about a store is said, as before", async () => {
    mocks.planEnding.mockResolvedValue({ wont_renew: false, ends: null });
    render(<PendingDeletion eraseAfter="2099-12-18T00:00:00+00:00" />);
    await waitFor(() => expect(mocks.planEnding).toHaveBeenCalled());
    await new Promise((settled) => setTimeout(settled, 0));
    expect(document.body.textContent).not.toMatch(/Apple|Google/);
  });
});
