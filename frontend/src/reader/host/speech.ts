/** Read aloud through native speech (reader-webview.md 5.3, 5.4): the web's `BrowserTTSController`
 * (`tts.ts`) runs unchanged on the page, with this shim in place of `speechSynthesis`. Each
 * utterance becomes a `speak` event; native speaks it (`expo-speech`) and returns its progress as
 * `speechEvent` commands, which call the utterance's handlers, so foliate's word marks follow the
 * native voice exactly as they follow the browser's (W0: one for one on both platforms). */
import type { CommandPayload, EventPayload } from "./protocol";

type Emit = {
  speak(payload: EventPayload<"speak">): void;
  control(payload: EventPayload<"speechControl">): void;
};

/** What `BrowserTTSController` sets and calls on an utterance (`tts.ts`). */
export type ShimUtterance = {
  readonly id: string;
  readonly text: string;
  rate: number;
  lang: string;
  voice: unknown;
  onboundary: ((event: { charIndex: number }) => void) | null;
  onend: ((event: object) => void) | null;
  onerror: ((event: object) => void) | null;
};

export class SpeechShim {
  /** The native voice to use, by name (from the `tts` command). */
  voice: string | null = null;
  private readonly utterances = new Map<string, ShimUtterance>();
  private count = 0;

  constructor(private readonly emit: Emit) {}

  /** The `speechSynthesis` stand-in. */
  readonly engine = {
    speak: (utterance: ShimUtterance) => {
      this.utterances.set(utterance.id, utterance);
      // Keep the map small: an utterance that never ends (a dropped voice) is forgotten later.
      if (this.utterances.size > 64) this.utterances.delete(this.utterances.keys().next().value!);
      this.emit.speak({
        utterance: utterance.id,
        text: utterance.text,
        lang: utterance.lang || null,
        rate: Math.max(0.5, Math.min(2, utterance.rate || 1)),
        voice: this.voice,
      });
    },
    cancel: () => {
      this.utterances.clear();
      this.emit.control({ action: "cancel" });
    },
    pause: () => this.emit.control({ action: "pause" }),
    resume: () => this.emit.control({ action: "resume" }),
  };

  /** The `new SpeechSynthesisUtterance(text)` stand-in. */
  createUtterance = (text: string): ShimUtterance => ({
    id: `u${++this.count}`, text, rate: 1, lang: "", voice: null, onboundary: null, onend: null, onerror: null,
  });

  /** Native's progress on an utterance. Unknown utterances (cancelled ones) are ignored. */
  event({ utterance, event, charIndex }: CommandPayload<"speechEvent">): void {
    const target = this.utterances.get(utterance);
    if (!target) return;
    if (event === "boundary") target.onboundary?.({ charIndex: charIndex ?? 0 });
    else if (event === "end") {
      this.utterances.delete(utterance);
      target.onend?.({});
    } else if (event === "error") {
      this.utterances.delete(utterance);
      target.onerror?.({});
    }
  }
}
