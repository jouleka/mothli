/** How a guide, a comparison and each section's index are drawn (model.ts): the public pages'
 * own header, article and footer (PublicPage.tsx), a trail back to the section, an editorial
 * opening, the page's contents (a column beside the words on wide screens, a fold above them on
 * phones), the questions written out, the way in, and cards to the related pages. Drawn once at
 * build time into plain HTML (render.tsx); nothing here runs in the browser. What the page adds
 * with JavaScript (public/site-guides.js: the contents follow the reader) it is whole without. */
import { isValidElement, type ReactElement, type ReactNode } from "react";
import { MothliMark } from "../../ui/MothliMark";
import { BOOKS, coverPath } from "../library/model";
import { APPS_PATH, APP_STORE, GOOGLE_PLAY } from "../platforms";
import { ReaderApps } from "../ReaderApps";
import { SiteFooter } from "../PublicPage";
import { SiteHeader, type SiteSection } from "../SiteHeader";
import { Contents, anchorOf } from "./contents";
import { SECTION_LEDES, SECTION_PATHS, SECTION_TITLES, type Guide, type Question, type Section } from "./model";
// Build-time pages load their styles through public/static.css.

/** The way in from a guide: the front page, which shows Mothli, the plan and the sign-in. */
export function StartReading({ children = "Start reading free" }: { children?: ReactNode }) {
  return (
    <aside className="gd-cta" aria-label="Start reading" data-reveal>
      <div className="gd-cta-lamp" aria-hidden="true">
        <MothliMark size={64} />
      </div>
      <div className="gd-cta-words">
        <p className="gd-cta-title">Give your next book a reading companion.</p>
        <p className="gd-cta-note" aria-hidden="true">I’ll stop at your bookmark.</p>
        <p className="gd-cta-go">
          <a className="ui-button ui-button--primary ml-spread-cta" href="/">{children}</a>
          <a href="/#demo">Try the demo</a>
          <a href={APP_STORE}>iPhone &amp; iPad app</a>
          <a href={GOOGLE_PLAY}>Android app</a>
        </p>
        <p className="pp-quiet">Read your EPUBs and free classics at no charge. New readers can also try character guides and recaps free in the first three chapters of one book. The <a href="/#pricing">paid plan</a> adds chat and keeps them going as you read.</p>
      </div>
    </aside>
  );
}

/** A table cell's answer, when it is plainly yes or no: shown with a tick or a dash beside the
 * same words (the words stay; the mark is drawn by guides.css). */
