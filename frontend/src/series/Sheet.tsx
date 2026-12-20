/** A sheet over the page, with the manners of the shelf's other sheets (RemoveBook, Account): the
 * page behind is inert, Escape or a tap outside closes it, Tab stays inside, and focus goes back
 * to where it came from. */
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { keepTabFocusInside } from "../reader/focusTrap";
import { Icon } from "../ui/Icon";

export function Sheet({ title, busy = false, className = "", onClose, children }: {
  title: string; busy?: boolean; className?: string; onClose: () => void; children: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  // Inside the reader it belongs to the reader's paper (day, night, sepia); elsewhere, to the page.
  const [home] = useState(() => document.querySelector<HTMLElement>(".reader-grid") ?? document.body);
  const close = useRef(onClose);
  close.current = () => { if (!busy) onClose(); };
  useEffect(() => {
    const opener = document.activeElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const behind = Array.from(home.children).filter((element) => element !== root.current)
      .map((element) => ({ element: element as HTMLElement, inert: (element as HTMLElement).inert }));
    for (const { element } of behind) element.inert = true;
    heading.current?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (root.current?.inert) return; // A nested volume reminder owns the keys.
      // The page behind has its own keys (the reader turns pages on arrows): none reach it.
      event.stopPropagation();
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      } else keepTabFocusInside(root.current, event);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = overflow;
      for (const { element, inert } of behind) element.inert = inert;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <div className="fl-scrim mothli-library ml-room series-scrim" ref={root}
      onPointerDown={(event) => event.target === event.currentTarget && close.current()}>
      <div className={`fl-sheet ml-mem series-sheet ${className}`} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <button type="button" className="fl-sheet-close" aria-label="Close" disabled={busy} onClick={() => close.current()}>
          <Icon name="close" size={18} />
        </button>
        <div className="ml-mem-body">
          <h2 id={titleId} ref={heading} tabIndex={-1}>{title}</h2>
          {children}
        </div>
      </div>
    </div>, home);
}
