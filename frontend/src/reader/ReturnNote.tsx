import { useEffect, useRef, useState } from "react";
import { api, type EntityId, type ReadAnchor } from "../api";
import { reminderFull, reminderQuick, type Reminder, type ReturnMoment } from "../companion/reminder";
import { Sheet } from "../series/Sheet";
import { RefresherDoor } from "../series/Refresher";
import { Icon } from "../ui/Icon";
import { PersonAvatar } from "../ui/PersonAvatar";
import { RecapAudio } from "./RecapAudio";
import "./return-note.css";

const pages = { quick: "Quick reminder", story: "Full recap", people: "Who’s who", scene: "Last scene" };
type Page = keyof typeof pages;
const invitation = {
  scene: "A glance at the last scene?",
  quick: "Shall we pick up the thread?",
  story: "A little reminder of the story and who’s who?",
  rediscover: "Let’s find our way back into the story.",
};

export function ReturnNote({ moment, chapter, open, dismiss }: {
  moment: ReturnMoment; chapter: string; open(): void; dismiss(): void;
}) {
  return <section className="mc-bubble welcome-back return-note" aria-label="Welcome back">
    <button className="mc-close" type="button" aria-label="Dismiss welcome back" onClick={dismiss}><Icon name="close" size={16} /></button>
    <h2>Welcome back{chapter ? <small>{chapter}</small> : null}</h2>
    <p>{invitation[moment]}</p>
    <div className="mc-actions">
      <button className="mc-primary" type="button" onClick={open}>Catch me up</button>
      <button className="mc-quiet" type="button" onClick={dismiss}>Keep reading</button>
    </div>
  </section>;
}

export function ReturnSheet({ bookId, title, place, moment, close, person, history, sequel }: {
  bookId: string; title: string;
  place: ReadAnchor | { bookmark: number; position_epoch: number };
  moment: ReturnMoment; close(): void; person(id: EntityId, through: number): void;
  history(through: number): void; sequel: boolean;
}) {
  const [data, setData] = useState<Reminder | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [page, setPage] = useState<Page>(moment === "scene" ? "scene" : "quick");
  const [from, setFrom] = useState<"quick" | "story" | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [previous, setPrevious] = useState(false);
  const tab = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const timeout = window.setTimeout(() => {
      controller.abort();
      setFailed(true);
    }, 12_000);
    Promise.resolve().then(() => signal.aborted ? null : api.reminder(bookId, place, signal)).then(value => {
      clearTimeout(timeout);
      if (!value) return;
      if (signal.aborted) return;
      if (!value.recent && !value.chapters.length && value.people.length) setPage("people");
      else if (moment === "scene" && !value.recent) setPage("quick");
      else if (moment === "rediscover" && reminderFull(value)) setPage("story");
      setData(value);
    }, () => {
      clearTimeout(timeout);
      if (!signal.aborted) setFailed(true);
    });
    return () => { clearTimeout(timeout); controller.abort(); };
  }, [bookId, place, moment, retry]);

  const recent = data?.recent;
  const scene = recent?.scene;
  const last = data?.chapters.at(-1);
  const quick = data?.quick === undefined ? last?.text : data.quick;
  const audio = !data ? "" : page === "story" ? reminderFull(data) : page === "quick" ? reminderQuick(data)
    : page === "scene" && scene ? (expanded ? scene.before + scene.name + scene.after : scene.name) : "";
  const change = (next: Page) => {
    setFrom(null);
    setPage(next);
    setExpanded(false);
    const sheet = tab.current?.closest(".series-sheet");
    if (sheet) sheet.scrollTop = 0;
    tab.current?.querySelector<HTMLButtonElement>(`[data-page="${next}"]`)?.focus({ preventScroll: true });
  };
  return <Sheet title="Where we left off" className="return-sheet" onClose={close}>
    <p className="return-title">{title}</p>
    {failed ? <div role="status">I couldn’t check your place. Your book is still here.{" "}
      <button className="series-link" type="button" onClick={() => { setFailed(false); setRetry(n => n + 1); }}>Try again</button></div>
      : !data ? <p role="status">Finding your place…</p>
      : <>
        <div className="return-tabs" role="group" aria-label="Reminder" ref={tab}>
          {(Object.keys(pages) as Page[]).map(key => <button key={key} type="button" data-page={key}
            aria-pressed={page === key} onClick={() => change(key)}>{pages[key]}</button>)}
        </div>
        <section className="return-body" aria-label={pages[page]} key={page}>
          <div className="return-meta">
            {audio && !previous && <RecapAudio text={audio} lang={data.language} />}
            {data.partial && <small>Some pages or notes are missing.</small>}
          </div>
          {(page === "story" || page === "quick") && recent && <button className="return-quote" type="button" onClick={() => { change("scene"); setFrom(page); }}>
              <span>From chapter {recent.chapter}</span>{recent.scene.name}<strong>Open scene →</strong>
            </button>}
          {page === "quick" && <>
            {quick && last && <div><h3>Chapter {last.chapter}</h3><p>{quick}</p>
              {last.unremembered && <small>Recovered recap · Cast incomplete</small>}</div>}
            {!quick && !recent && <p>No recap here yet. Try Story so far for earlier chapters.</p>}
            {!!data.people.length && <div className="return-names">{data.people.slice(0, 3).map(p =>
              <button type="button" key={p.entity_id} onClick={() => person(p.entity_id, data.as_of_chapter)}>
                <PersonAvatar id={p.entity_id} name={p.name} size={28} />{p.name}
              </button>)}</div>}
          </>}
          {page === "story" && <>
            {!data.chapters.length && <p>No complete chapter to recap here yet.</p>}
            {data.chapters.map(ch => <div key={ch.atom}><h3>Chapter {ch.chapter}</h3>
              <p>{ch.text || "I’m missing this chapter. Check Story so far for recovery options."}</p>
              {ch.unremembered && ch.text && <small>Recovered recap · Cast incomplete</small>}
            </div>)}
          </>}
          {page === "people" && (!data.people.length ? <p>I don’t have anyone to introduce from these pages yet.</p> :
            <ul className="refresher-people">{data.people.map(p => <li key={p.entity_id}>
              <PersonAvatar id={p.entity_id} name={p.name} size={38} />
              <div><button type="button" className="series-link" onClick={() => person(p.entity_id, data.as_of_chapter)}>
                {p.name} <Icon name="arrowRight" size={15} /></button><p>{p.text}</p></div>
            </li>)}</ul>)}
          {page === "scene" && (scene ? <>
            {from && <button className="series-link" type="button" onClick={() => change(from)}>← Back to {pages[from].toLowerCase()}</button>}
            <h3>From chapter {recent.chapter}</h3>
            <p className="return-passage">{expanded && scene.before}<mark>{scene.name}</mark>{expanded && scene.after}</p>
            {(scene.before || scene.after) && <button type="button" className="series-link" aria-expanded={expanded}
              onClick={() => setExpanded(!expanded)}>{expanded ? "Just the passage" : "Read around this passage"}</button>}
          </> : <p>There’s no confirmed passage before this page yet.</p>)}
          {(page === "story" || data.partial) && data.as_of_chapter > 0 && <button className="series-link" type="button"
            onClick={() => history(data.as_of_chapter)}>Story so far · All chapters →</button>}
        </section>
        {sequel && <RefresherDoor bookId={bookId} onChange={setPrevious} />}
      </>}
    <div className="return-done"><button type="button" className="ui-button ui-button--primary" onClick={close}>Continue reading</button></div>
  </Sheet>;
}
