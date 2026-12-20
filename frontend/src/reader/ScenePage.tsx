import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { applyReaderPreferences, type ReaderPreferences } from "./readerPreferences";
import { sceneCFI } from "./characterScene";
import type { Atom, CharacterScene } from "../api";
import type { LocatedScene, SceneTrail } from "./LastScene";

type Target = { index: number; anchor(doc: Document): Range };
type Preview = HTMLElement & {
  open(book: unknown): Promise<void>;
  resolveNavigation(cfi: string): Target | undefined;
  renderer: HTMLElement & { goTo(target: Target & { select: boolean }): Promise<void> };
  close(): void;
};

/** The disambiguating long context follows the extractor's space-normalized offsets.
 * Paragraph breaks are presentation only and never part of an EPUB anchor. */
export function sceneAnchor(scene: CharacterScene) {
  return { ...scene, before: scene.before.replace(/\n/g, " "), after: scene.after.replace(/\n/g, " ") };
}

/** Compare with the extractor using the same text-node boundaries as quoteRanges.
 * Range.toString() alone loses spaces at boundaries such as <em>mine</em>. */
export function sceneRangeMatches(range: Range, expected: string) {
  const walker = range.startContainer.ownerDocument!.createTreeWalker(range.cloneContents(), 4);
  const words: string[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.parentElement?.closest("script,style,noscript")) words.push(...(node.textContent?.match(/\S+/gu) ?? []));
  }
  return words.join(" ") === expected;
}

/** A temporary reader with its own renderer. The original EPUB view stays on its exact CFI.
 * No relocation, annotation, read-map, or history handler from the main reader is attached.
 * Opened from a list (`trail`), "Earlier" and "Later" step through its scenes in this same
 * temporary reader. */
