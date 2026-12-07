/** Hosted mode: the plan part of the account sheet (ADR 0045 section 6), from the server's
 * `GET /api/billing/plan`. Where the reader stands, in a line, and what they can do about it:
 * "See the plan" (the plan sheet), "Update payment details" (Paddle's customer portal in a new
 * tab; the link is never kept), "Cancel my plan" with one confirmation, and "Keep my plan". The
 * cancel button is never hidden behind anything. A server that cannot open a checkout, or cannot
 * manage plans, shows the line and no button that would lead nowhere. A plan bought in the Mothli
 * app from Apple or Google (the server's optional `sources`) is said in the same words, with where
 * to change or cancel it in that store, and no button: the web neither manages nor sells it. The
 * same while a store still retries the payment of a plan set to renew: the plan has ended, the
 * store will try again, where to fix the payment, and no "See the plan". No amount, no count. */
import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { api, ApiError, type Plan, type PlanSource } from "../api";
import { Button } from "../ui/Button";
import { readerDay } from "../ui/readerDay";
import "./home-chat.css";
import "./account.css";

export const ACCOUNT_PLAN_LINES = {
  loading: "Looking up your plan…",
  failed: "I couldn’t look up your plan just now. Try again in a moment.",
  new: "Talking with Mothli comes with the plan, whenever you’d like to start. Your books stay free, always.",
  endedPlan: "Your plan has ended. Your books stay free, always.",
  onPlan: "You’re on the plan.",
  retrying: "Your last payment didn’t go through. Paddle will try again, or you can update your card here.",
  wontRenew: "Your plan won’t renew.",
  gift: "Mothli is on the house for you. Enjoy!",
  giftAndPlan:
    "Your own plan is still renewing too, so you’ll keep being charged for it. You can cancel it here whenever you like.",
  seePlan: "See the plan",
  update: "Update payment details",
  opening: "Opening…",
  openPortal: "Open your payment details",
  cancel: "Cancel my plan",
  cancelling: "Cancelling…",
  keep: "Keep my plan",
  keeping: "One moment…",
  confirmNoDate: "Cancel your plan? You won’t be charged again. Your books stay yours, always.",
  failedAction: "I couldn’t do that just now. Check your connection and try again.",
} as const;
/** A gift with an end: the last day it lasts, in the reader's own zone. */
export const giftUntil = (day: string) => `Mothli is on the house for you until ${day}. Enjoy!`;
export const renews = (kind: "monthly" | "yearly", day: string | null) =>
  day ? `You’re on the ${kind} plan. It renews on ${day}.` : `You’re on the ${kind} plan.`;
export const planEnds = (day: string) => `Your plan ends on ${day}.`;
export const confirmCancel = (day: string) =>
  `Cancel your plan? I’ll stay with you until ${day}, and you won’t be charged again. Your books stay yours, always.`;
/** Deleting the account while paying (ADR 0045 step 7). Asking to delete cancels the plan at
 * the end of what was paid for; the reader is signed out at once, so Mothli is theirs again only
 * if they come back within the 30 days, and then until the day paid for. `eraseBy` is when the
 * account would be erased: the day said is whichever comes first, truthfully. */
export const DELETING_PLAN = "Your plan won’t renew, so you won’t be charged again.";
export function deletingPlanLine(plan: Plan, now = new Date()): string {
  if (plan.plan === "gift" || !plan.next_date) return DELETING_PLAN;
  const paidUntil = new Date(plan.next_date);
  const day = planDay(plan.next_date, now);
  if (Number.isNaN(paidUntil.getTime()) || !day) return DELETING_PLAN;
  const eraseBy = now.getTime() + 30 * 24 * 60 * 60 * 1000;
  return paidUntil.getTime() <= eraseBy
    ? `${DELETING_PLAN} Change your mind before ${day} and Mothli is still yours until then.`
    : `${DELETING_PLAN} Change your mind within the 30 days and Mothli is still yours until ${day}.`;
}
/** The waiting screen: section 11's words, and the day the plan is paid for until. */
export const waitingPlanLine = (day: string | null) =>
  day ? `${ACCOUNT_PLAN_LINES.wontRenew} It’s paid for until ${day}.` : ACCOUNT_PLAN_LINES.wontRenew;

