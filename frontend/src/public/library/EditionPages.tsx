import { Frame, Out, Part } from "../guides/GuidePage";
import { absolute } from "../seo";
import { LIBRARY_PATH, readHref } from "./model";
import {
  EDITIONS, PLANS, PROMPTS, duration, editionSource, minutesFor, numberText, planPath, relatedPlans, type Edition,
} from "./editions";

export const CLUB_EDITIONS = new Set([1952, 63107, 23218, 1063, 1065, 396, 375, 11757]);
export const clubSheet = (book: Edition) => "/book-club/" + book.slug + ".pdf";

export const PLAN_CRUMBS = [
  { name: "Mothli", path: "/" }, { name: "Free classics", path: LIBRARY_PATH }, { name: "Reading plans", path: PLANS },
];
export const crumbsOfPlan = (book: Edition) => [...PLAN_CRUMBS, { name: book.title, path: planPath(book) }];
export const openEdition = (book: Edition) => readHref({ short: book.query ?? book.title });

function PlanLinks({ books }: { books: Edition[] }) {
  return <ul className="ed-list">{books.map(book =>
    <li data-minutes={minutesFor(book)} key={book.pg}><a href={planPath(book)}>
      <span>{book.title} <small>{book.author}</small></span><strong>{duration(minutesFor(book))}</strong>
    </a></li>
  )}</ul>;
}

export function PlansIndex() {
  const sorted = [...EDITIONS].sort((a, b) => a.title.localeCompare(b.title, "en"));
  return <Frame crumbs={PLAN_CRUMBS}>
    <article className="pp-article gd-article ed-page">
      <header className="gd-hero gd-opening">
        <p className="gd-eyebrow">Free reading tools</p>
        <h1>How long will it take to read?</h1>
        <p className="pp-lede">Compare {sorted.length} classics at 250 words a minute. Choose a book to set your own pace, print a plan or bring a question to your group.</p>
      </header>
      <section className="ed-index">
        <p>Meeting this week? <a href="/book-club/one-meeting-book-club.pdf">Print eight one-meeting book club guides (PDF)</a>. Each sheet pairs a short read with three questions, a five-minute activity and a link to the full text.</p>
        <p><a download href="/classic-reading-times.csv">Download all {sorted.length} reading times (CSV)</a> for your group or library. Each row includes the word count, source edition and a link to the plan.</p>
        <div data-ed-search hidden>
          <div className="gd-fields">
            <label>Title or author<input type="search" placeholder="Try Mark Twain" autoComplete="off" /></label>
            <label>Reading time<select><option value="">Any length</option>
              <option value="60">Up to an hour</option><option value="180">Up to 3 hours</option>
              <option value="480">Up to 8 hours</option><option value="900">Up to 15 hours</option>
            </select></label>
          </div>
          <p role="status" />
        </div>
        <PlanLinks books={sorted} />
      </section>
    </article>
  </Frame>;
}