export function ScenePage({ result: opened, file, preferences, onBack, homeAtoms, back, trail: openedTrail, locate }: {
  /** Where its button leads back to, in words. */
  back?: string;
  result: LocatedScene; file: File; homeAtoms?: Atom[]; preferences: ReaderPreferences; onBack(): void;
  trail?: SceneTrail; locate?(scene: CharacterScene, signal: AbortSignal): Promise<LocatedScene>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const holder = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");
  // A selection may continue beyond the last column of this inert page.
  const [textView, setTextView] = useState(false);
  const [result, setResult] = useState(opened);
  const highlight = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const mark = highlight.current;
    if (!mark || (!textView && status !== "failed")) return;
    // Scroll only the quote, never the dialog or the book underneath.
    const quote = mark.parentElement!;
    const rect = mark.getBoundingClientRect();
    const inset = Math.max(24, (quote.clientHeight - rect.height) / 2);
    quote.scrollTop += rect.top - quote.getBoundingClientRect().top - inset;
  }, [status, textView, result]);
  const [trail, setTrail] = useState(openedTrail);
  const stepping = useRef<AbortController | null>(null);
  const steps = { earlier: useRef<HTMLButtonElement>(null), later: useRef<HTMLButtonElement>(null) };
  useEffect(() => () => stepping.current?.abort(), []);
  const hasEarlier = (at: SceneTrail) => at.at < at.scenes.length - 1 || at.more != null;
  const step = async (by: 1 | -1) => {
    if (!trail || !locate) return;
    stepping.current?.abort();
    const controller = new AbortController();
    stepping.current = controller;
    let next: SceneTrail = { ...trail, at: trail.at + by };
    if (next.at >= next.scenes.length && next.more) {
      const page = await next.more().catch(() => ({ scenes: [], more: null }));
      next = { scenes: [...next.scenes, ...page.scenes], more: page.more, at: next.at };
    }
    if (controller.signal.aborted) return;
    if (next.at < 0 || next.at >= next.scenes.length) next = { ...next, at: trail.at };
    else {
      const located = await locate(next.scenes[next.at], controller.signal).catch(() => null);
      if (!located || controller.signal.aborted) return;
      setTextView(false);
      setResult(located);
    }
    setTrail(next);
    // At an end of the list, focus goes to the way that still leads somewhere.
    if (by === 1 ? !hasEarlier(next) : next.at === 0)
      requestAnimationFrame(() => (by === 1 ? steps.later : steps.earlier).current?.focus());
  };
  // Closed while still on the page, so that the browser gives focus back to what opened it.
  useLayoutEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);
  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    setStatus("loading");
    const host = holder.current!;
    // The preview has no page-turn controls. Mouse, touch and keyboard stay in the dialog.
    host.inert = true;
    let view: Preview | undefined;
    let book: { destroy?: () => void } | undefined;
    const release = () => { view?.close(); view?.remove(); book?.destroy?.(); view = undefined; book = undefined; };
    const show = async () => {
      const { makeBook } = await import("../vendor/foliate-js/view.js");
      book = await makeBook(file) as { destroy?: () => void };
      if (disposed) return;
      view = document.createElement("foliate-view") as Preview;
      host.replaceChildren(view);
      await view.open(book);
      if (disposed) return;
      applyReaderPreferences(view.renderer, preferences);
      // Home has no live view. Resolve in this volume's temporary renderer only.
      const cfi = homeAtoms
        ? await sceneCFI(view as Preview & Parameters<typeof sceneCFI>[0], homeAtoms, sceneAnchor(result.scene), controller.signal)
        : result.cfi;
      if (disposed) return;
      const target = cfi && view.resolveNavigation(cfi);
      if (!target) throw new Error("Scene location unavailable");
      const scene = result.scene;
      view.addEventListener("link", (event) => event.preventDefault());
      view.addEventListener("external-link", (event) => event.preventDefault());
      let located = false;
      await view.renderer.goTo({ index: target.index, select: true, anchor: (doc) => {
        const range = target.anchor(doc);
        if (!range || !sceneRangeMatches(range, scene.name)) {
          throw new Error("Scene location changed");
        }
        located = true;
        if (scene.full_page) return range;
        // This page could contain unread gaps. Show only the authorized stretch around the
        // verified name in this temporary document, keeping the original book untouched.
        const passage = doc.createElementNS("http://www.w3.org/1999/xhtml", "p");
        const name = doc.createTextNode(scene.name);
        passage.style.whiteSpace = "pre-line";
        passage.append(scene.before, name, scene.after);
        // Put in first, then the rest taken out: the paginator measures a live range over the
        // body's children, which emptying the body would collapse (a page of no width).
        doc.body.prepend(passage);
        while (passage.nextSibling) passage.nextSibling.remove();
        const selected = doc.createRange();
        selected.selectNodeContents(name);
        return selected;
      }});
      if (!located) throw new Error("Scene location unavailable");
      if (!disposed) setStatus("ready");
    };
    let opening = true;
    void show().catch(() => { if (!disposed) setStatus("failed"); }).finally(() => {
      opening = false;
      if (disposed) release();
    });
    return () => { disposed = true; controller.abort(); if (!opening) release(); };
  }, [file, result, preferences, homeAtoms]);

  return <dialog ref={dialog} className="scene-page" aria-labelledby="scene-title" aria-modal="true" onKeyDown={event => event.stopPropagation()}
    onCancel={(event) => { event.preventDefault(); onBack(); }}>
    <header><h2 id="scene-title">{result.label}</h2>
      {status === "ready" && <button type="button" onClick={() => setTextView(show => !show)}>
        {textView ? "Original page" : "Full passage"}
      </button>}
      <button type="button" autoFocus onClick={onBack}>{back ?? "Back to my place"}</button></header>
    {trail && locate && <div className="scene-steps">
      <button type="button" ref={steps.earlier} disabled={!hasEarlier(trail)} onClick={() => void step(1)}>Earlier</button>
      <button type="button" ref={steps.later} disabled={trail.at <= 0} onClick={() => void step(-1)}>Later</button>
    </div>}
    {status === "loading" && <p role="status">Opening the scene…</p>}
    {status === "failed" && <p role="status">I couldn’t open the original page. Here’s the passage you read.</p>}
    <div className="scene-content">
      {status !== "loading" && <blockquote className={status === "ready" && !textView ? "sr-only" : undefined}
        tabIndex={textView || status === "failed" ? 0 : undefined}>
        {result.scene.before}<mark ref={highlight}>{result.scene.name}</mark>{result.scene.after}
      </blockquote>}
      <div className="scene-book" aria-hidden="true" ref={holder}
        style={{ visibility: status === "ready" && !textView ? "visible" : "hidden" }} />
    </div>
  </dialog>;
}
