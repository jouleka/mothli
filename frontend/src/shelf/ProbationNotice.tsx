/** Hosted mode only (ADR 0052): what a reader is told when this session signed in through a new
 * way of signing in, still on probation, and the server refused something for that reason. One
 * line, until they close it; nothing at all for any other session. */
import { useEffect, useState } from "react";
import { NEW_SIGN_IN_METHOD_EVENT } from "../pwa/offline";
import { shortDay } from "./waysWords";
import "./account.css";

/** Wording 11: why it was refused, and, when the time-out applies, the day it may be tried again. */
export function probationLine(until: string | null, now = new Date()): string {
  const day = until ? shortDay(until, now) : "";
  return "For your safety, a new way of signing in can’t do this yet. Confirm it from a device you already use" +
    (day ? `, or try again on ${day}.` : ".");
}

export function ProbationNotice() {
  const [refused, setRefused] = useState<{ until: string | null } | null>(null);
  useEffect(() => {
    const told = (event: Event) => {
      const detail = (event as CustomEvent<unknown>).detail;
      setRefused({ until: typeof detail === "string" ? detail : null });
    };
    window.addEventListener(NEW_SIGN_IN_METHOD_EVENT, told);
    return () => window.removeEventListener(NEW_SIGN_IN_METHOD_EVENT, told);
  }, []);
  if (!refused) return null;
  return (
    <div className="ml-ways-notices" role="region" aria-label="A new way of signing in">
      <p className="ml-ways-notice" role="alert">
        <span>{probationLine(refused.until)}</span>
        <span className="ml-ways-notice-actions">
          <button type="button" className="ml-hc-link" onClick={() => setRefused(null)}>OK</button>
        </span>
      </p>
    </div>
  );
}
