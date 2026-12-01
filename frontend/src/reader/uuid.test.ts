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
