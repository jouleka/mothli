/** Hosted mode: the front page a first-time visitor sees (the welcome back after being signed
 * out, a payment link's checkout and the goodbye after deleting an account keep the plain
 * welcome in SignIn.tsx). It reads as one page of a book with Mothli living in its margin:
 * the moth flies in, lands beside each part, and writes its notes in blue pencil.
 *
 * Everything on it is drawn the same with or without JavaScript (the server writes it out
 * first, public/prerender.tsx), and the app's first draw over it changes nothing: the flying
 * moth and the lamp are drawn outside the page, and anything that moves waits for a tap. */
import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Moth } from "../../ui/Moth";
import { MothliMark } from "../../ui/MothliMark";
import { AboutMothli, SiteFooter } from "../PublicPage";
import type { Site } from "../site";
import { shownFor } from "./arrival";
import { BookmarkDemo } from "./BookmarkDemo";
import { Flyer } from "./Flyer";
import { HeroDemo } from "./HeroDemo";
import { MarkALine } from "./MarkALine";
import { ShelfDemo } from "./ShelfDemo";
import "./landing.css";

// Layout effects in the browser only: the build draws this page without one.
const useBrowserLayoutEffect = typeof document !== "undefined" && !import.meta.env.SSR
  ? useLayoutEffect
  : useEffect;

const THEME_KEY = "mothli.theme";

const STEPS: { title: string; text: string; art: ReactNode }[] = [
  {
    title: "Open a book",
    text: "Upload your own EPUB, or pick from thousands of free classics. It opens right in your browser.",
    art: (
      <svg viewBox="0 0 64 48" focusable="false">
        <path d="M32 12c-7-5-17-6-26-4v32c9-2 19-1 26 4 7-5 17-6 26-4V8c-9-2-19-1-26 4Z" />
        <path d="M32 12v32" />
        <path className="lp-art-ink" d="M12 18h12M12 24h14M12 30h10M40 18h12M38 24h14M40 30h9" />
      </svg>
    ),
  },
  {
    title: "Read at your pace",
    text: "Your bookmark moves with you, on every device. That bookmark is the line Mothli never crosses.",
    art: (
      <svg viewBox="0 0 64 48" focusable="false">
        <rect x="10" y="6" width="44" height="36" rx="3" />
        <path className="lp-art-ink" d="M18 16h18M18 22h22M18 28h14" />
        <path className="lp-art-ribbon" d="M44 6v20l-4-4-4 4V6" />
      </svg>
    ),
  },
  {
    title: "Ask Mothli anything",
    text: "Who’s that again? What just happened? What did that line mean? Mothli answers from the pages you’ve read.",
    art: (
      <svg viewBox="0 0 64 48" focusable="false">
        <path d="M8 10h34a4 4 0 0 1 4 4v14a4 4 0 0 1-4 4H22l-8 7v-7H8a4 4 0 0 1-4-4V14a4 4 0 0 1 4-4Z" />
        <path className="lp-art-ink" d="M14 19h22M14 25h14" />
        <path className="lp-art-moth" d="M50 22c3-6 9-7 10-3s-4 7-10 5c6 1 9 5 6 8s-6-1-6-7Z" />
      </svg>
    ),
  },
];

