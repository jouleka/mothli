// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { expect, test } from "vitest";
import { entityNamed, nameDistance, phoneticKey, readerNames, searchEntities, shortName } from "./storySearch";
import { PHONETIC_ROWS, SEARCH_CAST, SEARCH_ROWS } from "./fixtures/storySearch";

test.each(SEARCH_ROWS)("$name", ({ query, found }) => {
  expect(searchEntities(SEARCH_CAST, query).map((match) => [match.entity.name, match.via, match.how])).toEqual(found);
});

test.each(PHONETIC_ROWS)("%s sounds like %s", (word, key) => {
  expect(phoneticKey(word)).toBe(key);
});

test("a short name is the first word, unless that is a title or The", () => {
  expect(["Elizabeth Bennet", "Mr. Darcy", "Lady Catherine de Bourgh", "The Count of Monte Cristo", "Dracula"]
    .map(shortName)).toEqual(["Elizabeth", "Mr. Darcy", "Lady Catherine de Bourgh", "The Count of Monte Cristo", "Dracula"]);
});

test("repeated prefixes need distinct words, and a broad prefix can yield to a narrower one", () => {
  const cast = [{ name: "Alice Amy" }];
  expect(searchEntities(cast, "a ali")[0]?.how).toBe("words");
  expect(searchEntities(cast, "ali ali")).toEqual([]);
  const crowded = [{ name: "Anna Amy Arthur Alice Adam Alfred Amelia August Ada Ava" }];
  expect(searchEntities(crowded, "a a a a a a a a a z")).toEqual([]);
});

test("a literal alias beats guesses, even after a name or alias has changed", () => {
  const cast = [{ name: "Mr. Darcy", aliases: ["Fitzwilliam"] }, { name: "Charles", aliases: ["Darsy"] }];
  expect(searchEntities(cast, "darsy")).toEqual([{ entity: cast[1], via: "Darsy", how: "exact" }]);
  cast[1].aliases[0] = "Charlie";
  expect(searchEntities(cast, "darsy")).toEqual([{ entity: cast[0], via: null, how: "close" }]);
  cast[0].name = "Elizabeth";
  expect(searchEntities(cast, "darsy")).toEqual([]);
  expect(searchEntities(cast, "elizbaeth")[0]?.how).toBe("close");
});

test("distance includes adjacent swaps and caps only results outside the search band", () => {
  for (const [a, b, distance] of [
    ["", "ab", 2], ["darcy", "darcy", 0], ["darcy", "dacry", 1], ["abcd", "badc", 2],
    ["anna", "amanda", 3], ["abc", "xyz", 3], ["abcd", "a", 3],
  ] as const) {
    expect(nameDistance(a, b)).toBe(distance);
    for (const limit of [1, 2]) expect(nameDistance(a, b, limit)).toBe(Math.min(distance, limit + 1));
  }
});

test.each([
  "Mr Knightley", "Mr. Knightley", "Mrs Bennet", "Mrs. Bennet", "Ms Darcy",
  "Miss Elizabeth Bennet", "Dr Watson", "Dr. Watson", "Sir Arthur Conan Doyle",
  "Lady Catherine de Bourgh", "Professor Moriarty", "Captain Wentworth", "Colonel Fitzwilliam",
  "Monsieur Poirot", "The White Queen", "The Dark Lord", "Mlle Dupont", "Señor García",
  "Fräulein Müller", "El Cid", "Signora Rossi", "Mme Bovary", "J. R. R. Tolkien",
  "J R Tolkien", "W.E.B. Du Bois", "Li, Wei", "王 小明", "D’Artagnan", "MR KNIGHTLEY",
])("preserves %s as written", name => expect(shortName(name)).toBe(name));

test("short labels stay distinct without ever substituting aliases or private nicknames", () => {
  const emma = { entity_id: 1, name: "Emma Woodhouse", aliases: ["Emma", "Em"] };
  const jane = { entity_id: 2, name: "Jane Woodhouse" };
  const older = readerNames([emma, jane]);
  expect(older(emma)).toBe("Emma");
  expect(older(jane)).toBe("Jane");
  const later = readerNames([emma, jane, { entity_id: 3, name: "Emma Watson", aliases: ["Jâne"] }]);
  expect(later(emma)).toBe(emma.name);
  expect(later(jane)).toBe(jane.name);
  expect(later(emma, "Em")).toBe("Em");
  expect(older(emma)).toBe("Emma");
  expect(later({ entity_id: 4, name: "Mr Knightley" }, "Mr.")).toBe("Mr Knightley");
  for (const type of ["place", "faction", "object"]) {
    expect(later({ entity_id: 5, type, name: "White Rose" })).toBe("White Rose");
  }
  expect(shortName(" Jean-Luc Picard ")).toBe("Jean-Luc");
  expect(shortName("O’Neil Smith")).toBe("O’Neil");
});

test("a picked name is a whole name or alias, never an ordinary word near one", () => {
  const cast = [...SEARCH_CAST, { name: "William", aliases: ["The Captain"], type: "character" },
    { name: "Frederick", aliases: ["The Captain"], type: "character" }, { name: "Louisa", type: "place" }];
  expect(["Mister Darcy", "Lizzy", "Louisa", "Pemberley", "Will", "lizzy", "Darsy", "The Captain"]
    .map((name) => entityNamed(cast, name)?.name ?? null))
    .toEqual(["Mr. Darcy", "Elizabeth Bennet", "Mrs. Hurst", "Pemberley", null, null, null, null]);
});
