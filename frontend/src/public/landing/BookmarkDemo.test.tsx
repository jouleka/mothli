import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { BookmarkDemo } from "./BookmarkDemo";

test("every prompt and answer stays within the selected stop, including a rewind during a reply", () => {
  vi.useFakeTimers();
  try {
    const { container } = render(<BookmarkDemo />);
    const group = within(screen.getByRole("group", { name: "Ask Mothli" }));
    const stop = (where: string) => fireEvent.click(screen.getByRole("button", { name: new RegExp("^Ch\\. [XVI]+, read up to chapter " + where + "$") }));
    for (const [where, future] of [
      ["thirty-six", /Lydia’s wedding/i], ["sixteen", /Georgiana|his letter/i],
      ["three", /Wickham|Collins|Georgiana/i], ["one", /Darcy|Wickham|Collins|Georgiana/i],
    ] as const) {
      stop(where);
      for (const prompt of group.getAllByRole("button")) {
        fireEvent.click(prompt);
        act(() => vi.advanceTimersByTime(700));
        expect(container.textContent).not.toMatch(future);
      }
    }
    stop("sixteen");
    fireEvent.click(group.getByRole("button", { name: /Wickham/ }));
    stop("three");
    expect(container.textContent).not.toMatch(/Wickham/);
    act(() => vi.advanceTimersByTime(900));
    expect(container.textContent).not.toMatch(/Wickham/);
  } finally { vi.useRealTimers(); }
});
