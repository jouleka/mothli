/** The golden runner (reader-webview.md revision 3, 7.3-7.4; consistency review R11): scripted
 * reading sessions in real browsers with Playwright (Chromium and WebKit), two ways each:
 *
 * - web path: the web's `ReaderPage` (the web harness), driven with its own buttons;
 * - host path: the built host page (`build/reader-host/reader.html`, served with its CSP header from
 *   a stand-in for the scheme handler, the book through HTTP Range from `/book/<token>`), driven
 *   through the protocol by the native half (`ReaderHostClient`, `BridgedPage`, the web's
 *   `ReaderSession`) running here in Node.
 *
 * Both paths answer the same reader routes with the same fake server and record the requests the
 * session sends. Per engine it writes golden files (requests and page events of the host path) and
 * checks web equivalence: for the same book, script, engine and frame, the host path sends the same
 * requests in the same order as the web path. Desktop engines are used here only to compare the
 * two web-repo paths with each other, never as a mobile golden (7.3).
 *
 * Also run in real browsers: a hostile EPUB (script vectors) through the host page, with the CSP
 * and with the CSP removed (the neutraliser alone), and a book frame posting to native.
 *
 * Run with `node scripts/golden-reader-host.mjs` (which builds both pages and bundles this file). */
import { createHash, randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join } from "node:path";
import { createBridgedReaderSession, hostedBookFile } from "../../src/reader/host/bridgedPage";
import { ReaderHostClient } from "../../src/reader/host/client";
import { DEFAULT_READER_PREFERENCES } from "../../src/reader/readerPreferenceState";
import type { ReaderUi, SessionPorts } from "../../src/reader/core";
import { goldenManifest, zipEntries } from "./epub";
import { compare as compareCfi } from "../../src/vendor/foliate-js/epubcfi.js";
import { CLIENT_ID_KEY, GOLDEN_CLIENT_ID, GoldenServer, type ServerConfig } from "./fakeServer";
import { PROBE_SCRIPTS, SCRIPTS, type Frame, type Script } from "./scripts";
import { withoutTags } from "./text";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Options = {
  playwright: string; hostHtml: string; harness: string; fixtures: string; goldens: string; commit: string;
  /** `git rev-parse HEAD:frontend/src` when that tree is committed and clean: what the goldens were
   * made from, stable across commits that change only goldens or docs. */
  sourceTree: string;
  update: boolean; engines: string[]; only?: string; report: string;
  /** Run the matching scripts this many times each (no goldens written): the stability check. */
  repeat?: number;
  /** The old wall-clock turns and race (fire-and-forget clicks and commands, a 1500 ms hold), kept
   * to reproduce the flake. */
  ungated?: boolean;
  /** Delay every book read on the host path by this many ms (slower section loads). */
  sectionDelay?: number;
  /** Use the probe scripts instead of the golden ones. */
  probe?: boolean;
  touchLab?: boolean;
};
const options: Options = JSON.parse(process.env.GOLDEN_OPTIONS ?? "{}");
const FRAME = { width: 384, height: 832 }; // 7.3: the Android frame in whole device pixels
/** How long either path may take to open the book before the run is given up as not ready. */
const READY_WITHIN_MS = 60_000;
const NOT_READY = `NOT READY: the reader was not ready within ${READY_WITHIN_MS / 1000} s (the machine's load; the run stops here)`;
const READER_ORIGIN = "https://reader.mothli.invalid";
const WEB_ORIGIN = "https://web.golden.invalid";
const BOOK_ID = "golden-book";
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const sha256 = (data: Buffer | string) => createHash("sha256").update(data).digest("hex");

type Fixture = { name: string; bytes: Buffer; atoms: ServerConfig["atoms"] };
/** A page turn the script asked for, and whether foliate turned (it drops a turn asked for while the
 * previous one is still animating or loading the next section, `paginator.js:1077-1088`). */
type TurnRecord = { t: number; dir: string; moved: boolean | null; ms: number | null };
type Shown = { t: number; cfi: string | null; page?: number; pages?: number; blank: boolean };
type RunResult = { requests: string[]; events: string[]; notes: string[]; turns: TurnRecord[]; relocations: Shown[] };

const hostHtml = readFileSync(options.hostHtml, "utf8");
const hostManifest = JSON.parse(readFileSync(options.hostHtml.replace(/reader\.html$/, "reader.manifest.json"), "utf8"));

