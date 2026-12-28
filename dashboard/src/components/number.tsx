import type { Series } from "../api";
import { formatDay, formatWhen } from "../api";
import type { BodyProps } from "./Frame";
import { changeOf, written } from "./option";

/** One value, large, with how far it moved in the window. */
export function NumberBody({ component, open }: BodyProps) {
  const [series] = (component.data as { series: Series[] }).series;
  if (!series?.latest) return <p className="muted small">No number yet.</p>;
  const change = changeOf(series);
  const drawn = (
    <>
      <div><span className="figure">{written(series.latest.value)}</span> <span className="muted" dir="auto">{series.unit}</span></div>
      {change && (
        <div className="small">
          {change.by === 0 ? "unchanged" : `${change.by > 0 ? "▲ +" : "▼ "}${written(change.by)}`} <span className="muted">since {formatDay(change.since)}</span>
        </div>
      )}
      {series.latest.at && <div className="muted small">{formatWhen(series.latest.at)}</div>}
    </>
  );
  const onOpen = open(series.slug);
  return onOpen ? <button className="headline" onClick={onOpen}>{drawn}</button> : <div className="headline">{drawn}</div>;
}
