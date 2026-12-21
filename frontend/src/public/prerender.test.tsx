/** The public pages written out at build time (prerender.tsx): every version the server reads,
 * each one exactly what the app draws once its placeholders are filled in, and the app's first
 * draw over it changing nothing on screen. */
import { act } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { SignIn } from "../shelf/SignIn";
import { formatMinor } from "../ui/planFigures";
import { PAGE_PATHS, type PublicPageName } from "./pages";
import { PublicPage, forgetSite, knowSite } from "./PublicPage";
import { STORE_LINKS } from "./legal";
import { APP_VERSION, SLOT_PATTERN, moneyTable, prerender, type PageName } from "./prerender";
import { planShown, type CatalogPlan, type Site } from "./site";

const SHELL = `<!doctype html>
<html lang="en">
  <head>
    <meta name="description" content="A quiet space for your books." />
    <title>Mothli — A little company between the pages</title>
    <script type="module" crossorigin src="/assets/index-abc.js"></script>
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>`;

// Characters that must be escaped, as a legal name may hold them.
const OPERATOR = { legal_name: `Smith & Jones "Books" Ltd`, country: "Ireland", contact_email: "hello@reader.example" };
const PLAN: CatalogPlan = { currency: "USD", monthly: "1299", yearly: "7999" };
const FLAT: CatalogPlan = { currency: "EUR", monthly: "1000", yearly: "12000" };
const NAV = ['<a href="/terms">Terms</a>', '<a href="/privacy">Privacy</a>', '<a href="/refunds">Refunds</a>', '<a href="/contact">Contact</a>'];

const escape = (value: string) =>
  value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;");

/** What the server does (backend/app/hosted/public_pages.py): each placeholder filled in from
 * the site's answer, escaped. */
function filled(document: string, site: Site): string {
  const shown = planShown(site.plan);
  const values: Record<string, string | undefined> = {
    legal_name: site.operator?.legal_name, country: site.operator?.country,
    contact_email: site.operator?.contact_email, writer: site.writer ?? undefined,
    monthly: shown?.monthly, yearly_total: shown?.yearlyTotal, yearly_per_month: shown?.yearlyPerMonth,
    saving: shown?.saving == null ? undefined : String(shown.saving),
  };
  return document.replace(SLOT_PATTERN, (_all, name: string) => {
    const value = values[name];
    if (value === undefined) throw new Error(`no value for ${name}`);
    return escape(value);
  });
}

const rootOf = (document: string) => document.split('<div id="root">')[1].split("</div>\n  </body>")[0];

/** What the app draws for the site's answer, as it draws it after the read. */
function appDraws(page: PageName, site: Site): string {
  knowSite(site);
  try {
    return renderToStaticMarkup(page === "front" ? <SignIn /> : <PublicPage page={page} />);
  } finally {
    forgetSite();
  }
}

beforeEach(() => {
  forgetSite();
  history.replaceState(null, "", "/");
});

afterEach(() => {
  forgetSite();
  vi.restoreAllMocks();
});

