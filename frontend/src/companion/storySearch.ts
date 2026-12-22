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

// Display only. Never strip a title to guess a surname or invent a new searchable alias.
// Compare folded words, but show the original spelling, accents and punctuation.
const TITLES = new Set(`
  mr mrs ms mx mister miss missus master mistress madam maam sir dame lady lord
  dr doctor prof professor rev reverend fr father mother brother sister saint st
  capt captain col colonel maj major gen general lt lieutenant sgt sergeant adm admiral
  inspector detective officer commander judge aunt uncle old young
  count countess prince princess king queen duke duchess baron baroness earl
  monsieur mme madame mlle mademoiselle messieurs mesdames
  sr sra srta senor senora senorita senhor senhora don dona dom
  signor signore signora signorina herr frau fraulein doktor
  pan pani gospodin gospozha bey hanim efendi sheikh imam rabbi
  the a an le la les l el los las il lo gli un una der die das de den het
`.trim().split(/\s+/));

/** Only shorten when the first word looks like a standalone given name. Keep initials,
 * abbreviated titles, inverted names and scripts without clear given-name order whole. */
export function shortName(name: string) {
  const full = name.trim();
  const first = full.split(/\s+/, 1)[0];
  if (!first || first === full || !/^\p{Lu}[\p{L}\p{M}’'\u2010\u2011-]+$/u.test(first) ||
      !/\p{Ll}/u.test(first) || TITLES.has(foldName(first))) return full;
  return first;
}

type Named = Searchable & { entity_id: string | number; type?: string | null };

/** Compare against the entire visible roster, even when the map shows just one page.
 * A revealed alias or personal nickname may rule out a short form, never supply one. */
export function readerNames(roster: Iterable<Named>) {
  const owner = new Map<string, Named["entity_id"] | null>();
  const reserve = (word: string, id: Named["entity_id"]) => {
    const key = foldName(word);
    owner.set(key, owner.has(key) && owner.get(key) !== id ? null : id);
  };
  for (const entity of roster) {
    reserve(shortName(entity.name), entity.entity_id);
    for (const alias of entity.aliases ?? []) reserve(alias, entity.entity_id);
  }
  return (entity: Named, calledAs?: string) => {
    if (entity.type && entity.type !== "character") return entity.name;
    // The tapped spelling is already in the reader's text. Reject a lone title or initial.
    const tapped = calledAs?.trim();
    const candidate = tapped && !TITLES.has(foldName(tapped)) && !/^[\p{L}.]+\.$/u.test(tapped)
      ? tapped : shortName(entity.name);
    const id = owner.get(foldName(candidate));
    return id === undefined || id === entity.entity_id ? candidate : entity.name;
  };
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

/** Optimal string alignment distance. With a cutoff we only need the diagonal band
 * within that many edits, and return cutoff + 1 for anything further away. */
export function nameDistance(a: string, b: string, cutoff = Math.max(a.length, b.length)): number {
  const over = cutoff + 1;
  if (Math.abs(a.length - b.length) > cutoff) return over;
  let previous = new Array<number>(b.length + 1);
  let row = new Array<number>(b.length + 1);
  let next = new Array<number>(b.length + 1);
  for (let j = 0; j <= b.length; j += 1) row[j] = j;
  for (let i = 1; i <= a.length; i += 1) {
    const left = Math.max(1, i - cutoff);
    const right = Math.min(b.length, i + cutoff);
    next[left - 1] = left === 1 ? i : over;
    if (right < b.length) next[right + 1] = over;
    let least = next[left - 1];
    for (let j = left; j <= right; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1])
        next[j] = Math.min(next[j], previous[j - 2] + 1);
      least = Math.min(least, next[j]);
    }
    if (least > cutoff) return over;
    const spare = previous;
    previous = row;
    row = next;
    next = spare;
  }
  return Math.min(row[b.length], over);
}

type Fits = (q: string, w: string) => boolean;
const starts: Fits = (q, w) => w.startsWith(q);

/** Match each query word to a distinct name word. Reassign a previous match along
 * an augmenting path instead of enumerating permutations of repeated prefixes. */
