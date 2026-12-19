/** Opening a page of another book over the one being read: its own file in the temporary reader, so
 * the book, its page and its progress are never touched. Used by Home's answers (any book of the
 * reader's) and by the volumes before this one. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Atom, type CharacterScene } from "../api";
import { readCachedReaderPreferences, withAppTheme, type ReaderPreferences } from "../reader/readerPreferences";
import { ScenePage } from "../reader/ScenePage";

type Page = { file: File; atoms: Atom[]; preferences: ReaderPreferences; scene: CharacterScene; label: string };

export function useVolumePage(back: string, onShown?: (shown: boolean) => void): {
  page: ReactNode; shown: boolean; close: () => void;
  open: (bookId: string, scene: CharacterScene, label: string, signal: AbortSignal) => Promise<void>;
} {
  const [shown, setShown] = useState<Page | null>(null);
  const close = useCallback(() => setShown(null), []);
  const told = useRef(onShown);
  told.current = onShown;
  // While it covers the book, the book's own page does not count as being read.
  useEffect(() => {
    if (!shown) return;
    const tell = told.current;
    tell?.(true);
    return () => tell?.(false);
  }, [shown]);
  const open = useCallback(async (bookId: string, scene: CharacterScene, label: string, signal: AbortSignal) => {
    const [response, manifest, preferences] = await Promise.all([
      fetch(api.epubUrl(bookId), { signal, cache: "no-store" }),
      api.manifest(bookId),
      api.readerPreferences(bookId).catch(() => readCachedReaderPreferences(bookId)),
    ]);
    if (!response.ok || manifest.book_id !== bookId) throw new Error("Book unavailable");
    const file = new File([await response.blob()], "scene.epub", { type: "application/epub+zip" });
    if (!signal.aborted) setShown({ file, atoms: manifest.atoms, preferences: withAppTheme(preferences), scene, label });
  }, []);
  return { open, close, shown: shown != null, page: shown && <ScenePage result={{ label: shown.label, scene: shown.scene, cfi: null }}
    file={shown.file} preferences={shown.preferences} homeAtoms={shown.atoms} back={back} onBack={close} /> };
}
