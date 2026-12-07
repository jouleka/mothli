import { expect } from "vitest";
import type { Plan } from "../api";
export const planOf = (values: Partial<Plan> = {}): Plan => ({
  state: "ended", why: "plan", plan: null, next_date: null, subscribed: false,
  cancel_scheduled: false, payment_retrying: false, manage: true, checkout: null, freemius_checkout: true, ...values,
});

/** Every line a reader can read in the sheet, for the words that must never appear. */
export function noCounter(element: Element): void {
  const text = element.textContent ?? "";
  expect(text).not.toMatch(/unlimited/i);
  expect(text).not.toMatch(/questions? left/i);
  expect(text).not.toMatch(/\d+\s*(questions?|replies|messages|chats?)\b/i);
  // Open point 8, decided: no refund promise of Mothli's own, Paddle's terms only. The one
  // mention allowed is a link to the refunds page (ADR 0045 step 8), which says so.
  const withoutLinks = element.cloneNode(true) as Element;
  withoutLinks.querySelectorAll('a[href="/refunds"]').forEach((link) => link.remove());
  expect(withoutLinks.textContent ?? "").not.toMatch(/refund|money.back|guarantee|\b14 days\b/i);
}
