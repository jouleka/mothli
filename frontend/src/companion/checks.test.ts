// @vitest-environment node
// No DOM: the core runs as it would in another JavaScript engine.
import { describe, expect, test } from "vitest";
import {
  castOutOfBounds,
  closeoutOutOfBounds,
  exchangeShown,
  namesFromPoint,
  passageReplyOutOfBounds,
  replyOutOfBounds,
  requestBookmarkOf,
} from "./checks";
import {
  CLOSEOUT_CHECK_ROWS,
  PASSAGE_CHECK_ROWS,
  POINT,
  REPLY_CHECK_ROWS,
  REQUEST_BOOKMARK_ROWS,
  SHOWN_ROWS,
} from "./fixtures/replyChecks";

describe("the chapter a question asks up to", () => {
  test.each(REQUEST_BOOKMARK_ROWS)("$name", ({ bookmark, readPoint, expected }) => {
    expect(requestBookmarkOf(bookmark, readPoint)).toBe(expected);
  });
});

describe("the three checks of a reply in the book", () => {
  test("every check has a rejecting and an accepting row", () => {
    for (const check of ["as_of_chapter", "citations", "read_frontier"] as const) {
      const rows = REPLY_CHECK_ROWS.filter((row) => row.check === check);
      expect(rows.some((row) => row.reject), check).toBe(true);
      expect(rows.some((row) => !row.reject) || REPLY_CHECK_ROWS.some((row) => row.check === "none" && !row.reject), check).toBe(true);
    }
  });
  test.each(REPLY_CHECK_ROWS)("$check: $name", ({ reply, requestBookmark, readPoint, reject }) => {
    expect(replyOutOfBounds(reply, requestBookmark, readPoint)).toBe(reject);
  });
});

describe("a passage reply cites the passage picked", () => {
  test.each(PASSAGE_CHECK_ROWS)("$name", ({ citation, anchor, reject }) => {
    expect(passageReplyOutOfBounds(citation, anchor)).toBe(reject);
  });
});

describe("a chapter closeout stays within the chapter counter", () => {
  test.each(CLOSEOUT_CHECK_ROWS)("$name", ({ result, bookmark, reject }) => {
    expect(closeoutOutOfBounds(result, bookmark)).toBe(reject);
  });
});

describe("Who was that?", () => {
  test("a cast from past the chapter counter is not shown", () => {
    expect(castOutOfBounds(3, 2)).toBe(true);
    expect(castOutOfBounds(2, 2)).toBe(false);
  });
  test("names must come from the frontier asked with", () => {
    expect(namesFromPoint(POINT, POINT)).toBe(true);
    expect(namesFromPoint({ id: "x" }, POINT)).toBe(false);
  });
});

describe("which exchanges the conversation shows", () => {
  test.each(SHOWN_ROWS)("$name", ({ exchange, bookmark, shown }) => {
    expect(exchangeShown(exchange, bookmark)).toBe(shown);
  });
});
