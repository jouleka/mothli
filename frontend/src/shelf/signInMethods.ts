/** Hosted mode: the states of the ways of signing in, as the sign-in screen needs them (ADR 0053).
 *
 * - Why a sign-in was refused for its way: the server's landing `/?signin=not-open`,
 *   `existing-only` or `stopped` (with `&way=apple`), in the words of each.
 * - A preview account's preview methods: the server names them in that account's session only;
 *   this device keeps them, after signing out too, so its sign-in screen can offer them marked
 *   "Preview". Dropped when a session no longer names them, on "Sign out everywhere" and when the
 *   account is deleted. Nothing secret is kept. */
import { SIGN_IN_METHODS, type SignInMethod } from "../public/site";
import { METHOD_NAMES } from "./waysWords";

export type MethodRefusal = { reason: "not_open" | "existing_only" | "stopped"; way: SignInMethod | null };

const MARKERS: Record<string, MethodRefusal["reason"]> = {
  "not-open": "not_open", "existing-only": "existing_only", stopped: "stopped",
};

export function methodRefusal(search = window.location.search): MethodRefusal | null {
  const params = new URLSearchParams(search);
  const reason = MARKERS[params.get("signin") ?? ""];
  if (!reason) return null;
  const way = SIGN_IN_METHODS.find((method) => method === params.get("way")) ?? null;
  return { reason, way };
}

/** Wording 10: why, by the server's reason. */
export function refusalLine(refusal: MethodRefusal, contact: string | null): string {
  if (refusal.reason === "existing_only")
    return "This way of signing in is only for readers who already use it. Choose another way to start your account.";
  if (refusal.reason === "stopped") {
    const way = refusal.way ? `with ${METHOD_NAMES[refusal.way]}` : "that way";
    const write = contact ? `write to ${contact}` : "write to us";
    return `Signing in ${way} is switched off for now. Sign in another way, or ${write} if this was your only way in.`;
  }
  return "This way of signing in isn’t available yet.";
}

const PREVIEW_KEY = "mothli.preview-methods";

function known(value: unknown): SignInMethod[] {
  return Array.isArray(value) ? SIGN_IN_METHODS.filter((method) => value.includes(method)) : [];
}

export function previewMethods(): SignInMethod[] {
  try {
    return known(JSON.parse(localStorage.getItem(PREVIEW_KEY) ?? "[]"));
  } catch {
    return [];
  }
}

/** After every signed-in start: keep what the session names, or drop what it no longer does. */
export function rememberPreviewMethods(session: { preview_methods?: unknown } | null | undefined): void {
  if (!session) return;
  const methods = known(session.preview_methods);
  try {
    if (methods.length > 0) localStorage.setItem(PREVIEW_KEY, JSON.stringify(methods));
    else localStorage.removeItem(PREVIEW_KEY);
  } catch {
    /* storage may be unavailable; nothing is lost but the button */
  }
}

export function forgetPreviewMethods(): void {
  try {
    localStorage.removeItem(PREVIEW_KEY);
  } catch {
    /* nothing to do */
  }
}
