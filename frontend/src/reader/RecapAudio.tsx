import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { readingVoice } from "./readingVoice";
import { Icon } from "../ui/Icon";
import "./recap-audio.css";

// One owner of the speech queue, including when two earlier volumes are expanded.
let release: (() => void) | undefined;
export function RecapAudio({ text, lang, label = "Listen" }: { text: string; lang?: string; label?: string }) {
  const [mode, setMode] = useState<"idle" | "starting" | "playing" | "paused" | "failed">("idle");
  const speech = globalThis.speechSynthesis;
  const current = useRef<SpeechSynthesisUtterance | null>(null);
  const pending = useRef<(() => void) | null>(null);
  const stop = useCallback(() => {
    if (!current.current && !pending.current) return;
    pending.current?.();
    current.current = null;
    release = undefined;
    speech.cancel();
    setMode("idle");
  }, [speech]);

  useLayoutEffect(() => {
    // Chromium discovers local voices asynchronously on the first enumeration.
    speech?.getVoices();
    const hide = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", stop);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", stop);
      stop();
    };
  }, [stop, text, lang, speech]);

  if (!speech || typeof SpeechSynthesisUtterance === "undefined" || !text.trim()) return null;
  const start = () => {
    // Use only local voices. A reader may have a browser default that sends text online.
    const language = lang && lang !== "und" ? lang : undefined;
    const matches = (v: SpeechSynthesisVoice) => v.localService &&
      (!language || v.lang.split(/[-_]/)[0].toLowerCase() === language.split(/[-_]/)[0].toLowerCase());
    release?.();
    speech.cancel();
    release = stop;
    setMode("starting");
    const utterance = new SpeechSynthesisUtterance(text);
    current.current = utterance;
    const finish = (failed: boolean) => {
      if (current.current !== utterance) return;
      pending.current?.();
      current.current = null;
      release = undefined;
      setMode(failed ? "failed" : "idle");
    };
    utterance.onend = () => finish(false);
    utterance.onerror = () => finish(true);
    utterance.onstart = () => { if (current.current === utterance) setMode("playing"); };
    const speak = () => {
      if (current.current !== utterance) return;
      const voices = speech.getVoices().filter(matches);
      const preferred = readingVoice.voice;
      const voice = preferred && matches(preferred) ? preferred :
        voices.find(v => v.default) ?? voices.find(v => v.lang === navigator.language) ?? voices[0];
      if (!voice) return;
      pending.current?.();
      utterance.voice = voice;
      utterance.lang = voice.lang;
      utterance.rate = readingVoice.rate;
      try {
        if (speech.paused) speech.resume();
        speech.speak(utterance);
      } catch { finish(true); }
    };
    if (!(readingVoice.voice && matches(readingVoice.voice)) && !speech.getVoices().some(matches) && typeof speech.addEventListener === "function") {
      // Some browsers initially return an empty list. Never fall back to a remote voice.
      const timer = window.setTimeout(() => finish(true), 5000);
      speech.addEventListener("voiceschanged", speak);
      pending.current = () => {
        clearTimeout(timer);
        speech.removeEventListener("voiceschanged", speak);
        pending.current = null;
      };
    }
    speak();
    if (!pending.current && !utterance.voice) finish(true);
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
    {(mode === "starting" || mode === "playing" || mode === "paused") && <>
      <button type="button" onClick={stop}>Stop</button>
      <button type="button" onClick={start}>Restart</button>
    </>}
    {mode === "failed" && <span role="status">No local voice could start. Try again or read along.</span>}
  </div>;
}
