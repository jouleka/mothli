/** A page's contents (its headings as links) and the anchors they lead to: shared by the guides
 * and comparisons (GuidePage.tsx) and the terms, privacy and refunds pages (PublicPage.tsx,
 * legal.tsx). Styled by guides.css. */

/** A heading's anchor: its words, lowercase, joined by hyphens ("Mothli’s who’s who" is
 * `mothlis-whos-who`). Shared with the legal pages (legal.tsx). */
export function anchorOf(title: string): string {
  return title
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[’'“”"…]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/** The page's headings as links: a column that stays in view beside the words on wide screens
 * (`gd-toc`), and a fold at the top of them on phones and tablets (`gd-toc-fold`). Only one of
 * the two is ever shown. Shared with the legal pages (PublicPage.tsx). */
export function Contents({ titles, extra = [] }: { titles: string[]; extra?: { id: string; title: string }[] }) {
  const items = [...titles.map((title) => ({ id: anchorOf(title), title })), ...extra];
  const list = (
    <ol>
      {items.map(({ id, title }) => <li key={id}><a href={`#${id}`}>{title}</a></li>)}
    </ol>
  );
  return (
    <>
      <nav className="gd-toc" aria-label="On this page" data-toc>
        <p className="gd-toc-title" aria-hidden="true">On this page</p>
        {list}
      </nav>
      <details className="gd-toc-fold">
        <summary>
          <span>On this page</span>
          <span className="gd-toc-count">{items.length} parts</span>
        </summary>
        {list}
      </details>
    </>
  );
}
