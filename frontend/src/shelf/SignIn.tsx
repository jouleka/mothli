/** Hosted mode only: the welcome a reader sees before signing in, and again if they are signed
 * out while the app is open (a request answered 401). One button hands them to the sign-in
 * service, which offers its own ways in; Mothli never sees a password. Once the server opens more
 * than Google (SIGN_IN_METHODS, ADR 0050), Mothli draws its own button for each way, and each
 * goes straight to it. After signing in they come
 * back to the page they were on (`return_to`, a path inside this app only). Local mode has no
 * sign-in: the gate there renders the app untouched. */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, ApiError, type PlanEnding } from "../api";
import { PENDING_DELETION_EVENT, SIGNED_OUT_EVENT, type OfflineSession } from "../pwa/offline";
import { Button } from "../ui/Button";
import { Moth } from "../ui/Moth";
import { MothliMark } from "../ui/MothliMark";
import { noteMothliJoined } from "../ui/mothliStanding";
import { readerDay } from "../ui/readerDay";
import { AboutMothli, SiteFooter, useSite } from "../public/PublicPage";
import type { Site, SignInMethod } from "../public/site";
import { Landing } from "../public/landing/Landing";
import { forgetPaymentLink, paymentLinkTransaction } from "./paddle";
import { PaymentLink } from "./PaymentLink";
import { PlanSheet } from "./PlanSheet";
import { TakeACopy } from "./TakeACopy";
import { ACCOUNT_PLAN_LINES, planDay, waitingPlanLine } from "./YourPlan";
import { ProbationNotice } from "./ProbationNotice";
import { WaysOnArrival } from "./WaysOnArrival";
import { PendingSignIn, pendingMarker, type PendingMarker } from "./PendingSignIn";
import { WelcomeBack, type Linked } from "./WelcomeBack";
import { METHOD_NAMES } from "./waysWords";
import { methodRefusal, previewMethods, refusalLine, rememberPreviewMethods, type MethodRefusal } from "./signInMethods";
import "./shelf-redesign.css";
import "./account.css";

/** When the reader last left for the sign-in service, so a return that is still signed out says
 * so once instead of looking as if nothing happened. Never sent anywhere. */
const ATTEMPT_KEY = "mothli.sign-in-attempt";
const ATTEMPT_WINDOW_MS = 10 * 60_000;

function recentAttempt(): boolean {
  try {
    const at = Number(sessionStorage.getItem(ATTEMPT_KEY));
    return Number.isFinite(at) && at > 0 && Date.now() - at < ATTEMPT_WINDOW_MS;
  } catch {
    return false;
  }
}

function noteAttempt(): void {
  try {
    sessionStorage.setItem(ATTEMPT_KEY, String(Date.now()));
  } catch {
    /* optional */
  }
}

function forgetAttempt(): void {
  try {
    sessionStorage.removeItem(ATTEMPT_KEY);
  } catch {
    /* optional */
  }
}

/** The server's one marker for a return from the sign-in service that did not finish (it took
 * too long, or the service said no): `/?signin=again`. It never says why. */
const AGAIN_PARAM = "signin";
const AGAIN_VALUE = "again";

/** The kind line the welcome says then, with the sign-in button right below it. */
export const SIGN_IN_AGAIN_LINE =
  "Oops, I lost you on the way back from signing in. That can happen when it takes a while. Press sign in and we’ll go again.";

export function signInAgainMarked(search = window.location.search): boolean {
  return new URLSearchParams(search).getAll(AGAIN_PARAM).includes(AGAIN_VALUE);
}

/** The address without the marker, so a reload (or the way back after signing in) says nothing. */
function withoutMarker(search: string): string {
  const params = new URLSearchParams(search);
  if (!params.has(AGAIN_PARAM)) return search;
  params.delete(AGAIN_PARAM);
  params.delete("way");
  params.delete("on");
  const rest = params.toString();
  return rest ? `?${rest}` : "";
}

function forgetSignInAgain(): void {
  const search = withoutMarker(window.location.search);
  if (search === window.location.search) return;
  history.replaceState(history.state, "", `${window.location.pathname}${search}${window.location.hash}`);
}

/** Set when the reader has just asked to delete their account, so the welcome they land on
 * says it is done and names the day. Kept on this tab only; gone once they sign in again. */
const DELETED_KEY = "mothli.account-deleted";

export function noteAccountDeleted(eraseAfter: string): void {
  try {
    sessionStorage.setItem(DELETED_KEY, eraseAfter);
  } catch {
    /* optional */
  }
}

