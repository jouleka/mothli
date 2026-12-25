import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { sampleAt, type SampleScene } from "../companion/sample";
import { RecapAudio } from "../reader/RecapAudio";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { PersonAvatar } from "../ui/PersonAvatar";
import { ThemeSwitch } from "./SiteHeader";
import "./sample.css";

const tabs = ["Ask", "Connections", "Three weeks later"] as const;
type Tab = (typeof tabs)[number];
const numeral = (chapter: number) => chapter === 3 ? "III" : chapter === 5 ? "V" : "VI";

function Scene({ scene, close }: { scene: SampleScene; close(): void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  const [before, after] = scene.text.split(scene.highlight);
  return <dialog ref={dialog} className="sample-scene" aria-labelledby="sample-scene-title"
    onCancel={event => { event.preventDefault(); close(); }}>
    <header>
      <h2 className="m-kicker" id="sample-scene-title">Chapter {numeral(scene.chapter)}</h2>
      <button className="sample-text" onClick={close}><Icon name="arrowLeft" /> Back to my place</button>
    </header>
    <blockquote>{before}<mark>{scene.highlight}</mark>{after}</blockquote>
  </dialog>;
}

export default function SampleReader() {
  const [chapter, bookmark] = useState<3 | 6>(3);
  const [tab, select] = useState<Tab>("Ask");
  const [who, visit] = useState("");
  const [question, ask] = useState<number | null>(null);
  const [scene, open] = useState<SampleScene | null>(null);
  const [full, expand] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const reveal = useRef(false);
  const name = useRef<HTMLButtonElement>(null);
  const book = sampleAt(chapter);
  const person = book.people.find(p => p.name === who) ?? book.people[0];
  const [before, after] = book.page.split(book.name);
  const answer = question !== null ? book.questions[question] : null;
  const paragraphs = full ? book.full : [book.quick];

  useEffect(() => { document.title = "Pride and Prejudice · Mothli sample"; }, []);
  // Measure the *new* panel. A short answer may have just become a long
  // card. Keep the switches in reach when the two leaves stack on a phone.
  useLayoutEffect(() => {
    if (!reveal.current) return;
    reveal.current = false;
    const node = panel.current!;
    node.focus({ preventScroll: true });
    if (node.getBoundingClientRect().top < 0 || node.getBoundingClientRect().bottom > window.innerHeight)
      node.scrollIntoView?.({ block: "start" });
  });
  function show(next: Tab, target = "") {
    select(next);
    visit(target);
    if (next === "Ask") ask(null);
    reveal.current = next !== tab || target !== who || (next === "Ask" && question !== null);
  }
  function move(to: 3 | 6) {
    bookmark(to);
    if (chapter !== to) {
      visit("");
      // The refusal points to a question whose answer now changes.
      if (question === book.questions.length - 1) ask(0);
    }
  }
  function resume() {
    select("Ask");
    ask(null);
    expand(false);
    visit("");
    reveal.current = false;
    name.current?.focus({ preventScroll: true });
    name.current?.scrollIntoView?.({ block: "center" });
  }
  function passage(item: SampleScene) {
    return <button className="sample-proof" onClick={() => open(item)}>
      <span className="sample-quote">{item.highlight}</span>
      <span><Icon name="book" size={16} /> Open scene · Chapter {numeral(item.chapter)} →</span>
    </button>;
  }

  return <main className="sample">
    <header className="sample-bar">
      <a href="/"><Icon name="arrowLeft" /> Mothli</a>
      <span>Sample book · Prepared answers</span>
      <ThemeSwitch />
    </header>
    <div className="sample-spread">
      <section className="sample-page" aria-labelledby="sample-title">
        <h1 id="sample-title">Pride and Prejudice</h1>
        <p className="m-kicker">Jane Austen</p>
        <img src="/illustrations/austen-798.avif" width="798" height="532" alt="" />
        <div className="sample-stops" role="group" aria-label="Move your bookmark">
          {([3, 6] as const).map(n => <button className="sample-stop" key={n}
            aria-pressed={chapter === n} onClick={() => move(n)}>
            <Icon name="bookmark" size={16} /> Chapter {numeral(n)}
          </button>)}
        </div>
        <p className="sample-setting">{chapter === 3 ? "Mrs. Bennet, home from the ball" : "Elizabeth, at Sir William’s"}</p>
        <p className="sample-prose">
          {before}<button ref={name} className="sample-name"
            onClick={() => show("Connections", book.name)}>{book.name}</button>{after}
        </p>
        <p className="sample-hint m-hand">Forgotten someone? Tap his name.</p>
      </section>
      <section className="sample-leaf" aria-label="Mothli">
        <div className="sample-nav" role="group" aria-label="Explore the sample">
          {tabs.map(t => <button key={t} className="sample-tab" aria-pressed={t === tab}
            onClick={() => show(t)}>{t}</button>)}
        </div>
        <div className="sample-detail" ref={panel} tabIndex={-1} aria-live="polite">
          {tab === "Ask" && <>
            <div className="sample-intro">
              <Moth mood="curious" size={44} />
              <h2>{answer ? answer.question : "Ask me about the story."}</h2>
            </div>
            {answer ? <>
              <p className="m-hand">{answer.answer}</p>
              {answer.scene ? passage(answer.scene) : <button className="sample-text"
                onClick={() => { reveal.current = true; move(chapter === 3 ? 6 : 3); }}>Move bookmark to Chapter {chapter === 3 ? "VI" : "III"} →</button>}
            </> : <p className="m-hand">I stop at Chapter {numeral(chapter)} with you. Move your bookmark and see what changes.</p>}
            <div className="sample-questions">
              {book.questions.map((q, i) => <button key={q.question} className="sample-question"
                aria-pressed={question === i} onClick={() => { reveal.current = question !== i; ask(i); }}>{q.question}<Icon name="arrowRight" /></button>)}
            </div>
          </>}
          {tab === "Connections" && <>
            <div className="sample-intro">
              <PersonAvatar name={person.name} id={person.name} size={50} />
              <h2>{person.name}</h2>
            </div>
            <p className="m-hand">{person.note}</p>
            {passage(person.scene)}
            <div className="sample-branches" key={person.name}>
              {person.links.map(link => <button className="sample-link" key={link.name} onClick={() => show(tab, link.name)}>
                <PersonAvatar name={link.name} id={link.name} size={36} />
                <span>{link.name}<small>{link.relation}</small></span>
              </button>)}
            </div>
          </>}
          {tab === "Three weeks later" && <>
            <div className="sample-intro"><Moth size={44} mood="happy" /><h2>Welcome back.</h2></div>
            <div className="sample-switch">
              <button className="sample-text" aria-pressed={!full} onClick={() => expand(false)}>Quick reminder</button>
              <button className="sample-text" aria-pressed={full} onClick={() => expand(true)}>Full recap</button>
            </div>
            <RecapAudio text={paragraphs.join("\n\n")} lang="en" />
            {paragraphs.map(line => <p key={line} className="sample-recap">{line}</p>)}
            <h3 className="m-kicker">Who’s who</h3>
            <div className="sample-cast">
              {book.people.map(p => <button className="sample-text" key={p.name} onClick={() => show("Connections", p.name)}>
                <PersonAvatar name={p.name} id={p.name} size={28} /> {p.name}
              </button>)}
            </div>
            <button className="sample-text" onClick={resume}>Continue reading <Icon name="arrowRight" /></button>
          </>}
        </div>
      </section>
    </div>
    <footer className="sample-bar">
      <button className="sample-text" onClick={() => { bookmark(3); resume(); }}>Start over</button>
      <span>Reading is free. So is a first look at Mothli in one book.</span>
      <a href="/library/pride-and-prejudice">Read this classic</a>
      <a href="/#welcome-title">Read my own book <Icon name="arrowRight" /></a>
    </footer>
    {scene && <Scene scene={scene} close={() => open(null)} />}
  </main>;
}
