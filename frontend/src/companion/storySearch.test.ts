// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { expect, test } from "vitest";
import { phoneticKey, searchEntities, shortName } from "./storySearch";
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
