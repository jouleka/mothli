// @vitest-environment node
/** The history's words are shared with the mobile apps (ADR 0059 part 10, R4 §5), which load
 * `words.ts` as it is: it must import nothing (no React, no DOM, no CSS) and type-check with plain
 * ES2022 and no browser or Node types. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { describe, expect, test } from "vitest";
import {
  DATABASE_LINE, ENTRY_LABEL, foundLine, HOSTED_PRIVACY_LINE, importLabel, outcomeSentence, sourceName, sourcesFor, tooLargeLine,
} from "./words";

const FILE = join(__dirname, "words.ts");
/** The code without its comments, so prose does not count. */
const code = readFileSync(FILE, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

describe("words.ts is framework-free", () => {
  // Catches: a React, DOM or stylesheet import creeping into the module the apps load.
  test("imports nothing at all", () => {
    const found = ts.preProcessFile(readFileSync(FILE, "utf8"), true, true);
    expect([...found.importedFiles, ...found.referencedFiles, ...found.typeReferenceDirectives].map((file) => file.fileName)).toEqual([]);
  });

  test("touches no browser global", () => {
    expect(code.match(/\b(window|document|localStorage|sessionStorage|navigator|FileReader|FormData)\b|\bfetch\s*\(/g) ?? []).toEqual([]);
  });

  test("type-checks with plain ES2022 and no browser or Node types", () => {
    const program = ts.createProgram([FILE], {
      target: ts.ScriptTarget.ES2022,
      lib: ["lib.es2022.d.ts"],
      types: [],
      module: ts.ModuleKind.ESNext,
      moduleResolution: ts.ModuleResolutionKind.Bundler,
      noEmit: true,
      strict: true,
      noUnusedLocals: true,
      noUnusedParameters: true,
    });
    const problems = ts.getPreEmitDiagnostics(program).map((diagnostic) => ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n"));
    expect(problems).toEqual([]);
  }, 60_000);
});

describe("the words", () => {
  test("hosted has no Kobo or Apple Books card, and Readwise comes as its CSV", () => {
    expect(sourcesFor(false).map((source) => source.id)).toEqual(["goodreads", "kindle", "kobo", "apple", "storygraph", "readwise", "libby", "other"]);
    const hosted = sourcesFor(true);
    expect(hosted.map((source) => source.id)).toEqual(["goodreads", "kindle", "storygraph", "readwise", "libby", "other"]);
    const readwise = hosted.find((source) => source.id === "readwise")!;
    expect(readwise.ways.flatMap((way) => way.steps).join(" ")).toMatch(/readwise\.io\/export.*CSV.*Bring that file/);
    expect(JSON.stringify(readwise)).not.toMatch(/token/i);
    expect(readwise.note).toBeUndefined();
    expect(JSON.stringify(hosted)).not.toMatch(/sqlite/i);
  });

  test("Libby's steps name the spreadsheet it exports now, in both modes", () => {
    for (const hosted of [false, true]) {
      const libby = sourcesFor(hosted).find((source) => source.id === "libby")!;
      expect(libby.ways[0].steps.join(" ")).toContain("“Spreadsheet”");
    }
  });

  test("the entry's label, as the web's shelf writes it", () => {
    expect(ENTRY_LABEL).toBe("Reading history");
  });

  // Catches: the client's copies of the server's lines drifting from history_files.MESSAGES.
  test("the too-large and database lines are the server's", () => {
    const python = readFileSync(join(__dirname, "..", "..", "..", "backend", "app", "history_files.py"), "utf8");
    const message = (code: string) => {
      const entry = new RegExp(`^    "${code}": ([\\s\\S]*?),\\n    "`, "m").exec(python)?.[1] ?? "";
      return [...entry.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((part) => part[1]).join("");
    };
    expect(message("database")).toBe(DATABASE_LINE);
    expect(message("file_too_large").replace("{megabytes}", "8")).toBe(tooLargeLine(8 * 1024 * 1024));
    expect(message("file_too_large").replace("{megabytes}", "64")).toBe(tooLargeLine(64 * 1024 * 1024));
  });

  test("lines the import shows", () => {
    expect(foundLine("goodreads", { books: 2, highlights: 1 })).toBe("Goodreads: 2 books and 1 highlight");
    expect(foundLine("kindle", { books: 0, highlights: 1200 })).toBe("Kindle: 1,200 highlights");
    expect(foundLine("other", { books: 1, highlights: 0 })).toBe("Spreadsheet: 1 book");
    // an id the list does not know is shown as it came, never an inherited property
    expect(sourceName("constructor")).toBe("constructor");
    expect(tooLargeLine(8 * 1024 * 1024)).toBe("This file is larger than Mothli can read at once (8 MB), so nothing was brought in.");
    expect(DATABASE_LINE).toContain("Kobo and Apple Books databases can’t be brought in here.");
    expect(HOSTED_PRIVACY_LINE).toContain("doesn’t keep the file");
    // the privacy page's wording for what the home chat sees, status included
    expect(HOSTED_PRIVACY_LINE).toContain(
      "When you talk with Mothli on your home page, it sees each book’s title and author, whether and when you finished it, and your rating; never your reviews, highlights or notes.",
    );
    expect(importLabel(2, 0, 1)).toBe("2 files and 1 book for your shelf");
    expect(importLabel(1, 1, 0)).toBe("1 file and 1 reader database");
  });

  test("the outcome sentence", () => {
    expect(outcomeSentence({ books: 2, updated: 0, highlights: 1, skipped: 0, free: 1 })).toBe(
      "Brought in 2 new books and 1 new highlight. 1 book on your list is free to read here.",
    );
    expect(outcomeSentence({ books: 0, updated: 0, highlights: 0, skipped: 0, shelved: 2, free: 0 })).toBe("Put 2 books on your shelf.");
    expect(outcomeSentence({ books: 0, updated: 1, highlights: 0, skipped: 3, free: 0 })).toBe(
      "Everything in those files was already here. Filled in details for 1 book you already had. 3 items could not be kept.",
    );
  });
});