function assign(query: string[], words: string[], fits: Fits): boolean {
  if (query.length > words.length) return false;
  if (query.length === 1) return words.some((word) => fits(query[0], word));
  const owners = new Array<number>(words.length).fill(-1);
  const seen = new Array<number>(words.length).fill(-1);
  function place(index: number, turn: number): boolean {
    for (let j = 0; j < words.length; j += 1) {
      if (seen[j] === turn || !fits(query[index], words[j])) continue;
      seen[j] = turn;
      if (owners[j] < 0 || place(owners[j], turn)) {
        owners[j] = index;
        return true;
      }
    }
    return false;
  }
  return query.every((_, index) => place(index, index));
}

// A near spelling needs four letters to go on: with three, any two fit half the cast.
const close: Fits = (q, w) => {
  if (w.startsWith(q)) return true;
  if (q.length < 4) return false;
  const limit = q.length <= 5 ? 1 : 2;
  return nameDistance(q, w, limit) <= limit ||
    (w.length > q.length && nameDistance(q, w.slice(0, q.length), limit) <= limit);
};

type Form = { text: string; words: string[] };
function forms(value: string): Form[] {
  const text = foldName(value);
  if (!text) return [];
  const words = text.split(" ");
  const same = words.map((word) => SAME.get(word) ?? word);
  const normalized = same.join(" ");
  return normalized === text ? [{ text, words }] : [{ text, words }, { text: normalized, words: same }];
}

// Reuse folded names between keystrokes only while the caller holds the entity.
// Check the strings as well, so editing a name or its aliases in place is safe.
type Name = { value: string; forms: Form[] };
const prepared = new WeakMap<Searchable, Name[]>();
function namesOf(entity: Searchable): Name[] {
  const aliases = entity.aliases ?? [];
  const cached = prepared.get(entity);
  if (cached && cached.length === aliases.length + 1 && cached[0].value === entity.name &&
    aliases.every((alias, i) => cached[i + 1].value === alias)) return cached;
  const names = [entity.name, ...aliases].map((value) => ({ value, forms: forms(value) }));
  prepared.set(entity, names);
  return names;
}

/** Every entity a query can mean, best first. A guess is shown only if no name
 * or alias in the entire cast matches literally. Keep cast order within a tier,
 * preferring the displayed name and then the first alias when tied. */
export function searchEntities<T extends Searchable>(entities: readonly T[], query: string): EntityMatch<T>[] {
  const queries = forms(query.slice(0, 80));
  if (!queries.length) return [];
  const keys = new Map<string, string>();
  function key(word: string): string {
    let result = keys.get(word);
    if (result === undefined) {
      result = phoneticKey(word);
      keys.set(word, result);
    }
    return result;
  }
  const sounds: Fits = (q, w) => w.startsWith(q) || (q.length >= 3 && key(q) === key(w));

  function rankOf(n: Form, q: Form, guess: boolean): number {
    if (guess) {
      if (assign(q.words, n.words, close)) return 4;
      return assign(q.words, n.words, sounds) ? 5 : -1;
    }
    if (n.text === q.text) return 0;
    if (n.text.startsWith(q.text)) return 1;
    if (assign(q.words, n.words, starts)) return 2;
    return n.text.includes(q.text) ? 3 : -1;
  }

  function collect(guess: boolean): EntityMatch<T>[] {
    const tiers = TIERS.map(() => [] as EntityMatch<T>[]);
    for (const entity of entities) {
      let best = TIERS.length;
      let via: string | null = null;
      for (const name of namesOf(entity)) {
        if (best === (guess ? GUESS : 0)) break;
        for (const n of name.forms) {
          for (const q of queries) {
            const rank = rankOf(n, q, guess);
            if (rank >= 0 && rank < best) {
              best = rank;
              via = name.value === entity.name ? null : name.value;
            }
          }
        }
      }
      if (best < TIERS.length) tiers[best].push({ entity, via, how: TIERS[best] });
    }
    return tiers.flat();
  }

  const sure = collect(false);
  return sure.length ? sure : collect(true);
}

/** Who or what a picked name means, or null. Only a whole name or alias counts, never a near one:
 * the picked text may be any word of the book ("will" is not William). As with a tapped name, it
 * starts with a capital, people come first, and a name two of them share means nobody. */
export function entityNamed<T extends Searchable & { type?: string | null }>(entities: readonly T[], name: string): T | null {
  if (!/^\p{Lu}/u.test(name)) return null;
  const found = searchEntities(entities, name).filter((match) => match.how === "exact").map((match) => match.entity);
  const people = found.filter((entity) => !entity.type || entity.type === "character");
  const fits = people.length ? people : found;
  return fits.length === 1 ? fits[0] : null;
}
