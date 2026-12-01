import garamondUrl from "@fontsource/eb-garamond/files/eb-garamond-latin-400-normal.woff2?url";
import garamondItalicUrl from "@fontsource/eb-garamond/files/eb-garamond-latin-400-italic.woff2?url";
import garamondMediumUrl from "@fontsource/eb-garamond/files/eb-garamond-latin-500-normal.woff2?url";
import type { FontSizePreset, LineHeightPreset, ReaderPreferences, ReaderTheme, TypefacePreset } from "./readerPreferenceState";

// The preferences as data (types, normalizing, the theme, the cache, the saver) live in
// readerPreferenceState.ts, which has no asset imports; everything there is re-exported here.
export * from "./readerPreferenceState";

const FONT_SIZE: Record<FontSizePreset, string> = {
  small: "112%",
  book: "128%",
  large: "144%",
  "x-large": "162%",
};
const LINE_HEIGHT: Record<LineHeightPreset, string> = {
  compact: "1.4",
  comfortable: "1.6",
  relaxed: "1.8",
};
const TYPEFACE: Record<TypefacePreset, string | null> = {
  publisher: null,
  serif: '"EB Garamond", Georgia, "Times New Roman", serif',
  sans: 'system-ui, -apple-system, "Segoe UI", sans-serif',
};
export const READER_THEME_COLORS = {
  paper: {
    background: "#fffdf7",
    text: "#2a251e",
    link: "#7a1f2b",
    selection: "#f3e3a6",
    scheme: "light",
  },
  sepia: {
    background: "#f1e6cb",
    text: "#34281b",
    link: "#7a1f2b",
    selection: "#ecd58e",
    scheme: "light",
  },
  night: {
    background: "#1e1a15",
    text: "#e0d5bf",
    link: "#e9cf93",
    selection: "#5a4d22",
    scheme: "dark",
  },
} as const;

function themeRules(theme: ReaderTheme): string {
  const rules = (name: Exclude<ReaderTheme, "system">) => {
    const colors = READER_THEME_COLORS[name];
    return `
      html { color-scheme: ${colors.scheme}; background: ${colors.background} !important; color: ${colors.text} !important; }
      body { background: ${colors.background} !important; color: ${colors.text} !important; }
      a:link, a:visited { color: ${colors.link} !important; }
      ::selection { background: ${colors.selection}; color: inherit; }
      ::highlight(mothli-names) { text-decoration: underline dotted ${colors.link}; }
    `;
  };
  if (theme !== "system") return rules(theme);
  return `${rules("paper")} @media (prefers-color-scheme: dark) { ${rules("night")} }`;
}

function absolute(url: string) {
  try {
    return new URL(url, typeof location !== "undefined" ? location.href : "http://localhost/").href;
  } catch {
    return url;
  }
}

export function buildBookStyles(preferences: ReaderPreferences): string {
  const typeface = TYPEFACE[preferences.typeface];
  return `
    @namespace epub "http://www.idpf.org/2007/ops";
    @font-face { font-family: "EB Garamond"; font-style: normal; font-weight: 400; font-display: swap; src: url("${absolute(garamondUrl)}") format("woff2"); }
    @font-face { font-family: "EB Garamond"; font-style: italic; font-weight: 400; font-display: swap; src: url("${absolute(garamondItalicUrl)}") format("woff2"); }
    @font-face { font-family: "EB Garamond"; font-style: normal; font-weight: 500 700; font-display: swap; src: url("${absolute(garamondMediumUrl)}") format("woff2"); }
    html { font-family: "EB Garamond", Georgia, serif; }
    ${themeRules(preferences.theme)}
    html { font-size: ${FONT_SIZE[preferences.font_size]} !important; }
    ${typeface ? `html, body { font-family: ${typeface} !important; }` : ""}
    p, li, blockquote, dd {
      line-height: ${LINE_HEIGHT[preferences.line_height]} !important;
      hanging-punctuation: allow-end last;
      widows: 2;
      orphans: 2;
    }
    pre { white-space: pre-wrap !important; }
    aside[epub|type~="endnote"], aside[epub|type~="footnote"],
    aside[epub|type~="note"], aside[epub|type~="rearnote"] { display: none; }
  `;
}

export function readerLayoutAttributes(
  preferences: ReaderPreferences,
): Record<"max-inline-size" | "margin" | "gap", string> {
  return {
    "max-inline-size": { narrow: "560px", balanced: "720px", wide: "860px" }[
      preferences.measure
    ],
    margin: { compact: "24px", balanced: "48px", generous: "72px" }[
      preferences.margins
    ],
    gap: { compact: "4%", balanced: "7%", generous: "10%" }[
      preferences.margins
    ],
  };
}

export type PreferenceRenderer = {
  setStyles?: (styles: string) => void;
  setAttribute: (name: string, value: string) => void;
};

/** Foliate owns page motion inside its shadow root, so the shell's CSS cannot disable it. */
export function bindReaderMotion(
  renderer: Pick<HTMLElement, "setAttribute" | "removeAttribute">,
): () => void {
  const preference =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : null;
  const update = () => {
    if (preference?.matches) renderer.removeAttribute("animated");
    else renderer.setAttribute("animated", "");
  };
  update();
  preference?.addEventListener("change", update);
  return () => preference?.removeEventListener("change", update);
}

export function applyReaderPreferences(
  renderer: PreferenceRenderer,
  preferences: ReaderPreferences,
): void {
  const layout = readerLayoutAttributes(preferences);
  // Foliate explicitly re-renders on max-inline-size. Set gap/margin first so that final render sees
  // the complete geometry rather than requiring a later resize to pick up those two attributes.
  renderer.setAttribute("gap", layout.gap);
  renderer.setAttribute("margin", layout.margin);
  renderer.setAttribute("max-inline-size", layout["max-inline-size"]);
  renderer.setStyles?.(buildBookStyles(preferences));
}