/** A plan bought in the Mothli app, from Apple or from Google Play: it is changed and cancelled
 * there, never here, and the web sells no second one while it lasts. */
export type StorePlan = {
  store: "apple" | "google";
  plan: "monthly" | "yearly" | null;
  renews: boolean;
  next_date: string | null;
  retrying: boolean;
  /** False for a plan the store lists only because it still retries a payment after the paid
   * time and its grace ran out: it pays for nothing and the reader is not on the plan through
   * it. True for every other. Whether the web may sell them a plan: `storeHolds`. */
  pays: boolean;
};
/** Whether a store's plan keeps the web from selling one: a plan that pays, and one that pays for
 * nothing while the store still retries its payment and it is set to renew (the store may yet
 * charge for it, so the reader fixes the payment there). Once it no longer renews, the web sells
 * again, as after any ended plan. The server refuses the checkout by the same rule. */
export function storeHolds(store: StorePlan | null | undefined): boolean {
  return !!store && (store.pays || (store.retrying && store.renews));
}
export const STORE_LINES = {
  apple: {
    retrying: "Your last payment didn’t go through. Apple will try again.",
    manage:
      "You subscribed in the Mothli app on your iPhone or iPad. To change or cancel your plan, open your App Store subscriptions.",
    fix: "You subscribed in the Mothli app on your iPhone or iPad. To fix the payment, open your App Store subscriptions.",
    already: "Good news: you’re already on the plan through the App Store! There’s nothing more to do.",
  },
  google: {
    retrying: "Your last payment didn’t go through. Google Play will try again.",
    manage:
      "You subscribed in the Mothli app on your Android device. To change or cancel, open Google Play subscriptions.",
    fix: "You subscribed in the Mothli app on your Android device. To fix the payment, open Google Play subscriptions.",
    already: "Good news: you’re already on the plan through Google Play! There’s nothing more to do.",
  },
} as const;
/** Where each store's own subscriptions page is, written out as the address on the web. */
export const STORE_SUBSCRIPTIONS = {
  apple: "https://apps.apple.com/account/subscriptions",
  google: "https://play.google.com/store/account/subscriptions",
} as const;
/** Deleting the account with a plan from a store: Mothli cannot cancel it, so the reader is told
 * where to (`STORE_SUBSCRIPTIONS`, shown after the line), or that it already won't renew. */
export const STORE_DELETING = {
  apple: {
    renews: "Your plan is with Apple, so deleting your account doesn’t cancel it. It keeps renewing until you cancel it in your App Store subscriptions:",
    ends: "Your plan is with Apple and won’t renew, so you won’t be charged again.",
  },
  google: {
    renews: "Your plan is with Google Play, so deleting your account doesn’t cancel it. It keeps renewing until you cancel it in your Google Play subscriptions:",
    ends: "Your plan is with Google Play and won’t renew, so you won’t be charged again.",
  },
} as const;

/** Whether a store's plan still runs, by its own fields: a payment being tried again, a day paid
 * for that has not come yet, or, with no day said, a plan that renews. */
function stillRuns(source: Pick<PlanSource, "renews" | "next_date" | "retrying">, now: Date): boolean {
  if (source.retrying === true) return true;
  const until = typeof source.next_date === "string" ? new Date(source.next_date).getTime() : Number.NaN;
  return Number.isNaN(until) ? source.renews === true : until > now.getTime();
}

/** The reader's plan from Apple or Google, from the server's optional `sources`: the store that
 * pays (`paid_by`), or, where someone else pays (Paddle, a gift) or the server does not say, a
 * store's plan that still runs by its own fields. A store's plan that has lapsed is never the
 * reader's plan: a Paddle payer keeps Paddle's lines alone. From `paid_by` alone where it names a
 * store without a source; null where the server says neither, as every server did before the apps
 * sold the plan. */
