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
 * - every `javascript:`/`vbscript:` URL becomes `#`, and so does a followed link (`<a>`, `<area>`, SVG
 *   `<a>`) to any `data:` URL;
 * - a `data:` URL that could be read as a document, stylesheet or script (any type but an image,
 *   font or media file, `isRiskyDataUrl`) is removed wherever a URL is loaded (attributes, CSS,
 *   `srcset`, `<link>`, `@import`, `xml-stylesheet`); `data:` images, fonts and media stay;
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

/** A URL value as a browser reads its scheme: ASCII whitespace and control characters dropped
 * (browsers ignore them inside the scheme), lower case. */
// eslint-disable-next-line no-control-regex
const compactUrl = (value: string) => value.replace(/[\u0000- \u007f-\u009f]+/g, "").toLowerCase();

/** A URL that runs script, or brings a document, stylesheet or script with it, when followed or
 * loaded: `javascript:`, `vbscript:`, and a `data:` URL of any type but an image, font or media
 * file (`isRiskyDataUrl`). */
export function isScriptUrl(value: string): boolean {
  const compact = compactUrl(value);
  return compact.startsWith("javascript:") || compact.startsWith("vbscript:")
    || (compact.startsWith("data:") && isRiskyDataUrl(compact));
}

/** A URL that loads from outside the book: an absolute URL with a network or file scheme, or a
 * scheme-relative one. Book resources are `blob:` (rewritten by the loader) or `data:`. */
export function isExternalUrl(value: string): boolean {
  return /^(?:https?:|ftp:|file:|wss?:|\/\/|\\\\)/.test(compactUrl(value));
}

/** A `data:` URL's media type, lower case (`text/plain` when it names none), or null when the value
 * is not a `data:` URL. Whitespace and control characters are dropped first, as for the scheme
 * tests above (a browser ignores them in the scheme); a value without a comma is not a URL. */
export function dataUrlType(value: string): string | null {
  const compact = compactUrl(value);
  if (!compact.startsWith("data:")) return null;
  const comma = compact.indexOf(",");
  if (comma < 0) return null;
  const type = compact.slice(5, comma).split(";")[0];
  return type || "text/plain";
}

/** Media types a `data:` URL may have where it is loaded as a resource: images (SVG included: as an
 * image it runs nothing), fonts (also under their legacy and generic types, common in real EPUBs),
 * audio, video and WebVTT. Never a document, stylesheet or script. */
function inertDataType(type: string): boolean {
  return /^(?:image|font|audio|video)\//.test(type)
    || /^application\/(?:x-)?font-[\w.+-]+$/.test(type)
    || ["application/vnd.ms-fontobject", "application/octet-stream", "application/x-truetype-font", "text/vtt"].includes(type);
}

/** A `data:` URL of an image, font or media file. */
function inertDataUrl(value: string): boolean {
  const type = dataUrlType(value.trim());
  return type !== null && inertDataType(type);
}

/** A `data:` URL that could be read as a document, a stylesheet or a script (any type but an inert
 * one; no type is `text/plain`, which a frame shows as a document). */
