/** Script neutralisation in the section loader (reader-webview.md 1.8 layer 2): every script vector
 * a book can carry is made inert, nothing loads from outside the book, and no node moves, so every
 * CFI of a sanitized section is the original's. jsdom's `DOMParser`/`XMLSerializer`; the same code
 * runs in real Chromium and WebKit in the golden runner (`golden/`), whose host path sanitizes and
 * whose web path does not, with equal request bodies. */
import { describe, expect, test } from "vitest";
import * as CFI from "../../vendor/foliate-js/epubcfi.js";
import { INERT_SCRIPT_TYPE, isExternalUrl, isScriptUrl, neutraliseBook, neutraliseCss, neutraliseResource } from "./sanitize";

const XHTML = "application/xhtml+xml";
const HTML = "text/html";
const SVG = "image/svg+xml";

const page = (body: string, head = "") => `<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xmlns:xlink="http://www.w3.org/1999/xlink">
<head><title>Chapter</title>${head}</head>
<body>${body}</body></html>`;

const parse = (text: string, type = XHTML) => new DOMParser().parseFromString(text, type as DOMParserSupportedType);
const clean = (text: string, type = XHTML) => parse(neutraliseResource(text, type), type);
const attrs = (doc: Document, selector: string) =>
  Array.from(doc.querySelectorAll(selector)).filter((el) => el.namespaceURI === "http://www.w3.org/1999/xhtml").map((el) => Object.fromEntries(Array.from(el.attributes).map((a) => [a.name, a.value])));

// A chapter with every vector this file knows of, between ordinary paragraphs.
const HOSTILE = page(`
  <h1 id="c1" onclick="steal()">Chapter <em>One</em></h1>
  <p>It was on a dreary night of November that I beheld the accomplishment of my toils.</p>
  <script>parent.postMessage("x", "*")</script>
  <script type="text/javascript" src="http://evil.example/x.js"></script>
  <p onmouseover="alert(1)" ONCLICK="alert(2)">With an anxiety that almost amounted to agony, I collected the instruments.</p>
  <img src="http://evil.example/beacon.png" onerror="alert(3)" alt="a"/>
  <img src="blob:https://reader.mothli.invalid/1234" srcset="//cdn.example/a.png 2x" alt="b"/>
  <a href="javascript:alert(4)">a link</a> <a href="  java&#x09;script:alert(5)">tabbed</a>
  <a href="https://www.gutenberg.org/">an outside link stays a link</a>
  <a href="chapter-2.xhtml#start">an inside link</a>
  <form action="https://evil.example/post"><button formaction="javascript:alert(6)">go</button></form>
  <iframe src="javascript:alert(7)" srcdoc="&lt;script&gt;alert(8)&lt;/script&gt;"></iframe>
  <object data="http://evil.example/x.swf"></object>
  <video poster="http://evil.example/p.png" src="blob:https://reader.mothli.invalid/v"></video>
  <div style="background: url('http://evil.example/bg.png')">styled</div>
  <svg xmlns="http://www.w3.org/2000/svg" onload="alert(9)">
    <script>alert(10)</script>
    <a xlink:href="javascript:alert(11)"><text>svg link</text></a>
    <set attributeName="href" to="javascript:alert(12)"/>
    <animate attributeName="onclick" values="alert(13)"/>
    <image xlink:href="http://evil.example/i.png" href="https://evil.example/i2.png"/>
    <use href="//evil.example/sprite.svg#a"/>
  </svg>
  <math xmlns="http://www.w3.org/1998/Math/MathML" href="javascript:alert(14)">
    <maction actiontype="statusline" xlink:href="javascript:alert(15)"><mi>x</mi></maction>
  </math>
  <p>I saw the dull yellow eye of the creature open; it breathed hard.</p>`,
`<meta http-equiv="refresh" content="0;url=https://evil.example/"/>
 <base href="https://evil.example/"/>
 <link rel="stylesheet" href="https://evil.example/s.css"/>
 <link rel="stylesheet" href="blob:https://reader.mothli.invalid/css"/>
 <style>@import url("https://evil.example/i.css"); p { background: url(//evil.example/b.png) } h1 { color: red }</style>`);

