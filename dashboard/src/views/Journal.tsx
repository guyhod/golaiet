import type { TrackerDetail } from "../api";
import { formatWhen, trackerPath } from "../api";
import { usePolled } from "../polled";
import { cellsOf, columnsOf } from "./journal/entries";
import { useScrolledTo } from "./Observations";
import type { ViewProps } from "./index";

/** A journal: its entries newest first, a column for each of its own fields and the words they were told in. */
export function Journal({ slug, params, onClose }: ViewProps) {
  const { data: detail, error } = usePolled<TrackerDetail>(trackerPath(slug, "limit=100", params));
  const entries = detail?.recent_observations ?? [];
  const pointed = useScrolledTo<HTMLTableRowElement>(entries.some((entry) => entry.id === params.observation) ? params.observation : null);

  if (error) return <p className="empty">Cannot load {slug}: {error}</p>;
  if (!detail) return <p className="empty">Loading {slug}…</p>;
  const columns = columnsOf(detail);

  return (
    <article className="feed journal">
      <div className="feed-head">
        <h1 dir="auto">{detail.title}</h1>
        <button className="close" onClick={onClose} aria-label="close">×</button>
      </div>
      <p className="brief" dir="auto">{detail.brief}</p>
      {entries.length ? (
        <div className="table" dir="auto">
          <table>
            <thead>
              <tr>
                <th aria-label="when" />
                {columns.map((column) => <th key={column.name} className={column.type === "number" ? "number" : ""}>{column.heading}</th>)}
                <th aria-label="words" />
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id} ref={entry.id === params.observation ? pointed : undefined} aria-current={entry.id === params.observation || undefined}>
                  <td className="muted"><bdi>{formatWhen(entry.observed_at)}</bdi></td>
                  {cellsOf(entry, columns).map((text, place) => <td key={columns[place].name} className={columns[place].type === "number" ? "number" : ""}><bdi>{text}</bdi></td>)}
                  <td><bdi>{entry.summary}</bdi></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="muted">Nothing recorded yet.</p>}
      {detail.observations > entries.length && <p className="muted small">The newest {entries.length} of {detail.observations} entries.</p>}
    </article>
  );
}
