import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { HeroDemo } from "./HeroDemo";

test("the opening waits for a reader, and never advances beyond the ball", () => {
  vi.useFakeTimers();
  try {
    const { container } = render(<HeroDemo />);
    act(() => vi.advanceTimersByTime(60000));
    expect(screen.getByText("Who’s Mr. Darcy again?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ask about Elizabeth" }));
    expect(screen.getByText("Who’s Elizabeth?")).toBeTruthy();
    const next = screen.getByRole("button", { name: "Next sample question" });
    for (const prompt of ["What did I miss?", "Do they end up together?", "Who’s Mr. Darcy again?"]) {
      fireEvent.click(next);
      expect(screen.getByText(prompt)).toBeTruthy();
      expect(screen.getByText("Chapter III")).toBeTruthy();
      expect(container.textContent).not.toMatch(/Wickham|proposed|letter|wedding/i);
    }
  } finally {
    vi.useRealTimers();
  }
});