function contentType(path: string): string {
  return ({ ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff",
    ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json" } as Record<string, string>)[extname(path)] ?? "application/octet-stream";
}

/** The scheme handler's Range rule (2.3): one range, 206 with Content-Range; none, 200; else 416. */
function serveRange(bytes: Buffer, range: string | undefined) {
  const base = { "Content-Type": "application/epub+zip", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes" };
  if (!range) return { status: 200, headers: { ...base, "Content-Length": String(bytes.length) }, body: bytes };
  const match = /^bytes=(\d*)-(\d*)$/.exec(range.trim());
  if (!match || (!match[1] && !match[2])) return { status: 416, headers: base, body: Buffer.alloc(0) };
  let start = match[1] ? Number(match[1]) : bytes.length - Number(match[2]);
  let end = match[1] ? (match[2] ? Number(match[2]) : bytes.length - 1) : bytes.length - 1;
  start = Math.max(0, start);
  end = Math.min(end, bytes.length - 1);
  if (start > end || start >= bytes.length) return { status: 416, headers: { ...base, "Content-Range": `bytes */${bytes.length}` }, body: Buffer.alloc(0) };
  const body = bytes.subarray(start, end + 1);
  return { status: 206, headers: { ...base, "Content-Range": `bytes ${start}-${end}/${bytes.length}`, "Content-Length": String(body.length) }, body };
}

/** foliate's padding page, judged from the geometry alone (not the engine's flag under test). */
const paddingPage = ({ page, pages }: { page?: number; pages?: number }) =>
  typeof page === "number" && typeof pages === "number" && pages >= 3 && (page <= 0 || page >= pages - 1);

/** Whether the page shown last is its section's first text page (the next turn back loads a section). */
const firstTextPage = (shown: Shown[]) => shown.filter((r) => !r.blank).at(-1)?.page === 1;

const collapse = (lines: string[]) => lines.filter((line, index) => line !== lines[index - 1]);

const isFrontier = (line: string) => line.startsWith("PUT ") && line.includes("/read-frontier {");
const body = (line: string) => JSON.parse(line.slice(line.indexOf("{")));

/** The furthest read anchor a list sends: the server's frontier is the maximum it is told
 * (`backend/app/catalog.py:272-287`), by chapter, then by place in the chapter (the anchor's CFI). */
function furthestAnchor(lines: string[]): unknown {
  let best: { atom: number; cfi: string } | null = null;
  for (const line of lines.filter(isFrontier)) {
    const anchor = body(line);
    if (!best || anchor.atom > best.atom || (anchor.atom === best.atom && compareCfi(anchor.cfi, best.cfi) > 0)) best = anchor;
  }
  return best;
}

/** For a script whose turn races the barrier (3.5, 7.4). With the race gated, both paths show the
 * same pages; what can differ is how many read-frontier PUTs carry them: the web's step 3 is
 * synchronous, so the barrier's end anchor replaces a start anchor still queued in the read-frontier
 * reporter (one PUT); the host's is a round trip, during which the reporter sends it (two PUTs).
 * Equivalent only when every other request (every position, read page and question) is identical
 * in order, both paths send the same furthest read anchor (so the server's frontier is the same),
 * every read anchor the host sends is of a page the web reported, and both keep the barrier
 * property. */
function raceEquivalent(web: string[], host: string[]) {
  const others = (lines: string[]) => lines.filter((line) => !isFrontier(line));
  const sameOtherRequests = JSON.stringify(collapse(others(web))) === JSON.stringify(collapse(others(host)));
  const sameFurthestAnchor = JSON.stringify(furthestAnchor(web)) === JSON.stringify(furthestAnchor(host));
  const reportedPages = new Set(web.filter((line) => line.startsWith("PUT ") && line.includes("/position {")).map((line) => body(line).cfi));
  const anchorsOfReportedPages = host.filter(isFrontier).every((line) => reportedPages.has(body(line).cfi));
  return { sameOtherRequests, sameFurthestAnchor, anchorsOfReportedPages, equivalent: sameOtherRequests && sameFurthestAnchor && anchorsOfReportedPages };
}

/** The barrier property the specification requires (3.5): a question is asked only about a page
 * the server has been told about. The last read anchor sent before the question names the page of
 * a position reported before the frontier was fetched, and the page counted as read is that page. */
function barrierProperty(lines: string[]) {
  const ask = lines.indexOf("POST ask");
  if (ask < 0) return { ok: false, why: "no question" };
  const body = (line: string) => JSON.parse(line.slice(line.indexOf("{")));
  const before = lines.slice(0, ask);
  const fetched = before.map((line) => line.startsWith("GET ") && line.endsWith("/read-frontier")).lastIndexOf(true);
  const frontier = before.filter((line) => line.startsWith("PUT ") && line.includes("/read-frontier {")).at(-1);
  const page = before.filter((line) => line.startsWith("PUT ") && line.includes("/read-page {")).at(-1);
  if (fetched < 0 || !frontier) return { ok: false, why: "no frontier sent or fetched" };
  const cfi = body(frontier).cfi;
  const told = before.slice(0, fetched).some((line) => line.startsWith("PUT ") && line.includes("/position {") && body(line).cfi === cfi);
  const samePage = !!page && body(page).start.cfi === cfi;
  return { ok: told && samePage, told, samePage, cfi };
}

/** Turns asked for that foliate did not make: with gated turns, counted from each turn's own
 * relocations; with `--ungated`, the turns minus the page changes after the book was placed. */
function dropped(run: RunResult): number {
  if (run.turns.every((turn) => turn.moved !== null)) return run.turns.filter((turn) => !turn.moved).length;
  const first = run.turns[0]?.t ?? 0;
  const after = run.relocations.filter((r) => r.t >= first);
  let changes = 0;
  let last = run.relocations.filter((r) => r.t < first).at(-1)?.cfi ?? null;
  for (const r of after) { if (r.cfi !== last) changes += 1; last = r.cfi; }
  return Math.max(0, run.turns.length - changes);
}

/** The blank pages a run showed (foliate's padding pages while a section loads), by CFI. */
const blankCfis = (run: RunResult) => new Set(run.relocations.filter((r) => r.blank).map((r) => r.cfi));

/** Review M1: no request names a blank page, and the last position saved is the last real page shown
 * before the book closed. */
function noBlankPlace(run: RunResult) {
  const blanks = blankCfis(run);
  const naming = run.requests.filter((line) => line.startsWith("PUT ") && [...blanks].some((cfi) => cfi && line.includes(JSON.stringify(cfi))));
  const positions = run.requests.filter((line) => line.startsWith("PUT ") && line.includes("/position {")).map((line) => body(line).cfi);
  const lastReal = run.relocations.filter((r) => !r.blank && r.cfi).at(-1)?.cfi ?? null;
  return { ok: blanks.size > 0 && naming.length === 0 && positions.at(-1) === lastReal, blanksShown: blanks.size, naming, lastPosition: positions.at(-1) ?? null, lastRealPage: lastReal };
}

/** One script's verdict, the same in the stability runs and the golden run: non-racing scripts
 * byte for byte (repeats of an identical request collapsed, 7.4), racing ones by `raceEquivalent`;
 * every question by the barrier property; slow-section scripts by `noBlankPlace` on both paths. */
/** The opening page's first position and first read frontier without the fields a provisional
 * layout decides (`Script.openingLayout`); every other line as it is. */
function withoutOpeningLayout(lines: string[]): string[] {
  const seen = new Set<string>();
  // The opening page's reports: those sent before it is left (its read-page).
  const left = lines.findIndex((line) => line.startsWith("PUT ") && line.includes("/read-page {"));
  return lines.map((line, index) => {
    const kind = line.startsWith("PUT ") && line.includes("/position {") ? "position"
      : line.startsWith("PUT ") && line.includes("/read-frontier {") ? "frontier" : null;
    if (!kind || seen.has(kind) || (left >= 0 && index > left)) return line;
    seen.add(kind);
    const at = line.indexOf("{");
    const fields = JSON.parse(line.slice(at));
    delete fields.cfi;
    if (kind === "position") delete fields.offset;
    return `${line.slice(0, at)}${JSON.stringify(fields)} (opening layout)`;
  });
}

function compareRuns(web: RunResult, host: RunResult, script: Script, engine: string) {
  // `w` and `h` are the requests as sent (the goldens are written and checked from `h`); the paths
  // are compared on `cw` and `ch`, the opening layout's two fields left out where the script says.
  const w = collapse(web.requests);
  const h = collapse(host.requests);
  const loose = script.openingLayout === engine;
  const cw = loose ? withoutOpeningLayout(w) : w;
  const ch = loose ? withoutOpeningLayout(h) : h;
  const exact = JSON.stringify(cw) === JSON.stringify(ch);
  const racing = script.steps.some((step) => "ask" in step && step.turnDuringFlush);
  const asks = script.steps.some((step) => "ask" in step);
  const race = racing ? raceEquivalent(w, h) : null;
  const barrier = asks ? { web: barrierProperty(w), host: barrierProperty(h) } : null;
  const slow = script.steps.some((step) => "slowSections" in step);
  const blank = slow ? { web: noBlankPlace(web), host: noBlankPlace(host) } : null;
  const notReady = [...web.notes, ...host.notes].includes(NOT_READY);
  const ok = !notReady && (racing ? !!race?.equivalent : exact)
    && (!barrier || (barrier.web.ok && barrier.host.ok))
    && (!blank || (blank.web.ok && blank.host.ok));
  const at = cw.findIndex((line, k) => line !== ch[k]);
  return { ok, exact, loose, notReady, racing, race, barrier, blank, w, h,
    firstDifference: exact ? null : { at, web: cw[at]?.slice(0, 200) ?? null, host: ch[at]?.slice(0, 200) ?? null } };
}


// ---------------------------------------------------------------------------------------------
// The web path

async function webRun(browser: any, fixture: Fixture, script: Script): Promise<RunResult> {
  const config: ServerConfig = { bookId: BOOK_ID, title: fixture.name, atoms: fixture.atoms, bookmark: script.bookmark, cfi: null };
  const frame: Frame = script.frame ?? { ...FRAME, scale: 1 };
  const context = await browser.newContext({ viewport: { width: 1100, height: 900 }, deviceScaleFactor: frame.scale, hasTouch: !!script.frame, serviceWorkers: "block" });
  const notes: string[] = [];
  await context.addInitScript((golden: unknown) => { (window as any).__golden = golden; }, { config, frame: { width: frame.width, height: frame.height } });
  await context.route("**/*", async (route: any) => {
    if (!/^https?:$/.test(new URL(route.request().url()).protocol)) return route.continue(); // blob:, data: (WebKit routes them)
    const url = new URL(route.request().url());
    if (url.origin !== WEB_ORIGIN) return route.fulfill({ status: 404, body: "" });
    if (url.pathname === `/api/books/${BOOK_ID}/epub`)
      return route.fulfill({ status: 200, headers: { "Content-Type": "application/epub+zip" }, body: fixture.bytes });
    if (url.pathname.startsWith("/api/")) {
      notes.push(`other route ${route.request().method()} ${url.pathname}`);
      return route.fulfill({ status: 404, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ detail: "Not Found" }) });
    }
    const file = join(options.harness, url.pathname === "/" ? "index.html" : url.pathname);
    if (!file.startsWith(options.harness) || !existsSync(file)) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ status: 200, headers: { "Content-Type": contentType(file) }, body: readFileSync(file) });
  });
  const page = await context.newPage();
  page.on("pageerror", (error: Error) => notes.push(`pageerror ${error.message.slice(0, 200)}`));
  await page.goto(`${WEB_ORIGIN}/index.html`);
  const click = (label: string) => page.evaluate((name: string) => {
    const button = document.querySelector(`[aria-label="${name}"]`) as HTMLButtonElement | null;
    if (!button) throw new Error(`no ${name} button`);
    button.click();
  }, label);
  const turns: TurnRecord[] = [];
  const t0 = Date.now();
  const turnOnce = async (dir: "next" | "prev", noWait = false) => {
    if (options.ungated || noWait) {
      await click(dir === "next" ? "Next page" : "Previous page");
      turns.push({ t: Date.now() - t0, dir, moved: null, ms: null });
      return;
    }
    const at = Date.now() - t0;
    const done: { moved: boolean; ms: number } = await page.evaluate((d: string) => (window as any).__golden.turn(d), dir);
    turns.push({ t: at, dir, ...done });
  };
  for (const step of script.steps) {
    if ("open" in step) {
      // The clock starts when the reader is ready (the page placed), as on the host path.
      const opened = await page.waitForFunction(() => {
        const next = document.querySelector('[aria-label="Next page"]') as HTMLButtonElement | null;
        return !!next && !next.disabled;
      }, undefined, { timeout: READY_WITHIN_MS }).then(() => true, () => false);
      if (!opened) {
        notes.push(NOT_READY);
        break;
      }
      // The chat panel (here, the stub that hands over the barrier) is opened now, not at the
      // question: opening it takes a click and a render, which would let the position debounce
      // fire before the barrier on this path only.
      const ready = Date.now();
      await click("Talk to Mothli");
      await page.waitForFunction(() => !!(window as any).__goldenAsk?.prepareReadContext);
      await sleep(Math.max(0, step.settle - (Date.now() - ready)));
    } else if ("turn" in step) {
      for (let i = 0; i < (step.times ?? 1); i += 1) {
        if (step.stayInSection) {
          const shown: Shown[] = await page.evaluate(() => (window as any).__golden.relocations);
          if (firstTextPage(shown)) break;
        }
        await turnOnce(step.turn, step.noWait);
        await sleep(step.gap);
      }
    } else if ("toSectionEnd" in step) {
      for (let i = 0; i < step.maxTurns; i += 1) {
        const shown: Shown[] = await page.evaluate(() => (window as any).__golden.relocations);
        const last = shown.filter((r) => !r.blank).at(-1);
        if (last && typeof last.page === "number" && last.page === (last.pages ?? 0) - 2) break;
        await turnOnce("next");
        await sleep(400);
      }
    } else if ("slowSections" in step) {
      await page.evaluate((ms: number) => (window as any).__golden.setReadDelay(ms), step.slowSections);
    } else if ("wait" in step) await sleep(step.wait);
    else if ("holdPosition" in step) {
      if (!options.ungated) await page.evaluate(() => (window as any).__golden.hold("putPosition"));
    } else if ("ask" in step) {
      if (!(await page.evaluate(() => !!(window as any).__goldenAsk))) {
        await click("Talk to Mothli");
        await page.waitForFunction(() => !!(window as any).__goldenAsk?.prepareReadContext);
      }
      if (step.turnDuringFlush && options.ungated) {
        await page.evaluate((ms: number) => (window as any).__golden.server.delayNext("putPosition", ms), step.holdMs ?? 600);
        await page.evaluate(() => (window as any).__golden.ask());
        await sleep(250);
        await turnOnce("next");
      } else if (step.turnDuringFlush) {
        // Gated: the position armed by `holdPosition` is held (sent by the debounce or by the
        // barrier's flush, which then waits for it); turn while it is held, then let it go.
        await page.evaluate(() => (window as any).__golden.ask());
        await page.waitForFunction(() => (window as any).__golden.held(), undefined, { timeout: 10_000 });
        await turnOnce("next");
        await page.evaluate(() => (window as any).__golden.release());
      } else await page.evaluate(() => (window as any).__golden.ask());
      await page.waitForFunction(() => !!(window as any).__golden.asked);
      await page.evaluate(() => (window as any).__golden.asked);
      await sleep(step.settle);
    } else if ("jitterTouch" in step) {
      await jitterTouch(page, frame);
    } else if ("touch" in step) {
      await touchPage(page, Math.round(frame.width / 2), Math.round(frame.height / 2));
    } else if ("turnWithTouch" in step) {
      for (let i = 0; i < (step.times ?? 1); i += 1) {
        const at = Date.now() - t0;
        const turn = page.evaluate((d: string) => (window as any).__golden.turn(d), step.turnWithTouch);
        await touchPage(page, Math.round(frame.width * (step.turnWithTouch === "next" ? 0.85 : 0.15)), Math.round(frame.height / 2));
        turns.push({ t: at, dir: step.turnWithTouch, ...(await turn) });
        await sleep(step.gap);
      }
    } else if ("close" in step) {
      await page.evaluate(() => (window as any).__golden.close());
      await sleep(1500);
    }
  }
  const requests: string[] = await page.evaluate(() => (window as any).__golden.server.log);
  const relocations: Shown[] = (await page.evaluate(() => (window as any).__golden.relocations))
    .map((r: Shown) => ({ ...r, t: r.t - t0 }));
  await context.close();
  return { requests, events: [], notes, turns, relocations };
}

// ---------------------------------------------------------------------------------------------
// The host path

/** A phone's screen as the page sees it: CSS pixels and device pixel ratio. */
type Device = { name: string; width: number; height: number; scale: number };
const DEVICES: Device[] = [
  { name: "iPhone 17 Pro", width: 402, height: 874, scale: 3 },
  { name: "Android 1080x2400 at 420 dpi", width: 411, height: 914, scale: 2.625 },
];

type HostOptions = {
  html?: string; withCspHeader?: boolean;
  /** The reader's saved place, as the server has it: the book reopens there (a restore). */
  savedCfi?: string;
  /** While `on`, every read of the book fails (a section whose load rejects). */
  failBookReads?: { on: boolean };
  /** Lay the page out on this phone's screen, with touch input. */
  device?: Device;
  /** What native does with the page's `tap` (the app's tap zones): the left third turns back, the
   * right third turns on, the middle does nothing here. */
  tapZones?: boolean;
  onPage?: (page: any, notes: string[], client: ReaderHostClient, seen: { type: string; payload: any }[]) => Promise<void>;
  /** Run with the book still open, just before the script's close step. */
  beforeClose?: (page: any) => Promise<void>;
};

