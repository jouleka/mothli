/** The header every public page carries (the guides, comparisons, library pages and the terms,
 * privacy, refunds and contact pages): Mothli's name home, the three places to read about it, the
 * light-or-dark switch and the way in. Drawn the same at build time and in the app; the switch is
 * worked by public/site.js (`data-theme-toggle`), so it works on pages that run nothing else. */
import { type ReactNode, useEffect, useState } from "react";
import { APPS_PATH } from "./platforms";
import { MothliIcon } from "../ui/MothliMark";

export type SiteSection = "library" | "guides" | "compare" | "apps" | null;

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
      <span className="st-theme-name" aria-hidden="true">Lights <span>off</span><span>on</span></span>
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

export function SiteHeader({ current = null, app = false, signIn }: {
  current?: SiteSection;
  app?: boolean;
  signIn?: ReactNode;
}) {
  const home = Boolean(signIn);
  const brand = <><MothliIcon size={40} /><span>Mothli</span></>;
  return (
    <header className={home ? "st-top lp-top" : "st-top"} data-site-top={!app || undefined}>
      {/* Keep the engraving’s ink colors at night. Only the white paper drops away. */}
      {!app && (
        <svg width="0" height="0" aria-hidden="true" className="st-filters">
          <defs>
            <filter x="0%" y="0%" width="100%" height="100%" id="print-ink" colorInterpolationFilters="sRGB">
              <feColorMatrix type="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  -3 -6 -4 12.85 0" />
            </filter>
          </defs>
        </svg>
      )}
      <div className="st-bar">
        {app || home
          ? <span className="st-brand">{brand}</span>
          : <a className="st-brand" href="/" aria-label="Mothli home">{brand}</a>}
        {!app && (
          <nav className="st-nav" aria-label="Mothli" id="site-nav">
            <a href={home ? "#demo" : "/#demo"}>Demo</a>
            {PLACES.map((place) => (
              <a key={place.id} href={place.href} aria-current={current === place.id ? "page" : undefined}>
                {place.label}
              </a>
            ))}
            <a href={home ? "#apps" : APPS_PATH} aria-current={current === "apps" ? "page" : undefined}>Apps</a>
            <a href={home ? "#pricing" : "/#pricing"}>Pricing</a>
          </nav>
        )}
        <div className="st-tools">
          <ThemeSwitch />
          {!app && (signIn ?? <a className="st-start" href="/">Start reading</a>)}
          {!app && (
            <button type="button" className="st-menu" aria-controls="site-nav" aria-expanded="false" aria-label="Menu">
              <span /><span />
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
