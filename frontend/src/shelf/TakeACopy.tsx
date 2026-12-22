/** Hosted mode: "Take a copy of my data". One quiet link that asks the server for the
 * reader's copy (one zip: app/hosted/tenant/export.py) and hands it to the browser to save, with a
 * plain line while it is made, when it is done, and when it could not be. Used in the account
 * sheet, in its delete confirmation and on the screen a reader waiting to be erased sees. Reading
 * history takes the reader's list with it the same way, in both modes (ADR 0068). */
import { useId } from "react";
import { api } from "../api";
import { useCopy, type Copy } from "../ui/useCopy";
import "./home-chat.css";
import "./account.css";

export const COPY_LABEL = "Take a copy of my data";
export const COPY_WHAT =
  "Your shelf, your place in each book, your highlights and notes, your chats and what Mothli remembers, in one file. The books themselves aren’t in it.";

export function TakeACopy({ label = COPY_LABEL, what = COPY_WHAT, get = api.exportAccount }: {
  label?: string;
  what?: string;
  get?: () => Promise<Copy>;
}) {
  const { take, making, problem, line } = useCopy(get);
  const whatId = useId();

  return (
    <div className="ml-account-copy">
      <button
        type="button"
        className="ml-hc-link ml-account-remember"
        aria-describedby={whatId}
        aria-busy={making || undefined}
        disabled={making}
        onClick={() => void take()}
      >
        {label}
      </button>
      <p className="ml-mem-quiet" id={whatId}>{what}</p>
      <p className="ml-mem-quiet" role="status">{line}</p>
      {problem && <p className="fl-error" role="alert">{problem}</p>}
    </div>
  );
}
