import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Atlas, EntityId, PencilMark, StoryEntity } from "../api";
import { readerNames, searchEntities, STORY_KINDS } from "../companion/storySearch";
import { EarlierHistory, EarlierNote } from "../series/Earlier";
import { Icon } from "../ui/Icon";
import { Moth } from "../ui/Moth";
import { blank, failure, indexAtlas, type Branch, type World, type useAtlas } from "./atlasModel";
import type { SceneLookup } from "./LastScene";
import { EntityAvatar, MemorySearch, SceneChapters, type ChapterName } from "./StoryMemory";

const kindOf = (entity: StoryEntity) => STORY_KINDS.find(k => k.type === entity.type)?.one;
const marked = (mark?: PencilMark) => mark && (mark.note || mark.description || mark.nickname || mark.hidden || mark.incorrect);
const PAGE = 6;

export function Margin({ mark }: { mark?: PencilMark }) {
  if (!mark || !marked(mark)) return null;
  return <div className="ink-margin">
    <strong>My take{mark.incorrect && " · Marked incorrect"}{mark.hidden && " · Original hidden"}</strong>
    {mark.nickname && <p>“{mark.nickname}”</p>}
    {mark.description && <p>{mark.description}</p>}
    {mark.note && <p>{mark.note}</p>}
  </div>;
}

function Editor({ mark, draft, save, cancel, reload, remember: set, saved }: {
  draft: PencilMark;
  remember(draft: PencilMark): void; saved(): void;
  mark: PencilMark; save: (value: PencilMark) => Promise<void>; cancel(): void; reload(): void;
}) {
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (value: PencilMark) => {
    if (busy) return;
    setBusy(true);
    try { await save(value); if (mounted.current) saved(); }
    catch (reason) { setError(failure(reason)); setBusy(false); }
  };
  const pair = draft.together != null;
  // Escape closes the whole panel. It must not take words being written with it.
  const written = (["nickname", "description", "note"] as const).some(key => draft[key] !== mark[key]);
  return <form className="ink-editor" onSubmit={event => { event.preventDefault(); void submit(draft); }}
    onKeyDown={event => { if (event.key === "Escape" && written) event.stopPropagation(); }}>
    <fieldset disabled={busy}>
      <legend>My take</legend>
      <small>Private to this reading. Kept out of chat.</small>
      {!pair && <label>Nickname<input maxLength={80} value={draft.nickname}
        onChange={event => set({ ...draft, nickname: event.target.value })} /></label>}
      <label>{pair ? "Connection in my words" : "My reminder"}
        <input maxLength={300} value={draft.description} placeholder={pair ? "How I see them" : "What helps me remember"}
          onChange={event => set({ ...draft, description: event.target.value })} /></label>
      <label>Note or theory<textarea rows={3} maxLength={2000} placeholder="I wonder if…"
        value={draft.note} onChange={event => set({ ...draft, note: event.target.value })} /></label>
      <label><input type="checkbox" checked={draft.incorrect}
        onChange={event => set({ ...draft, incorrect: event.target.checked })} /> Mark Mothli’s {pair ? "connection" : "description"} incorrect</label>
      <label><input type="checkbox" checked={draft.hidden}
        onChange={event => set({ ...draft, hidden: event.target.checked })} /> Hide {pair ? "this connection" : "Mothli’s description and aliases"}</label>
      {error && <p role="alert">{error} <button type="button" onClick={reload}>Reload</button></p>}
      <div className="ink-bar">
        <button type="submit" className="ink-primary">{busy ? "Saving…" : "Save"}</button>
        <button type="button" onClick={cancel}>Cancel</button>
        {marked(mark) && <button type="button" onClick={() => void submit(blank(mark.entity_id, mark.together, mark.revision))}>
          Delete my edits</button>}
      </div>
    </fieldset>
  </form>;
}

function Finder({ world, omit, select }: { world: World; omit?: EntityId; select: (id: EntityId) => void }) {
  const [query, set] = useState("");
  const [limit, show] = useState(16);
  const [kind, filter] = useState("");
  const entries = [...world.entities.values()].filter(e => e.entity_id !== omit && (!kind || kind === e.type));
  const found = query.trim() ? searchEntities(entries.map(world.searchable), query).map(m => m.entity) : entries;
  return <>
    <MemorySearch value={query} onChange={s => { set(s); show(16); }} label="Find a name or nickname" />
    <div className="ink-bar">
      {STORY_KINDS.map(k => <button key={k.type} aria-pressed={kind === k.type}
        onClick={() => filter(kind === k.type ? "" : k.type)}>{k.chip}</button>)}
    </div>
    {!found.length && <p>No matches here.</p>}
    {found.slice(0, limit).map(e => <button className="ink-result" key={e.entity_id} onClick={() => select(e.entity_id)}>
      <EntityAvatar id={e.entity_id} name={e.name} type={e.type} size={32} />{e.name}
      <small>{world.personal(e.entity_id)?.nickname}</small>
    </button>)}
    {found.length > limit && <button onClick={() => show(limit + 24)}>More names</button>}
  </>;
}

