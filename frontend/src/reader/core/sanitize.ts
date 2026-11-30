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
 *   `attributeName`.
 * CSS files lose external `url()` and `@import`. Everything else (images and fonts as `Blob`s) is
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

const EXTERNAL_CSS_URL = /url\(\s*(["']?)\s*((?:https?:|ftp:|file:)?\/\/[^"')]*|(?:https?|ftp|file):[^"')]*)\1\s*\)/gi;
const EXTERNAL_CSS_IMPORT = /@import\s+(?:url\()?\s*["']?\s*(?:(?:https?|ftp|file):|\/\/)[^;]*;?/gi;

/** CSS without anything that would load from outside the book. */
export function neutraliseCss(css: string): string {
  return css.replace(EXTERNAL_CSS_IMPORT, "").replace(EXTERNAL_CSS_URL, "url(\"about:invalid\")");
}

/** Attributes that load a resource when present (the element's own fetch). */
const RESOURCE_ATTRIBUTES = new Set(["src", "poster", "data", "background", "lowsrc", "dynsrc", "codebase", "longdesc", "manifest", "ping", "action", "formaction", "archive", "classid", "profile", "icon"]);
/** Elements whose `href` loads a resource (rather than being a link the reader follows). */
const LOADING_HREF = new Set(["link", "image", "use", "feimage", "script", "pattern", "filter", "lineargradient", "radialgradient", "textpath", "cursor", "tref", "font-face-uri", "color-profile"]);
const ANIMATIONS = new Set(["set", "animate", "animatemotion", "animatetransform", "animatecolor"]);

function neutraliseElement(el: Element): void {
  const name = el.localName.toLowerCase();
  if (name === "script") el.setAttribute("type", INERT_SCRIPT_TYPE);
  if (name === "iframe" || name === "frame") el.removeAttribute("srcdoc");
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

/** Neutralise one document in place. */
export function neutraliseDocument(doc: Document): void {
  for (const el of Array.from(doc.getElementsByTagName("*"))) neutraliseElement(el);
}

/** One (X)HTML, SVG or CSS resource, as the loader serialized it, neutralised. Anything else is
 * returned unchanged. A document that does not parse is replaced by an empty one of its type
 * (fail closed: a section that cannot be checked is not shown). */
export function neutraliseResource(data: string, type: string): string {
  if (type === CSS_TYPE) return neutraliseCss(data);
  if (!MARKUP_TYPES.has(type)) return data;
  const doc = new DOMParser().parseFromString(data, type as DOMParserSupportedType);
  if (type !== "text/html" && doc.getElementsByTagName("parsererror").length) {
    return type === "image/svg+xml"
      ? '<svg xmlns="http://www.w3.org/2000/svg"/>'
      : '<html xmlns="http://www.w3.org/1999/xhtml"><head></head><body></body></html>';
  }
  neutraliseDocument(doc);
  return new XMLSerializer().serializeToString(doc);
}

type DataEvent = Event & { detail: { data: unknown; type: unknown } };

/** Attach the neutraliser to a book opened by foliate's `makeBook`. Returns false when the book has
 * no loader hook (a non-EPUB adapter): the caller must then refuse it (fail closed). */
export function neutraliseBook(book: unknown): boolean {
  const target = (book as { transformTarget?: EventTarget } | null)?.transformTarget;
  if (!target || typeof target.addEventListener !== "function") return false;
  target.addEventListener("data", (event) => {
    const detail = (event as DataEvent).detail;
    const data = detail.data;
    const type = detail.type;
    detail.data = Promise.resolve(data).then(async (value) => {
      const kind = String(await type);
      return typeof value === "string" ? neutraliseResource(value, kind) : value;
    });
  });
  return true;
}
