/** The guides and comparisons as written out at build time (render.tsx): each one a page of its
 * own with its own title, description and absolute address, nothing that runs, links that lead
 * somewhere real, and every page in the sitemap and llms.txt. */
import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { axeAA } from "../../test-a11y";
import { BOOKS, LIBRARY_PATH, bookPath } from "../library/model";
import { AUTHORS_PATH, COLLECTIONS, COLLECTIONS_PATH, authorPath, authorsWithPages, collectionPath } from "../library/shelves";
import { APPS_PATH, APP_STORE, GOOGLE_PLAY } from "../platforms";
import { PAGE_PATHS } from "../pages";
import { GuidePage, SectionPage } from "./GuidePage";
import { SECTION_PATHS, type Guide } from "./model";
import { GUIDES, checkGuides, guideFiles, llmsText, robotsText, sitemap, titleOf } from "./render";

import { EDITIONS, PLANS, planPath } from "../library/editions";

const SHELL = `<!doctype html>
<html lang="en">
  <head>
    <meta name="description" content="A quiet space for your books." />
    <title>Mothli</title>
    <script type="module" crossorigin src="/assets/index-abc.js"></script>
    <link rel="modulepreload" crossorigin href="/assets/vendor-abc.js">
    <link rel="stylesheet" crossorigin href="/assets/index-abc.css">
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>`;

const files = guideFiles(SHELL);
const KNOWN = new Set<string>([
  PLANS, ...EDITIONS.map(planPath),
  "/", ...Object.values(PAGE_PATHS), ...Object.values(SECTION_PATHS), ...GUIDES.map((guide) => guide.path),
  LIBRARY_PATH, ...BOOKS.map(bookPath), AUTHORS_PATH, ...authorsWithPages().map(authorPath), COLLECTIONS_PATH,
  ...COLLECTIONS.map(collectionPath),
]);

const head = (document: string, pattern: RegExp) => pattern.exec(document)?.[1];

