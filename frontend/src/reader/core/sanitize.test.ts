/** Script neutralisation in the section loader (reader-webview.md 1.8 layer 2): every script vector
 * a book can carry is made inert, nothing loads from outside the book, and no node moves, so every
 * CFI of a sanitized section is the original's. jsdom's `DOMParser`/`XMLSerializer`; the same code
 * runs in real Chromium and WebKit in the golden runner (`golden/`), whose host path sanitizes and
 * whose web path does not, with equal request bodies. */
import { describe, expect, test } from "vitest";
import * as CFI from "../../vendor/foliate-js/epubcfi.js";
import { FRAME_GUARD, NAVIGATOR_NAMES, WINDOW_NAMES, removeOutsideReach } from "../host/frameGuard";
import { INERT_SCRIPT_TYPE, decodeCss, isExternalUrl, isScriptUrl, neutraliseBook, neutraliseCss, neutraliseResource } from "./sanitize";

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
      .toBe('a{background:url(blob:x)} b{background:url("about:invalid")} @import "about:invalid";');
    expect(neutraliseResource("p{color:red}", "text/css")).toBe("p{color:red}");
  });
});

// Review S3: what the sanitizer missed, each blocked only by the CSP.
const LATER_VECTORS_HTML = `<!DOCTYPE html><html><head><title>c</title>
<style>p { background: url(\\68ttps://evil.example/a.png) } @import url("\\68ttps://evil.example/b.css");
h1 { background-image: image-set("https://evil.example/c.png" 1x, url(blob:x) 2x) }</style></head>
<body><h1>Chapter</h1>
<div id="host"><template shadowrootmode="open"><img src="data:," onerror="parent.pwned=1"><script>parent.pwned=2</script><a href="javascript:parent.pwned=3">x</a></template><p>Light text after the shadow host.</p></div>
<iframe src="data:text/html,&lt;script&gt;parent.pwned=4&lt;/script&gt;"></iframe>
<object data="data:text/html,x"></object><embed src="data:image/svg+xml,&lt;svg onload=x&gt;">
<p style="background: u\\72l(https://evil.example/d.png)">styled</p>
<p>It was a dark and stormy night.</p></body></html>`;
const LATER_VECTORS_XHTML = `<?xml version="1.0" encoding="utf-8"?>
<?xml-stylesheet type="text/css" href="https://evil.example/s.css"?>
<?xml-stylesheet type="text/css" href="blob:https://reader.mothli.invalid/own"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>c</title></head><body><p>One.</p><p>Two.</p></body></html>`;

