// @vitest-environment node
import { describe, expect, test } from "vitest";
import type { Atom } from "../../api";
import { firstChapter, furthestAtOpening, resumeTarget } from "./placing";
import { admitInto, pageReport, sharedPageAtom, type GuardState } from "./relocation";

const atoms = (hrefs: string[]): Atom[] =>
  hrefs.map((href, index) => ({ ordinal: index + 1, href, title: `Chapter ${index + 1}`, part_label: "", char_len: 1000 }));
const guard = (over: Partial<GuardState> = {}): GuardState => ({ lastAtom: 1, maxAtom: 1, allowJump: false, mapped: false, ...over });

describe("sharedPageAtom", () => {
  test("a page shared with a finished chapter is where the next one starts", () => {
    expect(sharedPageAtom(2, 3, () => 3)).toBe(3);
    expect(sharedPageAtom(2, 3, () => 2)).toBe(2);
    expect(sharedPageAtom(2, 3, () => null)).toBe(2);
  });
  test("the page's end is read only when it can matter", () => {
    let asked = 0;
    const end = () => { asked += 1; return 9; };
    expect(sharedPageAtom(3, 3, end)).toBe(3);   // not before the finished counter
    expect(sharedPageAtom(-1, 3, end)).toBe(-1); // not a place in the book
    expect(sharedPageAtom(2, 3, null)).toBe(2);  // no range
    expect(asked).toBe(0);
  });
});

describe("admitInto (the jump guard, guard.ts)", () => {
  test("the next chapter and read ground are admitted and move the guard", () => {
    const state = guard();
    expect(admitInto(2, state)).toBe(true);
    expect(state).toMatchObject({ lastAtom: 2, maxAtom: 2 });
    expect(admitInto(0, state)).toBe(true);
    expect(state).toMatchObject({ lastAtom: 0, maxAtom: 2 });
  });
  test("a far landing is held without the reader's word, and spends it with it", () => {
    const state = guard();
    expect(admitInto(3, state)).toBe(false);
    expect(state).toMatchObject({ lastAtom: 1, maxAtom: 1 });
    state.allowJump = true;
    expect(admitInto(3, state)).toBe(true);
    expect(state).toMatchObject({ lastAtom: 3, maxAtom: 3, allowJump: false });
  });
  test("with the read map every landing is followed; a confirmation is still spent", () => {
    const state = guard({ mapped: true });
    expect(admitInto(3, state)).toBe(true);
    expect(state.allowJump).toBe(false);
    state.allowJump = true;
    expect(admitInto(3, { ...state, lastAtom: 0, maxAtom: 0 })).toBe(true);
  });
});

describe("pageReport", () => {
  const book = atoms(["c1.xhtml", "c2.xhtml", "c3.xhtml"]);
  test("the start of the visible page, never past the chapter", () => {
    expect(pageReport(book, "file-driven", 1, 2, 5)).toEqual({ finalOffset: null, offset: 1200 });
  });
  test("Finish book is offered on the last content page of the last chapter only", () => {
    expect(pageReport(book, "file-driven", 2, 3, 5)).toEqual({ finalOffset: 3000, offset: 2400 });
    expect(pageReport(book, "anchor-driven", 2, 3, 5).finalOffset).toBeNull();
    expect(pageReport(book, "file-driven", 2, 1, 5).finalOffset).toBeNull();
  });
});

