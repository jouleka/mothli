import { useEffect, useRef, useState, type ReactNode } from "react";
import type { EarlierVolumes } from "../series/Earlier";
import type { Atlas, PencilMark, CharacterScene, EncounterChapter, EntityId, ReadAnchor } from "../api";

export type LocatedScene = { fromAnswer?: boolean; label: string; scene: CharacterScene; cfi: string | null };

/** One chapter of a list of appearances, named as the reader sees it, latest chapter first.
 * `events` is left out by a look through the read pages, which knows nothing of Mothli's notes. */
export type SceneChapter = Omit<EncounterChapter, "events"> & { label: string; events?: string[] };
export type SceneList = { chapters: SceneChapter[]; next: number | null };
export type SceneHistory = SceneList & { first: { atom: number; scene: CharacterScene } | null };
export type SceneMentions = SceneList & { matched: string[] };
/** The list a scene page was opened from, latest first, for its "Earlier" and "Later": `at` is
 * the scene shown; `more` loads the list's next page. */
export type SceneTrailPage = { scenes: CharacterScene[]; more: (() => Promise<SceneTrailPage>) | null };
export type SceneTrail = SceneTrailPage & { at: number };

/** The one place an app plugs its reader into the cast's scenes. Everything is looked for on the
 * pages read before the reader's place, by the server. The optional parts are left out by a host
 * (or a server) that does not have them. */
export type SceneLookup = {
  scope: string;
  /** Stable during a same-chapter reflow. Data is always keyed by the exact scope. */
  navigationScope?: string;
  exploring?(active: boolean): void;
  /** Who here was met in an earlier volume of the same series (ADR 0065). */
  earlier?: EarlierVolumes;
  /** A saved or open passage was revoked. Invalidate both Notebook and chat. */
  onRevoked?(): void;
  atlas?(signal: AbortSignal, bookmark?: number, edit?: PencilMark): Promise<Atlas>;
  find(person: EntityId, signal: AbortSignal, at?: ReadAnchor): Promise<LocatedScene | null>;
  open(result: LocatedScene, trail?: SceneTrail): void;
  /** Where a name comes up, chapter by chapter; with `together`, the pages that name both. */
  history?(person: EntityId, signal: AbortSignal, opts?: { atlas?: boolean; bookmark?: number; together?: EntityId | null; before?: number | null }): Promise<SceneHistory>;
  /** A name with no card, looked for on the read pages. */
  mentions?(query: string, signal: AbortSignal, opts?: { before?: number | null }): Promise<SceneMentions>;
  /** A scene from a list, placed in this edition when it can be. */
  locate?(scene: CharacterScene, signal: AbortSignal): Promise<LocatedScene>;
};

export function LastScene({ person, lookup, kind, earlier }: {
  person: EntityId; lookup: SceneLookup;
  /** The entity's type; people (and a missing type) are asked about as today. */
  kind?: string;
  /** The full page only: what "Earlier appearances" unfolds under the result. */
  earlier?: ReactNode;
}) {
  const [result, setResult] = useState<Awaited<ReturnType<SceneLookup["find"]>>>(null);
  const [status, setStatus] = useState("");
  const [unfolded, setUnfolded] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  const find = async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setStatus("Looking through your earlier pages…");
    setResult(null);
    try {
      const scene = await lookup.find(person, controller.signal);
      if (controller.signal.aborted) return;
      setResult(scene);
      setStatus(scene ? "" : "I couldn’t find a clear earlier mention on your read pages.");
    } catch {
      if (!controller.signal.aborted) setStatus("I couldn’t check your place. Try again.");
    }
  };

  return <div className="last-scene">
    <button type="button" className="plain" onClick={() => void find()}>
      {!kind || kind === "character" ? "Where did I last see them?" : "Where did this last come up?"}
    </button>
    <div role="status">
      {status}
      {result && <>
        <strong>{result.label}</strong>
        <blockquote>{result.scene.quote}</blockquote>
        {result.cfi ? <button type="button" onClick={() => lookup.open(result)}>Jump to scene</button> : <span>I couldn’t locate that exact passage in this edition.</span>}
      </>}
    </div>
    {result && earlier && <>
      <button type="button" className="plain" aria-expanded={unfolded} onClick={() => setUnfolded(!unfolded)}>Earlier appearances</button>
      {unfolded && earlier}
    </>}
  </div>;
}
