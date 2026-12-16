// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { expect, test } from "vitest";
import { nameDistance, phoneticKey, searchEntities, shortName } from "./storySearch";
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