describe("the guides written out", () => {
  // Catches: a guide not written, or written somewhere the proxy doesn't look (Caddyfile
  // `rewrite @content {path}.html`).
  test("every guide and section is a file at its own address", () => {
    expect(Object.keys(files).sort()).toEqual(
      [...GUIDES.map((guide) => `${guide.path.slice(1)}.html`), "guides.html", "compare.html"].sort(),
    );
  });

  // Catches: the app's script left on a page that should run nothing (it would draw the shelf
  // over the guide), or the stylesheet lost.
  test("no script runs on them, and they keep the app's look", () => {
    for (const [name, document] of Object.entries(files)) {
      expect(document, name).not.toMatch(/<script(?![^>]*(application\/ld\+json|src=\"\/site(-[a-z]+)?\.js\"))/);
      expect(document, name).not.toContain("modulepreload");
      expect(document, name).toContain('<link rel="stylesheet" crossorigin href="/assets/index-abc.css">');
      expect(document, name).toContain('<script src="/site.js"></script>');
      expect(document, name).not.toContain('<div id="root"></div>');
    }
  });

  // Catches: two pages competing for one search (the same title or description), a page with
  // a relative or wrong canonical address, or broken structured data.
  test("each has its own title, description, absolute address and structured data", () => {
    const titles = new Set<string>();
    const descriptions = new Set<string>();
    for (const [name, document] of Object.entries(files)) {
      const path = `/${name.replace(/\.html$/, "")}`;
      const title = head(document, /<title>([^<]+)<\/title>/)!;
      const description = head(document, /<meta name="description" content="([^"]+)"/)!;
      expect(title.length, name).toBeLessThanOrEqual(70);
      expect(titles.has(title), title).toBe(false);
      expect(descriptions.has(description), description).toBe(false);
      titles.add(title);
      descriptions.add(description);
      expect(document).toContain(`<link rel="canonical" href="https://mothli.com${path}" />`);
      expect(document).toContain(`<meta property="og:url" content="https://mothli.com${path}" />`);
      expect(new DOMParser().parseFromString(document, "text/html").querySelectorAll("h1"), name).toHaveLength(1);
      const structured = [...document.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)];
      expect(structured.length, name).toBeGreaterThan(0);
      for (const [, json] of structured) expect(() => JSON.parse(json)).not.toThrow();
    }
  });

  // Catches: a link to a page that doesn't exist.
  test("every link inside the site leads to a page that exists", () => {
    for (const [name, document] of Object.entries(files)) {
      const body = document.split("<body>")[1];
      const page = new DOMParser().parseFromString(body, "text/html");
      for (const [, href] of body.matchAll(/href="([^"]+)"/g)) {
        if (href.startsWith("#")) {
          expect(page.getElementById(href.slice(1)), `${name} links to missing ${href}`).toBeTruthy();
          continue;
        }
        if (/^https?:\/\//.test(href) || href === "/#demo" || href === "/#pricing" || href.startsWith("/?library=1&amp;q=")) continue;
        expect(KNOWN.has(href), `${name} links to ${href}`).toBe(true);
      }
    }
  });

  // Catches: a guide with a question in its structured data that the page doesn't show (search
  // engines treat hidden questions as spam).
  test("the questions given to search engines are the ones on the page", () => {
    for (const guide of GUIDES.filter((found) => found.faq)) {
      const document = files[`${guide.path.slice(1)}.html`];
      for (const { question } of guide.faq!) {
        const shown = question.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        expect(document, guide.path).toContain(`<h3>${shown}</h3>`);
      }
    }
  });

  test("the calculator has a readable example before enhancement and is linked from related guides", () => {
    const path = "/guides/reading-plan-calculator";
    const html = files["guides/reading-plan-calculator.html"];
    expect(html).toContain('<script src="/site-plan.js" defer></script>');
    expect(html).toContain("12 pages each evening");
    const card = "https://mothli.com/reading-plan-card.png?v=2";
    expect(html).toContain(`<meta property="og:image" content="${card}"`);
    expect(html).toContain(`<meta name="twitter:image" content="${card}"`);
    expect(html).toContain(`"image":"${card}"`);
    for (const source of ["guides", "guides/get-back-into-a-book", "guides/spoiler-free-book-recaps"]) {
      expect(files[source + ".html"]).toContain(`href="${path}"`);
      expect(files[source + ".html"]).not.toContain("site-plan.js");
    }
  });

  test("the sample recap stays behind its chapter boundary and leads to the source book", () => {
    const html = files["guides/spoiler-free-book-recaps.html"];
    const page = new DOMParser().parseFromString(html, "text/html");
    const samples = [...page.querySelectorAll<HTMLDetailsElement>(".gd-sample details")];
    expect(samples).toHaveLength(3);
    samples.forEach((sample, i) => {
      expect(sample.open).toBe(false);
      expect(sample.querySelector("summary")?.textContent).toBe("Read the recap through Chapter " + (i + 1));
      expect(sample.querySelectorAll("p:not([data-nosnippet])")).toHaveLength(0);
    });
    expect(samples[0].textContent).not.toContain("already called");
    expect(samples.slice(0, 2).map(sample => sample.textContent).join(" ")).not.toMatch(/Darcy|dances twice|the ball/);
    expect(samples[2].textContent).toContain("dances twice with Jane");
    expect(samples[2].textContent).toContain("Lizzy");
    expect(page.querySelector('a[href="/library/the-great-gatsby"]')).toBeTruthy();
    expect(page.querySelector('a[href="/library/pride-and-prejudice"]')).toBeTruthy();
  });

  // Catches: a contents link leading to no heading, or a part missing from the contents.
  test("each guide's contents lead to its own headings, in order", () => {
    for (const guide of GUIDES) {
      const page = new DOMParser().parseFromString(files[`${guide.path.slice(1)}.html`], "text/html");
      const contents = page.querySelector('nav[aria-label="On this page"]');
      const headings = Array.from(page.querySelectorAll(".gd-body h2[id]")).filter((heading) => heading.id !== "related");
      if (!contents) {
        expect(headings.length, guide.path).toBeLessThanOrEqual(2);
        continue;
      }
      const links = Array.from(contents.querySelectorAll("a")).map((link) => link.getAttribute("href"));
      expect(links, guide.path).toEqual(headings.map((heading) => `#${heading.id}`));
      expect(new Set(links).size, guide.path).toBe(links.length);
    }
  });

  test("the app guide links to both live stores and offers a web option", () => {
    const html = files[APPS_PATH.slice(1) + ".html"];
    const page = new DOMParser().parseFromString(html, "text/html");
    for (const [store, platform] of [[APP_STORE, "ios"], [GOOGLE_PLAY, "android"]]) {
      const badge = page.querySelector(`.ra-store[href="${store}"]`);
      expect(badge?.querySelector(".ra-scan")?.getAttribute("src")).toBe(`/apps/${platform}-qr.png`);
      expect(llmsText()).toContain(store);
    }
    expect(page.querySelector('.gd-body a[href="/"]')?.textContent).toContain("Open Mothli in your browser");
    expect(page.querySelector<HTMLMetaElement>('meta[name="apple-itunes-app"]')?.content).toBe("app-id=6842137341");
    for (const [name, source] of Object.entries(files)) {
      expect(source, name).toContain(`href="${APPS_PATH}"`);
      expect(source, name).not.toMatch(/No App Store or Google Play app|Android app is in review/);
      if (name.startsWith("compare/")) {
        expect(source, name).toContain(`href="${APP_STORE}"`);
        expect(source, name).toContain(`href="${GOOGLE_PLAY}"`);
      }
    }
  });

  // Catches: a comparison whose short answer slipped below the table, or lost a side.
  test("a comparison opens with its short answer, both sides named", () => {
    const page = new DOMParser().parseFromString(files["compare/kindle-x-ray.html"], "text/html");
    const first = page.querySelector(".gd-body")!.firstElementChild!;
    expect(first.className).toBe("gd-verdict");
    expect(Array.from(first.querySelectorAll("h2")).map((heading) => heading.textContent))
      .toEqual(["Choose Mothli if…", "Choose Kindle if…"]);
  });

  test("each comparison jump leads to its table and phone labels match the column headings", () => {
    for (const guide of GUIDES.filter((guide) => guide.section === "compare")) {
      const page = new DOMParser().parseFromString(files[`${guide.path.slice(1)}.html`], "text/html");
      const table = page.querySelector("table")!;
      if (table.classList.contains("gd-table--vs")) {
        expect(page.querySelector(".gd-verdict-head a")?.getAttribute("href")).toBe("#side-by-side");
        expect(table.closest("section")?.querySelector("h2")?.id).toBe("side-by-side");
      }
      const headings = Array.from(table.querySelectorAll("thead th")).slice(1).map((th) => th.textContent);
      for (const row of table.querySelectorAll("tbody tr")) {
        expect(Array.from(row.querySelectorAll("td")).map((td) => td.dataset.label), guide.path).toEqual(headings);
      }
    }
  });

  test("each sample keeps answers in closed folds and later chapters out of the response", () => {
    for (const slug of ["ai-reading-companion", "character-list-without-spoilers"]) {
      const page = new DOMParser().parseFromString(files[`guides/${slug}.html`], "text/html");
      const sample = page.querySelector(".gd-sample")!;
      expect(sample.querySelectorAll("details:not([open]) [data-nosnippet]")).toHaveLength(4);
      expect(sample.querySelector("details:last-child p")?.textContent).toContain("No weddings on these pages yet");
      expect(sample.textContent).not.toMatch(/Wickham|Collins|proposal/);
    }
  });

  test("a broken guide fails the build", () => {
    const base: Guide = { ...GUIDES[0] };
    expect(() => checkGuides([{ ...base, path: "/guides/Bad Path" }])).toThrow(/bad guide address/);
    expect(() => checkGuides([base, { ...base }])).toThrow(/two guides/);
    expect(() => checkGuides([{ ...base, related: ["/guides/nowhere"] }])).toThrow(/no guide/);
    expect(() => checkGuides([{ ...base, description: "x".repeat(200) }])).toThrow(/170/);
  });
});

describe("what crawlers and assistants read", () => {
  test("the sitemap lists every public address, absolute", () => {
    const xml = sitemap();
    const listed = [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map(([, url]) => url);
    expect(xml).toContain("<loc>https://mothli.com/privacy</loc><priority>");
    expect(new Set(listed)).toEqual(new Set([...KNOWN].map((path) => `https://mothli.com${path}`)));
  });

  test("robots.txt lets everything public be read and names the sitemap", () => {
    const robots = robotsText();
    expect(robots).toContain("User-agent: *\nAllow: /\nDisallow: /api/");
    expect(robots).toContain("Sitemap: https://mothli.com/sitemap.xml");
  });

  test("llms.txt names every guide", () => {
    const text = llmsText();
    expect(text.startsWith("# Mothli\n\n> ")).toBe(true);
    for (const guide of GUIDES) expect(text).toContain(`(https://mothli.com${guide.path})`);
  });
});

describe("as people read them", () => {
  test("a comparison and a section index meet WCAG 2.1 AA", async () => {
    const comparison = GUIDES.find((guide) => guide.section === "compare" && guide.path.endsWith("kindle-x-ray"))!;
    const { container, unmount } = render(<GuidePage guide={comparison} titleOf={titleOf} />);
    expect(await axeAA(container)).toHaveNoViolations();
    unmount();
    const index = render(<SectionPage section="guides" guides={GUIDES.filter((guide) => guide.section === "guides")} />);
    expect(await axeAA(index.container)).toHaveNoViolations();
  });
});
