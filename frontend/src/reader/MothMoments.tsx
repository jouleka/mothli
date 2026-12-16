/** Mothli in the corner of the page. By default it's a small moth. At natural moments (a finished
 * chapter, a return after a break) it says something short in a speech bubble. Tapping the moth
 * opens the full chat. It never covers the text and never blocks reading. */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type CatchMeUp, type EntityId } from "../api";
import { readerNames } from "../companion/storySearch";
import { Icon } from "../ui/Icon";
import { Moth, type MothMood } from "../ui/Moth";
import { PersonAvatar } from "./StoryMemory";
import "./moth-corner.css";

export type CornerNote = {
  id: string;
  text: string;
  people?: { entity_id: EntityId; name: string }[];
  action?: { label: string; run: () => void };
};

export function MothCorner({
  note,
  welcome,
  disabled,
  mood = "idle",
  onOpen,
  onDismiss,
  onPerson,
}: {
  note: CornerNote | null;
  welcome?: ReactNode;
  disabled?: boolean;
  mood?: MothMood;
  onOpen: () => void;
  onDismiss: () => void;
  onPerson: (id: EntityId) => void;
}) {
  const short = readerNames(note?.people ?? []);
  const speaking = !!welcome || !!note;
  return (
    <div className="mc">
      {welcome}
      {!welcome && note && (
        <div className="mc-bubble" role="status" key={note.id}>
          <p>{note.text}</p>
          {note.people && note.people.length > 0 && (
            <div className="mc-people">
              {note.people.slice(0, 4).map((person) => (
                <button key={person.entity_id} aria-label={person.name} type="button" onClick={() => onPerson(person.entity_id)}>
                  <PersonAvatar id={person.entity_id} name={person.name} size={28} />
                  {short(person)}
                </button>
              ))}
            </div>
          )}
          <div className="mc-actions">
            {note.action && (
              <button type="button" className="mc-primary" onClick={note.action.run}>
                {note.action.label}
              </button>
            )}
            <button type="button" className="mc-quiet" onClick={onDismiss}>
              {note.action ? "Later" : "Got it"}
            </button>
          </div>
        </div>
      )}
      <button
        type="button"
        className="mc-moth"
        aria-label="Talk to Mothli"
        title="Talk to Mothli"
        disabled={disabled}
        onClick={onOpen}
      >
        <Moth mood={speaking ? "curious" : mood} size={54} glow={false} still />
      </button>
    </div>
  );
}

export function formatAway(ms: number) {
  const hours = ms / 3_600_000;
  if (hours < 20) return "a few hours";
  const days = Math.round(hours / 24);
  if (days < 2) return "a day";
  if (days < 13) return `${days} days`;
  const weeks = Math.round(days / 7);
  if (weeks < 8) return `${weeks} weeks`;
  const months = Math.round(days / 30);
  if (months < 18) return `${months} months`;
  return "a long while";
}

