/** Hosted mode: whether Mothli needs the reader's OK before it may send their reading to its AI
 * companies again (ADR 0047 part 7), as the web knows it now.
 *
 * The web does not ask readers who have never answered (the server does not require it of the
 * browser yet), so a reader with no answer is never "needed" here and the web behaves exactly as
 * before. It is needed when the session says the reader's latest answer is a no (given in an app:
 * `declined` or `withdrawn`), or a yes to an older version of the question than the one asked now;
 * and whenever a Mothli route answers `403 ai_consent_required`, whatever the session said. A yes
 * given here clears it. Only the server decides; this is the web's copy of its last word. No React
 * here (`api.ts` imports it, and the reader core must reach React only through
 * `ui/mothliStanding.ts`, which holds its hook). */
export { AI_CONSENT_REQUIRED } from "../companion/standing";

/** Why the step is shown: the reader said no, the question changed since their yes, or the server
 * refused without the session having said (another tab, another device, a server that asks). */
export type ConsentNeed = "no" | "changed" | "asked";

/** The session's `ai_consent`, read: what is needed, or null (no answer, a current yes, or nothing
 * told). */
export function needFromSession(value: unknown): ConsentNeed | null {
  if (!value || typeof value !== "object") return null;
  const { decision, required_version: required, granted_version: granted } = value as Record<string, unknown>;
  if (decision === "declined" || decision === "withdrawn") return "no";
  if (decision === "granted" && typeof required === "number" && (typeof granted !== "number" || granted < required))
    return "changed";
  return null;
}

let need: ConsentNeed | null = null;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((listener) => listener());

/** Set from the session (and in tests). */
export function setAiConsent(value: unknown): void {
  need = needFromSession(value);
  tell();
}
/** A Mothli route answered `403 ai_consent_required`. */
export function noteAiConsentRequired(): void {
  if (need !== null) return;
  need = "asked";
  tell();
}
/** The reader said yes here. */
export function noteAiConsentGiven(): void {
  if (need === null) return;
  need = null;
  tell();
}
export const aiConsentNeed = (): ConsentNeed | null => need;
export const aiConsentNeeded = (): boolean => need !== null;

export function subscribeAiConsent(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
