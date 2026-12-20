import { afterEach, describe, expect, it, vi } from "vitest";
import { observeReminder } from "./welcomeBack";

describe("a reminder open across devices", () => {
  const original = { boundary: "a", chapters: [], people: [], language: "en", as_of_chapter: 1, partial: false, recent: null };
  afterEach(() => vi.useRealTimers());
  it("checks without restarting, then clears on a changed boundary", async () => {
    vi.useFakeTimers();
    const show = vi.fn(), clear = vi.fn();
    const read = vi.fn().mockResolvedValueOnce(original).mockResolvedValueOnce(original)
      .mockResolvedValue({ ...original, boundary: "b" });
    observeReminder(read, show, clear);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(read).toHaveBeenCalledTimes(3);
    expect(show).toHaveBeenCalledTimes(1);
    expect(clear).toHaveBeenCalledTimes(1);
  });
  it("expires a hung recheck and disregards a response after dismissal", async () => {
    vi.useFakeTimers();
    const show = vi.fn(), clear = vi.fn();
    const read = vi.fn().mockResolvedValueOnce(original).mockImplementation(() => new Promise(() => {}));
    observeReminder(read, show, clear);
    await vi.advanceTimersByTimeAsync(9_001);
    expect(clear).toHaveBeenCalledTimes(1);
    expect(read.mock.calls[1][0].aborted).toBe(true);
    const stop = observeReminder(read, show, clear);
    stop();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(read).toHaveBeenCalledTimes(2);
  });
});
