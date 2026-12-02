// @vitest-environment node
import { afterEach, describe, expect, test, vi } from "vitest";
import { randomUuid } from "./uuid";

const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
afterEach(() => vi.unstubAllGlobals());

describe("randomUuid where crypto.randomUUID is missing", () => {
  test("uses crypto.randomUUID where there is one", () => {
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
    expect(randomUuid()).toBe("00000000-0000-4000-8000-000000000001");
  });
  test("builds a version-4 UUID from getRandomValues (an insecure context)", () => {
    vi.stubGlobal("crypto", { getRandomValues: (bytes: Uint8Array) => bytes.fill(0xab) });
    expect(randomUuid()).toBe("abababab-abab-4bab-abab-abababababab");
  });
  test("falls back to Math.random with no crypto at all (Hermes without a polyfill)", () => {
    vi.stubGlobal("crypto", undefined);
    const ids = new Set(Array.from({ length: 50 }, () => randomUuid()));
    expect(ids.size).toBe(50);
    for (const id of ids) expect(id).toMatch(V4);
  });
});

// The reader, the offline marks in `api.ts` and the companion's exchange ids all go through
// `randomUuid`: a direct `crypto.randomUUID()` throws in an insecure context (a local server reached
// over http by its network address), in Safari before 15.4 and in Hermes.
describe("crypto.randomUUID is called in one place", () => {
  test("no source file but uuid.ts calls it", async () => {
    const { readdirSync, readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const root = join(__dirname, "..");
    const callers: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) {
          if (entry.name !== "vendor" && entry.name !== "node_modules") walk(path);
        } else if (/\.(ts|tsx)$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) && !path.endsWith(join("reader", "uuid.ts"))) {
          const code = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");
          if (/\brandomUUID\s*\(/.test(code)) callers.push(path.slice(root.length + 1));
        }
      }
    };
    walk(root);
    expect(callers).toEqual([]);
  });
});
