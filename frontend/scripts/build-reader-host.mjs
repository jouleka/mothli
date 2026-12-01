// Builds the mobile apps' reader host page (reader-webview.md revision 3, 1.4-1.6, R11): ONE
// self-contained HTML file with the page's script, styles and fonts inlined, and its manifest.
//
//   node scripts/build-reader-host.mjs [--out <dir>]      (default: build/reader-host, git-ignored)
//
// Writes:
//   reader.html            the reader page: one inline module script under a hash-pinned CSP (meta tag)
//   import.html            the import host (1.7, R14): the web's FB2/MOBI converters, same bridge
//   reader.manifest.json   { protocol, commit, sha256, bytes, scriptHash, csp, features, import, ... }
//   reader.js.map, import.js.map   source maps, kept next to the manifest, never shipped (1.6)
//
// It does not touch the web build: its own Vite run (no config file, so none of the app's plugins),
// its own temporary output directory, nothing written under dist/. Non-EPUB adapters (PDF, MOBI,
// FB2, comics) are stubbed: both /epub routes serve the stored EPUB (1.4); a book of another kind
// fails to open, and the sanitizer refuses a book without foliate's EPUB loader hook anyway.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";
import { build as esbuild } from "esbuild";
import { build } from "vite";

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const outArg = args.indexOf("--out");
const out = resolve(frontend, outArg >= 0 ? args[outArg + 1] : "build/reader-host");
const quiet = args.includes("--quiet");
// A test build (the golden runner's): the page checks every message it sends against native's
// validators and names any it would have sent invalid. Never shipped: the manifest says so.
const checkOutgoing = args.includes("--check-outgoing");

// The protocol's constants, from the very file both sides import.
const protocolModule = await esbuild({
  entryPoints: [join(frontend, "src/reader/host/protocol.ts")],
  bundle: true, format: "esm", platform: "neutral", write: false, logLevel: "silent",
});
const { READER_PROTOCOL, REQUIRED_FEATURES } = await import(
  `data:text/javascript;base64,${Buffer.from(protocolModule.outputFiles[0].text).toString("base64")}`
);
// The section frames' WebRTC guard (frameGuard.ts, review S5), from the file the page imports: the
// reader page's policy allows exactly this script by its hash.
const guardModule = await esbuild({
  entryPoints: [join(frontend, "src/reader/host/frameGuard.ts")],
  bundle: true, format: "esm", platform: "neutral", write: false, logLevel: "silent",
});
const { FRAME_GUARD } = await import(`data:text/javascript;base64,${Buffer.from(guardModule.outputFiles[0].text).toString("base64")}`);
const guardHash = createHash("sha256").update(FRAME_GUARD).digest("base64");

