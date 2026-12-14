import "./MothliMark.css";
import { Moth, type MothMood } from "./Moth";

/** Headers use the app icon's square paper and inset. Other marks sit directly on the page. */
export function MothliIcon({ size = 38 }: { size?: number }) {
  return <Moth tile className="mothli-mark ml-brand-mark" size={size} />;
}

export function MothliMark({ className = "", mood = "idle", size = 36 }: { className?: string; mood?: MothMood; size?: number }) {
  return <Moth className={`mothli-mark ${className}`} mood={mood} size={size} glow={false} />;
}
