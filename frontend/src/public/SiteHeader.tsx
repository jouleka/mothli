/** The header every public page carries (the guides, comparisons, library pages and the terms,
 * privacy, refunds and contact pages): Mothli's name home, the three places to read about it, the
 * light-or-dark switch and the way in. Drawn the same at build time and in the app; the switch is
 * worked by public/site.js (`data-theme-toggle`), so it works on pages that run nothing else. */
import { useEffect, useState } from "react";
import { MothliMark } from "../ui/MothliMark";

export type SiteSection = "library" | "guides" | "compare" | null;

const PLACES: { id: Exclude<SiteSection, null>; href: string; label: string }[] = [
  { id: "library", href: "/library", label: "Free classics" },
  { id: "guides", href: "/guides", label: "Guides" },
  { id: "compare", href: "/compare", label: "Compare" },
];

export function ThemeSwitch({ className = "" }: { className?: string }) {
  // Drawn "not pressed" (as written out at build time); the app's own draw then says how it is.
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const root = document.documentElement;
    const read = () => setDark(root.dataset.theme === "dark");
    read();
    const watch = new MutationObserver(read);
    watch.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
    return () => watch.disconnect();
  }, []);
  return (
    <button type="button" className={`st-theme ${className}`} data-theme-toggle aria-pressed={dark} aria-label="Dark mode">
      <svg className="st-theme-sun" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <circle cx="12" cy="12" r="4.2" />
        <path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6" />
      </svg>
      <svg className="st-theme-moon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <path d="M20 14.6A8.2 8.2 0 0 1 9.4 4a8.2 8.2 0 1 0 10.6 10.6Z" />
      </svg>
    </button>
  );
}

export function SiteHeader({ current = null, app = false }: { current?: SiteSection; app?: boolean }) {
  if (app) {
    return (
      <header className="st-top">
        <div className="st-bar">
          <span className="st-brand">
            <MothliMark size={32} />
            <span>Mothli</span>
          </span>
          <ThemeSwitch />
        </div>
      </header>
    );
  }
  return (
    <header className="st-top" data-site-top>
      <div className="st-bar">
        <a className="st-brand" href="/" aria-label="Mothli home">
          <MothliMark size={32} />
          <span>Mothli</span>
        </a>
        <nav className="st-nav" aria-label="Mothli">
          {PLACES.map((place) => (
            <a key={place.id} href={place.href} aria-current={current === place.id ? "page" : undefined}>
              {place.label}
            </a>
          ))}
        </nav>
        <div className="st-tools">
          <ThemeSwitch />
          <a className="st-start" href="/">Start reading</a>
        </div>
      </div>
    </header>
  );
}
