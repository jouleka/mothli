import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { useState } from "react";
import { ScenePage, sceneAnchor, sceneRangeMatches } from "./ScenePage";
import { DEFAULT_READER_PREFERENCES } from "./readerPreferences";

const { destroy } = vi.hoisted(() => ({ destroy: vi.fn() }));
vi.mock("../vendor/foliate-js/view.js", () => ({ makeBook: async () => ({ destroy }) }));

test("a scene with no resolved page can release its renderer on return", async () => {
  const { Paginator } = await import("../vendor/foliate-js/paginator.js");
  const disconnect = vi.fn();
  const removeEventListener = vi.fn();
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect = disconnect; });
  vi.stubGlobal("matchMedia", () => ({ addEventListener() {}, removeEventListener }));
  try {
    const pager = new Paginator();
    pager.open({ sections: [] });
    pager.destroy();
    expect(disconnect).toHaveBeenCalledOnce();
    expect(removeEventListener).toHaveBeenCalledWith("change", expect.any(Function));
  } finally {
    vi.unstubAllGlobals();
  }
});

test("the preview uses its own document, exposes only the read stretch, and releases it on return", async () => {
  const previewDoc = document.implementation.createHTMLDocument();
  previewDoc.body.innerHTML = "<p>Mara walked. Unread ending.</p>";
  const selectName = () => {
    const range = previewDoc.createRange();
    range.setStart(previewDoc.body.firstChild!.firstChild!, 0);
    range.setEnd(previewDoc.body.firstChild!.firstChild!, 4);
    return range;
  };
  const closePreview = vi.fn();
  class Preview extends HTMLElement {
    renderer = Object.assign(document.createElement("div"), {
      goTo: async (target: { anchor(doc: Document): Range }) => {
        expect(target.anchor(previewDoc).toString()).toBe("Mara");
      },
    });
    open = async () => {};
    resolveNavigation = () => ({ index: 0, anchor: selectName });
    close = closePreview;
  }
  customElements.define("foliate-view", Preview);
  const proto = HTMLDialogElement.prototype;
  const originalModal = Object.getOwnPropertyDescriptor(proto, "showModal");
  const originalClose = Object.getOwnPropertyDescriptor(proto, "close");
  Object.defineProperty(proto, "showModal", { configurable: true, value() { this.open = true; } });
  Object.defineProperty(proto, "close", { configurable: true, value() { this.open = false; } });
  const book = new File(["epub"], "book.epub");
  const result = { label: "Chapter 2", cfi: "earlier", scene: { name: "Mara", quote: "Mara walked.",
    atom: 2, before: "", after: " walked.", prefix: "", href: "ch2", files: ["ch2"], full_page: false } };
  function Reader() {
    const [open, setOpen] = useState(true);
    return <><p data-place="exact">The reader’s original line.</p>{open && <ScenePage file={book} result={result}
      preferences={DEFAULT_READER_PREFERENCES} onBack={() => setOpen(false)} />}</>;
  }
  try {
    render(<Reader />);
    const original = screen.getByText("The reader’s original line.");
    await waitFor(() => expect(document.querySelector<HTMLElement>(".scene-book")?.style.visibility).toBe("visible"));
    expect(previewDoc.body.textContent).toBe("Mara walked.");
    fireEvent.click(screen.getByRole("button", { name: "Full passage" }));
    const text = document.querySelector(".scene-content blockquote:not(.sr-only)");
    expect(text?.textContent).toBe("Mara walked.");
    expect(text?.querySelector("mark")?.textContent).toBe("Mara");
    fireEvent.click(screen.getByRole("button", { name: "Original page" }));
    expect(document.querySelector(".scene-book")?.firstElementChild).toBeInstanceOf(Preview);
    expect(closePreview).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Back to my place" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("The reader’s original line.")).toBe(original);
    expect(closePreview).toHaveBeenCalledOnce();
    expect(destroy).toHaveBeenCalledOnce();
  } finally {
    if (originalModal) Object.defineProperty(proto, "showModal", originalModal);
    else Reflect.deleteProperty(proto, "showModal");
    if (originalClose) Object.defineProperty(proto, "close", originalClose);
    else Reflect.deleteProperty(proto, "close");
  }
});

test("Earlier and Later step through the list it was opened from, loading more at its end", async () => {
  const proto = HTMLDialogElement.prototype;
  const originalModal = Object.getOwnPropertyDescriptor(proto, "showModal");
  const originalClose = Object.getOwnPropertyDescriptor(proto, "close");
  Object.defineProperty(proto, "showModal", { configurable: true, value() { this.open = true; } });
  Object.defineProperty(proto, "close", { configurable: true, value() { this.open = false; } });
  const scene = (quote: string) => ({ name: "Mara", quote, atom: 2, before: "", after: ` ${quote}`, prefix: "",
    href: "ch2", files: ["ch2"], full_page: false });
  const more = vi.fn(async () => ({ scenes: [scene("Three.")], more: null }));
  const locate = vi.fn(async (found: ReturnType<typeof scene>) => ({ label: found.quote, scene: found, cfi: null }));
  const trail = { scenes: [scene("One."), scene("Two.")], at: 0, more };
  try {
    const { unmount } = render(<ScenePage file={new File(["epub"], "book.epub")} result={{ label: "One.", scene: trail.scenes[0], cfi: null }}
      trail={trail} locate={locate} preferences={DEFAULT_READER_PREFERENCES} onBack={() => {}} />);
    const earlier = screen.getByRole<HTMLButtonElement>("button", { name: "Earlier" });
    const later = screen.getByRole<HTMLButtonElement>("button", { name: "Later" });
    expect(later.disabled).toBe(true);
    fireEvent.click(earlier);
    await screen.findByRole("heading", { name: "Two." });
    fireEvent.click(earlier);
    await screen.findByRole("heading", { name: "Three." });
    expect(more).toHaveBeenCalledOnce();
    expect(earlier.disabled).toBe(true);
    fireEvent.click(later);
    await screen.findByRole("heading", { name: "Two." });
    expect(later.disabled).toBe(false);
    unmount();
  } finally {
    if (originalModal) Object.defineProperty(proto, "showModal", originalModal);
    else Reflect.deleteProperty(proto, "showModal");
    if (originalClose) Object.defineProperty(proto, "close", originalClose);
    else Reflect.deleteProperty(proto, "close");
  }
});

test("EPUB emphasis preserves the verified text-node boundaries at punctuation", () => {
  const p = document.createElement("p");
  p.innerHTML = "He mortified <em>mine</em>.”";
  const range = document.createRange();
  range.selectNodeContents(p);
  expect(sceneRangeMatches(range, "He mortified mine .”")).toBe(true);
  expect(sceneRangeMatches(range, "He mortified yours .”")).toBe(false);
});

test("long scene context locates repeated names without changing the displayed paragraphs", () => {
  const scene = { name: "Mara", quote: "Mara walked.", atom: 2, before: "Chapter II.\n", after: " walked.\nThen it rained.",
    prefix: "", href: "ch2", files: ["ch2"], full_page: false };
  expect(sceneAnchor(scene)).toEqual({ ...scene, before: "Chapter II. ", after: " walked. Then it rained." });
  expect(scene.before).toBe("Chapter II.\n");
});
