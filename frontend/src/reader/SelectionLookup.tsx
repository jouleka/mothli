/** In the selection sheet, under the picked text: the card of the person or place it names, or
 * else what the picked word means (ADR 0067). Nothing at all when there is neither. */
import { useEffect, useMemo, useState } from "react";
import type { GraphNode } from "../api";
import { entityNamed } from "../companion/storySearch";
import { bareText, DICTIONARY_LICENSE, lookUp, type Sense } from "./dictionary";
import type { TapRect } from "./nameTaps";

const PARTS: Record<Sense["part"], string> = { n: "noun", v: "verb", a: "adjective", r: "adverb" };

export function SelectionLookup({ text, language, cast, onName }: {
  text: string;
  language?: string;
  /** The names Mothli may show this reader, up to their bookmark; none when Mothli is closed. */
  cast: GraphNode[];
  onName: (person: GraphNode, calledAs: string, anchor: TapRect) => void;
}) {
  const name = bareText(text);
  const person = useMemo(() => entityNamed(
    cast.map((node) => ({ node, name: node.canonical_name, aliases: node.aliases, type: node.type })), name,
  )?.node, [cast, name]);
  const [found, setFound] = useState<{ text: string; senses: Sense[] }>({ text: "", senses: [] });
  useEffect(() => {
    if (person) return;
    let live = true;
    void lookUp(text, language).then((senses) => live && setFound({ text, senses }));
    return () => {
      live = false;
    };
  }, [text, language, person]);

  if (person) return (
    <button type="button" className="selection-name"
      onClick={(event) => onName(person, name, event.currentTarget.getBoundingClientRect())}>
      {!person.type || person.type === "character" ? `Who is ${name}?` : `About ${name}`}
    </button>
  );
  const senses = found.text === text ? found.senses : [];
  if (!senses.length) return null;
  return (
    <div className="selection-meaning" role="status">
      <ul>
        {senses.map((sense, index) => (
          <li key={index}>
            {sense.word !== name.toLowerCase() && sense.word !== senses[index - 1]?.word && <><strong>{sense.word}</strong>{" "}</>}
            <em>{PARTS[sense.part]}</em> {sense.text}
          </li>
        ))}
      </ul>
      <a href={DICTIONARY_LICENSE} target="_blank" rel="noreferrer">WordNet</a>
    </div>
  );
}
