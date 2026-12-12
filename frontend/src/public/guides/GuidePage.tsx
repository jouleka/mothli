/** How a guide, a comparison and each section's index are drawn (model.ts): the public pages'
 * own header, article and footer (PublicPage.tsx), a trail back to the section, an editorial
 * opening, the page's contents (a column beside the words on wide screens, a fold above them on
 * phones), the questions written out, the way in, and cards to the related pages. Drawn once at
 * build time into plain HTML (render.tsx); nothing here runs in the browser. What the page adds
 * with JavaScript (public/site-guides.js: the contents follow the reader) it is whole without. */
import { isValidElement, type ReactElement, type ReactNode } from "react";
import { MothliMark } from "../../ui/MothliMark";
import { SiteFooter } from "../PublicPage";
import { SiteHeader, type SiteSection } from "../SiteHeader";
import { Contents, anchorOf } from "./contents";
import { SECTION_LEDES, SECTION_PATHS, SECTION_TITLES, type Guide, type Question, type Section } from "./model";
// Their styles (guides.css) ship in the app's own stylesheet, imported by PublicPage.tsx: these
// pages are drawn at build time only, so nothing imported here reaches the built CSS.

/** The way in from a guide: the front page, which shows Mothli, the plan and the sign-in. */
export function StartReading({ children = "Start reading free" }: { children?: ReactNode }) {
  return (
    <aside className="gd-cta" aria-label="Start reading" data-reveal>
      <div className="gd-cta-lamp" aria-hidden="true">
        <MothliMark size={64} />
      </div>
      <div className="gd-cta-words">
        <p className="gd-cta-title">Read with a friend who never spoils the ending.</p>
        <p className="gd-cta-note" aria-hidden="true">I only know as far as you’ve read.</p>
        <p className="gd-cta-go">
          <a className="ui-button ui-button--primary ml-spread-cta" href="/">{children}</a>
        </p>
        <p className="pp-quiet">Reading and the free library cost nothing. Mothli, the companion, is the plan.</p>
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
      <p className="gd-verdict-label">The short answer</p>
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
    return Object.entries(props).reduce((sum, [key, value]) => (key === "className" || key === "href" ? sum : sum + wordsOf(value)), 0);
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

/** A small drawing for each guide's card, in the colour of the words around it. */
const GLYPHS: Record<string, ReactNode> = {
  "/guides/spoiler-free-book-recaps": (
    <>
      <path d="M4 6.5C7 5 10 5 12 6.5v12C10 17 7 17 4 18.5z" />
      <path d="M20 6.5C17 5 14 5 12 6.5v12c2-1.5 5-1.5 8 0z" />
      <path d="M15.5 5.6V11l1.5-1.2 1.5 1.2V5.4" />
    </>
  ),
  "/guides/character-list-without-spoilers": (
    <>
      <circle cx="9" cy="9" r="3" />
      <path d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5" />
      <circle cx="16.5" cy="8" r="2.4" />
      <path d="M15.5 13.2c2.6-.4 4.6 1.2 5 4.3" />
    </>
  ),
  "/guides/ai-reading-companion": (
    <>
      <path d="M4 5.5h16v10H11l-4.5 3.5v-3.5H4z" />
      <path d="M8 9.5h8M8 12.5h5" />
    </>
  ),
  "/guides/read-epub-online": (
    <>
      <rect x="3" y="4.5" width="18" height="15" rx="2" />
      <path d="M3 8.5h18" />
      <path d="M8 16c1.4-.8 2.7-.8 4 0 1.3-.8 2.6-.8 4 0v-4.5c-1.4-.8-2.7-.8-4 0-1.3-.8-2.6-.8-4 0z" />
    </>
  ),
  "/guides/free-classic-books-online": (
    <>
      <rect x="4" y="5" width="4" height="14" rx="1" />
      <rect x="9" y="3.5" width="4" height="15.5" rx="1" />
      <path d="M14.6 6.2l3.7-1 3 13.4-3.7 1z" />
      <path d="M3 19.5h18" />
    </>
  ),
  "/guides/get-back-into-a-book": (
    <>
      <path d="M4 12a8 8 0 1 0 2.4-5.7" />
      <path d="M4 4v4.5h4.5" />
      <path d="M12 8v4.5l3 1.8" />
    </>
  ),
  "/compare/best-ai-reading-companions": (
    <>
      <path d="M12 3.5l2.5 5.2 5.6.7-4.1 3.9 1 5.6-5-2.7-5 2.7 1-5.6-4.1-3.9 5.6-.7z" />
    </>
  ),
};

/** A comparison's card shows the other product's first letter beside Mothli's moth. */
function otherOf(guide: Guide): string | null {
  const found = /^Mothli vs (.+?)(?::| for | and |,|$)/.exec(guide.title);
  return found ? found[1].replace(/^The /, "") : null;
}

function Glyph({ guide }: { guide: Guide }) {
  const drawn = GLYPHS[guide.path];
  if (drawn) {
    return (
      <span className="gd-glyph" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" focusable="false">
          {drawn}
        </svg>
      </span>
    );
  }
  const other = otherOf(guide);
  return (
    <span className="gd-glyph gd-glyph--vs" aria-hidden="true">
      <MothliMark size={26} />
      <span className="gd-glyph-vs">vs</span>
      <span className="gd-glyph-letter">{other ? other[0] : "?"}</span>
    </span>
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
      <article className="pp-article gd-article">
        <header className="gd-hero">
          <p className="gd-eyebrow">{KIND[guide.section]}</p>
          <h1>{guide.title}</h1>
          <p className="pp-lede gd-lede">{guide.lede}</p>
          <p className="pp-updated gd-meta">
            <span>Updated <time dateTime={guide.updated}>{dateText(guide.updated)}</time></span>
            <span aria-hidden="true" className="gd-meta-dot">·</span>
            <span>{minutesOf(guide, body)} min read</span>
          </p>
        </header>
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
      <article className="pp-article gd-article gd-index">
        <header className="gd-hero gd-hero--index">
          <div className="gd-hero-lamp" aria-hidden="true">
            <MothliMark size={72} />
          </div>
          <p className="gd-eyebrow">{guides.length} {section === "compare" ? "comparisons" : "guides"}</p>
          <h1>{SECTION_TITLES[section]}</h1>
          <p className="pp-lede gd-lede">{SECTION_LEDES[section]}</p>
        </header>
        <ul className="gd-cards">
          {guides.map((guide, index) => (
            <li key={guide.path} className={`gd-card gd-delay-${index % 3}`} data-reveal>
              <Glyph guide={guide} />
              <h2><a href={guide.path}>{guide.title}</a></h2>
              <p>{guide.description}</p>
              <span className="gd-card-more" aria-hidden="true">
                {section === "compare" ? "Read the comparison" : "Read the guide"} <span className="gd-arrow">→</span>
              </span>
            </li>
          ))}
        </ul>
        <StartReading />
      </article>
    </Frame>
  );
}
