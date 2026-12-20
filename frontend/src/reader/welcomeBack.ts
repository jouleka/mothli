import { useCallback, useEffect, useRef, useState } from "react";
import { HOUR, returnMoment, type ReturnMoment } from "../companion/reminder";
import { browserStore } from "./browserStore";
import type { KeyValueStore } from "./core/ports";

export const WELCOME_BACK_GAP_MS = 4 * HOUR; // ~4h — a return after a real break, not a blink

export type WelcomeBack = { lastChapter: number; awayMs: number; moment: ReturnMoment };

/** Check once at the saved position. The device timestamp suppresses repeats, even if
 * someone only opened and dismissed the note. Neither signal warrants a precise claim
 * about how long the reader was away. An older server only has the device signal. */
export function useWelcomeBack(bookId: string, bookmark: number | null, store: KeyValueStore = browserStore,
  serverGapSeconds?: number | null, epoch?: number) {
  const [welcomeBack, setWelcomeBack] = useState<WelcomeBack | null>(null);
  const decidedFor = useRef<string | null>(null); // the bookId we've already run the gap-check for
  const suppressNextWrite = useRef(false); // reset should remain a fresh local visit

  useEffect(() => {
    if (bookmark == null) return; // wait for the resumed position to load
    const key = `rc:lastSeen:${bookId}`;
    if (decidedFor.current !== bookId) {
      decidedFor.current = bookId;
      setWelcomeBack(null);
      let prior: { t?: unknown; epoch?: unknown } | null = null;
      try {
        const raw = store.getItem(key);
        if (raw) prior = JSON.parse(raw);
      } catch {
        prior = null;
      }
      const local = typeof prior?.t === "number" ? Date.now() - prior.t : null;
      const moment = returnMoment(local, serverGapSeconds);
      if (moment && (prior?.epoch == null || epoch == null || prior.epoch === epoch)) {
        const awayMs = Math.min(local ?? Infinity, serverGapSeconds == null ? Infinity : serverGapSeconds * 1000);
        setWelcomeBack({ lastChapter: bookmark, awayMs, moment });
      }
    } else {
      setWelcomeBack(null); // a later bookmark change is an interaction — resume the flowing view
    }
    try {
      if (suppressNextWrite.current) {
        suppressNextWrite.current = false;
        store.removeItem(key);
      } else store.setItem(key, JSON.stringify({ t: Date.now(), bm: bookmark, epoch: serverGapSeconds === undefined ? undefined : epoch }));
    } catch {
      /* localStorage unavailable — welcome-back simply never fires */
    }
  }, [bookId, bookmark, epoch]);

  const dismiss = useCallback(() => setWelcomeBack(null), []);
  const forget = useCallback(() => {
    suppressNextWrite.current = true;
    setWelcomeBack(null);
    try {
      store.removeItem(`rc:lastSeen:${bookId}`);
    } catch {
      // localStorage unavailable
    }
  }, [bookId]);
  return { welcomeBack, dismiss, forget };
}