describe("the pages written out", () => {
  const built = prerender(SHELL);

  // Catches: a version the server reads missing, a placeholder it does not know, or a page
  // without the links to the others.
  test("every version is there, with the links and its own head", () => {
    expect(Object.fromEntries(Object.entries(built.pages).map(([page, versions]) => [page, Object.keys(versions).sort()])))
      .toEqual({
        front: ["o0p0", "o0p1", "o0p2", "o1p0", "o1p1", "o1p2"],
        terms: ["o0", "o0a", "o1", "o1a"], privacy: ["o0", "o0a", "o1w0", "o1w0a", "o1w1", "o1w1a"],
        refunds: ["o0", "o0a", "o1", "o1a"], contact: ["o0", "o0a", "o1", "o1a"],
      });
    for (const [page, versions] of Object.entries(built.pages)) {
      for (const [version, document] of Object.entries(versions)) {
        const path = page === "front" ? "/" : PAGE_PATHS[page as PublicPageName];
        // The page as the apps open it is the web page's other face: the same address of record.
        expect(document).toContain(`<link rel="canonical" href="https://mothli.com${path}" />`);
        expect(document).toContain(`<meta property="og:url" content="https://mothli.com${path}" />`);
        expect(document).toContain('<meta property="og:image" content="https://mothli.com/mothli-card.png?v=2" />');
        expect(document).toContain('<meta name="twitter:card" content="summary_large_image" />');
        if (!version.endsWith(APP_VERSION)) {
          for (const link of NAV) expect(document).toContain(link);
          expect(document).toContain('<a href="/guides">Guides</a>');
        }
        if (page === "front") {
          expect(document).toContain('name="apple-itunes-app" content="app-id=6842137341"');
          expect(document).toContain('"downloadUrl":"https://apps.apple.com/app/id6842137341"');
          expect(document).toContain('"downloadUrl":"https://play.google.com/store/apps/details?id=com.mothli.app"');
          expect(document).toContain('href="https://play.google.com/store/apps/details?id=com.mothli.app"');
          expect(document).not.toContain("Android app is in review");
          expect(document).toContain('id="apps"');
          expect(document).toContain('<a href="/library">browse free classics</a>');
          expect(document).toContain('<a href="/guides/spoiler-free-book-recaps">sample spoiler-free recap</a>');
        }
        // Structured data on the front page only, and never able to close its own element.
        const structured = [...document.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)];
        expect(structured.length, page).toBe(page === "front" ? 5 : 0);
        for (const [, json] of structured) expect(() => JSON.parse(json)).not.toThrow();
        expect(document).toContain('<script type="module" crossorigin src="/assets/index-abc.js"></script>');
        expect(document.match(/<title>/g)).toHaveLength(1);
        expect(document).not.toContain('<div id="root"></div>');
      }
    }
    expect(built.pages.terms.o1).toContain("<title>Terms of use · Mothli</title>");
    expect(built.pages.terms.o1).toContain('<meta name="description" content="These are the rules for using Mothli.');
    expect(built.pages.front.o1p1).toContain("<title>Mothli — A little company between the pages</title>");
    expect(built.shell).toBe(SHELL);
  });

  // Catches: the written-out words drifting from the app's: a second copy, a section left out,
  // a price written differently, a name not escaped as the app escapes it.
  test("each version filled in is exactly what the app draws", () => {
    const cases: [PageName, string, Site][] = [
      ["front", "o1p1", { operator: OPERATOR, plan: PLAN, writer: null }],
      ["front", "o1p2", { operator: OPERATOR, plan: FLAT, writer: null }],
      ["front", "o1p0", { operator: OPERATOR, plan: null, writer: null }],
      ["front", "o0p0", { operator: null, plan: null, writer: null }],
      ["front", "o0p1", { operator: null, plan: PLAN, writer: null }],
      ["privacy", "o1w1", { operator: OPERATOR, plan: null, writer: "OpenAI" }],
      ["privacy", "o1w0", { operator: OPERATOR, plan: null, writer: null }],
      ["privacy", "o0", { operator: null, plan: null, writer: null }],
    ];
    for (const page of ["terms", "refunds", "contact"] as const) {
      cases.push([page, "o1", { operator: OPERATOR, plan: null, writer: null }]);
      cases.push([page, "o0", { operator: null, plan: null, writer: null }]);
    }
    for (const [page, version, site] of cases) {
      const written = rootOf(filled(built.pages[page][version], site));
      expect(written, `${page} ${version}`).toBe(appDraws(page, site));
      if (page === "front") continue;
      // The same page as the apps open it: what the app draws at `?app=1`, and not the web's.
      history.replaceState(null, "", `${PAGE_PATHS[page]}?app=1`);
      const inApps = rootOf(filled(built.pages[page][`${version}${APP_VERSION}`], site));
      expect(inApps, `${page} ${version} in the apps`).toBe(appDraws(page, site));
      expect(inApps).not.toBe(written);
      history.replaceState(null, "", "/");
    }
    expect(rootOf(filled(built.pages.front.o1p1, { operator: OPERATOR, plan: PLAN, writer: null })))
      .toContain("$6.67 a month, billed $79.99 a year");
  });

  // Catches (the stores' rule for what an app may show): the page the server writes out for
  // `?app=1`, the first thing an app's web view paints, showing a price, pointing to the web's
  // front page or checkout, naming Polar, or linking anywhere the plan is sold on the web.
  test.each(Object.keys(PAGE_PATHS) as PublicPageName[])("%s as the apps open it: no price, no checkout, no Polar, no way out", (page) => {
    const site: Site = { operator: OPERATOR, plan: PLAN, writer: "OpenAI" };
    const versions = Object.entries(built.pages[page]).filter(([version]) => version.endsWith(APP_VERSION));
    expect(versions).toHaveLength(page === "privacy" ? 3 : 2);
    for (const [version, drawn] of versions) {
      const written = filled(drawn, site);
      const root = rootOf(written);
      // The whole document, head and all: the description and link-preview tags too.
      for (const never of [/polar/i, /checkout/i, /front page/i, /[$€£]\s?\d/, /\d\s?(USD|EUR|GBP)\b/, /\ba month,|\ba year,/])
        expect(written, `${page} ${version}`).not.toMatch(never);
      expect(root).not.toMatch(/Back to Mothli|<footer|<nav|Sign in/);
      const holder = document.createElement("div");
      holder.innerHTML = root;
      const links = Array.from(holder.querySelectorAll("a")).map((link) => link.getAttribute("href") ?? "");
      for (const href of links) {
        expect(href, `${page} ${version}`).not.toMatch(/^\/(\?.*)?$|^\/(guides|compare|library)(\/|$)|^https?:\/\/(www\.)?mothli\.com/);
        const ok = href === "#page-main" || href === `mailto:${OPERATOR.contact_email}`
          || (Object.values(STORE_LINKS) as string[]).includes(href)
          || Object.values(PAGE_PATHS).some((path) => href === `${path}?app=1`);
        expect(ok, `${page} ${version}: link to ${href}`).toBe(true);
      }
      // The web's own version of the same page still says all of it.
      const web = filled(built.pages[page][version.slice(0, -APP_VERSION.length)], site);
      expect(rootOf(web)).toContain("Back to Mothli");
      if (version.startsWith("o1")) expect(web).toMatch(/Polar/);
    }
  });

  // Catches: the server told to write an amount differently from the app.
  test("the currency table writes amounts as the app does", () => {
    const table = moneyTable();
    expect(table.USD).toEqual(["$", "", 2]);
    expect(table.JPY?.[2]).toBe(0);
    for (const [currency, [before, after, digits]] of Object.entries(table)) {
      const scale = 10 ** digits;
      const whole = Math.floor(1299 / scale).toLocaleString("en");
      const written = digits ? `${whole}.${String(1299 % scale).padStart(digits, "0")}` : whole;
      expect(`${before}${written}${after}`, currency).toBe(formatMinor(1299, currency));
    }
    expect(built.checks.length).toBeGreaterThanOrEqual(5);
    for (const { plan, shown } of built.checks) expect(planShown(plan)).toEqual(shown);
  });
});

