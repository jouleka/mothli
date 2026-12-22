/** What a picked word means, from Mothli's own copy of WordNet (ADR 0067). The browser asks for the
 * file of the word's first two letters, with no cookie and no referrer, and finds the word in it
 * itself: neither the word nor the book is ever sent. */
import { isEnglish } from "../companion/firstSession";

export type Sense = { word: string; part: "n" | "v" | "a" | "r"; text: string };
/** Written by backend/scripts/build_dictionary.py. */
type Entry = [part: Sense["part"], weight: number, text: string][];
export type DictionaryFile = { words: Record<string, Entry>; forms: Record<string, [word: string, part: Sense["part"]][]> };

/** Other languages and new data go in folders of their own: browsers keep these files for a year. */
const FOLDER = "/assets/dictionary/en-1/";
export const DICTIONARY_LICENSE = `${FOLDER}LICENSE.txt`;
export const DICTIONARY_NAME = "WordNet";
export const PARTS: Record<Sense["part"], string> = { n: "noun", v: "verb", a: "adjective", r: "adverb" };
const SENSES = 3;
/** Characters of meaning in all, about six lines on a phone. The first is always shown whole, and
 * one that would go past this is left out, not cut. */
const ROOM = 190;

/** WordNet's own rules for regular endings: ending, what stands in its place, parts of speech. */
type Ending = [ending: RegExp, instead: string, parts: string];
const PLURALS: Ending[] = [[/s$/, "", "nv"], [/(?<=[sxzo]|[cs]h)es$/, "", "nv"], [/ies$/, "y", "nv"], [/men$/, "man", "n"]];
const PARTICIPLES: Ending[] = [
  // "Seed" is no form of "see", nor "bed" of "be". (?<=^.[^e]|...) would say it too, but in the apps'
  // engine (Hermes) a ^ in one branch of a look-behind never matches.
  [/ed$/, "", "v"], [/(?<=..)(?<!^.e)ed$/, "e", "v"], [/ied$/, "y", "v"], [/ing$/, "", "v"], [/(?<=..)ing$/, "e", "v"],
];
const COMPARISONS: Ending[] = [
  [/er$/, "", "a"], [/er$/, "e", "a"], [/ier$/, "y", "a"], [/est$/, "", "a"], [/est$/, "e", "a"], [/iest$/, "y", "a"],
];

/** The picked text without the quotes, commas and soft hyphens around it; nothing when it is longer
 * than a word or a name can be. */
export const bareText = (text: string) => text.length > 100 ? "" : text.replace(/\u00ad/g, "")
  .replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
export const withoutPossessive = (text: string) => text.replace(/['’]s$/i, "");

/** ’tis, th’: letters are missing, and what is left is another word. In quotes ('word') or after an s
 * (boys’) the mark is no sign of that. */
function cutShort(picked: string, bare: string) {
  const [before, after] = picked.split(bare);
  return /^['’]/.test(after) ? !/['‘]$/.test(before) && !/s$/i.test(bare) : /['’]$/.test(before);
}

async function load(path: string): Promise<DictionaryFile> {
  const response = await fetch(path, { credentials: "omit", referrerPolicy: "no-referrer" });
  if (!response.ok) throw new Error("no dictionary");
  return response.json();
}

/** The one to three commonest meanings of a single English word; none for anything else, a word
 * not known, or a file that did not arrive. `language` is the book's own, "und" when it says none.
 * `read` fetches one of the site's files by its path; the apps pass their own. */
export async function lookUp(picked: string, language = "und", read = load): Promise<Sense[]> {
  const bare = bareText(picked);
  const word = withoutPossessive(bare).replace(/’/g, "'").normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  // "Miss" with a capital is a title.
  if (bare === "Miss" || !/^(en|eng|und)?(-|$)/i.test(language) || !/^[a-z][a-z'-]{1,39}$/.test(word) || cutShort(picked, bare)) return [];
  const file = await read(`${FOLDER}${word.slice(0, 2).replace(/[^a-z]/g, "_")}.json`).catch(() => null);
  if (!file) return [];
  const senses = (base: string, parts = "nvar") => Object.hasOwn(file.words, base)
    ? file.words[base].filter(([part]) => parts.includes(part)).map(([part, weight, text]) => ({ word: base, part, weight, text }))
    : [];
  const regular = (...endings: Ending[]) => endings.flatMap(([ending, instead, parts]) => {
    if (!ending.test(word)) return [];
    const base = word.replace(ending, instead);
    // "hoped" is hope: hop doubles its p.
    if (parts === "v" && !instead && /(^|[^aeiou])[aeiou][^aeiou]$/.test(base) && senses(`${base}e`, "v").length) return [];
    const found = senses(base, parts);
    // "stopped": stop.
    return found.length || instead || !/(.)\1$/.test(base) ? found : senses(base.slice(0, -1), parts);
  });
  const irregular = Object.hasOwn(file.forms, word) ? file.forms[word] : null;
  if (irregular && !irregular.length) return [];
  const own = [...senses(word), ...(irregular ?? []).flatMap(([base, part]) => senses(base, part))];
  // "eyes" has a meaning of its own ("opinion") and is mostly the plural of eye, as "using" is mostly
  // a verb. Only a counted meaning may join in, so "thus" does not become the plural of a Thursday.
  const all = own.length ? [...own, ...regular(...PLURALS, ...PARTICIPLES).filter(({ weight }) => weight > 0)]
    : regular(...PLURALS, ...PARTICIPLES, ...COMPARISONS);
  // Bennet is a man before it is a herb: a word with a capital is taken for a name unless it is common.
  const named = /^\p{Lu}/u.test(bare);
  let room = ROOM;
  return all.filter(({ weight }) => weight > 0 || !named).sort((a, b) => b.weight - a.weight)
    .filter(({ text }, index, every) => every.findIndex((sense) => sense.text === text) === index)
    .slice(0, SENSES)
    .filter(({ text }, index) => (room -= text.length) >= 0 || !index)
    .map(({ word: base, part, text }) => ({ word: base, part, text }));
}

/** Whether a word held in this book will show its meaning: an English book, and a server (or this
 * device's copy) that has the dictionary. Asked of its smallest file with a common word in it. */
export const canLookUp = async (language: string | undefined, read = load): Promise<boolean> =>
  isEnglish(language) && (await lookUp("oak", "en", read)).length > 0;
