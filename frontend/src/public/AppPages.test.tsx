/** The public pages once the apps sell the plan too: what the terms, privacy, refunds and contact
 * pages say about buying from Apple or Google, and the pages as the apps open them (`?app=1`):
 * the same words with no site navigation and nothing that leads to the web's checkout, prices or
 * sign-in. Without the query, the pages keep their header, footer and links. */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { axeAA } from "../test-a11y";
import { PADDLE_LINKS, STORE_LINKS, UPDATED } from "./legal";
import { inApp, PAGE_PATHS, type PublicPageName } from "./pages";
import { PublicPage, TITLES, forgetSite } from "./PublicPage";
import type { Site } from "./site";

const OPERATOR = { legal_name: "Example Reading Ltd", country: "Ireland", contact_email: "hello@reader.example" };
const PAGES = Object.keys(PAGE_PATHS) as PublicPageName[];
const SITE: Site = { operator: OPERATOR, plan: { currency: "USD", monthly: "1299", yearly: "7999" }, writer: "OpenAI" };
/** Links the legal words may carry: the stores', Paddle's, mail, and the pages themselves. */
const LEGAL_OUT = new Set<string>([...Object.values(STORE_LINKS), ...Object.values(PADDLE_LINKS)]);

beforeEach(() => {
  forgetSite();
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, json: async () => SITE })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

async function opened(page: PublicPageName, search = "") {
  history.replaceState(null, "", `${PAGE_PATHS[page]}${search}`);
  const view = render(<PublicPage page={page} />);
  await screen.findByRole("heading", { level: 1, name: TITLES[page] });
  await waitFor(() => expect(screen.queryByText("One moment…")).toBeNull());
  return view;
}
const text = (element: Element) => (element.textContent ?? "").replace(/\s+/g, " ");
const hrefs = (element: Element) => Array.from(element.querySelectorAll("a")).map((link) => link.getAttribute("href") ?? "");