export function storePlan(found: Pick<Plan, "paid_by" | "sources"> | null | undefined, now = new Date()): StorePlan | null {
  if (!found || typeof found !== "object") return null;
  const isStore = (provider: unknown): provider is "apple" | "google" => provider === "apple" || provider === "google";
  const stores = (Array.isArray(found.sources) ? found.sources : [])
    .filter((source) => source && typeof source === "object" && isStore(source.provider));
  const source = stores.find((one) => one.provider === found.paid_by)
    ?? (isStore(found.paid_by) ? undefined : stores.find((one) => stillRuns(one, now)));
  if (source && isStore(source.provider))
    return {
      store: source.provider,
      plan: source.plan === "monthly" || source.plan === "yearly" ? source.plan : null,
      renews: source.renews !== false,
      next_date: typeof source.next_date === "string" ? source.next_date : null,
      retrying: source.retrying === true,
      // The store the server names as paying pays; so does any with a day it is paid until.
      pays: source.provider === found.paid_by || !(source.retrying === true && typeof source.next_date !== "string"),
    };
  return isStore(found.paid_by)
    ? { store: found.paid_by, plan: null, renews: true, next_date: null, retrying: false, pays: true }
    : null;
}

/** Where a reader paying a store stands, in "Your plan"'s own words, and where to manage it:
 * or, for a plan that pays for nothing while the store still retries a payment it will take
 * (`storeHolds`), where to fix that payment. */
export function storeLines(store: StorePlan, now = new Date()): string[] {
  const day = store.next_date ? planDay(store.next_date, now) || null : null;
  const where = STORE_LINES[store.store];
  const line = store.retrying ? where.retrying
    : !store.renews ? (day ? planEnds(day) : ACCOUNT_PLAN_LINES.wontRenew)
    : store.plan ? renews(store.plan, day)
    : ACCOUNT_PLAN_LINES.onPlan;
  return [line, !store.pays && storeHolds(store) ? where.fix : where.manage];
}

/** For a reader the web sells no plan because a store still retries theirs (`storeHolds`, and the
 * plan pays for nothing): that the plan has ended, unless something else pays for Mothli, then
 * the store's own lines. The plan sheet's words, as "Your plan" says them. */
export function heldLines(plan: Pick<Plan, "state">, store: StorePlan, now = new Date()): string[] {
  return [...(plan.state === "paying" ? [] : [ACCOUNT_PLAN_LINES.endedPlan]), ...storeLines(store, now)];
}

/** The deletion line for a plan from a store, with the store's own page as a plain address. */
export function StoreDeletingLine({ store }: { store: StorePlan }) {
  if (!store.renews) return <>{STORE_DELETING[store.store].ends}</>;
  const address = STORE_SUBSCRIPTIONS[store.store];
  return (
    <>
      {STORE_DELETING[store.store].renews}{" "}
      <a className="ml-store-address" href={address} target="_blank" rel="noopener noreferrer">{address}</a>
    </>
  );
}

/** The server's own refusals of a change, each with a kind line; nothing on screen changes. */
export const PLAN_REFUSED: Record<string, string> = {
  try_again_soon: "Your plan is renewing right now. Please try again in a few minutes.",
  paddle_unavailable: "I can’t reach our payment service just now, so nothing has changed. Please try again in a minute.",
};

/** A day in the reader's own time zone, written as on every plan screen: "3 December" (the year
 * only when it is not this one). See ../ui/readerDay.ts. */
export function planDay(iso: string, now = new Date(), timeZone?: string): string {
  return readerDay(iso, { now, timeZone });
}

function refusal(reason: unknown): string {
  return (reason instanceof ApiError && reason.code && PLAN_REFUSED[reason.code]) || ACCOUNT_PLAN_LINES.failedAction;
}

