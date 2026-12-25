/** Hosted mode: the public pages a visitor and Polar's reviewers read without signing in (ADR
 * 0045 step 8): the terms, privacy, refunds and contact pages at their own addresses (pages.ts),
 * the footer every signed-out page carries, and the front page's part about Mothli and the plan.
 * Everything comes from this app and its server: no script, font or image from anywhere else,
 * and Polar's script never loads here. */
import { type ReactNode, createContext, useCallback, useContext, useEffect, useState } from "react";
import { Button } from "../ui/Button";
import { monthlyTotal, yearlyMonth, yearlySaving } from "../ui/planFigures";
import { Contents } from "./guides/contents";
import { CONTENTS, Contact, DAILY_RHYTHM, InApp, Privacy, Refunds, Terms, UPDATED } from "./legal";
import { inApp, PAGE_PATHS, type PublicPageName } from "./pages";
import { fetchSite, planShown, type Operator, type PlanShown, type Site } from "./site";
import "../shelf/shelf-redesign.css";
import "./public.css";
import { APPS_PATH } from "./platforms";
import "./site.css";
import { SiteHeader } from "./SiteHeader";
import "./guides/guides.css";

export const NOT_OPEN =
  "Mothli isn’t open for sign-ups here yet. Who runs it and how to reach them aren’t published on this server, so its terms aren’t either. Please come back later.";
export const SITE_FAILED = "I couldn’t open this page just now. Check your connection and try again.";

export const TITLES: Record<PublicPageName, string> = {
  terms: "Terms of use",
  privacy: "Privacy",
  refunds: "Refunds",
  contact: "Contact",
};

let pending: Promise<Site> | null = null;
/** The read's answer once it has come, so a page drawn after it starts from it. */
let known: Site | null = null;

/** The public read, once a page load (a failure is asked again on retry). */
function loadSite(): Promise<Site> {
  pending ??= fetchSite().then(
    (found) => {
      known = found;
      return found;
    },
    (error: unknown) => {
      pending = null;
      throw error;
    },
  );
  return pending;
}

/** The read started before the app draws anything, waited for at most `waitMs`. When the server
 * has already written the page out (prerender.tsx), the app then draws the same page at once,
 * prices and all, instead of drawing it without them first. Never rejects. */
export function preloadSite(waitMs: number): Promise<void> {
  return Promise.race([
    loadSite().then(() => undefined, () => undefined),
    new Promise<void>((resolve) => setTimeout(resolve, waitMs)),
  ]);
}

/** The answer given, as if read (prerender.tsx draws each page with its placeholders this way). */
export function knowSite(site: Site): void {
  known = site;
  pending = Promise.resolve(site);
}

/** For tests: forget the read, so the next render asks again. */
export function forgetSite(): void {
  pending = null;
  known = null;
}

/** The front page's figures given ready-made instead of worked out from `site.plan`: only
 * prerender.tsx gives them, as placeholders the server fills in. */
export const ShownPlan = createContext<PlanShown | null | undefined>(undefined);

export function useSite(): { site: Site | null; failed: boolean; retry: () => void } {
  const [site, setSite] = useState<Site | null>(() => known);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setFailed(false);
    loadSite().then(
      (found) => live && setSite(found),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [attempt]);
  const retry = useCallback(() => setAttempt((count) => count + 1), []);
  return { site, failed, retry };
}

/** The footer on every signed-out page: the four pages, the guides and comparisons (guides/), and
 * who runs Mothli once known. Given `site` (the front page), it also says when Mothli is not open
 * for sign-ups here. */
export function SiteFooter({ operator, site }: { operator?: Operator | null; site?: Site | null }) {
  const known = operator ?? site?.operator ?? null;
  return (
    <footer className="pp-footer">
      <a className="pp-signature" href="/">Mothli</a>
      <nav aria-label="About Mothli">
        <ul>
          <li><a href={PAGE_PATHS.terms}>Terms</a></li>
          <li><a href={PAGE_PATHS.privacy}>Privacy</a></li>
          <li><a href={PAGE_PATHS.refunds}>Refunds</a></li>
          <li><a href={PAGE_PATHS.contact}>Contact</a></li>
        </ul>
      </nav>
      {/* The guides, comparisons and free classics: plain pages of their own (guides/, library/), not the app's. */}
      <nav aria-label="Reading guides">
        <ul>
          <li><a href="/guides">Guides</a></li>
          <li><a href="/compare">Compare</a></li>
          <li><a href="/library">Free classics</a></li>
          <li><a href={APPS_PATH}>Mobile apps</a></li>
        </ul>
      </nav>
      {known && <p>Mothli is run by {known.legal_name}.</p>}
      {site && !site.operator && <p>{NOT_OPEN}</p>}
    </footer>
  );
}

