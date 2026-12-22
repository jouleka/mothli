// @vitest-environment node
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { beforeEach, expect, test, vi } from "vitest";
import { canLookUp, lookUp } from "./dictionary";

/** The files the site serves. */
const fetched = vi.fn(async (path: string, _options?: RequestInit) =>
  new Response(await readFile(join(__dirname, "../../public", path), "utf8").catch(() => null), {}));

beforeEach(() => {
  fetched.mockClear();
  vi.stubGlobal("fetch", fetched);
});

test.each([
  ["“Countenance,”", ["countenance n", "countenance n", "countenance n"]],
  ["felt", ["feel v", "felt n", "felt v"]],
  ["women", ["woman n", "woman n"]],
  // Every word and part of speech it can be, commonest first, before a second meaning of any.
  ["rose", ["rise v", "rose n", "rose a"]],
  ["wound", ["wound n", "wound v", "wind v"]],
  ["leaves", ["leave v", "leaf n", "leave n"]],
  ["received", ["receive v", "receive v", "receive v"]],
  ["laying", ["lay v", "laying n", "lay v"]],
  ["happier", ["happy a", "happy a", "happy a"]],
  ["stopped", ["stop v", "stop v", "stop v"]],
  // Four letters: "died" is die, but "seed" is no form of "see".
  ["died", ["die v", "die v"]], ["owed", ["owe v", "owe v", "owe v"]], ["tied", ["tie v", "tied a", "tie v"]],
  ["used", ["use v", "used a", "use v"]], ["lied", ["lie v", "lie v", "lie v"]], ["seed", ["seed n", "seed v", "seed n"]],
  // Counted under the American spelling.
  ["colour", ["colour n", "colour v", "colour a"]],
  // With a capital, a name unless it is a common word.
  ["Peter", []], ["Design", ["design v", "design n", "design v"]],
  ["’air", []],
  // Grammar, which WordNet knows only as something else.
  ["his", []], ["thou", []], ["might", []],
  // Also the name of a property every JavaScript object has.
  ["constructor", ["constructor n"]],
])("%s is %j", async (picked, expected) => {
  const senses = await lookUp(picked, "en-GB");
  expect(senses.map(({ word, part }) => `${word} ${part}`)).toEqual(expected);
  expect(new Set(senses.map(({ text }) => text)).size).toBe(senses.length);
});

test("only the first two letters are asked for, with no cookie and no referrer", async () => {
  await lookUp("Curate’s");
  expect(fetched.mock.calls).toEqual([
    ["/assets/dictionary/en-1/cu.json", { credentials: "omit", referrerPolicy: "no-referrer" }],
  ]);
});

test("an app's own reader is given the file's path, and the site is not asked", async () => {
  const read = vi.fn(async (path: string) => (await fetched(path)).json());
  expect((await lookUp("goose", "en", read))[0].word).toBe("goose");
  expect(read.mock.calls).toEqual([["/assets/dictionary/en-1/go.json"]]);
});

test("a passage, or a book in another language, asks for nothing", async () => {
  expect(await lookUp("a single man")).toEqual([]);
  expect(await lookUp("Gift", "de")).toEqual([]);
  expect(fetched).not.toHaveBeenCalled();
});

test("an unknown word and a file that does not arrive are no meaning, not an error", async () => {
  expect(await lookUp("Pemberley")).toEqual([]);
  fetched.mockResolvedValueOnce(new Response("", { status: 404 }));
  expect(await lookUp("goose")).toEqual([]);
  fetched.mockRejectedValueOnce(new TypeError("offline"));
  expect(await lookUp("goose")).toEqual([]);
});

// Catches: "Hold any word…" promised in a book, or by an older server, that has no meanings to show.
test("a word can be looked up in an English book, where the dictionary answers", async () => {
  expect(await canLookUp("fr")).toBe(false);
  expect(await canLookUp(undefined)).toBe(false);
  expect(fetched).not.toHaveBeenCalled();
  expect(await canLookUp("en-GB")).toBe(true);
  expect(await canLookUp("en", async () => { throw new Error("404"); })).toBe(false);
});