/** The "where we left off" line: the END of a story-so-far recap is the most recent part. */
function preview(text: string, fromEnd: boolean, limit = 220) {
  const clean = text.replace(/^\[stub recap\]\s*-?\s*/i, "").replace(/\s+/g, " ").trim();
  if (clean.length <= limit) return clean;
  if (fromEnd) {
    const sentences = clean.match(/[^.!?]+[.!?]+["”’)]*/g) ?? [clean];
    let out = "";
    for (let index = sentences.length - 1; index >= 0; index -= 1) {
      const next = `${sentences[index].trim()} ${out}`.trim();
      if (next.length > limit && out) break;
      out = next;
    }
    return out.length > limit ? `…${out.slice(-limit).trimStart()}` : out;
  }
  const cut = clean.slice(0, limit);
  const stop = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("! "), cut.lastIndexOf("? "));
  return (stop > 80 ? cut.slice(0, stop + 1) : `${cut.replace(/\s+\S*$/, "").trimEnd()}…`).trim();
}

/** Hosted mode's "Last time": the latest chapter of "Story so far" up to the reader's place, as
 * already written (a read, nothing is made for it). Hosted mode has no recap route. */
async function storySoFar(bookId: string, bookmark: number): Promise<CatchMeUp | null> {
  const notes = await api.notes(bookId, bookmark);
  if (!notes || notes.as_of_chapter > bookmark) return null;
  const latest = [...(notes.chapters ?? [])]
    .reverse()
    .find((chapter) => chapter.revealed_at <= bookmark && !chapter.unremembered && chapter.summary?.trim());
  if (!latest) return null;
  return { recap: null, now: latest.summary, as_of_chapter: latest.revealed_at, cast_size: 0, open_threads: 0,
           cast: [], cached: true };
}

/** The welcome-back moment, said in Mothli's speech bubble. Showing it asks for nothing to be made:
 * locally the recap already kept, in hosted mode the "Story so far" already written. */
export function WelcomeBackCard({
  bookId,
  bookmark,
  awayMs,
  chapterTitle,
  hosted = false,
  onCatchUp,
  onPerson,
  onDismiss,
}: {
  bookId: string;
  bookmark: number;
  awayMs: number;
  /** The chapter the reader was in, as the footer names it. */
  chapterTitle?: string;
  hosted?: boolean;
  /** Hosted mode is handed no recap: "Catch me up" there asks Mothli, as any question. */
  onCatchUp: (recap: CatchMeUp | null) => void;
  onPerson: (name: string) => void;
  onDismiss: () => void;
}) {
  const [recap, setRecap] = useState<CatchMeUp | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "none">(bookmark > 0 ? "loading" : "none");

  useEffect(() => {
    if (bookmark < 1) return;
    let live = true;
    Promise.resolve()
      .then(() => (hosted ? storySoFar(bookId, bookmark) : api.catchMeUp(bookId, bookmark)))
      .then((value) => {
        if (!live) return;
        if (value && value.as_of_chapter <= bookmark && (value.recap || value.now)) {
          setRecap(value);
          setState("ready");
        } else setState("none");
      })
      .catch(() => live && setState("none"));
    return () => {
      live = false;
    };
  }, [bookId, bookmark, hosted]);

  const people = useMemo(() => {
    const seen = new Set<EntityId>();
    const list: { entity_id: EntityId; name: string }[] = [];
    for (const member of recap?.cast ?? []) {
      if (seen.has(member.entity_id)) continue;
      seen.add(member.entity_id);
      list.push({ entity_id: member.entity_id, name: member.name });
      if (list.length === 3) break;
    }
    return list;
  }, [recap]);
  const short = readerNames(recap?.cast ?? []);

  return (
    <section className="mc-bubble welcome-back" aria-label="Welcome back">
      <button type="button" className="mc-close" aria-label="Dismiss welcome back" onClick={onDismiss}>
        <Icon name="close" size={14} />
      </button>
      <p>
        <strong>Welcome back!</strong> It’s been {formatAway(awayMs)}.{" "}
        {chapterTitle ? `You were in ${chapterTitle}. ` : ""}
        {state === "loading"
          ? "Let me remember where we were…"
          : state === "ready" && recap
            ? `Last time: ${recap.now ? preview(recap.now, false) : preview(recap.recap ?? "", true)}`
            : bookmark > 0
              ? "Want a quick refresher before you dive back in?"
              : "Ask me anything as you go."}
      </p>
      {people.length > 0 && (
        <div className="mc-people">
          {people.map((person) => (
            <button key={person.entity_id} aria-label={person.name} type="button" onClick={() => onPerson(person.name)}>
              <PersonAvatar id={person.entity_id} name={person.name} size={28} />
              {short(person)}
            </button>
          ))}
        </div>
      )}
      <div className="mc-actions">
        <button type="button" className="mc-primary" onClick={() => onCatchUp(state === "ready" && !hosted ? recap : null)}>
          Catch me up
        </button>
        <button type="button" className="mc-quiet" onClick={onDismiss}>
          Keep reading
        </button>
      </div>
    </section>
  );
}
