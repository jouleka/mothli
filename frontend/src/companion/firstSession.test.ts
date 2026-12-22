import { expect, test } from "vitest";
import { createFirstSession, thingsToTry, type MothliStanding } from ".";

const shown = (notes: string[], now: Partial<Parameters<typeof thingsToTry>[1]> = {}) =>
  thingsToTry(new Set(["began", ...notes]), { language: "en", chat: true, standing: { state: "paying", why: null },
    consentMissing: false, names: true, history: true, ...now })
    .map(({ deed, done }) => done ? `${deed} done` : deed).join(", ");
const fresh = (taste?: MothliStanding["taste"]): MothliStanding => ({ state: "new", why: null, taste });

// Catches: a row this reader cannot do, a done one gone, or the card back after it was over.
test("Things to try are what this reader can do now, and what they have done", () => {
  expect(shown([])).toBe("word, cast, name, line, list");
  expect(shown(["done:cast"], { standing: fresh() })).toBe("word, cast done, line, list");
  expect(shown([], { standing: fresh({ book_id: null, through: null }), names: false, history: false })).toBe("word, cast, line");
  expect(shown([], { language: "fr", consentMissing: true })).toBe("line, list");
  expect(shown(["hidden"])).toBe("");
  expect(thingsToTry(new Set(), { language: "en", chat: true, standing: null, consentMissing: false, names: true, history: true })).toEqual([]);
});

// Catches: one reader's notes shown to another, or lost where storage is full.
test("a note is kept for the reader signed in, and for the visit where storage refuses it", () => {
  const kept = new Map<string, string>();
  let who = "a", full = false;
  const store = { getItem: (key: string) => kept.get(key) ?? null, removeItem: () => {},
    setItem: (key: string, value: string) => { if (full) throw new Error("full"); kept.set(key, value); } };
  const session = createFirstSession({ store, owner: () => who });
  session.note("done:word");
  session.note("began");
  who = "b";
  expect(session.notes().has("began")).toBe(false);
  who = "a";
  expect([...createFirstSession({ store, owner: () => who }).notes()]).toEqual(["began"]);
  full = true;
  session.note("picked");
  expect([...session.notes()]).toEqual(["began", "picked"]);
});
