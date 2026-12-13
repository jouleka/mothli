import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { EDITIONS } from "../library/editions";
import { BOOKS, bookPath } from "../library/model";
import { CHARACTERS, characterLinks } from "./Characters";
import { FINDER } from "./ClassicFinder";
import { llmsText } from "./render";

const read = (name: string) => readFileSync(resolve(__dirname, "../../../public", name), "utf8");
const catalogue = JSON.parse(read("classic-finder.json")) as {
  books: [number, string, string, number, string[], string | null][];
};

test("every finder guide goes to the matching edition, with no duplicate source numbers", () => {
  expect(new Set(catalogue.books.map(b => b[0])).size).toBe(2000);
  const links = new Map(BOOKS.map(b => [b.pg, b.slug]));
  for (const book of EDITIONS) links.set(book.pg, "reading-plans/" + book.slug);
  expect(catalogue.books.filter(row => row[5]?.startsWith("reading-plans/"))).toHaveLength(EDITIONS.length);
  for (const [pg, title, author, minutes, genres, slug] of catalogue.books) {
    expect([title, author, genres.length, minutes > 0].every(Boolean)).toBe(true);
    expect(slug).toBe(links.get(pg) ?? null);
  }
});

test("filtering and resetting work without sending search terms", async () => {
  const fetch = vi.fn(async () => ({ ok: true, json: async () => catalogue }));
  const page = render(<>{FINDER.body()}</>);
  new Function("fetch", read("site-finder.js"))(fetch);
  const matches = () => page.container.querySelectorAll(".gd-results li");
  await waitFor(() => expect(matches()).toHaveLength(8));
  fireEvent.input(page.getByLabelText("Title or author"), { target: { value: "austen pride" } });
  expect(matches()[0].querySelector("a")?.getAttribute("href")).toBe("/library/pride-and-prejudice");
  fireEvent.input(page.getByLabelText("Finish within"), { target: { value: "1" } });
  expect(matches()).toHaveLength(0);
  fireEvent.click(page.getByText("Reset"));
  expect(matches()).toHaveLength(8);
  expect(fetch).toHaveBeenCalledExactlyOnceWith("/classic-finder.json");
});

test("character notes stay closed and out of snippets and never enter the card", () => {
  for (const guide of CHARACTERS) {
    const page = render(<>{guide.body()}</>);
    const stops = page.container.querySelectorAll("details:not([open]) p[data-nosnippet]");
    expect(stops).toHaveLength(3);
    const button = page.container.querySelector("button")!;
    expect(button.dataset.prompt).toBe(button.previousElementSibling?.textContent);
    const book = BOOKS.find(b => characterLinks(b.pg).some(c => c.path === guide.path))!;
    expect(page.container.querySelector("a")?.getAttribute("href")).toBe(bookPath(book));
    page.unmount();
  }
});

test("the catalogue index links every edition and lists complete recaps separately", () => {
  const text = llmsText();
  const full = text.split("### Complete section recaps")[1].split("### All book guides")[0];
  for (const book of BOOKS) {
    const url = "https://mothli.com" + bookPath(book) + ")";
    expect(text.includes(url)).toBe(true);
    expect(full.includes(url)).toBe(book.cast.every(s => !!s.recap && !!s.question));
  }
});
