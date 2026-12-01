/** Script neutralisation in the section loader (reader-webview.md revision 3, 1.8 layer 2).
 *
 * foliate's loader dispatches a `data` event before it makes each resource's `blob:` URL and awaits
 * what the listener leaves in `detail.data` (`vendor/foliate-js/epub.js:719-727`, exposed as
 * `book.transformTarget`, `epub.js:978`). The page attaches `neutraliseBook` there, so foliate
 * itself is not modified: the hook is in the loader the core already controls (`makeBook`'s
 * result, before the view opens the book).
 *
 * What it does to (X)HTML and SVG, all without moving a node, so every CFI (child indices and
 * text offsets) is the original's and saved marks, positions and read anchors stay valid:
 * - every `<script>` (HTML or SVG) keeps its place and text but gets `type="application/x-mothli-inert"`;
 * - every `on*` attribute is removed;
 * - every `javascript:`/`vbscript:` URL becomes `#`;
 * - every resource that would load from outside the book (`http(s):`, `//host`, `file:`, `ftp:`) in
 *   `src`, `srcset`, `poster`, `data`, `href` of `<link>`/SVG `<image>`/`<use>`/`<feImage>`, `style`
 *   and `<style>` `url()`/`@import`, `background`, `<iframe srcdoc>`, `<meta http-equiv>`, `<base>`
 *   and form actions is removed;
 * - SVG animations that would set a link or a handler (`<set attributeName="href">`) lose their
 *   `attributeName`;
 * - the contents of every `<template>` are neutralised too (a `text/html` section's declarative
 *   shadow root becomes live when the frame parses it), `data:` documents in frames, objects and
 *   embeds are dropped, and external `xml-stylesheet` instructions point nowhere.
 * CSS (files, `<style>`, `style`) is read with its escapes decoded: external `url()`, `@import`,
 * `image-set()` and other strings point nowhere, and a stylesheet that still names another origin
 * is dropped. Everything else (images and fonts as `Blob`s) is
 * passed through.
 *
 * Page-side half: it parses documents (`DOMParser`, `XMLSerializer`). CSP stays the first barrier
 * (1.5); this is the second. */

export const INERT_SCRIPT_TYPE = "application/x-mothli-inert";

const MARKUP_TYPES = new Set(["application/xhtml+xml", "text/html", "image/svg+xml"]);
const CSS_TYPE = "text/css";

/** A URL that runs script when followed or loaded. Browsers ignore ASCII whitespace and control
 * characters inside the scheme, so they are dropped before the test. */
export function isScriptUrl(value: string): boolean {
  // eslint-disable-next-line no-control-regex
  const compact = value.replace(/[\u0000- \u007f-\u009f]+/g, "").toLowerCase();
  return compact.startsWith("javascript:") || compact.startsWith("vbscript:");
}

/** A URL that loads from outside the book: an absolute URL with a network or file scheme, or a
 * scheme-relative one. Book resources are `blob:` (rewritten by the loader) or `data:`. */
export function isExternalUrl(value: string): boolean {
  // eslint-disable-next-line no-control-regex
  const compact = value.replace(/[\u0000- \u007f-\u009f]+/g, "").toLowerCase();
  return /^(?:https?:|ftp:|file:|wss?:|\/\/|\\\\)/.test(compact);
}

/** CSS escapes decoded (`\68 ttps` is `https`), as the CSS tokenizer reads them. */
export function decodeCss(text: string): string {
  return text.replace(/\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|(\r\n|[\n\r\f])|([\s\S]))/g, (_, hex: string | undefined, newline: string | undefined, char: string | undefined) => {
    if (hex) {
      const code = parseInt(hex, 16);
      return code === 0 || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff) ? "�" : String.fromCodePoint(code);
    }
    return newline ? "" : char ?? "";
  });
}

const NAMESPACE_RULE = /@namespace\b[^;{}]*;/gi;
const URL_TOKEN = /url\(\s*(?:"((?:\\[\s\S]|[^"\\])*)"|'((?:\\[\s\S]|[^'\\])*)'|((?:\\[\s\S]|[^)\\\s"'])*))\s*\)/gi;
const STRING_TOKEN = /"((?:\\[\s\S]|[^"\\\n])*)"|'((?:\\[\s\S]|[^'\\\n])*)'/g;
/** After the tokens: anything still naming another origin, however spelled (a function name
 * written with escapes, say). */
