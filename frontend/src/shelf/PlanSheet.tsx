/** Freemius web checkout. Access opens only after Mothli confirms the reader’s plan. */
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, type Plan } from "../api";
import { keepTabFocusInside } from "../reader/focusTrap";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { claimLatePlan, watchForLatePlan, webPlanPays } from "../ui/latePlan";
import { mothliStanding } from "../ui/mothliStanding";
import { monthlyTotal, yearlyMonth, yearlySaving } from "../ui/planFigures";
import { fetchSite, planShown } from "../public/site";
import { PAGE_PATHS } from "../public/pages";
import { heldLines, STORE_LINES, storeHolds, storePlan } from "./YourPlan";
import "../library/free-library.css";
import "./home-chat.css";
import "./account.css";

export const PLAN_TITLE = "Keep talking with Mothli";
/** For a reader who has never used Mothli: there is nothing yet to keep talking about. */
export const PLAN_TITLE_NEW = "Talk with Mothli";
export const PLAN_LINES = {
  loading: "Getting the prices for you…",
  notOffered: "The plan isn’t on offer here just yet. Your books stay free either way.",
  already: "Good news: you’re already on the plan! There’s nothing more to do.",
  unreachable:
    "I couldn’t get the checkout ready just now. It might be your connection, or something in your browser blocking it.",
  tryAgain: "Try again",
  yearly: "Yearly",
  monthly: "Monthly",
  chooseYearly: "Choose yearly",
  chooseMonthly: "Choose monthly",
  starting: "One moment…",
  // The maker's own line (the owner's decision, 27 November 2026): no quotes, no counts.
  maker: "Made by one reader, for readers. No ads.",
  // The owner's soft brake (27 November 2026), in words, never numbers.
  rhythm: "I keep a gentle daily rhythm, so on a very busy day I might ask to pick up again tomorrow.",
  cancelAnyTime: "Cancel any time from Your account. Your books stay free either way.",
  waiting: "Finish checkout in the Freemius tab. Your plan will appear here.",
  joined: "You’re on the plan! I’m so glad we get to keep talking.",
  done: "Done",
  // True while ../ui/latePlan.ts keeps watching, which it does for a bounded time.
  slow:
    "Your payment may still be on its way to me. That can take a few minutes. There’s nothing you need to do: as soon as it arrives, I’ll open up right here by myself.",
  close: "Close",
} as const;
/** The server's refusals of a checkout, each in Mothli's voice. */
export const CHECKOUT_REFUSED: Record<string, string> = {
  cancellation_pending: "Your previous subscription is still being cancelled. Please try again later.",
  billing_email_required: "Sign in with a verified email address to start checkout.",
  billing_email_in_use: "This billing email is already linked to a checkout. Contact hello@mothli.com for help.",
  plan_not_sold: "That plan isn’t on offer right now. Sorry about that!",
};
export const CHECKOUT_FAILED = "I couldn’t start the checkout just now. Check your connection and try again.";

// After the checkout, how often and how long to ask the server whether the plan has arrived.
export const ASK_EVERY_MS = 2_000;
export const WAIT_AFTER_PAYMENT_MS = 60_000;

type Phase =
  | "loading" | "notOffered" | "already" | "store" | "held" | "unreachable" | "choose"
  | "waiting" | "joined" | "slow";

