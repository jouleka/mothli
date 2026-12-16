import { useEffect, useState } from "react";

/** A background tab can miss a rewind, account switch or change of pass on another device.
 * Keep the app mounted but withdraw the open page and recheck cited turns on return. */
export function usePassageVisibility() {
  const [visible, setVisible] = useState(() => !document.hidden);
  useEffect(() => {
    const update = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  return visible;
}
