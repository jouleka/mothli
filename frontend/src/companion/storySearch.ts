/** Finding a name in the cast: people, places, groups and things the server handed for the
 * reader's place, and nothing else (the search never asks the server). Pure, so the web and the
 * mobile apps rank the same names the same way. */

/** The kinds the Cast tab shows, in their order, with the words every app uses for them. */
export const STORY_KINDS = [
  { type: "character", chip: "People", one: "person", many: "people" },
  { type: "place", chip: "Places", one: "place", many: "places" },
  { type: "faction", chip: "Groups", one: "group", many: "groups" },
  { type: "object", chip: "Things", one: "thing", many: "things" },
] as const;

export type SearchHow = "exact" | "starts" | "words" | "contains" | "close" | "sounds";
export type EntityMatch<T> = {
  entity: T;
  /** The alias that matched, when it is not the name shown. */
  via: string | null;
  how: SearchHow;
};
type Searchable = { name: string; aliases?: readonly string[] | null };

const TIERS: SearchHow[] = ["exact", "starts", "words", "contains", "close", "sounds"];
const GUESS = TIERS.indexOf("close");
const SAME = new Map(Object.entries({
  mister: "mr", missus: "mrs", doctor: "dr", saint: "st", captain: "capt", colonel: "col",
  professor: "prof", madame: "mme", mademoiselle: "mlle",
}));

const NO_NAME = /^(?:\p{L}+\.|the|miss|lady|lord|sir|madame|monsieur|mademoiselle|doctor|captain|colonel|major|general|inspector|professor|father|aunt|uncle|count|countess|prince|princess|king|queen|duke|duchess|baron|baroness|reverend|mister|master|mistress|dame|brother|sister|old|young)$/iu;
/** The short name a button uses ("Ask Mothli about Elizabeth"). A title or "The" alone names
 * nobody ("Mr."), so such a name stays whole. */
export function shortName(name: string) {
  const first = name.split(/\s+/)[0] ?? name;
  return NO_NAME.test(first) ? name : first;
}

/** Accents off, lowercase, punctuation to spaces, one space between words. */
export function foldName(value: string): string {
  return value.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

/** The sound of a folded lowercase word (CONTRACT B6; the server's Python does the same):
 * ph→f, ck→k, c before e/i/y→s else k, q→k, x→ks, z→s, v→f, gh dropped, initial kn→n and wr→r,
 * w and h dropped when not first, y→i, every vowel after the first letter dropped, a leading
 * vowel → a, repeated letters collapsed. "darsy" and "darcy" are both "drs". */
export function phoneticKey(word: string): string {
  const key = word.replace(/ph/g, "f").replace(/ck/g, "k").replace(/c(?=[eiy])/g, "s").replace(/c/g, "k")
    .replace(/q/g, "k").replace(/x/g, "ks").replace(/z/g, "s").replace(/v/g, "f").replace(/gh/g, "")
    .replace(/^kn/, "n").replace(/^wr/, "r").replace(/(?!^)[wh]/g, "").replace(/y/g, "i")
    .replace(/(?!^)[aeiou]/g, "").replace(/^[aeiou]/, "a");
  return key.replace(/(.)\1+/g, "$1");
}

/** Damerau-Levenshtein distance (adjacent swaps count once). */
export function nameDistance(a: string, b: string): number {
  const rows = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array<number>(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j += 1) rows[0][j] = j;
  for (let i = 1; i <= a.length; i += 1)
    for (let j = 1; j <= b.length; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      rows[i][j] = Math.min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1])
        rows[i][j] = Math.min(rows[i][j], rows[i - 2][j - 2] + 1);
    }
  return rows[a.length][b.length];
}

/** Whether each query word can be given a different name word it fits. */
function assign(query: string[], words: string[], fits: (q: string, w: string) => boolean, used = new Set<number>()): boolean {
  if (!query.length) return true;
  return words.some((word, index) => !used.has(index) && fits(query[0], word) &&
    assign(query.slice(1), words, fits, new Set(used).add(index)));
}

const limit = (word: string) => (word.length <= 5 ? 1 : 2);
// A near spelling needs four letters to go on: with three, any two of them fit half the cast.
const close = (q: string, w: string) =>
  w.startsWith(q) || (q.length >= 4 &&
    (nameDistance(q, w) <= limit(q) || nameDistance(q, w.slice(0, q.length)) <= limit(q)));
const sounds = (q: string, w: string) => w.startsWith(q) || (q.length >= 3 && phoneticKey(q) === phoneticKey(w));

/** The best tier one name reaches for the query, or -1. Both are compared as typed (folded) and
 * with honorifics made the same, so "mister darcy" finds "Mr. Darcy" and "capta" still finds
 * "Captain". */
function tier(name: string, query: string): number {
  const forms = (value: string) => {
    const folded = foldName(value);
    const same = folded.split(" ").map((word) => SAME.get(word) ?? word).join(" ");
    return same === folded ? [folded] : [folded, same];
  };
  let best = -1;
  for (const n of forms(name))
    for (const q of forms(query)) {
      if (!n || !q) continue;
      const nw = n.split(" ");
      const qw = q.split(" ");
      const found = n === q ? 0 : n.startsWith(q) ? 1 : assign(qw, nw, (a, b) => b.startsWith(a)) ? 2
        : n.includes(q) ? 3 : assign(qw, nw, close) ? 4 : assign(qw, nw, sounds) ? 5 : -1;
      if (found >= 0 && (best < 0 || found < best)) best = found;
    }
  return best;
}

/** Every entity a query can mean, best first: the whole name or an alias; a name that starts
 * with it; each query word starting a different name word; the name containing it. Only when
 * none of those is found: a close spelling, then a name that sounds the same (a guess next to a
 * real match reads as a mistake: "Lizzy" is Elizabeth, not also Louisa). One row per entity,
 * never two merged. Empty query: none. A query is read to its first 80 characters, the length
 * the server's own search takes. */
export function searchEntities<T extends Searchable>(entities: readonly T[], query: string): EntityMatch<T>[] {
  query = query.slice(0, 80);
  if (!foldName(query)) return [];
  const found: (EntityMatch<T> & { rank: number; order: number })[] = [];
  entities.forEach((entity, order) => {
    let rank = tier(entity.name, query);
    let via: string | null = null;
    for (const alias of entity.aliases ?? []) {
      if (alias === entity.name) continue;
      const aliasRank = tier(alias, query);
      if (aliasRank >= 0 && (rank < 0 || aliasRank < rank)) {
        rank = aliasRank;
        via = alias;
      }
    }
    if (rank >= 0) found.push({ entity, via, how: TIERS[rank], rank, order });
  });
  const sure = found.filter((match) => match.rank < GUESS);
  return (sure.length ? sure : found).sort((a, b) => a.rank - b.rank || a.order - b.order)
    .map(({ entity, via, how }) => ({ entity, via, how }));
}