export function answerOf(cell: ReactNode): "yes" | "no" | null {
  if (typeof cell !== "string") return null;
  const found = /^(Yes|No)(?:$|[:;,.]|\s\()/.exec(cell);
  return found ? (found[1] === "Yes" ? "yes" : "no") : null;
}

/** A comparison laid out as a table: one row per question, Mothli first. On phones each row is a
 * card of its own, the question above both answers (guides.css). */
export function CompareTable({ other, rows }: { other: string; rows: [string, ReactNode, ReactNode][] }) {
  const cell = (label: string, value: ReactNode, mothli = false) => {
    const answer = answerOf(value);
    const classes = [mothli ? "gd-ours" : "", answer ? `gd-${answer}` : ""].filter(Boolean).join(" ");
    return <td data-label={label} className={classes || undefined}>{answer && <span className="gd-mark" aria-hidden="true" />}{value}</td>;
  };
  return (
    <div className="gd-table-wrap">
      <table className="gd-table gd-table--vs gd-table--stack">
        <caption className="pp-quiet">Mothli and {other}, side by side</caption>
        <thead>
          <tr>
            <th scope="col"><span className="gd-sr">Question</span></th>
            <th scope="col" className="gd-ours">Mothli</th>
            <th scope="col">{other}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([question, mothli, theirs]) => (
            <tr key={question}>
              <th scope="row">{question}</th>
              {cell("Mothli", mothli, true)}
              {cell(other, theirs)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="pp-section gd-part">
      <h2 id={anchorOf(title)}>{title}</h2>
      {children}
    </section>
  );
}

/** A comparison's short answer, at the top: "Choose Mothli if…" beside "Choose the other if…". */
export function Verdict({ children }: { children: ReactNode }) {
  return (
    <div className="gd-verdict">
      <div className="gd-verdict-head">
        <p className="gd-verdict-label">The short answer</p>
        <a href="#side-by-side">Compare features <span aria-hidden="true">↓</span></a>
      </div>
      <div className="gd-verdict-grid">{children}</div>
    </div>
  );
}

export function Choose({ name, children }: { name: string; children: ReactNode }) {
  const title = `Choose ${name} if…`;
  return (
    <section className={`pp-section gd-choose${name === "Mothli" ? " gd-choose--ours" : ""}`}>
      <h2 id={anchorOf(title)}>
        {name === "Mothli" && <MothliMark size={30} className="gd-choose-moth" />}
        <span>{title}</span>
      </h2>
      {children}
    </section>
  );
}

/** A link to another site: opened in the same tab, telling it nothing about this page. */
export function Out({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} rel="noopener noreferrer nofollow">{children}</a>;
}

/** The page's own headings, in order, from its body: each part and each "Choose … if…". */
export function contentsOf(node: ReactNode): string[] {
  const found: string[] = [];
  const walk = (child: ReactNode): void => {
    if (Array.isArray(child)) {
      child.forEach(walk);
      return;
    }
    if (!isValidElement(child)) return;
    const element = child as ReactElement<{ title?: string; name?: string; children?: ReactNode }>;
    if (element.type === Part && element.props.title) found.push(element.props.title);
    else if (element.type === Choose && element.props.name) found.push(`Choose ${element.props.name} if…`);
    walk(element.props.children);
  };
  walk(node);
  return found;
}

/** How many words a body holds, for its reading time: every string in it, in any prop. */
export function wordsOf(node: unknown): number {
  if (typeof node === "string") return node.split(/\s+/).filter(Boolean).length;
  if (typeof node === "number") return 1;
  if (Array.isArray(node)) return node.reduce((sum: number, child) => sum + wordsOf(child), 0);
  if (isValidElement(node)) {
    const props = node.props as Record<string, unknown>;
    return Object.entries(props).reduce((sum, [key, value]) => (key === "className" || key === "href" || key === "data-books" || key === "data-days" ? sum : sum + wordsOf(value)), 0);
  }
  return 0;
}

export function minutesOf(guide: Guide, body: ReactNode = guide.body()): number {
  const words = wordsOf(body) + wordsOf(guide.lede)
    + (guide.faq ?? []).reduce((sum, { question, answer }) => sum + wordsOf(question) + wordsOf(answer), 0);
  return Math.max(1, Math.round(words / 230));
}

function Questions({ faq }: { faq: Question[] }) {
  return (
    <section className="pp-section gd-faq" aria-labelledby="questions" data-reveal>
      <h2 id="questions">Questions</h2>
      <div className="gd-questions">
        {faq.map(({ question, answer }) => (
          <details key={question} className="gd-question">
            <summary>
              <h3>{question}</h3>
              <span className="gd-question-sign" aria-hidden="true" />
            </summary>
            <p>{answer}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

export function Frame({ crumbs, current = null, children }: { crumbs: { name: string; path: string }[]; current?: SiteSection; children: ReactNode }) {
  return (
    <div className="mothli-library pp-page gd-page">
      <a className="skip-link" href="#page-main">Skip to the page</a>
      <SiteHeader current={current ?? sectionOf(crumbs)} />
      <nav className="gd-crumbs" aria-label="You are here">
        <ol>
          {crumbs.map((crumb, index) => (
            <li key={crumb.path}>
              {index === crumbs.length - 1
                ? <span aria-current="page">{crumb.name}</span>
                : <a href={crumb.path}>{crumb.name}</a>}
            </li>
          ))}
        </ol>
      </nav>
      <main id="page-main" className="pp-main" tabIndex={-1}>
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}

/** Which of the header's places a page is in, from its trail. */
function sectionOf(crumbs: { path: string }[]): SiteSection {
  if (crumbs.at(-1)?.path === APPS_PATH) return "apps";
  const path = crumbs[1]?.path ?? "";
  return path.startsWith("/library") ? "library" : path.startsWith("/compare") ? "compare" : path.startsWith("/guides") ? "guides" : null;
}

export function crumbsOf(guide: Guide): { name: string; path: string }[] {
  return [
    { name: "Mothli", path: "/" },
    { name: SECTION_TITLES[guide.section], path: SECTION_PATHS[guide.section] },
    { name: guide.title, path: guide.path },
  ];
}

const dateText = (iso: string) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

/** What a page is, in a word, for its card and its eyebrow. */
const KIND: Record<Section, string> = { guides: "Reading guide", compare: "Comparison" };

function kindOf(path: string): string {
  if (Object.values(SECTION_PATHS).includes(path)) return "All of them";
  return path.startsWith(SECTION_PATHS.compare) ? KIND.compare : KIND.guides;
}

/** The illustrations are ornamental. The headings and accessible link names stand alone. */
function Plate({ section }: { section: Section }) {
  return (
    <div className="gd-plate" aria-hidden="true">
      <img src={`/illustrations/${section}.webp`} alt="" width="627" height="627" />
    </div>
  );
}

/** Small jacket thumbnails alongside the guides, drawn from the same local editions as the library. */
const JACKETS: Record<string, number> = {
  "/guides/spoiler-free-book-recaps": 1342,
  "/guides/character-list-without-spoilers": 2600,
  "/guides/ai-reading-companion": 1661,
  "/guides/read-epub-online": 11,
  "/guides/free-classic-books-online": 84,
  "/guides/get-back-into-a-book": 2701,
};

function DirectoryEntry({ guide, number }: { guide: Guide; number: number }) {
  const book = BOOKS.find((book) => book.pg === JACKETS[guide.path]);
  const comparing = guide.section === "compare";
  const roundup = guide.path === "/compare/best-ai-reading-companions";
  return (
    <li className={`gd-entry${roundup ? " gd-roundup" : ""}`} data-reveal>
      {book?.cover ? (
        <img className="gd-jacket" alt="" width="80" height="120" loading="lazy" src={coverPath(book)} />
      ) : (
        <span className="gd-number" aria-hidden="true">{roundup ? <MothliMark size={46} /> : String(number).padStart(2, "0")}</span>
      )}
      <div>
        <p className="gd-entry-meta">
          {roundup ? "All twelve apps" : comparing ? "Side by side" : "Reading guide"}
          <span aria-hidden="true"> · </span>{minutesOf(guide)} min read
        </p>
        <h2><a href={guide.path}>{guide.title}</a></h2>
        <p className="gd-entry-text">{guide.description}</p>
      </div>
      <span className="gd-arrow" aria-hidden="true">→</span>
    </li>
  );
}

function ReadNext({ paths, titleOf }: { paths: string[]; titleOf: (path: string) => string }) {
  return (
    <nav className="gd-related" aria-labelledby="related" data-reveal>
      <h2 id="related">Read next</h2>
      <ul>
        {paths.map((path) => (
          <li key={path}>
            <a href={path}>
              <span className="gd-related-kind">{kindOf(path)}</span>
              <span className="gd-related-title">{titleOf(path)}</span>
              <span className="gd-arrow" aria-hidden="true">→</span>
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export function GuidePage({ guide, titleOf }: { guide: Guide; titleOf: (path: string) => string }) {
  const body = guide.body();
  const titles = contentsOf(body);
  const extra = guide.faq ? [{ id: "questions", title: "Questions" }] : [];
  return (
    <Frame crumbs={crumbsOf(guide)}>
      <article className={`pp-article gd-article gd-feature gd-${guide.section}`}>
        {guide.path === APPS_PATH ? (
          <ReaderApps guide title={guide.title} intro={guide.lede} />
        ) : (
          <header className="gd-hero gd-opening">
            <Plate section={guide.section} />
            <p className="gd-eyebrow">{KIND[guide.section]}</p>
            <h1>{guide.title}</h1>
            <p className="pp-lede gd-lede">{guide.lede}</p>
            <p className="pp-updated gd-meta">
              <span>Updated <time dateTime={guide.updated}>{dateText(guide.updated)}</time></span>
              <span aria-hidden="true" className="gd-meta-dot">·</span>
              <span>{minutesOf(guide, body)} min read</span>
            </p>
          </header>
        )}
        <div className="gd-side">
          {titles.length + extra.length > 2 && <Contents titles={titles} extra={extra} />}
        </div>
        <div className="gd-body">
          {body}
          {guide.faq && <Questions faq={guide.faq} />}
          <StartReading />
          {guide.related.length > 0 && <ReadNext paths={guide.related} titleOf={titleOf} />}
        </div>
      </article>
    </Frame>
  );
}

export function SectionPage({ section, guides }: { section: Section; guides: Guide[] }) {
  return (
    <Frame crumbs={[{ name: "Mothli", path: "/" }, { name: SECTION_TITLES[section], path: SECTION_PATHS[section] }]}>
      <article className={`pp-article gd-article gd-index gd-${section}`}>
        <header className="gd-hero gd-opening">
          <Plate section={section} />
          <p className="gd-eyebrow">{guides.length} {section === "compare" ? "comparisons" : "guides"}</p>
          <h1>{SECTION_TITLES[section]}</h1>
          <p className="pp-lede gd-lede">{SECTION_LEDES[section]}</p>
          <a className="gd-quick" href={guides[0].path}>
            {section === "compare" ? "Compare twelve reading apps" : "Try a spoiler-free recap"}
            <span aria-hidden="true" className="gd-arrow">→</span>
          </a>
        </header>
        <ul className="gd-directory">
          {guides.map((guide, index) => <DirectoryEntry key={guide.path} guide={guide} number={index} />)}
        </ul>
        <StartReading />
      </article>
    </Frame>
  );
}
