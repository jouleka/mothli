import { Part } from "./GuidePage";
import type { Guide } from "./model";

export const FINDER: Guide = {
  path: "/guides/free-book-finder",
  section: "guides",
  title: "What should I read next?",
  searchTitle: "Free Book Finder by Genre and Reading Time",
  lede: "Find a classic that fits your evenings. Search 2,000 books by title, author or genre and see how many nights each one might take.",
  description: "Pick a free classic by genre, reading time and minutes per night. Explore 2,000 titles and get a reading plan without signing in.",
  updated: "2026-12-14",
  body: () => <>
    <Part title="Pick your next book">
      <div data-picker hidden>
        <div className="gd-fields">
          <label>Title or author<input type="search" placeholder="Try Austen" autoComplete="off" /></label>
          <label>Genre<select data-genre><option value="">Any genre</option></select></label>
          <label>Minutes per night<select data-minutes defaultValue="20">
            {[10, 15, 20, 30, 45, 60].map(n => <option key={n}>{n}</option>)}
          </select></label>
          <label>Finish within<select data-nights>
            <option value="">Any time</option>
            {[1, 3, 7, 14, 30, 60].map(n => <option key={n} value={n}>{n} {n === 1 ? "night" : "nights"}</option>)}
          </select></label>
        </div>
        <button type="button" className="gd-action" data-random>Pick one for me</button>
        <button type="button" className="gd-action" data-reset>Reset</button>
        <p role="status" />
        <ul className="gd-results"></ul>
        <button type="button" className="gd-action" data-more>Show more</button>
      </div>
      <p data-fallback>Browse <a href="/library">the free library</a> for books with chapter guides, or start with one of these picks.</p>
    </Part>
    <Part title="Three ways to start">
      <p>Already picked a title? <a href="/library/reading-plans">Browse the reading plans</a> for a printable schedule and questions to take to your group.</p>
      <p>For a group that loves a good argument, read <a href="/library/pride-and-prejudice">Pride and Prejudice</a>. After the first ball, ask who gives the most reliable account of the evening.</p>
      <p>Short on time? Try a single case from <a href="/library/the-adventures-of-sherlock-holmes">The Adventures of Sherlock Holmes</a>. Pause when the client leaves and write down the detail you think Holmes will use.</p>
      <p>For a longer stretch of suspense, start <a href="/library/dracula">Dracula</a>. Keep a list of the dates on the letters and journals. Watch for news that reaches you before it reaches the people involved.</p>
    </Part>
    <Part title="How long will a book take?">
      <p>We use 250 words a minute. For books with printable plans we count words in the EPUB. For the others we estimate six bytes per word from the size of the Project Gutenberg text. Introductions, illustrations and your own pace can change the result. We round up to a whole night.</p>
      <p>Searches stay in your browser. A guide opens here for free. To read a book in Mothli, sign in and choose the matching edition from the library. Availability depends on your location.</p>
    </Part>
  </>,
  related: ["/guides/free-classic-books-online", "/guides/reading-plan-calculator"],
};
