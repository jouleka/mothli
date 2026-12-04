/** Hosted mode only: "Where you're signed in": the devices this account is signed in on, signing
 * out on any other one, and "Sign out everywhere". A modal sheet built like "What Mothli remembers"
 * (fl-scrim / fl-sheet), opened from the account sheet, or on arrival (`/?ways=open`, after
 * signing in again for a notice's answer). Nothing here decides anything: the server checks every
 * step again. */
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, type SignedInPlace } from "../api";
import { keepTabFocusInside } from "../reader/focusTrap";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { shortDay } from "./waysWords";
import { forgetPreviewMethods } from "./signInMethods";
import "../library/free-library.css";
import "./home-chat.css";
import "./account.css";

export const WHERE_SIGNED_IN = "Where you’re signed in";
const LOAD_FAILED = "I couldn’t look up where you’re signed in just now. Try again in a moment.";
const CHANGE_FAILED = "I couldn’t do that just now. Check your connection and try again.";

type Props = {
  /** A line to open with (after "No, remove it" on a notice, say); the title takes focus. */
  opening?: string | null;
  /** ADR 0052: this session's way of signing in is new and on probation: it may not sign
   * anyone out, so nothing is offered. */
  probation?: { method?: string | null; until: string | null } | null;
  onClose: () => void;
};

export function WhereSignedIn({ opening = null, probation = null, onClose }: Props) {
  const [places, setPlaces] = useState<SignedInPlace[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [everywhere, setEverywhere] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const titleId = useId();
  const everywhereId = useId();

  // A modal: the page behind is inert, Escape closes it, Tab stays inside.
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const siblings = Array.from(document.body.children)
      .filter((element) => element !== rootRef.current)
      .map((element) => ({ element: element as HTMLElement, inert: (element as HTMLElement).inert }));
    for (const { element } of siblings) element.inert = true;
    (opening ? headingRef.current : closeRef.current)?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
      } else keepTabFocusInside(rootRef.current, event);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      for (const { element, inert } of siblings) element.inert = inert;
    };
  }, []);

  useEffect(() => {
    api.signedInPlaces()
      .then(setPlaces)
      .catch(() => setLoadError(LOAD_FAILED));
  }, []);

  const run = async (change: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    try {
      await change();
    } catch {
      setProblem(CHANGE_FAILED);
    } finally {
      setBusy(false);
    }
  };

  const endPlace = (place: SignedInPlace) => run(async () => {
    await api.endSignedInPlace(place.id);
    setPlaces((found) => found?.filter((other) => other.id !== place.id) ?? null);
  });
  const signOutEverywhere = () => run(async () => {
    await api.signOutEverywhere();
    forgetPreviewMethods();
    window.location.assign("/");
  });
  const settled = !probation;

  return createPortal(
    <div className="fl-scrim" ref={rootRef} onPointerDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="fl-sheet ml-mem ml-account" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <button ref={closeRef} type="button" className="fl-sheet-close" aria-label="Close" onClick={onClose}>
          <Icon name="close" size={18} />
        </button>
        <div className="ml-mem-body">
          <h2 id={titleId} ref={headingRef} tabIndex={-1}>{WHERE_SIGNED_IN}</h2>

          {opening && <p className="ml-mem-quiet" role="status">{opening}</p>}
          {loadError && <p className="fl-error" role="alert">{loadError}</p>}
          {places === null && !loadError && <p className="ml-mem-quiet" role="status">Looking…</p>}
          {places !== null && places.length > 0 && (
            <ul className="ml-ways-list">
              {places.map((place) => (
                <li key={place.id} className="ml-ways-item">
                  <span>
                    <strong>{place.device_label}</strong> · last used {shortDay(place.last_seen_at)}
                    {place.current && <span className="ml-ways-here"> (this one)</span>}
                  </span>
                  {settled && !place.current && (
                    <button
                      type="button"
                      className="ml-hc-link"
                      disabled={busy}
                      aria-label={`Sign out on ${place.device_label}, last used ${shortDay(place.last_seen_at)}`}
                      onClick={() => void endPlace(place)}
                    >
                      Sign out
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {probation && (
            <p className="ml-mem-quiet" role="status">
              You signed in a new way. Until you confirm it from a device you already use
              {probation.until ? ` (or until ${shortDay(probation.until)})` : ""}, nothing here can be changed from this one.
            </p>
          )}

          {problem && <p className="fl-error" role="alert">{problem}</p>}

          {settled && <div className="ml-account-part">
            {everywhere ? (
              <div className="ml-hc-confirm" role="group" aria-labelledby={everywhereId}>
                <span id={everywhereId}>Sign out on every device, this one too?</span>
                <div className="ml-pending-actions">
                  <Button variant="secondary" disabled={busy} onClick={() => setEverywhere(false)}>Go back</Button>
                  <Button variant="danger" disabled={busy} aria-busy={busy || undefined} onClick={() => void signOutEverywhere()}>
                    Sign out everywhere
                  </Button>
                </div>
              </div>
            ) : (
              <button type="button" className="ml-hc-link ml-account-delete" onClick={() => setEverywhere(true)}>
                Sign out everywhere
              </button>
            )}
          </div>}
        </div>
      </div>
    </div>,
    document.body,
  );
}
