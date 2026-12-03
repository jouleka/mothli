// The reader host's golden runner (reader-webview.md 7.4 suites 1-2 on desktop engines; R11):
//
//   PLAYWRIGHT_MODULE=/path/to/node_modules/playwright/index.mjs \
//     node scripts/golden-reader-host.mjs [--update] [--engines chromium,webkit] [--only <name>]
//       [--repeat N [--probe] [--ungated] [--section-delay ms] [--report file]]
//
// --repeat runs each matching script N times on both paths and checks them against each other,
// against the stored golden and against the barrier property; --probe uses the short probe
// scripts; --ungated restores the old wall-clock turns and race and --section-delay slows the host
// path's book reads, both to reproduce the race the gated runner removes.
//
// --touch-lab drives the host page alone at two phones' screens with touch input (iPhone 17 Pro
// 402x874 at 3x; an Android 1080x2400 at 420 dpi), the app's tap zones standing in for native, and
// logs every relocation: taps to a section's end and across it by default. Its environment
// variables pick another experiment: TOUCH_LAB_MID (a turn and a touch's snap in either order),
// TOUCH_LAB_LOCK=<ms> (a crossing turn, a slow section load and a snap <ms> later; with
// TOUCH_LAB_RAW=1 foliate's own snap, past the engine's guard), TOUCH_LAB_NAMES (taps on names at
// their left, middle and right), TOUCH_LAB_RESTORE (what a reopened book announces and sends).
// --runner-only rebuilds the runner alone (the host page and the web harness as last built).
//
// 1. builds a test build of the host page (scripts/build-reader-host.mjs --check-outgoing, into
//    build/golden-reader-host);
// 2. builds the web harness (golden/reader-host/web-harness: the real ReaderPage) into
//    build/golden-web-harness, with its own Vite run (no app config, nothing under dist/);
// 3. bundles golden/reader-host/run.ts with esbuild for Node (the native half of the reader with it:
//    the protocol client, the bridged page and the web's ReaderSession), and runs it.
// Playwright and its browsers are not dependencies of this package: point PLAYWRIGHT_MODULE at an
// installed copy (its browsers must already be in the Playwright cache; nothing is downloaded).
// Goldens: golden/reader-host/goldens/<engine>/<fixture>.<script>.json. Report: build/golden-report.json.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import react from "@vitejs/plugin-react";
import { build as esbuild } from "esbuild";
import { build } from "vite";

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const value = (flag, fallback) => (args.includes(flag) ? args[args.indexOf(flag) + 1] : fallback);
const playwright = value("--playwright", process.env.PLAYWRIGHT_MODULE);
if (!playwright || !existsSync(playwright)) {
  console.error("Set PLAYWRIGHT_MODULE (or --playwright) to an installed playwright/index.mjs.");
  process.exit(2);
}

// A test build of the host page (it checks what it sends: --check-outgoing), in a directory of its
// own so build/reader-host keeps the shippable build and its manifest.
const hostOut = join(frontend, "build/golden-reader-host");
// --runner-only: rebuild the runner alone (the host page and the web harness as last built).
const buildPages = !args.includes("--no-build") && !args.includes("--runner-only");
if (buildPages)
  execFileSync(process.execPath, [join(frontend, "scripts/build-reader-host.mjs"), "--out", hostOut, "--quiet", "--check-outgoing"], { stdio: "inherit" });

const harnessRoot = join(frontend, "golden/reader-host/web-harness");
const harnessOut = join(frontend, "build/golden-web-harness");
const realAsk = join(frontend, "src/reader/AskTheBook");
if (buildPages) await build({
  root: harnessRoot,
  configFile: false,
  publicDir: false,
  logLevel: "warn",
  plugins: [react(), {
    name: "golden-ask-stub",
    enforce: "pre",
    // ReaderPage's chat panel becomes the stub that hands the runner the barrier; everything else,
    // including the stub's own re-export of the real module, resolves as usual.
    async resolveId(source, importer) {
      if (source === "./AskTheBook" && importer?.endsWith("src/reader/ReaderPage.tsx"))
        return join(harnessRoot, "AskTheBookStub.tsx");
      if (source.endsWith("src/reader/AskTheBook") && importer?.endsWith("AskTheBookStub.tsx"))
        return `${realAsk}.tsx`;
      return null;
    },
  }],
  build: { outDir: harnessOut, emptyOutDir: true, target: "es2022", minify: false, sourcemap: false, reportCompressedSize: false },
});

const runnerOut = join(frontend, "build/golden-runner");
mkdirSync(runnerOut, { recursive: true });
if (!args.includes("--no-build")) await esbuild({
  entryPoints: [join(frontend, "golden/reader-host/run.ts")],
  bundle: true, platform: "node", format: "esm", target: "node22", outfile: join(runnerOut, "run.mjs"), logLevel: "warning",
});

const commit = (() => {
  try {
    const head = execFileSync("git", ["rev-parse", "HEAD"], { cwd: frontend, encoding: "utf8" }).trim();
    const dirty = execFileSync("git", ["status", "--porcelain", "--", "."], { cwd: frontend, encoding: "utf8" }).trim() !== "";
    return dirty ? `${head}-dirty` : head;
  } catch {
    return "unknown";
  }
})();
const sourceTree = (() => {
  try {
    const clean = execFileSync("git", ["status", "--porcelain", "--", "src"], { cwd: frontend, encoding: "utf8" }).trim() === "";
    return clean ? execFileSync("git", ["rev-parse", "HEAD:frontend/src"], { cwd: frontend, encoding: "utf8" }).trim() : "uncommitted";
  } catch {
    return "unknown";
  }
})();
process.env.GOLDEN_OPTIONS = JSON.stringify({
  playwright: pathToFileURL(playwright).href,
  hostHtml: join(hostOut, "reader.html"),
  harness: harnessOut,
  fixtures: join(frontend, "golden/reader-host/fixtures"),
  goldens: join(frontend, "golden/reader-host/goldens"),
  report: value("--report", join(frontend, "build/golden-report.json")),
  commit,
  sourceTree,
  repeat: Number(value("--repeat", "0")) || undefined,
  ungated: args.includes("--ungated"),
  sectionDelay: Number(value("--section-delay", "0")) || undefined,
  probe: args.includes("--probe"),
  update: args.includes("--update"),
  engines: value("--engines", "chromium,webkit").split(","),
  only: value("--only", undefined),
  touchLab: args.includes("--touch-lab"),
});
await import(pathToFileURL(join(runnerOut, "run.mjs")).href);