describe("the words about buying in the apps", () => {
  test("the pages are dated today", () => {
    expect(UPDATED).toBe("5 December 2026");
  });

  test("the terms: three places to buy, one plan, renewal, where to cancel, and Apple's licence", async () => {
    const { container } = await opened("terms");
    const said = text(container);
    for (const line of [
      "You can buy the plan on the web, in the Mothli app for iPhone and iPad, or in the Mothli app for Android. It’s one plan: wherever you buy it, it works wherever you sign in to Mothli. Before you pay, you’re shown its price and whether it renews every month or every year.",
      // Paddle's words for the web stay.
      "On the web, Paddle sells the plan to you on our behalf. When you pay, you buy from Paddle, which is the seller. Paddle’s buyer terms apply to your payment, your tax and your receipts.",
      "In the iPhone and iPad app, you buy the plan through the App Store, and Apple bills it to your Apple Account. In the Android app, you buy it through Google Play, and Google Play bills you.",
      "Your plan renews by itself at the end of each month or year until you cancel it.",
      "A plan is changed and cancelled where you bought it.",
      "If you bought it in the iPhone or iPad app, cancel it in your App Store subscriptions.",
      "If you bought it in the Android app, cancel it in your Google Play subscriptions.",
      "The Mothli app for iPhone and iPad is licensed to you under Apple’s standard End User License Agreement",
      "If you bought the plan from Apple or Google, deleting your account doesn’t cancel it",
    ]) expect(said).toContain(line);
    expect(screen.getByRole("link", { name: "Apple’s standard End User License Agreement" }).getAttribute("href"))
      .toBe("https://www.apple.com/legal/internet-services/itunes/dev/stdeula/");
    expect(screen.getByRole("link", { name: "App Store subscriptions" }).getAttribute("href"))
      .toBe("https://apps.apple.com/account/subscriptions");
    expect(screen.getByRole("link", { name: "Google Play subscriptions" }).getAttribute("href"))
      .toBe("https://play.google.com/store/account/subscriptions");
  });

  test("privacy: the stores take the payment; Mothli gets the purchase's status, never the card", async () => {
    const said = text((await opened("privacy")).container);
    for (const line of [
      "If you buy the plan in the Mothli app, your purchase and your plan’s status as Apple or Google reports them: the ids of the purchase and of the plan bought, its dates, and whether it will renew. We keep the store’s reference for your purchase to confirm your plan and its renewals.",
      "Apple or Google, when you buy the plan in the Mothli app.",
      "With each purchase, the app gives Apple or Google a random code that ties it to your Mothli account; it isn’t your account’s id, your name or your email address.",
      "we never see your card",
      "A plan bought in the Mothli app is the exception: deleting your account doesn’t stop it from renewing",
      // Paddle's words stay.
      "keeps its own records of your purchases and payments, even after we erase your account. We don’t ask Paddle to delete them.",
    ]) expect(said).toContain(line);
  });

  test("refunds: Paddle on the web, Apple and Google in the apps, and what a refund does", async () => {
    const said = text((await opened("refunds")).container);
    for (const line of [
      "For a plan bought on the web, refunds are decided by Paddle",
      "For a plan bought in the iPhone or iPad app, refunds are decided by Apple. To ask for one, go to reportaproblem.apple.com.",
      "For a plan bought in the Android app, refunds are decided by Google. To ask for one, use Google Play’s refund request.",
      "When a payment for your plan is refunded in full, the plan it paid for ends",
    ]) expect(said).toContain(line);
    expect(screen.getByRole("link", { name: "reportaproblem.apple.com" }).getAttribute("href")).toBe("https://reportaproblem.apple.com");
    expect(screen.getByRole("link", { name: "Google Play’s refund request" }).getAttribute("href"))
      .toBe("https://support.google.com/googleplay/answer/2479637");
    expect(screen.getByRole("link", { name: "Paddle’s refund policy" }).getAttribute("href")).toBe(PADDLE_LINKS.refundPolicy);
    expect(said).not.toMatch(/\bwe (will|’ll|'ll) refund|refund (it|you) in full|no questions asked/i);
  });

  test("contact: a receipt from the app comes from Apple or Google", async () => {
    expect(text((await opened("contact")).container)).toContain(
      "If you bought the plan in the Mothli app, your receipt comes from Apple or Google, and they help with its payments and refunds");
  });
});

describe("as the apps open them (?app=1)", () => {
  test("the query is read exactly", () => {
    expect(inApp("?app=1")).toBe(true);
    expect(inApp("?x=2&app=1")).toBe(true);
    for (const other of ["", "?app=0", "?app=true", "?apps=1"]) expect(inApp(other)).toBe(false);
  });

  // Catches: anything in an app's web view that leads to the web's checkout, prices or sign-in
  // (the front page, the header's home link, "Back to Mothli", the footer, the guides).
  test.each(PAGES)("%s: the same words, no navigation, and only the legal text's own links", async (page) => {
    const web = text((await opened(page)).container);
    cleanup();
    forgetSite();
    const { container } = await opened(page, "?app=1");
    const app = text(container);
    expect(container.querySelector("footer, nav")).toBeNull();
    expect(screen.queryByRole("link", { name: "Mothli home" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Back to Mothli" })).toBeNull();
    expect(screen.getByText("Mothli", { selector: ".ml-brand span" })).toBeTruthy();
    expect(app).not.toMatch(/Sign in|Choose (monthly|yearly)|\$\d|a month|a year,/);
    for (const href of hrefs(container)) {
      const ok = href === "#page-main" || href.startsWith("mailto:") || LEGAL_OUT.has(href as never)
        || Object.values(PAGE_PATHS).some((path) => href === `${path}?app=1`);
      expect(ok, `link to ${href}`).toBe(true);
    }
    // The words are the web page's words, without its navigation, and with no pointer to the
    // web's prices or checkout.
    const navigation = ["Back to Mothli", "TermsPrivacyRefundsContactGuidesCompare", "Mothli is run by Example Reading Ltd."];
    let expected = web.replace("The prices are on our front page and in the checkout.", "The price is shown before you pay.");
    for (const part of navigation) expected = expected.replace(part, "");
    expect(app).toBe(expected);
    expect(await axeAA(container)).toHaveNoViolations();
  });

  test("the terms point to no web prices or checkout, and the refunds link keeps the query", async () => {
    const { container } = await opened("terms", "?app=1");
    const said = text(container);
    expect(said).toContain("The plan is paid every month or every year. The price is shown before you pay.");
    expect(said).not.toMatch(/front page|in the checkout|prices are on/);
    expect(screen.queryByRole("link", { name: "front page" })).toBeNull();
    expect(screen.getByRole("link", { name: "refunds page" }).getAttribute("href")).toBe("/refunds?app=1");
    expect(screen.getByRole("link", { name: "privacy page" }).getAttribute("href")).toBe("/privacy?app=1");
  });

  test("without the query, the pages are as before: header, footer, front page and back link", async () => {
    const { container } = await opened("terms");
    expect(container.querySelector("footer")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Mothli home" }).getAttribute("href")).toBe("/");
    expect(screen.getByRole("link", { name: "front page" }).getAttribute("href")).toBe("/");
    expect(text(container)).toContain("The prices are on our front page and in the checkout.");
    expect(text(container)).not.toContain("The price is shown before you pay.");
    expect(screen.getByRole("link", { name: "Back to Mothli" }).getAttribute("href")).toBe("/");
    expect(screen.getByRole("link", { name: "refunds page" }).getAttribute("href")).toBe("/refunds");
  });
});
