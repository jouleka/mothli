// @vitest-environment node
/** What the mobile app imports from this folder bundles with a plain bundler outside Vite (as
 * Metro would see it): esbuild, neutral platform, no asset loaders. The protocol module has no
 * imports at all; the native half (client, bridged page, the session it drives) reaches no DOM,
 * no browser storage and no network, and never the page half (engine, host page, sanitizer). */
import { readFileSync } from "node:fs";
import { join, normalize, relative } from "node:path";
import { describe, expect, test } from "vitest";

const HERE = __dirname;
const FRONTEND = join(HERE, "..", "..", "..");
const SRC = join(FRONTEND, "src");
const code = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

describe("the native half bundles anywhere", () => {
  test("protocol.ts imports nothing and uses no DOM type", () => {
    const text = code(readFileSync(join(HERE, "protocol.ts"), "utf8"));
    expect(text).not.toMatch(/^\s*import\s/m);
    expect(text).not.toMatch(/\b(Document|Element|Range|HTMLElement|Window|Blob|window|document)\b/);
  });

  test("client, bridged page and session: esbuild, neutral platform, no loaders", async () => {
    const { build } = await import("esbuild");
    const result = await build({
      entryPoints: ["protocol.ts", "client.ts", "bridgedPage.ts"].map((name) => join(HERE, name)),
      bundle: true, platform: "neutral", format: "esm", target: "es2020", write: false, outdir: "out",
      metafile: true, logLevel: "silent",
    });
    const inputs = Object.keys(result.metafile.inputs).map((input) => relative(SRC, normalize(join(FRONTEND, input))));
    expect(inputs.filter((input) => !/\.(ts|js)$/.test(input)), "assets").toEqual([]);
    for (const page of ["reader/core/engine.ts", "reader/host/page.ts", "reader/host/bridge.ts", "reader/core/sanitize.ts", "reader/readerPreferences.ts", "api.ts"])
      expect(inputs, "the page half").not.toContain(page);
    expect(inputs).toContain("reader/core/session.ts");
    expect(inputs).toContain("reader/reporter.ts");
    for (const input of inputs.filter((file) => !file.endsWith("browserStore.ts"))) {
      const text = code(readFileSync(join(SRC, input), "utf8"))
        .replace(/typeof window !== "undefined" && typeof window\.matchMedia === "function"\s*\?\s*window\.matchMedia/g, "");
      expect(text.match(/\b(window|localStorage|sessionStorage|document|navigator)\b|\bfetch\s*\(/g) ?? [], input).toEqual([]);
    }
    const bytes = result.outputFiles.reduce((total, file) => total + file.contents.length, 0);
    expect(bytes).toBeGreaterThan(10_000);
  }, 60_000);
});
