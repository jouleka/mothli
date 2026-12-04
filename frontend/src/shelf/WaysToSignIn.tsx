/** Hosted mode only, for an account with "Ways to sign in" (ADR 0051; none with the server's
 * defaults): the ways the reader signs in with, adding one (a fresh sign-in with it, then a plain
 * confirmation here) and removing one (never the last), the setting for connecting new ways
 * automatically where it exists, where the reader is signed in, and "Sign out everywhere". A modal
 * sheet built like "What Mothli remembers" (fl-scrim / fl-sheet), opened from the account sheet or
 * by the server's marker after adding a way (`/?ways=…`). Nothing here decides anything: the
 * server checks every step again. */
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  api, ApiError, REAUTH_REQUIRED, type AutoLink, type PendingWay, type SignedInPlace, type WayOfSigningIn,
} from "../api";
import type { SignInMethod } from "../public/site";
import { keepTabFocusInside } from "../reader/focusTrap";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import {
  addHref, confirmLine, MARKER_LINES, METHOD_NAMES, methodOf, providerName, shortDay, stepUpHref,
  type WaysMarker,
} from "./waysWords";
import { forgetPreviewMethods } from "./signInMethods";
import "../library/free-library.css";
import "./home-chat.css";
import "./account.css";

const LOAD_FAILED = "I couldn’t look up your ways to sign in just now. Try again in a moment.";
const CHANGE_FAILED = "I couldn’t do that just now. Check your connection and try again.";
const LAST_WAY = "This is your only way to sign in, so it stays. Add another first.";
const GONE = "That has already gone. Add it again if you still want it.";
/** "Yes, this was me" from the session that added the way: how to go on (S2). No one way is
 * singled out: the reader signs in again the way they used before, from the account's own ways. */
const CONFIRM_ELSEWHERE =
  "Waiting for you to confirm it from another device, or after signing in again the way you used before.";
const NEWER_FIRST = "A newer way to sign in hasn’t been confirmed yet. Confirm it (“Yes, this was me”) from another device you use, or remove it, first.";

type Props = {
  methods: SignInMethod[];
  autoLink: AutoLink | null;
  marker?: WaysMarker | null;
  /** A line to open with (after "No, remove it" on a notice, say). */
  opening?: string | null;
  /** Open with the step-up offered (a change the server said needs a fresh sign-in). */
  needsStepUp?: boolean;
  /** ADR 0053: the account's own ways a step-up accepts (the session's `methods`): the
   * "Sign in again" offers, one per way. */
  stepUpWays?: SignInMethod[];
  /** ADR 0052: this session's way of signing in is new and on probation: nothing here can be
   * changed from it, so nothing is offered but "This isn't my account" where it still may be. */
  probation?: { method?: string | null; until: string | null } | null;
  onClose: () => void;
};

