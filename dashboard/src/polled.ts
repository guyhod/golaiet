import { useEffect, useRef, useState } from "react";
import { getJson } from "./api";

export const REFRESH_MS = 60_000;

export type Polled<T> = { data: T | null; error: string | null; at: Date | null };

/** One endpoint, read now and again every interval while the component is shown.
 *  The last answer stands through a failure, with the error beside it; a new
 *  path starts empty; a null path reads nothing. A new value of `again` reads
 *  at once and keeps what is shown meanwhile. Every screen reads this way. */
export function usePolled<T>(path: string | null, intervalMs = REFRESH_MS, again: unknown = null): Polled<T> {
  const [polled, setPolled] = useState<Polled<T>>({ data: null, error: null, at: null });
  const read = useRef<string | null>(null);
  useEffect(() => {
    if (read.current !== path) setPolled({ data: null, error: null, at: null });
    read.current = path;
    if (!path) return;
    let cancelled = false;
    const load = () =>
      getJson<T>(path)
        .then((data) => !cancelled && setPolled({ data, error: null, at: new Date() }))
        .catch((failure) => !cancelled && setPolled((last) => ({ ...last, error: String(failure) })));
    load();
    const timer = setInterval(load, intervalMs);
    return () => { cancelled = true; clearInterval(timer); };
  }, [path, intervalMs, again]);
  return polled;
}
