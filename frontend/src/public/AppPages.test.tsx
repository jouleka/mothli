/** The public pages once the apps sell the plan too: what the terms, privacy, refunds and contact
 * pages say about buying from Apple or Google, and the pages as the apps open them (`?app=1`):
 * no site navigation, no word of buying on the web or of Paddle, and nothing that leads to the
 * web's checkout, prices or sign-in; what is left is whole for someone who bought in a store.
 * Without the query, the pages keep their header, footer, links and Paddle's words. */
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
/** Links the words may carry in the apps: the stores', mail, and the pages themselves. */
const APP_OUT = new Set<string>(Object.values(STORE_LINKS));
/** What an app's page may never say: a price, the web's checkout or front page, Paddle, or
 * buying anywhere but the store. */
const NEVER_IN_APP = /paddle|checkout|front page|\b(buy|bought|buying|sells?|sold|pay|paid)\b[^.]*\bon the web\b|[$€£]\s?\d|\d\s?(USD|EUR|GBP)\b|\ba month,|\ba year,/i;
const NEVER_IN_APP_AS_WRITTEN = /Sign in|Choose (monthly|yearly)|Keep my plan|Your account if/;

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
  test.each(["", "?app=1"])("the minimum age is 18 on both policy pages (%s)", async (query) => {
    expect(text((await opened("terms", query)).container)).toContain("at least 18 years old");
    cleanup();
    expect(text((await opened("privacy", query)).container)).toContain("adults aged 18 and over");
  });

  test("the pages are dated today", () => {
    expect(UPDATED).toBe("14 December 2026");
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
      // Deleting the account stops a plan renewing only where it was bought on the web.
      "If you bought the plan on the web, deleting your account stops it from renewing. After the 30 days we erase your plan’s details with everything else.",
      "If you bought the plan in the Mothli app, deleting your account doesn’t stop it from renewing. A plan from Apple or Google keeps renewing until you cancel it in your App Store or Google Play subscriptions.",
      // Paddle's words stay.
      "keeps its own records of your purchases and payments, even after we erase your account. We don’t ask Paddle to delete them.",
    ]) expect(said).toContain(line);
    // Catches: "deleting your account stops it from renewing" said of every plan.
    expect(said).not.toContain("If you’re on the plan, deleting your account stops it from renewing");
    expect(said.match(/deleting your account stops it from renewing/g)).toHaveLength(1);
  });

  // Catches: Google said to decide every refund (it does only in the first 48 hours; after that
  // the developer does), or the Paddle words lost from the web's page.
  test("refunds: Paddle on the web, Apple, Google Play for 48 hours and then us, and what a refund does", async () => {
    const said = text((await opened("refunds")).container);
    for (const line of [
      "On the web, Paddle handles payments for Mothli and sells the plan on our behalf. So refunds are handled by Paddle, under Paddle’s own terms. For a plan bought in the Mothli app, refunds go through Apple or Google Play. Here’s how it works.",
      "For a plan bought on the web, refunds are decided by Paddle",
      "For a plan bought in the iPhone or iPad app, refunds are decided by Apple. To ask for one, go to reportaproblem.apple.com.",
      "For a plan bought in the Android app, Google Play decides refunds in the first 48 hours after a payment. To ask for one, use Google Play’s refund request. After 48 hours, write to us at hello@reader.example and we decide.",
      "When a payment for your plan is refunded in full, the plan it paid for ends",
    ]) expect(said).toContain(line);
    expect(said).not.toMatch(/decided by Google|refunded by Apple or Google/);
    expect(screen.getByRole("link", { name: "reportaproblem.apple.com" }).getAttribute("href")).toBe("https://reportaproblem.apple.com");
    expect(screen.getByRole("link", { name: "Google Play’s refund request" }).getAttribute("href"))
      .toBe("https://support.google.com/googleplay/answer/15574897");
    expect(screen.getByRole("link", { name: "Paddle’s refund policy" }).getAttribute("href")).toBe(PADDLE_LINKS.refundPolicy);
    expect(said).not.toMatch(/\bwe (will|’ll|'ll) refund|refund (it|you) in full|no questions asked/i);
  });

  test("contact: a receipt from the app comes from Apple or Google, and the refunds page says who decides", async () => {
    const said = text((await opened("contact")).container);
    expect(said).toContain(
      "If you bought the plan in the Mothli app, your receipt comes from Apple or Google, and they help with its payments. Our refunds page explains who decides a refund and how to ask for one.");
    expect(said).toContain("Paddle sells the plan on our behalf. For a receipt, a payment or a refund, Paddle can also help you directly at paddle.net.");
    expect(said).not.toContain("payments and refunds");
  });
});

