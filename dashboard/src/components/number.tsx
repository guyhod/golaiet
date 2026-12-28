import type { Opened, Series } from "../api";
import { formatDay, formatWhen } from "../api";
import type { BodyProps } from "./Frame";
import { changeOf, written } from "./option";

/** One tracker's latest value, large, with how far it moved in the window. */
export function NumberBody({ component, open }: BodyProps) {
  const [series] = (component.data as { trackers: Opened[]; series: Series[] }).series;
  if (!series?.latest) return null;
  const change = changeOf(series);
  return (
    <button className="headline" onClick={() => open(series.slug)}>
      <div><span className="figure">{written(series.latest.value)}</span> <span className="muted" dir="auto">{series.unit}</span></div>
      {change && (
        <div className="small">
          {change.by === 0 ? "unchanged" : `${change.by > 0 ? "▲ +" : "▼ "}${written(change.by)}`} <span className="muted">since {formatDay(change.since)}</span>
        </div>
      )}
      <div className="muted small">{formatWhen(series.latest.at)}</div>
    </button>
  );
}
