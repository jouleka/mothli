/** Hosted mode only (ADR 0054): before anything of an account is shown to a session that an
 * automatic link made. "Welcome back" says what the account is (the address it matched, when it
 * was started, its books and conversations, its other ways and devices) and asks whether it is
 * this person's; the default focus is "This isn't my account". After that answer it offers a new
 * account of their own, through the ordinary create path. Nothing of the account is loaded until
 * "Yes, that's mine". */
import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api";
import { Button } from "../ui/Button";
import { MothliMark } from "../ui/MothliMark";
import { createThenEnter } from "./createAccount";
import { METHOD_NAMES } from "./waysWords";
import type { SignInMethod } from "../public/site";
import "./account.css";
import "./shelf-redesign.css";

export type Linked = {
  identity_id: string;
  method: string | null;
  email_hint: string | null;
  account_created_at: string | null;
  books: number | null;
  conversations: number | null;
  other_methods: string[];
  devices: number;
};

const FAILED = "I couldn’t do that just now. Check your connection and try again.";

function nameOf(method: string | null | undefined): string {
  return (method && METHOD_NAMES[method as SignInMethod]) || "this way";
}

function list(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** Wording 4. */
export function welcomeLine(linked: Linked): string {
  const parts: string[] = [];
  parts.push(`This Mothli account uses ${linked.email_hint ?? "this email address"}.`);
  const started = linked.account_created_at
    ? new Date(linked.account_created_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })
    : null;
  const has = linked.books !== null && linked.conversations !== null
    ? ` and has ${plural(linked.books, "book", "books")} and ${plural(linked.conversations, "conversation", "conversations")}`
    : "";
  if (started) parts.push(`It was started on ${started}${has}.`);
  const others = linked.other_methods.map((method) => nameOf(method));
  // The device count is always said (it is one of the things that tell a pre-registered
  // account from the reader's own), beside the other ways when there are any.
  if (others.length > 0)
    parts.push(`It also signs in with ${list(others)}, on ${plural(linked.devices, "device", "devices")}.`);
  else parts.push(`It is signed in on ${plural(linked.devices, "device", "devices")}.`);
  parts.push("Is this your account?");
  return parts.join(" ");
}

export function WelcomeBack({ linked }: { linked: Linked }) {
  const [step, setStep] = useState<"ask" | "disowned">("ask");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const notMineRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  useEffect(() => {
    notMineRef.current?.focus();
  }, [step]);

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
  const mine = () => run(async () => {
    await api.acceptEntry();
    window.location.assign("/");
  });
  const notMine = () => run(async () => {
    await api.notMine(linked.identity_id);
    // Nothing of that account was ever stored here (a session waiting for "Welcome back" keeps
    // no preview ways), so any preview ways this browser holds are its own reader's: kept.
    setStep("disowned");
    setBusy(false);
  });
  const create = () => run(createThenEnter);
  const cancel = () => run(async () => {
    await api.cancelPendingSignIn();
    window.location.assign("/");
  });

  return (
    <div className="mothli-library ml-welcome">
      <header className="ml-top">
        <span className="ml-brand">
          <MothliMark className="ml-brand-mark" size={38} />
          <span>Mothli</span>
        </span>
      </header>
      <main className="ml-main">
        <section className="ml-spread" aria-labelledby={titleId}>
          <div className="ml-page ml-page--left">
            {step === "ask" ? (
              <>
                <p className="m-kicker">Welcome back</p>
                <h1 id={titleId} className="ml-spread-title">Is this your account?</h1>
                <p className="ml-spread-lede">{welcomeLine(linked)}</p>
                {problem && <p className="fl-error" role="alert">{problem}</p>}
                <div className="ml-pending-actions">
                  <Button ref={notMineRef} variant="secondary" disabled={busy} onClick={() => void notMine()}>
                    This isn’t my account
                  </Button>
                  <Button variant="primary" disabled={busy} onClick={() => void mine()}>
                    Yes, that’s mine
                  </Button>
                </div>
              </>
            ) : (
              <>
                <h1 id={titleId} className="ml-spread-title">Disconnected</h1>
                <p className="ml-spread-lede">
                  We’ve disconnected {nameOf(linked.method)} from that account and told its owner. Would you
                  like a new Mothli account?
                </p>
                {problem && <p className="fl-error" role="alert">{problem}</p>}
                <div className="ml-pending-actions">
                  <Button ref={notMineRef} variant="secondary" disabled={busy} onClick={() => void cancel()}>
                    Cancel
                  </Button>
                  <Button variant="primary" disabled={busy} onClick={() => void create()}>
                    Create a new account
                  </Button>
                </div>
              </>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