export function YourPlan({
  plan,
  onPlan,
  onSeePlan,
  seePlanRef,
}: {
  plan: Plan | "loading" | "failed";
  onPlan: (plan: Plan) => void;
  onSeePlan: () => void;
  seePlanRef: RefObject<HTMLButtonElement>;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState<"cancel" | "keep" | "portal" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Only where the browser would not open a tab: the link, until it is followed.
  const [portalLink, setPortalLink] = useState<string | null>(null);
  const questionRef = useRef<HTMLParagraphElement>(null);
  const lineRef = useRef<HTMLParagraphElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const focusNext = useRef<(() => void) | null>(null);
  useEffect(() => {
    const move = focusNext.current;
    focusNext.current = null;
    move?.();
  });
  const questionId = useId();

  if (plan === "loading" || plan === "failed")
    return (
      <div className="ml-account-part ml-account-plan">
        <p className="ml-mem-quiet" role="status">
          {plan === "loading" ? ACCOUNT_PLAN_LINES.loading : ACCOUNT_PLAN_LINES.failed}
        </p>
      </div>
    );

  const day = plan.next_date ? planDay(plan.next_date) : null;
  const gift = plan.plan === "gift";
  const own = plan.subscribed && plan.manage;
  // A plan from Apple or Google is managed in the store; the web never offers a second one
  // while it pays, nor while the store still retries the payment of one set to renew. One whose
  // payment the store only retries pays for nothing: the reader is told where they stand first,
  // then about the payment, and may join here once that plan no longer renews.
  const store = storePlan(plan);
  const freemius = plan.sources?.find((source) => source.provider === "freemius");
  const canJoin = (plan.checkout !== null || plan.freemius_checkout) && !plan.subscribed && plan.state !== "paying" && !storeHolds(store);

  const lines: string[] = [];
  if (store && !gift && !plan.subscribed) {
    if (!store.pays && plan.state !== "paying")
      lines.push(plan.state === "ended" ? ACCOUNT_PLAN_LINES.endedPlan : ACCOUNT_PLAN_LINES.new);
    lines.push(...storeLines(store));
  } else if (plan.state === "new") lines.push(ACCOUNT_PLAN_LINES.new);
  else if (plan.state === "ended") lines.push(ACCOUNT_PLAN_LINES.endedPlan);
  else if (gift) {
    // The plan's next_date is the gift's last moment while it lasts (none for a gift for good).
    lines.push(day ? giftUntil(day) : ACCOUNT_PLAN_LINES.gift);
    if (plan.subscribed)
      lines.push(plan.payment_retrying ? ACCOUNT_PLAN_LINES.retrying
        : plan.cancel_scheduled ? ACCOUNT_PLAN_LINES.wontRenew : ACCOUNT_PLAN_LINES.giftAndPlan);
  } else if (freemius && !freemius.renews && plan.paid_by === "freemius") {
    lines.push(day ? planEnds(day) : ACCOUNT_PLAN_LINES.wontRenew);
  } else if (plan.payment_retrying) lines.push(ACCOUNT_PLAN_LINES.retrying);
  else if (plan.cancel_scheduled) lines.push(day ? planEnds(day) : ACCOUNT_PLAN_LINES.wontRenew);
  else lines.push(plan.plan === "monthly" || plan.plan === "yearly" ? renews(plan.plan, day) : ACCOUNT_PLAN_LINES.onPlan);
  // Under a gift, or beside a plan of Paddle's: the store's plan too, and where to manage it.
  if (store && (gift || plan.subscribed)) lines.push(...storeLines(store));

  if (freemius?.retrying) lines.push("Your last payment is being retried. Check your billing details at Freemius.");

  const change = async (cancel: boolean) => {
    setBusy(cancel ? "cancel" : "keep");
    setProblem(null);
    try {
      const now = cancel ? await api.cancelPlan() : await api.keepPlan();
      setConfirming(false);
      focusNext.current = () => lineRef.current?.focus();
      onPlan(now);
    } catch (reason) {
      setProblem(refusal(reason));
    } finally {
      setBusy(null);
    }
  };

  const portal = async () => {
    setBusy("portal");
    setProblem(null);
    setPortalLink(null);
    // Opened now, while the tap still counts, so the browser does not block it; pointed at
    // Paddle once the server answers. The link is never kept.
    const tab = window.open("", "_blank");
    if (tab) tab.opener = null;
    try {
      const { url } = await api.planPortal();
      if (tab) tab.location.href = url;
      else setPortalLink(url);
    } catch (reason) {
      tab?.close();
      setProblem(refusal(reason));
    } finally {
      setBusy(null);
    }
  };

  const ask = () => {
    setProblem(null);
    setConfirming(true);
    focusNext.current = () => questionRef.current?.focus();
  };
  const back = () => {
    setProblem(null);
    setConfirming(false);
    focusNext.current = () => cancelRef.current?.focus();
  };

  return (
    <div className="ml-account-part ml-account-plan">
      {confirming ? (
        <>
          <p className="ml-account-who" id={questionId} ref={questionRef} tabIndex={-1}>
            {day && !gift ? confirmCancel(day) : ACCOUNT_PLAN_LINES.confirmNoDate}
          </p>
          {problem && <p className="fl-error" role="alert">{problem}</p>}
          <div className="ml-pending-actions" role="group" aria-labelledby={questionId}>
            <Button variant="secondary" disabled={busy !== null} onClick={back}>
              {ACCOUNT_PLAN_LINES.keep}
            </Button>
            <Button
              variant="danger"
              disabled={busy !== null}
              aria-busy={busy === "cancel" || undefined}
              onClick={() => void change(true)}
            >
              {busy === "cancel" ? ACCOUNT_PLAN_LINES.cancelling : ACCOUNT_PLAN_LINES.cancel}
            </Button>
          </div>
        </>
      ) : (
        <>
          {lines.map((line, at) => (
            <p key={`${at}:${line}`} className="ml-account-who" ref={at === 0 ? lineRef : undefined} tabIndex={at === 0 ? -1 : undefined}>
              {line}
            </p>
          ))}
          {problem && <p className="fl-error" role="alert">{problem}</p>}
          {portalLink && (
            <a className="ml-hc-link" href={portalLink} target="_blank" rel="noopener noreferrer" onClick={() => setPortalLink(null)}>
              {ACCOUNT_PLAN_LINES.openPortal}
            </a>
          )}
          {freemius && (
            <a className="ml-hc-link" href="https://customers.freemius.com/" target="_blank" rel="noopener noreferrer">
              Manage your subscription at Freemius
            </a>
          )}
          {(canJoin || own) && (
            <div className="ml-pending-actions">
              {canJoin && (
                <Button ref={seePlanRef} variant="primary" aria-haspopup="dialog" onClick={onSeePlan}>
                  {ACCOUNT_PLAN_LINES.seePlan}
                </Button>
              )}
              {own && plan.cancel_scheduled && (
                <Button
                  variant="primary"
                  disabled={busy !== null}
                  aria-busy={busy === "keep" || undefined}
                  onClick={() => void change(false)}
                >
                  {busy === "keep" ? ACCOUNT_PLAN_LINES.keeping : ACCOUNT_PLAN_LINES.keep}
                </Button>
              )}
              {own && !plan.cancel_scheduled && (
                <>
                  <Button
                    variant={plan.payment_retrying ? "primary" : "secondary"}
                    disabled={busy !== null}
                    aria-busy={busy === "portal" || undefined}
                    onClick={() => void portal()}
                  >
                    {busy === "portal" ? ACCOUNT_PLAN_LINES.opening : ACCOUNT_PLAN_LINES.update}
                  </Button>
                  <Button ref={cancelRef} variant="secondary" disabled={busy !== null} onClick={ask}>
                    {ACCOUNT_PLAN_LINES.cancel}
                  </Button>
                </>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
