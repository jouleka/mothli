import { afterEach, describe, expect, test, vi } from "vitest";
import {
  DEFAULT_READER_PREFERENCES,
  bindReaderMotion,
  normalizeReaderPreferences,
  READER_THEME_COLORS,
  ReaderPreferenceSaver,
  readCachedReaderPreferences,
  cacheReaderPreferences,
  withAppTheme,
} from "./readerPreferences";

afterEach(() => vi.useRealTimers());

describe("reader typography presets", () => {
  const luminance = (hex: string) => {
    const channels = hex
      .match(/[0-9a-f]{2}/gi)!
      .map((value) => parseInt(value, 16) / 255)
      .map((value) =>
        value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4,
      );
    return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
  };
  const contrast = (a: string, b: string) => {
    const [lighter, darker] = [luminance(a), luminance(b)].sort(
      (x, y) => y - x,
    );
    return (lighter + 0.05) / (darker + 0.05);
  };

  test("uses device brightness for a new book and respects saved choices", () => {
    const data = new Map<string, string>();
    const store = {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => data.set(key, value),
      removeItem: (key: string) => data.delete(key),
    };
    const open = () => withAppTheme(readCachedReaderPreferences("new", store, "night"), store);
    expect(open().theme).toBe("night");
    data.set("mothli.theme", "light");
    expect(open().theme).toBe("paper");
    data.clear();
    cacheReaderPreferences("new", { ...DEFAULT_READER_PREFERENCES, theme: "sepia" }, store);
    expect(open().theme).toBe("sepia");
  });

  test("rejects unknown cached values instead of injecting arbitrary CSS", () => {
    expect(
      normalizeReaderPreferences({
        ...DEFAULT_READER_PREFERENCES,
        theme: "url(javascript:bad)",
        font_size: 9000,
      }),
    ).toEqual(DEFAULT_READER_PREFERENCES);
  });

  test("every fixed theme clears WCAG AA for body text and links", () => {
    for (const colors of Object.values(READER_THEME_COLORS)) {
      expect(contrast(colors.text, colors.background)).toBeGreaterThanOrEqual(
        4.5,
      );
      expect(contrast(colors.link, colors.background)).toBeGreaterThanOrEqual(
        4.5,
      );
    }
  });

  test("page motion follows the OS preference and releases its listener", () => {
    const renderer = document.createElement("div");
    let notify: (() => void) | undefined;
    const media = {
      matches: false,
      addEventListener: vi.fn((_type: string, listener: () => void) => {
        notify = listener;
      }),
      removeEventListener: vi.fn(),
    };
    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => media),
    );
    try {
      const dispose = bindReaderMotion(renderer);
      expect(renderer.hasAttribute("animated")).toBe(true);
      media.matches = true;
      notify?.();
      expect(renderer.hasAttribute("animated")).toBe(false);
      media.matches = false;
      notify?.();
      expect(renderer.hasAttribute("animated")).toBe(true);
      dispose();
      expect(media.removeEventListener).toHaveBeenCalledWith("change", notify);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  test("serializes rapid whole-object saves and retains a failed save for retry", async () => {
    vi.useFakeTimers();
    const saved: string[] = [];
    let fail = true;
    const statuses: string[] = [];
    const saver = new ReaderPreferenceSaver(
      async (preferences) => {
        if (fail) {
          fail = false;
          throw new TypeError("offline");
        }
        saved.push(preferences.theme);
      },
      20,
      (status) => statuses.push(status),
    );
    saver.schedule({ ...DEFAULT_READER_PREFERENCES, theme: "sepia" });
    saver.schedule({ ...DEFAULT_READER_PREFERENCES, theme: "night" });
    await vi.advanceTimersByTimeAsync(20);
    expect(statuses.at(-1)).toBe("error");
    saver.retry();
    await vi.advanceTimersByTimeAsync(0);
    expect(saved).toEqual(["night"]);
    expect(statuses.at(-1)).toBe("saved");
  });
});

describe("light or dark is one choice for the whole app", () => {
  afterEach(() => localStorage.removeItem("mothli.theme"));
  const book = (theme: "paper" | "sepia" | "night") => ({ ...DEFAULT_READER_PREFERENCES, theme, font_size: "large" as const });

  test("a book saved light opens dark when the app is dark, keeping its own type", () => {
    localStorage.setItem("mothli.theme", "dark");
    expect(withAppTheme(book("paper"))).toEqual({ ...book("paper"), theme: "night" });
    expect(withAppTheme(book("sepia")).theme).toBe("night");
    expect(withAppTheme(book("night")).theme).toBe("night");
  });

  test("a book saved dark opens light when the app is light; sepia stays", () => {
    localStorage.setItem("mothli.theme", "light");
    expect(withAppTheme(book("night")).theme).toBe("paper");
    expect(withAppTheme(book("sepia")).theme).toBe("sepia");
    expect(withAppTheme(book("paper")).theme).toBe("paper");
  });

  test("with no choice saved, the book's own theme stands", () => {
    expect(withAppTheme(book("night")).theme).toBe("night");
  });
});
