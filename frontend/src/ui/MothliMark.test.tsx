import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { MothliIcon } from "./MothliMark";

const parse = (source: string) => new DOMParser().parseFromString(source, "text/html");

test("the header and the install icon use the same moth drawing", () => {
  const header = parse(renderToStaticMarkup(<MothliIcon />));
  const icon = parse(readFileSync("public/mothli-icon.svg", "utf8"));
  const strokes = (doc: Document) => Array.from(doc.querySelectorAll("path,circle"), node => node.outerHTML);
  // The wings fold at x=38. A padded app tile shifts the pivot off the body.
  expect(header.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 76 60");
  expect(header.querySelector("svg")?.classList.contains("moth--alive")).toBe(true);
  expect(strokes(icon)).toHaveLength(8);
  expect(strokes(header)).toEqual(strokes(icon));
  expect(header.querySelector("svg")?.getAttribute("stroke-width")).toBe(icon.querySelector("g")?.getAttribute("stroke-width"));
});

test("tab and home screen icons are shipped and available offline at their declared sizes", () => {
  const shell = parse(readFileSync("index.html", "utf8"));
  const worker = readFileSync("public/sw.js", "utf8");
  const manifest = JSON.parse(readFileSync("public/manifest.webmanifest", "utf8"));
  const icons = Array.from(shell.querySelectorAll<HTMLLinkElement>('link[rel~="icon"],link[rel="apple-touch-icon"]'),
    link => ({ src: link.getAttribute("href")!, sizes: link.getAttribute("sizes")! }));
  expect(icons.map(icon => icon.sizes)).toContain("180x180");
  for (const { src, sizes } of [...icons, ...manifest.icons]) {
    expect(worker).toContain(`"${src}"`);
    const file = readFileSync("public" + src.split("?")[0]);
    expect(file.length).toBeGreaterThan(0);
    if (src.includes(".png")) expect(`${file.readUInt32BE(16)}x${file.readUInt32BE(20)}`).toBe(sizes);
  }
});
