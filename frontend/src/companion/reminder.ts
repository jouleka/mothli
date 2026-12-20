/** Read-only receipt from the server. Never merge receipts across positions or fill holes locally. */
export type CharacterScene = {
  atom: number; quote: string; prefix: string; name: string; href: string; files: string[];
  full_page: boolean; before: string; after: string;
};
export type Reminder = {
  boundary: string;
  quick?: string | null;
  language: string;
  as_of_chapter: number;
  recent: { chapter: number; scene: CharacterScene } | null;
  chapters: { atom: number; chapter: number; text: string | null; unremembered: boolean }[];
  people: { entity_id: string | number; name: string; text: string }[];
  partial: boolean;
};

export const HOUR = 3_600_000;
export type ReturnMoment = "scene" | "quick" | "story" | "rediscover";

/** Use the more recent signal. Local visits can suppress a repeat, but a stale local clock
 * cannot override a recent synced position. Neither clock proves how long someone read. */
export function returnMoment(localGapMs: number | null, serverGapSeconds?: number | null): ReturnMoment | null {
  const ms = Math.min(localGapMs ?? Infinity, serverGapSeconds == null ? Infinity : serverGapSeconds * 1000);
  if (!Number.isFinite(ms) || ms <= 4 * HOUR) return null;
  if (ms < 20 * HOUR) return "scene";
  if (ms < 5 * 24 * HOUR) return "quick";
  if (ms < 28 * 24 * HOUR) return "story";
  return "rediscover";
}

/** Keep the last complete summary intact. A gap is labelled in the presentation, never
 * smoothed over with a guessed transition. */
export function reminderQuick(data: Reminder) {
  return (data.quick === undefined ? data.chapters.at(-1)?.text : data.quick)?.trim() || data.recent?.scene.name.trim() || "";
}

export function reminderFull(data: Reminder) {
  return data.chapters.map(part => part.text?.trim()).filter(Boolean).join("\n\n");
}

/** Another signed-in device can remove a chapter while a passage is being read aloud.
 * Keep just the original receipt. Recheck only while mounted, with one request at a
 * time. Never replace an open recap with newly available material or restart speech. */
export function observeReminder(
  read: (signal: AbortSignal) => Promise<Reminder | undefined>,
  show: (value: Reminder) => void,
  clear: () => void,
) {
  const controller = new AbortController();
  const { signal } = controller;
  let timer: ReturnType<typeof setTimeout>;
  let boundary: string | undefined;
  function stop() {
    clearTimeout(timer);
    controller.abort();
  }
  function fail() {
    if (signal.aborted) return;
    stop();
    clear();
  }
  async function check() {
    if (signal.aborted) return;
    timer = setTimeout(fail, boundary === undefined ? 12_000 : 4_000);
    try {
      const value = await read(signal);
      if (signal.aborted) return;
      if (!value || (boundary !== undefined && value.boundary !== boundary)) return fail();
      clearTimeout(timer);
      if (boundary === undefined) {
        boundary = value.boundary;
        show(value);
      }
      if (!signal.aborted) timer = setTimeout(check, 5_000);
    } catch {
      fail();
    }
  }
  void Promise.resolve().then(check);
  return stop;
}
