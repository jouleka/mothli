import { useState } from "react";
import { Moth } from "../../ui/Moth";
import { Written } from "./Written";

// All examples stay at the same bookmark, even if the reader asks for the ending.
const EXAMPLES = [
  ["Who’s Mr. Darcy again?", "Bingley’s friend at the ball. He called Lizzy “tolerable.” She heard him."],
  ["Who’s Elizabeth?", "Lizzy to her family. She’s the Bennet sister who laughed off Darcy’s insult."],
  ["What did I miss?", "Bingley danced twice with Jane. Mrs. Bennet is delighted. Darcy? Less so."],
  ["Do they end up together?", "Nice try. Your bookmark’s at the ball, so that’s where I stop too."],
];

export function HeroDemo() {
  const [current, setCurrent] = useState(0);
  const [asked, setAsked] = useState(false);
  const [question, reply] = EXAMPLES[current];
  function ask(index: number) {
    setAsked(true);
    setCurrent(index % EXAMPLES.length);
  }
  return (
    <div className="lp-scene" role="group" aria-label="Sample conversation from Pride and Prejudice">
      <div className="lp-stage">
        <picture>
          <source type="image/avif" srcSet="/illustrations/austen-798.avif 798w, /illustrations/austen.avif 1200w"
            sizes="(max-width: 555px) 90vw, (max-width: 880px) 500px, (max-width: 1333px) 44vw, 588px" />
          <img className="lp-engraving" src="/illustrations/austen.webp" {...{ fetchpriority: "high" }}
            alt="Elizabeth Bennet and Mr. Darcy step out of an open book." width="1200" height="800" />
        </picture>
        <svg className="lp-flight" viewBox="0 0 180 130" aria-hidden="true">
          <path d="M2 126C54 110 110 18 64 36S65 106 161 9" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="5 6" />
        </svg>
        {["Mr. Darcy", "Elizabeth"].map((name, index) => (
          <button type="button" key={name} className="lp-character" aria-pressed={current === index}
            aria-label={`Ask about ${name}`} onClick={() => ask(index)}>
            <span aria-hidden="true">+</span>
          </button>
        ))}
        <span className="lp-hero-moth" data-perch="hero"><Moth size={54} /></span>
      </div>
      <div className="lp-slip">
        <div className="lp-slip-source">Pride and Prejudice <span>Chapter III</span></div>
        <div aria-live="polite" aria-atomic="true">
          <p className="lp-slip-question">{question}</p>
          <Written key={current} writing={asked} text={reply} />
        </div>
        <button type="button" className="lp-next" aria-label="Next sample question" title="Next sample question" onClick={() => ask(current + 1)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12h17m-7-7 7 7-7 7" /></svg>
        </button>
      </div>
    </div>
  );
}
