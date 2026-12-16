import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "./Button";

const batch = 24;

/** Search and sort the entire collection, then mount just the rows the reader reaches.
 * On the shelf, append automatically. In the Notebook, keep the next section within reach. */
export function useMoreRows(scope: string, total: number, noun: string, auto = false) {
  const [page, setPage] = useState({ scope, limit: batch });
  const more = useRef<HTMLButtonElement>(null);
  const next = useRef<Element | null>(null);
  if (page.scope !== scope) setPage({ scope, limit: batch });
  const limit = page.scope === scope ? page.limit : batch;
  const remaining = total - limit;

  useEffect(() => {
    const button = more.current;
    if (!auto || !button || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting || button === document.activeElement) return;
      setPage(current => current.scope === scope && current.limit === limit
        ? { scope, limit: limit + batch } : current);
    }, { rootMargin: "400px 0px" });
    observer.observe(button);
    return () => observer.disconnect();
  }, [auto, scope, limit, remaining > 0]);

  useLayoutEffect(() => {
    // After a keyboard request, resume at the first new entry even on the last batch.
    next.current?.nextElementSibling?.querySelector<HTMLElement>("button")?.focus();
    next.current = null;
  }, [limit]);

  return {
    limit,
    batch,
    more: remaining > 0 && (
      <Button ref={more} variant="ghost" className="more-rows" onClick={event => {
        if (!event.detail) next.current = event.currentTarget.previousElementSibling?.lastElementChild ?? null;
        setPage({ scope, limit: limit + batch });
      }}>Show more {noun} ({remaining} left)</Button>
    ),
  };
}
