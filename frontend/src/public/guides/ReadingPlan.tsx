import { Part } from "./GuidePage";
import type { Guide } from "./model";

export const PLAN_DATE = "2026-12-14";

export const PLAN_CARD = {
  path: "/reading-plan-card.png?v=2",
  width: 1200,
  height: 630,
  alt: "Free reading plan calculator. Print your bookmark with Mothli.",
};

export const READING_PLAN: Guide = {
  path: "/guides/reading-plan-calculator",
  section: "guides",
  title: "Reading plan calculator",
  searchTitle: "Free Reading Plan Calculator & Printable Bookmark",
  description: "How many pages a day will finish your book? Start at your bookmark, choose your reading days and print a weekly plan. Free, with no sign-up.",
  lede: "Your New Year reading goal can start on page 129. Pick a book you’ve put down and see how many pages a day will get you to the end.",
  updated: PLAN_DATE,
  body: () => (
    <>
      <p>Reading a classic? <a href="/library/reading-plans">Choose a plan based on the actual text</a>.</p>
      <div className="gd-plan" data-plan hidden>
        <fieldset>
          <legend>Where did you stop?</legend>
          <div className="gd-plan-fields">
            <label>Total pages<input name="total" type="number" inputMode="numeric" required min={1} max={99999} defaultValue={320} /></label>
            <label>Pages read<input name="read" type="number" inputMode="numeric" required min={0} max={99999} defaultValue={128} /></label>
            <label>Weeks to finish
              <select name="weeks" defaultValue="4">
                {Array.from({ length: 12 }, (_, i) => <option key={i}>{i + 1}</option>)}
              </select>
            </label>
            <label>Days per week
              <select name="days" defaultValue="4">
                {Array.from({ length: 7 }, (_, i) => <option key={i}>{i + 1}</option>)}
              </select>
            </label>
          </div>
          <p className="pp-quiet">Count only pages you’ve finished. Your numbers stay on this page.</p>
        </fieldset>
        <div className="gd-plan-bookmark" aria-live="polite" aria-atomic="true">
          <span className="gd-plan-brand">Mothli · My reading plan</span>
          <strong data-pace />
          <span data-next />
          <ol aria-label="Weekly targets" />
        </div>
        <button type="button" className="ui-button ui-button--primary">Print my bookmark</button>
      </div>

      <Part title="How many pages a day?">
        <p>
          Subtract the pages you’ve read from the length of the book. Divide what’s left by the number of days you’ll actually read.
          If you’ve finished page 128 of 320, you have 192 pages left. Four evenings a week for four weeks gives you 16 evenings.
          That’s <strong>12 pages each evening</strong>, starting with pages 129 to 140.
        </p>
        <p>
          Pick a time you already have. Maybe that’s the train ride home from work on weekdays. If you’d rather save your book
          for Saturday and Sunday, the same four-week plan takes 24 pages each sitting.
        </p>
      </Part>
      <Part title="Forgot who’s who?">
        <p>
          Before you turn the page, try naming the person in the last scene and what they wanted. Stuck? Reread the last
          exchange. A search for a character’s name can give away the ending.
        </p>
        <p>
          <a href="/#demo">Ask about Mr. Darcy at two different bookmarks</a> in the free demo. Watch what changes when
          you move ahead. With <a href="/#pricing">Mothli’s paid companion</a>, you can ask about your own book or
          get a <a href="/guides/spoiler-free-book-recaps">recap up to your place</a>.
        </p>
      </Part>
      <Part title="A note for next time">
        <p>
          Write <em>“I want to know why…”</em> on the back of your bookmark and finish the sentence. One unanswered question
          is a good reason to pick the book up again. If you’re reading in Mothli, highlight the line that made
          you wonder and leave yourself a note for free.
        </p>
      </Part>
    </>
  ),
  faq: [
    {
      question: "Can I use this reading plan for an ebook?",
      answer: "Yes. If you only see a percentage, enter 100 for total pages and your whole percentage for pages read. Treat the page numbers in your plan as percentages. This keeps your goals steady even if you change the font size.",
    },
    {
      question: "What if I miss a week?",
      answer: "Enter your new page and the number of weeks you still have. If the pace feels too high, give yourself another week or add an extra reading day.",
    },
  ],
  related: ["/guides/get-back-into-a-book", "/guides/character-list-without-spoilers", "/guides/free-classic-books-online"],
};
