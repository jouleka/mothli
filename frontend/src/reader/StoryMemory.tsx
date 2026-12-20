import { Connections, Margin } from "./Connections";
import { useAtlas } from "./atlasModel";
import { LastScene, type SceneChapter, type SceneList, type SceneLookup, type SceneTrail } from "./LastScene";
/** Mothli's memory, made visible: the people you've met and the story so far. Everything here is
 * served by bookmark-clamped routes (graph, character, notes, catch-me-up), so nothing past the
 * reader's frontier can appear. A missing chapter may offer a checked recap. Questions go to the conversation. */
import { useEffect, useMemo, useRef, useState } from "react";
import { EarlierNote, isBack } from "../series/Earlier";
import { RefresherDoor } from "../series/Refresher";
import { api, type ChapterNote, type Character, type CharacterScene, type EntityId, type StoryEntity } from "../api";
import { readerNames, searchEntities, STORY_KINDS } from "../companion/storySearch";
import { Icon, type IconName } from "../ui/Icon";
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

const KIND_ICON: Record<string, IconName> = { place: "pin", faction: "banner", object: "key" };
const isPerson = (type?: string | null) => !type || type === "character";
/** What to ask Mothli about a name: people as always, anything else by name. */
export function remindPrompt(name: string, type?: string | null) {
  return isPerson(type) ? `Remind me who ${name} is.` : `Remind me about ${name}.`;
}