// Measure the actual typeset labels, never guess their bounds from a name length.
// Only the six visible paths are drawn. Zoom, font changes and wrapping reflow them.
function Tree({ focus, branches, world, inspect, visit, list }: {
  focus: StoryEntity; branches: Branch[]; world: World; inspect(id: EntityId): void; visit(id: EntityId): void; list: boolean;
}) {
  const short = useMemo(() => readerNames([...world.entities.values()].map(world.searchable)), [world]);
  const root = useRef<HTMLDivElement>(null);
  const [paths, draw] = useState<string[]>([]);
  const [lit, light] = useState(-1);
  useLayoutEffect(() => {
    const tree = root.current!;
    if (list || !branches.length) return;
    const measure = () => {
      const box = tree.getBoundingClientRect();
      const [head, ...leaves] = Array.from(tree.querySelectorAll(".memory-avatar"), node => node.getBoundingClientRect());
      const x = head.left + head.width / 2 - box.left;
      const y = head.top + head.height / 2 - box.top;
      draw(leaves.map(leaf => {
        const a = leaf.left + leaf.width / 2 - box.left;
        const b = leaf.top + leaf.height / 2 - box.top;
        return x < 65 ? `M${x} ${y} V${b-26} Q${x} ${b} ${x+27} ${b} H${a}`
          : `M${x} ${y} C${x+(a-x)*.42} ${y} ${a+(x-a)*.45} ${b} ${a} ${b}`;
      }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(tree);
    for (const child of tree.children) if (child.tagName !== "svg") observer.observe(child);
    return () => observer.disconnect();
  }, [list, branches, focus]);
  return <div ref={root} className={list ? "ink-tree is-list" : "ink-tree"}>
    {!list && <svg aria-hidden="true" width="100%" height="100%">{paths.map((d, i) =>
      <path key={i} pathLength="1" d={d} className={lit === i ? "is-lit" : ""} />)}</svg>}
    <div className="ink-root">
      <div className="ink-seal">
        <EntityAvatar id={focus.entity_id} name={focus.name} type={focus.type} size={54} />
        <svg viewBox="0 0 90 90" aria-hidden="true">
          <path d="M45 5Q48 12 54 13Q76 19 77 44T51 78L45 85L39 78Q13 71 13 45T36 13Q42 12 45 5Z"/>
          <path d="M27 73Q4 57 10 33M63 73Q86 57 80 33"/>
          <path fill="currentColor" d="M12 62Q4 60 3 50Q10 52 12 62M9 45Q3 42 6 32Q11 36 9 45M78 62Q86 60 87 50Q80 52 78 62M81 45Q87 42 84 32Q79 36 81 45"/>
        </svg>
      </div>
      <h3>{focus.name}</h3>
    </div>
    {branches.map(({ entity: e, history, current, mark }, i) => {
      const incoming = current?.dst_entity === focus.entity_id;
      const words = mark?.description ? "Mine · " + mark.description : mark?.incorrect ? "Marked incorrect" :
        current ? current.label || current.rel_type : history.length ? "Past connection" : "My note";
      const from = incoming ? e : focus, to = incoming ? focus : e;
      const directional = current && !mark?.description && !mark?.incorrect;
      const label = current && !mark?.description && !mark?.incorrect ? from.name + " → " + words + " → " + to.name : e.name + " · " + words;
      return <div className="ink-branch" key={e.entity_id} onMouseEnter={() => light(i)} onMouseLeave={() => light(-1)}
        onFocus={() => light(i)} onBlur={() => light(-1)}>
        <button aria-label={"Explore " + e.name + ", " + kindOf(e)} onClick={() => visit(e.entity_id)}>
          <EntityAvatar id={e.entity_id} type={e.type} name={e.name} size={38} />
          <span>{e.name}{world.personal(e.entity_id)?.nickname && <small> · {world.personal(e.entity_id)?.nickname}</small>}</span>
        </button>
        <button className="ink-tie" aria-label={"Connection details: " + label} onClick={() => inspect(e.entity_id)}>
          {directional ? <>
            {short(from)} · <em>{words}</em> · {short(to)}
          </> : words}
          {history.length > 1 && <small>{history.length} moments</small>}
        </button>
      </div>;
    })}
  </div>;
}

/** Both were met in the same earlier volume, and neither match is only a guess. */
const metBefore = (earlier: SceneLookup["earlier"], ...pair: EntityId[]) => {
  const [first, second] = pair.map((id) => (earlier?.of(id) ?? [])
    .filter((match) => match.how === "name" || match.how === "reader").map((match) => match.book_id));
  return first?.some((book) => second.includes(book));
};

type Mode = "map" | "find" | "add" | "edit" | "hidden" | "detail";
export function Connections({ lookup, current, start, chapterName, exit, editing }: {
  lookup: SceneLookup; current: ReturnType<typeof useAtlas>; start: EntityId | null;
  chapterName: ChapterName; exit(): void; editing: boolean;
}) {
  useLayoutEffect(() => {
    lookup.exploring?.(true);
    return () => lookup.exploring?.(false);
  }, [lookup.exploring]);
  const [stack, setStack] = useState<{ id: EntityId; pair: EntityId | null; page: number; kind: string }[]>([]);
  const [at, seek] = useState<number>();
  const [snapshot, showPast] = useState<{ at: number; scope: string; data: Atlas }>();
  const past = snapshot && snapshot.at === at && snapshot.scope === lookup.scope && current.atlas
    ? snapshot.data : undefined;
  // Keep only unsaved input across a reflow. The new page must authorize the
  // same subject and revision before it can be displayed again.
  const [draft, remember] = useState<PencilMark>();
  const [error, fail] = useState("");
  const [mode, setMode] = useState<Mode>(editing ? "edit" : "map");
  const [other, choose] = useState<EntityId | null>(null);
  const [list, setList] = useState(false);
  const [kind, filter] = useState("");
  const [page, turn] = useState(0);
  const [saved, announce] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const chapter = (n: number) => chapterName(n) ?? "Chapter " + n;
  const history = useMemo(() => past && indexAtlas(past), [past]);
  const world = at == null ? current.world : history;
  const max = current.atlas?.max_chapter ?? 0;
  // Choose only from this snapshot. A later relationship cannot influence a past default.
  const data = at == null ? current.atlas : past;
  const root = useMemo(() => {
    if (start != null) return start;
    if (!data) return;
    const scores = new Map<EntityId, number>();
    for (const edge of data.relationships) {
      if (edge.invalid_at != null || world?.personal(edge.src_entity, edge.dst_entity)?.hidden) continue;
      for (const owner of [edge.src_entity, edge.dst_entity]) {
        scores.set(owner, (scores.get(owner) ?? 0) + 1 / (1 + data.as_of_chapter - edge.revealed_at));
      }
    }
    return [...data.entities].sort((a, b) => (scores.get(b.entity_id) ?? 0) - (scores.get(a.entity_id) ?? 0))[0]?.entity_id;
  }, [start, data, world]);
  const [pinned, pin] = useState<EntityId>();
  const id = stack.at(-1)?.id ?? pinned ?? root;
  const focus = id != null ? world?.entities.get(id) : undefined;
  const target = other != null ? world?.entities.get(other) : undefined;
  const branches = useMemo(() => world && focus ? world.neighborhood(focus.entity_id) : [], [world, focus]);
  const visible = branches.filter(b => !b.mark?.hidden);
  const hidden = branches.filter(b => b.mark?.hidden);
  const selected = branches.find(b => b.entity.entity_id === other);
  const hasFamily = visible.some(b => b.current?.rel_type === "family");
  const kinds = STORY_KINDS.filter(k => visible.some(b => b.entity.type === k.type));
  const activeKind = (kind === "family" ? hasFamily : kinds.some(k => k.type === kind)) ? kind : "";
  const filtered = visible.filter(b => !activeKind || activeKind === b.entity.type ||
    (activeKind === "family" && b.current?.rel_type === activeKind));
  const offset = page * PAGE >= filtered.length ? 0 : page * PAGE;
  const mark = focus && world?.personal(focus.entity_id, other);
  const move = (next: Mode, to: EntityId | null = null) => {
    if ((to != null || next === "edit") && !stack.length) pin(id);
    remember(undefined);
    setMode(next); choose(to); announce(false);
  };
  const reset = () => { turn(0); filter(""); move("map"); };
  const visit = (next: EntityId) => { setStack(ids => [...ids, { id: next, pair: other, page, kind }]); reset(); };
  const travel = (chapter?: number, keepPair = true) => {
    if (chapter !== at) showPast(undefined);
    fail(""); seek(chapter === max ? undefined : chapter);
    if (mode === "detail" && keepPair) {
      announce(false);
    } else reset();
  };
  useEffect(() => {
    if (at == null || !current.atlas) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      lookup.atlas!(controller.signal, at).then(data => {
        if (controller.signal.aborted) return;
        if (data.as_of_chapter > at || data.max_chapter !== max) fail("Your place changed. Reload your connections.");
        else showPast({ at, scope: lookup.scope, data });
      }, reason => { if (!controller.signal.aborted) fail(failure(reason)); });
    }, 140);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [at, max, lookup.scope, current.atlas]);
  useLayoutEffect(() => {
    const body = top.current?.closest(".lp-companion-body");
    if (body) body.scrollTop = 0;
    top.current?.focus({ preventScroll: true });
  }, [mode, other, stack, page]);
  const back = () => {
    if (mode === "edit" && other != null) move("detail", other);
    else if (mode !== "map") move("map");
    else if (stack.length) {
      const previous = stack.at(-1)!;
      setStack(stack.slice(0,-1)); turn(previous.page); filter(previous.kind);
      move(previous.pair == null ? "map" : "detail", previous.pair);
    }
    else exit();
  };
  const inPast = at != null;
  const detail = mode === "detail" && !!target;
  const edit = () => move("edit", other);
  const retained = draft && draft.entity_id === (mark?.entity_id ?? id) &&
    draft.together === (mark?.together ?? other) && draft.revision === (mark?.revision ?? 0);
  const closeEditor = () => { remember(undefined); setMode(other == null ? "map" : "detail"); };
  return <div className="ink" role="region" aria-label="Connections" tabIndex={-1} ref={top}>
    <div className="ink-bar ink-top">
      <button onClick={back}><Icon name="arrowLeft" size={17} />{mode === "map" && !stack.length ? (start != null ? "Card" : "Cast") : "Back"}</button>
      <h2>Connections</h2>
      <button aria-label="Reset map" title="Reset map" onClick={() => { travel(undefined, false); pin(undefined); setStack([]); setList(false); }}><Icon name="refresh" size={18} /></button>
    </div>
    {max > 1 && mode !== "edit" && <div className="ink-time">
      <span>Through {chapter(at ?? max)}</span>
      <input type="range" aria-label="Explore through chapter" min={1} max={max} value={at ?? max}
        aria-valuetext={chapter(at ?? max)} onChange={event => travel(event.target.valueAsNumber)} />
      {inPast ? <button onClick={() => travel()}>Now</button> : <span>Now</span>}
    </div>}
    {current.error || error ? <p role="alert">{current.error || error} <button onClick={() => { travel(); current.reload(); }}>Retry</button></p> :
      !world ? <p role="status">Tracing the connections…</p> :
      mode === "find" || mode === "add" ? <>
        <h3>{mode === "add" ? "Connect " + focus?.name + " with…" : "Explore the cast"}</h3>
        <Finder world={world} omit={mode === "add" ? id : undefined} select={next => mode === "add" ? move("edit", next) : visit(next)} />
      </> : !focus ? <div className="memory-state">
        <Moth mood="curious" size={52} />
        <p>{world.entities.size ? "This name isn’t in the map at this point." : "Connections start with complete chapters. I’ll only use pages you’ve read in order."}</p>
        {world.entities.size > 0 && <button onClick={() => move("find")}>Explore the cast</button>}
      </div> : mode === "edit" ? <>
        <h3>{focus.name}{target && " & " + target.name}</h3>
        {other != null && !target ? <p>No connection recorded at this point.</p> :
          <Editor mark={mark ?? blank(focus.entity_id, other)} draft={retained ? draft : mark ?? blank(focus.entity_id, other)}
            remember={remember} reload={() => { current.reload(); reset(); }}
            save={current.save} saved={() => { closeEditor(); announce(true); }} cancel={closeEditor} />}
      </> : mode === "hidden" ? <>
        <h3>Hidden connections</h3>
        {hidden.map(b => <button className="ink-result" key={b.entity.entity_id} onClick={() => move("detail", b.entity.entity_id)}>{b.entity.name}</button>)}
      </> : <>
        {saved && <small role="status">Saved privately</small>}
        {mode === "detail" && !target ? <p>No connection recorded at this point.</p> : detail ? <>
          <h3>{focus.name} &amp; {target.name}</h3>
          <Margin mark={mark} />
          <div className="ink-bar">
            {!inPast && <button onClick={edit}>{mark?.hidden ? "Edit or restore" : "My take"}</button>}
            <button onClick={() => visit(target.entity_id)}>Explore {target.name} <Icon name="arrowRight" size={16} /></button>
          </div>
          {!inPast && !mark?.hidden && metBefore(lookup.earlier, focus.entity_id, target.entity_id) && <EarlierHistory
            key={JSON.stringify([id, other])} id={focus.entity_id} together={target.entity_id} earlier={lookup.earlier!} label="Before this book" />}
        </> : <>
          <div className="ink-bar ink-tools">
            <button onClick={() => move("find")}><Icon name="search" size={16} /> Find</button>
            <select value={activeKind} aria-label="Filter connections" onChange={e => { filter(e.target.value); turn(0); }}>
              <option value="">All ties ({visible.length})</option>
              {hasFamily && <option value="family">Family</option>}
              {kinds.map(k =>
                <option key={k.type} value={k.type}>{k.chip}</option>)}
            </select>
            <button onClick={() => setList(!list)}>{list ? "Map" : "List"}</button>
          </div>
          <div className="ink-summary">
            <small>{kindOf(focus)} · First seen in {chapter(focus.first_seen)}</small>
            {!mark?.hidden && focus.note && <p>{focus.note}</p>}
          </div>
          {!inPast && !mark?.hidden && <EarlierNote key={String(focus.entity_id)} id={focus.entity_id} earlier={lookup.earlier} />}
          <Tree key={JSON.stringify([id, at, activeKind, offset])} focus={focus} world={world}
            branches={filtered.slice(offset, offset + PAGE)} visit={visit} inspect={next => move("detail", next)} list={list} />
          {!filtered.length && <p>{activeKind ? "No matches." : "No visible connections at this point."}</p>}
          {filtered.length > PAGE && <div className="ink-bar ink-pages">
            <button disabled={!offset} onClick={() => turn(page - 1)}>Previous</button>
            <small aria-live="polite">{offset + 1}–{Math.min(filtered.length, offset + PAGE)} of {filtered.length}</small>
            <button disabled={offset + PAGE >= filtered.length} onClick={() => turn(offset / PAGE + 1)}>Next</button>
          </div>}
          <div className="ink-about">
            <Margin mark={mark} />
            <div className="ink-bar">
              {!inPast && <><button onClick={edit}>My take</button>
                <button onClick={() => move("add")}><Icon name="plus" size={16} /> Connect</button></>}
              {!!hidden.length && <button onClick={() => move("hidden")}>Hidden ({hidden.length})</button>}
            </div>
          </div>
        </>}
        {(mode !== "detail" || target) && lookup.history && lookup.locate && <section className="memory-history">
          <SceneChapters key={JSON.stringify([lookup.scope, at, id, other])} lookup={lookup} bookmark={at ?? max}
            introduction={(chapters, open) => <>
              {detail && !mark?.hidden && (selected?.history.length ? <ol className="ink-history">
                {[...selected.history].reverse().map((tie, i) => {
                  const found = chapters.find(c => c.atom === tie.revealed_at);
                  return <li key={i}>
                    <button onClick={() => travel(tie.revealed_at)}>{chapter(tie.revealed_at)}</button>
                    <p>{world.entities.get(tie.src_entity)?.name} · <em>{tie.label || tie.rel_type}</em> · {world.entities.get(tie.dst_entity)?.name}</p>
                    {tie.shared_event && <p className="ink-event">{tie.shared_event}</p>}
                    {found && <button className="ink-passage" onClick={() => open(found)}>
                      See nearby names <Icon name="arrowRight" size={15} />
                    </button>}
                  </li>;
                })}
              </ol> : !marked(mark) && <p>No connection recorded at this point.</p>)}
              <h4>{detail ? "Nearby mentions" : "Earlier appearances"}</h4>
              {detail && <small>Nearby names alone don’t establish a relationship.</small>}
            </>}
            empty="No clear mentions here." load={(signal, before) =>
              lookup.history!(focus.entity_id, signal, { before, together: other, atlas: true, bookmark: at })} />
        </section>}
      </>}
  </div>;
}
