// After `vite build`: the public pages written out as plain HTML (src/public/prerender.tsx), into
// prerendered/public-pages.json, which the backend image carries and fills in at each request
// (backend/app/hosted/public_pages.py); and the guides and comparisons, the free library's book
// pages with their author and collection pages, sitemap.xml, robots.txt and llms.txt (src/public/guides/render.tsx), into dist/, which the
// proxy serves as they are. Run by
// `npm run build`; nothing here runs on the server.
//
// The app's components are drawn in a browser-like setting (jsdom, as the tests use) at the
// address "/", signed out, online, with nothing remembered on the device: what a first visitor's
// browser draws.
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import { createServer } from "vite";

const here = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const dom = new JSDOM("<!doctype html><html><head></head><body></body></html>", { url: "https://mothli.invalid/" });
for (const name of ["window", "document", "navigator", "location", "history", "sessionStorage", "localStorage"]) {
  Object.defineProperty(globalThis, name, { value: dom.window[name], configurable: true, writable: true });
}

const server = await createServer({
  root: here,
  logLevel: "error",
  appType: "custom",
  server: { middlewareMode: true, hmr: false },
  optimizeDeps: { noDiscovery: true, include: [] },
});
try {
  const { prerender } = await server.ssrLoadModule("/src/public/prerender.tsx");
  const assets = readdirSync(resolve(here, "dist/assets"));
  // Start the heading and body fonts before the blocking theme script. These hints are
  // for the prerendered public documents only, leaving the signed-in shell unchanged.
  const fonts = assets
    .filter((name) => /^(cormorant-garamond-latin-wght-(normal|italic)|eb-garamond-latin-400-normal)-.*\.woff2$/.test(name))
    .map((name) => `<link rel="preload" href="/assets/${name}" as="font" type="font/woff2" crossorigin>`)
    .join("\n    ");
  const shell = readFileSync(resolve(here, "dist/index.html"), "utf8")
    .replace('<script src="/site.js">', `${fonts}\n    <script src="/site.js">`);
  const out = resolve(here, "prerendered/public-pages.json");
  mkdirSync(dirname(out), { recursive: true });
  const written = prerender(shell);
  writeFileSync(out, JSON.stringify(written));
  const documents = Object.values(written.pages).reduce((sum, versions) => sum + Object.keys(versions).length, 0);
  console.log(`public pages: ${documents} documents, ${Object.keys(written.money).length} currencies -> prerendered/public-pages.json`);

  const { guideFiles, libraryFiles, shelfFiles, editionFiles, sitemap, robotsText, llmsText } = await server.ssrLoadModule("/src/public/guides/render.tsx");
  // Use the public CSS entry for static HTML, keeping reader and account styles out of these pages.
  const styles = assets.filter((name) => /^publicPages-.*\.css$/.test(name));
  const staticShell = shell.replace(/href="\/assets\/index-[^"]+\.css"/, `href="/assets/${styles[0]}"`);
  if (styles.length !== 1 || shell === staticShell) throw new Error("Missing public or app stylesheet");
  const guides = guideFiles(staticShell);
  const books = libraryFiles(staticShell);
  const shelves = shelfFiles(staticShell);
  const editions = editionFiles(staticShell);
  const files = { ...guides, ...books, ...shelves, ...editions };
  for (const [name, html] of Object.entries(files)) {
    const file = resolve(here, "dist", name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, html);
  }
  const { editionCsv } = await server.ssrLoadModule("/src/public/library/editions.ts");
  writeFileSync(resolve(here, "dist/classic-reading-times.csv"), editionCsv());
  writeFileSync(resolve(here, "dist/sitemap.xml"), sitemap());
  writeFileSync(resolve(here, "dist/robots.txt"), robotsText());
  writeFileSync(resolve(here, "dist/llms.txt"), llmsText());
  console.log(`reading plans: ${Object.keys(editions).length} pages, guides: ${Object.keys(guides).length} pages, library: ${Object.keys(books).length} pages, authors and collections: ${Object.keys(shelves).length} pages, sitemap.xml, robots.txt and llms.txt -> dist/`);
} finally {
  await server.close();
}