export function PlanSheet({
  plan: given,
  onClose,
  onJoined,
}: {
  plan?: Plan;
  onClose: () => void;
  onJoined?: (plan: Plan) => void;
}) {
  const [phase, setPhaseState] = useState<Phase>("loading");
  const phaseRef = useRef<Phase>("loading");
  const setPhase = (next: Phase) => {
    phaseRef.current = next;
    setPhaseState(next);
  };
  const [plan, setPlan] = useState<Plan | null>(given ?? null);
  const [prices, setPrices] = useState<ReturnType<typeof planShown>>(null);
  const [starting, setStarting] = useState<"monthly" | "yearly" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const messageRef = useRef<HTMLParagraphElement>(null);
  const yearlyRef = useRef<HTMLButtonElement>(null);
  const monthlyRef = useRef<HTMLButtonElement>(null);
  // After a refused checkout, the choice pressed takes focus back once it is enabled again.
  const refocus = useRef<"monthly" | "yearly" | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onJoinedRef = useRef(onJoined);
  onJoinedRef.current = onJoined;
  const titleId = useId();
  const yearlyId = useId();
  const monthlyId = useId();

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const siblings = Array.from(document.body.children)
      .filter((element) => element !== rootRef.current)
      .map((element) => ({ element: element as HTMLElement, inert: (element as HTMLElement).inert }));
    for (const { element } of siblings) element.inert = true;
    closeRef.current?.focus();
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
    let stale = false;
    setPhase("loading");
    (async () => {
      let current = plan;
      try {
        current ??= await api.plan();
      } catch {
        if (!stale) setPhase("unreachable");
        return;
      }
      if (stale) return;
      setPlan(current);
      if (webPlanPays(current)) return setPhase("already");
      // On the plan from Apple or Google: one plan, so nothing is sold here. A store's plan
      // whose payment is only being retried pays for nothing: that reader is not on the plan,
      // and is sold none either while the store may still take the payment (it is set to renew).
      const store = storePlan(current);
      if (store?.pays) return setPhase("store");
      if (storeHolds(store)) return setPhase("held");
      if (!current.freemius_checkout) return setPhase("notOffered");
      const figures = await fetchSite().then(site => planShown(site.plan)).catch(() => null);
      if (stale) return;
      if (!figures) return setPhase("unreachable");
      setPrices(figures);
      setPhase("choose");
    })();
    return () => { stale = true; };
    // Run once, and again from the start for each "Try again".
  }, [attempt]);

  // The wait: ask the server for the plan until it says the reader is on it, or time runs out.
  useEffect(() => {
    if (phase !== "waiting") return;
    let stale = false;
    let timer = 0;
    const until = Date.now() + WAIT_AFTER_PAYMENT_MS;
    const ask = async () => {
      try {
        const now = await api.plan();
        if (stale) return;
        if (webPlanPays(now)) {
          setPlan(now);
          setPhase("joined");
          onJoinedRef.current?.(now);
          return;
        }
      } catch {
        // A passing failure: ask again.
      }
      if (stale) return;
      if (Date.now() + ASK_EVERY_MS > until) {
        setPhase("slow");
      } else timer = window.setTimeout(() => void ask(), ASK_EVERY_MS);
    };
    timer = window.setTimeout(() => void ask(), ASK_EVERY_MS);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [phase]);

  // Out of time after a payment: the quiet watch (../ui/latePlan.ts) goes on asking, past this
  // sheet. While the sheet is open it hears the news first and says it here.
  useEffect(() => {
    if (phase !== "slow") return;
    watchForLatePlan();
    return claimLatePlan((now) => {
      if (phaseRef.current !== "slow") return false;
      setPlan(now);
      setPhase("joined");
      onJoinedRef.current?.(now);
      return true;
    });
  }, [phase]);

  useEffect(() => {
    if (starting || !refocus.current) return;
    (refocus.current === "yearly" ? yearlyRef : monthlyRef).current?.focus();
    refocus.current = null;
  }, [starting]);

  // A new message in the sheet's own words takes focus, so it is read out.
  useEffect(() => {
    if (["notOffered", "already", "store", "held", "unreachable", "waiting", "joined", "slow"].includes(phase))
      messageRef.current?.focus();
  }, [phase]);

  const choose = async (which: "monthly" | "yearly") => {
    if (starting || !plan?.freemius_checkout) return;
    setStarting(which);
    setProblem(null);
    const checkoutTab = window.open("", "_blank");
    if (checkoutTab) checkoutTab.opener = null;
    try {
      const { url } = await api.startFreemiusCheckout(which);
      if (new URL(url).origin !== "https://checkout.freemius.com") throw new Error("Invalid checkout");
      if (checkoutTab) checkoutTab.location.replace(url);
      else window.location.assign(url);
      setPhase("waiting");
    } catch (reason) {
      checkoutTab?.close();
      if (reason instanceof ApiError && reason.code === "already_subscribed") {
        // Refused on a page that did not know: on the plan already, or a store still retries the
        // payment of theirs. The server says which; without its answer, as before.
        let now: Plan | null = null;
        try {
          now = (await api.plan()) ?? null;
        } catch {
          now = null;
        }
        const store = now ? storePlan(now) : null;
        if (now && store && !store.pays && storeHolds(store)) {
          setPlan(now);
          setPhase("held");
        } else setPhase("already");
      } else {
        setProblem(reason instanceof ApiError && reason.code && CHECKOUT_REFUSED[reason.code] || CHECKOUT_FAILED);
        // The button was disabled while waiting, which drops focus to the page: put it back.
        refocus.current = which;
      }
      setStarting(null);
      return;
    }
    setStarting(null);
  };

  // No plan is sold while a store still retries theirs: where they stand, and where to fix it.
  const heldStore = phase === "held" && plan ? storePlan(plan) : null;
  const held = plan && heldStore ? heldLines(plan, heldStore) : [];
  const message =
    phase === "loading" ? PLAN_LINES.loading
    : phase === "notOffered" ? PLAN_LINES.notOffered
    : phase === "already" ? PLAN_LINES.already
    : phase === "store" ? STORE_LINES[storePlan(plan)?.store ?? "apple"].already
    : phase === "held" ? held[0] ?? ""
    : phase === "unreachable" ? PLAN_LINES.unreachable
    : phase === "waiting" ? PLAN_LINES.waiting
    : phase === "joined" ? PLAN_LINES.joined
    : phase === "slow" ? PLAN_LINES.slow
    : "";
  const notStarted = (plan?.state ?? mothliStanding()?.state) === "new";

  return createPortal(
    <div
      className="fl-scrim"
      ref={rootRef}
      onPointerDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <div className="fl-sheet ml-mem ml-account ml-plan" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <button ref={closeRef} type="button" className="fl-sheet-close" aria-label="Close" onClick={onClose}>
          <Icon name="close" size={18} />
        </button>
        <div className="ml-mem-body">
          <h2 id={titleId}>{notStarted ? PLAN_TITLE_NEW : PLAN_TITLE}</h2>
          {/* Always on the page, so a screen reader hears each new line. */}
          <p
            ref={messageRef}
            tabIndex={-1}
            role="status"
            className={message ? "ml-plan-message" : "ml-plan-message ml-plan-message--empty"}
            aria-busy={phase === "loading" || phase === "waiting" || undefined}
          >
            {message}
          </p>

          {phase === "choose" && prices && (
            <>
              <ul className="ml-plan-choices">
                {prices.yearlyTotal && (
                  <li className="ml-plan-choice">
                    <h3>{PLAN_LINES.yearly}</h3>
                    <div id={yearlyId}>
                      <p className="ml-plan-price">
                        {prices.yearlyPerMonth
                          ? yearlyMonth(prices.yearlyPerMonth, prices.yearlyTotal)
                          : `${prices.yearlyTotal} a year`}
                      </p>
                      {prices.saving !== null && (
                        <p className="ml-mem-quiet">{yearlySaving(prices.saving)}</p>
                      )}
                    </div>
                    <Button
                      ref={yearlyRef}
                      variant="primary"
                      aria-describedby={yearlyId}
                      disabled={starting !== null}
                      aria-busy={starting === "yearly" || undefined}
                      onClick={() => void choose("yearly")}
                    >
                      {starting === "yearly" ? PLAN_LINES.starting : PLAN_LINES.chooseYearly}
                    </Button>
                  </li>
                )}
                {prices.monthly && (
                  <li className="ml-plan-choice">
                    <h3>{PLAN_LINES.monthly}</h3>
                    <p className="ml-plan-price" id={monthlyId}>{monthlyTotal(prices.monthly)}</p>
                    <Button
                      ref={monthlyRef}
                      variant="primary"
                      aria-describedby={monthlyId}
                      disabled={starting !== null}
                      aria-busy={starting === "monthly" || undefined}
                      onClick={() => void choose("monthly")}
                    >
                      {starting === "monthly" ? PLAN_LINES.starting : PLAN_LINES.chooseMonthly}
                    </Button>
                  </li>
                )}
              </ul>
              {problem && <p className="fl-error" role="alert">{problem}</p>}
              <p className="ml-plan-maker">{PLAN_LINES.maker}</p>
              <p className="ml-mem-quiet">{PLAN_LINES.rhythm}</p>
              <p className="ml-mem-quiet">{PLAN_LINES.cancelAnyTime}</p>
              <p className="ml-mem-quiet">Freemius sells this plan and shows the final total, including applicable tax, at checkout.</p>
              <p className="ml-mem-quiet">
                Before you join:{" "}
                <a href={PAGE_PATHS.terms} target="_blank" rel="noopener">our terms</a>,{" "}
                <a href={PAGE_PATHS.refunds} target="_blank" rel="noopener">how refunds work</a> and{" "}
                <a href={PAGE_PATHS.privacy} target="_blank" rel="noopener">your privacy</a>.
              </p>
            </>
          )}

          {phase === "held" && held.slice(1).map((line) => <p key={line} className="ml-mem-quiet">{line}</p>)}

          {phase === "unreachable" && (
            <div>
              <Button variant="primary" onClick={() => setAttempt((count) => count + 1)}>
                {PLAN_LINES.tryAgain}
              </Button>
            </div>
          )}
          {phase === "joined" && (
            <div>
              <Button variant="primary" onClick={onClose}>{PLAN_LINES.done}</Button>
            </div>
          )}
          {phase === "slow" && (
            <div>
              <Button variant="primary" onClick={onClose}>{PLAN_LINES.close}</Button>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