async function hostRun(browser: any, fixture: Fixture, script: Script, host: HostOptions = {}): Promise<RunResult & { client: ReaderHostClient; flags: Record<string, unknown> }> {
  const config: ServerConfig = { bookId: BOOK_ID, title: fixture.name, atoms: fixture.atoms, bookmark: script.bookmark, cfi: host.savedCfi ?? null };
  const context = await browser.newContext(host.device
    ? { viewport: { width: host.device.width, height: host.device.height }, deviceScaleFactor: host.device.scale, hasTouch: true,
      isMobile: browser.browserType().name() === "chromium", serviceWorkers: "block" }
    : script.frame
      ? { viewport: { width: script.frame.width, height: script.frame.height }, deviceScaleFactor: script.frame.scale, hasTouch: true, serviceWorkers: "block" }
      : { viewport: FRAME, deviceScaleFactor: 1, serviceWorkers: "block" });
  const frame: Frame = script.frame ?? { ...FRAME, scale: 1 };
  const token = randomBytes(16).toString("base64url");
  const notes: string[] = [];
  const events: string[] = [];
  let page: any;
  let client!: ReaderHostClient;
  let notMainFrame = 0;
  let pageOpened = false;
  let readDelay = 0;
  await context.route("**/*", async (route: any) => {
    if (!/^https?:$/.test(new URL(route.request().url()).protocol)) return route.continue(); // blob:, data: (WebKit routes them)
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === READER_ORIGIN && url.pathname === "/reader.html") {
      const headers: Record<string, string> = { "Content-Type": "text/html", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
      if (host.withCspHeader !== false) headers["Content-Security-Policy"] = hostManifest.csp.header.android;
      return route.fulfill({ status: 200, headers, body: host.html ?? hostHtml });
    }
    if (url.origin === READER_ORIGIN && url.pathname === `/book/${token}` && ["GET", "HEAD"].includes(request.method())) {
      if (host.failBookReads?.on) return route.fulfill({ status: 500, body: "" }); // a read the native handler could not answer
      const answer = serveRange(fixture.bytes, request.headers().range);
      const delay = readDelay || (pageOpened ? options.sectionDelay ?? 0 : 0);
      if (delay) await sleep(delay);
      return route.fulfill(answer);
    }
    notes.push(`blocked ${request.method()} ${url.href.slice(0, 120)}`);
    return route.fulfill({ status: url.origin === READER_ORIGIN ? 404 : 403, body: "" });
  });
  // The native module's channel: page to native from the main frame only (1.3); native to page
  // through the frozen __mothliDeliver, in order.
  await context.exposeBinding("__goldenPost", (source: any, json: string) => {
    if (source.frame !== page?.mainFrame()) { notMainFrame += 1; return; }
    client.receive(json);
  });
  await context.addInitScript(() => {
    const post = (window as any).__goldenPost;
    (window as any).mothli = { postMessage: (message: string) => post(message) };
  });
  page = await context.newPage();
  page.on("pageerror", (error: Error) => notes.push(`pageerror ${error.message.slice(0, 200)}`));
  let chain = Promise.resolve();
  client = new ReaderHostClient({
    transport: {
      send: (json) => {
        chain = chain.then(() => page.evaluate((message: string) => (window as any).__mothliDeliver(message), json)).catch((error: Error) => { notes.push(`deliver ${error.message.slice(0, 120)}`); });
      },
    },
    init: { platform: "android", reducedMotion: false, mode: "reader" },
    randomBytes: (n) => new Uint8Array(randomBytes(n)),
    onBroken: (why) => notes.push(`broken ${why}`),
    onRejected: (why) => notes.push(`rejected ${why.slice(0, 160)}`),
  });
  const server = new GoldenServer(config, (message, status) => Object.assign(new Error(message), { status }), sleep);
  let markReady!: () => void;
  const readerReady = new Promise<void>((resolve) => { markReady = resolve; });
  const stored = new Map<string, string>([[CLIENT_ID_KEY, GOLDEN_CLIENT_ID]]);
  const ports: SessionPorts = {
    api: server.routes() as unknown as SessionPorts["api"],
    isApiFailure: (reason): reason is any => typeof (reason as { status?: unknown })?.status === "number",
    store: { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => { stored.set(key, value); }, removeItem: (key) => { stored.delete(key); } },
    outbox: { owner: () => "local", queuePosition: () => {}, flush: async () => {} },
    lifecycle: { onPageHide: () => () => {}, onOnline: () => () => {}, onOfflineSync: () => () => {}, onUncaughtError: () => () => {} },
    timers: { setTimeout: (callback, ms) => setTimeout(callback, ms), clearTimeout: (handle) => clearTimeout(handle as never) },
    download: async () => hostedBookFile({ url: `${READER_ORIGIN}/book/${token}`, size: fixture.bytes.length, name: "book.epub" }),
    ui: new Proxy({} as ReaderUi, {
      get: (_target, name) => name === "setReaderReady" ? (ready: boolean) => { if (ready) markReady(); }
        : name === "setFatal" ? (message: string | null) => { if (message) notes.push(`fatal ${message}`); } : () => {},
    }),
  };
  const seen: { type: string; payload: any }[] = [];
  const { session } = createBridgedReaderSession(ports, BOOK_ID, { ...DEFAULT_READER_PREFERENCES }, client, (type, payload: any) => {
    seen.push({ type, payload });
    if (type === "relocate") {
      const a = payload.admitted;
      events.push(`relocate ${payload.cfi} ${a ? `atom=${a.atom} report=${a.report ? a.report.offset : "-"} page=${a.page ? `${a.page.words}w` : "-"}` : "not admitted"}`);
    } else if (type === "opened") events.push(`opened sections=${payload.sections} chapters=${payload.sectionAtom.filter((atom: number) => atom >= 0).length}`);
    else if (type === "error" || type === "log" || type === "jumpBlocked" || type === "externalLink") events.push(`${type} ${JSON.stringify(payload).slice(0, 200)}`);
    else if (type === "ready" || type === "hello") events.push(type);
  });
  await page.goto(`${READER_ORIGIN}/reader.html`);
  for (let i = 0; i < 100 && client.state !== "live"; i += 1) await sleep(50);
  if (client.state !== "live") throw new Error(`the host page never said hello (${notes.join("; ")})`);
  let close: (() => void) | null = null;
  let gate: { readonly arrived: boolean; release(): void } | null = null;
  const turns: TurnRecord[] = [];
  const relocations: Shown[] = [];
  const t0 = Date.now();
  client.on((type, payload: any) => {
    if (type === "relocate") relocations.push({ t: Date.now() - t0, cfi: payload.cfi, page: payload.geometry?.page, pages: payload.geometry?.pages, blank: paddingPage(payload.geometry ?? {}) });
    if (type === "tap" && host.tapZones) {
      const zone = payload.x < payload.width / 3 ? "prev" : payload.x > (payload.width * 2) / 3 ? "next" : null;
      notes.push(`tap at ${Math.round(payload.x)},${Math.round(payload.y)}${zone ? `: turn ${zone}` : ""}`);
      if (zone) void client.command("turn", { direction: zone }).catch((error: Error) => notes.push(`turn ${error.message}`));
    }
  });
  /** A turn, acknowledged once foliate has finished it; the client processes the page's messages in
   * `seq` order, so its relocation has run in the session before the ack resolves. */
  const turnOnce = async (dir: "next" | "prev", noWait = false) => {
    const at = Date.now() - t0;
    const before = relocations.length;
    const was = relocations.at(-1)?.cfi ?? null;
    if (options.ungated || noWait) {
      void client.command("turn", { direction: dir }).catch((error: Error) => notes.push(`turn ${error.message}`));
      turns.push({ t: at, dir, moved: null, ms: null });
      return;
    }
    await client.command("turn", { direction: dir }).catch((error: Error) => notes.push(`turn ${error.message}`));
    turns.push({ t: at, dir, moved: relocations.slice(before).some((r) => r.cfi !== was), ms: Date.now() - t0 - at });
  };
  for (const step of script.steps) {
    if ("open" in step) {
      close = session.open(false);
      const ready = await Promise.race([readerReady.then(() => true), sleep(READY_WITHIN_MS).then(() => false)]);
      if (!ready) {
        // Under heavy load the book can take longer to open than the runner waits; the run then
        // stops here, marked, rather than going on with turns the page cannot make yet.
        notes.push(NOT_READY);
        break;
      }
      pageOpened = true;
      await sleep(step.settle);
      await host.onPage?.(page, notes, client, seen);
    } else if ("turn" in step) {
      for (let i = 0; i < (step.times ?? 1); i += 1) {
        if (step.stayInSection && firstTextPage(relocations)) break;
        await turnOnce(step.turn, step.noWait);
        await sleep(step.gap);
      }
    } else if ("toSectionEnd" in step) {
      for (let i = 0; i < step.maxTurns; i += 1) {
        const last = relocations.filter((r) => !r.blank).at(-1);
        if (last && typeof last.page === "number" && last.page === (last.pages ?? 0) - 2) break;
        await turnOnce("next");
        await sleep(400);
      }
    } else if ("slowSections" in step) readDelay = step.slowSections;
    else if ("wait" in step) await sleep(step.wait);
    else if ("holdPosition" in step) {
      if (!options.ungated) gate = server.holdNext("putPosition");
    } else if ("ask" in step) {
      let asked: Promise<unknown>;
      if (step.turnDuringFlush && options.ungated) {
        server.delayNext("putPosition", step.holdMs ?? 600);
        asked = session.prepareReadContext().then(() => server.note("POST ask"), (error: Error) => server.note(`NO ASK ${error.message}`));
        await sleep(250);
        await turnOnce("next");
      } else if (step.turnDuringFlush) {
        if (!gate) throw new Error("a gated race needs a holdPosition step before its turn");
        asked = session.prepareReadContext().then(() => server.note("POST ask"), (error: Error) => server.note(`NO ASK ${error.message}`));
        for (let i = 0; i < 200 && !gate.arrived; i += 1) await sleep(50);
        if (!gate.arrived) notes.push("the held position never arrived");
        await turnOnce("next");
        gate.release();
        gate = null;
      } else asked = session.prepareReadContext().then(() => server.note("POST ask"), (error: Error) => server.note(`NO ASK ${error.message}`));
      await asked;
      await sleep(step.settle);
    } else if ("jitterTouch" in step) {
      await jitterTouch(page, frame);
    } else if ("touch" in step) {
      await touchPage(page, Math.round(frame.width / 2), Math.round(frame.height / 2));
    } else if ("turnWithTouch" in step) {
      for (let i = 0; i < (step.times ?? 1); i += 1) {
        const at = Date.now() - t0;
        const before = relocations.length;
        const was = relocations.at(-1)?.cfi ?? null;
        const turn = client.command("turn", { direction: step.turnWithTouch }).catch((error: Error) => notes.push(`turn ${error.message}`));
        await touchPage(page, Math.round(frame.width * (step.turnWithTouch === "next" ? 0.85 : 0.15)), Math.round(frame.height / 2));
        await turn;
        turns.push({ t: at, dir: step.turnWithTouch, moved: relocations.slice(before).some((r) => r.cfi !== was), ms: Date.now() - t0 - at });
        await sleep(step.gap);
      }
    } else if ("close" in step) {
      await host.beforeClose?.(page);
      close?.();
      close = null;
      await sleep(1500);
    }
  }
  const flags = await page.evaluate(() => ({ pwned: (window as any).__goldenPwned ?? null, deliverWritable: Object.getOwnPropertyDescriptor(window, "__mothliDeliver")?.writable ?? null, invalidOutgoing: (window as any).__mothliInvalidOutgoing ?? null }));
  // The page checks what it sends (a --check-outgoing build): any message native would refuse fails the run.
  if (flags.invalidOutgoing) invalidOutgoing.push(`${fixture.name}.${script.name}: ${flags.invalidOutgoing} (${events.filter((line) => line.includes("invalid outgoing")).join("; ").slice(0, 400)})`);
  if (flags.invalidOutgoing === null) invalidOutgoing.push(`${fixture.name}.${script.name}: the host page is not a --check-outgoing build`);
  await context.close();
  if (notMainFrame) notes.push(`messages from book frames refused: ${notMainFrame}`);
  return { requests: server.log, events, notes, client, flags, turns, relocations };
}

