import { useEffect, useRef, useState } from "react";
import { getJson } from "./api";

export const REFRESH_MS = 60_000;

let seen: string | null = null;
const reads = new Set<() => void>();

/** The stamp of what is recorded, from the stream: a new one makes every endpoint that is shown be read at
 *  once. The first of a load does not, since everything was just read. */
export function dataStamped(stamp: string): void {
  const changed = seen !== null && seen !== stamp;
  seen = stamp;
  if (changed) readAgain();
}

/** Read everything that is shown now: after a change made on the screen itself. */
export function readAgain(): void {
  reads.forEach((read) => read());
}

/** Call `read` on every new stamp, until the returned function is called. */
export function onDataChange(read: () => void): () => void {
  reads.add(read);
  return () => void reads.delete(read);
}

export type Polled<T> = { data: T | null; error: string | null; at: Date | null };

/** One endpoint, read now, when the stream says that something was recorded, and every interval while the
 *  component is shown (the interval is what is left when the stream is down).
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
    const stop = onDataChange(load);
    return () => { cancelled = true; clearInterval(timer); stop(); };
  }, [path, intervalMs, again]);
  return polled;
}
