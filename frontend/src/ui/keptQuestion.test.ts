/** The web's kept question when the browser's storage fails (known bug B2, fixed): the question is
 * kept for this visit, as the store's in-memory copy was written to do. */
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { keepQuestion, keptQuestion, takeKeptQuestion } from "./keptQuestion";

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("kept question when storage fails", () => {
  test("storage full: the question stays for this visit and is handed out once", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    keepQuestion({ book: "full" }, "Who is Harriet?");
    expect(keptQuestion({ book: "full" })).toBe("Who is Harriet?");
    expect(takeKeptQuestion({ book: "full" })).toBe("Who is Harriet?");
    expect(takeKeptQuestion({ book: "full" })).toBeNull();
  });

  test("storage blocked, the signed-in reader unreadable: keeping does not throw, and the question stays", () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);
    expect(() => keepQuestion("home", "What should I read tonight?")).not.toThrow();
    expect(keptQuestion("home")).toBe("What should I read tonight?");
    expect(takeKeptQuestion("home")).toBe("What should I read tonight?");
    expect(keptQuestion("home")).toBeNull();
  });

  test("storage that works: stored as before", () => {
    keepQuestion("home", "Kept?");
    expect(localStorage.getItem("mothli.keptQuestion:local:home")).toBe(JSON.stringify({ question: "Kept?" }));
    expect(keptQuestion("home")).toBe("Kept?");
  });
});