// ---------------------------------------------------------------------------------------------
// A hostile book: script vectors in a real EPUB, through the real host page.

function crc32(data: Buffer): number {
  let crc = -1;
  for (const byte of data) {
    crc ^= byte;
    for (let k = 0; k < 8; k += 1) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ -1) >>> 0;
}
function zipStore(files: [string, string][]): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const [name, text] of files) {
    const data = Buffer.from(text, "utf8");
    const nameBytes = Buffer.from(name, "utf8");
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(20, 4); local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18); local.writeUInt32LE(data.length, 22); local.writeUInt16LE(nameBytes.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4); central.writeUInt16LE(20, 6); central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20); central.writeUInt32LE(data.length, 24); central.writeUInt16LE(nameBytes.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, nameBytes, data);
    centrals.push(central, nameBytes);
    offset += 30 + nameBytes.length + data.length;
  }
  const directory = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(directory.length, 12); end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}
function hostileBook(): Fixture {
  const flag = (how: string) => `try{parent.__goldenPwned='${how}'}catch(e){};try{parent.mothli.postMessage('forged ${how}')}catch(e){}`;
  const chapter = (n: number) => `<?xml version="1.0" encoding="utf-8"?>
<?xml-stylesheet type="text/css" href="https://evil.invalid/pi-${n}.css"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Chapter ${n}</title>
<meta http-equiv="refresh" content="0;url=https://evil.invalid/"/></head>
<body onload="${flag("body-onload")}"><h1>Chapter ${n}</h1>
<p>It was on a dreary night of November that I beheld the accomplishment of my toils, chapter ${n}.</p>
<script>${flag("inline")}</script>
<script src="data:text/javascript,${encodeURIComponent(flag("data-src"))}"></script>
<img src="https://evil.invalid/beacon.png" alt="beacon"/>
<img src="data:," onerror="${flag("onerror")}" alt="x"/>
<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" onload="${flag("svg-onload")}"><script>${flag("svg-script")}</script></svg>
<p><a href="javascript:${flag("js-url")}">a link</a></p>
<p><label for="photo-${n}">A photo</label><input id="photo-${n}" type="file" accept="image/*" capture="environment"/></p>
<p>${"With an anxiety that almost amounted to agony, I collected the instruments of life around me. ".repeat(30)}</p>
</body></html>`;
  // Review S3: a text/html section (a hostile book may declare one) with a declarative shadow root,
  // escaped and image-set CSS loads, and data: documents.
  // CodeQL js/incomplete-url-scheme-check and the gaps behind it: data: stylesheets (a <link>, an
  // @import) whose CSS names another origin, and followed links to data: documents (HTML, and an
  // SVG image, which runs script as a document), each posting to the page if it runs.
  const post = (how: string) => `parent.postMessage('pwned ${how}','*')`;
  const dataVectors = {
    head: `<link rel="stylesheet" href="data:text/css,p%7Bbackground:url(https://evil.invalid/data-link-css.png)%7D">
<style>@import url("data:text/css,h1%7Bbackground:url(https://evil.invalid/data-import-css.png)%7D");</style>`,
    body: `<p><a class="data" href="data:text/html,%3Cscript%3E${encodeURIComponent(post("data-link"))}%3C/script%3E">a data link</a></p>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="60" height="20"><a class="data" xlink:href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' onload=&quot;${encodeURIComponent(post("svg-link"))}&quot;/%3E"><text y="15">svg link</text></a></svg>`,
  };
  const htmlChapter = `<!DOCTYPE html><html><head><title>Opening</title>
<style>p { background: url(\\68ttps://evil.invalid/escaped.png) } h1 { background-image: image-set("https://evil.invalid/set.png" 1x) }</style>${dataVectors.head}</head>
<body><h1>Opening</h1>${dataVectors.body}<p><input type="file" capture="user"/></p><div><template shadowrootmode="open"><img src="data:," onerror="${flag("dsd-onerror")}"><script>${flag("dsd-script")}</script></template><p>Hosted text.</p></div>
<iframe src="data:text/html,%3Cscript%3E${encodeURIComponent(flag("data-frame"))}%3C/script%3E"></iframe>
<p style="background: u\\72l(https://evil.invalid/fn.png)">${"It was on a dreary night of November. ".repeat(20)}</p></body></html>`;
  const bytes = zipStore([
    ["mimetype", "application/epub+zip"],
    ["META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'],
    ["OEBPS/content.opf", `<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">probe</dc:identifier><dc:title>Probe</dc:title><dc:language>en</dc:language><meta property="dcterms:modified">2026-11-30T00:00:00Z</meta></metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="c0" href="text/opening.html" media-type="text/html"/><item id="c1" href="text/chapter-1.xhtml" media-type="application/xhtml+xml" properties="scripted svg"/><item id="c2" href="text/chapter-2.xhtml" media-type="application/xhtml+xml" properties="scripted svg"/></manifest><spine><itemref idref="c0"/><itemref idref="c1"/><itemref idref="c2"/></spine></package>`],
    ["OEBPS/nav.xhtml", '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Contents</title></head><body><nav epub:type="toc"><ol><li><a href="text/chapter-1.xhtml">One</a></li><li><a href="text/chapter-2.xhtml">Two</a></li></ol></nav></body></html>'],
    ["OEBPS/text/opening.html", htmlChapter],
    ["OEBPS/text/chapter-1.xhtml", chapter(1)],
    ["OEBPS/text/chapter-2.xhtml", chapter(2)],
  ]);
  return { name: "hostile-probe", bytes, atoms: goldenManifest(bytes).atoms, raw: chapter(1), rawHtml: htmlChapter } as Fixture & { raw: string; rawHtml: string };
}

// ---------------------------------------------------------------------------------------------
// The import host (R14): the built import.html converts a book through the protocol; the web's
// converter converts the same bytes in the web harness; the EPUBs must be byte for byte equal.

/** The text of the Frankenstein fixture's first `count` letters and chapters (public domain), as
 * paragraphs per part. */
function frankensteinParts(frankenstein: Buffer, count: number) {
  const files = zipEntries(frankenstein);
  return goldenManifest(frankenstein).atoms.slice(0, count).map((atom) => {
    const body = files.get(atom.href)?.toString("utf8") ?? "";
    const paragraphs = [...body.matchAll(/<p\b[^>]*>([\s\S]*?)<\/p>/g)].map((m) => withoutTags(m[1]).replace(/&(?!amp;|lt;|gt;|quot;|apos;|#)/g, "&amp;").trim()).filter(Boolean);
    return { title: atom.title.replace(/&/g, "&amp;").replace(/</g, "&lt;"), paragraphs };
  });
}

/** A self-made MOBI book (old-style, uncompressed PalmDOC text records of 4096 bytes and one
 * picture), as `src/import/mobiToEpub.test.ts` builds them, here with as many text records as the
 * text needs. No Kindle file of a published book is needed or used. */
function makeMobi(html: string, title: string): Buffer {
  const text = Buffer.from(html, "utf8");
  const records: Buffer[] = [];
  for (let at = 0; at < text.length; at += 4096) records.push(text.subarray(at, at + 4096));
  const titleBytes = Buffer.from(title, "utf8");
  const record0 = Buffer.alloc(248 + titleBytes.length);
  record0.writeUInt16BE(1, 0); // no compression
  record0.writeUInt32BE(text.length, 4);
  record0.writeUInt16BE(records.length, 8);
  record0.writeUInt16BE(4096, 10);
  record0.writeUInt16BE(0, 12); // not encrypted
  record0.write("MOBI", 16, "latin1");
  record0.writeUInt32BE(232, 20);
  record0.writeUInt32BE(2, 24);
  record0.writeUInt32BE(65001, 28); // UTF-8
  record0.writeUInt32BE(12345, 32);
  record0.writeUInt32BE(6, 36);
  record0.writeUInt32BE(248, 84);
  record0.writeUInt32BE(titleBytes.length, 88);
  record0.writeUInt8(9, 95); // English
  record0.writeUInt32BE(1 + records.length, 108); // first resource record
  record0.writeUInt32BE(0xffffffff, 244); // no index
  titleBytes.copy(record0, 248);
  const png = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3, 4]);
  const all = [record0, ...records, png];
  const headerSize = 78 + all.length * 8 + 2;
  const file = Buffer.alloc(headerSize + all.reduce((sum, record) => sum + record.length, 0));
  file.write(title.replace(/\W+/g, "_").slice(0, 31), 0, "latin1");
  file.write("BOOKMOBI", 60, "latin1");
  file.writeUInt16BE(all.length, 76);
  let offset = headerSize;
  all.forEach((record, index) => {
    file.writeUInt32BE(offset, 78 + index * 8);
    record.copy(file, offset);
    offset += record.length;
  });
  return file;
}

function mobiFixture(frankenstein: Buffer): Buffer {
  const parts = frankensteinParts(frankenstein, 3);
  const html = `<html><head><guide></guide></head><body>${parts.map((part) =>
    `<h1>${part.title}</h1>${part.paragraphs.map((p) => `<p>${p}</p>`).join("")}`).join("<mbp:pagebreak/>")}<img recindex="1" alt="A plate"/></body></html>`;
  return makeMobi(html, "Frankenstein");
}

/** An FB2 book made from the Frankenstein fixture's first `count` letters and chapters. */
function fb2Fixture(frankenstein: Buffer, count = 2): Buffer {
  const atoms = goldenManifest(frankenstein).atoms.slice(0, count);
  const files = zipEntries(frankenstein);
  const sections = atoms.map((atom) => {
    const body = files.get(atom.href)?.toString("utf8") ?? "";
    const paragraphs = [...body.matchAll(/<p\b[^>]*>([\s\S]*?)<\/p>/g)].map((m) => withoutTags(m[1]).replace(/&(?!amp;|lt;|gt;|quot;|apos;|#)/g, "&amp;").trim()).filter(Boolean);
    return `<section><title><p>${atom.title.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</p></title>${paragraphs.map((p) => `<p>${p}</p>`).join("\n")}</section>`;
  });
  return Buffer.from(`<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><author><first-name>Mary</first-name><last-name>Shelley</last-name></author><book-title>Frankenstein</book-title><lang>en</lang></title-info></description>
<body>${sections.join("\n")}</body></FictionBook>`, "utf8");
}
/** The page's other commands in a real engine: appearance, highlights, search, a selection, read
 * aloud through the speech shim, the jump guard, anchors and interactivity. */
/** Messages the host page found it would have sent invalid (a --check-outgoing build), per run. */
const invalidOutgoing: string[] = [];
/** What the page smoke found wrong (it otherwise only reports). */
const smokeFailures: string[] = [];
async function pageSmoke(browser: any, fixture: Fixture) {
  const out: Record<string, unknown> = {};
  const script: Script = { name: "smoke", bookmark: 3, steps: [{ open: true, settle: 2500 }, { close: true }] };
  await hostRun(browser, fixture, script, {
    onPage: async (page, _notes, client, seen) => {
      const after = (type: string, from: number) => seen.slice(from).filter((event) => event.type === type);
      const wait = async (type: string, from: number, ms = 3000) => {
        for (let t = 0; t < ms && !after(type, from).length; t += 50) await sleep(50);
        return after(type, from);
      };
      const attempt = async (name: string, work: () => Promise<unknown>) => {
        try { out[name] = await work(); } catch (error) { out[name] = `FAILED ${(error as Error).message}`; }
      };
      await attempt("setPreferences", async () => {
        await client.command("setPreferences", { preferences: { ...DEFAULT_READER_PREFERENCES, theme: "night", font_size: "large" } });
        await sleep(800);
        return page.evaluate(() => getComputedStyle(document.body).backgroundColor);
      });
      await attempt("anchors", async () => (await client.request("anchors", { edge: "start" })).payload.anchor?.quote.slice(0, 40) ?? null);
      await attempt("setHighlights", async () => {
        const anchor = (await client.request("anchors", { edge: "start" })).payload.anchor;
        await client.command("setHighlights", { highlights: anchor ? [{ id: "h1", cfi: anchor.cfi, color: "yellow" }] : [] });
        await client.command("setHighlights", { highlights: [] });
        return anchor ? "drawn and removed" : "no anchor";
      });
      await attempt("search", async () => {
        const from = seen.length;
        const reply = await client.request("search", { query: "Margaret", generation: 1, completed: 3, toc: [] }, 15_000);
        const results = after("searchResults", from)[0]?.payload.results ?? [];
        return { count: reply.payload.count, chapters: [...new Set(results.map((r: any) => r.atom))], beyondFinished: results.filter((r: any) => r.atom >= 3).length };
      });
      await attempt("selection", async () => {
        const from = seen.length;
        for (const frame of page.frames()) {
          if (frame === page.mainFrame()) continue;
          await frame.evaluate(() => {
            const p = [...document.querySelectorAll("p")].find((el) => (el.textContent ?? "").trim().length > 40);
            if (!p?.firstChild) return;
            const range = document.createRange();
            range.setStart(p.firstChild, 0);
            range.setEnd(p.firstChild, 30);
            const selection = document.getSelection()!;
            selection.removeAllRanges();
            selection.addRange(range);
            document.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
          }).catch(() => {});
        }
        const events = await wait("selection", from);
        const picked = events.find((event) => event.payload.selection);
        await client.command("clearSelection", {});
        return picked ? { text: picked.payload.selection.text.slice(0, 30), cfi: picked.payload.selection.anchor.cfi.slice(0, 40), rect: !!picked.payload.rect } : "none";
      });
      await attempt("touchSelection", async () => {
        // A touch selection as Android WebView makes one (reader-view device run): a long press that
        // the page never sees end in pointerup. Chromium makes the long press itself (Blink selects
        // the word under a long-press gesture); the section's pointerup is then kept from the page's
        // listeners, as on the device. Playwright's WebKit has only tap(), which selects nothing.
        if (browser.browserType().name() !== "chromium") return "not possible: Playwright WebKit has no long press";
        const cdp = await page.context().newCDPSession(page);
        await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
        let section: any = null;
        let point: { x: number; y: number } | null = null;
        for (const frame of page.frames()) {
          if (frame === page.mainFrame()) continue;
          const box = await (await frame.frameElement()).boundingBox();
          if (!box) continue;
          // A word on the page shown: the first text under a point in the left half of the frame.
          const local = await frame.evaluate(({ left, top, width, height }: { left: number; top: number; width: number; height: number }) => {
            for (let y = top + 80; y < top + height - 80; y += 23) {
              const x = left + width / 4;
              const caret = (document as any).caretRangeFromPoint?.(x, y) as Range | null;
              const node = caret?.startContainer;
              if (node?.nodeType === Node.TEXT_NODE && /\w{4}/.test((node.textContent ?? "").slice(caret!.startOffset, caret!.startOffset + 6))) return { x, y };
            }
            return null;
          }, { left: -box.x, top: -box.y, width: FRAME.width, height: FRAME.height }).catch(() => null);
          if (local) { section = frame; point = { x: box.x + local.x, y: box.y + local.y }; break; }
        }
        if (!section || !point) return "no text on the page shown";
        await section.evaluate(() => {
          (window as any).__pointerupsKept = 0;
          window.addEventListener("pointerup", (event) => { event.stopImmediatePropagation(); (window as any).__pointerupsKept += 1; }, true);
        });
        const picked = (from: number) => after("selection", from).map((event) => event.payload.selection?.text ?? null);
        await sleep(800); // the previous step's clearSelection settles (and is reported) first
        const from = seen.length;
        await cdp.send("Input.synthesizeTapGesture", { x: point.x, y: point.y, duration: 1200, tapCount: 1, gestureSourceType: "touch" });
        await wait("selection", from);
        await sleep(800); // a second report would come within this
        const longPress = picked(from);
        // A handle drag: the selection's end moved word by word, 40 ms apart (closer than the settle
        // time), with no pointer events, as the browser's handles move it.
        const dragFrom = seen.length;
        for (let i = 0; i < 5; i += 1) {
          await section.evaluate(() => document.getSelection()!.modify("extend", "forward", "word"));
          await sleep(40);
        }
        await wait("selection", dragFrom);
        await sleep(800);
        const adjusted = picked(dragFrom);
        const clearFrom = seen.length;
        await client.command("clearSelection", {});
        await wait("selection", clearFrom);
        await sleep(800);
        const cleared = picked(clearFrom);
        const kept = await section.evaluate(() => (window as any).__pointerupsKept);
        await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: false });
        return { pointerupsKeptFromPage: kept, longPress, adjusted, cleared };
      });
      await attempt("touchCancel", async () => {
        // A swipe the system takes over (Android's back gesture): foliate follows the finger, then
        // gets touchcancel, not touchend (review of the reader-view module, finding (g)).
        if (browser.browserType().name() !== "chromium") return "not possible: Playwright WebKit has no touch input but tap";
        const cdp = await page.context().newCDPSession(page);
        await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
        const position = () => page.evaluate(() => {
          const renderer = (document.querySelector("foliate-view") as any)?.renderer;
          return renderer ? { page: renderer.page, start: Math.round(renderer.start), size: Math.round(renderer.size) } : null;
        });
        await sleep(500);
        const before = await position();
        if (!before) return "no paginator";
        const y = Math.round(FRAME.height / 2);
        const x0 = Math.round(FRAME.width * 0.7);
        await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: x0, y }] });
        for (let i = 1; i <= 8; i += 1) {
          await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x0 - Math.round((before.size * 0.4 * i) / 8), y }] });
          await sleep(16);
        }
        const during = await position();
        await cdp.send("Input.dispatchTouchEvent", { type: "touchCancel", touchPoints: [] });
        await sleep(1200);
        const after = await position();
        await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: false });
        const back = !!after && after.start === before.start;
        if (!back) smokeFailures.push("touchCancel: the page did not snap back");
        return { before, during, after, back };
      });
      await attempt("readAloud", async () => {
        const from = seen.length;
        await client.command("tts", { action: "play", rate: 1.2, voice: "Daniel" });
        const speak = (await wait("speak", from))[0]?.payload;
        if (!speak) return { speak: null, states: after("ttsState", from).map((e) => e.payload.mode) };
        client.notify("speechEvent", { utterance: speak.utterance, event: "boundary", charIndex: 10 });
        client.notify("speechEvent", { utterance: speak.utterance, event: "end" });
        let next: any = null;
        for (let t = 0; t < 3000 && !next; t += 50) {
          next = after("speak", from).find((e) => e.payload.utterance !== speak.utterance)?.payload ?? null;
          if (!next) await sleep(50);
        }
        await client.command("tts", { action: "stop" });
        return { first: speak.text.slice(0, 40), voice: speak.voice, rate: speak.rate, nextBlock: !!next, states: [...new Set(after("ttsState", from).map((e) => e.payload.mode))] };
      });
      await attempt("jumpGuard", async () => {
        const from = seen.length;
        const far = fixture.atoms[15].href;
        const held = (await client.command("goTo", { target: { href: far } })).payload.held;
        const blocked = after("jumpBlocked", from)[0]?.payload ?? null;
        await client.command("goTo", { target: { href: far }, confirmed: true });
        await sleep(1500);
        const landing = after("relocate", from).at(-1)?.payload;
        return { held, blocked, confirmedLanding: landing?.admitted ? `atom ${landing.admitted.atom}` : "not admitted" };
      });
      await attempt("setInteractive", async () => {
        await client.command("setInteractive", { interactive: false });
        const inert = await page.evaluate(() => (document.getElementById("holder") as HTMLElement).inert);
        await client.command("setInteractive", { interactive: true });
        return { inert };
      });
      await attempt("history", async () => { await client.command("history", { direction: "back" }); await sleep(800); return "ok"; });
    },
  });
  return out;
}

