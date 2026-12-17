import { beforeEach, describe, expect, test } from "vitest";
import { clearLeadingColumnBreak, createReaderStylesheets } from "../vendor/foliate-js/paginator.js";
import { fromRange, parse, toRange } from "../vendor/foliate-js/epubcfi.js";

const namespace = "http://www.w3.org/1999/xhtml";
const parseChapter = (content: string) =>
  new DOMParser().parseFromString(
    `<html xmlns="${namespace}">${content}</html>`,
    "application/xhtml+xml",
  );

describe("reader styles in XHTML chapters", () => {
  test("creates active XHTML styles when a chapter omits its head", () => {
    const doc = parseChapter("<body><p>A chapter</p></body>");
    const originalRange = doc.createRange();
    originalRange.setStart(doc.querySelector("p")!.firstChild!, 2);
    originalRange.setEnd(doc.querySelector("p")!.firstChild!, 9);
    const savedBookmark = fromRange(originalRange);
    const [before, after] = createReaderStylesheets(doc);
    after.textContent = "p { line-height: 1.6; }";

    expect(doc.head).not.toBeNull();
    expect(doc.documentElement.firstElementChild).toBe(doc.body);
    expect(before.namespaceURI).toBe(namespace);
    expect(after.namespaceURI).toBe(namespace);
    expect(after).toBeInstanceOf(HTMLStyleElement);
    expect(doc.head?.querySelectorAll("style")).toHaveLength(2);
    expect(doc.body.textContent).toBe("A chapter");
    expect(toRange(doc, parse(savedBookmark)).toString()).toBe(
      originalRange.toString(),
    );
  });

  test("keeps publisher styles between the reader's two override layers", () => {
    const doc = parseChapter(
      '<head><style id="publisher">p { color: black; }</style></head><body><p>A chapter</p></body>',
    );
    const publisher = doc.getElementById("publisher");
    const [before, after] = createReaderStylesheets(doc);

    expect(Array.from(doc.head!.children)).toEqual([before, publisher, after]);
    expect(doc.querySelectorAll("head")).toHaveLength(1);
    expect(publisher?.textContent).toContain("color: black");
  });
});

describe("a forced break at the start of a spine item", () => {
  let doc: Document;
  beforeEach(() => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    doc = frame.contentDocument!;
    return () => frame.remove();
  });

  test("opens in the first column and preserves the next chapter break and saved range", () => {
    // The paginator maps publisher page breaks to column breaks in reflowable EPUBs.
    doc.head.innerHTML = "<style>.chapter, h3 { break-before: column }</style>";
    doc.body.innerHTML = ` <!-- chapter start -->
      <div class="chapter"><h3>The first</h3></div>
      <div class="chapter"><h3>The next</h3></div>`;
    const range = doc.createRange();
    range.selectNodeContents(doc.querySelector("h3")!.firstChild!);
    const bookmark = fromRange(range);

    clearLeadingColumnBreak(doc);

    const before = (element: Element) => doc.defaultView!.getComputedStyle(element).breakBefore;
    expect(before(doc.body.firstElementChild!)).toBe("auto");
    expect(before(doc.body.lastElementChild!)).toBe("column");
    // The heading inside the first box asked for a page of its own too (Project Gutenberg).
    expect([...doc.querySelectorAll("h3")].map(before)).toEqual(["auto", "column"]);
    expect(toRange(doc, parse(bookmark)).toString()).toBe("The first");
  });

  test.each([
    'Introduction <div style="break-before: column">Chapter</div>',
    '<p>Introduction</p><div style="break-before: column">Chapter</div>',
    '<div style="break-before: avoid-column">Chapter</div>',
  ])("keeps the publisher rule in %s", (markup) => {
    doc.body.innerHTML = markup;
    clearLeadingColumnBreak(doc);
    expect(doc.body.innerHTML).toBe(markup);
  });
});
