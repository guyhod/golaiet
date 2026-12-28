import type { Opened } from "../api";
import { formatDay, hostOf } from "../api";
import type { BodyProps } from "./Frame";

type Item = { id: number; slug: string; title: string; observed_at: string; source_url: string; summary: string };

/** The newest observations of its trackers; a focus marks one of them. */
export function ListBody({ component, open, pointed }: BodyProps) {
  const { trackers, news } = component.data as { trackers: Opened[]; news: Item[] };
  return (
    <ul className="rows">
      {news.map((item) => (
        <li key={item.id} aria-current={pointed.observation === item.id ? "true" : undefined}>
          <p dir="auto">{item.summary}</p>
          <div className="muted small">
            {formatDay(item.observed_at)}
            {item.source_url && <> · <a href={item.source_url} target="_blank" rel="noreferrer">{hostOf(item.source_url)}</a></>}
            {trackers.length > 1 && <> · <button onClick={() => open(item.slug)} dir="auto">{item.title}</button></>}
          </div>
        </li>
      ))}
    </ul>
  );
}