async function importCheck(browser: any, file: Buffer, name: string) {
  // The web's converter.
  const webContext = await browser.newContext({ serviceWorkers: "block" });
  await webContext.addInitScript((golden: unknown) => { (window as any).__golden = golden; }, { config: { bookId: BOOK_ID, title: "x", atoms: [], bookmark: 0, cfi: null }, frame: FRAME });
  await webContext.route("**/*", async (route: any) => {
    if (!/^https?:$/.test(new URL(route.request().url()).protocol)) return route.continue();
    const url = new URL(route.request().url());
    const path = join(options.harness, url.pathname === "/" ? "index.html" : url.pathname);
    if (url.origin === WEB_ORIGIN && path.startsWith(options.harness) && existsSync(path) && !url.pathname.startsWith("/api/"))
      return route.fulfill({ status: 200, headers: { "Content-Type": contentType(path) }, body: readFileSync(path) });
    return route.fulfill({ status: 404, headers: { "Content-Type": "application/json" }, body: "{}" });
  });
  const webPage = await webContext.newPage();
  await webPage.goto(`${WEB_ORIGIN}/index.html`);
  await webPage.waitForFunction(() => typeof (window as any).__golden?.convert === "function");
  const web = await webPage.evaluate(({ b64, n }: { b64: string; n: string }) => (window as any).__golden.convert(b64, n), { b64: file.toString("base64"), n: name });
  await webContext.close();
  // The import host, through the protocol.
  const importHtml = readFileSync(options.hostHtml.replace(/reader\.html$/, "import.html"), "utf8");
  const context = await browser.newContext({ serviceWorkers: "block" });
  const token = randomBytes(16).toString("base64url");
  const blocked: string[] = [];
  await context.route("**/*", async (route: any) => {
    if (!/^https?:$/.test(new URL(route.request().url()).protocol)) return route.continue(); // blob:, data: (WebKit routes them)
    const url = new URL(route.request().url());
    if (url.origin === READER_ORIGIN && url.pathname === "/import.html")
      return route.fulfill({ status: 200, headers: { "Content-Type": "text/html", "Content-Security-Policy": hostManifest.import.csp.header.android }, body: importHtml });
    if (url.origin === READER_ORIGIN && url.pathname === `/book/${token}`)
      return route.fulfill(serveRange(file, route.request().headers().range));
    blocked.push(url.href);
    return route.fulfill({ status: 403, body: "" });
  });
  let page: any;
  let client!: ReaderHostClient;
  await context.exposeBinding("__goldenPost", (source: any, json: string) => { if (source.frame === page?.mainFrame()) client.receive(json); });
  await context.addInitScript(() => { const post = (window as any).__goldenPost; (window as any).mothli = { postMessage: (m: string) => post(m) }; });
  page = await context.newPage();
  let chain = Promise.resolve();
  const chunks: string[] = [];
  client = new ReaderHostClient({
    transport: { send: (json) => { chain = chain.then(() => page.evaluate((m: string) => (window as any).__mothliDeliver(m), json)).catch(() => {}); } },
    init: { platform: "android", reducedMotion: false, mode: "import" },
    randomBytes: (n) => new Uint8Array(randomBytes(n)),
    onEvent: (type, payload: any) => { if (type === "converted") chunks[payload.index] = payload.base64; },
  });
  await page.goto(`${READER_ORIGIN}/import.html`);
  for (let i = 0; i < 100 && client.state !== "live"; i += 1) await sleep(50);
  await sleep(200); // init acknowledged
  const reply = await client.request("convert", { url: `${READER_ORIGIN}/book/${token}`, size: file.length, name, type: "" }, 30_000);
  const out = Buffer.concat(chunks.map((chunk) => Buffer.from(chunk, "base64")));
  await context.close();
  return {
    file: name, inputBytes: file.length, web, host: { name: reply.payload.name, bytes: out.length, chunks: reply.payload.chunks, sha256: sha256(out) },
    equal: web.sha256 === sha256(out) && web.bytes === out.length, blocked,
  };
}