function deletedNote(): string | null {
  try {
    return sessionStorage.getItem(DELETED_KEY);
  } catch {
    return null;
  }
}

function forgetDeleted(): void {
  try {
    sessionStorage.removeItem(DELETED_KEY);
  } catch {
    /* optional */
  }
}

/** Set when "Keep my plan" on the waiting screen kept the account but not the plan, so the shelf
 * the reader lands on says so once: the plan's end as an ISO moment, or "" when it has none. */
const KEPT_WITHOUT_PLAN_KEY = "mothli.kept-without-plan";

/** The shelf's one calm line after that, with the day the plan still ends where it is known. */
export const keptWithoutPlan = (day: string | null) =>
  `Your account is back! I couldn’t keep your plan just now, so it still ${
    day ? `ends on ${day}` : "won’t renew"}. You can keep it from Your account in a little while.`;

function noteKeptWithoutPlan(ends: string | null): void {
  try {
    sessionStorage.setItem(KEPT_WITHOUT_PLAN_KEY, ends ?? "");
  } catch {
    /* optional: the shelf says nothing */
  }
}

/** The line, if there is one to say (read without forgetting it). */
export function keptWithoutPlanNote(): string | null {
  try {
    const ends = sessionStorage.getItem(KEPT_WITHOUT_PLAN_KEY);
    return ends === null ? null : keptWithoutPlan(ends ? planDay(ends) || null : null);
  } catch {
    return null;
  }
}

/** The line, once: read and forgotten. */
export function takeKeptWithoutPlan(): string | null {
  const said = keptWithoutPlanNote();
  try {
    sessionStorage.removeItem(KEPT_WITHOUT_PLAN_KEY);
  } catch {
    /* optional */
  }
  return said;
}

/** When an account will be erased, as a person would say it and as every plan screen writes a
 * day: "on Thursday 17 December" (with the year when it is not this year), in the reader's own
 * time zone like the plan's day beside it. The server's moment is the start of a UTC day and the
 * daily erasure runs after it; the day named is the one the last moment before it falls on where
 * the reader is, so the erasure never comes before the day they were told. */
export function erasureDay(eraseAfter: string, now = new Date(), timeZone?: string): string {
  const at = new Date(eraseAfter);
  if (Number.isNaN(at.getTime())) return "in 30 days";
  return `on ${readerDay(new Date(at.getTime() - 1), { weekday: true, now, timeZone })}`;
}

/** The sign-in service's door, asked to bring the reader back to `path` (this app's own path and
 * query only, as the server also insists; anything else comes back to the shelf). */
export function signInHref(
  path = `${window.location.pathname}${withoutMarker(window.location.search)}`,
  method?: SignInMethod,
): string {
  const safe = path.startsWith("/") && !path.startsWith("//") && !path.includes("\\") && path.length <= 1024
    ? path
    : "/";
  return `/api/auth/login?return_to=${encodeURIComponent(safe)}${method ? `&method=${method}` : ""}`;
}

/** Mothli's own button for each way of signing in (ADR 0050), in the screens' order. */
export const SIGN_IN_LABELS: Record<SignInMethod, string> = {
  apple: "Sign in with Apple",
  google: "Continue with Google",
  email: "Continue with email",
};

/** The ways of signing in to draw a button for, or null for today's one door: while Google alone
 * is open (or the server said nothing), the welcome is exactly as it was. */
export function ownDoors(site: Site | null): SignInMethod[] | null {
  const methods = site?.sign_in_methods;
  if (!methods || (methods.length === 1 && methods[0] === "google")) return null;
  return methods;
}