export function EditionPage({ book }: { book: Edition }) {
  const time = minutesFor(book);
  const nights = Math.ceil(time / 20);
  const url = absolute(planPath(book));
  return <Frame crumbs={crumbsOfPlan(book)}>
    <article className="pp-article gd-article ed-page">
      <header className="gd-hero gd-opening">
        <p className="gd-eyebrow">Reading time · {book.author}</p>
        <h1>{book.title}</h1>
        <p className="pp-lede">Allow about <strong>{duration(time)}</strong> to read this edition at 250 words a minute. {nights === 1
          ? "It fits into a single 20-minute break."
          : <>At 20 minutes a day, you could finish in <strong>{numberText(nights)} days</strong>.</>}</p>
        <p className="pp-updated">{numberText(book.words)} words · {book.genres.slice(0, 3).join(" · ")}</p>
        <a className="lb-button" href={openEdition(book)}>Read free in Mothli</a>
      </header>
      <Part title="Make a reading plan">
        <div data-edition={book.words}>
          <div hidden data-ed-controls>
            <div className="gd-fields">
              <label>Words per minute<select defaultValue="250" data-speed>
                {[100, 150, 200, 250, 300, 350, 400, 450].map(n => <option key={n}>{n}</option>)}
              </select></label>
              <label>Minutes per day<select defaultValue="20" data-budget>
                {[5, 10, 15, 20, 30, 45, 60, 90, 120].map(n => <option key={n}>{n}</option>)}
              </select></label>
              <label>Already read<select defaultValue="0" data-progress>
                {Array.from({ length: 20 }, (_, i) => <option key={i} value={i * 5}>{i * 5}%</option>)}
              </select></label>
            </div>
          </div>
          <div className="ed-ticket">
            <p className="gd-eyebrow">Your bookmark</p>
            <p role="status" className="ed-total">{duration(time)} left · {numberText(nights)} {nights === 1 ? "day" : "days"}</p>
            <p data-pace>From the beginning · 250 words per minute · 20 minutes a day</p>
            <ol className="ed-schedule">{book.stops.map(([end]) => <li key={end}>
              <span>Day {numberText(Math.ceil(end / 5000))}</span> Reach {Math.ceil(end * 100 / book.words)}%
            </li>)}</ol>
            <p className="ed-credit">mothli.com · Project Gutenberg #{book.pg}</p>
          </div>
          <button type="button" className="gd-action" data-ed-print hidden>Print my plan</button>
          <details className="ed-method"><summary>Compare reading speeds</summary>
            <table><thead><tr><th>Words per minute</th><th>Whole book</th><th>Days at 20 min</th></tr></thead>
              <tbody>{[150, 200, 250, 300].map(speed => <tr key={speed}><td>{speed}</td><td>{duration(minutesFor(book, speed))}</td>
                <td>{Math.ceil(minutesFor(book, speed) / 20)}</td></tr>)}</tbody>
            </table>
          </details>
        </div>
      </Part>
      <Part title="Book club questions">
        {CLUB_EDITIONS.has(book.pg) && <p>
          <a href={clubSheet(book)}>Print the one-page discussion guide (PDF)</a> for {book.title}.
          Save the three group questions for after you finish reading.
        </p>}
        <p>Open each passage after you reach its mark. Times here assume 250 words a minute. These stops follow the word count of this edition. Page numbers, chapter breaks and the percentage on your device may differ.</p>
        <div className="gd-sample ed-stops">{book.stops.map(([end, line, topic, frequency]) => <details key={end} data-end={end}>
          <summary>{end === book.words ? "After finishing the book" : "After " + Math.ceil(end * 100 / book.words) + "%"} · {duration(Math.ceil(end / 250))} in</summary>
          <div data-nosnippet="">
            <blockquote>{line}</blockquote>
            <p>{PROMPTS[topic]}</p>
            {frequency > 1 && <small>“{topic}” occurs {numberText(frequency)} times in this edition. Where else have you noticed it?</small>}
          </div>
        </details>)}</div>
      </Part>
      <Part title="About this edition">
        {book.pg === 17731 && <p>We use Conrad’s American title. The linked text and library catalogue use the original British title, which contains a racial slur.</p>}
        <p>We measured the text of <Out href={editionSource(book)}>Project Gutenberg ebook #{book.pg}</Out>, including any introductions and notes in the reading order. We count blocks of text separated by spaces and round reading time up to the next minute.</p>
        <p>Passages are selected automatically from successive sections of the text. Use the same edition for a group read. The <a href="/guides/reading-plan-calculator">page-based calculator</a> also works with a print copy.</p>
        <details className="ed-method"><summary>Share this guide with your group</summary>
          <p data-citation>{book.title} by {book.author} · Reading plan and discussion questions · {url}</p>
          <button type="button" data-copy-guide hidden className="gd-action">Copy guide and link</button>
          <p role="status" />
        </details>
      </Part>
      <Part title="Compare your next read">
        <PlanLinks books={relatedPlans(book)} />
        <p><a href={PLANS}>All reading plans</a> · <a href="/guides/free-book-finder">Find a book by genre</a></p>
      </Part>
    </article>
  </Frame>;
}
