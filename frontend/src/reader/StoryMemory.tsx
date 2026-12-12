import { LastScene, type SceneLookup } from "./LastScene";
/** Mothli's memory, made visible: the people you've met and the story so far. Everything here is
 * served by bookmark-clamped routes (graph, character, notes, catch-me-up), so nothing past the
 * reader's frontier can appear. Read-only; asking about something hands off to the conversation. */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ChapterNote, type Character, type EntityId, type GraphNode } from "../api";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";

const TONES = ["wing", "moss", "dusk", "rose", "sky"] as const;
/** A person's colour, always the same for them. Ids are numbers locally and UUIDs in hosted mode. */
export function toneFor(id: EntityId) {
  let value = 0;
  if (typeof id === "number") value = id;
  else for (const char of id) value = (value * 31 + char.charCodeAt(0)) % 1000003;
  return TONES[Math.abs(value * 7 + 3) % TONES.length];
}
/** Local ids count up in the order people were met, so they break a tie; hosted ids do not, and
 * the server's own order stands. */
const byId = (a: EntityId, b: EntityId) => (typeof a === "number" && typeof b === "number" ? a - b : 0);
function initials(name: string) {
  const parts = name.replace(/[^\p{L}\s'-]/gu, "").trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
/** The chapter's name as the reader sees it everywhere ("Chapter 2"), from its piece's ordinal:
 * the book's own chapter number (chapterPlace), never the piece's place in the file. */
export type ChapterName = (ordinal: number) => string | null;
const plainChapter: ChapterName = (ordinal) => `Chapter ${ordinal}`;
/** A title that already names its chapter ("CHAPTER II. The Pool of Tears") loses that part, so
 * the card shows one chapter number, ours, and the title's own words. */
const NAMED_CHAPTER = /^\s*(?:chapter|chap\.|ch\.)\s+(?:[0-9]+|[ivxlcdm]+)(?=[\s.:\u2014\u2013-]|$)[\s.:\u2014\u2013-]*/i;
export function titleWords(title: string) {
  const rest = title.replace(NAMED_CHAPTER, "").trim();
  return rest || title.trim();
}
export function shortName(name: string) {
  return name.split(/\s+/)[0] ?? name;
}

export function PersonAvatar({ id, name, size = 40 }: { id: EntityId; name: string; size?: number }) {
  return (
    <span
      className={`memory-avatar memory-avatar--${toneFor(id)}`}
      style={{ width: size, height: size, fontSize: size * 0.38 }}
      aria-hidden="true"
    >
      {initials(name)}
    </span>
  );
}

const TIE_GROUPS: { key: string; label: string }[] = [
  { key: "family", label: "Family" },
  { key: "love", label: "Close to their heart" },
  { key: "ally", label: "Allies and friends" },
  { key: "friend", label: "Allies and friends" },
  { key: "conflict", label: "Tension" },
  { key: "rival", label: "Tension" },
  { key: "other", label: "Also connected" },
];
function groupLabel(relType: string) {
  return TIE_GROUPS.find((group) => group.key === relType)?.label ?? "Also connected";
}

function MemoryState({ mood, children, view }: {
  mood: "thinking" | "sleepy" | "curious";
  children: React.ReactNode;
  view?: "cast" | "story";
}) {
  return (
    <div className="memory-state">
      {view ? (
        <>
          <img className="lp-plate" alt="" src={view === "cast" ? "/illustrations/austen-798.avif" : "/illustrations/guides.webp"} />
          <h3>{view === "cast" ? "Who’s who" : "Your chapter notes"}</h3>
        </>
      ) : <Moth mood={mood} size={64} />}
      <p className="lp-voice">{children}</p>
    </div>
  );
}

function MemorySearch({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="memory-search">
      <Icon name="search" size={17} />
      <span className="sr-only">{label}</span>
      <input type="search" value={value} onChange={(event) => onChange(event.currentTarget.value)} placeholder={label} />
    </label>
  );
}

/** Said whenever the reader has finished chapters the notes do not reach yet, whatever the
 * reason (still being written, waiting for the next day, a chapter that keeps failing): one line,
 * the same every time. It says nothing the screen does not already show (how far the notes go
 * against how far the reader is), so it tells no reader anything about another (ADR 0044
 * section 4), and it names no limit, cost or wait. */
export const CATCHING_UP = "I’m still catching up on what you’ve read. It’ll fill in here as I go.";
/** A chapter Mothli could not make notes on (hosted story memory keeps it and reads on). */
const UNREMEMBERED ="This chapter slipped past me, so I couldn’t make notes on it. You can still ask me about it whenever you like.";

/** Whether the notes shown stop short of the chapters the reader has finished. ``place`` is the
 * reader's chapter counter (the read map's finished chapters, past which the server never shows
 * anything); ``asOf`` is how far the notes it sent reach. Unknown either way: not behind. (Every
 * book answers the cast and the story, empty before the first finished chapter, so a refusal of
 * either is a failure like any other.) */
function isBehind(asOf: number | null, place: number | undefined) {
  return asOf != null && place != null && asOf < place;
}

export function PeoplePanel({
  bookId,
  bookmark,
  place,
  refresh = 0,
  focusId,
  onAsk,
  sceneLookup,
  chapterName = plainChapter,
}: {
  chapterName?: ChapterName;
  bookId: string;
  bookmark: number;
  /** The reader's chapter counter: how many chapters they have finished. */
  place?: number;
  /** Changes when more of the book has been extracted: fetch again, keeping what is shown. */
  refresh?: number;
  focusId?: EntityId | null;
  onAsk: (name: string) => void;
  sceneLookup?: SceneLookup;
}) {
  const [people, setPeople] = useState<GraphNode[] | null>(null);
  const [asOf, setAsOf] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<EntityId | null>(focusId ?? null);
  const [detail, setDetail] = useState<Character | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const behind = isBehind(asOf, place);

  useEffect(() => setSelected(focusId ?? null), [focusId]);
  const shownFor = useRef("");
  useEffect(() => {
    let live = true;
    if (shownFor.current !== `${bookId}:${bookmark}`) setPeople(null);
    shownFor.current = `${bookId}:${bookmark}`;
    setFailed(false);
    api
      .graph(bookId, bookmark)
      .then((graph) => {
        if (live && graph.as_of_chapter <= bookmark) {
          setPeople(graph.characters.filter((node) => node.revealed_at <= bookmark && (node.type === "character" || !node.type)));
          setAsOf(graph.as_of_chapter);
        }
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, refresh]);
  useEffect(() => {
    if (selected == null) return;
    let live = true;
    setDetail(null);
    setDetailFailed(false);
    api
      .character(bookId, selected, bookmark)
      .then((value) => live && value.as_of_chapter <= bookmark && setDetail(value))
      .catch(() => live && setDetailFailed(true));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, selected]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const list = [...(people ?? [])].sort((a, b) => a.revealed_at - b.revealed_at || byId(a.entity_id, b.entity_id));
    if (!needle) return list;
    return list.filter((person) =>
      [person.canonical_name, ...(person.aliases ?? [])].some((name) => name.toLowerCase().includes(needle)),
    );
  }, [people, query]);

  if (selected != null) {
    const base = people?.find((person) => person.entity_id === selected);
    const name = detail?.name ?? base?.canonical_name ?? "";
    const groups = new Map<string, Character["ties"]>();
    for (const tie of detail?.ties ?? []) {
      const label = groupLabel(tie.rel_type);
      groups.set(label, [...(groups.get(label) ?? []), tie]);
    }
    return (
      <div className="memory-pane memory-person">
        <button type="button" className="memory-back" onClick={() => setSelected(null)}>
          <Icon name="arrowLeft" size={15} />
          Everyone
        </button>
        {detailFailed ? (
          <MemoryState mood="sleepy">I couldn’t open this person’s page. Try again in a moment.</MemoryState>
        ) : !detail ? (
          <MemoryState mood="thinking">Remembering…</MemoryState>
        ) : (
          <>
            <header className="memory-person-head">
              <PersonAvatar id={detail.entity_id} name={name} size={64} />
              <div>
                <h3 className="lp-voice">{name}</h3>
                {detail.aliases.length > 0 && <p className="memory-aliases">Also called {detail.aliases.slice(0, 4).join(", ")}</p>}
                <p className="memory-met">You met them in {(chapterName(detail.first_seen) ?? `chapter ${detail.first_seen}`).toLowerCase()}</p>
              </div>
            </header>
            <button type="button" className="lp-lamp-button memory-ask" onClick={() => onAsk(name)}>
              <Moth mood="curious" size={22} glow={false} />
              Ask Mothli about {shortName(name)}
            </button>
            {sceneLookup && <LastScene key={sceneLookup.scope + selected} person={selected} lookup={sceneLookup} />}
            {groups.size === 0 ? (
              <p className="memory-empty-line">No connections yet. They may matter more later.</p>
            ) : (
              [...groups.entries()].map(([label, ties]) => (
                <section className="memory-ties" key={label} aria-label={label}>
                  <h4>{label}</h4>
                  <ul>
                    {ties.map((tie) => (
                      <li key={`${tie.entity_id}-${tie.label}`}>
                        <button type="button" onClick={() => setSelected(tie.entity_id)}>
                          <PersonAvatar id={tie.entity_id} name={tie.name} size={30} />
                          <span>
                            <strong>{tie.name}</strong>
                            <small>{tie.label}</small>
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              ))
            )}
          </>
        )}
      </div>
    );
  }

  if (failed) return <MemoryState mood="sleepy">I couldn’t gather the cast right now. Try again in a moment.</MemoryState>;
  if (!people) return <MemoryState mood="thinking">Gathering everyone you’ve met…</MemoryState>;
  if (!people.length)
    return <MemoryState mood="curious" view="cast">{behind ? CATCHING_UP : "No one yet. Keep reading and I’ll keep track of who’s who."}</MemoryState>;

  return (
    <div className="memory-pane">
      <MemorySearch label="Find a person" value={query} onChange={setQuery} />
      {behind && <p className="memory-intro" role="status">{CATCHING_UP}</p>}
      <p className="memory-collection-count">
        <strong>{people.length}</strong> {people.length === 1 ? "person" : "people"} in your cast
      </p>
      <ul className="memory-people memory-collection" aria-label="People you’ve met">
        {filtered.map((person) => (
          <li key={person.entity_id}>
            <button type="button" onClick={() => setSelected(person.entity_id)}>
              {person.revealed_at >= bookmark && <span className="memory-new">New</span>}
              <PersonAvatar id={person.entity_id} name={person.canonical_name} size={44} />
              <strong>{person.canonical_name}</strong>
              <small>{chapterName(person.revealed_at) ?? `Chapter ${person.revealed_at}`}</small>
            </button>
          </li>
        ))}
        {filtered.length === 0 && <li className="memory-empty-line">Nobody by that name yet.</li>}
      </ul>
    </div>
  );
}

export function StoryPanel({
  bookId,
  bookmark,
  place,
  refresh = 0,
  onOpenPerson,
  onAskChapter,
  through,
  chapterName = plainChapter,
}: {
  chapterName?: ChapterName;
  bookId: string;
  bookmark: number;
  /** The reader's chapter counter: how many chapters they have finished. */
  place?: number;
  /** Changes when more of the book has been extracted: fetch again, keeping what is shown. */
  refresh?: number;
  through?: string;
  onOpenPerson: (id: EntityId) => void;
  onAskChapter: (title: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [chapters, setChapters] = useState<ChapterNote[] | null>(null);
  const [asOf, setAsOf] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const behind = isBehind(asOf, place);

  const shownFor = useRef("");
  useEffect(() => {
    let live = true;
    if (shownFor.current !== `${bookId}:${bookmark}`) setChapters(null);
    shownFor.current = `${bookId}:${bookmark}`;
    setFailed(false);
    api
      .notes(bookId, bookmark)
      .then((notes) => {
        if (live && notes.as_of_chapter <= bookmark) {
          setChapters([...notes.chapters].filter((chapter) => chapter.revealed_at <= bookmark).reverse());
          setAsOf(notes.as_of_chapter);
        }
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, refresh]);

  if (failed) return <MemoryState mood="sleepy">I couldn’t open my notes right now. Try again in a moment.</MemoryState>;
  if (!chapters) return <MemoryState mood="thinking">Flipping back through my notes…</MemoryState>;
  if (!chapters.length)
    return <MemoryState mood="curious" view="story">{behind ? CATCHING_UP : "Finish your first chapter and I’ll start keeping notes for you here."}</MemoryState>;

  const needle = query.trim().toLowerCase();
  const results = needle ? chapters.filter((chapter) =>
    [chapterName(chapter.revealed_at), chapter.title, chapter.summary, ...chapter.events,
      ...chapter.new_characters.map((person) => person.name)]
      .some((line) => line?.toLowerCase().includes(needle))
  ) : chapters;

  return (
    <div className="memory-pane">
      {chapters.length > 1 && <MemorySearch label="Search chapter notes" value={query} onChange={setQuery} />}
      <p className="memory-collection-count" role="status">
        {needle ? `${results.length} matching ${results.length === 1 ? "chapter" : "chapters"}` :
          through && !behind ? `Through ${through}` : "Latest chapter first"}
      </p>
      {behind && <p className="memory-intro" role="status">{CATCHING_UP}</p>}
      <ol className="memory-timeline" aria-label="The story so far">
        {results.map((chapter) => {
          const latest = chapter === chapters[0];
          const expanded = open === chapter.chapter_key;
          const expandable = chapter.events.length > 0 || chapter.new_characters.length > 4 || chapter.summary.length > 150;
          const name = chapterName(chapter.revealed_at);
          const title = chapter.title ? titleWords(chapter.title) : name ?? `Chapter ${chapter.revealed_at}`;
          return (
            <li key={chapter.chapter_key} className={latest ? "is-latest" : undefined}>
              <article>
                <header className="memory-chapter-head">
                  {name && title !== name && <span className="memory-chapter-number">{name}{latest && " · latest"}</span>}
                  <h3>{title}</h3>
                </header>
                {chapter.unremembered ? (
                  <p className="lp-voice">{UNREMEMBERED}</p>
                ) : (
                  <p className={expandable && !expanded ? "is-clamped" : undefined}>{chapter.summary}</p>
                )}
                {expanded && chapter.events.length > 0 && (
                  <ul className="memory-events">
                    {chapter.events.map((event) => (
                      <li key={event}>{event}</li>
                    ))}
                  </ul>
                )}
                {chapter.new_characters.length > 0 && (
                  <div className="memory-chips" aria-label="First appearances">
                    {chapter.new_characters.slice(0, expanded ? undefined : 4).map((person) => (
                      <button type="button" key={person.entity_id} onClick={() => onOpenPerson(person.entity_id)}>
                        <PersonAvatar id={person.entity_id} name={person.name} size={20} />
                        {person.name}
                      </button>
                    ))}
                  </div>
                )}
                <div className="memory-chapter-actions">
                  {expandable && (
                    <button type="button" onClick={() => setOpen(expanded ? null : chapter.chapter_key)} aria-expanded={expanded}>
                      {expanded ? "Show less" : "Show more"}
                    </button>
                  )}
                  <button type="button" className="memory-ask-inline" onClick={() => onAskChapter(chapter.title || name || `chapter ${chapter.revealed_at}`)}>
                    <Moth mood="curious" size={18} glow={false} />
                    Talk about this
                  </button>
                </div>
              </article>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
