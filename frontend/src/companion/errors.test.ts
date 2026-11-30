// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { describe, expect, test } from "vitest";
import { createCompanionErrors } from "./errors";
import {
  ALLOWANCE_DAY,
  BOOK_ERROR_ROWS,
  CLOSEOUT_ERROR_ROWS,
  HOME_ERROR_ROWS,
  PEOPLE_ERROR_ROWS,
  READABLE_ROWS,
} from "./fixtures/errorLines";
import { errorOf, FakeApiFailure, isFakeApiFailure } from "./fixtures/fakePorts";
import { KNOWN_BUGS } from "./fixtures/knownBugs";
import { BUSY_LINE, CLEAR_FAILED, readableAnswer } from "./lines";
import type { AskAnswer } from "./wire";

describe("error to line, in the book", () => {
  test.each(BOOK_ERROR_ROWS.map((row) => ({ ...row, label: row.knownBug ? `[${KNOWN_BUGS[row.knownBug].title}] ${row.name}` : row.name })))("$label", ({ error, passage = false, plan = false, line, retry }) => {
    const errors = createCompanionErrors(isFakeApiFailure);
    const reason = errorOf(error);
    expect(errors.needsPlan(reason)).toBe(plan);
    if (plan) return;
    const said = errors.askErrorLine(reason, passage);
    expect(said).toBe(line);
    expect(errors.retryOffered(said)).toBe(retry);
  });

  test("a line from the clear that failed has no Retry", () => {
    expect(createCompanionErrors(isFakeApiFailure).retryOffered(CLEAR_FAILED)).toBe(false);
  });
});

describe("error to line, in the home chat", () => {
  test.each(HOME_ERROR_ROWS)("$name", ({ error, outcome }) => {
    const errors = createCompanionErrors(isFakeApiFailure);
    const reason = errorOf(error);
    if ("plan" in outcome) expect(errors.needsPlan(reason)).toBe(true);
    else expect(errors.homeFailure(reason)).toEqual(outcome);
  });
});

describe("error to line, chapter closeout and Who was that?", () => {
  test.each(CLOSEOUT_ERROR_ROWS)("closeout: $name", ({ error, line }) => {
    expect(createCompanionErrors(isFakeApiFailure).closeoutErrorLine(errorOf(error))).toBe(line);
  });
  test.each(PEOPLE_ERROR_ROWS)("people: $name", ({ error, line }) => {
    expect(createCompanionErrors(isFakeApiFailure).peopleErrorLine(errorOf(error))).toBe(line);
  });
});

describe("pauses", () => {
  test("the allowance is final and its lines are remembered across panels; busy is not", () => {
    const errors = createCompanionErrors(isFakeApiFailure);
    expect(errors.isAllowanceLine(ALLOWANCE_DAY)).toBe(true);
    const shelf = errors.companionPause(new FakeApiFailure(ALLOWANCE_DAY, 429, "allowance_reached"), { shelf: true });
    expect(shelf).toEqual({ line: "We’ve talked a lot today — let’s pick this up tomorrow. Your books and your place in each are right here.", final: true });
    expect(errors.isAllowanceLine(shelf!.line)).toBe(true);
    expect(errors.companionPause(new FakeApiFailure("x", 429, "companion_busy"))).toEqual({ line: BUSY_LINE, final: false });
    expect(errors.isAllowanceLine(BUSY_LINE)).toBe(false);
  });
  test("only the server's failures are recognised", () => {
    const errors = createCompanionErrors(isFakeApiFailure);
    const lookalike = Object.assign(new Error("x"), { status: 429, code: "companion_busy" });
    expect(errors.companionPause(lookalike)).toBeNull();
    expect(errors.needsPlan(Object.assign(new Error("x"), { status: 402, code: "mothli_plan" }))).toBe(false);
  });
});

describe("what a reply reads as", () => {
  test.each(READABLE_ROWS)("$name", ({ answer, text }) => {
    expect(readableAnswer({ as_of_chapter: 1, citations: [], cost: null, ...answer } as unknown as AskAnswer)).toBe(text);
  });
});
