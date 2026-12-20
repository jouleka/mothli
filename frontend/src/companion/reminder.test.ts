import { afterEach, vi, describe, expect, it } from "vitest";
import { observeReminder, HOUR, returnMoment, reminderQuick, reminderFull, type Reminder } from "./reminder";

describe("return to reading", () => {
  it("uses the latest signal across devices, not the oldest opening", () => {
    expect(returnMoment(null)).toBeNull();
    expect(returnMoment(4 * HOUR)).toBeNull();
    expect(returnMoment(7 * 24 * HOUR, 60)).toBeNull();
    expect(returnMoment(5, 900_000)).toBeNull();
    expect(returnMoment(-HOUR)).toBeNull();
    expect(returnMoment(Number.NaN)).toBeNull();
    expect(returnMoment(null, 5 * 3600)).toBe("scene");
    expect(returnMoment(HOUR * 24)).toBe("quick");
    expect(returnMoment(HOUR * 24 * 7)).toBe("story");
    expect(returnMoment(HOUR * 24 * 90)).toBe("rediscover");
  });

  it("does not fall back to an old chapter when a current summary is withheld", () => {
    const receipt: Reminder = {
      boundary: "here", language: "en", partial: true, as_of_chapter: 1, quick: null,
      chapters: [{ atom: 1, chapter: 1, text: "Older event.", unremembered: false }],
      people: [], recent: null,
    };
    expect(reminderFull(receipt)).toBe("Older event.");
    expect(reminderQuick(receipt)).toBe("");
    expect(reminderQuick({ ...receipt, quick: "Short." })).toBe("Short.");
  });
});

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