/** The front page's part about Mothli: what it is, what is free, the plan and its two prices
 * (the yearly one first, as a month beside the total it is billed, with its saving), or the plan
 * without figures when the server could not read them from Polar. */
export function AboutMothli({ site, action }: { site: Site | null; action?: ReactNode }) {
  const given = useContext(ShownPlan);
  const shown = given === undefined ? planShown(site?.plan ?? null) : given;
  return (
    <section className="pp-about" aria-labelledby="about-title">
      <div className="pp-free">
        <p className="lp-eyebrow">Free reader</p>
        <h2 id="about-title">Bring a book.</h2>
        <p>Read your own EPUBs or explore thousands of free classics. Keep your place, highlights and notes in sync across your devices.</p>
        <img className="lp-engraving" src="/illustrations/moth.webp" alt="" loading="lazy" width="627" height="627" />
        <p className="m-hand">Yours to read, always free.</p>
      </div>
      <div className="pp-paid">
        <p className="lp-eyebrow">Paid companion</p>
        <h2 id="plan-title">Bring Mothli along.</h2>
        <ul className="pp-points">
          <li>Chat about a confusing passage without leaving the page.</li>
          <li>Keep track of the cast as you meet new characters.</li>
          <li>Catch up with recaps that stop at your bookmark.</li>
        </ul>
        {shown ? (
          <ul className="pp-prices" aria-labelledby="plan-title">
            <li className="pp-price">
              <h3>Yearly</h3>
              <p className="pp-price-main">{yearlyMonth(shown.yearlyPerMonth, shown.yearlyTotal)}</p>
              {shown.saving !== null && <p>{yearlySaving(shown.saving)}</p>}
            </li>
            <li className="pp-price">
              <h3>Monthly</h3>
              <p className="pp-price-main">{monthlyTotal(shown.monthly)}</p>
            </li>
          </ul>
        ) : (
          <p>The plan is paid monthly or yearly. You’ll see the prices when you choose.</p>
        )}
      </div>
      {action && <div className="pp-cta">{action}<p>New here? Sign in free to see who’s who and the story so far in one book’s first three chapters. Add the plan in your account for more.</p></div>}
      <p className="pp-quiet">
        {DAILY_RHYTHM} Cancel any time from Your account, and keep reading for free either way. Payments are
        handled by Polar, who sells Mothli on our behalf.
        {shown && " Polar’s checkout shows your exact price where you live, with any tax."}
      </p>
    </section>
  );
}

/** One public page at its own address, signed in or not. Opened by the apps (`?app=1`, pages.ts):
 * Mothli's name unlinked at the top, no "Back to Mothli" or footer, and the words without any
 * way to buy the plan but the app's own store (legal.tsx), so nothing leads to the web's checkout,
 * prices or sign-in. `app` is given only where there is no address to read it from (prerender.tsx
 * draws both ways at build time). */
export function PublicPage({ page, app: given }: { page: PublicPageName; app?: boolean }) {
  const { site, failed, retry } = useSite();
  const [app] = useState(() => given ?? inApp());
  const title = TITLES[page];
  useEffect(() => {
    document.title = `${title} · Mothli`;
  }, [title]);
  const operator = site?.operator ?? null;
  const Body = { terms: Terms, privacy: Privacy, refunds: Refunds, contact: Contact }[page];
  return (
    <div className="mothli-library pp-page gd-page pp-legal">
      <a className="skip-link" href="#page-main">Skip to the page</a>
      <SiteHeader app={app} />
      <main id="page-main" className="pp-main" tabIndex={-1}>
        <article className="pp-article gd-article pp-doc">
          <header className="gd-hero pp-doc-head">
            <p className="gd-eyebrow">The small print</p>
            <h1>{title}</h1>
            {operator && !failed && page !== "contact" && <p className="pp-updated">Last updated {UPDATED}</p>}
          </header>
          {/* The contents link within the page; the apps' pages carry no links but their own. */}
          <div className="gd-side">
            {operator && !app && !failed && CONTENTS[page].length > 2 && <Contents titles={CONTENTS[page]} />}
          </div>
          <div className="gd-body">
            {failed ? (
              <div className="pp-problem">
                <p role="alert">{SITE_FAILED}</p>
                <Button variant="secondary" onClick={retry}>Try again</Button>
              </div>
            ) : site === null ? (
              <p role="status" aria-busy="true" className="pp-quiet">One moment…</p>
            ) : operator ? (
              <InApp.Provider value={app}>
                <Body operator={operator} writer={site.writer} />
              </InApp.Provider>
            ) : (
              <p className="pp-not-open">{NOT_OPEN}</p>
            )}
            {!app && <p className="pp-back"><a href="/">Back to Mothli</a></p>}
          </div>
        </article>
      </main>
      {!app && <SiteFooter operator={operator} />}
    </div>
  );
}
