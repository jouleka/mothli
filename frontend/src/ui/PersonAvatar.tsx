import type { EntityId } from "../api";

const TONES = ["wing", "moss", "dusk", "rose", "sky"] as const;
/** A person's colour, always the same for them. Ids are numbers locally and UUIDs in hosted mode. */
export function toneFor(id: EntityId) {
  let value = 0;
  if (typeof id === "number") value = id;
  else for (const char of id) value = (value * 31 + char.charCodeAt(0)) % 1000003;
  return TONES[Math.abs(value * 7 + 3) % TONES.length];
}
function initials(name: string) {
  const parts = name.replace(/[^\p{L}\s'-]/gu, "").trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
export function PersonAvatar({ id, name, size = 40 }: { id: EntityId; name: string; size?: number }) {
  return (
    <span
      className={`memory-avatar memory-avatar--${toneFor(id)}`}
      style={{ width: size, height: size, fontSize: size * 0.38 }}
      aria-hidden="true"
    >
      {initials(name)}
    </span>
  );
}