const EXTERNAL_ANYWHERE = /(?:https?|ftp|file|wss?)\s*:|(?:^|[\s(,"':=])(?:\/\/|\\\\)[^\s/*]/i;
const loads = (value: string) => {
  const decoded = decodeCss(value).trim();
  return isExternalUrl(decoded) || isScriptUrl(decoded);
};

/** CSS without anything that would load from outside the book. Every `url()` and every string
 * (`@import "…"`, `image-set("…" 1x)`) is read with its escapes decoded; one naming another
 * origin becomes `about:invalid`. `@namespace` rules are names, not loads, and stay. If anything
 * still names another origin after that, the whole stylesheet is dropped (fail closed). */
export function neutraliseCss(css: string): string {
  const kept: string[] = [];
  const masked = css.replace(NAMESPACE_RULE, (rule) => { kept.push(rule); return `${kept.length - 1}`; });
  const out = masked
    .replace(URL_TOKEN, (match, a?: string, b?: string, c?: string) => (loads(a ?? b ?? c ?? "") ? 'url("about:invalid")' : match))
    .replace(STRING_TOKEN, (match, a?: string, b?: string) => (loads(a ?? b ?? "") ? '"about:invalid"' : match));
  if (EXTERNAL_ANYWHERE.test(decodeCss(out.replace(/\/\*[\s\S]*?\*\//g, "")))) return "";
  return out.replace(/(\d+)/g, (_, index: string) => kept[Number(index)]);
}

/** Attributes that load a resource when present (the element's own fetch). */
const RESOURCE_ATTRIBUTES = new Set(["src", "poster", "data", "background", "lowsrc", "dynsrc", "codebase", "longdesc", "manifest", "ping", "action", "formaction", "archive", "classid", "profile", "icon"]);
/** Elements whose `href` loads a resource (rather than being a link the reader follows). */
const LOADING_HREF = new Set(["link", "image", "use", "feimage", "script", "pattern", "filter", "lineargradient", "radialgradient", "textpath", "cursor", "tref", "font-face-uri", "color-profile"]);
const ANIMATIONS = new Set(["set", "animate", "animatemotion", "animatetransform", "animatecolor"]);

const EMBEDDING = new Set(["iframe", "frame", "object", "embed"]);

function neutraliseElement(el: Element): void {
  const name = el.localName.toLowerCase();
  if (name === "script") el.setAttribute("type", INERT_SCRIPT_TYPE);
  if (name === "iframe" || name === "frame") el.removeAttribute("srcdoc");
  // A book's own resources arrive as blob:; a data: document in a frame would run in its own origin.
  if (EMBEDDING.has(name))
    for (const attr of ["src", "data"]) if (/^\s*data:/i.test(el.getAttribute(attr) ?? "")) el.removeAttribute(attr);
  // A file input opens the system's photo, camera and file picker; on iOS nothing native can stop
  // it, and choosing the camera would end the app, which has no camera usage description (review
  // of the reader-view module, S6). Disabled, it is drawn as before (no layout, and no CFI, moves)
  // and neither it nor a label pointing at it opens anything.
  if (name === "input" && (el.getAttribute("type") ?? "").trim().toLowerCase() === "file") {
    el.setAttribute("disabled", "");
    el.removeAttribute("capture");
  }
  if (name === "meta") el.removeAttribute("http-equiv");
  if (name === "base") el.removeAttribute("href");
  if (ANIMATIONS.has(name)) {
    const target = (el.getAttribute("attributeName") ?? "").toLowerCase();
    if (target.endsWith("href") || target.startsWith("on") || target === "src" || target === "style") el.removeAttribute("attributeName");
  }
  for (const attr of Array.from(el.attributes)) {
    const local = attr.localName.toLowerCase();
    const value = attr.value;
    if (local.startsWith("on")) {
      el.removeAttributeNode(attr);
      continue;
    }
    if (isScriptUrl(value)) {
      attr.value = "#";
      continue;
    }
    if (local === "style") {
      const css = neutraliseCss(value);
      if (css !== value) attr.value = css;
      continue;
    }
    if (local === "srcset" || local === "imagesrcset") {
      if (value.split(",").some((candidate) => isExternalUrl(candidate.trim()))) el.removeAttributeNode(attr);
      continue;
    }
    if (local === "href" && (LOADING_HREF.has(name) || attr.namespaceURI === "http://www.w3.org/1999/xlink" && name !== "a")) {
      if (isExternalUrl(value)) el.removeAttributeNode(attr);
      continue;
    }
    if (RESOURCE_ATTRIBUTES.has(local) && isExternalUrl(value)) el.removeAttributeNode(attr);
  }
  if (name === "style" && el.textContent) {
    // Only the text node's data changes; the element keeps its one child.
    for (const child of Array.from(el.childNodes)) {
      if (child.nodeType === 3 || child.nodeType === 4) {
        const css = neutraliseCss(child.nodeValue ?? "");
        if (css !== child.nodeValue) child.nodeValue = css;
      }
    }
  }
}

/** Neutralise a document or a template's contents in place. Template contents are not children
 * of the template, so a walk of the document misses them; but a text/html section's
 * `<template shadowrootmode>` becomes a shadow root, live, when the frame parses it (review S3).
 * The attribute stays (removing it would put the template into the light DOM and move every CFI
 * after it); its contents are made inert like the rest. */
function neutraliseTree(root: Document | DocumentFragment): void {
  for (const el of Array.from(root.querySelectorAll("*"))) {
    neutraliseElement(el);
    const content = (el as HTMLTemplateElement).content;
    if (el.localName.toLowerCase() === "template" && content && content.nodeType === 11) neutraliseTree(content);
  }
}

/** `<?xml-stylesheet href="…"?>` naming another origin (review S3): its href becomes
 * about:invalid. The instruction itself stays, so no node moves. */
function neutraliseInstructions(doc: Document): void {
  const walker = doc.createTreeWalker(doc, 0x40 /* NodeFilter.SHOW_PROCESSING_INSTRUCTION */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const instruction = node as ProcessingInstruction;
    if (instruction.target.toLowerCase() !== "xml-stylesheet") continue;
    instruction.data = instruction.data.replace(/(\bhref\s*=\s*)(["'])([^"']*)\2/gi,
      (match, lead: string, quote: string, href: string) => (isExternalUrl(href) || isScriptUrl(href) ? `${lead}${quote}about:invalid${quote}` : match));
  }
}

/** Neutralise one document in place. */
export function neutraliseDocument(doc: Document): void {
  neutraliseTree(doc);
  neutraliseInstructions(doc);
}

/** One (X)HTML, SVG or CSS resource, as the loader serialized it, neutralised. Anything else is
 * returned unchanged. A document that does not parse is replaced by an empty one of its type
 * (fail closed: a section that cannot be checked is not shown). */
export function neutraliseResource(data: string, type: string, { prelude }: NeutraliseOptions = {}): string {
  if (type === CSS_TYPE) return neutraliseCss(data);
  if (!MARKUP_TYPES.has(type)) return data;
  const doc = new DOMParser().parseFromString(data, type as DOMParserSupportedType);
  if (type !== "text/html" && doc.getElementsByTagName("parsererror").length) {
    return type === "image/svg+xml"
      ? '<svg xmlns="http://www.w3.org/2000/svg"/>'
      : '<html xmlns="http://www.w3.org/1999/xhtml"><head></head><body></body></html>';
  }
  neutraliseDocument(doc);
  if (prelude && type !== "image/svg+xml") addPrelude(doc, prelude);
  return new XMLSerializer().serializeToString(doc);
}

/** `prelude`: a script the host page runs first in every (X)HTML section (`host/frameGuard.ts`),
 * added after neutralising so it stays live. It must remove itself as it runs: it is put first in
 * the `<head>`, which moves no node of the body; a section without a `<head>` gets none (a new
 * head would move every body CFI). */
export type NeutraliseOptions = { prelude?: string };

function addPrelude(doc: Document, source: string): void {
  const head = doc.head ?? doc.documentElement?.querySelector(":scope > head");
  if (!head) return;
  const script = doc.createElementNS(head.namespaceURI ?? "http://www.w3.org/1999/xhtml", "script");
  script.textContent = source;
  head.insertBefore(script, head.firstChild);
}

type DataEvent = Event & { detail: { data: unknown; type: unknown } };

/** Attach the neutraliser to a book opened by foliate's `makeBook`. Returns false when the book has
 * no loader hook (a non-EPUB adapter): the caller must then refuse it (fail closed). */
export function neutraliseBook(book: unknown, options: NeutraliseOptions = {}): boolean {
  const target = (book as { transformTarget?: EventTarget } | null)?.transformTarget;
  if (!target || typeof target.addEventListener !== "function") return false;
  target.addEventListener("data", (event) => {
    const detail = (event as DataEvent).detail;
    const data = detail.data;
    const type = detail.type;
    detail.data = Promise.resolve(data).then(async (value) => {
      const kind = String(await type);
      return typeof value === "string" ? neutraliseResource(value, kind, options) : value;
    });
  });
  return true;
}