export function SignIn({ ended = false, paymentLink = null, again = false, refused = null, pending = null }: {
  ended?: boolean;
  paymentLink?: string | null;
  /** Back from the sign-in service without being signed in (the server's marker). */
  again?: boolean;
  /** ADR 0053: refused for its way of signing in (the server's marker), and why. */
  refused?: MethodRefusal | null;
  /** ADR 0054: a sign-in that did not go straight into an account (the server's marker). */
  pending?: PendingMarker | null;
}) {
  const [retried] = useState(recentAttempt);
  const [deleted] = useState(deletedNote);
  // A payment link's checkout (PaymentLink.tsx): signing in comes back to it until it is paid,
  // then to the shelf.
  const [returnLink, setReturnLink] = useState(paymentLink);
  const [offline, setOffline] = useState(() => typeof navigator !== "undefined" && !navigator.onLine);
  // The public pages' read (ADR 0045 step 8): who runs Mothli and the plan's prices, if known.
  const { site } = useSite();
  useEffect(() => {
    const update = () => setOffline(!navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  // The way in: on the welcome, and again beside the prices further down the front page.
  const back = paymentLink ? (returnLink ? `/?_ptxn=${returnLink}` : "/") : undefined;
  const opened = () => {
    noteAttempt();
    forgetDeleted();
  };
  const doors = ownDoors(site);
  // ADR 0053: ways kept for the readers who already use them, and this device's preview ways
  // (a preview account's own), each a quiet link under the door.
  const previews = previewMethods().filter((method) => !(doors ?? ["google"]).includes(method));
  const kept = (site?.sign_in_methods_existing ?? []).filter((method) => !previews.includes(method));
  const more = kept.length + previews.length > 0 ? (
    <p className="ml-welcome-more">
      <span>More ways to sign in:</span>{" "}
      {[...kept, ...previews].map((method, at) => (
        <span key={method}>
          {at > 0 && " · "}
          <a href={signInHref(back, method)} onClick={opened}>
            {METHOD_NAMES[method]}{previews.includes(method) ? " (Preview)" : ""}
          </a>
        </span>
      ))}
    </p>
  ) : null;
  const refusedNote = refused && !offline ? (
    <p className="ml-welcome-note" role="status">{refusalLine(refused, site?.operator?.contact_email ?? null)}</p>
  ) : pending && !offline ? <PendingSignIn marker={pending} /> : null;
  const door = doors ? (
    <div className="ml-welcome-doors">
      {doors.map((method) => (
        <a
          key={method}
          className="ui-button ui-button--primary ml-spread-cta ml-welcome-cta"
          href={signInHref(back, method)}
          aria-describedby="welcome-door"
          onClick={opened}
        >
          {SIGN_IN_LABELS[method]}
        </a>
      ))}
    </div>
  ) : (
    <a
      className="ui-button ui-button--primary ml-spread-cta ml-welcome-cta"
      href={signInHref(back)}
      aria-describedby="welcome-door"
      onClick={opened}
    >
      {ended ? "Sign in again" : "Sign in to start reading"}
    </a>
  );

  // A first-time visitor: the front page (public/landing). Everyone else, the plain welcome.
  if (!ended && !paymentLink && !deleted) {
    const notes = (
      <>
        {refusedNote}
        {again && !offline && (
          <p className="ml-welcome-note" role="status">{SIGN_IN_AGAIN_LINE}</p>
        )}
        {retried && !again && !refused && !offline && (
          <p className="ml-welcome-note" role="status">
            Hmm, that didn’t quite work. Let’s try once more.
          </p>
        )}
        {offline && (
          <p className="ml-welcome-note" role="status">
            You’re offline right now. Sign in once you’re back on the internet.
          </p>
        )}
      </>
    );
    return <Landing door={<>{door}{more}</>} notes={notes} site={site} />;
  }

  return (
    <div className="mothli-library ml-welcome">
      <header className="ml-top">
        <span className="ml-brand">
          <MothliMark className="ml-brand-mark" size={38} />
          <span>Mothli</span>
        </span>
      </header>
      <main className="ml-main">
        <section className="ml-spread" aria-labelledby="welcome-title">
          <div className="ml-page ml-page--left">
            <p className="m-kicker">{ended ? "Welcome back" : "Welcome"}</p>
            <h1 id="welcome-title" className="ml-spread-title">
              {ended ? "Let’s get you back to your page." : "Read with a friend in the margin."}
            </h1>
            <p className="ml-spread-lede">
              {ended
                ? "You’ve been signed out. Sign in again and I’ll take you straight back to where you were."
                : "Bring a book you love. Mothli reads along with you and only knows it as far as you’ve read, so it can never spoil what happens next."}
            </p>
            <div className="ml-spread-foot">
              {deleted && (
                <p className="ml-welcome-note" role="status">
                  Done. You’re signed out everywhere, and your account will be erased{" "}
                  {erasureDay(deleted)} unless you sign in again before then.
                </p>
              )}
              {!deleted && refusedNote}
              {again && !offline && !deleted && (
                <p className="ml-welcome-note" role="status">{SIGN_IN_AGAIN_LINE}</p>
              )}
              {retried && !again && !refused && !offline && !deleted && (
                <p className="ml-welcome-note" role="status">
                  Hmm, that didn’t quite work. Let’s try once more.
                </p>
              )}
              {offline && (
                <p className="ml-welcome-note" role="status">
                  You’re offline right now. Sign in once you’re back on the internet.
                </p>
              )}
              {paymentLink && <PaymentLink transaction={paymentLink} onPaid={() => setReturnLink(null)} />}
              {door}
              {more}
              <p id="welcome-door" className="ml-progress-where">
                You’ll sign in on a secure page of its own. Mothli never sees your password.
              </p>
            </div>
          </div>
          <div className="ml-page ml-page--right">
            <div className="ml-note ml-note--stacked">
              <Moth size={64} />
              <div className="m-hand ml-note-text ml-note-text--large">
                <p>Hi, I’m Mothli.</p>
                <p>Lost track of who someone is? Just ask me.</p>
                <p>I only know the pages you’ve read, so no spoilers. Promise.</p>
              </div>
            </div>
          </div>
        </section>
        {/* What Mothli is and what the plan costs, for a visitor (and Paddle's reviewers); not
            on the welcome-back, nor beside a payment link's checkout, nor on the goodbye after
            deleting an account. */}
        {!ended && !paymentLink && !deleted && <AboutMothli site={site} action={door} />}
      </main>
      <SiteFooter site={site} />
    </div>
  );
}

const KEEP_FAILED = "That didn’t work just now. Check your connection and try again.";

/** Hosted mode: a reader who asked to delete their account and signed in again within the 30
 * days. Nothing else of the app is open to them (the server refuses it too) until they choose,
 * except taking a copy of their data first. */
export function PendingDeletion({ eraseAfter }: { eraseAfter: string }) {
  const [working, setWorking] = useState<"keep" | "plan" | "leave" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // A plan that won't renew (asking to delete cancelled it at the period's end), and its day.
  // Nothing is said where the server manages no plans, or the read fails.
  const [ending, setEnding] = useState<PlanEnding | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);
  useEffect(() => {
    let stale = false;
    api.planEnding()
      .then((found) => { if (!stale) setEnding(found); })
      .catch(() => undefined);
    return () => { stale = true; };
  }, []);

  const again = () => window.location.assign(`${window.location.pathname}${window.location.search}`);
  const keep = async () => {
    setWorking("keep");
    setProblem(null);
    try {
      await api.keepAccount();
      // The app again, from the start, with everything as it was.
      again();
    } catch {
      setProblem(KEEP_FAILED);
      setWorking(null);
    }
  };
  // The account first (an ordinary one may change its plan), then the plan, as the account
  // sheet's "Keep my plan" does.
  const keepPlan = async () => {
    setWorking("plan");
    setProblem(null);
    try {
      await api.keepAccount();
    } catch {
      setProblem(KEEP_FAILED);
      setWorking(null);
      return;
    }
    try {
      await api.keepPlan();
    } catch (reason) {
      // A plan that ended meanwhile has nothing to keep. Otherwise the account is back but the
      // plan is not: this screen no longer says anything true, so the reader goes to the shelf,
      // which says so in one calm line (the plan can be kept from Your account).
      if (!(reason instanceof ApiError && reason.code === "no_plan")) {
        noteKeptWithoutPlan(ending?.ends ?? null);
        window.location.assign("/");
        return;
      }
    }
    again();
  };
  const leave = async () => {
    setWorking("leave");
    setProblem(null);
    try {
      await api.logout();
      window.location.assign("/");
    } catch {
      setProblem(KEEP_FAILED);
      setWorking(null);
    }
  };

  return (
    <div className="mothli-library ml-welcome">
      <header className="ml-top">
        <span className="ml-brand">
          <MothliMark className="ml-brand-mark" size={38} />
          <span>Mothli</span>
        </span>
      </header>
      <main className="ml-main">
        <section className="ml-spread" aria-labelledby="pending-title">
          <div className="ml-page ml-page--left">
            <p className="m-kicker">Your account</p>
            <h1 id="pending-title" className="ml-spread-title" ref={headingRef} tabIndex={-1}>
              Your account is set to be erased {erasureDay(eraseAfter)}.
            </h1>
            <p className="ml-spread-lede">
              You asked for it to be deleted. Until then, everything is still here: your books,
              your place in them, your conversations and what Mothli remembers. Keep your account
              and it all comes back, just as you left it.
            </p>
            {ending?.wont_renew && (
              <p className="ml-spread-lede">{waitingPlanLine(ending.ends ? planDay(ending.ends) : null)}</p>
            )}
            <div className="ml-spread-foot">
              {problem && <p className="fl-error" role="alert">{problem}</p>}
              <div className="ml-pending-actions">
                <Button
                  variant="primary"
                  disabled={working !== null}
                  aria-busy={working === "keep" || undefined}
                  onClick={() => void keep()}
                >
                  {working === "keep" ? "Keeping it…" : "Keep my account"}
                </Button>
                {ending?.wont_renew && (
                  <Button
                    variant="secondary"
                    disabled={working !== null}
                    aria-busy={working === "plan" || undefined}
                    onClick={() => void keepPlan()}
                  >
                    {working === "plan" ? ACCOUNT_PLAN_LINES.keeping : ACCOUNT_PLAN_LINES.keep}
                  </Button>
                )}
                <Button
                  variant="secondary"
                  disabled={working !== null}
                  aria-busy={working === "leave" || undefined}
                  onClick={() => void leave()}
                >
                  {working === "leave" ? "Signing out…" : "Sign out"}
                </Button>
              </div>
              <p className="ml-progress-where">
                If you sign out and don’t come back, it will all be erased for good on that day.
              </p>
              <TakeACopy what="Leaving anyway? Take everything that’s yours with you first, in one file. The books themselves aren’t in it." />
            </div>
          </div>
          <div className="ml-page ml-page--right">
            <div className="ml-note ml-note--stacked">
              <Moth size={64} />
              <div className="m-hand ml-note-text ml-note-text--large">
                <p>I’ve kept your shelf just as you left it.</p>
                <p>Stay or go, it’s your choice.</p>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

/** Hosted mode: the welcome while nobody is signed in, and as soon as any request says the
 * sign-in has ended; the choice to keep the account while it waits to be erased, from the
 * session or from any request that says so. Local mode (`session` undefined): the app, always,
 * and nothing listens. */
export function SignInGate({ session, children }: { session?: OfflineSession | null; children: ReactNode }) {
  const hosted = session !== undefined;
  const [ended, setEnded] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  // Mothli's payment-link page (`/?_ptxn=…`): read once, then taken out of the address before
  // Paddle.js can load. Signed in: the plan sheet opens that checkout. Signed out: PaymentLink.
  const [paymentLink, setPaymentLink] = useState(() => (hosted ? paymentLinkTransaction() : null));
  useEffect(() => {
    if (paymentLink) forgetPaymentLink();
  }, [paymentLink]);
  // The server's "sign in again" marker: read once, then taken out of the address so a reload
  // does not say it again. Said only to a reader who is still signed out.
  const [again] = useState(() => hosted && signInAgainMarked());
  const [refused] = useState(() => (hosted ? methodRefusal() : null));
  const [pendingSignIn] = useState(() => (hosted ? pendingMarker() : null));
  const [linkedMarker] = useState(() => hosted && new URLSearchParams(window.location.search).get("signin") === "linked");
  useEffect(() => {
    if (again || refused || pendingSignIn || linkedMarker) forgetSignInAgain();
  }, [again, refused, pendingSignIn, linkedMarker]);
  useEffect(() => {
    if (!hosted) return;
    const signedOut = () => setEnded(true);
    const waiting = (event: Event) => {
      const detail = (event as CustomEvent<unknown>).detail;
      if (typeof detail === "string") setPending(detail);
    };
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    window.addEventListener(PENDING_DELETION_EVENT, waiting);
    return () => {
      window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
      window.removeEventListener(PENDING_DELETION_EVENT, waiting);
    };
  }, [hosted]);
  useEffect(() => {
    if (session) {
      forgetAttempt();
      forgetDeleted();
      // ADR 0053: a preview account's preview ways, kept on this device for its sign-in screen.
      // Not from a session still waiting for "Welcome back": that account is not this
      // person's until they say so (ADR 0054).
      if (!session.erase_after && session.entry !== "pending") rememberPreviewMethods(session);
    }
  }, [session]);
  if (!hosted) return <>{children}</>;
  // ADR 0054: a session an automatic link made: "Welcome back" before anything of the account.
  if (session?.entry === "pending" && session.linked) return <WelcomeBack linked={session.linked as Linked} />;
  if (session === null)
    return <SignIn paymentLink={paymentLink} again={again} refused={refused} pending={pendingSignIn} />;
  if (ended) return <SignIn ended />;
  const eraseAfter = session.erase_after ?? pending;
  if (eraseAfter) return <PendingDeletion eraseAfter={eraseAfter} />;
  return (
    <>
      {children}
      {/* ADR 0051: only for an account with Ways to sign in; nothing with the defaults. */}
      <WaysOnArrival session={session} />
      {/* ADR 0052: only once the server refuses something on probation. */}
      <ProbationNotice />
      {paymentLink && (
        <PlanSheet
          transaction={paymentLink}
          email={session.user.email}
          // The chats, the cast and "Story so far" open again at once, without a reload, as
          // from the account sheet and the invitations.
          onJoined={() => noteMothliJoined()}
          onClose={() => setPaymentLink(null)}
        />
      )}
    </>
  );
}