const FAQ: { question: string; answer: ReactNode }[] = [
  {
    question: "What is Mothli, exactly?",
    answer: <p>An e-reader that runs in your browser, with an AI reading companion beside the page. Open your own book or a free classic, read, and ask Mothli about it whenever you like: who someone is, what just happened, what a line meant.</p>,
  },
  {
    question: "How can it promise no spoilers?",
    answer: <p>Mothli is only given the pages up to your bookmark. It can’t tell you what happens next because, as far as it knows, nothing has happened yet. Move your bookmark on and it catches up with you.</p>,
  },
  {
    question: "Which books can I read?",
    answer: (
      <p>
        Your own DRM-free EPUB files, plus MOBI, AZW3 and FB2 files, which are turned into EPUBs when you
        add them. And thousands of <a href="/library">free public-domain classics</a>. Copy-protected
        books, such as most Kindle store purchases, can’t be opened.
      </p>
    ),
  },
  {
    question: "What’s free, and what’s the plan?",
    answer: <p>Reading is free, always: your books, your place, your highlights and notes, and the free library. Mothli, the companion you talk with in every book, is the plan, monthly or yearly. Cancel any time and keep reading for free.</p>,
  },
  {
    question: "Does it work on my phone?",
    answer: <p>Yes. Mothli runs in any modern browser on a phone, tablet or computer, with nothing to install. You can add it to your home screen like an app, and your place, highlights and notes follow you from one device to the next.</p>,
  },
  {
    question: "Who sees what I read?",
    answer: (
      <p>
        Nothing of yours is shared with other readers: not your highlights, notes, conversations or
        reading position, and not your copy of the book. You sign in on a secure page of its own, and
        Mothli never sees your password. The <a href="/privacy">privacy page</a> says exactly what is
        kept and who helps run Mothli, in plain words.
      </p>
    ),
  },
];

