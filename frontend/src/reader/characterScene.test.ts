import { expect, test } from "vitest";
import type { Atom, CharacterScene } from "../api";
import { sceneCFI } from "./characterScene";

const atom = (href: string, ordinal: number): Atom => ({ href, ordinal, title: "", part_label: "", char_len: 100 });
const base = { atom: 1, href: "one.xhtml", files: ["one.xhtml"], name: "Mara", quote: "🌙 Mara waits.",
  prefix: "🌙 ", before: "🌙 ", after: " waits.", full_page: false };
function resolve(html: string, scene: CharacterScene = base, atoms = [atom(scene.href, 1)], signal = new AbortController().signal) {
  const doc = document.implementation.createHTMLDocument();
  doc.body.innerHTML = html;
  const view = {
    book: { sections: [{ id: "one.xhtml", createDocument: async () => doc }] },
    getCFI: (_: number, range: Range) => range.startContainer.parentElement?.id + "/" + range.toString(),
  };
  return sceneCFI(view, atoms, scene, signal);
}

test("finds an exact name across styled text, whitespace and a non-BMP prefix", async () => {
  expect(await resolve('<p>🌙   <em id="hit">Mara</em> waits.</p>')).toBe("hit/Mara");
});
test("checks chapter anchors when even the first chapter in a shared file has no fragment", async () => {
  const html = '<p id="first">🌙 Mara waits.</p><h2 id="two">Two</h2><p id="second">🌙 Mara waits.</p>';
  const atoms = [atom("one.xhtml", 1), atom("one.xhtml#two", 2)];
  expect(await resolve(html, base, atoms)).toBe("first/Mara");
  expect(await resolve(html, { ...base, atom: 2, href: "one.xhtml#two" }, atoms)).toBe("second/Mara");
});
test("returns no jump for missing text, ambiguous text, or a cancelled lookup", async () => {
  expect(await resolve("<p>🌙 Mara waits. 🌙 Mara waits.</p>")).toBeNull();
  expect(await resolve("<p>Mara left.</p>")).toBeNull();
  expect(await resolve("<p>🌙 Mara waits.</p>", base, undefined, AbortSignal.abort())).toBeNull();
});

test("finds a chapter ending before the next file's first chapter heading", async () => {
  const doc = document.implementation.createHTMLDocument();
  doc.body.innerHTML = '<p>🌙 Mara waits.</p><h2 id="two">Two</h2><p>🌙 Mara waits.</p>';
  const view = { book: { sections: [{ id: "two.xhtml", createDocument: async () => doc }] },
    getCFI: (_: number, range: Range) => range.toString() };
  const atoms = [atom("one.xhtml", 1), atom("two.xhtml#two", 2)];
  expect(await sceneCFI(view, atoms, base, new AbortController().signal)).toBe("Mara");
});

test("a sentence said twice opens at the one the long context names, and never guesses", async () => {
  const html = '<p id="first">Rain. 🌙 Mara waits.</p><p id="second">Snow. 🌙 Mara waits.</p>';
  expect(await resolve(html, { ...base, before: "Snow. 🌙 " })).toBe("second/Mara");
  expect(await resolve(html, { ...base, before: "🌙 " })).toBeNull();
});

test("a quotation that runs over the end of one of the chapter's files opens in the half with the name", async () => {
  const page = (html: string) => {
    const doc = document.implementation.createHTMLDocument();
    doc.body.innerHTML = html;
    return doc;
  };
  const view = (first: string, second: string) => ({
    book: { sections: [{ id: "one.xhtml", createDocument: async () => page(first) },
      { id: "two.xhtml", createDocument: async () => page(second) }] },
    getCFI: (index: number, range: Range) => `${index}/${range.toString()}`,
  });
  const scene = { ...base, files: ["one.xhtml", "two.xhtml"] };
  const signal = new AbortController().signal;
  expect(await sceneCFI(view("<p>Rain. 🌙 Mara</p>", "<p>waits.</p>"), [atom("one.xhtml", 1)], scene, signal)).toBe("0/Mara");
  expect(await sceneCFI(view("<p>Rain. 🌙</p>", "<p>Mara waits.</p>"), [atom("one.xhtml", 1)], scene, signal)).toBe("1/Mara");
  // Still never a guess: the half found twice is no place.
  expect(await sceneCFI(view("<p>🌙 Mara 🌙 Mara</p>", "<p>waits.</p>"), [atom("one.xhtml", 1)], scene, signal)).toBeNull();
  // ...nor is the other half said again later: "Snow. 🌙 Mara" below is not where "Mara waits." is.
  const cut = { ...scene, quote: "Snow. 🌙 Mara waits.", prefix: "Snow. 🌙 " };
  expect(await sceneCFI(view("<p>Rain. Snow.</p>", "<p>🌙 Mara waits.</p><p>Snow. 🌙 Mara ran.</p>"),
    [atom("one.xhtml", 1)], cut, signal)).toBeNull();
});
