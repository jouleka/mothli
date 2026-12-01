// @vitest-environment node
/** Keeps the reader core free of React and of the browser's network and storage, so a host other
 * than the web page can run it with its own ports (reader-webview.md 4.3, review R10):
 * 1. it type-checks with `tsconfig.reader-core.json`: ES2022 and the DOM, no JSX, no Node types;
 * 2. nothing it imports at run time, however indirectly, is React or a component (`.tsx`);
 * 3. no file here but `web.ts` touches `window`, `localStorage`, `sessionStorage`, `navigator` or
 *    `fetch`, imports `web.ts`, or imports React; only `engine.ts` touches `document`;
 * 4. the host-side half (session, relocation, placing) bundles outside Vite with no asset loaders,
 *    and nothing it runs, however indirectly, touches browser storage or the network but the web's
 *    default store (README.md, "The two halves").
 * The core's `import type`s of `api.ts`'s wire types bring `@types/react` into the type-check, only
 * because `api.ts` imports `ui/mothliStanding.ts`; (1) checks that this is the only way in. */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, normalize, relative } from "node:path";
import ts from "typescript";
import { describe, expect, test } from "vitest";

const HERE = __dirname;
const FRONTEND = join(HERE, "..", "..", "..");
const SRC = join(FRONTEND, "src");
const WEB_ONLY = new Set(["web.ts"]);
const DOM_ALLOWED = new Set(["engine.ts"]);

const sources = readdirSync(HERE).filter((name) => name.endsWith(".ts") && !name.endsWith(".test.ts"));
/** The code without its comments, so prose about the web's ports does not count. */
function code(file: string): string {
  return readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
}
function resolve(from: string, spec: string): string | null {
  if (!spec.startsWith(".")) return null;
  const base = normalize(join(dirname(from), spec));
  for (const candidate of [base, `${base}.ts`, `${base}.tsx`, `${base}/index.ts`]) {
    if (statSync(candidate, { throwIfNoEntry: false })?.isFile()) return candidate;
  }
  return null;
}
/** An import clause naming only types: `{ type A, type B as C }`. The text between the braces is
 * split on commas and each specifier matched on its own, so the check is linear (the single
 * regular expression it replaces backtracked exponentially: CodeQL js/redos). */
function onlyTypes(clause: string): boolean {
  if (!clause.startsWith("{") || !clause.endsWith("}")) return false;
  const specifiers = clause.slice(1, -1).split(",").map((specifier) => specifier.trim()).filter(Boolean);
  return specifiers.length > 0 && specifiers.every((specifier) => /^type\s+[\w$]+(?:\s+as\s+[\w$]+)?$/.test(specifier));
}