export function WaysToSignIn({
  methods, autoLink: initialAutoLink, marker = null, opening = null, needsStepUp = false,
  probation = null, stepUpWays, onClose,
}: Props) {
  const [ways, setWays] = useState<WayOfSigningIn[] | null>(null);
  const [places, setPlaces] = useState<SignedInPlace[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingWay | null>(null);
  const [note, setNote] = useState<string | null>(opening ?? (marker ? MARKER_LINES[marker] ?? null : null));
  const [stepUp, setStepUp] = useState(marker === "reauth" || needsStepUp);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [autoLink, setAutoLink] = useState<AutoLink | null>(initialAutoLink);
  const [everywhere, setEverywhere] = useState(false);
  // "Remove": a second step that names the way and says who is signed out.
  const [removing, setRemoving] = useState<WayOfSigningIn | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const titleId = useId();
  const autoId = useId();
  const everywhereId = useId();

  // A modal: the page behind is inert, Escape closes it, Tab stays inside.
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const siblings = Array.from(document.body.children)
      .filter((element) => element !== rootRef.current)
      .map((element) => ({ element: element as HTMLElement, inert: (element as HTMLElement).inert }));
    for (const { element } of siblings) element.inert = true;
    (marker ? headingRef.current : closeRef.current)?.focus();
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

  const load = () => {
    setLoadError(null);
    return Promise.all([api.waysToSignIn(), api.signedInPlaces()])
      .then(([foundWays, foundPlaces]) => {
        setWays(foundWays);
        setPlaces(foundPlaces);
      })
      .catch(() => setLoadError(LOAD_FAILED));
  };
  useEffect(() => {
    void load();
    if (marker !== "confirm") return;
    api.pendingWay()
      .then(setPending)
      .catch(() => setNote(GONE));
  }, []);

  const current = ways?.find((way) => way.current) ?? null;
  // The account's own ways a step-up accepts; without that list, the way this session used, if
  // known. Never a way assumed (Google) for the reader.
  const currentMethod = methodOf(current?.provider);
  const stepUpTo: SignInMethod[] = stepUpWays && stepUpWays.length > 0
    ? stepUpWays : currentMethod ? [currentMethod] : [];

  /** A change refused because this session's sign-in is not fresh: say so, offer the step-up. */
  const failed = (reason: unknown, otherwise = CHANGE_FAILED) => {
    if (reason instanceof ApiError && reason.code === REAUTH_REQUIRED) setStepUp(true);
    else if (reason instanceof ApiError && reason.code === "last_identity") setProblem(LAST_WAY);
    else if (reason instanceof ApiError && reason.code === "confirm_elsewhere") {
      setNote(CONFIRM_ELSEWHERE);
      setStepUp(true);
    }
    else if (reason instanceof ApiError && reason.code === "confirm_newer_first") setProblem(NEWER_FIRST);
    else if (reason instanceof ApiError && reason.code === "link_expired") {
      setPending(null);
      setNote(GONE);
    } else setProblem(otherwise);
  };

  const run = async (change: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(true);
    setProblem(null);
    try {
      await change();
    } catch (reason) {
      failed(reason);
    } finally {
      setBusy(false);
    }
  };

  const confirm = () => run(async () => {
    await api.confirmWay();
    setPending(null);
    setNote(null);
    await load();
    headingRef.current?.focus();
  });
  const cancel = () => run(async () => {
    await api.cancelWay();
    setPending(null);
    headingRef.current?.focus();
  });
  const remove = (way: WayOfSigningIn) => run(async () => {
    setRemoving(null);
    const { this_session_ended } = await api.removeWay(way.id);
    // The way this session signed in with is gone, and this session with it.
    if (this_session_ended) window.location.assign("/");
    else await load();
  });
  const endPlace = (place: SignedInPlace) => run(async () => {
    await api.endSignedInPlace(place.id);
    setPlaces((found) => found?.filter((other) => other.id !== place.id) ?? null);
  });
  const signOutEverywhere = () => run(async () => {
    await api.signOutEverywhere();
    forgetPreviewMethods();
    window.location.assign("/");
  });
  const changeAutoLink = (on: boolean) => run(async () => {
    setAutoLink(await api.setAutoLink(on ? "on" : "off"));
  });
  // ADR 0052: "Yes, this was me" for a new way, from a device the reader already uses.
  const confirmNew = (way: WayOfSigningIn) => run(async () => {
    await api.confirmNewWay(way.id);
    await load();
  });
  // "This isn't my account", from the new way's own session: it leaves the account, and so
  // does this browser.
  const notMine = (way: WayOfSigningIn) => run(async () => {
    await api.notMine(way.id);
    window.location.assign("/");
  });
  const settled = !probation;

  return createPortal(
    <div className="fl-scrim" ref={rootRef} onPointerDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="fl-sheet ml-mem ml-account ml-ways" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <button ref={closeRef} type="button" className="fl-sheet-close" aria-label="Close" onClick={onClose}>
          <Icon name="close" size={18} />
        </button>
        <div className="ml-mem-body">
          <h2 id={titleId} ref={headingRef} tabIndex={-1}>Ways to sign in</h2>

          {pending && (
            <div className="ml-account-part ml-ways-confirm" role="group" aria-labelledby={`${titleId}-confirm`}>
              <p className="ml-account-who" id={`${titleId}-confirm`}>{confirmLine(pending)}</p>
              <div className="ml-pending-actions">
                <Button variant="secondary" disabled={busy} onClick={() => void cancel()}>Cancel</Button>
                <Button variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={() => void confirm()}>
                  Add {providerName(pending.new_identity.provider)}
                </Button>
              </div>
            </div>
          )}
          {note && <p className="ml-mem-quiet" role="status">{note}</p>}
          {stepUp && (
            <div className="ml-account-part" role="status">
              <p className="ml-mem-quiet">For your safety, this needs you to have signed in again just now.</p>
              {stepUpTo.map((method) => (
                <a key={method} className="ui-button ui-button--secondary" href={stepUpHref(method)}>
                  {stepUpTo.length > 1 ? `Sign in again with ${METHOD_NAMES[method]}` : "Sign in again"}
                </a>
              ))}
            </div>
          )}

          {loadError && <p className="fl-error" role="alert">{loadError}</p>}
          {ways === null && !loadError && <p className="ml-mem-quiet" role="status">Looking…</p>}
          {ways !== null && (
            <ul className="ml-ways-list">
              {ways.map((way) => (
                <li key={way.id} className="ml-ways-item">
                  <span className="ml-ways-what">
                    <strong>{providerName(way.provider)}</strong>
                    {way.email_hint && <> · {way.email_hint}</>}
                    {" · "}added {shortDay(way.linked_at)}
                    {way.current && <span className="ml-ways-here"> (you signed in with this here)</span>}
                    {way.new && <span className="ml-ways-here"> (new, not confirmed yet)</span>}
                    {settled && way.new && (
                      <span className="ml-ways-here">
                        {" "}{CONFIRM_ELSEWHERE}
                      </span>
                    )}
                  </span>
                  {settled && way.new && !way.current && (
                    <button
                      type="button"
                      className="ml-hc-link"
                      disabled={busy}
                      aria-label={`Yes, ${providerName(way.provider)} was me`}
                      onClick={() => void confirmNew(way)}
                    >
                      Yes, this was me
                    </button>
                  )}
                  {!settled && way.current && way.new
                    && (way.linked_via === "auto" || way.linked_via === "confirmed_code") && (
                    <button type="button" className="ml-hc-link" disabled={busy} onClick={() => void notMine(way)}>
                      This isn’t my account
                    </button>
                  )}
                  {settled && ways.length > 1 && (
                    <button
                      type="button"
                      className="ml-hc-link"
                      disabled={busy}
                      aria-label={`Remove ${providerName(way.provider)}${way.email_hint ? ` (${way.email_hint})` : ""}`}
                      onClick={() => setRemoving(way)}
                    >
                      Remove
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {removing && (
            <div className="ml-hc-confirm" role="group" aria-labelledby={`${titleId}-remove`}>
              <span id={`${titleId}-remove`}>
                Remove {providerName(removing.provider)}
                {removing.email_hint ? ` (${removing.email_hint})` : ""}? You won’t be able to sign in with it any
                more{removing.current
                  ? ", and you’ll be signed out here and wherever else you used it."
                  : ", and anywhere signed in with it will be signed out."}
              </span>
              <div className="ml-pending-actions">
                <Button variant="secondary" disabled={busy} onClick={() => setRemoving(null)}>Cancel</Button>
                <Button variant="danger" disabled={busy} onClick={() => void remove(removing)}>Remove</Button>
              </div>
            </div>
          )}


          {probation && (
            <p className="ml-mem-quiet" role="status">
              You signed in a new way. Until you confirm it from a device you already use
              {probation.until ? ` (or until ${shortDay(probation.until)})` : ""}, nothing here can be changed from this one.
            </p>
          )}

          {settled && methods.length > 0 && (
            <div className="ml-account-part">
              <p className="ml-mem-quiet">Add a way to sign in. You’ll sign in with it once, then confirm here.</p>
              <div className="ml-ways-add">
                {methods.map((method) => (
                  <a key={method} className="ui-button ui-button--secondary" href={addHref(method)}>
                    Add {METHOD_NAMES[method]}
                  </a>
                ))}
              </div>
            </div>
          )}

          {settled && autoLink?.offered && (
            <div className="ml-account-part">
              <label className="ml-account-understood" htmlFor={autoId}>
                <input
                  id={autoId}
                  type="checkbox"
                  checked={autoLink.effective === "on"}
                  disabled={busy}
                  onChange={(event) => void changeAutoLink(event.target.checked)}
                />
                <span>Connect new ways to sign in automatically when the email matches</span>
              </label>
            </div>
          )}

          {places !== null && places.length > 0 && (
            <div className="ml-account-part">
              <h3 className="ml-ways-subhead">Where you’re signed in</h3>
              <ul className="ml-ways-list">
                {places.map((place) => (
                  <li key={place.id} className="ml-ways-item">
                    <span className="ml-ways-what">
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
            </div>
          )}

          {problem && <p className="fl-error" role="alert">{problem}</p>}

          {settled && <div className="ml-account-part">
            {everywhere ? (
              <div className="ml-hc-confirm" role="group" aria-labelledby={everywhereId}>
                <span id={everywhereId}>
                  Sign out on every device, this one too? Your ways to sign in stay as they are.
                </span>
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