export function isRiskyDataUrl(value: string): boolean {
  const type = dataUrlType(value);
  return type !== null && !inertDataType(type);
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
/** The end of a text that is `@import` and then only whitespace or comments (read decoded). */
const IMPORT_BEFORE = /@import(?:\s|\/\*[^*]*\*+(?:[^/*][^*]*\*+)*\/)*$/i;
const URL_TOKEN = /url\(\s*(?:"((?:\\[\s\S]|[^"\\])*)"|'((?:\\[\s\S]|[^'\\])*)'|((?:\\[\s\S]|[^)\\\s"'])*))\s*\)/gi;
const STRING_TOKEN = /"((?:\\[\s\S]|[^"\\\n])*)"|'((?:\\[\s\S]|[^'\\\n])*)'/g;
/** After the tokens: anything still naming another origin, however spelled (a function name
 * written with escapes, say). */
const EXTERNAL_ANYWHERE = /(?:https?|ftp|file|wss?)\s*:|(?:^|[\s(,"':=])(?:\/\/|\\\\)[^\s/*]/i;
const loads = (value: string) => {
  const decoded = decodeCss(value).trim();
  // A `data:` stylesheet (`@import url(data:text/css,…)`) would never pass through here.
  return isExternalUrl(decoded) || isScriptUrl(decoded) || isRiskyDataUrl(decoded);
};
/** A `data:` URL that is not an image, font or media file anywhere in a text (what is left of a
 * stylesheet after its tokens; a `srcset`). The media type is bounded, so the scan stays linear. */
const RISKY_DATA_ANYWHERE = /data:[^,]{0,256},/g;
const riskyDataAnywhere = (text: string) => {
  for (const match of compactUrl(text).matchAll(RISKY_DATA_ANYWHERE)) if (isRiskyDataUrl(match[0])) return true;
  return false;
};

/** CSS without anything that would load from outside the book. Every `url()` and every string
 * (`@import "…"`, `image-set("…" 1x)`) is read with its escapes decoded; one naming another
 * origin becomes `about:invalid`. `@namespace` rules are names, not loads, and stay. If anything
 * still names another origin after that, the whole stylesheet is dropped (fail closed). */
export function neutraliseCss(css: string): string {
  const kept: string[] = [];
  const masked = css.replace(NAMESPACE_RULE, (rule) => { kept.push(rule); return `${kept.length - 1}`; });
  // What an `@import` names is a stylesheet, whatever its declared type (a quirks-mode text/html
  // section may take one of another type): any data: URL there points nowhere.
  const imports = (text: string, offset: number, value: string) =>
    dataUrlType(decodeCss(value).trim()) !== null && IMPORT_BEFORE.test(decodeCss(text.slice(Math.max(0, offset - 64), offset)));
  const urlsDone = masked.replace(URL_TOKEN, (match, a: string | undefined, b: string | undefined, c: string | undefined, offset: number) =>
    (loads(a ?? b ?? c ?? "") || imports(masked, offset, a ?? b ?? c ?? "") ? 'url("about:invalid")' : match));
  const out = urlsDone.replace(STRING_TOKEN, (match, a: string | undefined, b: string | undefined, offset: number) =>
    (loads(a ?? b ?? "") || imports(urlsDone, offset, a ?? b ?? "") ? '"about:invalid"' : match));
  // An image, font or media file from a data: URL loads nothing else (an SVG image is sandboxed),
  // so its contents are not checked: an inline SVG's xmlns="http://www.w3.org/2000/svg" is a name,
  // and used to drop the whole stylesheet.
  const inertMasked = out
    .replace(URL_TOKEN, (match, a?: string, b?: string, c?: string) => (inertDataUrl(decodeCss(a ?? b ?? c ?? "")) ? "url()" : match))
    .replace(STRING_TOKEN, (match, a?: string, b?: string) => (inertDataUrl(decodeCss(a ?? b ?? "")) ? '""' : match));
  const rest = decodeCss(inertMasked.replace(/\/\*[\s\S]*?\*\//g, ""));
  if (EXTERNAL_ANYWHERE.test(rest) || riskyDataAnywhere(rest)) return "";
  return out.replace(/(\d+)/g, (_, index: string) => kept[Number(index)]);
}

/** Attributes that load a resource when present (the element's own fetch). */
const RESOURCE_ATTRIBUTES = new Set(["src", "poster", "data", "background", "lowsrc", "dynsrc", "codebase", "longdesc", "manifest", "ping", "action", "formaction", "archive", "classid", "profile", "icon"]);
/** Elements whose `href` loads a resource (rather than being a link the reader follows). */
const LOADING_HREF = new Set(["link", "image", "use", "feimage", "script", "pattern", "filter", "lineargradient", "radialgradient", "textpath", "cursor", "tref", "font-face-uri", "color-profile"]);
const ANIMATIONS = new Set(["set", "animate", "animatemotion", "animatetransform", "animatecolor"]);
/** Elements whose `href` the reader follows (HTML `<a>`, `<area>`; SVG `<a>`, either namespace). */
const FOLLOWED = new Set(["a", "area"]);
/** Attributes that navigate to their URL (a form's target). */
const NAVIGATING = new Set(["action", "formaction"]);
/** Attributes whose value is a URL that is loaded or followed. */
const URL_ATTRIBUTES = new Set([...RESOURCE_ATTRIBUTES, "href", "srcset", "imagesrcset"]);

const EMBEDDING = new Set(["iframe", "frame", "object", "embed"]);

function neutraliseElement(el: Element): void {
  const name = el.localName.toLowerCase();
  if (name === "script") el.setAttribute("type", INERT_SCRIPT_TYPE);
  if (name === "iframe" || name === "frame") el.removeAttribute("srcdoc");
  // A book's own resources arrive as blob:; a data: document in a frame would run in its own origin.
  if (EMBEDDING.has(name))
    for (const attr of ["src", "data"]) if (compactUrl(el.getAttribute(attr) ?? "").startsWith("data:")) el.removeAttribute(attr);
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
    // A followed link to a data: URL opens a document in the frame, which runs script whatever its
    // type (an SVG image too); a form would submit to one. Neither is ever a book's own resource.
    if ((local === "href" && FOLLOWED.has(name)) || NAVIGATING.has(local)) {
      if (dataUrlType(value) !== null) {
        if (local === "href") attr.value = "#";
        else el.removeAttributeNode(attr);
        continue;
      }
    }
    if (isScriptUrl(value)) {
      if (dataUrlType(value) === null) attr.value = "#"; // javascript:, vbscript:, in any attribute
      // A data: document, stylesheet or script where a resource is loaded goes; elsewhere (alt,
      // title) it is text, and stays.
      else if (URL_ATTRIBUTES.has(local)) el.removeAttributeNode(attr);
      continue;
    }
    if (local === "style") {
      const css = neutraliseCss(value);
      if (css !== value) attr.value = css;
      continue;
    }
    if (local === "srcset" || local === "imagesrcset") {
      // A data: candidate has commas of its own, so it is looked for in the whole value.
      if (value.split(",").some((candidate) => isExternalUrl(candidate.trim())) || riskyDataAnywhere(value)) el.removeAttributeNode(attr);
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

/** `<?xml-stylesheet href="…"?>` (review S3) pointing at another origin, at a `data:` URL (a
 * stylesheet that would never pass through `neutraliseCss`), or of a type other than CSS (an XSLT
 * transform, which can write script into an XHTML section): its href becomes about:invalid. The
 * instruction itself stays, so no node moves. One with no `type` is CSS to the browser and keeps
 * its book-internal href. */
function neutraliseInstructions(doc: Document): void {
  const walker = doc.createTreeWalker(doc, 0x40 /* NodeFilter.SHOW_PROCESSING_INSTRUCTION */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const instruction = node as ProcessingInstruction;
    if (instruction.target.toLowerCase() !== "xml-stylesheet") continue;
    const type = /\btype\s*=\s*(["'])([^"']*)\1/i.exec(instruction.data)?.[2].trim().toLowerCase();
    const notCss = type !== undefined && type !== "text/css";
    instruction.data = instruction.data.replace(/(\bhref\s*=\s*)(["'])([^"']*)\2/gi,
      (match, lead: string, quote: string, href: string) => (notCss || isExternalUrl(href) || isScriptUrl(href) || dataUrlType(href) !== null
        ? `${lead}${quote}about:invalid${quote}` : match));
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