describe("the app taking over", () => {
  // Catches: the page flashing, jumping or doubling when the app draws over the written-out
  // page, or React complaining about it.
  test("the app's first draw over the written-out front page changes nothing", async () => {
    const site: Site = { operator: OPERATOR, plan: PLAN, writer: null };
    const written = rootOf(filled(prerender(SHELL).pages.front.o1p1, site));
    const container = document.createElement("div");
    container.innerHTML = written;
    document.body.append(container);
    // As the browser holds it (its own way of writing the same page back).
    const shown = container.innerHTML;
    expect(container.textContent).toContain("Mothli is run by Smith & Jones \"Books\" Ltd.");
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const complaints = vi.spyOn(console, "error");
    knowSite(site);
    const root = createRoot(container);
    // The fetch the page makes is never needed: the answer is already known.
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("not asked"); }));
    await act(async () => root.render(<SignIn />));
    expect(container.innerHTML).toBe(shown);
    expect(complaints).not.toHaveBeenCalled();
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = false;
  });

  // Catches: an app's web view showing the web's page (its home link, footer, prices line or
  // Polar's words) for a moment before or after the app draws: at `?app=1` the page the server
  // wrote out and the app's first draw over it (main.tsx) are the same page.
  test.each(Object.keys(PAGE_PATHS) as PublicPageName[])("%s at ?app=1: the app's first draw over the written-out page changes nothing", async (page) => {
    const site: Site = { operator: OPERATOR, plan: PLAN, writer: "OpenAI" };
    const version = page === "privacy" ? `o1w1${APP_VERSION}` : `o1${APP_VERSION}`;
    const container = document.createElement("div");
    container.innerHTML = rootOf(filled(prerender(SHELL).pages[page][version], site));
    document.body.append(container);
    const shown = container.innerHTML;
    expect(shown).not.toMatch(/Back to Mothli|<footer|polar/i);
    history.replaceState(null, "", `${PAGE_PATHS[page]}?app=1`);
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const complaints = vi.spyOn(console, "error");
    knowSite(site);
    const root = createRoot(container);
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("not asked"); }));
    await act(async () => root.render(<PublicPage page={page} />));
    expect(container.innerHTML).toBe(shown);
    expect(complaints).not.toHaveBeenCalled();
    act(() => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = false;
  });
});