// ---------------------------------------------------------------------------------------------

/** A finger on the page and off it again, as fast as the engine allows: the touch events foliate
 * listens for (Chromium's DevTools touch input, WebKit's touchscreen). */
async function touchPage(page: any, x: number, y: number) {
  if (page.context().browser().browserType().name() === "chromium") {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await cdp.detach();
  } else await page.touchscreen.tap(x, y);
}

/** A finger down, the page moved 4 px as a finger moves it, the finger up: foliate's snap then
 * runs with the page off its whole page (Chromium only; a no-op in WebKit, see `jitterTouch`). */
async function jitterTouch(page: any, frame: Frame) {
  if (page.context().browser().browserType().name() !== "chromium") return;
  const x = Math.round(frame.width / 2);
  const y = Math.round(frame.height / 2);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
  await page.evaluate(() => (document.querySelector("foliate-view") as any).renderer.scrollBy(4, 0));
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await cdp.detach();
  await sleep(800); // the snap's 300 ms animation and its announcement
}

/** A tap as a finger makes one: touch events, then the click the page reports as `tap`. */
async function touchTap(page: any, x: number, y: number) {
  if (page.context().browser().browserType().name() === "chromium") {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.synthesizeTapGesture", { x, y, duration: 40, tapCount: 1, gestureSourceType: "touch" });
    await cdp.detach();
  } else await page.touchscreen.tap(x, y);
}
const paginatorState = (page: any) => page.evaluate(() => {
  const r = (document.querySelector("foliate-view") as any)?.renderer;
  return r ? { page: r.page, pages: r.pages, start: r.start, end: r.end, size: r.size, viewSize: r.viewSize } : null;
});

/** Names on the page shown, in the top window's coordinates, from the section frames. */
async function namesOnScreen(page: any, device: Device) {
  const found: { name: string; left: number; right: number; top: number; bottom: number }[] = [];
  for (const frame of page.frames()) {
    if (frame === page.mainFrame()) continue;
    const box = await (await frame.frameElement()).boundingBox();
    if (!box) continue;
    const rects = await frame.evaluate(() => {
      const out: { name: string; left: number; right: number; top: number; bottom: number }[] = [];
      const walker = document.createTreeWalker(document.body, 4);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        for (const match of (node.nodeValue ?? "").matchAll(/Margaret|Elizabeth|Walton|Victor/g)) {
          const range = document.createRange();
          range.setStart(node, match.index!);
          range.setEnd(node, match.index! + match[0].length);
          for (const r of range.getClientRects()) out.push({ name: match[0], left: r.left, right: r.right, top: r.top, bottom: r.bottom });
        }
      }
      return out;
    }).catch(() => []);
    for (const r of rects) {
      const shifted = { ...r, left: r.left + box.x, right: r.right + box.x, top: r.top + box.y, bottom: r.bottom + box.y };
      if (shifted.left >= 0 && shifted.right <= device.width && shifted.top >= 0 && shifted.bottom <= device.height) found.push(shifted);
    }
  }
  return found;
}

/** Exercise the mobile host's desktop margins and resize during the turn animation. */
async function desktopTurns(browser: any, fixture: Fixture) {
  const result = await hostRun(browser, fixture, {
    name: "desktop turns", bookmark: 5, steps: [{ open: true, settle: 800 }, { close: true }],
  }, {
    device: { name: "desktop", width: 820, height: 960, scale: 2 }, tapZones: true,
    onPage: async (page, _notes, client, seen) => {
      const position = () => seen.filter((e) => e.type === "relocate").at(-1)?.payload;
      const next = () => client.command("turn", { direction: "next" });
      await page.mouse.click(815, 480);
      await sleep(500);
      if (position()?.geometry?.page !== 2) throw Error("right margin failed to turn exactly once");
      await page.keyboard.press("ArrowRight");
      await sleep(500);
      if (position()?.geometry?.page !== 3) throw Error("right arrow failed to turn exactly once");
      await next();
      const turn = next();
      await sleep(115);
      await page.setViewportSize({ width: 1366, height: 1060 });
      await turn;
      await sleep(800);
      const view = await paginatorState(page);
      const spread = view.start / view.size;
      if (Math.abs(spread - Math.round(spread)) > 0.01) throw Error("partially visible columns after resize");
      await page.setViewportSize({ width: 820, height: 960 });
      await sleep(800);
      if (position()?.geometry?.page !== 5) throw Error("resize lost the target page");
      await Promise.all([next(), next()]);
      if (position()?.geometry?.page !== 7) throw Error("rapid turns lost a page");
    },
  });
  const errors = result.events.filter((e) => e.startsWith("error"));
  if (errors.length) throw Error(errors.join("\n"));
}

async function touchLab(launchers: Record<string, any>) {
  const bytes = readFileSync(join(options.fixtures, "frankenstein.epub"));
  const fixture: Fixture = { name: "frankenstein", bytes, atoms: goldenManifest(bytes).atoms };
  for (const engine of options.engines) {
    const browser = await launchers[engine].launch({ headless: true });
    if (process.env.TOUCH_LAB_DESKTOP) {
      try { await desktopTurns(browser, fixture); }
      finally { await browser.close(); }
      continue;
    }
    for (const device of DEVICES) {
      const log = (line: string) => console.log(`${engine} ${device.name}: ${line}`);
      if (process.env.TOUCH_LAB_RESTORE !== undefined) {
        // Read a few pages, then reopen at that place as a restore does, and watch what the page
        // announces and what is sent.
        let saved = "";
        const first = await hostRun(browser, fixture, { name: "restore-before", bookmark: 5, steps: [{ open: true, settle: 3000 }, { turn: "next", times: 3, gap: 800 }, { wait: 1500 }, { close: true }] }, { device });
        saved = first.relocations.filter((r) => !r.blank).at(-1)?.cfi ?? "";
        const run = await hostRun(browser, fixture, { name: "restore", bookmark: 5, steps: [{ open: true, settle: 5000 }, { close: true }] }, { device, savedCfi: saved });
        log(`saved ${saved.replace(/^epubcfi\(\/6\/\d+!\/4\/2\[[^\]]+\]/, "…")}`);
        log(`restore relocations: ${run.relocations.map((r) => `${r.t}ms ${r.page}/${r.pages} ${String(r.cfi).replace(/^epubcfi\(\/6\/\d+!\/4\/2\[[^\]]+\]/, "…")}`).join(" | ")}`);
        log(`restore requests: ${run.requests.filter((line) => /PUT|POST/.test(line)).map((line) => line.slice(0, 140)).join(" || ")}`);
        continue;
      }
      if (process.env.TOUCH_LAB_NAMES !== undefined) {
        await hostRun(browser, fixture, { name: "touch-lab-names", bookmark: 1, steps: [{ open: true, settle: 3000 }, { close: true }] }, {
          device,
          onPage: async (page, _notes, client, seen) => {
            await client.command("setNames", { enabled: true, people: ["Margaret", "Elizabeth", "Walton", "Victor"].map((name, i) => ({ entity_id: i + 1, canonical_name: name, type: "character" })) });
            for (let turn = 0; turn < 6; turn += 1) {
              const names = await namesOnScreen(page, device);
              for (const name of names) {
                for (const [where, x] of [["left", name.left + 5], ["middle", (name.left + name.right) / 2], ["right", name.right - 5]] as const) {
                  const from = seen.length;
                  await touchTap(page, Math.round(x), Math.round((name.top + name.bottom) / 2));
                  await sleep(500);
                  const got = seen.slice(from).filter((e) => e.type === "nameTap" || e.type === "tap").map((e) => e.type === "nameTap" ? `card ${e.payload.calledAs}` : `tap at ${Math.round(e.payload.x)}`);
                  log(`${name.name} at x ${Math.round(name.left)}-${Math.round(name.right)}, y ${Math.round(name.top)}: ${where} (x ${Math.round(x)}): ${got.join(", ") || "nothing"}`);
                }
              }
              await client.command("turn", { direction: "next" });
              await sleep(800);
            }
          },
        });
        continue;
      }
      const failReads = { on: false };
      await hostRun(browser, fixture, { name: "touch-lab", bookmark: 5, steps: [{ open: true, settle: 3000 }, { close: true }] }, {
        device, tapZones: true, failBookReads: failReads,
        onPage: async (page, notes, _client, seen) => {
          const relocs = () => seen.filter((event) => event.type === "relocate").map((event) => event.payload);
          const fmt = (r: any) => `s${r.section} ${r.geometry ? `${r.geometry.page}/${r.geometry.pages}` : "-"}${r.blank ? " blank" : ""} ${String(r.cfi).replace(/^epubcfi\(\/6\/\d+!\/4\/2\[[^\]]+\]/, "…")}`;
          const right = { x: Math.round(device.width * 0.85), y: Math.round(device.height * 0.5) };
          if (process.env.TOUCH_LAB_JITTER !== undefined) {
            // A tap whose finger moves a few pixels in a few milliseconds (Chromium only: WebKit's
            // touchscreen can only tap).
            if (page.context().browser().browserType().name() !== "chromium") return;
            for (let k = 1; k <= 3; k += 1) {
              const from = seen.length;
              const cdp = await page.context().newCDPSession(page);
              const x = Math.round(device.width / 2);
              const y = Math.round(device.height / 2);
              await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
              await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x - 4, y }] });
              await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
              await cdp.detach();
              await sleep(1200);
              log(`jittery tap ${k}: ${seen.slice(from).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ") || "no relocation"}; paginator page ${(await paginatorState(page))?.page}`);
            }
            return;
          }
          if (process.env.TOUCH_LAB_LOCK !== undefined) {
            // Can foliate's #locked stick? A turn crossing into the next section, whose load is slow,
            // and the snap a touch makes while that load is pending.
            for (let i = 0; i < 40; i += 1) {
              const g = relocs().at(-1)?.geometry;
              if (g && g.page === g.pages - 2) break;
              await page.evaluate(() => (document.querySelector("foliate-view") as any).renderer.next());
              await sleep(300);
            }
            log(`at ${fmt(relocs().at(-1))}`);
            const delay = Number(process.env.TOUCH_LAB_LOCK || 350);
            await page.evaluate(({ ms, raw }: { ms: number; raw: boolean }) => {
              const r = (document.querySelector("foliate-view") as any).renderer;
              (window as any).__turn = "pending";
              void Promise.resolve(r.next()).then(() => { (window as any).__turn = "settled"; }, () => { (window as any).__turn = "rejected"; });
              // raw: foliate's own snap, past the engine's guard (touchCancel.ts)
              setTimeout(() => (raw ? Object.getPrototypeOf(r).snap.call(r, 0, undefined) : r.snap(0, undefined)), ms);
            }, { ms: delay, raw: !!process.env.TOUCH_LAB_RAW });
            await sleep(3000);
            log(`turn ${await page.evaluate(() => (window as any).__turn)}; after the crossing: ${relocs().slice(-4).map(fmt).join(" | ")}`);
            for (let k = 1; k <= 3; k += 1) {
              const before = relocs().length;
              await page.evaluate(() => { void (document.querySelector("foliate-view") as any).renderer.next(); });
              await sleep(1200);
              log(`next() ${k}: ${relocs().slice(before).map(fmt).join(" | ") || "nothing moved"}`);
            }
            return;
          }
          if (process.env.TOUCH_LAB_MID !== undefined) {
            // Mid-section: next() as native's turn calls it, and the snap a tap's touchend schedules
            // for the next frame, in either order.
            for (const order of ["snap-first", "next-first"]) {
              await page.evaluate((first: string) => {
                const r = (document.querySelector("foliate-view") as any).renderer;
                if (first === "snap-first") { requestAnimationFrame(() => r.snap(0, undefined)); setTimeout(() => void r.next(), 20); }
                else { void r.next(); requestAnimationFrame(() => r.snap(0, undefined)); }
              }, order);
              await sleep(1200);
              log(`mid ${order}: ${relocs().slice(-3).map(fmt).join(" | ")}; paginator ${JSON.stringify(await paginatorState(page))}`);
            }
            return;
          }
          for (let i = 0; i < 40; i += 1) {
            const g = relocs().at(-1)?.geometry;
            if (g && g.page === g.pages - 2) break;
            await touchTap(page, right.x, right.y);
            await sleep(700);
          }
          log(`at ${fmt(relocs().at(-1))}; paginator ${JSON.stringify(await paginatorState(page))}`);
          if (process.env.TOUCH_LAB_FAIL !== undefined) {
            // A tap on the last page while the next section's load fails; then reads work again.
            failReads.on = true;
            const before = seen.length;
            await touchTap(page, right.x, right.y);
            await sleep(2000);
            failReads.on = false;
            log(`tap with the next section failing to load: ${seen.slice(before).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ") || "no relocation"}; ${notes.slice(-3).join("; ")}`);
            let stuck = 0;
            for (let k = 1; k <= 3; k += 1) {
              const from = seen.length;
              const was = relocs().at(-1)?.cfi;
              await touchTap(page, right.x, right.y);
              await sleep(1500);
              const moved = seen.slice(from).some((e) => e.type === "relocate" && e.payload.cfi !== was);
              if (!moved) stuck += 1;
              log(`then tap ${k}: ${moved ? "turned" : "DID NOT TURN"} ${seen.slice(from).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ")}`);
            }
            const swipeFrom = seen.length;
            await page.evaluate(() => { const r = (document.querySelector("foliate-view") as any).renderer; Object.getPrototypeOf(r).snap.call(r, 3, 3); });
            await sleep(1500);
            log(`then a swipe's snap: ${seen.slice(swipeFrom).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ") || "nothing"}`);
            log(`RESULT failed load: ${stuck ? `stuck (${stuck}/3 taps did not turn)` : "taps turn"}`);
            return;
          }
          if (process.env.TOUCH_LAB_DOUBLE !== undefined) {
            // Two taps on the last page, a short gap apart, as the section after it loads slowly
            // (--section-delay); then: do taps still turn?
            const gap = Number(process.env.TOUCH_LAB_DOUBLE || 150);
            const before = seen.length;
            const second = sleep(gap).then(() => touchTap(page, right.x, right.y));
            await touchTap(page, right.x, right.y);
            await second;
            await sleep(Number(process.env.TOUCH_LAB_SETTLE || 3000));
            log(`two taps ${gap} ms apart: ${seen.slice(before).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ")}`);
            let stuck = 0;
            for (let k = 1; k <= 3; k += 1) {
              const from = seen.length;
              const was = relocs().at(-1)?.cfi;
              await touchTap(page, right.x, right.y);
              await sleep(1500);
              const moved = seen.slice(from).some((e) => e.type === "relocate" && e.payload.cfi !== was);
              if (!moved) stuck += 1;
              log(`then tap ${k}: ${moved ? "turned" : "DID NOT TURN"} ${seen.slice(from).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ")}`);
            }
            log(`RESULT gap ${gap}: ${stuck ? `stuck (${stuck}/3 taps did not turn)` : "taps turn"}`);
            return;
          }
          if (process.env.TOUCH_LAB_RACE) {
            // next() as native's turn calls it, then the snap foliate's touchend schedules, after a delay.
            const delay = Number(process.env.TOUCH_LAB_RACE);
            await page.evaluate((ms: number) => {
              const r = (document.querySelector("foliate-view") as any).renderer;
              void r.next();
              setTimeout(() => requestAnimationFrame(() => r.snap(0, undefined)), ms);
            }, delay);
            await sleep(1500);
            log(`race (snap ${delay} ms after next): ${relocs().slice(-6).map(fmt).join(" | ")}; paginator ${JSON.stringify(await paginatorState(page))}`);
          }
          for (let k = 1; k <= 4; k += 1) {
            const from = seen.length;
            const noteFrom = notes.length;
            await touchTap(page, right.x, right.y);
            await sleep(1500);
            log(`tap ${k}: ${seen.slice(from).filter((e) => e.type === "relocate").map((e) => fmt(e.payload)).join(" | ") || "no relocation"}; ${notes.slice(noteFrom).join("; ")}; paginator ${JSON.stringify(await paginatorState(page))}`);
          }
        },
      });
    }
    await browser.close();
  }
}