describe("resumeTarget (placing)", () => {
  const sections = ["cover.xhtml", "c1.xhtml", "c2.xhtml", "c3.xhtml"];
  const sectionAtom = [-1, 0, 1, 2];
  test("the saved spot, unless a retry asked for the chapter's start", () => {
    const book = atoms(["c1.xhtml", "c2.xhtml", "c3.xhtml"]);
    expect(resumeTarget({ cfi: "epubcfi(/6/6!/4/2/1:0)", bookmark: 1 }, false, book, "file-driven", sectionAtom, sections))
      .toEqual({ exact: "epubcfi(/6/6!/4/2/1:0)" });
    expect(resumeTarget({ cfi: "epubcfi(/6/6!/4/2/1:0)", bookmark: 1 }, true, book, "file-driven", sectionAtom, sections))
      .toEqual({ goTo: "c2.xhtml" });
  });
  test("an older import's bookmark opens the next unread chapter, with its fragment", () => {
    const book = atoms(["c1.xhtml", "c2.xhtml#part", "c3.xhtml"]);
    expect(resumeTarget({ cfi: null, bookmark: 1 }, false, book, "file-driven", [-1, 0, -1, 2], sections))
      .toEqual({ goTo: 0 });
    expect(resumeTarget({ cfi: null, bookmark: 1 }, false, book, "file-driven", sectionAtom, sections))
      .toEqual({ goTo: "c2.xhtml#part" });
    expect(resumeTarget({ cfi: null, bookmark: 9 }, false, book, "file-driven", sectionAtom, sections))
      .toEqual({ goTo: "c3.xhtml" });
  });
  test("a new book, or a chapter that cannot be placed, opens at the start", () => {
    const book = atoms(["c1.xhtml", "https://example.org/c2.xhtml", "c3.xhtml"]);
    expect(resumeTarget({ cfi: null, bookmark: 0 }, false, book, "file-driven", sectionAtom, sections)).toEqual({ goTo: 0 });
    expect(resumeTarget({ cfi: null, bookmark: 1 }, false, book, "file-driven", sectionAtom, sections)).toEqual({ goTo: 0 });
    expect(resumeTarget({ cfi: null, bookmark: 1 }, false, atoms(["c1.xhtml", "100% c2.xhtml"]), "file-driven", [0, 1], ["c1.xhtml", "100% c2.xhtml"]))
      .toEqual({ goTo: 0 });
  });
  // Catches: a free-library book opening on the library's notice and the contents list.
  test("a new book opens on the first of its own chapters, where the server numbers them", () => {
    const book = atoms(["cover.xhtml", "notice.xhtml", "c1.xhtml#start"]).map((one, index) => (index === 2 ? { ...one, content_number: 1 } : { ...one, title: "", content_number: null }));
    const open = (saved: { cfi: string | null; bookmark: number }) =>
      resumeTarget(saved, false, book, "file-driven", [0, 1, 2], ["cover.xhtml", "notice.xhtml", "c1.xhtml"]);
    expect(open({ cfi: null, bookmark: 0 })).toEqual({ goTo: "c1.xhtml#start" });
    expect(open({ cfi: "epubcfi(/6/2!/4)", bookmark: 0 })).toEqual({ exact: "epubcfi(/6/2!/4)" }); // turned back to the cover
  });
  // Catches: Chapter 1 skipped because it is pictures alone, which the server does not number; and
  // a leap past Chapter 1 let through for a reader who had stopped on the contents page.
  test("a first chapter of pictures alone is where the book opens; from a saved spot only the bookmark counts", () => {
    const book = atoms(["contents.xhtml", "c1.xhtml", "c2.xhtml"]).map((one, index) => (
      { ...one, title: ["Contents", "Chapter 1", "Chapter 2"][index], content_number: index === 2 ? 1 : null }));
    expect(firstChapter(book)).toBe(1);
    expect(furthestAtOpening({ cfi: null, bookmark: 0 }, false, book)).toBe(1);
    expect(furthestAtOpening({ cfi: "epubcfi(/6/2!/4)", bookmark: 0 }, false, book)).toBe(0);
    expect(furthestAtOpening({ cfi: "epubcfi(/6/2!/4)", bookmark: 0 }, true, book)).toBe(1); // a retry opens on Chapter 1
  });
  test("anchor-driven books find the chapter's file by its href", () => {
    const book = atoms(["text.xhtml#c1", "text.xhtml#c2", "text.xhtml#c3"]);
    expect(resumeTarget({ cfi: null, bookmark: 2 }, false, book, "anchor-driven", [-1, 0], ["cover.xhtml", "text.xhtml"]))
      .toEqual({ goTo: "text.xhtml#c3" });
  });
});
