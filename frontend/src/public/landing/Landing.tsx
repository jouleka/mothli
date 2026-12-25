/** The signed-out home page. The server and browser draw the same first example.
 * The lamp and flying moth are enhancements outside the reading flow. */
import { type ReactNode, useEffect, useState } from "react";
import { ReaderApps } from "../ReaderApps";
import { APP_STORE, GOOGLE_PLAY } from "../platforms";
import { SiteHeader } from "../SiteHeader";
import { AboutMothli, SiteFooter } from "../PublicPage";
import type { Site } from "../site";
import { BookmarkDemo } from "./BookmarkDemo";
import { Flyer } from "./Flyer";
import { HeroDemo } from "./HeroDemo";
import { MarkALine } from "./MarkALine";
import { ShelfDemo } from "./ShelfDemo";
import "./landing.css";

const FAQ: { question: string; answer: ReactNode }[] = [
  {
    question: "How does Mothli avoid spoilers?",
    answer: <p>Your bookmark sets the limit. Mothli uses passages up to that point to answer you. If the answer is still ahead, it’s designed to say so. Like any AI, it can make mistakes.</p>,
  },
  {
    question: "Can I try Mothli before I pay?",
    answer: <p>Yes, in one book, if you haven’t had the plan before, paid or as a gift. Once you finish the first chapter, Mothli can show you who’s who and the story so far. It’s free for the first three chapters, and you don’t need a card. Chat and later chapters need the plan. Some books can’t be offered, because Mothli has no notes on them.</p>,
  },
  {
    question: "Can I bring my own books?",
    answer: <p>Yes. Upload a DRM-free EPUB, MOBI, AZW3 or FB2 file, or <a href="/library">browse free classics</a>. Copy-protected books, including most Kindle store purchases, can’t be opened.</p>,
  },
  {
    question: "Can I read on my phone?",
    answer: <p>Yes. Get Mothli for <a href={APP_STORE}>iPhone and iPad</a> or <a href={GOOGLE_PLAY}>Android</a>. You can also read in your browser. Sign in with the same account to keep your place across devices.</p>,
  },
  {
    question: "What happens if I cancel?",
    answer: <p>You keep the companion until your paid period ends. Your books, bookmarks, highlights and notes stay on your free account.</p>,
  },
  {
    question: "Who sees what I read?",
    answer: <p>Your books, conversations and notes are private to you. When you use the AI companion, the AI provider receives your prompts and relevant passages. Read more about <a href="/privacy">how Mothli handles your data</a>.</p>,
  },
];

