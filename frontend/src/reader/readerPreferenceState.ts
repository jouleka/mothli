/** The reader's type, layout and theme as data: the allowed values, how a stored or remote value
 * is read, the app-wide light or dark, the per-book cache, and the serialized save. Plain
 * TypeScript with no asset imports, so the reader core's host-side session (`core/session.ts`) can
 * be bundled anywhere (review S1). What the page draws from these (fonts, book styles, layout
 * attributes, motion) is `readerPreferences.ts`, which re-exports all of this. */
import { browserStore } from "./browserStore";
import type { KeyValueStore } from "./core/ports";

export type FontSizePreset = "small" | "book" | "large" | "x-large";
export type LineHeightPreset = "compact" | "comfortable" | "relaxed";
export type MeasurePreset = "narrow" | "balanced" | "wide";
export type ReaderTheme = "paper" | "sepia" | "night" | "system";
export type MarginPreset = "compact" | "balanced" | "generous";
export type TypefacePreset = "publisher" | "serif" | "sans";

export type ReaderPreferences = {
  font_size: FontSizePreset;
  line_height: LineHeightPreset;
  measure: MeasurePreset;
  theme: ReaderTheme;
  margins: MarginPreset;
  typeface: TypefacePreset;
  preference_version: number;
};

export type PreferenceSaveStatus = "saved" | "pending" | "saving" | "error";

export const DEFAULT_READER_PREFERENCES: ReaderPreferences = {
  font_size: "book",
  line_height: "comfortable",
  measure: "balanced",
  theme: "paper",
  margins: "balanced",
  typeface: "publisher",
  preference_version: 0,
};

const ALLOWED = {
  font_size: new Set(["small", "book", "large", "x-large"]),
  line_height: new Set(["compact", "comfortable", "relaxed"]),
  measure: new Set(["narrow", "balanced", "wide"]),
  theme: new Set(["paper", "sepia", "night", "system"]),
  margins: new Set(["compact", "balanced", "generous"]),
  typeface: new Set(["publisher", "serif", "sans"]),
} as const;

export function normalizeReaderPreferences(value: unknown): ReaderPreferences {
  if (!value || typeof value !== "object")
    return { ...DEFAULT_READER_PREFERENCES };
  const input = value as Record<string, unknown>;
  const normalized = { ...DEFAULT_READER_PREFERENCES } as Record<
    string,
    unknown
  >;
  for (const [key, values] of Object.entries(ALLOWED)) {
    if (typeof input[key] === "string" && values.has(input[key] as never))
      normalized[key] = input[key];
  }
  normalized.preference_version =
    Number.isSafeInteger(input.preference_version) &&
    Number(input.preference_version) >= 0
      ? Number(input.preference_version)
      : 0;
  return normalized as ReaderPreferences;
}

const cacheKey = (bookId: string) => `litlet.reader-preferences:${bookId}`;

/** Light or dark is one choice for the whole app (the shelf's switch, the reader's moon), kept on
 * this device as `mothli.theme`; each book keeps only its own type and layout. A book saved in the
 * other brightness opens in the app's: night when the app is dark, paper when it is light (sepia,
 * a light page, stays). Without a saved choice the book's own theme stands. Kept in this browser's
 * `localStorage` unless a host passes its own store, as are the cached preferences below. */
export function withAppTheme(preferences: ReaderPreferences, store: KeyValueStore = browserStore): ReaderPreferences {
  let app: string | null = null;
  try {
    app = store.getItem("mothli.theme");
  } catch {
    return preferences;
  }
  if (app !== "dark" && app !== "light") return preferences;
  const systemDark =
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)").matches
      : false;
  const dark = preferences.theme === "night" || (preferences.theme === "system" && systemDark);
  if (app === "dark" && !dark) return { ...preferences, theme: "night" };
  if (app === "light" && dark) return { ...preferences, theme: "paper" };
  return preferences;
}

export function readCachedReaderPreferences(
  bookId: string,
  store: KeyValueStore = browserStore,
  initialTheme: ReaderTheme = DEFAULT_READER_PREFERENCES.theme,
): ReaderPreferences {
  try {
    const saved = store.getItem(cacheKey(bookId));
    if (saved) return normalizeReaderPreferences(JSON.parse(saved));
  } catch {
    // Storage can be disabled or contain an unreadable value.
  }
  return { ...DEFAULT_READER_PREFERENCES, theme: initialTheme };
}

export function cacheReaderPreferences(
  bookId: string,
  preferences: ReaderPreferences,
  store: KeyValueStore = browserStore,
): void {
  try {
    store.setItem(cacheKey(bookId), JSON.stringify(preferences));
  } catch {
    // The server remains authoritative when storage is disabled or full.
  }
}

/** Serialized debounce for whole-object preference writes; newer UI choices coalesce safely. */
export class ReaderPreferenceSaver {
  private timer: ReturnType<typeof setTimeout> | undefined;
  private pending: ReaderPreferences | null = null;
  private inFlight = false;
  private closed = false;
  private closing = false;

  constructor(
    private readonly put: (preferences: ReaderPreferences) => Promise<void>,
    private readonly delayMs = 350,
    private readonly onStatus: (
      status: PreferenceSaveStatus,
    ) => void = () => {},
  ) {}

  schedule(preferences: ReaderPreferences): void {
    if (this.closed || this.closing) return;
    this.pending = preferences;
    clearTimeout(this.timer);
    this.onStatus("pending");
    this.timer = setTimeout(() => void this.fire(), this.delayMs);
  }

  retry(): void {
    if (!this.pending || this.closed || this.inFlight) return;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.fire(), 0);
  }

  flush(): void {
    if (this.pending && !this.inFlight && !this.closed) void this.fire();
  }

  dispose(): void {
    this.closed = true;
    clearTimeout(this.timer);
    this.timer = undefined;
    this.pending = null;
  }

  /** Finish the in-flight write and one latest queued value, then release the saver. */
  drainAndDispose(): void {
    this.closing = true;
    clearTimeout(this.timer);
    this.timer = undefined;
    if (this.pending && !this.inFlight) void this.fire();
    else if (!this.inFlight) this.closed = true;
  }

  private async fire(): Promise<void> {
    clearTimeout(this.timer);
    this.timer = undefined;
    if (this.closed || this.inFlight || !this.pending) return;
    const value = this.pending;
    this.pending = null;
    this.inFlight = true;
    this.onStatus("saving");
    try {
      await this.put(value);
      if (this.closed) return;
      this.inFlight = false;
      if (this.pending) this.timer = setTimeout(() => void this.fire(), 0);
      else {
        this.onStatus("saved");
        if (this.closing) this.closed = true;
      }
    } catch {
      if (this.closed) return;
      this.inFlight = false;
      if (this.closing) {
        this.pending = null;
        this.closed = true;
        return;
      }
      this.pending ??= value;
      this.onStatus("error");
    }
  }
}
