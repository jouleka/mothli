import { useEffect, useRef, useState } from "react";
import { applyReaderPreferences, type ReaderPreferences } from "./readerPreferences";
import type { LocatedScene } from "./LastScene";

type Target = { index: number; anchor(doc: Document): Range };
type Preview = HTMLElement & {
  open(book: unknown): Promise<void>;
  resolveNavigation(cfi: string): Target | undefined;
  renderer: HTMLElement & { goTo(target: Target & { select: boolean }): Promise<void> };
  close(): void;
};

/** A temporary reader with its own renderer. The original EPUB view stays on its exact CFI.
 * No relocation, annotation, read-map, or history handler from the main reader is attached. */
export function ScenePage({ result, file, preferences, onBack }: {
  result: LocatedScene; file: File; preferences: ReaderPreferences; onBack(): void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const holder = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");
  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);
  useEffect(() => {
    let disposed = false;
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
      const target = result.cfi && view.resolveNavigation(result.cfi);
      if (!target) throw new Error("Scene location unavailable");
      const scene = result.scene;
      view.addEventListener("link", (event) => event.preventDefault());
      view.addEventListener("external-link", (event) => event.preventDefault());
      let located = false;
      await view.renderer.goTo({ index: target.index, select: true, anchor: (doc) => {
        const range = target.anchor(doc);
        if (!range || range.toString().replace(/\s+/gu, " ").trim() !== scene.name) {
          throw new Error("Scene location changed");
        }
        located = true;
        if (scene.full_page) return range;
        // This page could contain unread gaps. Show only the authorized stretch around the
        // verified name in this temporary document, keeping the original book untouched.
        const passage = doc.createElementNS("http://www.w3.org/1999/xhtml", "p");
        const name = doc.createTextNode(scene.name);
        passage.append(scene.before, name, scene.after);
        doc.body.replaceChildren(passage);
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
    return () => { disposed = true; if (!opening) release(); };
  }, [file, result, preferences]);

  return <dialog ref={dialog} className="scene-page" aria-labelledby="scene-title"
    onCancel={(event) => { event.preventDefault(); onBack(); }}>
    <header><h2 id="scene-title">{result.label}</h2>
      <button type="button" autoFocus onClick={onBack}>Back to my place</button></header>
    {status === "loading" && <p role="status">Opening the scene…</p>}
    {status === "failed" && <p role="status">I couldn’t open the original page. Here’s the passage you read.</p>}
    {status !== "loading" && <blockquote className={status === "ready" ? "sr-only" : undefined}>{result.scene.before}<mark>{result.scene.name}</mark>{result.scene.after}</blockquote>}
    <div className="scene-book" aria-hidden="true" ref={holder} style={{ visibility: status === "ready" ? "visible" : "hidden" }} />
  </dialog>;
}
