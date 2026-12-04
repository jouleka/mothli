/** Hosted mode: the words about how an account signs in (ADR 0051), and the server's marker for
 * "Where you're signed in". Plain functions, so the sheets, the arrival notices and their tests
 * share one wording. */
import type { IdentityNotice } from "../api";
import { SIGN_IN_METHODS, type SignInMethod } from "../public/site";

/** The provider part of an identity, as the server names it, for people. */
const PROVIDERS: Record<string, string> = { "google-oauth2": "Google", apple: "Apple", email: "Email" };
export const METHOD_NAMES: Record<SignInMethod, string> = { google: "Google", apple: "Apple", email: "Email" };
const DEVICES: Record<string, string> = { ios: "an iPhone", android: "an Android phone", web: "the web" };

export function providerName(provider: string | null | undefined): string {
  return (provider && PROVIDERS[provider]) || "Another way";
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
    return `Someone signed in with ${name}${using}${on} and ${how}. Nothing changed.`;
  }
  if (notice.kind === "identity_removed") return `${name} was removed as a way to sign in${on}${from}.`;
  return `You signed out everywhere${on}${from}. Your ways to sign in are as they were.`;
}

/** The server's marker for opening "Where you're signed in" (`/?ways=open`), read once. Any
 * other value (older servers' markers after adding a way) opens nothing. */
const PARAM = "ways";

export function waysMarker(search = window.location.search): "open" | null {
  return new URLSearchParams(search).get(PARAM) === "open" ? "open" : null;
}

/** The address without the marker, so a reload says nothing again. */
export function forgetWaysMarker(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has(PARAM)) return;
  params.delete(PARAM);
  const query = params.toString();
  window.history.replaceState(window.history.state, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
}

/** Where "sign in again" goes before an answer that needs a fresh sign-in: one of the account's
 * own ways, if known, and back to the "Where you're signed in" sheet. */
export function stepUpHref(method: SignInMethod | null): string {
  return `/api/auth/login?intent=reauth${method ? `&method=${method}` : ""}&return_to=${encodeURIComponent("/?ways=open")}`;
}
