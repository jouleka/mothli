import { useAtlas } from "./atlasModel";
import { LastScene, type SceneLookup } from "./LastScene";
/** The small card that answers "wait, who was that?" when a name in the text is tapped.
 * Everything on it comes from bookmark-clamped routes, so it can only say what the reader has
 * already been told. No AI call is made until the reader asks Mothli for more. */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { EarlierNote, isBack } from "../series/Earlier";
import { api, type Character, type EntityId, type GraphNode } from "../api";
import { readerNames } from "../companion/storySearch";
import type { TapRect } from "./nameTaps";
import { listenForReaderPress } from "./readerPagePress";
import { Icon } from "../ui/Icon";
import "./name-card.css";

const CARD_WIDTH = 340;
const GAP = 10;

export function NameCard({
  bookId,
  bookmark,
  person,
  calledAs,
  sceneLookup,
  chapterName,
  anchor,
  onAsk,
  onMore,
  onConnections,
  onClose,
}: {
  bookId: string;
  bookmark: number;
  person: GraphNode;
  /** The name as it was written where the reader tapped ("Alyosha", not "Alexey"). */
  calledAs?: string;
  sceneLookup?: SceneLookup;
  /** A chapter as the footer counts it. */
  chapterName?: (ordinal: number) => string | null;
  anchor: TapRect;
  onAsk: (name: string) => void;
  onConnections?: (id: EntityId) => void;
  onMore: (entityId: EntityId) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [detail, setDetail] = useState<Character | null>(null);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);

  useEffect(() => {
    let live = true;
    setDetail(null);
    api
      .character(bookId, person.entity_id, bookmark)
      .then((value) => live && value.as_of_chapter <= bookmark && setDetail(value))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [bookId, bookmark, person.entity_id]);

  // Below the name when there is room, above it otherwise; never off the edge of the screen.
  useLayoutEffect(() => {
    const position = () => {
      const height = ref.current?.offsetHeight ?? 200;
      const width = Math.min(CARD_WIDTH, window.innerWidth - 24);
      const left = Math.max(12, Math.min(window.innerWidth - width - 12, (anchor.left + anchor.right) / 2 - width / 2));
      const below = anchor.bottom + GAP;
      const top = below + height <= window.innerHeight - 12 ? below : Math.max(12, anchor.top - GAP - height);
      setPlace({ left, top });
    };
    position();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    if (ref.current) observer?.observe(ref.current);
    window.addEventListener("resize", position);
    return () => { observer?.disconnect(); window.removeEventListener("resize", position); };
  }, [anchor, detail]);

  // A card not placed yet is hidden, and nothing hidden can take the focus. A second name moves the same card.
  const placed = place !== null;
  useEffect(() => {
    if (placed) ref.current?.focus();
  }, [placed, anchor]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    const onPointer = (event: Event) => {
      if (event.target instanceof Node && !ref.current?.contains(event.target)) onClose();
    };
    document.addEventListener("keydown", onKey);
    const stopListening = listenForReaderPress(onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      stopListening();
    };
  }, [onClose]);

  const { world } = useAtlas(sceneLookup);
  const mine = world?.personal(person.entity_id);
  const name = detail?.name ?? person.canonical_name;
  const verified = !sceneLookup?.atlas || !!world;
  const aliases = !verified || mine?.hidden ? [] : (detail?.aliases ?? person.aliases ?? []).filter((alias) => alias !== name).slice(0, 3);
  const seen = detail?.first_seen ?? person.revealed_at;
  const met = (chapterName?.(seen) ?? `chapter ${seen}`).toLowerCase();
  const ties = !verified ? [] : (detail?.ties ?? []).filter(t => !world?.personal(person.entity_id, t.entity_id)?.hidden).slice(0, 3);
  const type = detail?.type ?? person.type;
  const short = readerNames(world ? [...world.entities.values()].map(world.searchable) : [])(
    { entity_id: person.entity_id, name, type }, verified && !mine?.hidden ? calledAs : undefined,
  );
  const isPerson = !type || type === "character";

  return (
    <div
      ref={ref}
      className="name-card"
      role="dialog"
      aria-label={name}
      tabIndex={-1}
      style={{ left: place?.left ?? 0, top: place?.top ?? 0, visibility: place ? "visible" : "hidden" }}
    >
      <div className="name-card-heading">
        <h2 className="name-card-name">{name}</h2>
        <button type="button" className="plain icon-button" aria-label={isPerson ? "Close character card" : "Close card"} onClick={onClose}>
          <Icon name="close" size={18} />
        </button>
      </div>
      {mine?.nickname && <strong className="ink-margin">“{mine.nickname}”</strong>}
      {mine?.description && <p className="ink-margin">My take · {mine.description}</p>}
      <p className="name-card-met">
        {aliases.length > 0 && <>Also called {aliases.join(", ")}. </>}
        {isBack(sceneLookup?.earlier, person.entity_id) && !mine?.hidden ? `Back in ${met}.` : isPerson ? `You met them in ${met}.` : `First came up in ${met}.`}
      </p>
      {detail?.partial && <p className="name-card-met">Some details may be missing from my notes.</p>}
      {!mine?.hidden && <EarlierNote id={person.entity_id} earlier={sceneLookup?.earlier} exploring={sceneLookup?.exploring} />}
      {ties.length > 0 && (
        <ul className="name-card-ties" aria-label={`Connections for ${name}`}>
          {ties.map((tie) => (
            <li key={`${tie.entity_id}-${tie.label}`}>
              <span>{tie.direction === "out" ? name : tie.name} <em>{world?.personal(person.entity_id, tie.entity_id)?.incorrect ? "· marked incorrect ·" : tie.label}</em> {tie.direction === "out" ? tie.name : name}</span>
            </li>
          ))}
        </ul>
      )}
      {sceneLookup && <LastScene key={sceneLookup.scope + person.entity_id} person={person.entity_id} kind={type} lookup={sceneLookup} />}
      <div className="name-card-actions">
        <button type="button" className="name-card-ask" aria-label={sceneLookup?.atlas || /\s/.test(short) ? `Ask Mothli about ${name}` : undefined} onClick={() => onAsk(name)}>
          {sceneLookup?.atlas || /\s/.test(short) ? "Ask Mothli" : `Ask Mothli about ${short}`}
        </button>
        {sceneLookup?.atlas && onConnections && <button type="button" onClick={() => onConnections(person.entity_id)}>Connections</button>}
        <button type="button" onClick={() => onMore(person.entity_id)}>
          More
        </button>
      </div>
    </div>
  );
}