export function Landing({ door, signIn, more, notes, site }: {
  door: ReactNode; signIn: ReactNode; more: ReactNode; notes: ReactNode; site: Site | null;
}) {
  const [lamp, setLamp] = useState(false);
  const [search, setSearch] = useState("");

  useEffect(() => {
    const root = document.documentElement;
    const read = () => setLamp(root.dataset.theme === "dark");
    read();
    const theme = new MutationObserver(read);
    theme.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    const query = new URLSearchParams(window.location.search);
    if (query.get("library") === "1") setSearch((query.get("q") ?? "").trim().slice(0, 100));

    // A guide can link into a section before React and the book fonts finish laying it out.
    const id = window.location.hash.slice(1);
    let active = true;
    if (id === "pricing" || id === "demo" || id === "apps") {
      const target = document.getElementById(id);
      const align = () => {
        if (active && window.location.hash === "#" + id) target?.scrollIntoView?.({ behavior: "instant" });
      };
      align();
      void document.fonts?.ready.then(align);
    }
    return () => {
      active = false;
      theme.disconnect();
    };
  }, []);

  return (
    <div className={lamp ? "lp lp-lamp" : "lp"}>
      <a className="skip-link" href="#welcome-title">Skip to the page</a>
      <SiteHeader signIn={signIn} />
      <main className="lp-main">
        <section className="lp-hero" aria-labelledby="welcome-title">
          <div className="lp-copy">
            <p className="lp-eyebrow">Spoiler-free AI reading companion</p>
            <h1 id="welcome-title" className="lp-title">
              Ask your book. <em>Keep the surprise.
                <svg viewBox="0 0 330 20" preserveAspectRatio="none" aria-hidden="true">
                  <path d="M3 16Q144 -4 326 9Q180 5 110 17" pathLength="1" />
                </svg>
              </em>
            </h1>
            <p className="lp-lede">
              {search
                ? <>Sign in to find <bdi>“{search}”</bdi> in the free library. Your place and highlights will follow you across devices.</>
                : "Lost track of a character? Back after a week away? Ask Mothli about the story up to your bookmark."}
            </p>
            {notes}
            <div className="lp-door">
              {door}
              {more}
              <a className="lp-try" href="/?sample=pride">
                <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="m10 8 6 4-6 4Z"/></svg>
                Try a sample book
              </a>
            </div>
            <p id="welcome-door" className="lp-small">Free EPUB reader, with a free look at Mothli in one book. For adults 18+ only. <a href="#pricing">See plans for the AI companion</a>.</p>
            <div className="lp-mobile-links">
              <svg viewBox="0 0 20 24" width="17" height="20" aria-hidden="true">
                <rect x="3" y="1.5" width="14" height="21" rx="3" />
                <path d="M8 19.5h4" />
              </svg>
              Get the app
              <a href={APP_STORE}>iPhone &amp; iPad</a>
              <span aria-hidden="true">·</span>
              <a href={GOOGLE_PLAY}>Android</a>
            </div>
          </div>
          <HeroDemo />
        </section>

        <ShelfDemo />

        <section id="demo" className="lp-lab" aria-labelledby="lp-bookmark-title">
          <div className="lp-intro">
            <p className="lp-eyebrow">Interactive demo · Pride and Prejudice</p>
            <h2 id="lp-bookmark-title" className="lp-heading">Your bookmark sets the rules.</h2>
            <p className="lp-lede">Try “Who’s Mr. Darcy?” at chapters III and XVI. Watch how the sample answer changes as you read.</p>
          </div>
          <BookmarkDemo />
          <a className="lp-try" href="/?sample=pride">Open the sample book →</a>
        </section>

        <ReaderApps
          title="A chapter here, a page there."
          intro="Read on your laptop tonight. Tomorrow, open the same book on your phone. Your place, highlights and notes come with you."
        />

        <section className="lp-notes" aria-labelledby="lp-mark-title">
          <div className="lp-intro">
            <p className="lp-eyebrow">In the margins</p>
            <h2 id="lp-mark-title" className="lp-heading">Did she really mean that?</h2>
            <p className="lp-lede">Tap an underlined phrase to see how Mothli reads between the lines.</p>
          </div>
          <MarkALine />
        </section>

        <section className="lp-return" aria-labelledby="lp-return-title">
          <picture>
            <source type="image/avif" media="(max-width: 520px)" srcSet="/illustrations/tea-390.avif" />
            <img className="lp-engraving" loading="lazy" width="627" height="627" src="/illustrations/tea.webp" alt="" />
          </picture>
          <div>
            <p className="lp-eyebrow">The story so far</p>
            <h2 id="lp-return-title" className="lp-heading">A week away? <em>Or a year?</em></h2>
            <p className="lp-lede">Open the book on any device and pick up where you left off. Get a quick recap of the story up to your bookmark, with the names and events you need to get going again.</p>
            <p className="lp-read-more"><a href="/guides/free-book-finder">Find a classic by reading time</a>, read a <a href="/guides/spoiler-free-book-recaps">sample spoiler-free recap</a> or <a href="/guides/reading-plan-calculator">make a free reading plan</a> →</p>
          </div>
        </section>

        <div id="pricing" className="lp-pricing">
          <AboutMothli site={site} action={<>{door}<a className="lp-try" href="/?sample=pride">Try a sample book →</a></>} />
        </div>

        <section className="lp-faq" aria-labelledby="lp-faq-title">
          <div>
            <p className="lp-eyebrow">FAQ</p>
            <h2 id="lp-faq-title" className="lp-heading">Good to know</h2>
          </div>
          <div className="lp-faq-list">
            {FAQ.map((item) => (
              <details key={item.question} className="lp-faq-item">
                <summary>
                  <span>{item.question}</span>
                  <span className="lp-faq-sign" aria-hidden="true" />
                </summary>
                <div className="lp-faq-answer">{item.answer}</div>
              </details>
            ))}
          </div>
        </section>

        <section className="lp-last" aria-labelledby="lp-last-title">
          <span className="lp-perch" data-perch="last" aria-hidden="true" />
          <h2 id="lp-last-title" className="lp-heading">Read with a friend in the margin.</h2>
          {door}
        </section>
      </main>
      <div className="lp-foot"><SiteFooter site={site} /></div>
      <Flyer lamp={lamp} />
    </div>
  );
}
