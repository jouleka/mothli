import { useEffect, useId, useRef, useState } from "react";
import { api, ApiError, type CharacterScene } from "../api";
import type { AnswerPassage } from "../companion/wire";
import { Icon } from "../ui/Icon";
import type { SceneLookup } from "./LastScene";
import { useVolumePage } from "../series/volumePage";
import "./answer-passages.css";

// Only the preview changes. Scene lookup still needs the exact normalized text.
const previewText = (text: string) => text
  .replace(/^((?:(?:VOLUME|BOOK) (?:[IVXLCDM]+|\d+)\.? )?CHAPTER (?:[IVXLCDM]+|\d+)\.?) (?=\S)/u, "$1\n\n")
  .replace(/ +([.,:;!?])/gu, "$1");

type Props = { passages: AnswerPassage[]; body: string; bookId?: string; lookup?: SceneLookup; onRevoked?(): void };

/** The same disclosure on a live reply, a reloaded turn and a checked Notebook entry.
 * A change of account, place, pass or turn replaces it, cancelling any outstanding lookup. */
export function AnswerPassages(props: Props) {
  const { passages, lookup, bookId, body } = props;
  if (!passages.length || passages.length > 2 || passages.some(p =>
    !p.id || !p.claim || !body.includes(p.claim) || !p.book_id
    // In a book's chat: from this book, or from one before it in the same series.
    || (bookId && p.book_id !== bookId && !lookup?.earlier?.book(p.book_id)))) return null;
  return <Disclosure {...props} key={JSON.stringify([lookup?.scope, ...passages.map(p => p.id)])} />;
}

function Disclosure({ passages, body, bookId, lookup, onRevoked }: Props) {
  const id = useId();
  const [at, setAt] = useState<number | null>(null);
  const [scene, setScene] = useState<CharacterScene>();
  const { page, shown, open: openVolume, close: closeVolume } = useVolumePage("Back to conversation", lookup?.exploring);
  const [problem, setProblem] = useState("");
  const [opening, setOpening] = useState(false);
  const pending = useRef<AbortController>();
  const trigger = useRef<HTMLButtonElement>(null);
  const preview = useRef<HTMLDivElement>(null);
  const home = !bookId;
  const current = passages[at ?? 0];
  // From another book than the one being read: at home always, and in a sequel's chat when the
  // answer came from an earlier volume. It is named, and opened from its own file.
  const elsewhere = (passage: AnswerPassage) => passage.book_id !== bookId;

  useEffect(() => {
    if (at === null) return;
    const clear = () => {
      pending.current?.abort();
      setAt(null);
      closeVolume();
      setScene(undefined);
      setOpening(false);
    };
    const hide = () => { if (document.hidden) clear(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("offline", clear);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("offline", clear);
    };
  }, [at, closeVolume]);
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (at === null) return;
    const panel = preview.current;
    const thread = panel?.closest(".lp-thread, .ml-hc-thread, .reader-panel");
    const tall = panel && thread && panel.clientHeight > thread.clientHeight;
    panel?.scrollIntoView?.({ block: tall ? "start" : "nearest" });
  }, [at, scene, problem]);

  async function show(index: number | null, revisit = false) {
    pending.current?.abort();
    setAt(index);
    setOpening(revisit);
    setProblem("");
    if (!revisit) setScene(undefined);
    if (index === null) return;
    const p = passages[index];
    const controller = new AbortController();
    pending.current = controller;
    const { signal } = controller;
    try {
      // Check again even on the short hop from the open excerpt to the original page.
      const { scene: source } = await api.answerPassage(p.book_id, p.id, home, signal,
        ...(!home && elsewhere(p) ? [bookId] : []));
      if (signal.aborted) return;
      if (!source?.name || source.atom !== p.atom || !source.quote.startsWith(source.prefix + source.name))
        throw new Error("Source changed");
      if (!revisit) return setScene(source);
      // An illustrated cover can have no text anchor. A verified saved reply
      // still has a source of its own. Use the temporary reader as at Home.
      if (elsewhere(p) || !lookup?.locate) {
        await openVolume(p.book_id, source, p.book_title + " · " + p.chapter_label, signal);
      } else {
        const result = await lookup.locate(source, signal);
        if (!signal.aborted) lookup.open({ ...result, label: p.chapter_label, fromAnswer: true });
      }
    } catch (error) {
      if (!signal.aborted) {
        setScene(undefined);
        const revoked = error instanceof ApiError && [403, 404, 409, 410].includes(error.status);
        if (revoked) (lookup?.onRevoked ?? onRevoked)?.();
        setProblem(revoked
          ? "This passage isn’t available at your current place." : "I couldn’t check this passage. Try again.");
      }
    } finally {
      if (!signal.aborted) setOpening(false);
    }
  }

  const many = passages.length > 1;
  return <div className="answer-pages" data-expanded={at !== null || undefined}
    onKeyDown={event => {
      if (at !== null && event.key === "Escape" && !shown) {
        event.stopPropagation();
        event.preventDefault();
        void show(null);
        trigger.current?.focus();
      }
    }}>
    <button ref={trigger} type="button" aria-expanded={at !== null} aria-controls={at === null ? undefined : id}
      onClick={() => void show(at === null ? 0 : null)}>
      <Icon name="book" size={16} />
      {at !== null ? (many ? "Hide moments" : "Hide passage") : many ? "2 moments" : "Show passage"}
    </button>
    {at !== null && <div className="answer-leaf" id={id} ref={preview}>
      <div className="answer-leaf-heading">
        <strong>{scene && elsewhere(current) && <>{current.book_title} · </>}{scene && current.chapter_label.replace(" ", "\u00a0")}</strong>
        {many && <div className="answer-step">
          <span aria-live="polite">Moment {at + 1} of {passages.length}</span>
          <button type="button" onClick={() => void show(1 - at)}>
            {at ? <><Icon name="arrowLeft" size={14} /> Previous moment</>
              : <>Next moment <Icon name="arrowRight" size={14} /></>}
          </button>
        </div>}
      </div>
      {scene && <>
        {(current.kind === "interpretation" || body !== current.claim) &&
          <div className="answer-link">
            <b>{current.kind === "interpretation" ? "My reading" : "From my answer"}</b>
            {current.claim}
          </div>}
        {/* EPUB text-node joins can insert a space between emphasis and punctuation. */}
        <blockquote>{previewText(scene.name)}</blockquote>
        <button type="button" aria-disabled={opening} onClick={() => opening || void show(at, true)}>
          {opening ? "Opening…" : "Open scene"} <Icon name="arrowRight" size={15} />
        </button>
      </>}
      <div role="status">{problem || (!scene ? "Finding the page…" : "")}</div>
      {problem && <button type="button" onClick={() => void show(at)}>Retry</button>}
    </div>}
    {page}
  </div>;
}
