/** The signed-in views (reader, shelf, free library, history) load their code after the page, but
 * their stylesheets must stay in main.tsx, so the cascade keeps its order and the theme files at
 * the end still win. This fails when one of those views starts importing a stylesheet main.tsx
 * does not list. */
import { readFileSync, statSync } from "node:fs";
import { dirname, join, normalize, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname);
const IMPORT = /^\s*import\s+(type\s+)?(?:[^"']*?from\s+)?["']([^"']+)["']/gm;

function resolve(from: string, spec: string): string | null {
  if (!spec.startsWith(".")) return null;
  const base = normalize(join(dirname(from), spec));
  for (const candidate of [base, `${base}.ts`, `${base}.tsx`, `${base}/index.ts`, `${base}/index.tsx`]) {
    if (statSync(candidate, { throwIfNoEntry: false })?.isFile()) return candidate;
  }
  return null;
}

function stylesheetsOf(entry: string, seen = new Set<string>()): string[] {
  if (seen.has(entry)) return [];
  seen.add(entry);
  if (entry.endsWith(".css")) return [entry];
  const found: string[] = [];
  for (const match of readFileSync(entry, "utf8").matchAll(IMPORT)) {
    if (match[1]) continue;
    const target = resolve(entry, match[2]);
    if (target) found.push(...stylesheetsOf(target, seen));
  }
  return found;
}

describe("main.tsx", () => {
  const main = readFileSync(join(SRC, "main.tsx"), "utf8");
  const listed = new Set(
    [...main.matchAll(IMPORT)]
      .map((match) => match[2])
      .filter((spec) => spec.endsWith(".css") && spec.startsWith("."))
      .map((spec) => normalize(join(SRC, spec))),
  );

  it.each(["reader/ReaderPage.tsx", "shelf/Shelf.tsx", "library/FreeLibrary.tsx", "history/ReadingHistory.tsx"])(
    "lists every stylesheet %s imports",
    (view) => {
      const missing = stylesheetsOf(join(SRC, view)).filter((sheet) => !listed.has(sheet));
      expect(missing.map((sheet) => relative(SRC, sheet))).toEqual([]);
    },
  );

  it("loads those views only when they are drawn", () => {
    for (const view of ["./reader/ReaderPage", "./shelf/Shelf", "./library/FreeLibrary", "./history/ReadingHistory"]) {
      expect(main).not.toMatch(new RegExp(`^import [^;]*from "${view}";`, "m"));
      expect(main).toContain(`import("${view}")`);
    }
  });
});
