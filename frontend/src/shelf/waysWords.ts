/** Hosted mode: what "Ways to sign in" (ADR 0051) says, and the server's markers for it. Plain
 * functions, so the sheet, the arrival prompts and their tests share one wording. */
import type { IdentityNotice } from "../api";
import { SIGN_IN_METHODS, type SignInMethod } from "../public/site";

/** The provider part of an identity, as the server names it, for people. */
const PROVIDERS: Record<string, string> = { "google-oauth2": "Google", apple: "Apple", email: "Email" };
/** The way of signing in each provider is, for `/api/auth/login?method=`. */
const PROVIDER_METHODS: Record<string, SignInMethod> = { "google-oauth2": "google", apple: "apple", email: "email" };
export const METHOD_NAMES: Record<SignInMethod, string> = { google: "Google", apple: "Apple", email: "Email" };
/** What one proves with each way, in the confirmation's words. */
const PROOF: Record<string, string> = {
  "google-oauth2": "Google account", apple: "Apple ID", email: "email address",
};
const DEVICES: Record<string, string> = { ios: "an iPhone", android: "an Android phone", web: "the web" };

export function providerName(provider: string | null | undefined): string {
  return (provider && PROVIDERS[provider]) || "Another way";
}

export function methodOf(provider: string | null | undefined): SignInMethod | null {
  return (provider && PROVIDER_METHODS[provider]) || null;
}

export function knownMethods(value: unknown): SignInMethod[] {
  return Array.isArray(value) ? SIGN_IN_METHODS.filter((method) => value.includes(method)) : [];
}

/** "3 Dec" (with the year when it is not this year), in the reader's own time zone. */
export function shortDay(at: string | null | undefined, now = new Date()): string {
  const when = at ? new Date(at) : null;
  if (!when || Number.isNaN(when.getTime())) return "";
  const options: Intl.DateTimeFormatOptions = { day: "numeric", month: "short" };
  if (when.getFullYear() !== now.getFullYear()) options.year = "numeric";
  return when.toLocaleDateString("en-GB", options);
}

/** An address as the screens show it: its first character, three dots, the domain. */
export function addressHint(email: string | null | undefined): string | null {
  if (!email || !email.includes("@")) return null;
  const at = email.lastIndexOf("@");
  const local = email.slice(0, at);
  const domain = email.slice(at + 1);
  return local && domain ? `${local.slice(0, 1)}•••@${domain}` : null;
}

/** The confirmation before a way of signing in joins the account. */
export function confirmLine(
  pending: { account: { name: string | null; provider: string | null; email_hint: string | null };
    new_identity: { provider: string; email_hint: string | null } },
): string {
  const proof = PROOF[pending.new_identity.provider] ?? "way of signing in";
  const what = pending.new_identity.email_hint
    ? `this ${proof} (${pending.new_identity.email_hint})` : `this ${proof}`;
  const owner = pending.account.name ?? "this account";
  const how = [pending.account.provider ? providerName(pending.account.provider) : null,
    pending.account.email_hint].filter(Boolean).join(", ");
  return `Add ${what} as a way to sign in to the Mothli account of ${owner}${how ? ` (${how})` : ""}? ` +
    `Only continue if this ${proof} is yours. Anyone who can sign in with it will see your books and conversations.`;
}

/** One line for a notice, kept on every device until the reader acknowledges it. */
export function noticeLine(notice: IdentityNotice, now = new Date()): string {
  const day = shortDay(notice.at, now);
  const on = day ? ` on ${day}` : "";
  const device = notice.client_kind ? DEVICES[notice.client_kind] : undefined;
  const from = device ? `, on ${device}` : "";
  const name = providerName(notice.provider);
  if (notice.kind === "identity_added") return `${name} was added as a way to sign in${on}${from}.`;
  if (notice.kind === "identity_removed" && (notice.reason === "not_accepted" || notice.reason === "not_mine")) {
    // Wording 16 (ADR 0054): a link that was never entered, or that its person disowned.
    const using = notice.email_hint ? ` using ${notice.email_hint}` : "";
    const how = notice.reason === "not_mine" ? "said this isn’t their account" : "didn’t continue";
    return `Someone signed in with ${name}${using}${on} and ${how}. Nothing changed. If this wasn’t you, ` +
      "you can turn off connecting new ways to sign in automatically in Ways to sign in.";
  }
  if (notice.kind === "identity_removed") return `${name} was removed as a way to sign in${on}${from}.`;
  return `You signed out everywhere${on}${from}. Your ways to sign in are as they were.`;
}

/** The server's marker after "Add a way to sign in" (`/?ways=…`), read once. */
export type WaysMarker = "confirm" | "already" | "in-use" | "limit" | "closed" | "reauth" | "failed" | "open";
const MARKERS: readonly WaysMarker[] = ["confirm", "already", "in-use", "limit", "closed", "reauth", "failed", "open"];
const PARAM = "ways";

export function waysMarker(search = window.location.search): WaysMarker | null {
  const value = new URLSearchParams(search).get(PARAM);
  return MARKERS.find((marker) => marker === value) ?? null;
}

/** The address without the marker, so a reload says nothing again. */
export function forgetWaysMarker(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has(PARAM)) return;
  params.delete(PARAM);
  const query = params.toString();
  window.history.replaceState(window.history.state, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
}

/** What each marker other than "confirm" and "open" says. */
/** The markers are plain addresses anyone could link to, so none of these lines asks the reader
 * to do anything that matters: why a way was not added is said only in neutral words. */
const NOT_ADDED = "That way of signing in couldn’t be added here.";
export const MARKER_LINES: Partial<Record<WaysMarker, string>> = {
  already: "That way of signing in is already one of yours here.",
  "in-use": NOT_ADDED,
  limit: NOT_ADDED,
  closed: "This way of signing in isn’t available yet.",
  reauth: "For your safety, sign in again first. Then add it.",
  failed: "I couldn’t add that just now. Try again in a moment.",
};

/** Where "sign in again" goes before a change that needs a fresh sign-in: the way this session
 * signed in with, if known, and back to the Ways to sign in sheet. */
export function stepUpHref(method: SignInMethod | null): string {
  return `/api/auth/login?intent=reauth${method ? `&method=${method}` : ""}&return_to=${encodeURIComponent("/?ways=open")}`;
}

export function addHref(method: SignInMethod): string {
  return `/api/auth/login?intent=add_identity&method=${method}`;
}
