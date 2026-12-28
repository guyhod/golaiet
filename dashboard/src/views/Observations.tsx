import { useEffect, useRef } from "react";
import type { Observation } from "../api";
import { formatDay, hostOf } from "../api";

/** Observations newest first, each with its date, source and payload; the ones a judgment relied on are marked.
 *  The one a focus points at is brought into view and stands out. */
export function Observations({ observations, evidenceIds = [], shownId, empty = "Nothing observed yet." }:
  { observations: Observation[]; evidenceIds?: number[]; shownId?: unknown; empty?: string }) {
  const shown = useScrolledTo<HTMLLIElement>(observations.some((observation) => observation.id === shownId) ? shownId : null);
  return (
    <ol className="observations">
      {observations.map((observation) => (
        <li key={observation.id} ref={observation.id === shownId ? shown : undefined} aria-current={observation.id === shownId || undefined} className={evidenceIds.includes(observation.id) ? "evidence" : ""}>
          <div className="when">{formatDay(observation.observed_at)}</div>
          <div>
            <p>{observation.summary}</p>
            <div className="muted small">
              {observation.source_url && (
                <a href={observation.source_url} target="_blank" rel="noreferrer">{hostOf(observation.source_url)}</a>
              )}
              {Object.entries(observation.payload)
                .filter(([, value]) => value != null && value !== "")
                .map(([key, value]) => (
                  <span key={key} className="chip">{key}: {String(value)}</span>
                ))}
            </div>
          </div>
        </li>
      ))}
      {!observations.length && <li className="muted">{empty}</li>}
    </ol>
  );
}

/** A ref for the element a focus points at: brought into view once it is there, and again when the focus moves. */
export function useScrolledTo<T extends HTMLElement>(target: unknown) {
  const element = useRef<T>(null);
  useEffect(() => {
    if (target != null) element.current?.scrollIntoView({ block: "center" });
  }, [target]);
  return element;
}
