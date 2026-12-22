/** A file made for the reader to keep, handed to the browser to save, with a plain line while it is
 * made, when it is done, and when it could not be. */
import { useRef, useState } from "react";
import { ApiError } from "../api";

export type Copy = { blob: Blob; name: string };

const MAKING = "Getting your copy ready…";
const READY = "Done. Your copy is in your downloads.";
const FAILED = "I couldn’t make your copy just now. Check your connection and try again.";

function save({ blob, name }: Copy): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Long enough for the browser to start saving it.
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** `take` does nothing while a copy is being made. */
export function useCopy(get: () => Promise<Copy>) {
  const [state, setState] = useState<"idle" | "making" | "ready">("idle");
  const [problem, setProblem] = useState<string | null>(null);
  const making = useRef(false);

  const take = async () => {
    if (making.current) return;
    making.current = true;
    setState("making");
    setProblem(null);
    try {
      save(await get());
      setState("ready");
    } catch (reason) {
      // Too soon, or too many at once: the server's own line says so, kindly.
      setProblem(
        reason instanceof ApiError && (reason.status === 429 || reason.status === 503) && reason.code
          ? reason.message
          : FAILED,
      );
      setState("idle");
    } finally {
      making.current = false;
    }
  };
  return { take, making: state === "making", problem, line: state === "making" ? MAKING : state === "ready" ? READY : "" };
}
