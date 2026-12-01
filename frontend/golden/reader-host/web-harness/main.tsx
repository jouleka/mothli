/** The web path of the golden runner (reader-webview.md 7.4 suite 2): the real `ReaderPage` with
 * the real reader core, foliate and the app's own `api` object, whose reader routes are answered
 * by the shared golden server (`../fakeServer.ts`) instead of the network. Everything else is the
 * web reader exactly as it ships. The runner drives it with the page's own buttons. */
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import "../../../src/styles.css";
import "../../../src/theme/mothli.css";
import { api, ApiError } from "../../../src/api";
import { prepareBookUpload } from "../../../src/import/bookFiles";
import { readBytes } from "../../../src/import/epubWriter";
import { ReaderPage } from "../../../src/reader/ReaderPage";
import { CLIENT_ID_KEY, GOLDEN_CLIENT_ID, GoldenServer, READER_ROUTES, type ServerConfig } from "../fakeServer";

type Golden = { config: ServerConfig; frame: { width: number; height: number } };
const golden = (window as unknown as { __golden: Golden & Record<string, unknown> }).__golden;
localStorage.setItem(CLIENT_ID_KEY, GOLDEN_CLIENT_ID);
const server = new GoldenServer(golden.config, (message, status) => new ApiError(message, status), (ms) => new Promise((resolve) => setTimeout(resolve, ms)));
const routes = server.routes() as Record<string, unknown>;
for (const name of READER_ROUTES) (api as unknown as Record<string, unknown>)[name] = routes[name];
golden.server = server;
golden.ask = () => {
  const ask = (window as unknown as { __goldenAsk?: { prepareReadContext?: () => Promise<unknown> } }).__goldenAsk;
  if (!ask?.prepareReadContext) throw new Error("the chat panel is not open");
  golden.asked = ask.prepareReadContext().then(
    () => { server.note("POST ask"); return "asked"; },
    (error: Error) => { server.note(`NO ASK ${error.message}`); return "refused"; },
  );
};

// Timing instrumentation: every relocation the web reader's view announces, with its time.
/** foliate's padding page, judged from the geometry alone (not the engine's flag under test). */
const paddingPage = ({ page, pages }: { page?: number; pages?: number }) =>
  typeof page === "number" && typeof pages === "number" && pages >= 3 && (page <= 0 || page >= pages - 1);
// With the page geometry, and whether it is foliate's blank padding page (the engine's own rule).
const relocations: { t: number; cfi: string | null; page?: number; pages?: number; blank: boolean }[] = [];
golden.relocations = relocations;
new MutationObserver(() => {
  const view = document.querySelector("foliate-view") as (HTMLElement & { __golden?: boolean; renderer: { page?: number; pages?: number; scrolled?: boolean } }) | null;
  if (!view || view.__golden) return;
  view.__golden = true;
  view.addEventListener("relocate", (event) => relocations.push({
    t: Date.now(), cfi: (event as CustomEvent<{ cfi?: string }>).detail?.cfi ?? null,
    page: view.renderer.page, pages: view.renderer.pages, blank: paddingPage(view.renderer),
  }));
}).observe(document.documentElement, { childList: true, subtree: true });
// Slow section loads (review M1): every read of the book's bytes in memory waits this long first.
let readDelay = 0;
const arrayBuffer = Blob.prototype.arrayBuffer;
Blob.prototype.arrayBuffer = async function (this: Blob) {
  if (readDelay) await new Promise((resolve) => setTimeout(resolve, readDelay));
  return arrayBuffer.call(this);
};
golden.setReadDelay = (ms: number) => { readDelay = ms; };
// A page turn as the reader's "Next page" button makes it (`engine.next()` is `view.next()`),
// awaited: it resolves once foliate has finished the turn (its paginator is unlocked again).
golden.turn = async (direction: "next" | "prev") => {
  const view = document.querySelector("foliate-view") as unknown as { next(): Promise<void>; prev(): Promise<void> };
  const before = relocations.length;
  const was = relocations.at(-1)?.cfi ?? null;
  const t0 = Date.now();
  await view[direction]();
  return { moved: relocations.slice(before).some((r) => r.cfi !== was), ms: Date.now() - t0 };
};
golden.hold = (route: string) => { golden.gate = server.holdNext(route); };
golden.held = () => !!(golden.gate as { arrived?: boolean } | undefined)?.arrived;
golden.release = () => (golden.gate as { release(): void }).release();

// The web's converter (the library's "Add a book"), for the import host's byte-equality check.
golden.convert = async (base64: string, name: string) => {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const epub = await prepareBookUpload(new File([bytes], name, { type: "" }));
  const out = await readBytes(epub);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", out));
  return { name: epub.name, bytes: out.length, sha256: Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("") };
};

// The book area at the frame the host page gets as its whole viewport (same size, same engine:
// the same page breaks). Layout only; nothing the reader decides depends on it.
const style = document.createElement("style");
style.textContent = `.book-view.mr-book{position:fixed!important;left:0!important;top:0!important;width:${golden.frame.width}px!important;height:${golden.frame.height}px!important;max-width:none!important;max-height:none!important;margin:0!important;padding:0!important;z-index:5}`;
document.head.append(style);

const root = createRoot(document.getElementById("root")!);
root.render(createElement(ReaderPage, { bookId: golden.config.bookId, onBack: () => {}, hosted: false, chat: true }));
// Closing the book as the app does when the reader leaves: the page unmounts (the session's close).
golden.close = () => root.unmount();
