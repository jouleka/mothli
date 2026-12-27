import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { axeAA } from "../../test-a11y";
import { GuidePage } from "./GuidePage";
import { WAR_AND_PEACE } from "./WarAndPeace";
import { titleOf } from "./render";

const script = readFileSync(resolve(__dirname, "../../../public/site-chapters.js"), "utf8");

function open() {
  const page = render(<GuidePage guide={WAR_AND_PEACE} titleOf={titleOf} />);
  const hooks: (() => void)[] = [];
  new Function("window", script)({ mothliPage: hooks });
  hooks.forEach((hook) => hook());
  const box = page.container.querySelector<HTMLElement>("[data-met]")!;
  const slider = box.querySelector("input")!;
  const go = (chapter: number) => fireEvent.input(slider, { target: { value: String(chapter) } });
  // Each shown person, and how long ago they were named, as a screen reader says it.
  const shown = () => Object.fromEntries([...box.querySelectorAll<HTMLElement>("li[data-days]:not([hidden])")]
    .map((row) => [row.children[0].textContent, row.children[2].textContent]));
  return { ...page, box, go, shown };
}

test("only people met by the chosen chapter are shown, with how long ago they were named", async () => {
  localStorage.clear();
  const { box, go, shown, container } = open();
  go(1);
  expect(Object.keys(shown())).not.toContain("Pierre");
  go(13);
  expect(box.textContent).toContain("Book One, Chapter XIII");
  expect(shown()).toMatchObject({ Natásha: "named here", Pierre: "3 chapters ago", Lise: "6 chapters ago" });
  expect(shown()).not.toHaveProperty("Denísov");
  // The drawing ends at the chapter, so a later mark can't be seen.
  expect(box.querySelector("li:not([hidden]) svg")!.getAttribute("viewBox")).toBe("0 0 13 1");
  expect(await axeAA(container)).toHaveNoViolations();
});

test("playing to the end does not lose the reader's place", () => {
  localStorage.clear();
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const { box, go } = open();
  go(5);
  const play = box.querySelector<HTMLElement>("[data-play]")!;
  play.click();
  expect(box.textContent).toContain("Chapter 365 of 365");
  expect(localStorage.getItem("mothli.war-and-peace")).toBe("5");
  play.click();
  expect(box.textContent).toContain("Chapter 5 of 365");
  play.click();
  box.querySelector<HTMLElement>("[data-step='1']")!.click();
  expect(localStorage.getItem("mothli.war-and-peace")).toBe("6");
  vi.unstubAllGlobals();
});

test("the place is kept for next time, and the last chapter is 31 December", () => {
  localStorage.clear();
  open().go(365);
  document.body.replaceChildren();
  const { box, shown } = open();
  expect(box.textContent).toContain("Chapter 365 of 365 · 31 December");
  expect(Object.keys(shown())).toHaveLength(44);
});