describe("script vectors", () => {
  const doc = clean(HOSTILE);
  test("scripts keep their place and text but cannot run", () => {
    const scripts = Array.from(doc.getElementsByTagName("script"));
    expect(scripts).toHaveLength(3); // two HTML, one SVG
    for (const script of scripts) expect(script.getAttribute("type")).toBe(INERT_SCRIPT_TYPE);
    expect(scripts[0].textContent).toBe('parent.postMessage("x", "*")');
    expect(scripts[1].hasAttribute("src")).toBe(false); // and never loads
  });
  test("event-handler attributes are gone, whatever their case or namespace", () => {
    const all = Array.from(doc.getElementsByTagName("*"));
    const handlers = all.flatMap((el) => Array.from(el.attributes).filter((a) => /^on/i.test(a.localName)).map((a) => `${el.localName}@${a.name}`));
    expect(handlers).toEqual([]);
  });
  test("javascript: URLs become #, including obfuscated ones, in HTML, SVG and MathML", () => {
    const values = Array.from(doc.getElementsByTagName("*")).flatMap((el) => Array.from(el.attributes).map((a) => a.value));
    expect(values.filter((value) => isScriptUrl(value))).toEqual([]);
    expect(attrs(doc, "a").slice(0, 2).map((a) => a.href)).toEqual(["#", "#"]);
    const svgLink = doc.getElementsByTagNameNS("http://www.w3.org/2000/svg", "a")[0];
    expect(svgLink.getAttributeNS("http://www.w3.org/1999/xlink", "href")).toBe("#");
    const math = doc.getElementsByTagNameNS("http://www.w3.org/1998/Math/MathML", "math")[0];
    expect(math.getAttribute("href")).toBe("#");
    const maction = doc.getElementsByTagNameNS("http://www.w3.org/1998/Math/MathML", "maction")[0];
    expect(maction.getAttributeNS("http://www.w3.org/1999/xlink", "href")).toBe("#");
    expect(doc.querySelector("button")!.getAttribute("formaction")).toBe("#"); // and CSP form-action is none
  });
  test("SVG animations cannot set a link or a handler", () => {
    const svg = "http://www.w3.org/2000/svg";
    expect(doc.getElementsByTagNameNS(svg, "set")[0].hasAttribute("attributeName")).toBe(false);
    expect(doc.getElementsByTagNameNS(svg, "animate")[0].hasAttribute("attributeName")).toBe(false);
  });
  test("iframes lose srcdoc", () => {
    expect(doc.querySelector("iframe")!.hasAttribute("srcdoc")).toBe(false);
    expect(doc.querySelector("iframe")!.getAttribute("src")).toBe("#");
  });
});

describe("external resource loads", () => {
  const doc = clean(HOSTILE);
  test("nothing loads from outside the book; the book's own blob: resources and links stay", () => {
    const loading = Array.from(doc.getElementsByTagName("*")).flatMap((el) => Array.from(el.attributes)
      .filter((a) => ["src", "srcset", "poster", "data", "action", "formaction", "background"].includes(a.localName)
        || (a.localName === "href" && !["a"].includes(el.localName)))
      .filter((a) => isExternalUrl(a.value))
      .map((a) => `${el.localName}@${a.name}=${a.value}`));
    expect(loading).toEqual([]);
    expect(attrs(doc, "img")).toEqual([{ alt: "a" }, { src: "blob:https://reader.mothli.invalid/1234", alt: "b" }]);
    expect(doc.querySelector("video")!.getAttribute("src")).toBe("blob:https://reader.mothli.invalid/v");
    expect(attrs(doc, "link")).toEqual([{ rel: "stylesheet" }, { rel: "stylesheet", href: "blob:https://reader.mothli.invalid/css" }]);
    expect(attrs(doc, "a").map((a) => a.href)).toEqual(["#", "#", "https://www.gutenberg.org/", "chapter-2.xhtml#start"]);
    expect(doc.querySelector("meta")!.hasAttribute("http-equiv")).toBe(false);
    expect(doc.querySelector("base")!.hasAttribute("href")).toBe(false);
    expect(doc.querySelector("form")!.hasAttribute("action")).toBe(false);
  });
  test("CSS in style attributes, <style> and CSS files cannot fetch", () => {
    expect(doc.querySelector("div")!.getAttribute("style")).toBe('background: url("about:invalid")');
    const style = doc.querySelector("style")!.textContent!;
    expect(style).not.toMatch(/evil/);
    expect(style).toContain("h1 { color: red }");
    expect(neutraliseCss("a{background:url(blob:x)} b{background:url('https://e.x/y')} @import 'http://e.x/z.css';"))
      .toBe('a{background:url(blob:x)} b{background:url("about:invalid")} ');
    expect(neutraliseResource("p{color:red}", "text/css")).toBe("p{color:red}");
  });
});

