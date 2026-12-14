import "./MothliMark.css";
import { Moth, type MothMood } from "./Moth";

/** Use the app icon’s ink weight, with the wings free to move beside the name. */
export function MothliIcon({ size = 38 }: { size?: number }) {
  return <Moth strokeWidth={2.6} className="mothli-mark ml-brand-mark" size={size} />;
}

export function MothliMark({ className = "", mood = "idle", size = 36 }: { className?: string; mood?: MothMood; size?: number }) {
  return <Moth className={`mothli-mark ${className}`} mood={mood} size={size} glow={false} />;
}
