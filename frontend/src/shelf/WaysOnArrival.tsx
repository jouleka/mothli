/** Hosted mode only, for an account with "Ways to sign in" (ADR 0051; nothing at all with the
 * server's defaults, whose session names none of this): what the reader is told on arrival.
 *
 * - The server's marker after adding a way (`/?ways=…`): the Ways to sign in sheet, with the
 *   confirmation or why not.
 * - Once, the question whether to connect new ways automatically (`auto_link.ask`), or the notice
 *   that they now are (`auto_link.notice`).
 * - Each change to how the account signs in (`notices`), on every device until the reader says
 *   they have seen it. */
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, REAUTH_REQUIRED, type AutoLink, type IdentityNotice } from "../api";
import type { OfflineSession } from "../pwa/offline";
import { keepTabFocusInside } from "../reader/focusTrap";
import { Button } from "../ui/Button";
import { WaysToSignIn } from "./WaysToSignIn";
import { addressHint, forgetWaysMarker, knownMethods, noticeLine, waysMarker, type WaysMarker } from "./waysWords";
import "./account.css";

const ANSWER_FAILED = "I couldn’t save that just now. Check your connection and try again.";
const REMOVED = "Removed, and signed out wherever it was used. If someone else may have signed in to your account, sign out everywhere too.";

function readAutoLink(value: unknown): AutoLink | null {
  const found = value as Partial<AutoLink> | null;
  if (!found || typeof found !== "object" || typeof found.offered !== "boolean") return null;
  if (found.effective !== "on" && found.effective !== "off") return null;
  return {
    state: found.state === "on" || found.state === "off" ? found.state : "unasked",
    effective: found.effective,
    offered: found.offered,
    ask: found.ask === true,
    notice: found.notice === true,
  };
}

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
  const methods = knownMethods(session.sign_in_methods);
  const [autoLink, setAutoLink] = useState(() => readAutoLink(session.auto_link));
  const [notices, setNotices] = useState(() => readNotices(session.notices));
  const [marker] = useState<WaysMarker | null>(() => (ways ? waysMarker() : null));
  const [open, setOpen] = useState(marker !== null);
  // How the sheet opens from a notice's answer (ADR 0052): a line to start with, or the step-up.
  const [opening, setOpening] = useState<{ note?: string; stepUp?: boolean } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (marker) forgetWaysMarker();
  }, [marker]);
  if (!ways) return null;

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
      // A "yes" needs a fresh sign-in, from a session other than the one that added the way:
      // the sheet offers signing in again (ADR 0052).
      if (reason instanceof ApiError && (reason.code === REAUTH_REQUIRED || reason.code === "confirm_elsewhere")) {
        setOpening({ stepUp: true });
        setOpen(true);
      } else setProblem(ANSWER_FAILED);
    }
  };
  // "No, remove it": the new way leaves the account and its sessions end; then the sheet, with
  // "Sign out everywhere" at hand. A removal needs a recent sign-in: the sheet offers one.
  const no = async (notice: IdentityNotice) => {
    setProblem(null);
    try {
      await api.removeWay(notice.identity_id as string);
      answered(notice);
      setOpening({ note: REMOVED });
      setOpen(true);
    } catch (reason) {
      if (reason instanceof ApiError && reason.code === REAUTH_REQUIRED) {
        setOpening({ stepUp: true });
        setOpen(true);
      } else setProblem(ANSWER_FAILED);
    }
  };

  return (
    <>
      {open && (
        <WaysToSignIn
          methods={methods}
          autoLink={autoLink}
          marker={opening ? null : marker}
          opening={opening?.note ?? null}
          needsStepUp={opening?.stepUp ?? false}
          probation={session.probation ?? null}
          stepUpWays={knownMethods(session.methods)}
          onClose={() => {
            setOpen(false);
            setOpening(null);
          }}
        />
      )}
      {!open && autoLink?.ask && (
        <AutoLinkQuestion email={session.user.email} onAnswered={setAutoLink} />
      )}
      {!open && !autoLink?.ask && (autoLink?.notice || notices.length > 0) && (
        <div className="ml-ways-notices" role="region" aria-label="About how you sign in">
          {autoLink?.notice && (
            <p className="ml-ways-notice">
              <span>
                We now connect a new way to sign in to your account when the email matches. You can turn
                this off in Ways to sign in.
              </span>
              <span className="ml-ways-notice-actions">
                <button type="button" className="ml-hc-link" onClick={() => setOpen(true)}>Ways to sign in</button>
                <button
                  type="button"
                  className="ml-hc-link"
                  onClick={() => {
                    setAutoLink({ ...autoLink, notice: false });
                    void api.autoLinkSeen().catch(() => undefined);
                  }}
                >
                  OK
                </button>
              </span>
            </p>
          )}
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
                  <button type="button" className="ml-hc-link" onClick={() => setOpen(true)}>Ways to sign in</button>
                  <button type="button" className="ml-hc-link" aria-label={`OK: ${noticeLine(notice)}`} onClick={() => seen(notice)}>
                    OK
                  </button>
                </span>
              )}
            </p>
          ))}
          {problem && <p className="fl-error" role="alert">{problem}</p>}
        </div>
      )}
    </>
  );
}

/** Asked once: connect new ways automatically? "Not now" is no, and can be changed later. */
function AutoLinkQuestion({ email, onAnswered }: { email?: string; onAnswered: (value: AutoLink) => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const textId = useId();
  const firstRef = useRef<HTMLButtonElement>(null);
  const hint = addressHint(email);

  useEffect(() => {
    const siblings = Array.from(document.body.children)
      .filter((element) => element !== rootRef.current)
      .map((element) => ({ element: element as HTMLElement, inert: (element as HTMLElement).inert }));
    for (const { element } of siblings) element.inert = true;
    firstRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => keepTabFocusInside(rootRef.current, event);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      for (const { element, inert } of siblings) element.inert = inert;
    };
  }, []);

  const answer = async (state: "on" | "off") => {
    setBusy(true);
    setProblem(null);
    try {
      onAnswered(await api.setAutoLink(state));
    } catch {
      setProblem(ANSWER_FAILED);
      setBusy(false);
    }
  };

  return createPortal(
    <div className="fl-scrim" ref={rootRef}>
      <div className="fl-sheet ml-mem ml-account" role="alertdialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={textId}>
        <div className="ml-mem-body">
          <h2 id={titleId}>Connect new ways to sign in automatically?</h2>
          <p className="ml-account-who" id={textId}>
            If you sign in with Apple or an emailed code using {hint ?? "your email address"}, we’ll put you
            straight into this account. Anyone who can read that inbox could then sign in. You can change this
            any time in Ways to sign in.
          </p>
          {problem && <p className="fl-error" role="alert">{problem}</p>}
          <div className="ml-pending-actions">
            <Button ref={firstRef} variant="secondary" disabled={busy} onClick={() => void answer("off")}>Not now</Button>
            <Button variant="primary" disabled={busy} onClick={() => void answer("on")}>Turn on</Button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
