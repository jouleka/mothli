import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { axeAA } from "../../test-a11y";
import { GuidePage } from "./GuidePage";
import { READING_PLAN } from "./ReadingPlan";
import { titleOf } from "./render";

const script = readFileSync(resolve(__dirname, "../../../public/site-plan.js"), "utf8");

function showPlan() {
  const page = render(<GuidePage guide={READING_PLAN} titleOf={titleOf} />);
  const hooks: (() => void)[] = [];
  new Function("window", script)({ mothliPage: hooks, print: window.print });
  hooks.forEach((hook) => hook());
  const enter = (label: string, value: string) => fireEvent.input(page.getByLabelText(label), { target: { value } });
  const milestones = () => [...page.container.querySelectorAll("[data-plan] li span")].map((item) => item.textContent);
  return { ...page, enter, milestones };
}

test("the printable plan starts at the bookmark, rounds cumulative page counts and ends at the final page", () => {
  const print = vi.spyOn(window, "print").mockImplementation(() => {});
  const { getByText, enter, milestones } = showPlan();
  expect(getByText("12 pages per reading day")).toBeTruthy();
  expect(getByText("Start with pages 129–140")).toBeTruthy();
  expect(milestones()).toEqual(["Page 176", "Page 224", "Page 272", "Page 320"]);
  enter("Total pages", "321");
  enter("Weeks to finish", "3");
  enter("Days per week", "2");
  expect(getByText("32–33 pages per reading day")).toBeTruthy();
  expect(milestones()).toEqual(["Page 193", "Page 257", "Page 321"]);
  fireEvent.click(getByText("Print my bookmark"));
  expect(print).toHaveBeenCalledOnce();
  print.mockRestore();
});

test("too few pages shorten the plan, finished or invalid input clears all stale targets", () => {
  const { enter, getByText, milestones } = showPlan();
  enter("Pages read", "319");
  expect(milestones()).toEqual(["Page 320"]);
  expect(getByText("1 page per reading day")).toBeTruthy();
  enter("Pages read", "320");
  expect(getByText("You finished the book!")).toBeTruthy();
  for (const input of ["321", "0.5", "-1", ""]) {
    enter("Pages read", input);
    expect(getByText("Print my bookmark").hasAttribute("disabled")).toBe(true);
    expect(milestones()).toEqual([]);
  }
  enter("Pages read", "0");
  expect(getByText("Print my bookmark").hasAttribute("disabled")).toBe(false);
  enter("Total pages", "0");
  expect(milestones()).toEqual([]);
});

test("the enhanced reading plan meets WCAG 2.1 AA", async () => {
  const { container } = showPlan();
  expect(await axeAA(container)).toHaveNoViolations();
});
