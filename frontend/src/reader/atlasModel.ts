import { useEffect, useRef, useState } from "react";
import { ApiError, type Atlas, type AtlasTie, type EntityId, type PencilMark, type StoryEntity } from "../api";
import type { SceneLookup } from "./LastScene";

// An unordered pair has one private margin, while each story observation keeps its direction.
export const pair = (a: EntityId, b: EntityId | null) => JSON.stringify(b == null ? [a] : [a, b].sort());
export function blank(entity_id: EntityId, together: EntityId | null, revision = 0): PencilMark {
  return { entity_id, together, revision, nickname: "", note: "", description: "", hidden: false, incorrect: false };
}

export function indexAtlas(atlas: Atlas) {
  const marks = new Map(atlas.personal.map(mark => [pair(mark.entity_id, mark.together), mark]));
  const entities = new Map(atlas.entities.map(e => [e.entity_id, e]));
  const personal = (id: EntityId, other: EntityId | null = null) => marks.get(pair(id, other));
  const searchable = (e: StoryEntity) => {
    const mark = personal(e.entity_id);
    if (!mark?.hidden && !mark?.nickname) return e;
    const aliases = mark.hidden ? [] : e.aliases;
    return { ...e, aliases: mark.nickname ? [...aliases, mark.nickname] : aliases };
  };
  const neighborhood = (id: EntityId) => {
    const groups = new Map<EntityId, AtlasTie[]>();
    const link = (a: EntityId, b: EntityId, tie?: AtlasTie) => {
      if (id !== a && id !== b) return;
      const other = id === a ? b : a;
      if (!entities.has(other)) return;
      if (!groups.has(other)) groups.set(other, []);
      if (tie) groups.get(other)!.push(tie);
    };
    for (const tie of atlas.relationships) link(tie.src_entity, tie.dst_entity, tie);
    for (const m of marks.values()) {
      if (m.together != null && (m.description || m.note || m.hidden || m.incorrect)) link(m.entity_id, m.together);
    }
    return [...groups].map(([other, history]) => {
      history.sort((a, b) => b.revealed_at - a.revealed_at);
      const current = history.find(t => t.invalid_at == null);
      return { entity: entities.get(other)!, mark: personal(id, other), history, current };
    }).sort((a, b) => Number(!!b.current) - Number(!!a.current) ||
      (b.history[0]?.revealed_at ?? 0) - (a.history[0]?.revealed_at ?? 0) ||
      a.entity.name.localeCompare(b.entity.name));
  };
  return { entities, personal, searchable, neighborhood };
}

export type World = ReturnType<typeof indexAtlas>;
export type Branch = ReturnType<World["neighborhood"]>[number];

// Scope changes invalidate *during render*, including the render before effect cleanup.
// Keep private data out of browser storage, offline replay and the companion prompt.
export function useAtlas(lookup?: SceneLookup, refresh = 0) {
  const [retry, setRetry] = useState(0);
  const scope = JSON.stringify([lookup?.scope, refresh, retry]);
  const [state, setState] = useState<{ scope: string; world?: World; atlas?: Atlas; error?: string }>();
  const active = useRef<AbortController | null>(null);
  const accept = (atlas: Atlas) => setState({ scope, atlas, world: indexAtlas(atlas) });
  const load = lookup?.atlas;
  useEffect(() => {
    if (!load) return;
    const controller = active.current = new AbortController();
    load(controller.signal).then(data => {
      if (!controller.signal.aborted) accept(data);
    }, error => {
      if (!controller.signal.aborted) setState({ scope, error: failure(error) });
    });
    return () => active.current?.abort();
  }, [scope, !!load]);
  async function save(edit: PencilMark) {
    active.current?.abort();
    const controller = active.current = new AbortController();
    const data = await load!(controller.signal, undefined, edit);
    if (!controller.signal.aborted) accept(data);
  }
  return { ...(state?.scope === scope ? state : {}), save, reload: () => setRetry(v => v + 1) };
}
export function failure(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 409) return "Your place or your notes have changed. Reload before editing again.";
    if ([401, 402, 403].includes(error.status)) return "Check your account and Mothli access to continue.";
  }
  return "I couldn’t check your place. Check your connection and try again.";
}
