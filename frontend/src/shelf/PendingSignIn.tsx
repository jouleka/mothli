/** Hosted mode only (ADR 0054): what a sign-in that did not go straight into an account says,
 * after the server's return (`/?signin=…`).
 *
 * - `new`, `new-match`: "Create a new account" or "I already use Mothli" (wording 6 and 7).
 * - `confirm-email`: a fresh emailed code to the address first (wording 8).
 * - `deleting`: the account for that address waits to be erased (wording 9).
 *
 * The server holds the identity in this browser's own cookie; the page only asks what it is. */
import { useEffect, useState } from "react";
import { api } from "../api";
import { Button } from "../ui/Button";
import { METHOD_NAMES } from "./waysWords";
import type { SignInMethod } from "../public/site";

export type PendingMarker = { kind: "new" | "new-match" | "confirm-email" | "deleting"; on: string | null };

const KINDS = ["new", "new-match", "confirm-email", "deleting"] as const;

export function pendingMarker(search = window.location.search): PendingMarker | null {
  const params = new URLSearchParams(search);
  const kind = KINDS.find((value) => value === params.get("signin"));
  if (!kind) return null;
  const on = params.get("on");
  return { kind, on: on && /^\d{4}-\d{2}-\d{2}$/.test(on) ? on : null };
}

function nameOf(method: string | null | undefined): string {
  return (method && METHOD_NAMES[method as SignInMethod]) || "this way";
}

function proofOf(method: string | null | undefined): string {
  return method === "apple" ? "Apple ID" : method === "google" ? "Google account" : "way of signing in";
}

const FAILED = "I couldn’t do that just now. Check your connection and try again.";

export function PendingSignIn({ marker }: { marker: PendingMarker }) {
  const [held, setHeld] = useState<{ method: string | null; email_hint: string | null } | null>(null);
  const [already, setAlready] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (marker.kind === "deleting") return;
    api.pendingSignIn().then(setHeld).catch(() => setHeld(null));
  }, [marker.kind]);

  const run = async (change: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await change();
    } catch {
      setProblem(FAILED);
      setBusy(false);
    }
  };

  if (marker.kind === "deleting") {
    const day = marker.on
      ? new Date(`${marker.on}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short" })
      : null;
    return (
      <p className="ml-welcome-note" role="status">
        The Mothli account for this address is waiting to be deleted{day ? ` on ${day}` : ""}. To keep it, sign in
        the way you did before.
      </p>
    );
  }
  if (!held) return null;
  const name = nameOf(held.method);

  if (marker.kind === "confirm-email")
    return (
      <div className="ml-welcome-note ml-pending-sign-in" role="group" aria-label="Confirm your email">
        <p>To connect {name} to your Mothli account, enter the code we’ll email to {held.email_hint}.</p>
        {problem && <p className="fl-error" role="alert">{problem}</p>}
        <div className="ml-pending-actions">
          <Button variant="secondary" disabled={busy}
            onClick={() => void run(async () => { await api.cancelPendingSignIn(); window.location.assign("/"); })}>
            Not now
          </Button>
          <a className="ui-button ui-button--primary" href="/api/auth/login?confirm=1">Email me a code</a>
        </div>
      </div>
    );

  if (already)
    return (
      <p className="ml-welcome-note" role="status">
        Sign in the way you usually do. Then add {name} under Account › Ways to sign in.
      </p>
    );

  return (
    <div className="ml-welcome-note ml-pending-sign-in" role="group" aria-label="New to Mothli?">
      <p>
        {marker.kind === "new-match" && held.email_hint
          ? `There may already be a Mothli account for ${held.email_hint}.`
          : `This ${proofOf(held.method)} isn’t connected to a Mothli account yet.`}
      </p>
      {problem && <p className="fl-error" role="alert">{problem}</p>}
      <div className="ml-pending-actions">
        <Button variant="secondary" disabled={busy}
          onClick={() => void run(async () => { await api.cancelPendingSignIn(); setAlready(true); setBusy(false); })}>
          I already use Mothli
        </Button>
        <Button variant="primary" disabled={busy}
          onClick={() => void run(async () => { await api.createAccount(); window.location.assign("/"); })}>
          Create a new account
        </Button>
      </div>
    </div>
  );
}
