import { expect, test } from "vitest";
import { search } from "../../vendor/foliate-js/search.js";

test("a hit retains the text inside and either side of inline formatting", () => {
  const [hit] = search(["He said ", "I", " think"], "said I t", { granularity: "grapheme" });
  expect(hit.excerpt).toEqual({ pre: "He ", match: "said I t", post: "hink" });
  const [repeated] = search(["a", "b", "a"], "aba", { granularity: "grapheme" });
  expect(repeated.excerpt.match).toBe("aba");
});

test("simple search handles overlapping text nodes and a hit at the last character", () => {
  const matches = [...search(["ab", "ab", "a"], "aba", { granularity: "grapheme", sensitivity: "accent" })];
  expect(matches.map(({ excerpt }) => excerpt.match)).toEqual(["aba", "aba"]);
  expect(matches[1].range).toEqual({ startIndex: 1, startOffset: 0, endIndex: 2, endOffset: 1 });
});

test("list-only Foliate searches parse once and never create raw search annotations", async () => {
  const { View } = await import("../../vendor/foliate-js/view.js");
  const doc = document.implementation.createHTMLDocument();
  doc.body.innerHTML = "<p>Mr <i>Knightley</i> entered.</p><p>Mr Knightley left.</p>";
  let parses = 0;
  const view = new View();
  view.book = { sections: [{ createDocument: async () => { parses++; return doc; } }] };
  view.addAnnotation = async () => { throw new Error("unfiltered annotation"); };
  const results = [];
  for await (const hit of view.search({ query: "Mr Knightley", index: 0, resultsOnly: true })) {
    if (typeof hit !== "string") results.push(hit);
  }
  expect(parses).toBe(1);
  expect(results).toMatchObject([
    { tocHref: null, excerpt: { match: "Mr Knightley" } },
    { tocHref: null, excerpt: { match: "Mr Knightley" } },
  ]);
});
