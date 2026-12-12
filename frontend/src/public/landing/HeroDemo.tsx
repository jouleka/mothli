/** The opening's small reader: what Mothli is, shown in a few seconds. A page of Pride and
 * Prejudice with the bookmark at chapter three; the reader asks who Mr. Darcy is, then how it
 * ends, and Mothli answers only from the pages behind the bookmark. Then the bookmark moves on to
 * chapter thirty-six and the same question gets a fuller answer.
 *
 * The first draw (and the page written out without JavaScript, and reduced motion) is the first
 * scene, already answered. It plays on its own only while on screen, stops for good the moment
 * someone takes a scene in hand, and its height never changes, so nothing below it moves. */
import { useEffect, useRef, useState } from "react";
import { Moth } from "../../ui/Moth";
import { QUESTIONS, STOPS, type StopId } from "./pride";
import { Written } from "./Written";

type Scene = { at: StopId; asked: string; answer: string };

const SCENES: Scene[] = [
  { at: "three", asked: QUESTIONS.three.person.text, answer: "Bingley’s rich friend from the ball. He just called Lizzy “tolerable” where she could hear him. Everyone’s decided he’s proud." },
  { at: "three", asked: QUESTIONS.three.ending.text, answer: QUESTIONS.three.ending.answer },
  { at: "thirtysix", asked: QUESTIONS.thirtysix.person.text, answer: QUESTIONS.thirtysix.person.answer },
];

const CHAPTERS = 61;
const NUMBER: Record<StopId, number> = { one: 1, three: 3, sixteen: 16, thirtysix: 36 };
// How long each part of a scene takes: the question typed, a moment's thought, the answer read.
const TYPE_MS = 38;
const THINK_MS = 700;
const READ_MS = 4200;

export function HeroDemo() {
  const [scene, setScene] = useState(0);
  // "answered" is the first draw: the whole scene on the page.
  const [phase, setPhase] = useState<"typing" | "thinking" | "answered">("answered");
  const [typed, setTyped] = useState(SCENES[0].asked.length);
  const [played, setPlayed] = useState(false);
  const [held, setHeld] = useState(false);
  // What a screen reader hears: only a scene someone chose, never the playing on its own.
  const [said, setSaid] = useState("");
  const box = useRef<HTMLDivElement>(null);

  // Playing on its own: only in view, only with motion, and never again once someone has chosen.
  useEffect(() => {
    if (held) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (still || !("IntersectionObserver" in window)) return;
    let visible = false;
    let timer = 0;
    let step = () => {};
    const next = (ms: number, fn: () => void) => {
      window.clearTimeout(timer);
      step = fn;
      if (visible && !document.hidden) timer = window.setTimeout(fn, ms);
    };
    let at = 0;
    const play = (index: number) => {
      at = index;
      const asked = SCENES[index].asked;
      setScene(index);
      setPlayed(true);
      setPhase("typing");
      setTyped(0);
      let letters = 0;
      const type = () => {
        letters += 1;
        setTyped(letters);
        if (letters < asked.length) next(TYPE_MS, type);
        else next(260, () => {
          setPhase("thinking");
          next(THINK_MS, () => {
            setPhase("answered");
            next(READ_MS, () => play((at + 1) % SCENES.length));
          });
        });
      };
      next(380, type);
    };
    const seen = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      window.clearTimeout(timer);
      if (visible) timer = window.setTimeout(step, 900);
    }, { threshold: 0.35 });
    // The first scene is already on the page: start by reading it, then move on.
    step = () => next(READ_MS - 1200, () => play(1));
    if (box.current) seen.observe(box.current);
    const onVisibility = () => {
      window.clearTimeout(timer);
      if (!document.hidden && visible) timer = window.setTimeout(step, 600);
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(timer);
      seen.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [held]);

  const choose = (index: number) => {
    setHeld(true);
    setSaid(`You ask: ${SCENES[index].asked} Mothli: ${SCENES[index].answer}`);
    setPlayed(true);
    setScene(index);
    setTyped(SCENES[index].asked.length);
    setPhase("answered");
  };

  const now = SCENES[scene];
  const stop = STOPS.find((each) => each.id === now.at)!;
  const chapter = NUMBER[now.at];
  const asking = phase === "typing" ? now.asked.slice(0, typed) : now.asked;

  return (
    <div className="lp-hd" ref={box} data-at={now.at} data-phase={phase}>
      <div className="lp-hd-window">
        <div className="lp-hd-bar">
          <span className="lp-hd-book">Pride and Prejudice</span>
          <span className="lp-hd-where" key={now.at}>Chapter {chapter} of {CHAPTERS}</span>
        </div>
        {/* How far the reader is, and the rest of the book that Mothli can't see yet. */}
        <div className="lp-hd-track" aria-hidden="true">
          <span className="lp-hd-known" />
          <span className="lp-hd-mark" />
        </div>
        <div className="lp-hd-legend" aria-hidden="true">
          <span>Read · Mothli knows this</span>
          <span className="lp-hd-sealed">
            <svg viewBox="0 0 16 16" focusable="false"><path d="M4.5 7V5.2a3.5 3.5 0 0 1 7 0V7M3.5 7h9v6.5h-9z" /></svg>
            Not read yet · hidden from Mothli
          </span>
        </div>

        <div className="lp-hd-page" key={`page-${now.at}`}>
          <p className="lp-hd-chapter">Chapter {stop.numeral}</p>
          <p className="lp-hd-passage">“{stop.passage}”</p>
        </div>

        <div className="lp-hd-chat">
          <p className="lp-hd-you" key={`you-${scene}`}>
            <span className="lp-sr">You ask: </span>
            {asking}
            {phase === "typing" && <span className="lp-hd-caret" aria-hidden="true" />}
          </p>
          <div className="lp-hd-mothli">
            <Moth size={30} mood={phase === "answered" ? "idle" : "thinking"} className="lp-hd-moth" />
            {phase === "answered" ? (
              <Written key={`said-${scene}`} text={now.answer} writing={played} className="lp-hd-said" />
            ) : phase === "thinking" ? (
              <p className="lp-hd-thinking">
                <span className="lp-sr">Mothli is thinking</span>
                <span className="lp-hd-dots" aria-hidden="true"><i /><i /><i /></span>
              </p>
            ) : null}
          </div>
        </div>
      </div>

      <p className="lp-sr" aria-live="polite">{said}</p>
      <div className="lp-hd-scenes" role="group" aria-label="Try it yourself">
        {SCENES.map((each, index) => (
          <button
            key={each.asked + each.at}
            type="button"
            className="lp-hd-scene"
            aria-pressed={index === scene}
            onClick={() => choose(index)}
          >
            <span className="lp-hd-scene-at">Ch. {NUMBER[each.at]}</span>
            {each.asked}
          </button>
        ))}
        <button
          type="button"
          className="lp-hd-pause"
          aria-pressed={held}
          aria-label="Pause the example"
          onClick={() => setHeld((was) => !was)}
        >
          <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false">
            {held ? <path d="M5 3.5v9l7.5-4.5z" /> : <path d="M5 3.5h2v9H5zM9.5 3.5h2v9h-2z" />}
          </svg>
        </button>
      </div>
    </div>
  );
}
