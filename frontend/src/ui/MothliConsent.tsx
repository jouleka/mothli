/** Hosted mode: the consent step (ADR 0047 part 7), in place of a Mothli panel's content for a
 * reader whose answer about AI companies does not let Mothli talk (`ui/aiConsent.ts`): a no given
 * in an app, a yes to an older version of the question, or a server that refused for it.
 *
 * It says what is sent and to whom (the server's own list, never a copy kept here), and records a
 * yes through `PUT /api/consent/ai`; each panel then comes back without a reload. The words follow
 * the apps' consent screen ("Before we talk"). A reader who has never answered is never shown it:
 * the web does not ask them yet. */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { type AiConsent, api } from "../api";
import { type ConsentNeed, noteAiConsentGiven } from "./aiConsent";
import { Button } from "./Button";
import { Moth } from "./Moth";
import "./mothli-plan.css";

export const CONSENT_TITLE = "Before we talk";
/** Why the step is shown, said first. Nothing extra when the server refused without saying why. */
export const CONSENT_LEADS: Record<ConsentNeed, string | null> = {
  no: "You asked Mothli not to send your reading to AI companies.",
  changed: "Who Mothli sends your reading to has changed, so it asks again.",
  asked: null,
};
export const CONSENT_IS_AI = "Mothli is an AI. To talk with you, it sends:";
export const CONSENT_SENT = [
  "your question;",
  "the passages it needs from the pages you’ve already read;",
  "for notes, the text of chapters as you reach them;",
  "never anything past your bookmark.",
];
export const CONSENT_WHO = "Who receives it:";
export const CONSENT_NEVER = "They never receive your name, your email address or your book files.";
export const CONSENT_PRIVACY = "Your privacy";
export const CONSENT_AGREE = "Agree";
export const CONSENT_AGREE_AND_ASK = "Agree and ask";
export const CONSENT_FAILED = "That didn’t go through. Try again in a moment.";
export const CONSENT_RETRY = "Try again";

export function MothliConsent({
  need,
  home = false,
  asking = false,
  children,
}: {
  need: ConsentNeed;
  /** The home chat's handwriting rather than a panel's. */
  home?: boolean;
  /** Under a question the reader asked, which is sent once they agree. */
  asking?: boolean;
  /** More actions under the button (a kept question's edit and remove). */
  children?: ReactNode;
}) {
  const [consent, setConsent] = useState<AiConsent | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [agreeFailed, setAgreeFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const live = useRef(true);
  useEffect(() => () => {
    live.current = false;
  }, []);

  useEffect(() => {
    setLoadFailed(false);
    api.aiConsent()
      .then((value) => {
        if (live.current) setConsent(value);
      })
      .catch(() => {
        if (live.current) setLoadFailed(true);
      });
  }, [attempt]);

  const agree = async () => {
    if (!consent || busy) return;
    setBusy(true);
    setAgreeFailed(false);
    try {
      await api.answerAiConsent(consent.required_version, "granted");
      noteAiConsentGiven();
    } catch {
      // The question may have changed meanwhile: read it again before the reader agrees to it.
      if (live.current) {
        setAgreeFailed(true);
        setConsent(null);
        setAttempt((value) => value + 1);
      }
    } finally {
      if (live.current) setBusy(false);
    }
  };

  const lead = CONSENT_LEADS[need];
  return (
    <div
      className={home ? "ml-hc-hello mothli-invite mothli-invite--home mothli-consent" : "memory-state mothli-invite mothli-consent"}
      role="region"
      aria-label={CONSENT_TITLE}
    >
      {!home && !asking && <Moth mood="curious" size={64} />}
      <h3 className="mothli-consent-title">{CONSENT_TITLE}</h3>
      {lead && <p className={home ? "ml-hc-hand" : "lp-voice"}>{lead}</p>}
      <p>{CONSENT_IS_AI}</p>
      <ul className="mothli-consent-list">
        {CONSENT_SENT.map((item) => <li key={item}>{item}</li>)}
      </ul>
      {consent && consent.processors.length > 0 && (
        <>
          <p>{CONSENT_WHO}</p>
          <ul className="mothli-consent-list">
            {consent.processors.map((processor) => (
              <li key={processor.name}><strong>{processor.name}</strong>: {processor.does}</li>
            ))}
          </ul>
        </>
      )}
      <p>{CONSENT_NEVER}</p>
      <p><a href="/privacy" target="_blank" rel="noopener">{CONSENT_PRIVACY}</a></p>
      {(loadFailed || agreeFailed) && <p role="alert" className="mothli-kept-note">{CONSENT_FAILED}</p>}
      <div className="mothli-kept-actions">
        <div>
          {consent ? (
            <Button variant="primary" disabled={busy} onClick={() => void agree()}>
              {asking ? CONSENT_AGREE_AND_ASK : CONSENT_AGREE}
            </Button>
          ) : loadFailed ? (
            <Button variant="secondary" onClick={() => setAttempt((value) => value + 1)}>{CONSENT_RETRY}</Button>
          ) : null}
        </div>
        {children}
      </div>
    </div>
  );
}
