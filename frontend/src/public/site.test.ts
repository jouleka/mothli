/** What the public read says about the ways of signing in (ADR 0050): the known methods only, in
 * the screens' order, and nothing when the server names none (an older server). */
import { afterEach, describe, expect, test, vi } from "vitest";
import { fetchSite } from "./site";

const answer = (body: unknown) =>
  vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(JSON.stringify(body), { status: 200 }));

afterEach(() => vi.restoreAllMocks());

describe("fetchSite: the ways of signing in", () => {
  test.each([
    [["email", "google", "apple"], ["google", "apple", "email"]],
    [["google"], ["google"]],
    [["google", "password", "auth0"], ["google"]],
  ])("%j is read as %j", async (named, read) => {
    answer({ operator: null, plan: null, writer: null, sign_in_methods: named });
    expect((await fetchSite()).sign_in_methods).toEqual(read);
  });

  test.each([[undefined], [[]], [["password"]], ["google"]])("%j is nothing told", async (named) => {
    answer({ operator: null, plan: null, writer: null, sign_in_methods: named });
    expect("sign_in_methods" in (await fetchSite())).toBe(false);
  });
});
