/** The import host page's entry (reader-webview.md 1.7, R14): built into `import.html` by
 * `scripts/build-reader-host.mjs`, beside `reader.html`, with the same bridge and policy. */
import { installBridge } from "./bridge";
import { removeOutsideReach } from "./frameGuard";
import { ImportHostPage } from "./importPage";

declare const __MOTHLI_COMMIT__: string;

removeOutsideReach(window); // review S5, F2 (frameGuard.ts)
const page = new ImportHostPage({ origin: location.origin });
const channel = installBridge(
  typeof __MOTHLI_COMMIT__ === "string" ? __MOTHLI_COMMIT__ : "dev",
  (type, payload, reply) => page.handle(type, payload, reply),
);
if (channel) page.attach(channel);
else console.error("Mothli import host: no native channel.");