export function Landing({ door, notes, site }: { door: ReactNode; notes: ReactNode; site: Site | null }) {
  const [lamp, setLamp] = useState(false);
  // The small bar at the foot of a phone's screen, once the opening's own button has gone by.
  const [dock, setDock] = useState(false);
  const heroDoor = useRef<HTMLDivElement>(null);

  // Before the first paint: the opening's drawing-in carries on from where the written-out page
  // had got to (arrival.ts), and the drawn moth in the margin gives way to the flying one.
  useBrowserLayoutEffect(() => {
    const root = document.documentElement;
    root.style.setProperty("--lp-shift", `${-Math.round(shownFor())}ms`);
    root.classList.add("lp-live");
    return () => {
      root.classList.remove("lp-live", "lp-lamp");
      root.style.removeProperty("--lp-shift");
    };
  }, []);

  useEffect(() => {
    setLamp(document.documentElement.dataset.theme === "dark");
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("lp-lamp", lamp);
  }, [lamp]);

  // Parts drifting in as they're reached; with reduced motion (or no observer) they're simply there.
  useEffect(() => {
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (still || !("IntersectionObserver" in window)) return;
    const parts = [...document.querySelectorAll<HTMLElement>(".lp [data-lp-reveal]")];
    const seen = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("is-in");
        seen.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -10% 0px", threshold: 0.12 });
    for (const part of parts) {
      if (part.getBoundingClientRect().top > window.innerHeight) {
        part.classList.add("lp-waiting");
        seen.observe(part);
      }
    }
    return () => seen.disconnect();
  }, []);

  // The dock: shown once the opening's button is out of sight above, hidden again near the end,
  // where the page's own last button is.
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const door = heroDoor.current;
    const last = document.querySelector(".lp-last");
    const plan = document.querySelector(".lp-sheet--plan");
    if (!door) return;
    let gone = false;
    let near = false;
    const update = () => setDock(gone && !near);
    const watchDoor = new IntersectionObserver(([entry]) => {
      gone = !entry.isIntersecting && entry.boundingClientRect.top < 0;
      update();
    });
    const watchEnd = new IntersectionObserver((entries) => {
      near = entries.some((entry) => entry.isIntersecting);
      update();
    });
    watchDoor.observe(door);
    if (last) watchEnd.observe(last);
    if (plan) watchEnd.observe(plan);
    return () => {
      watchDoor.disconnect();
      watchEnd.disconnect();
    };
  }, []);

  /** Every other way in on the page opens the opening's own door (the sign-in, or its choices). */
  const openDoor = () => {
    heroDoor.current?.querySelector<HTMLElement>(".ml-welcome-cta")?.click();
  };

  const switchLights = () => {
    const off = !lamp;
    setLamp(off);
    const theme = off ? "dark" : "light";
    const shared = (window as { mothliTheme?: { set: (theme: string) => void } }).mothliTheme;
    if (shared) {
      shared.set(theme);
      return;
    }
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* optional: the page still switches */
    }
  };

  return (
    <div className="lp">
      <header className="lp-top">
        <span className="lp-brand">
          <MothliMark size={34} />
          <span>Mothli</span>
        </span>
        <nav className="lp-nav" aria-label="Mothli">
          <a href="/library">Free classics</a>
          <a href="/guides">Guides</a>
          <a href="/compare">Compare</a>
        </nav>
        <button type="button" className="lp-lights" onClick={switchLights}>
          <span className="lp-lights-bulb" aria-hidden="true" />
          {lamp ? "Lights on" : "Lights off"}
        </button>
      </header>

      <main className="lp-main">
        <section className="lp-sheet lp-hero" aria-labelledby="welcome-title">
          <div className="lp-text">
            <p className="lp-eyebrow lp-in lp-in--1">Spoiler-free AI reading companion</p>
            <h1 id="welcome-title" className="lp-title">Read with a friend in the margin.</h1>
            <p className="ml-spread-lede lp-lede lp-in lp-in--1">
              Mothli is an e-reader for your own books and free classics, with a friend who reads
              along. Ask who someone is or what you missed. It only knows the book as far as you’ve
              read, so it can never spoil what happens next.
            </p>
            <div className="lp-door lp-in lp-in--3" ref={heroDoor}>
              {notes}
              {door}
              <p id="welcome-door" className="lp-small">
                You’ll sign in on a secure page of its own. Mothli never sees your password.
              </p>
            </div>
            <ul className="lp-proof lp-in lp-in--3" aria-label="At a glance">
              <li>Free to read, always</li>
              <li>Your EPUBs and thousands of free classics</li>
              <li>Phone, tablet or computer</li>
            </ul>
          </div>
          <div className="lp-hero-side lp-in lp-in--2">
            <div className="lp-hero-hello">
              <span className="lp-hero-moth" data-perch="hero">
                <Moth size={52} />
              </span>
              <p className="m-hand lp-pencil lp-pencil--1">Hi, I’m Mothli. Watch me not spoil it.</p>
              <svg className="lp-scribble" viewBox="0 0 120 70" aria-hidden="true" focusable="false">
                <path d="M14 8C30 30 60 48 104 52" pathLength={1} />
                <path d="M92 40l13 12-16 9" pathLength={1} />
              </svg>
            </div>
            <HeroDemo />
          </div>
          <a className="m-hand lp-onward" href="#how">See how it works</a>
        </section>

        <section id="how" className="lp-how" aria-labelledby="lp-how-title">
          <div className="lp-how-head" data-lp-reveal>
            <p className="lp-eyebrow">How it works</p>
            <h2 id="lp-how-title" className="lp-heading">Three steps. Zero spoilers.</h2>
          </div>
          <ol className="lp-steps">
            {STEPS.map((step, index) => (
              <li key={step.title} className="lp-step" data-lp-reveal>
                <span className="lp-step-art" aria-hidden="true">{step.art}</span>
                <span className="lp-step-number" aria-hidden="true">{index + 1}</span>
                <h3>{step.title}</h3>
                <p>{step.text}</p>
              </li>
            ))}
          </ol>
          <figure className="lp-line" data-lp-reveal>
            <div className="lp-line-track" aria-hidden="true">
              <span className="lp-line-known"><span>What you’ve read</span></span>
              <span className="lp-line-mark" />
              <span className="lp-line-ahead"><span>What’s ahead</span></span>
            </div>
            <figcaption>
              <strong>The spoiler line.</strong> Mothli is only ever given the pages behind your
              bookmark. Everything ahead stays hidden from it, so it can’t give anything away, even
              if you ask.
            </figcaption>
          </figure>
        </section>

        <section className="lp-sheet lp-sheet--book" aria-labelledby="lp-bookmark-title">
          <div className="lp-text" data-lp-reveal>
            <p className="lp-eyebrow">Try it</p>
            <h2 id="lp-bookmark-title" className="lp-heading">Ask anything. Hear nothing you haven’t read.</h2>
            <p className="lp-lede">
              Here’s Pride and Prejudice. Move the ribbon to where you’ve read up to, then ask
              Mothli something, or read a <a href="/guides/spoiler-free-book-recaps">sample spoiler-free recap</a>.
            </p>
          </div>
          <div className="lp-margin">
            <p className="m-hand lp-aside">Try asking how it ends. Go on, I dare you.</p>
          </div>
          <BookmarkDemo />
        </section>

        <section className="lp-sheet lp-sheet--mark" aria-labelledby="lp-mark-title">
          <div className="lp-text" data-lp-reveal>
            <h2 id="lp-mark-title" className="lp-heading">Mark a line. Say what you think.</h2>
            <p className="lp-lede">
              Highlight whatever makes you laugh, wince or wonder, and react in your own words.
              Mothli answers the way a friend would, right there in the margin. Tap a marked line
              to try it.
            </p>
          </div>
          <MarkALine />
        </section>

        <section className="lp-sheet lp-sheet--shelf" aria-labelledby="lp-shelf-title">
          <div className="lp-text" data-lp-reveal>
            <h2 id="lp-shelf-title" className="lp-heading">Your books, on your shelf.</h2>
            <p className="lp-lede">
              Upload your own EPUBs (MOBI, AZW3 and FB2 files are turned into EPUBs as you add them)
              or <a href="/library">browse free classics</a>. Your place, your highlights and your notes
              follow you to every device.
            </p>
          </div>
          <ShelfDemo />
        </section>

        <section className="lp-sheet lp-sheet--plan" aria-label="Mothli and the plan">
          <div className="lp-text">
            <AboutMothli site={site} action={door} />
          </div>
          <div className="lp-margin">
            <span className="lp-perch lp-perch--plan" data-perch="plan" aria-hidden="true" />
            <p className="m-hand lp-aside">The small print, in big print. No surprises.</p>
          </div>
        </section>

        <section className="lp-faq" aria-labelledby="lp-faq-title">
          <h2 id="lp-faq-title" className="lp-heading" data-lp-reveal>Good to know</h2>
          <div className="lp-faq-list">
            {FAQ.map((item) => (
              <details key={item.question} className="lp-faq-item" data-lp-reveal>
                <summary>
                  <span>{item.question}</span>
                  <span className="lp-faq-sign" aria-hidden="true" />
                </summary>
                <div className="lp-faq-answer">{item.answer}</div>
              </details>
            ))}
          </div>
        </section>

        <section className="lp-last" aria-labelledby="lp-last-title" data-lp-reveal>
          <span className="lp-last-moth" data-perch="last" aria-hidden="true" />
          <h2 id="lp-last-title" className="lp-heading">Your next chapter is waiting.</h2>
          <p className="lp-lede">Bring a book, or pick a classic. Reading is free, and Mothli is right here in the margin.</p>
          <button type="button" className="ui-button ui-button--primary ml-welcome-cta" onClick={openDoor}>
            Start reading
          </button>
        </section>
      </main>

      <div className={`lp-dock${dock ? " is-shown" : ""}`} aria-hidden={!dock}>
        <span className="lp-dock-words">
          <strong>Mothli</strong>
          <span>Free to read. No spoilers.</span>
        </span>
        <button type="button" className="ui-button ui-button--primary lp-dock-cta" onClick={openDoor} tabIndex={dock ? 0 : -1}>
          Start reading
        </button>
      </div>

      <div className="lp-foot">
        <SiteFooter site={site} />
      </div>
      <Flyer lamp={lamp} />
    </div>
  );
}
