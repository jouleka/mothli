/** What the chats say when Mothli has to stop for a while in hosted mode (ADR 0041 section 6).
 * The rules are the companion core's (`companion/errors.ts`, `companion/lines.ts`); this is the
 * web's one set of them, recognising its own `ApiError`, shared by every panel (the allowance
 * lines said in one are known to all). */
import { ApiError } from "../api";
import { createCompanionErrors } from "../companion/errors";
import type { ApiFailure } from "../companion/ports";

export { ALLOWANCE_LINE, BUSY_LINE } from "../companion/lines";

export const companionErrors = createCompanionErrors((reason): reason is ApiFailure => reason instanceof ApiError);

/** The line to show, and whether asking again now could help (it cannot at the allowance). */
export const companionPause = companionErrors.companionPause;
/** Mothli needs the plan (ADR 0045): no line at all. */
export const needsPlan = companionErrors.needsPlan;
/** A line shown at the allowance: no "Retry" beside it, since asking again now cannot work. */
export const isAllowanceLine = companionErrors.isAllowanceLine;