describe("CFIs are unchanged", () => {
  /** Every text node's CFI at its start, middle and end, and every element's, in document order. */
  function cfisOf(doc: Document): string[] {
    const out: string[] = [];
    const walker = doc.createTreeWalker(doc.body, 1 | 4);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const range = doc.createRange();
      if (node.nodeType === 3) {
        const length = node.textContent!.length;
        for (const offset of [0, Math.floor(length / 2), length]) {
          range.setStart(node, offset);
          range.setEnd(node, length);
          out.push(CFI.fromRange(range));
        }
      } else {
        range.selectNode(node);
        out.push(CFI.fromRange(range));
      }
    }
    return out;
  }

  test.each([
    ["the hostile chapter, XHTML", HOSTILE, XHTML],
    ["the hostile chapter, as HTML (an invalid XHTML file the loader re-typed)", HOSTILE.replace(/^<\?xml[^>]*>/, ""), HTML],
    ["a plain chapter", page("<h2>II</h2><p>One <i>two</i> three.</p><p>Four&#160;five &#x1F319; six.</p>"), XHTML],
  ])("%s", (_name, source, type) => {
    // The loader has already parsed and serialized the section once (epub.js loadReplaced); the
    // page then parses what this returns. Compare the documents the browser would build.
    const original = parse(new XMLSerializer().serializeToString(parse(source, type)), type);
    const sanitized = clean(new XMLSerializer().serializeToString(parse(source, type)), type);
    const before = cfisOf(original);
    const after = cfisOf(sanitized);
    expect(before.length).toBeGreaterThan(15);
    expect(after).toEqual(before);
    // And each CFI resolves to the same text in the sanitized document.
    for (const cfi of before.filter((_, index) => index % 3 === 1)) {
      const a = CFI.toRange(original, CFI.parse(cfi));
      const b = CFI.toRange(sanitized, CFI.parse(cfi));
      expect(b.toString()).toBe(a.toString());
    }
  });

  test("sanitizing twice changes nothing more (the page never sees a moving target)", () => {
    const once = neutraliseResource(HOSTILE, XHTML);
    expect(neutraliseResource(once, XHTML)).toBe(once);
  });

  test("an SVG document keeps its structure", () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" onload="x()"><script>y()</script><text>Hi</text></svg>';
    const doc = parse(neutraliseResource(svg, SVG), SVG);
    expect(doc.documentElement.hasAttribute("onload")).toBe(false);
    expect(doc.documentElement.childNodes).toHaveLength(2);
    expect(doc.querySelector("script")!.getAttribute("type")).toBe(INERT_SCRIPT_TYPE);
  });

  test("a document that does not parse is not shown (fail closed)", () => {
    const out = neutraliseResource("<html xmlns='http://www.w3.org/1999/xhtml'><body><p>unclosed</body></html>", XHTML);
    expect(out).not.toMatch(/unclosed/);
  });
});

describe("the loader hook", () => {
  /** foliate's `Loader.createURL` (epub.js:719-727): dispatch, then await what is left. */
  async function load(target: EventTarget, data: unknown, type: string) {
    const detail = { data, type };
    target.dispatchEvent(new CustomEvent("data", { detail }));
    return [await detail.data, await detail.type] as const;
  }

  test("rewrites sections, styles and passes images through", async () => {
    const book = { transformTarget: new EventTarget() };
    expect(neutraliseBook(book)).toBe(true);
    const [section] = await load(book.transformTarget, page('<p onclick="x()">Hi</p><script>y()</script>'), XHTML);
    expect(section).not.toMatch(/onclick/);
    expect(section).toContain(`type="${INERT_SCRIPT_TYPE}"`);
    const [css] = await load(book.transformTarget, "p{background:url(https://e.x/a.png)}", "text/css");
    expect(css).toBe('p{background:url("about:invalid")}');
    const image = new Blob(["png"]);
    expect((await load(book.transformTarget, image, "image/png"))[0]).toBe(image);
    // The loader passes a rejected promise for a missing file; it stays rejected.
    const missing = load(book.transformTarget, Promise.reject(new Error("gone")), XHTML);
    await expect(missing).rejects.toThrow("gone");
  });

  test("a book without the loader hook is reported, so the page refuses it", () => {
    expect(neutraliseBook({})).toBe(false);
    expect(neutraliseBook(null)).toBe(false);
  });
});
