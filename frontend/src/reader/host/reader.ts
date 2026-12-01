/** The reader host page's entry (reader-webview.md 1.4, 4.3): built into one self-contained HTML
 * file by `scripts/build-reader-host.mjs`. It installs the bridge first (keys and the native post
 * function captured before anything else runs, 1.8 layer 4), then the page, then reports errors
 * and console warnings through the protocol. */
import { installBridge } from "./bridge";
import { removeOutsideReach } from "./frameGuard";
import { ReaderHostPage } from "./page";
import { REQUIRED_FEATURES } from "./protocol";

removeOutsideReach(window); // review S5, F2: before any book is opened (frameGuard.ts)

declare const __MOTHLI_COMMIT__: string;
/** True only in a test build (`build-reader-host.mjs --check-outgoing`, the golden runner's). */
declare const __MOTHLI_CHECK_OUTGOING__: boolean;

const holder = document.getElementById("holder")!;
const page = new ReaderHostPage({ holder, origin: location.origin });
const channel = installBridge(
  typeof __MOTHLI_COMMIT__ === "string" ? __MOTHLI_COMMIT__ : "dev",
  (type, payload, reply) => page.handle(type, payload, reply),
  globalThis,
  { checkOutgoing: typeof __MOTHLI_CHECK_OUTGOING__ === "boolean" && __MOTHLI_CHECK_OUTGOING__ },
);

if (!channel) {
  // No native host: nothing to talk to, nothing to show.
  console.error("Mothli reader host: no native channel.");
} else {
  page.attach(channel);
  // A test build reports how many messages it would have sent invalid (the golden runner fails on any).
  if (typeof __MOTHLI_CHECK_OUTGOING__ === "boolean" && __MOTHLI_CHECK_OUTGOING__)
    Object.defineProperty(window, "__mothliInvalidOutgoing", { get: () => channel.invalidOutgoing });
  const features = channel.features;
  const missing = REQUIRED_FEATURES.filter((name) => !features[name]);
  // 3.1 rule 9: without these the book cannot open; native shows the update screen.
  if (missing.length) page.error("bridge", `This reader needs a newer system web view (missing ${missing.join(", ")}).`, true);

  let logged = 0;
  let windowStart = 0;
  const forward = (level: "warn" | "error", args: unknown[]) => {
    const now = Date.now();
    if (now - windowStart > 1000) { windowStart = now; logged = 0; }
    if (++logged > 20) return; // a noisy book cannot flood the bridge (1.8 layer 5)
    const message = args.map((arg) => (arg instanceof Error ? `${arg.name}: ${arg.message}` : String(arg))).join(" ").slice(0, 4000);
    page.emit("log", { level, message });
  };
  const warn = console.warn.bind(console);
  const error = console.error.bind(console);
  console.warn = (...args: unknown[]) => { forward("warn", args); warn(...args); };
  console.error = (...args: unknown[]) => { forward("error", args); error(...args); };
  addEventListener("error", (event) => page.error("bridge", String(event.message || event.error || "error")));
  addEventListener("unhandledrejection", (event) => {
    const reason = (event as PromiseRejectionEvent).reason;
    page.error("bridge", reason instanceof Error ? reason.message : String(reason));
  });
  addEventListener("securitypolicyviolation", (event) => {
    page.emit("log", { level: "warn", message: `blocked by the page policy: ${event.violatedDirective} ${String(event.blockedURI).slice(0, 200)}` });
  });

}

