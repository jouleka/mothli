/** Hosted mode only, for an account whose session names its ways of signing in (ADR 0051; nothing
 * at all with the server's defaults): what the reader is told on arrival.
 *
 * - The server's marker `/?ways=open` (back from signing in again for a notice's answer): the
 *   "Where you're signed in" sheet. Any other value of the marker is only taken out of the address.
 * - Each change to how the account signs in (`notices`), on every device until the reader says
 *   they have seen it.
 *
 * Never the question whether to connect new ways automatically, nor the notice that they now are,
 * even where an older server's session still says to (`auto_link.ask` / `auto_link.notice`):
 * the same email is the same account, and there is no setting to change. */
import { useEffect, useState } from "react";
import { api, ApiError, REAUTH_REQUIRED, type IdentityNotice } from "../api";
import type { OfflineSession } from "../pwa/offline";
import { WHERE_SIGNED_IN, WhereSignedIn } from "./WhereSignedIn";
import { forgetWaysMarker, knownMethods, METHOD_NAMES, noticeLine, stepUpHref, waysMarker } from "./waysWords";
import "./account.css";

const ANSWER_FAILED = "I couldn’t save that just now. Check your connection and try again.";
const REMOVED = "Removed, and signed out wherever it was used. If someone else may have signed in to your account, sign out everywhere too.";

function readNotices(value: unknown): IdentityNotice[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is IdentityNotice =>
    item && typeof item === "object" && typeof item.id === "string" && typeof item.kind === "string"
      && typeof item.at === "string");
}

/** Whether the session says this account has Ways to sign in at all. */
export function hasWays(session: OfflineSession | null | undefined): boolean {
  return Array.isArray(session?.sign_in_methods);
}

export function WaysOnArrival({ session }: { session: OfflineSession }) {
  const ways = hasWays(session);
  const [notices, setNotices] = useState(() => readNotices(session.notices));
  const [marker] = useState(() => (ways ? waysMarker() : null));
  const [open, setOpen] = useState(marker === "open");
  // After "No, remove it": a line for the sheet to open with.
  const [opening, setOpening] = useState<string | null>(null);
  // An answer the server takes only after a fresh sign-in (ADR 0052): offered here.
  const [stepUp, setStepUp] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (ways) forgetWaysMarker();
  }, [ways]);
  if (!ways) return null;

  const stepUpTo = knownMethods(session.methods);
  const needsStepUp = (reason: unknown) =>
    reason instanceof ApiError && (reason.code === REAUTH_REQUIRED || reason.code === "confirm_elsewhere");

  const seen = (notice: IdentityNotice) => {
    setNotices((found) => found.filter((other) => other.id !== notice.id));
    void api.acknowledgeNotice(notice.id).catch(() => undefined);
  };
  const answered = (notice: IdentityNotice) =>
    setNotices((found) => found.filter((other) => other.identity_id !== notice.identity_id));
  // "Yes, this was me" (ADR 0052): the new way is confirmed and leaves probation.
  const yes = async (notice: IdentityNotice) => {
    setProblem(null);
    try {
      await api.confirmNewWay(notice.identity_id as string);
      answered(notice);
    } catch (reason) {
      if (needsStepUp(reason)) setStepUp(true);
      else setProblem(ANSWER_FAILED);
    }
  };
  // "No, remove it": the new way leaves the account and its sessions end; then the sheet, with
  // "Sign out everywhere" at hand.
  const no = async (notice: IdentityNotice) => {
    setProblem(null);
    try {
      await api.removeWay(notice.identity_id as string);
      answered(notice);
      setOpening(REMOVED);
      setOpen(true);
    } catch (reason) {
      if (needsStepUp(reason)) setStepUp(true);
      else setProblem(ANSWER_FAILED);
    }
  };

  return (
    <>
      {open && (
        <WhereSignedIn
          opening={opening}
          probation={session.probation ?? null}
          onClose={() => {
            setOpen(false);
            setOpening(null);
          }}
        />
      )}
      {!open && notices.length > 0 && (
        <div className="ml-ways-notices" role="region" aria-label="About how you sign in">
          {notices.map((notice) => (
            <p key={notice.id} className="ml-ways-notice">
              <span>{noticeLine(notice)}</span>
              {notice.answer && notice.identity_id ? (
                <span className="ml-ways-notice-actions">
                  <button type="button" className="ml-hc-link" onClick={() => void yes(notice)}>Yes, this was me</button>
                  <button type="button" className="ml-hc-link" onClick={() => void no(notice)}>No, remove it</button>
                </span>
              ) : (
                <span className="ml-ways-notice-actions">
                  <button type="button" className="ml-hc-link" onClick={() => setOpen(true)}>{WHERE_SIGNED_IN}</button>
                  <button type="button" className="ml-hc-link" aria-label={`OK: ${noticeLine(notice)}`} onClick={() => seen(notice)}>
                    OK
                  </button>
                </span>
              )}
            </p>
          ))}
          {stepUp && (
            <p className="ml-ways-notice" role="status">
              <span>For your safety, this needs you to have signed in again just now.</span>
              <span className="ml-ways-notice-actions">
                {/* The account's own ways; without that list, the server's choice. Never a way
                    assumed for the reader. */}
                {(stepUpTo.length > 0 ? stepUpTo : [null]).map((method) => (
                  <a key={method ?? "any"} className="ml-hc-link" href={stepUpHref(method)}>
                    {method && stepUpTo.length > 1 ? `Sign in again with ${METHOD_NAMES[method]}` : "Sign in again"}
                  </a>
                ))}
              </span>
            </p>
          )}
          {problem && <p className="fl-error" role="alert">{problem}</p>}
        </div>
      )}
    </>
  );
}
