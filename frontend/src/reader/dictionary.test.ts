// @vitest-environment node
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { beforeEach, expect, test, vi } from "vitest";
import { lookUp } from "./dictionary";

/** The files the site serves. */
const fetched = vi.fn(async (path: string, _options?: RequestInit) =>
  new Response(await readFile(join(__dirname, "../../public", path), "utf8").catch(() => null), {}));

beforeEach(() => {
  fetched.mockClear();
  vi.stubGlobal("fetch", fetched);
});

test("a word is found as printed, by its irregular form and by its ending, commonest meaning first", async () => {
  expect((await lookUp("“Countenance,”", "en-GB"))[0]).toEqual(
    { word: "countenance", part: "n", text: "the appearance conveyed by a person’s face" });
  expect((await lookUp("geese"))[0]).toMatchObject({ word: "goose", part: "n" });
  expect((await lookUp("stopped"))[0]).toMatchObject({ word: "stop", part: "v" });
  expect((await lookUp("eyes"))[0]).toMatchObject({ word: "eye", part: "n" });
  expect(await lookUp("saw")).toHaveLength(3);
  // Also the name of a property every JavaScript object has.
  expect((await lookUp("constructor"))[0]).toMatchObject({ word: "constructor", part: "n" });
});

test("only the first two letters are asked for, with no cookie and no referrer", async () => {
  await lookUp("Curate’s");
  expect(fetched.mock.calls).toEqual([
    ["/assets/dictionary/en-1/cu.json", { credentials: "omit", referrerPolicy: "no-referrer" }],
  ]);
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
