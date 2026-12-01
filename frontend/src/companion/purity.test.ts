// @vitest-environment node
/** Keeps the companion core free of browser code, so the mobile apps can run it unchanged:
 * 1. it type-checks with plain ES2022 and no browser or Node types (`tsconfig.companion.json`);
 * 2. no file here but `web.ts` imports React or code outside this folder, or touches `window`,
 *    `document`, `localStorage`, `sessionStorage`, `navigator` or `fetch`. */
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import ts from "typescript";
import { describe, expect, test } from "vitest";

const HERE = __dirname;
const FRONTEND = join(HERE, "..", "..");
const BROWSER_ONLY = new Set(["web.ts", "purity.test.ts"]);

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? sources(join(dir, entry.name)) : entry.name.endsWith(".ts") ? [join(dir, entry.name)] : []);
}
/** The code without its comments, so prose about the web's ports does not count. */
function code(file: string): string {
  return readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
}

describe("companion core purity", () => {
  test("type-checks with no browser types", () => {
    const configPath = join(FRONTEND, "tsconfig.companion.json");
    const config = ts.readConfigFile(configPath, ts.sys.readFile);
    const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, dirname(configPath));
    expect(parsed.fileNames.map((file) => relative(HERE, file))).not.toContain("web.ts");
    const program = ts.createProgram(parsed.fileNames, parsed.options);
    const problems = ts.getPreEmitDiagnostics(program).map((diagnostic) =>
      ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n"));
    expect(problems).toEqual([]);
  }, 60_000);

  const files = sources(HERE).filter((file) => !BROWSER_ONLY.has(relative(HERE, file)));
  test.each(files.map((file) => relative(HERE, file)))("%s uses no browser code", (name) => {
    const text = code(join(HERE, name));
    const imports = [...text.matchAll(/\bfrom\s+["']([^"']+)["']|\bimport\s*\(\s*["']([^"']+)["']/g)].map((match) => match[1] ?? match[2]);
    const outside = imports.filter((spec) => {
      if (spec === "vitest" && name.endsWith(".test.ts")) return false;
      if (!spec.startsWith(".")) return true; // a package: React, or anything else
      return relative(HERE, join(dirname(join(HERE, name)), spec)).startsWith("..");
    });
    expect(outside, "imports from outside src/companion").toEqual([]);
    expect(imports.filter((spec) => spec.endsWith("/web") || spec === "./web"), "imports web.ts").toEqual([]);
    const found = text.match(/\b(window|document|localStorage|sessionStorage|navigator)\b|\bfetch\s*\(/g) ?? [];
    expect(found, "browser globals").toEqual([]);
  });
});