function git(...command) {
  try {
    return execFileSync("git", command, { cwd: frontend, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch {
    return "";
  }
}
const head = git("rev-parse", "HEAD") || "unknown";
// Uncommitted changes under frontend/ make the build unreproducible from the commit alone: say so.
// A symlinked node_modules is untracked to git (the ignore pattern `node_modules/` matches only a
// directory) but is not source: it does not make the build dirty (review N3).
const dirty = git("status", "--porcelain", "--", ".").split("\n")
  .filter((line) => line && !/^\?\? (?:frontend\/)?node_modules$/.test(line)).length > 0;
const commit = dirty ? `${head}-dirty` : head;

const STUB = "\0mothli-reader-host-stub";
const STUBBED = /(?:^|\/)(pdf|mobi|fb2|comic-book|vendor\/fflate)\.js$/;
/** One page: its entry built by Vite into one inline script, under its hash-pinned policy. */
async function buildPage(entry, name, title, stubNonEpub, extraScripts = []) {
  const scratch = mkdtempSync(join(tmpdir(), "mothli-reader-host-"));
  try {
    await build({
      root: frontend,
      configFile: false,
      publicDir: false,
      logLevel: quiet ? "silent" : "warn",
      define: { __MOTHLI_COMMIT__: JSON.stringify(commit), __MOTHLI_CHECK_OUTGOING__: JSON.stringify(checkOutgoing) },
      plugins: stubNonEpub ? [{
        name: "mothli-reader-host-stub-non-epub",
        enforce: "pre",
        resolveId(source, importer) {
          return importer?.includes("vendor/foliate-js") && STUBBED.test(source) ? STUB : null;
        },
        load(id) {
          return id === STUB
            ? "export const makePDF = () => { throw new Error('Only EPUB books open here.') };\n"
              + "export const makeComicBook = makePDF; export const makeFB2 = makePDF; export const isMOBI = async () => false;\n"
              + "export class MOBI { open() { return makePDF(); } }\nexport const unzlibSync = makePDF;\n"
            : null;
        },
      }] : [],
      build: {
        target: "es2022",
        outDir: scratch,
        emptyOutDir: true,
        assetsInlineLimit: () => true, // fonts and every other asset as data: URIs
        cssCodeSplit: false,
        modulePreload: false,
        minify: true,
        sourcemap: true,
        copyPublicDir: false,
        reportCompressedSize: false,
        rollupOptions: {
          input: join(frontend, entry),
          output: { format: "es", inlineDynamicImports: true, entryFileNames: `${name}.js` },
          preserveEntrySignatures: false,
        },
      },
    });
    let js = readFileSync(join(scratch, `${name}.js`), "utf8").replace(/\n\/\/# sourceMappingURL=.*$/, "");
    // Inline in a <script>: no closing tag may appear inside it.
    js = js.replace(/<\/(script)/gi, "<\\/$1").replace(/<!--/g, "<\\!--");
    const scriptHash = createHash("sha256").update(js).digest("base64");
    // 1.5. The handler sends the policy as a header with its exact origin; the meta tag repeats it
    // with 'self' (one file for both platforms). `frame-ancestors` is header-only: browsers ignore it
    // in a meta tag (and say so in the console). It is not the spec's 'none': WebKit applies the
    // page's frame-ancestors to foliate's own blob: section frames, and with 'none' no book opens
    // (seen in Playwright WebKit; the web's policy says the same, vite.config.ts:10-12). Each
    // platform names its own origin, the narrowest form that lets those frames load: on iOS 26.5,
    // WKWebView under mothli-reader://reader opens no book with 'self' (the custom scheme's origin
    // does not match 'self'), and opens with the origin named (mothli-mobile reader-view device run,
    // 1 December 2026, A1). Android's https origin opens with 'self' (same run), which is kept.
    const policy = (connect, ancestors) => [
      "default-src 'none'", ["script-src", ...[scriptHash, ...extraScripts].map((hash) => `'sha256-${hash}'`)].join(" "), "style-src 'unsafe-inline' blob:",
      "img-src blob: data:", "font-src data: blob:", "media-src blob:", "frame-src blob:",
      `connect-src ${connect}`, "worker-src 'none'", "base-uri 'none'", "form-action 'none'", "object-src 'none'",
      ...(ancestors ? [`frame-ancestors ${ancestors}`] : []),
    ].join("; ");
    const meta = policy("'self'", null);
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="${meta}">
<meta name="referrer" content="no-referrer">
<title>${title}</title>
<style>html,body{margin:0;padding:0;height:100%;overflow:hidden;background:#fffdf7;-webkit-text-size-adjust:100%;text-size-adjust:100%}#holder{position:fixed;inset:0}foliate-view{display:block;width:100%;height:100%}</style>
</head><body><div id="holder" role="group" aria-label="Book pages"></div><script type="module">${js}</script></body></html>
`;
    return {
      html, map: readFileSync(join(scratch, `${name}.js.map`)), scriptHash, meta,
      header: {
        ios: policy("mothli-reader://reader/book/", "mothli-reader://reader"),
        android: policy("https://reader.mothli.invalid/book/", "'self'"),
      },
    };
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}

const reader = await buildPage("src/reader/host/reader.ts", "reader", "Mothli reader", true, [guardHash]);
const importer = await buildPage("src/reader/host/import.ts", "import", "Mothli import", false);
{
  const { html } = reader;
  mkdirSync(out, { recursive: true });
  writeFileSync(join(out, "reader.html"), html);
  writeFileSync(join(out, "reader.js.map"), reader.map);
  writeFileSync(join(out, "import.html"), importer.html);
  writeFileSync(join(out, "import.js.map"), importer.map);
  const manifest = {
    file: "reader.html",
    protocol: READER_PROTOCOL,
    commit,
    sha256: createHash("sha256").update(html).digest("hex"),
    bytes: Buffer.byteLength(html),
    gzipBytes: gzipSync(html).length,
    scriptHash: `sha256-${reader.scriptHash}`,
    // Allowed in the policy too: the first script of every (X)HTML section, which removes WebRTC
    // from the section's window and then itself (frameGuard.ts, review S5).
    frameGuardHash: `sha256-${guardHash}`,
    csp: { meta: reader.meta, header: reader.header },
    // 3.1 rule 9 and 5.13: what the page must have; `hello.features` reports them at run time.
    features: {
      required: [...REQUIRED_FEATURES],
      optional: ["highlightApi", "caretFromPoint"],
      minimumEngines: { ios: "17.4", androidSystemWebView: "117" },
      why: "foliate's epub.js calls Object.groupBy / Map.groupBy unguarded (vendor/foliate-js/epub.js:178, 200, 204, 206, 258)",
    },
    stubbed: ["pdf.js", "mobi.js", "fb2.js", "comic-book.js", "vendor/fflate.js"],
    // zip.js runs on the page's main thread (foliate configures useWebWorkers: false, view.js:33);
    // the bundle still holds its worker paths, which worker-src 'none' refuses (review N4).
    workers: "none",
    import: {
      file: "import.html",
      sha256: createHash("sha256").update(importer.html).digest("hex"),
      bytes: Buffer.byteLength(importer.html),
      gzipBytes: gzipSync(importer.html).length,
      scriptHash: `sha256-${importer.scriptHash}`,
      csp: { meta: importer.meta, header: importer.header },
    },
    ...(checkOutgoing ? { testBuild: "checks its outgoing messages (--check-outgoing): not for shipping" } : {}),
    builtAt: null, // left out on purpose: the same commit builds the same bytes
  };
  writeFileSync(join(out, "reader.manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
  if (!quiet) console.log(JSON.stringify({ out, bytes: manifest.bytes, gzipBytes: manifest.gzipBytes, sha256: manifest.sha256, import: manifest.import.bytes, commit }, null, 2));
}