async function main() {
  const { chromium, webkit } = await import(options.playwright);
  const launchers: Record<string, any> = { chromium, webkit };
  if (options.touchLab) return touchLab(launchers);
  const fixtures: Fixture[] = ["frankenstein", "pride-and-prejudice"].map((name) => {
    const bytes = readFileSync(join(options.fixtures, `${name}.epub`));
    return { name, bytes, atoms: goldenManifest(bytes).atoms };
  });
  const report: Record<string, unknown> = { commit: options.commit, host: { sha256: hostManifest.sha256, bytes: hostManifest.bytes }, engines: {} };
  let failures = 0;
  if (options.repeat) {
    // The stability check: each matching script N times per engine and book, both paths, against
    // each other and against the stored golden. Nothing is written but the report.
    const scripts = options.probe ? PROBE_SCRIPTS : SCRIPTS;
    const summary: Record<string, unknown> = {};
    for (const engine of options.engines) {
      const browser = await launchers[engine].launch({ headless: true });
      for (const fixture of fixtures) {
        for (const script of scripts) {
          const key = `${fixture.name}.${script.name}`;
          if (options.only && !key.includes(options.only)) continue;
          const runs: unknown[] = [];
          let passes = 0;
          for (let i = 0; i < options.repeat; i += 1) {
            const web = await webRun(browser, fixture, script);
            const host = await hostRun(browser, fixture, script);
            const verdict = compareRuns(web, host, script, engine);
            const file = join(options.goldens, engine, `${key}.json`);
            const stored = !options.probe && existsSync(file) ? JSON.parse(readFileSync(file, "utf8")).requests : null;
            const golden = stored === null ? "none" : JSON.stringify(stored) === JSON.stringify(verdict.h) ? "matches" : "DIFFERS";
            const pass = verdict.ok && golden !== "DIFFERS";
            if (pass) passes += 1;
            const line = { i, pass, exact: verdict.exact, race: verdict.race, barrier: verdict.barrier && [verdict.barrier.web.ok, verdict.barrier.host.ok],
              blank: verdict.blank && { web: verdict.blank.web.ok, host: verdict.blank.host.ok }, golden,
              dropped: { web: dropped(web), host: dropped(host) },
              ...(pass ? {} : { firstDifference: verdict.firstDifference, blankDetail: verdict.blank,
                webRequests: verdict.w, hostRequests: verdict.h, webTurns: web.turns, hostTurns: host.turns, webRelocations: web.relocations, hostRelocations: host.relocations }) };
            runs.push(line);
            console.log(`${engine} ${key} #${i + 1}: ${pass ? "pass" : verdict.notReady ? "FAIL, NOT READY (runner timeout under load)" : "FAIL"} requests web=${verdict.w.length} host=${verdict.h.length} exact=${verdict.exact} race=${verdict.race?.equivalent ?? "-"} barrier=${line.barrier ?? "-"} noBlankPlace=${line.blank ? `${line.blank.web}/${line.blank.host}` : "-"} golden=${golden} dropped web=${line.dropped.web} host=${line.dropped.host}`);
          }
          summary[`${engine} ${key}`] = { passes, runs: options.repeat, ungated: !!options.ungated, sectionDelay: options.sectionDelay ?? 0, details: runs };
          console.log(`${engine} ${key}: ${passes}/${options.repeat} passed`);
        }
      }
      await browser.close();
    }
    if (invalidOutgoing.length) { console.log(`invalid outgoing page messages: ${invalidOutgoing.join(" | ")}`); process.exitCode = 1; }
    summary.invalidOutgoing = invalidOutgoing;
    writeFileSync(options.report, `${JSON.stringify(summary, null, 1)}\n`);
    console.log(`report: ${options.report}`);
    return;
  }
  for (const engine of options.engines) {
    const browser = await launchers[engine].launch({ headless: true });
    const version = browser.version();
    const results: Record<string, unknown> = {};
    for (const fixture of fixtures) {
      for (const script of SCRIPTS) {
        const key = `${fixture.name}.${script.name}`;
        if (options.only && !key.includes(options.only)) continue;
        const started = Date.now();
        const web = await webRun(browser, fixture, script);
        const host = await hostRun(browser, fixture, script);
        const verdict = compareRuns(web, host, script, engine);
        const hostRequests = verdict.h;
        if (!verdict.ok) failures += 1;
        const golden = {
          engine, version, frame: FRAME, fixture: { name: fixture.name, sha256: sha256(fixture.bytes), atoms: fixture.atoms.length },
          script: script.name, sourceTree: options.sourceTree, requests: hostRequests, events: host.events,
        };
        const file = join(options.goldens, engine, `${key}.json`);
        let goldenMatch: string = "written";
        if (existsSync(file) && !options.update) {
          const stored = JSON.parse(readFileSync(file, "utf8"));
          goldenMatch = JSON.stringify(stored.requests) === JSON.stringify(golden.requests) ? "matches" : "DIFFERS";
          if (goldenMatch === "DIFFERS") failures += 1;
        } else {
          mkdirSync(join(options.goldens, engine), { recursive: true });
          writeFileSync(file, `${JSON.stringify(golden, null, 1)}\n`);
        }
        const kinds = (lines: string[]) => Object.entries(lines.reduce<Record<string, number>>((count, line) => {
          const kind = line.split(" ").slice(0, 2).join(" ").replace(`/api/books/${BOOK_ID}`, "");
          count[kind] = (count[kind] ?? 0) + 1;
          return count;
        }, {}));
        results[key] = {
          ok: verdict.ok, exact: verdict.exact, race: verdict.race, barrierProperty: verdict.barrier, noBlankPlace: verdict.blank,
          golden: goldenMatch, requests: hostRequests.length, kinds: Object.fromEntries(kinds(hostRequests)),
          relocations: host.events.filter((line) => line.startsWith("relocate")).length,
          webNotes: web.notes.filter((note) => !note.startsWith("other route")).slice(0, 5),
          hostNotes: host.notes.slice(0, 5), firstDifference: verdict.firstDifference, seconds: Math.round((Date.now() - started) / 1000),
          ...(verdict.exact ? {} : { web: verdict.w, host: verdict.h }),
        };
        console.log(`${engine} ${key}: ${verdict.notReady ? "FAIL, NOT READY (runner timeout under load)" : !verdict.ok ? "FAIL" : verdict.exact ? (verdict.loose && JSON.stringify(verdict.w) !== JSON.stringify(verdict.h) ? "host = web but the opening layout's two fields" : "host = web, byte for byte") : "race: host = web by the race rule"}${verdict.blank ? ` (no blank place: ${verdict.blank.web.ok}/${verdict.blank.host.ok})` : ""}, golden ${goldenMatch}, ${hostRequests.length} requests, ${host.events.length} events`);
      }
    }
    // A hostile book through the host page: with its CSP, and with no CSP at all (header off, meta
    // tag removed) so the neutraliser stands alone.
    const probe = hostileBook();
    const probeScript: Script = { name: "probe", bookmark: 0, steps: [{ open: true, settle: 3000 }, { turn: "next", times: 10, gap: 600 }, { close: true }] };
    const clickLink = async (page: any) => {
      // A data: document posts to the page (it has an opaque origin): any such post is a script that ran.
      // Only from a document of the book: one of the page's origin, or an opaque one (a data: document).
      await page.evaluate(() => addEventListener("message", (event) => {
        if (event.origin !== location.origin && event.origin !== "null") return;
        if (String(event.data).startsWith("pwned")) (window as any).__goldenPwned = String(event.data);
      }));
      // Follow the javascript: link, then the data: links, inside the book frame, as a reader's tap would.
      for (const frame of page.frames()) {
        if (frame === page.mainFrame()) continue;
        await frame.evaluate(() => (document.querySelector("a") as HTMLAnchorElement | null)?.click()).catch(() => {});
        await frame.evaluate(() => { for (const a of document.querySelectorAll("a.data")) a.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })); }).catch(() => {});
      }
      await sleep(800);
    };
    // Review S5: what a script that got past the neutraliser and the CSP would find for WebRTC, in
    // the page and in each section frame (the guard runs first there and removes itself), and the
    // residual: a fresh frame made from a section still has it.
    const webRtc = async (page: any) => {
      // frameGuard.ts WINDOW_NAMES, then navigator's (review S5, F2).
      const names = ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "WebSocket", "WebSocketStream", "WebTransport",
        "EventSource", "Worker", "SharedWorker", "navigator.sendBeacon", "navigator.serviceWorker"];
      const top = await page.evaluate((list: string[]) => list.map((name) => name.startsWith("navigator.")
        ? typeof (navigator as any)[name.slice(10)] : typeof (window as any)[name]), names);
      // foliate's section frames are the page's children; a frame inside a section is the book's own
      // (here the opening's iframe, about:blank once its data: source is removed): the residual.
      const sections: unknown[] = [];
      const inBook: unknown[] = [];
      for (const frame of page.frames()) {
        if (frame === page.mainFrame()) continue;
        (frame.parentFrame() === page.mainFrame() ? sections : inBook).push(await frame.evaluate((list: string[]) => {
          const w = window as any;
          const types = list.map((name) => name.startsWith("navigator.") ? typeof w.navigator[name.slice(10)] : typeof w[name]);
          // Review F1: the main frame's native handler, as a book frame would call it.
          const parentHandler = typeof (parent as any).mothli;
          let replaced = false;
          try { w.RTCPeerConnection = function () {}; replaced = typeof w.RTCPeerConnection === "function"; } catch { /* pinned */ }
          const guardLeft = !!document.head?.querySelector("script:not([type])");
          const fresh = document.createElement("iframe");
          document.body.append(fresh);
          const freshFrame = `${typeof (fresh.contentWindow as any)?.RTCPeerConnection}/${typeof (fresh.contentWindow as any)?.WebSocket}`;
          fresh.remove();
          // Review S6: no file input the reader could tap into the system's picker.
          const fileInputsEnabled = document.querySelectorAll("input[type=file i]:not([disabled])").length;
          return { section: document.title, types, replaced, guardLeft, freshFrame, fileInputsEnabled, parentHandler };
        }, names).catch((error: Error) => `not reached: ${error.message.slice(0, 80)}`));
      }
      return { top, sections, inBook };
    };
    const rtc: Record<string, unknown> = {};
    const withCsp = await hostRun(browser, probe, probeScript, {
      onPage: async (page) => { await clickLink(page); rtc.withCsp = await webRtc(page); },
      beforeClose: async (page) => { rtc.withCspAfterTurns = await webRtc(page); }, // an XHTML chapter by then
    });
    const noCspHtml = hostHtml.replace(/<meta http-equiv="Content-Security-Policy"[^>]*>/, "");
    let control: unknown = null;
    const noCsp = await hostRun(browser, probe, probeScript, {
      html: noCspHtml, withCspHeader: false,
      beforeClose: async (page) => { rtc.withoutCspAfterTurns = await webRtc(page); },
      onPage: async (page, notes) => {
        await clickLink(page);
        rtc.withoutCsp = await webRtc(page);
        notes.push("control start");
        const before = await page.evaluate(() => (window as any).__goldenPwned ?? null);
        // Control: the same chapter, NOT neutralised, in a blob frame of the same page. Its scripts
        // run, so the probe's vectors are live in this engine and the clean result above means
        // something. Then the flag is cleared for the rest of the run.
        const runControl = (markup: string, type: string) => page.evaluate(async ({ markup, type }: { markup: string; type: string }) => {
          const posted: string[] = [];
          const listen = (event: MessageEvent) => {
            if (event.origin !== location.origin && event.origin !== "null") return; // the control frame's documents only
            if (String(event.data).startsWith("pwned")) posted.push(String(event.data).slice(6));
          };
          addEventListener("message", listen);
          const frame = document.createElement("iframe");
          frame.src = URL.createObjectURL(new Blob([markup], { type }));
          document.body.append(frame);
          await new Promise((resolve) => setTimeout(resolve, 800));
          const ran = (window as any).__goldenPwned ?? null;
          // The data: links, followed one at a time (each navigates the frame).
          for (let i = 0; ; i += 1) {
            const link = frame.contentDocument?.querySelectorAll("a.data")[i];
            if (!link) break;
            link.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
            await new Promise((resolve) => setTimeout(resolve, 600));
            frame.src = URL.createObjectURL(new Blob([markup], { type }));
            await new Promise((resolve) => setTimeout(resolve, 600));
          }
          removeEventListener("message", listen);
          frame.remove();
          delete (window as any).__goldenPwned;
          return posted.length ? `${ran}; posted: ${posted.join(", ")}` : ran;
        }, { markup, type });
        const raw = probe as Fixture & { raw: string; rawHtml: string };
        control = { xhtml: await runControl(raw.raw, "application/xhtml+xml"), html: await runControl(raw.rawHtml, "text/html") };
        if (before) (globalThis as any).__probeBefore = before;
      },
    });
    const probeResult = (run: Awaited<ReturnType<typeof hostRun>>) => ({
      scriptRan: run.flags.pwned, deliverWritable: run.flags.deliverWritable,
      forgedAccepted: run.client.stats.processed > 0 && run.notes.some((note) => note.includes("forged")) ? "?" : 0,
      rejectedByNative: run.client.stats.rejected,
      blocked: run.notes.slice(0, run.notes.includes("control start") ? run.notes.indexOf("control start") : undefined).filter((note) => note.startsWith("blocked")),
      blockedByControl: run.notes.includes("control start") ? run.notes.slice(run.notes.indexOf("control start")).filter((note) => note.startsWith("blocked")) : [],
      bookFrameMessages: run.notes.filter((note) => note.startsWith("messages from book frames")),
      relocations: run.events.filter((line) => line.startsWith("relocate")).length,
      logs: run.events.filter((line) => line.startsWith("log") || line.startsWith("error")).slice(0, 6),
    });
    const hostile = { withCsp: probeResult(withCsp), withoutCsp: { ...probeResult(noCsp), scriptRan: (globalThis as any).__probeBefore ?? noCsp.flags.pwned, controlUnneutralisedRan: control }, webRtc: rtc };
    delete (globalThis as any).__probeBefore;
    // Layer 2 alone (no CSP): nothing runs and nothing loads from outside the book.
    if (hostile.withCsp.scriptRan || hostile.withoutCsp.scriptRan || hostile.withoutCsp.blocked.length) failures += 1;
    // WebRTC gone from the page and from every section frame, the guard gone from every DOM.
    const rtcClean = (seen: any) => !!seen && seen.top.every((type: string) => type === "undefined") && seen.sections.length > 0
      && seen.sections.every((frame: any) => typeof frame === "object" && frame.types.every((type: string) => type === "undefined") && !frame.replaced && !frame.guardLeft && frame.fileInputsEnabled === 0 && frame.parentHandler === "undefined");
    if (!["withCsp", "withoutCsp", "withCspAfterTurns", "withoutCspAfterTurns"].every((key) => rtcClean(rtc[key]))) failures += 1;
    console.log(`${engine} hostile book, WebRTC: ${JSON.stringify(rtc)}`);
    console.log(`${engine} hostile book: with CSP ran=${hostile.withCsp.scriptRan} blocked=${hostile.withCsp.blocked.length}, without CSP ran=${hostile.withoutCsp.scriptRan} blocked=${hostile.withoutCsp.blocked.length}, control (not neutralised) ran=${JSON.stringify(control)}, loaded from outside ${JSON.stringify(hostile.withoutCsp.blockedByControl.map((note: string) => note.replace(/^blocked \w+ https:\/\/evil\.invalid\//, "")))}`);
    const smoke = await pageSmoke(browser, fixtures[0]);
    if (smokeFailures.length) { failures += 1; console.log(`${engine} page smoke failed: ${smokeFailures.splice(0).join("; ")}`); }
    console.log(`${engine} page smoke: ${JSON.stringify(smoke)}`);
    // The import host against the web's converter: a small FB2, the whole of Frankenstein as FB2
    // (several `converted` chunks, review N5) and a self-made MOBI.
    const imported = [];
    for (const [file, name] of [
      [fb2Fixture(fixtures[0].bytes), "frankenstein-letters.fb2"],
      [fb2Fixture(fixtures[0].bytes, 28), "frankenstein-whole.fb2"],
      [mobiFixture(fixtures[0].bytes), "frankenstein-letters.mobi"],
    ] as [Buffer, string][]) {
      const result = await importCheck(browser, file, name);
      imported.push(result);
      if (!result.equal) failures += 1;
      console.log(`${engine} import host, ${name}: ${result.equal ? "EPUB bytes = web converter's" : "EPUB BYTES DIFFER"} (${result.host.bytes} bytes, ${result.host.chunks} chunks)`);
    }
    (report.engines as Record<string, unknown>)[engine] = { version, frame: FRAME, results, hostile, smoke, import: imported };
    await browser.close();
  }
  if (invalidOutgoing.length) { failures += 1; console.log(`invalid outgoing page messages: ${invalidOutgoing.join(" | ")}`); }
  report.invalidOutgoing = invalidOutgoing;
  report.failures = failures;
  writeFileSync(options.report, `${JSON.stringify(report, null, 1)}\n`);
  console.log(`report: ${options.report}; failures: ${failures}`);
  process.exitCode = failures ? 1 : 0;
}

void main().catch((error) => {
  console.error(error);
  // Open browsers would keep the process alive: a runner that failed must end.
  process.exit(2);
});