describe("as the apps open them (?app=1)", () => {
  test("the query is read exactly", () => {
    expect(inApp("?app=1")).toBe(true);
    expect(inApp("?x=2&app=1")).toBe(true);
    for (const other of ["", "?app=0", "?app=true", "?apps=1"]) expect(inApp(other)).toBe(false);
  });

  // Catches: anything in an app's web view that leads to the web's checkout, prices or sign-in
  // (the front page, the header's home link, "Back to Mothli", the footer, the guides), or any
  // word of buying on the web or of Paddle (its links too).
  test.each(PAGES)("%s: no navigation, no word of the web's plan or Paddle, and only the stores' links", async (page) => {
    const web = text((await opened(page)).container);
    expect(web).toMatch(/Paddle/);
    cleanup();
    forgetSite();
    const { container } = await opened(page, "?app=1");
    const app = text(container);
    expect(container.querySelector("footer, nav")).toBeNull();
    expect(screen.queryByRole("link", { name: "Mothli home" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Back to Mothli" })).toBeNull();
    expect(screen.getByText("Mothli", { selector: ".st-brand span" })).toBeTruthy();
    expect(app).not.toMatch(NEVER_IN_APP);
    expect(app).not.toMatch(NEVER_IN_APP_AS_WRITTEN);
    expect(container.innerHTML).not.toMatch(/paddle/i);
    for (const href of hrefs(container)) {
      const ok = href === "#page-main" || href === `mailto:${OPERATOR.contact_email}` || APP_OUT.has(href)
        || Object.values(PAGE_PATHS).some((path) => href === `${path}?app=1`);
      expect(ok, `link to ${href}`).toBe(true);
    }
    expect(await axeAA(container)).toHaveNoViolations();
  });

  // Catches: a section dropped from the app's page along with Paddle's words.
  test.each(PAGES)("%s: every section of the web's page is on the app's", async (page) => {
    const sections = (root: Element) => Array.from(root.querySelectorAll("h1, h2")).map((heading) => heading.textContent);
    const web = sections((await opened(page)).container);
    cleanup();
    forgetSite();
    expect(sections((await opened(page, "?app=1")).container)).toEqual(web);
  });

  // Catches: the app's pages no longer whole for someone who bought in a store: how to cancel
  // there, who decides a refund, and how to reach Mothli.
  test("what is left is whole for someone who bought in the App Store or Google Play", async () => {
    let said = text((await opened("terms", "?app=1")).container);
    for (const line of [
      "Talking with Mothli is the plan: in your books and on your home page, along with who’s who and the story so far. The plan is paid every month or every year. The price is shown before you pay.",
      "It’s one plan: it works wherever you sign in to Mothli. Before you pay, you’re shown its price and whether it renews every month or every year.",
      "In the iPhone and iPad app, you buy the plan through the App Store, and Apple bills it to your Apple Account. In the Android app, you buy it through Google Play, and Google Play bills you. Apple and Google handle your payment details, and we never see them.",
      "Your plan renews by itself at the end of each month or year until you cancel it.",
      "A plan is changed and cancelled where you bought it. If you bought it in the iPhone or iPad app, cancel it in your App Store subscriptions. If you bought it in the Android app, cancel it in your Google Play subscriptions. We can’t cancel a plan bought from Apple or Google for you.",
      "You keep Mothli until the end of the month or year you have paid for, and you won’t be charged again. Refunds are explained on our refunds page.",
      "If you bought the plan from Apple or Google, deleting your account doesn’t cancel it: it keeps renewing until you cancel it in your App Store or Google Play subscriptions.",
      "Questions about these terms? Write to us at hello@reader.example.",
    ]) expect(said).toContain(line);
    expect(said).not.toMatch(/Keep my plan|You can buy the plan on the web/);
    expect(screen.getByRole("link", { name: "App Store subscriptions" }).getAttribute("href")).toBe(STORE_LINKS.appleSubscriptions);
    expect(screen.getByRole("link", { name: "Google Play subscriptions" }).getAttribute("href")).toBe(STORE_LINKS.googleSubscriptions);
    cleanup();
    forgetSite();

    said = text((await opened("privacy", "?app=1")).container);
    for (const line of [
      "Your plan. Any gift of Mothli. If you buy the plan in the Mothli app, your purchase and your plan’s status as Apple or Google reports them: the ids of the purchase and of the plan bought, its dates, and whether it will renew. We keep the store’s reference for your purchase to confirm your plan and its renewals. We never see or keep your card details.",
      "Apple or Google, when you buy the plan in the Mothli app.",
      "OpenAI, whose AI model writes Mothli’s replies and notes",
      // ADR 0059: what the AI companies are given of a reader's history from other apps.
      "the books you’ve brought in from other apps that aren’t on your shelf: each one’s title and author, whether and when you finished it, and your rating.",
      "They never receive your name, your email address, your book files or the files you bring in, or the reviews, highlights and notes from your other apps.",
      "Your reading history from other apps, if you bring it in from a file you exported",
      "Forgetting your history doesn’t change conversations you’ve already had; clear those too if you want them gone.",
      "If you bought the plan in the Mothli app, deleting your account doesn’t stop it from renewing. A plan from Apple or Google keeps renewing until you cancel it in your App Store or Google Play subscriptions. After the 30 days we erase your plan’s details with everything else. Apple and Google keep their own records of your purchases.",
    ]) expect(said).toContain(line);
    expect(said).not.toContain("deleting your account stops it from renewing");
    cleanup();
    forgetSite();

    said = text((await opened("refunds", "?app=1")).container);
    for (const line of [
      "A plan bought in the Mothli app is paid through the App Store or Google Play. So refunds go through Apple or Google Play. Here’s how it works.",
      "You can cancel your plan whenever you like, in your App Store or Google Play subscriptions. You keep Mothli until the end of the month or year you have paid for, and you won’t be charged again. Reading in Mothli stays free either way.",
      "For a plan bought in the iPhone or iPad app, refunds are decided by Apple. To ask for one, go to reportaproblem.apple.com.",
      "For a plan bought in the Android app, Google Play decides refunds in the first 48 hours after a payment. To ask for one, use Google Play’s refund request. After 48 hours, write to us at hello@reader.example and we decide.",
      "When a payment for your plan is refunded in full, the plan it paid for ends",
      "such as the right of withdrawal for buyers in the European Union and the United Kingdom, Apple’s or Google’s terms explain how it applies to you and how to use it.",
      "If Mothli isn’t working as it should, please tell us at hello@reader.example.",
    ]) expect(said).toContain(line);
    expect(screen.getByRole("link", { name: "reportaproblem.apple.com" }).getAttribute("href")).toBe(STORE_LINKS.appleRefund);
    expect(screen.getByRole("link", { name: "Google Play’s refund request" }).getAttribute("href")).toBe(STORE_LINKS.googleRefund);
    expect(said).not.toMatch(/\bwe (will|’ll|'ll) refund|refund (it|you) in full|no questions asked/i);
    cleanup();
    forgetSite();

    said = text((await opened("contact", "?app=1")).container);
    expect(said).toContain("Write to us at hello@reader.example. We read every message, and we’ll answer as soon as we can.");
    expect(said).toContain("Example Reading Ltd, based in Ireland.");
    expect(said).toContain("If you bought the plan in the Mothli app, your receipt comes from Apple or Google, and they help with its payments. Our refunds page explains who decides a refund and how to ask for one.");
    expect(screen.getByRole("link", { name: "refunds page" }).getAttribute("href")).toBe("/refunds?app=1");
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