/** Imports that run: static ones that are not `import type`/`export type`, and dynamic ones. */
function runtimeImports(file: string): string[] {
  const text = code(file);
  const found: string[] = [];
  for (const match of text.matchAll(/^\s*(import|export)\s+(type\s+)?([^;]*?)\s*from\s*["']([^"']+)["']/gm)) {
    if (match[2]) continue;
    if (match[1] === "export" && !/^\*|^\{/.test(match[3])) continue;
    if (onlyTypes(match[3])) continue;
    found.push(match[4]);
  }
  for (const match of text.matchAll(/^\s*import\s+["']([^"']+)["']/gm)) found.push(match[1]);
  for (const match of text.matchAll(/\bimport\s*\(\s*["']([^"']+)["']\s*\)/g)) found.push(match[1]);
  return found;
}

describe("an import clause of types only", () => {
  test.each([
    ["{ type A }", true], ["{type A}", true], ["{ type A, type B as C }", true], ["{ type A, }", true],
    ["{\n  type A,\n  type $B as _c,\n}", true],
    ["{ A }", false], ["{ type A, B }", false], ["{}", false], ["{ , }", false], ["A", false], ["* as ns", false],
    // Not TypeScript (no comma): the old expression took it for types only; now it counts as an import that runs.
    ["{ type A type B }", false],
  ])("%j: %s", (clause, types) => {
    expect(onlyTypes(clause)).toBe(types);
  });

  test("is linear: a long clause that fails is answered at once", () => {
    const started = Date.now();
    expect(onlyTypes(`{${" type a ".repeat(5000)}x`)).toBe(false);
    expect(Date.now() - started).toBeLessThan(200);
  });
});

describe("reader core purity", () => {
  test("type-checks with the DOM and no JSX, and reaches React's types only through api.ts", () => {
    const configPath = join(FRONTEND, "tsconfig.reader-core.json");
    const config = ts.readConfigFile(configPath, ts.sys.readFile);
    const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, dirname(configPath));
    expect(parsed.fileNames.map((file) => relative(HERE, file))).not.toContain("web.ts");
    const program = ts.createProgram(parsed.fileNames, parsed.options);
    const problems = ts.getPreEmitDiagnostics(program).map((diagnostic) =>
      ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n"));
    expect(problems).toEqual([]);
    const ours = program.getSourceFiles().map((file) => file.fileName).filter((name) => name.startsWith(SRC));
    expect(ours.filter((name) => name.endsWith(".tsx")), "components in the core's type-check").toEqual([]);
    const importingReact = ours.filter((name) => /from\s+["']react["']/.test(readFileSync(name, "utf8")));
    expect(importingReact.map((name) => relative(SRC, name))).toEqual(["ui/mothliStanding.ts"]);
  }, 60_000);

  test("nothing it runs is React or a component", () => {
    const seen = new Set<string>();
    const packages = new Set<string>();
    const visit = (file: string) => {
      if (seen.has(file)) return;
      seen.add(file);
      if (!/\.(ts|js)$/.test(file)) return;
      for (const spec of runtimeImports(file)) {
        const target = resolve(file, spec);
        if (target) visit(target);
        else if (!spec.startsWith(".")) packages.add(spec.split("?")[0]);
      }
    };
    for (const name of sources.filter((name) => !WEB_ONLY.has(name))) visit(join(HERE, name));
    const reached = [...seen].map((file) => relative(SRC, file));
    expect(reached.filter((name) => name.endsWith(".tsx")), "components").toEqual([]);
    expect(reached, "the web's ports").not.toContain("reader/core/web.ts");
    expect(reached, "the app's API client").not.toContain("api.ts");
    expect([...packages].filter((name) => /^react(-dom)?(\/|$)/.test(name)), "React").toEqual([]);
  });

  // Review S1: the host-side half must load outside Vite (a native host's bundler), so nothing it
  // runs may import an asset (`?url` fonts, CSS). esbuild with no loaders fails on any.
  const HOST_SIDE = ["session.ts", "relocation.ts", "placing.ts"];
  test("the host-side half bundles outside Vite, and reaches browser storage only through the web's default", async () => {
    const { build } = await import("esbuild");
    const result = await build({
      entryPoints: HOST_SIDE.map((name) => join(HERE, name)),
      bundle: true, platform: "neutral", format: "esm", write: false, outdir: "out", metafile: true, logLevel: "silent",
    });
    const inputs = Object.keys(result.metafile.inputs).map((input) => normalize(join(FRONTEND, input)));
    expect(inputs.filter((input) => !/\.(ts|js)$/.test(input)), "assets").toEqual([]);
    expect(inputs.map((input) => relative(SRC, input)), "the page half").not.toContain("reader/core/engine.ts");
    // `browserStore.ts` is the web's default store; the core always passes the host's own.
    for (const input of inputs.filter((file) => !file.endsWith("browserStore.ts"))) {
      const text = code(input).replace(/typeof window !== "undefined" && typeof window\.matchMedia === "function"\s*\?\s*window\.matchMedia/g, "");
      const found = text.match(/\b(window|localStorage|sessionStorage|document|navigator)\b|\bfetch\s*\(/g) ?? [];
      expect(found, relative(SRC, input)).toEqual([]);
    }
  }, 60_000);

  test.each(sources.filter((name) => !WEB_ONLY.has(name)))("%s uses no browser storage, network or window", (name) => {
    const text = code(join(HERE, name));
    const imports = [...text.matchAll(/\bfrom\s+["']([^"']+)["']|\bimport\s*\(\s*["']([^"']+)["']/g)].map((match) => match[1] ?? match[2]);
    expect(imports.filter((spec) => spec === "react" || spec.startsWith("react/") || spec === "react-dom"), "React").toEqual([]);
    expect(imports.filter((spec) => spec === "./web"), "imports web.ts").toEqual([]);
    const found = text.match(/\b(window|localStorage|sessionStorage|navigator)\b|\bfetch\s*\(/g) ?? [];
    expect(found, "browser globals").toEqual([]);
    if (!DOM_ALLOWED.has(name)) expect(text.match(/\bdocument\b/g) ?? [], "the DOM").toEqual([]);
  });
});
