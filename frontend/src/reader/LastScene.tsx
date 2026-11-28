import { useEffect, useRef, useState } from "react";
import type { CharacterScene, EntityId, ReadAnchor } from "../api";

export type LocatedScene = { label: string; scene: CharacterScene; cfi: string | null };

export type SceneLookup = {
  scope: string;
  find(person: EntityId, signal: AbortSignal, at?: ReadAnchor): Promise<LocatedScene | null>;
  open(result: LocatedScene): void;
};

export function LastScene({ person, lookup }: { person: EntityId; lookup: SceneLookup }) {
  const [result, setResult] = useState<Awaited<ReturnType<SceneLookup["find"]>>>(null);
  const [status, setStatus] = useState("");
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
    <button type="button" className="plain" onClick={() => void find()}>Where did I last see them?</button>
    <div role="status">
      {status}
      {result && <>
        <strong>{result.label}</strong>
        <blockquote>{result.scene.quote}</blockquote>
        {result.cfi ? <button type="button" onClick={() => lookup.open(result)}>Jump to scene</button> : <span>I couldn’t locate that exact passage in this edition.</span>}
      </>}
    </div>
  </div>;
}
