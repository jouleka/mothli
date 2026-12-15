// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { expect, test } from "vitest";
import { phoneticKey, searchEntities } from "./storySearch";
import { PHONETIC_ROWS, SEARCH_CAST, SEARCH_ROWS } from "./fixtures/storySearch";

test.each(SEARCH_ROWS)("$name", ({ query, found }) => {
  expect(searchEntities(SEARCH_CAST, query).map((match) => [match.entity.name, match.via, match.how])).toEqual(found);
});

test.each(PHONETIC_ROWS)("%s sounds like %s", (word, key) => {
  expect(phoneticKey(word)).toBe(key);
});
