import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { sampleAt } from "../companion/sample";
import { axeAA } from "../test-a11y";
import SampleReader from "./SampleReader";

const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

it("uses the same page throughout a scene visit and follows relationships without a session or requests", async () => {
  const requests = vi.spyOn(globalThis, "fetch");
  const read = vi.spyOn(Storage.prototype, "getItem");
  const save = vi.spyOn(Storage.prototype, "setItem");
  const dialog = HTMLDialogElement.prototype;
  const original = { showModal: dialog.showModal, close: dialog.close };
  dialog.showModal = function () { this.open = true; };
  dialog.close = function () { this.open = false; };
  try {
    const { container } = render(<SampleReader />);
    const name = screen.getByRole("button", { name: "Mr. Darcy" });
    expect(screen.getByText(/Prepared answers/)).toBeTruthy();
    fireEvent.click(name);
    expect(screen.getByRole("heading", { name: "Mr. Darcy" })).toBeTruthy();
    click(/Open scene/);
    expect(screen.getByRole("dialog").querySelector("mark")?.textContent)
      .toBe("his friend Mr. Darcy soon drew the attention of the room");
    click("Back to my place");
    expect(name.isConnected).toBe(true);
    click(/Elizabeth Bennet/);
    expect(screen.getByText("Sisters")).toBeTruthy();
    click("Ask");
    click(/What does Darcy/);
    click(/Open scene/);
    expect(screen.getByRole("dialog").querySelector("mark")?.textContent)
      .toBe("She is tolerable: but not handsome enough to tempt me");
    click("Back to my place");
    expect(requests).not.toHaveBeenCalled();
    expect(read).not.toHaveBeenCalled();
    expect(save).not.toHaveBeenCalled();
    expect(await axeAA(container)).toHaveNoViolations();
  } finally {
    Object.assign(dialog, original);
    vi.restoreAllMocks();
  }
});

it("changes answers, cast and recaps at the bookmark and forgets later facts on rewind or reset", async () => {
  const { container } = render(<SampleReader />);
  expect(await axeAA(container)).toHaveNoViolations();
  click("How does it end?");
  expect(screen.getByText(/My bookmark’s right beside yours/)).toBeTruthy();
  click(/Move bookmark to Chapter VI/);
  expect(screen.getByText(/Quite a change/)).toBeTruthy();
  click("Chapter III");
  expect(screen.getByText(/Hardly a compliment/)).toBeTruthy();
  click("Chapter VI");
  click("Three weeks later");
  expect(screen.getByText(sampleAt(6).quick)).toBeTruthy();
  click("Full recap");
  expect(screen.getByText(sampleAt(6).full.at(-1)!)).toBeTruthy();
  expect(await axeAA(container)).toHaveNoViolations();
  click("Charlotte Lucas");
  expect(screen.getByText(/encouragement/)).toBeTruthy();
  click("Chapter III");
  expect(container.textContent).not.toMatch(/Charlotte|wants to know her|listening|Sir William/);
  click("Three weeks later");
  click("Quick reminder");
  click("Continue reading");
  expect(document.activeElement?.textContent).toBe("Mr. Darcy");
  click("Chapter VI");
  click("Start over");
  expect(container.textContent).not.toContain("Charlotte");
  expect(screen.getByRole("button", { name: "Chapter III" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("link", { name: "Read this classic" }).getAttribute("href")).toBe("/library/pride-and-prejudice");
  expect(screen.getByText(/Personal AI needs a plan/)).toBeTruthy();
});

it("only offers reachable names and unique evidence in permitted chapters", () => {
  for (const chapter of [3, 6] as const) {
    const book = sampleAt(chapter);
    expect(book.page.split(book.name)).toHaveLength(2);
    for (const person of book.people)
      for (const link of person.links) expect(book.people.some(p => p.name === link.name)).toBe(true);
    for (const { scene } of [...book.people, ...book.questions]) {
      if (!scene) continue;
      expect(scene.chapter).toBeLessThanOrEqual(chapter);
      expect(scene.text.split(scene.highlight)).toHaveLength(2);
    }
    expect(book.questions.at(-1)?.scene).toBeUndefined();
    if (chapter === 3) expect(JSON.stringify(book)).not.toMatch(/Charlotte|Sir William|listening/);
  }
});
