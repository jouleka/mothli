/** In the selection sheet, under the picked text: the card of the person or place it names, or
 * else what the picked word means (ADR 0067). Nothing at all when there is neither. */
import { useEffect, useMemo, useState } from "react";
import type { GraphNode } from "../api";
import { nameQuestion } from "../companion/lines";
import { entityNamed } from "../companion/storySearch";
import { noteFirst } from "../ui/firstSession";
import { bareText, DICTIONARY_LICENSE, DICTIONARY_NAME, lookUp, PARTS, type Sense, withoutPossessive } from "./dictionary";
import type { TapRect } from "./nameTaps";

/** Give it the picked text as its `key`: one word's meaning is never shown for the next. */
export function SelectionLookup({ text, language, cast, onName }: {
  text: string;
  language?: string;
  /** The names Mothli may show this reader, up to their bookmark; none when Mothli is closed. */
  cast: GraphNode[];
  onName: (person: GraphNode, calledAs: string, anchor: TapRect) => void;
}) {
  const bare = bareText(text);
  // "St. James’s" is a name as it stands; "Darcy’s" is Darcy.
  const [person, name] = useMemo(() => {
    const names = cast.map((node) => ({ node, name: node.canonical_name, aliases: node.aliases, type: node.type }));
    for (const name of [bare, withoutPossessive(bare)]) {
      const found = entityNamed(names, name);
      if (found) return [found.node, name];
    }
    return [null, bare];
  }, [cast, bare]);
  const [senses, setSenses] = useState<Sense[]>([]);
  useEffect(() => {
    if (person) {
      noteFirst("done:word");
      return;
    }
    let live = true;
    void lookUp(text, language).then((found) => {
      if (!live) return;
      setSenses(found);
      if (found.length) noteFirst("done:word");
    });
    return () => {
      live = false;
    };
  }, [text, language, person]);

  if (person) return (
    <button type="button" className="selection-name"
      onClick={(event) => onName(person, name, event.currentTarget.getBoundingClientRect())}>
      {nameQuestion(name, person.type)}
    </button>
  );
  if (!senses.length) return null;
  return (
    <div className="selection-meaning" role="status">
      <ul>
        {senses.map((sense, index) => (
          <li key={index}>
            {sense.word !== (senses[index - 1]?.word ?? name.toLowerCase()) && <><strong>{sense.word}</strong>{" "}</>}
            <em>{PARTS[sense.part]}</em> {sense.text}
          </li>
        ))}
      </ul>
      <a href={DICTIONARY_LICENSE} target="_blank" rel="noreferrer">{DICTIONARY_NAME}</a>
    </div>
  );
}