/** A person's initials, or a place's, group's or thing's glyph in the same round. */
export function EntityAvatar({ id, name, type, size = 40 }: { id: EntityId; name: string; type?: string | null; size?: number }) {
  if (isPerson(type)) return <PersonAvatar id={id} name={name} size={size} />;
  return (
    <span className={`memory-avatar memory-avatar--${toneFor(id)}`} style={{ width: size, height: size }} aria-hidden="true">
      <Icon name={KIND_ICON[type ?? ""] ?? "pin"} size={Math.round(size * 0.5)} />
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

export function MemorySearch({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="memory-search">
      <Icon name="search" size={17} />
      <span className="sr-only">{label}</span>
      <input type="search" value={value} onChange={(event) => onChange(event.currentTarget.value)} placeholder={label} />
    </label>
  );
}

/** The only safe claim when offline or an older server hasn't sent a state. */
export const CATCHING_UP = "My notes don’t cover everything you’ve read yet.";

/** A missing chapter never hides earlier notes. Check only while this view needs it. */
function MemoryNotice({ bookId, through, reload, chapterName }: {
  bookId: string; through: number; reload: () => void; chapterName: ChapterName;
}) {
  const [work, setWork] = useState<{ status: string; message?: string }>();
  const [attempt, setAttempt] = useState(0);
  const refresh = useRef(reload);
  useEffect(() => { refresh.current = reload; }, [reload]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function check() {
      try {
        const next = await api.memoryStatus(bookId, controller.signal);
        if (controller.signal.aborted) return;
        setWork(next);
        if (next.ingest_progress > through) {
          refresh.current();
          return;
        }
        if (["queued", "running", "retrying", "paused"].includes(next.status))
          timer = setTimeout(check, next.status === "paused" ? 60000 : 15000);
      } catch {
        if (!controller.signal.aborted) setWork(undefined);
      }
    }
    void check();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [bookId, through, attempt]);
  const resume = async () => {
    setWork({ status: "asking", message: "Checking my notes…" });
    try {
      await api.retryIngest(bookId);
      setAttempt(n => n + 1);
    } catch {
      setWork({ status: "interrupted", message: "I couldn’t restart my notes just now." });
    }
  };
  const where = through > 0 && work?.message ? chapterName(through) : null;
  return (
    <span role="status" className="memory-intro memory-recovery">
      {where && `My notes reach ${where}. `}{work?.message ?? CATCHING_UP}
      {work?.status === "interrupted" && <button className="memory-back" type="button" onClick={resume}>Try again</button>}
    </span>
  );
}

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

const LOOKING = "Looking through your earlier pages…";
const NOT_CHECKED = "I couldn’t check your place. Try again.";
const named = (count: number) => (count === 1 ? "named once" : `named ${count} times`);
/** Latest first, as the list reads; a chapter's last mention before its first. */
const trailOf = (chapters: SceneChapter[]) => chapters.flatMap((chapter) => [...chapter.scenes].reverse());

/** Chapters of a name's appearances on the read pages, latest first, a page at a time. A row opens
 * its scene, and the scene page can step on through the list. A request no longer wanted is
 * stopped. Notes are shown only from chapters up to the bookmark. */
export function SceneChapters({ load, lookup, bookmark, empty, introduction }: {
  introduction?: (chapters: SceneChapter[], open: (chapter: SceneChapter) => void) => React.ReactNode;
  load: (signal: AbortSignal, before: number | null) => Promise<SceneList>;
  lookup: SceneLookup;
  bookmark: number;
  empty: string;
}) {
  const [chapters, setChapters] = useState<SceneChapter[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [status, setStatus] = useState(LOOKING);
  const request = useRef<AbortController | null>(null);
  const opening = useRef<AbortController | null>(null);

  const page = async (before: number | null): Promise<SceneList & { failed?: boolean }> => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setStatus(LOOKING);
    try {
      const found = await load(controller.signal, before);
      if (controller.signal.aborted) return { chapters: [], next: null };
      const shown = found.chapters.filter((chapter) => chapter.scenes.length > 0).map((chapter) =>
        chapter.events && chapter.atom > bookmark ? { ...chapter, events: [] } : chapter);
      setChapters((old) => (before == null ? shown : [...old, ...shown]));
      setNext(found.next);
      setStatus(before == null && !shown.length ? empty : "");
      return { chapters: shown, next: found.next };
    } catch {
      if (!controller.signal.aborted) setStatus(NOT_CHECKED);
      return { chapters: [], next: null, failed: true };
    }
  };
  // The scene page's "Earlier" past the end of what is loaded: the list's next page, here too.
  const more = (before: number | null): SceneTrail["more"] => before == null ? null : async () => {
    const found = await page(before);
    return { scenes: trailOf(found.chapters), more: more(found.failed ? before : found.next) };
  };
  useEffect(() => {
    void page(null);
    return () => {
      request.current?.abort();
      opening.current?.abort();
    };
  }, []); // once: each list is keyed by what it shows

  const open = async (chapter: SceneChapter) => {
    opening.current?.abort();
    const controller = new AbortController();
    opening.current = controller;
    const scenes = trailOf(chapters);
    try {
      const located = await lookup.locate!(chapter.scenes[0], controller.signal);
      if (!controller.signal.aborted) lookup.open(located, { scenes, at: scenes.indexOf(chapter.scenes[0]), more: more(next) });
    } catch {
      if (!controller.signal.aborted) setStatus(NOT_CHECKED);
    }
  };

  return (
    <>
      {introduction?.(chapters, open)}
      {chapters.length > 0 && (
        <ol className={`memory-scenes${chapters.some((chapter) => chapter.events) ? "" : " is-plain"}`}>
          {chapters.map((chapter) => {
            const noted = chapter.events?.[0];
            return (
              <li key={chapter.atom}>
                <button type="button" onClick={() => void open(chapter)}>
                  {chapter.events && <span className={`memory-mark${noted ? " is-noted" : ""}`} aria-hidden="true" />}
                  <span className="memory-scene-head">{chapter.label} · {named(chapter.mentions)}</span>
                  <span className="memory-scene-quote">{introduction && "…"}{chapter.scenes[0].quote}{introduction && "…"}</span>
                  {noted && <span className="memory-scene-note"><span className="sr-only">In my notes: </span>{noted}</span>}
                </button>
              </li>
            );
          })}
        </ol>
      )}
      {status && <p className="memory-scene-status" role="status">{status}</p>}
      {status === NOT_CHECKED && !chapters.length && next == null && (
        <button type="button" className="plain" onClick={() => void page(null)}>Try again</button>
      )}
      {status !== LOOKING && next != null && <button type="button" className="plain" onClick={() => void page(next)}>Show earlier</button>}
    </>
  );
}

type Met = { entity_id: EntityId; name: string };

/** "Earlier appearances": every chapter that names this entry on the read pages, or with
 * "Together with…" the pages that name it and one person the reader has met. */
function EncounterHistory({ entity, name, people, bookmark, lookup, onFirst }: {
  entity: EntityId; name: string; people: Met[]; bookmark: number; lookup: SceneLookup;
  onFirst: (scene: CharacterScene | null) => void;
}) {
  const [together, setTogether] = useState<Met | null>(null);
  const [picking, setPicking] = useState(false);
  const [query, setQuery] = useState("");
  const choices = (query.trim() ? searchEntities(people, query).map((match) => match.entity) : people).slice(0, 8);
  // Switching between the two lists, focus stays on the control that switches back.
  const switcher = useRef<HTMLButtonElement>(null);
  const switched = useRef(false);
  useEffect(() => {
    if (switched.current) switcher.current?.focus();
  }, [together]);
  const choose = (person: Met | null) => {
    switched.current = true;
    setTogether(person);
    setPicking(false);
    setQuery("");
  };
  return (
    <section className="memory-history" aria-label="Earlier appearances">
      {together ? (
        <>
          <p className="memory-history-title">Pages that name both {name} and {together.name}</p>
          <button type="button" className="plain" ref={switcher} onClick={() => choose(null)}>Back to all appearances</button>
        </>
      ) : people.length > 0 && (
        <button type="button" className="plain" ref={switcher} aria-expanded={picking} onClick={() => setPicking(!picking)}>Together with…</button>
      )}
      {picking && !together && (
        <div className="memory-together">
          <MemorySearch label="Find a person" value={query} onChange={setQuery} />
          <div className="memory-chips" role="group" aria-label="People you’ve met">
            {choices.map((person) => (
              <button type="button" key={person.entity_id} onClick={() => choose(person)}>
                <PersonAvatar id={person.entity_id} name={person.name} size={20} />
                {person.name}
              </button>
            ))}
          </div>
          {choices.length === 0 && <p className="memory-scene-status">Nobody by that name yet.</p>}
        </div>
      )}
      <SceneChapters
        key={together ? String(together.entity_id) : ""}
        lookup={lookup}
        bookmark={bookmark}
        empty={together ? "I couldn’t find a page you’ve read that names both." : "I couldn’t find a clear earlier mention on your read pages."}
        load={async (signal, before) => {
          const found = await lookup.history!(entity, signal, { together: together?.entity_id ?? null, before });
          if (!together && before == null && !signal.aborted) onFirst(found.first?.scene ?? null);
          return found;
        }}
      />
    </section>
  );
}

/** A name with no card: Mothli offers to look for it on the pages the reader has read. */
function ReadPages({ query, lookup, bookmark }: { query: string; lookup: SceneLookup; bookmark: number }) {
  const [asked, setAsked] = useState(false);
  const [matched, setMatched] = useState<string[]>([]);
  return (
    <div className="last-scene">
      <p className="memory-intro lp-voice">I don’t have a card for “{query}” yet.</p>
      {!asked ? (
        <button type="button" className="plain" onClick={() => setAsked(true)}>Look through the pages I’ve read</button>
      ) : (
        <section className="memory-history" aria-label="On pages you’ve read">
          {matched.length > 0 && <p className="memory-history-title">Mentions of “{matched.join(" ")}” on pages you’ve read</p>}
          <SceneChapters
            lookup={lookup}
            bookmark={bookmark}
            empty="I couldn’t find that name on the pages you’ve read."
            load={async (signal, before) => {
              const found = await lookup.mentions!(query.slice(0, 80), signal, { before });
              if (before == null && !signal.aborted) setMatched(found.matched);
              return found;
            }}
          />
        </section>
      )}
    </div>
  );
}

const CAST_BATCH = 24;
const KINDS = new Set<string>(STORY_KINDS.map((kind) => kind.type));
const byMet = (a: StoryEntity, b: StoryEntity) => a.first_seen - b.first_seen || byId(a.entity_id, b.entity_id);

export function PeoplePanel({
  bookId,
  bookmark,
  place,
  refresh = 0,
  focusId,
  initialConnections,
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
  initialConnections?: boolean;
  focusId?: EntityId | null;
  onAsk: (name: string, type?: string) => void;
  sceneLookup?: SceneLookup;
}) {
  const [revision, reload] = useState(0);
  const atlas = useAtlas(sceneLookup, refresh + revision);
  const [gaps, setGaps] = useState(false);
  const [connections, open] = useState<"map" | "edit" | null>(initialConnections ? "map" : null);
  useEffect(() => { if (initialConnections) open("map"); }, [initialConnections]);
  const direct = !!(initialConnections && connections && sceneLookup?.atlas);
  const [limit, setLimit] = useState(CAST_BATCH);
  const [entities, setEntities] = useState<StoryEntity[] | null>(null);
  const [asOf, setAsOf] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("character");
  const [selected, setSelected] = useState<EntityId | null>(focusId ?? null);
  const [detail, setDetail] = useState<Character | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const [first, setFirst] = useState<{ key: string; scene: CharacterScene } | null>(null);
  const through = direct ? atlas.atlas?.max_chapter : asOf;
  const notice = through != null && through < bookmark && isBehind(through, place)
    ? <MemoryNotice key={bookId} bookId={bookId} through={through} chapterName={chapterName} reload={() => reload(through + 1)} />
    : gaps ? <span role="status" className="memory-intro">I couldn’t make notes on every chapter. Some names may be missing.</span> : null;
  const firstOpening = useRef<AbortController | null>(null);
  useEffect(() => () => firstOpening.current?.abort(), [selected]);

  useEffect(() => setSelected(focusId ?? null), [focusId]);
  const shownFor = useRef("");
  useEffect(() => {
    let live = true;
    if (direct) return;
    if (shownFor.current !== `${bookId}:${bookmark}`) setEntities(null);
    shownFor.current = `${bookId}:${bookmark}`;
    setFailed(false);
    api
      .entities(bookId, bookmark)
      .then((found) => {
        if (live && found.as_of_chapter <= bookmark) {
          setEntities(found.entities.filter((entry) => entry.first_seen <= bookmark && KINDS.has(entry.type)));
          setAsOf(found.as_of_chapter);
          setGaps(!!found.gaps);
        }
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, refresh, revision, direct]);
  useEffect(() => {
    if (direct || selected == null) return;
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
  }, [bookId, bookmark, selected, direct, revision, refresh]);

  // A pending or failed private layer must not briefly resurface hidden aliases.
  const verified = !sceneLookup?.atlas || !!atlas.world;
  const sorted = useMemo(() => {
    if (direct) return [];
    const entries = [...(entities ?? [])].sort(byMet);
    if (atlas.world) return entries.map(atlas.world.searchable);
    return verified ? entries : entries.map(e => ({ ...e, aliases: [] }));
  }, [entities, direct, verified, atlas.world]);
  const kinds = STORY_KINDS.filter((item) => sorted.some((entry) => entry.type === item.type));
  const shownKind = kinds.find((item) => item.type === kind) ?? kinds[0];
  const others = kinds.some((item) => item.type !== "character");
  const matches = useMemo(() => query.trim() ? searchEntities(sorted, query) : [], [sorted, query]);
  const people = sorted.filter((entry) => isPerson(entry.type));

  if (connections && sceneLookup?.atlas) return <>{notice}<Connections
    key={JSON.stringify([sceneLookup.navigationScope ?? sceneLookup.scope, bookmark, selected])} current={atlas} lookup={sceneLookup} start={selected}
    chapterName={chapterName} editing={connections === "edit"} exit={() => open(null)} /></>;

  if (selected != null) {
    const mine = atlas.world?.personal(selected);
    const base = entities?.find((entry) => entry.entity_id === selected);
    const name = detail?.name ?? base?.name ?? "";
    const type = detail?.type ?? base?.type;
    const person = isPerson(type);
    const groups = new Map<string, Character["ties"]>();
    for (const tie of detail?.ties ?? []) {
      const correction = atlas.world?.personal(selected, tie.entity_id);
      if (!verified || correction?.hidden) continue;
      const label = groupLabel(tie.rel_type);
      groups.set(label, [...(groups.get(label) ?? []), tie]);
    }
    const related = person || !verified ? [] : (detail?.related ?? []).filter(item =>
      !atlas.world?.personal(selected, item.entity_id)?.hidden && people.some(entry => entry.entity_id === item.entity_id));
    const sceneKey = `${sceneLookup?.scope}|${selected}|${bookmark}`;
    const firstScene = first?.key === sceneKey ? first.scene : null;
    const met = (chapterName(detail?.first_seen ?? 0) ?? `chapter ${detail?.first_seen}`).toLowerCase();
    const metLine = isBack(sceneLookup?.earlier, selected) && !mine?.hidden ? `Back in ${met}` : person ? `You met them in ${met}` : `First came up in ${met}`;
    const openFirst = (scene: CharacterScene) => {
      if (!sceneLookup?.locate) return;
      firstOpening.current?.abort();
      const controller = firstOpening.current = new AbortController();
      sceneLookup.locate(scene, controller.signal)
        .then((located) => { if (!controller.signal.aborted) sceneLookup.open(located); }, () => {});
    };
    return (
      <div className="memory-pane memory-person">
        <button type="button" className="memory-back" onClick={() => setSelected(null)}>
          <Icon name="arrowLeft" size={15} />
          Everyone
        </button>
        {notice}
        {detailFailed ? (
          <MemoryState mood="sleepy">I couldn’t open this person’s page. Try again in a moment.</MemoryState>
        ) : !detail ? (
          <MemoryState mood="thinking">Remembering…</MemoryState>
        ) : (
          <>
            <header className="memory-person-head">
              <EntityAvatar id={detail.entity_id} name={name} type={type} size={64} />
              <div>
                <h3 className="lp-voice">{name}</h3>
                {verified && !mine?.hidden && detail.aliases.length > 0 && <p className="memory-aliases">Also called {detail.aliases.slice(0, 4).join(", ")}</p>}
                <p className="memory-met">
                  {firstScene ? <button type="button" onClick={() => openFirst(firstScene)}>{metLine}</button> : metLine}
                </p>
              </div>
            </header>
            <Margin mark={mine} />
            {sceneLookup?.atlas && <div className="ink-entry">
              <button onClick={() => open("map")}>Connections</button>
              <button onClick={() => open("edit")}>My take</button>
            </div>}
            {!mine?.hidden && person && atlas.world?.entities.get(selected)?.note && (
              <p className="memory-intro lp-voice">{atlas.world.entities.get(selected)?.note}</p>
            )}
            {verified && !mine?.hidden && !person && detail.note && <p className="memory-intro lp-voice">Last I noted: {detail.note}</p>}
            {verified && !mine?.hidden && <EarlierNote key={String(selected)} id={selected} earlier={sceneLookup?.earlier} exploring={sceneLookup?.exploring} full />}
            <button type="button" className="lp-lamp-button memory-ask" onClick={() => onAsk(name, type)}>
              <Moth mood="curious" size={22} glow={false} />
              Ask Mothli about {readerNames(sorted)(detail)}
            </button>
            {sceneLookup && (
              <LastScene key={sceneKey} person={selected} kind={type} lookup={sceneLookup}
                earlier={sceneLookup.history && sceneLookup.locate && (
                  <EncounterHistory entity={selected} name={name} bookmark={bookmark} lookup={sceneLookup}
                    people={people.filter((entry) => entry.entity_id !== selected)}
                    onFirst={(scene) => setFirst(scene && { key: sceneKey, scene })} />
                )} />
            )}
            {related.length > 0 && (
              <section className="memory-ties" aria-label="In my notes with">
                <h4>In my notes with</h4>
                <div className="memory-chips">
                  {related.map((item) => (
                    <button type="button" key={item.entity_id} onClick={() => setSelected(item.entity_id)}>
                      <PersonAvatar id={item.entity_id} name={item.name} size={20} />
                      {item.name}
                    </button>
                  ))}
                </div>
              </section>
            )}
            {groups.size === 0 ? (
              !verified ? <p className="memory-empty-line">{atlas.error ?? "Checking your connections…"}</p> :
                person && !notice && !isBack(sceneLookup?.earlier, selected) && <p className="memory-empty-line">No visible connections here.</p>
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
                            <small>{tie.label}{atlas.world?.personal(selected, tie.entity_id)?.incorrect && " · Marked incorrect"}{atlas.world?.personal(selected, tie.entity_id)?.description && " · My take: " + atlas.world.personal(selected, tie.entity_id)?.description}</small>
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
  if (!entities) return <MemoryState mood="thinking">Gathering everyone you’ve met…</MemoryState>;
  if (!entities.length)
    return <MemoryState mood="curious" view="cast">{notice ?? "No one yet. Keep reading and I’ll keep track of who’s who."}</MemoryState>;

  const typing = query.trim() !== "";
  const ofKind = sorted.filter((entry) => entry.type === shownKind.type);
  const rows = typing ? matches : ofKind.map((entity) => ({ entity, via: null }));
  const count = ofKind.length;
  const closest = typing && matches.length > 0 && matches.every((match) => match.how === "close" || match.how === "sounds");
  return (
    <div className="memory-pane">
      {sceneLookup?.atlas && <button className="ink-launch" onClick={() => open("map")}>
        <Moth size={32} mood="curious" glow={false} /> Connections <Icon name="arrowRight" size={18} />
      </button>}
      <MemorySearch label={others ? "Find a person, place or thing" : "Find a person"} value={query} onChange={text => { setQuery(text); setLimit(CAST_BATCH); }} />
      {others && (
        <div className="memory-chips memory-kinds" role="group" aria-label="Kinds in your cast">
          {kinds.map((item) => (
            <button type="button" key={item.type} aria-pressed={!typing && item === shownKind}
              onClick={() => { setKind(item.type); setQuery(""); setLimit(CAST_BATCH); }}>
              {item.chip}
            </button>
          ))}
        </div>
      )}
      {notice}
      {/* A search looks through every kind, so one kind's count would sit above the wrong list. */}
      {!(typing && others) && <p className="memory-collection-count">
        <strong>{count}</strong> {shownKind.type === "character"
          ? `${count === 1 ? "person" : "people"} in your cast`
          : `${count === 1 ? shownKind.one : shownKind.many} so far`}
      </p>}
      {closest && <p className="memory-intro">Closest names I know so far</p>}
      {typing && !rows.length && sceneLookup?.mentions && sceneLookup.locate ? (
        <ReadPages key={`${sceneLookup.scope}|${bookId}:${bookmark}|${query}`} query={query.trim()} lookup={sceneLookup} bookmark={bookmark} />
      ) : (
        <ul className="memory-people memory-collection"
          aria-label={typing && others ? "Names that match" : shownKind.type === "character" ? "People you’ve met" : `${shownKind.chip} so far`}>
          {rows.slice(0, limit).map(({ entity, via }) => (
            <li key={entity.entity_id}>
              <button type="button" onClick={() => setSelected(entity.entity_id)}>
                {entity.first_seen >= bookmark && <span className="memory-new">New</span>}
                <EntityAvatar id={entity.entity_id} name={entity.name} type={entity.type} size={44} />
                <strong>{entity.name}{atlas.world?.personal(entity.entity_id)?.nickname && " · “" + atlas.world.personal(entity.entity_id)?.nickname + "”"}</strong>
                <small>
                  {typing && !isPerson(entity.type) && (
                    <span className="sr-only">{STORY_KINDS.find((item) => item.type === entity.type)?.one}, </span>
                  )}
                  {chapterName(entity.first_seen) ?? `Chapter ${entity.first_seen}`}
                  {via && <> · also called “{via}”</>}
                </small>
              </button>
            </li>
          ))}
          {rows.length === 0 && <li className="memory-empty-line">Nobody by that name yet.</li>}
        </ul>
      )}
      {rows.length > limit && <button className="plain" onClick={() => setLimit(n => n + CAST_BATCH)}>
        More names · {rows.length - limit} left
      </button>}
    </div>
  );
}

function MakeRecap({ bookId, atom, refresh }: { bookId: string; atom: number; refresh: () => void }) {
  const [state, setState] = useState<"ready" | "sending" | "failed">("ready");
  async function request() {
    if (state === "sending") return;
    setState("sending");
    try {
      await api.retryIngest(bookId, atom);
      refresh();
    } catch {
      setState("failed");
    }
  }
  return <>
    <button type="button" disabled={state === "sending"} onClick={request}>
      {state === "sending" ? "Starting…" : "Make a recap"}
    </button>
    {state === "failed" && <span role="alert">I couldn’t start just now. Please try again.</span>}
  </>;
}

function recap(chapter: ChapterNote) {
  return chapter.unremembered
    ? chapter.recovery === "recovered" && chapter.recovered_summary
    : chapter.summary;
}

export function StoryPanel({
  bookId,
  bookmark,
  place,
  refresh = 0,
  onOpenPerson,
  onAskChapter,
  through,
  sequel = false,
  chapterName = plainChapter,
}: {
  /** There are earlier volumes: what to remember from them waits here too. */
  sequel?: boolean;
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
  // Keep the submitted button disabled until the refreshed notes arrive.
  const [loadedRevision, setLoadedRevision] = useState(0);
  const [revision, reload] = useState(0);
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
          setLoadedRevision(revision);
          setChapters([...notes.chapters].filter((chapter) => chapter.revealed_at <= bookmark).reverse());
          setAsOf(notes.as_of_chapter);
        }
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, refresh, revision]);

  useEffect(() => {
    if (failed || !chapters?.some(c => c.recovery === "waiting")) return;
    const timer = window.setTimeout(() => reload(n => n + 1), 12000);
    return () => window.clearTimeout(timer);
  }, [chapters, failed, bookId, bookmark]);

  const notice = behind && asOf != null && asOf < bookmark
    ? <MemoryNotice key={bookId} bookId={bookId} through={asOf} chapterName={chapterName} reload={() => reload(n => n + 1)} />
    : null;
  const door = sequel && <RefresherDoor bookId={bookId} />;
  if (failed) return <MemoryState mood="sleepy">I couldn’t open my notes right now. Try again in a moment.</MemoryState>;
  if (!chapters || shownFor.current !== `${bookId}:${bookmark}`) return <MemoryState mood="thinking">Flipping back through my notes…</MemoryState>;
  if (!chapters.length)
    return <>{door}<MemoryState mood="curious" view="story">{notice ?? "Finish your first chapter and I’ll start keeping notes for you here."}</MemoryState></>;

  const needle = query.trim().toLowerCase();
  const results = needle ? chapters.filter((chapter) =>
    [chapterName(chapter.revealed_at), chapter.title, recap(chapter) || "", ...chapter.events,
      ...chapter.new_characters.map((person) => person.name)]
      .some((line) => line?.toLowerCase().includes(needle))
  ) : chapters;

  return (
    <div className="memory-pane">
      {door}
      {chapters.length > 1 && <MemorySearch label="Search chapter notes" value={query} onChange={setQuery} />}
      <p className="memory-collection-count" role="status">
        {needle ? `${results.length} matching ${results.length === 1 ? "chapter" : "chapters"}` :
          through && !behind ? `Through ${through}` : "Latest chapter first"}
      </p>
      {notice}
      <ol className="memory-timeline" aria-label="The story so far">
        {results.map((chapter) => {
          const latest = chapter === chapters[0];
          const expanded = open === chapter.chapter_key;
          const summary = recap(chapter);
          const expandable = chapter.events.length > 0 || chapter.new_characters.length > 4 || (summary && summary.length > 150);
          const name = chapterName(chapter.revealed_at);
          const title = chapter.title ? titleWords(chapter.title) : name ?? `Chapter ${chapter.revealed_at}`;
          return (
            <li key={chapter.chapter_key} className={latest ? "is-latest" : undefined}>
              <article>
                <header className="memory-chapter-head">
                  {name && title !== name && <span className="memory-chapter-number">{name}{latest && " · latest"}</span>}
                  <h3>{title}</h3>
                </header>
                {chapter.unremembered && summary && <span className="memory-chapter-number" role="status">
                  Recap only · Cast may be incomplete
                </span>}
                {chapter.unremembered && !summary ? (
                  <p className="lp-voice" role="status">
                    {chapter.recovery === "waiting" ? "I’m rereading this chapter…"
                      : chapter.recovery === "available" ? "I missed this chapter. I can go back through it for you."
                      : UNREMEMBERED}
                  </p>
                ) : (
                  <p className={expandable && !expanded ? "is-clamped" : undefined}>{summary}</p>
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
                  {chapter.unremembered && chapter.recovery === "available" && (
                    <MakeRecap key={`${bookId}:${bookmark}:${loadedRevision}`} bookId={bookId}
                      atom={chapter.revealed_at} refresh={() => reload(n => n + 1)} />
                  )}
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