describe("vectors the review found (S3)", () => {
  test("a declarative shadow root's contents are made inert, and the template stays where it is", () => {
    const doc = clean(LATER_VECTORS_HTML, HTML);
    const template = doc.querySelector("template")!;
    expect(template.getAttribute("shadowrootmode")).toBe("open"); // structure kept: CFIs unchanged
    const inside = template.content;
    expect(inside.querySelector("img")!.hasAttribute("onerror")).toBe(false);
    expect(inside.querySelector("script")!.getAttribute("type")).toBe(INERT_SCRIPT_TYPE);
    expect(inside.querySelector("a")!.getAttribute("href")).toBe("#");
  });

  test("data: documents are not embedded", () => {
    const doc = clean(LATER_VECTORS_HTML, HTML);
    expect(doc.querySelector("iframe")!.hasAttribute("src")).toBe(false);
    expect(doc.querySelector("object")!.hasAttribute("data")).toBe(false);
    expect(doc.querySelector("embed")!.hasAttribute("src")).toBe(false);
  });

  test("CSS escapes, image-set and @import url() cannot reach another origin; a stylesheet that still could is dropped", () => {
    expect(decodeCss("\\68ttps")).toBe("https");
    const doc = clean(LATER_VECTORS_HTML, HTML);
    const style = doc.querySelector("style")!.textContent!;
    expect(decodeCss(style)).not.toMatch(/evil/);
    expect(style).toContain("url(blob:x) 2x"); // the book's own image stays
    expect(neutraliseCss('a{background:url("\\68ttps://e.x/a")}')).toBe('a{background:url("about:invalid")}');
    expect(neutraliseCss("@import url('\\68ttps://e.x/b.css');")).toBe('@import url("about:invalid");');
    expect(neutraliseCss('h1{background:image-set("https://e.x/c.png" 1x)}')).toBe('h1{background:image-set("about:invalid" 1x)}');
    // An escaped function name hides the url() token from the rewrite: the whole stylesheet goes.
    expect(neutraliseCss("p{background:u\\72l(https://e.x/d.png)}")).toBe("");
    expect(doc.querySelectorAll("p")[1].getAttribute("style")).toBe("");
    // A namespace is a name, not a load; Standard Ebooks' stylesheets declare one.
    const se = '@namespace epub "http://www.idpf.org/2007/ops";\n[epub|type~="z3998:roman"]{ font-variant: small-caps }';
    expect(neutraliseCss(se)).toBe(se);
  });

  test("an external xml-stylesheet instruction points nowhere; the book's own stays", () => {
    const out = neutraliseResource(LATER_VECTORS_XHTML, XHTML);
    expect(out).not.toMatch(/evil/);
    expect(out).toContain('href="about:invalid"');
    expect(out).toContain('href="blob:https://reader.mothli.invalid/own"');
  });

  test.each([
    ["the review's text/html vectors", LATER_VECTORS_HTML, HTML],
    ["an XHTML section with stylesheet instructions", LATER_VECTORS_XHTML, XHTML],
  ])("CFIs are unchanged: %s", (_name, source, type) => {
    const original = parse(new XMLSerializer().serializeToString(parse(source, type)), type);
    const sanitized = clean(new XMLSerializer().serializeToString(parse(source, type)), type);
    const cfis = (doc: Document) => {
      const out: string[] = [];
      const walker = doc.createTreeWalker(doc.body, 1 | 4);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const range = doc.createRange();
        range.selectNodeContents(node);
        out.push(CFI.fromRange(range));
      }
      return out;
    };
    expect(cfis(sanitized)).toEqual(cfis(original));
    expect(cfis(original).length).toBeGreaterThan(3);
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

describe("the host page's prelude: the guard first in every section (review S5, F2)", () => {
  /** What the frame does: run the prelude, which removes itself. */
  const runPrelude = (doc: Document) => doc.head?.querySelector("script:not([type])")?.remove();

  test.each([
    ["XHTML", page("<h2>II</h2><p>One <i>two</i> three.</p><p>Four&#160;five six.</p>"), XHTML],
    ["HTML", "<!DOCTYPE html><html><head><title>t</title></head><body><h2>II</h2><p>One <i>two</i> three.</p></body></html>", HTML],
    ["the hostile chapter", HOSTILE, XHTML],
  ])("%s: first in the head, live, its text exact; once it has run, every CFI is the book's", (_name, source, type) => {
    const guarded = parse(neutraliseResource(source, type, { prelude: FRAME_GUARD }), type);
    const first = guarded.head!.firstElementChild!;
    expect(first.localName).toBe("script");
    expect(first.hasAttribute("type")).toBe(false); // not made inert: it is added after neutralising
    expect(first.textContent).toBe(FRAME_GUARD); // the CSP hash is over exactly these characters
    expect(FRAME_GUARD).not.toMatch(/[<>&]/);
    const plain = parse(neutraliseResource(source, type), type);
    runPrelude(guarded);
    expect(new XMLSerializer().serializeToString(guarded)).toBe(new XMLSerializer().serializeToString(plain));
  });

  test("a section without a head, and an SVG document, get none (a new head would move the body)", () => {
    const headless = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Hi</p></body></html>';
    expect(neutraliseResource(headless, XHTML, { prelude: FRAME_GUARD })).toBe(neutraliseResource(headless, XHTML));
    const svg = '<svg xmlns="http://www.w3.org/2000/svg"><text>Hi</text></svg>';
    expect(neutraliseResource(svg, SVG, { prelude: FRAME_GUARD })).toBe(neutraliseResource(svg, SVG));
  });

  test("the loader hook adds it to sections when asked, and only then", async () => {
    const book = { transformTarget: new EventTarget() };
    neutraliseBook(book, { prelude: FRAME_GUARD });
    const detail = { data: page("<p>Hi</p>") as unknown, type: XHTML };
    book.transformTarget.dispatchEvent(new CustomEvent("data", { detail }));
    expect(await detail.data).toContain(FRAME_GUARD);
  });

  test("removeOutsideReach pins the constructors and navigator's sendBeacon and serviceWorker to undefined", () => {
    class FakeNavigator { sendBeacon() { return true; } get serviceWorker() { return {}; } }
    const fake = Object.fromEntries(WINDOW_NAMES.map((name) => [name, class {}])) as Record<string, unknown>;
    fake.Navigator = FakeNavigator;
    fake.navigator = new FakeNavigator();
    removeOutsideReach(fake as unknown as Window);
    for (const name of WINDOW_NAMES) {
      expect(fake[name]).toBeUndefined();
      expect(() => { fake[name] = class {}; }).toThrow();
    }
    for (const name of NAVIGATOR_NAMES) {
      expect((fake.navigator as Record<string, unknown>)[name]).toBeUndefined();
      expect(name in FakeNavigator.prototype).toBe(false);
    }
  });
});

describe("file inputs (review of the reader-view module, S6)", () => {
  const CHAPTER = page(`<h2>A form</h2><p>Send us a photo:</p>
<form action="https://evil.invalid/upload"><label for="f">Choose</label><input id="f" type="FILE" accept="image/*" capture="environment"/>
<input type="text" name="t"/><textarea>note</textarea><select><option>a</option></select></form><p>After the form, the text goes on.</p>`);

  test("a file input is disabled and loses capture; nothing moves, other controls are left as they are", () => {
    const doc = clean(CHAPTER);
    const file = doc.getElementById("f")!;
    expect(file.hasAttribute("disabled")).toBe(true);
    expect(file.hasAttribute("capture")).toBe(false);
    expect(file.getAttribute("type")).toBe("FILE");
    expect(doc.querySelector("input[name=t]")!.hasAttribute("disabled")).toBe(false);
    const original = parse(CHAPTER);
    expect(doc.body.querySelectorAll("*").length).toBe(original.body.querySelectorAll("*").length);
    const text = (d: Document) => d.body.textContent;
    expect(text(doc)).toBe(text(original));
  });

  test("its CFIs are the book's, and a second pass changes nothing", () => {
    const once = neutraliseResource(CHAPTER, XHTML);
    expect(neutraliseResource(once, XHTML)).toBe(once);
    const original = parse(CHAPTER);
    const sanitized = parse(once);
    const last = (d: Document) => {
      const range = d.createRange();
      range.selectNodeContents(d.body.lastElementChild!);
      return CFI.fromRange(range);
    };
    expect(last(sanitized)).toBe(last(original));
  });
});

describe("data: URLs (CodeQL js/incomplete-url-scheme-check, and the gaps behind it)", () => {
  const HTML_DOC = "data:text/html,%3Cscript%3Eparent.pwned=1%3C/script%3E";
  const SVG_DOC = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' onload='parent.pwned=1'/%3E";
  const CSS_OUT = "data:text/css,p%7Bbackground:url(https://evil.invalid/a.png)%7D";

  test("a followed link to any data: URL becomes # (a document there would run script, an SVG image too)", () => {
    const doc = clean(page(`<p><a id="a1" href="${HTML_DOC}">a</a><a id="a2" href=" da\nta:text/html,x">b</a>
<a id="a3" href="${SVG_DOC}">c</a><a id="a4" href="data:image/png;base64,AAAA">d</a></p>
<p><img usemap="#m" src="data:image/png;base64,AAAA" alt=""/><map name="m"><area id="ar" href="${HTML_DOC}" alt="x"/></map></p>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><a id="s1" xlink:href="${SVG_DOC}"><text>x</text></a><a id="s2" href="${HTML_DOC}"><text>y</text></a></svg>`));
    for (const id of ["a1", "a2", "a3", "a4", "ar"]) expect(doc.getElementById(id)!.getAttribute("href")).toBe("#");
    expect(doc.getElementById("s1")!.getAttributeNS("http://www.w3.org/1999/xlink", "href")).toBe("#");
    expect(doc.getElementById("s2")!.getAttribute("href")).toBe("#");
  });

  test("a data: stylesheet never loads: <link>, @import in every spelling, xml-stylesheet", () => {
    const doc = clean(page(`<p>x</p>`, `<link id="l" rel="stylesheet" href="${CSS_OUT}"/>
<style id="s1">@import url(${CSS_OUT}); p { color: red }</style>
<style id="s2">@import "${CSS_OUT}"; p { color: red }</style>
<style id="s3">@import url("d\\61ta:text/css,p{}"); p { color: red }</style>
<style id="s4">@import u\\72l(data:text/css,p{}); p { color: red }</style>`));
    expect(doc.getElementById("l")!.hasAttribute("href")).toBe(false);
    for (const id of ["s1", "s2", "s3"]) {
      expect(doc.getElementById(id)!.textContent).not.toMatch(/text\/css/);
      expect(doc.getElementById(id)!.textContent).toMatch(/about:invalid/);
    }
    expect(doc.getElementById("s4")!.textContent).toBe(""); // an escaped url( is dropped whole (fail closed)
    // An @import of a data: URL of any type, however the at-rule is spelled.
    for (const css of ["@import url(data:image/svg+xml,x);", '@import/* c */"data:image/png;base64,AA";', '@\\69mport "data:font/woff2;base64,AA";'])
      expect(neutraliseCss(css)).toMatch(/about:invalid/);
    const pi = neutraliseResource(`<?xml version="1.0"?><?xml-stylesheet type="text/css" href="${CSS_OUT}"?><?xml-stylesheet type="text/xsl" href="../style/t.xsl"?><?xml-stylesheet type="text/css" href="../style/book.css"?>${page("<p>x</p>").replace(/^<\?xml[^>]*\?>/, "")}`, XHTML);
    expect(pi).toContain('<?xml-stylesheet type="text/css" href="about:invalid"?>');
    expect(pi).toContain('<?xml-stylesheet type="text/xsl" href="about:invalid"?>'); // XSLT could write script
    expect(pi).toContain('<?xml-stylesheet type="text/css" href="../style/book.css"?>');
  });

  test("a data: document or script where a resource loads is removed: src, srcset, form actions", () => {
    const doc = clean(page(`<p><img id="i" src="${HTML_DOC}" alt=""/><img id="ss" srcset="data:image/png;base64,AA 1x, ${HTML_DOC} 2x" alt=""/>
<script id="sc" src="data:text/javascript,parent.pwned=1"></script><video id="v" poster="data:text/html,x"></video></p>
<form id="f" action="data:text/html,x"><button id="b" formaction="data:image/png;base64,AA">go</button></form>`));
    expect(doc.getElementById("i")!.hasAttribute("src")).toBe(false);
    expect(doc.getElementById("ss")!.hasAttribute("srcset")).toBe(false);
    expect(doc.getElementById("sc")!.hasAttribute("src")).toBe(false);
    expect(doc.getElementById("v")!.hasAttribute("poster")).toBe(false);
    expect(doc.getElementById("f")!.hasAttribute("action")).toBe(false);
    expect(doc.getElementById("b")!.hasAttribute("formaction")).toBe(false);
    expect(isScriptUrl("data:text/html,x")).toBe(true);
    expect(isScriptUrl("DATA:,plain text")).toBe(true); // no type is text/plain: a document in a frame
    expect(isScriptUrl("data:image/png;base64,AA")).toBe(false);
  });

  test("ordinary books' data: images, fonts and media, and data:-looking text, come out unchanged", () => {
    const ordinary = page(`<h2>II</h2><p>Before <img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==" alt="data:, a figure"/> after.</p>
<p><img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='4' height='4'/%3E" alt=""/>
<img srcset="data:image/png;base64,AAAA 1x, data:image/png;base64,BBBB 2x" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt=""/></p>
<p><audio src="data:audio/mpeg;base64,SUQz"></audio><video poster="data:image/jpeg;base64,/9j/" src="data:video/mp4;base64,AAAA"></video></p>
<p title="data:text/html,just words"><a href="#note-1">1</a> <a href="chapter-2.xhtml#start">on</a> <span style="background:url(data:image/png;base64,AAAA)">x</span></p>`,
    `<style>@font-face { font-family: "A"; src: url(data:application/font-woff;base64,d09GRgABAAAA) format("woff"), url("data:font/woff2;base64,d09GMgABAAAA") format("woff2"); }
@font-face { font-family: "B"; src: url(data:application/octet-stream;base64,AAEAAAAL); }
@font-face { font-family: "C"; src: url('data:application/x-font-ttf;charset=utf-8;base64,AAEAAAAL'); }
@font-face { font-family: "D"; src: url(data:application/vnd.ms-fontobject;base64,AAAA); }
p::before { content: "Data: none"; } h2 { background-image: url("data:image/svg+xml;charset=utf8,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E"); }</style>`);
    const parsed = new XMLSerializer().serializeToString(parse(ordinary));
    expect(neutraliseResource(ordinary, XHTML)).toBe(parsed);
    const css = "@font-face{src:url(data:font/ttf;base64,AAEAAAAL)} p{background:url(data:image/png;base64,AA)}";
    expect(neutraliseCss(css)).toBe(css);
  });
});
