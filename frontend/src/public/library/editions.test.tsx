import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render } from "@testing-library/react";
import { expect, test } from "vitest";
import { axeAA } from "../../test-a11y";
import { CLUB_EDITIONS, clubSheet, EditionPage, PlansIndex } from "./EditionPages";
import { EDITIONS, PROMPTS, editionCsv, planDescription, planPath, planTitle } from "./editions";

const enhance = () => new Function(readFileSync(resolve(__dirname, "../../../public/site-editions.js"), "utf8"))();

test("each edition has its own shareable plan, search result and bounded stops", () => {
  expect(EDITIONS).toHaveLength(791);
  for (const field of [planPath, planTitle, planDescription]) {
    expect(new Set(EDITIONS.map(field)).size).toBe(EDITIONS.length);
  }
  expect(editionCsv().trim().split("\r\n")).toHaveLength(EDITIONS.length + 1);
  for (const book of EDITIONS) {
    expect(planDescription(book).length).toBeLessThanOrEqual(160);
    expect(book.stops.at(-1)?.[0]).toBe(book.words);
    let previous = 0;
    const topics = new Set<string>();
    for (const [end, excerpt, topic, count] of book.stops) {
      expect(end).toBeGreaterThan(previous);
      expect(PROMPTS[topic]).toBeTruthy();
      expect(topics.has(topic)).toBe(false);
      if (count) expect(excerpt.toLowerCase().match(/[a-z]+/g)).toContain(topic);
      topics.add(topic);
      previous = end;
    }
  }
});

test("a reader can revise the printed schedule without revealing passages", async () => {
  const page = render(<EditionPage book={EDITIONS.find(b => b.pg === 119)!} />);
  expect(page.container.querySelectorAll("details[data-end] [data-nosnippet]")).toHaveLength(5);
  expect(page.getByText("10 hr 29 min left · 32 days")).toBeTruthy();
  enhance();
  fireEvent.input(page.getByLabelText("Words per minute"), {target: {value: "200"}});
  fireEvent.input(page.getByLabelText("Already read"), {target: {value: "60"}});
  expect(page.getByText("5 hr 15 min left · 16 days")).toBeTruthy();
  expect(page.container.querySelectorAll(".ed-schedule li")).toHaveLength(2);
  expect(page.container.querySelector("details[open]")).toBeNull();
  expect(await axeAA(page.container)).toHaveNoViolations();
}, 15000);

test("every plan has a plain link and filters can be combined locally", () => {
  const page = render(<PlansIndex />);
  const visible = () => page.container.querySelectorAll(".ed-list li:not([hidden]) a");
  expect(visible()).toHaveLength(791);
  enhance();
  fireEvent.input(page.getByLabelText("Title or author"), {target: {value: "tramp twain abroad"}});
  expect(visible()).toHaveLength(1);
  expect(visible()[0].getAttribute("href")).toBe("/library/reading-plans/a-tramp-abroad");
  fireEvent.input(page.getByLabelText("Reading time"), {target: {value: "60"}});
  expect(visible()).toHaveLength(0);
});

test("printed discussion sheets are available for the selected editions and as a single packet", () => {
  const books = EDITIONS.filter(b => CLUB_EDITIONS.has(b.pg));
  expect(books).toHaveLength(8);
  const files = ["/book-club/one-meeting-book-club.pdf", ...books.map(clubSheet)];
  for (const file of files) {
    const bytes = readFileSync(resolve(__dirname, "../../../public", file.slice(1)));
    expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
  }
  const page = render(<EditionPage book={books[0]} />);
  expect(page.getByText(/Print the one-page discussion guide/).getAttribute("href")).toBe(clubSheet(books[0]));
  page.rerender(<EditionPage book={EDITIONS.find(b => !CLUB_EDITIONS.has(b.pg))!} />);
  expect(page.queryByText(/Print the one-page discussion guide/)).toBeNull();
});
