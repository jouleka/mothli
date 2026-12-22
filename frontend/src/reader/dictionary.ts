/** What a picked word means, from Mothli's own copy of WordNet (ADR 0067). The browser asks for the
 * file of the word's first two letters, with no cookie and no referrer, and finds the word in it
 * itself: neither the word nor the book is ever sent. */

export type Sense = { word: string; part: "n" | "v" | "a" | "r"; text: string };
/** Written by backend/scripts/build_dictionary.py. */
type Entry = [part: Sense["part"], count: number, text: string][];
type DictionaryFile = { words: Record<string, Entry>; forms: Record<string, string[]> };

/** Other languages and new data go in folders of their own: browsers keep these files for a year. */
const FOLDER = "/assets/dictionary/en-1/";
export const DICTIONARY_LICENSE = `${FOLDER}LICENSE.txt`;
const SENSES = 3;
/** Characters of meaning in all, about six lines on a phone. The first is always shown whole, and
 * one that would go past this is left out, not cut. */
const ROOM = 180;

/** WordNet's own rules for regular endings: ending, what stands in its place, parts of speech. */
const ENDINGS: [ending: string, instead: string, parts: string][] = [
  ["s", "", "nv"], ["es", "", "nv"], ["ies", "y", "nv"],
  ["ed", "", "v"], ["ed", "e", "v"], ["ied", "y", "v"], ["ing", "", "v"], ["ing", "e", "v"],
  ["er", "", "a"], ["er", "e", "a"], ["ier", "y", "a"], ["est", "", "a"], ["est", "e", "a"], ["iest", "y", "a"],
];

/** The picked text without the quotes, commas and soft hyphens around it, and without a possessive. */
export const bareText = (text: string) => text.replace(/\u00ad/g, "").replace(/’/g, "'")
  .replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").replace(/'s$/i, "");

async function load(name: string): Promise<DictionaryFile> {
  const response = await fetch(`${FOLDER}${name}.json`, { credentials: "omit", referrerPolicy: "no-referrer" });
  if (!response.ok) throw new Error("no dictionary");
  return response.json();
}

/** The one to three commonest meanings of a single English word; none for anything else, a word
 * not known, or a file that did not arrive. `language` is the book's own, "und" when it says none. */
export async function lookUp(picked: string, language = "und"): Promise<Sense[]> {
  const word = bareText(picked).normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  if (!/^(en|eng|und)?(-|$)/i.test(language) || !/^[a-z][a-z'-]{1,39}$/.test(word)) return [];
  const file = await load(word.slice(0, 2).replace(/[^a-z]/g, "_")).catch(() => null);
  if (!file) return [];
  const senses = (base: string, parts = "nvar") => Object.hasOwn(file.words, base)
    ? file.words[base].filter(([part]) => parts.includes(part)).map(([part, count, text]) => ({ word: base, part, count, text }))
    : [];
  const regular = (endings: typeof ENDINGS) => endings.flatMap(([ending, instead, parts]) => {
    if (!word.endsWith(ending)) return [];
    const base = word.slice(0, -ending.length) + instead;
    const found = senses(base, parts);
    // "stopped": stop.
    return found.length || instead || !/(.)\1$/.test(base) ? found : senses(base.slice(0, -1), parts);
  });
  const irregular = Object.hasOwn(file.forms, word) ? file.forms[word] : [];
  const own = [word, ...irregular].flatMap((base) => senses(base));
  // "eyes" has a meaning of its own ("opinion") and is mostly the plural of eye. Only a counted
  // meaning may join in, so "thus" does not become the plural of a Thursday.
  const all = own.length ? [...own, ...regular(ENDINGS.slice(0, 3)).filter((sense) => sense.count > 0)] : regular(ENDINGS);
  let room = ROOM;
  return all.sort((a, b) => b.count - a.count).slice(0, SENSES)
    .filter(({ text }, index) => (room -= text.length) >= 0 || !index)
    .map(({ word: base, part, text }) => ({ word: base, part, text }));
}
