import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../ui/Icon";
import "./recap-audio.css";

// One owner of the speech queue, including when two earlier volumes are expanded.
let release: (() => void) | undefined;
export function RecapAudio({ text, lang, label = "Listen" }: { text: string; lang?: string; label?: string }) {
  const [mode, setMode] = useState<"idle" | "starting" | "playing" | "paused" | "failed">("idle");
  const speech = globalThis.speechSynthesis;
  const current = useRef<SpeechSynthesisUtterance | null>(null);
  const stop = useCallback(() => {
    if (!current.current) return;
    current.current = null;
    release = undefined;
    speech.cancel();
    setMode("idle");
  }, [speech]);

  useLayoutEffect(() => {
    const hide = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", stop);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", stop);
      stop();
    };
  }, [stop, text, lang]);

  if (!speech || typeof SpeechSynthesisUtterance === "undefined" || !text.trim()) return null;
  const start = () => {
    release?.();
    speech.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    if (lang && lang !== "und") utterance.lang = lang;
    current.current = utterance;
    release = stop;
    const finish = (failed: boolean) => {
      if (current.current !== utterance) return;
      current.current = null;
      release = undefined;
      setMode(failed ? "failed" : "idle");
    };
    utterance.onend = () => finish(false);
    utterance.onerror = () => finish(true);
    utterance.onstart = () => { if (current.current === utterance) setMode("playing"); };
    setMode("starting");
    try {
      if (speech.paused) speech.resume();
      speech.speak(utterance);
    } catch { finish(true); }
  };
  const toggle = () => {
    if (mode === "paused") { speech.resume(); setMode("playing"); }
    else if (mode === "playing") { speech.pause(); setMode("paused"); }
    else start();
  };
  return <div className="recap-audio">
    <button type="button" onClick={toggle} disabled={mode === "starting"}>
      <Icon name="headphones" size={17} />
      {mode === "playing" ? "Pause" : mode === "paused" ? "Resume" : mode === "starting" ? "Starting…" : label}
    </button>
    {current.current && <>
      <button type="button" onClick={stop}>Stop</button>
      <button type="button" onClick={start}>Restart</button>
    </>}
    {mode === "failed" && <span role="status">This voice couldn’t start. You can still read along.</span>}
  </div>;
}
