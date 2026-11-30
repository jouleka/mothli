/** How a guide, a comparison and each section's index are drawn (model.ts): the public pages'
 * own header, article and footer (PublicPage.tsx), a trail back to the section, the questions
 * written out, the way in, and links to the related pages. Drawn once at build time into plain
 * HTML (render.tsx); nothing here runs in the browser. */
import type { ReactNode } from "react";
import { MothliMark } from "../../ui/MothliMark";
import { SiteFooter } from "../PublicPage";
import { SECTION_LEDES, SECTION_PATHS, SECTION_TITLES, type Guide, type Question, type Section } from "./model";
// Their styles (guides.css) ship in the app's own stylesheet, imported by PublicPage.tsx: these
// pages are drawn at build time only, so nothing imported here reaches the built CSS.

/** The way in from a guide: the front page, which shows Mothli, the plan and the sign-in. */
export function StartReading({ children = "Start reading free" }: { children?: ReactNode }) {
  return (
    <p className="gd-cta">
      <a className="ui-button ui-button--primary ml-spread-cta" href="/">{children}</a>
      <span className="pp-quiet">Reading and the free library cost nothing. Mothli, the companion, is the plan.</span>
    </p>
  );
}

/** A comparison laid out as a table: one row per question, Mothli first. */
export function CompareTable({ other, rows }: { other: string; rows: [string, ReactNode, ReactNode][] }) {
  return (
    <div className="gd-table-wrap">
      <table className="gd-table gd-table--vs">
        <caption className="pp-quiet">Mothli and {other}, side by side</caption>
        <thead>
          <tr>
            <th scope="col"><span className="gd-sr">Question</span></th>
            <th scope="col">Mothli</th>
            <th scope="col">{other}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([question, mothli, theirs]) => (
            <tr key={question}>
              <th scope="row">{question}</th>
              <td>{mothli}</td>
              <td>{theirs}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="pp-section">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

/** A link to another site: opened in the same tab, telling it nothing about this page. */
export function Out({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} rel="noopener noreferrer nofollow">{children}</a>;
}

function Questions({ faq }: { faq: Question[] }) {
  return (
    <section className="pp-section gd-faq" aria-labelledby="questions">
      <h2 id="questions">Questions</h2>
      {faq.map(({ question, answer }) => (
        <div key={question} className="gd-question">
          <h3>{question}</h3>
          <p>{answer}</p>
        </div>
      ))}
    </section>
  );
}

export function Frame({ crumbs, children }: { crumbs: { name: string; path: string }[]; children: ReactNode }) {
  return (
    <div className="mothli-library pp-page gd-page">
      <a className="skip-link" href="#page-main">Skip to the page</a>
      <header className="ml-top">
        <a className="ml-brand" href="/" aria-label="Mothli home">
          <MothliMark className="ml-brand-mark" size={38} />
          <span>Mothli</span>
        </a>
        <nav className="gd-top-nav" aria-label="Guides">
          <a href={SECTION_PATHS.guides}>Guides</a>
          <a href={SECTION_PATHS.compare}>Compare</a>
          <a className="gd-top-start" href="/">Start reading</a>
        </nav>
      </header>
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

export function crumbsOf(guide: Guide): { name: string; path: string }[] {
  return [
    { name: "Mothli", path: "/" },
    { name: SECTION_TITLES[guide.section], path: SECTION_PATHS[guide.section] },
    { name: guide.title, path: guide.path },
  ];
}

const dateText = (iso: string) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

export function GuidePage({ guide, titleOf }: { guide: Guide; titleOf: (path: string) => string }) {
  const Body = guide.body;
  return (
    <Frame crumbs={crumbsOf(guide)}>
      <article className="pp-article gd-article">
        <h1>{guide.title}</h1>
        <p className="pp-updated">Updated <time dateTime={guide.updated}>{dateText(guide.updated)}</time></p>
        <p className="pp-lede">{guide.lede}</p>
        <Body />
        {guide.faq && <Questions faq={guide.faq} />}
        <StartReading />
        {guide.related.length > 0 && (
          <nav className="gd-related" aria-labelledby="related">
            <h2 id="related">Read next</h2>
            <ul>
              {guide.related.map((path) => <li key={path}><a href={path}>{titleOf(path)}</a></li>)}
            </ul>
          </nav>
        )}
      </article>
    </Frame>
  );
}

export function SectionPage({ section, guides }: { section: Section; guides: Guide[] }) {
  return (
    <Frame crumbs={[{ name: "Mothli", path: "/" }, { name: SECTION_TITLES[section], path: SECTION_PATHS[section] }]}>
      <article className="pp-article gd-article">
        <h1>{SECTION_TITLES[section]}</h1>
        <p className="pp-lede">{SECTION_LEDES[section]}</p>
        <ul className="gd-list">
          {guides.map((guide) => (
            <li key={guide.path}>
              <h2><a href={guide.path}>{guide.title}</a></h2>
              <p>{guide.description}</p>
            </li>
          ))}
        </ul>
        <StartReading />
      </article>
    </Frame>
  );
}
