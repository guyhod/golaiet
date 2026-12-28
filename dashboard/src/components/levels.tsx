import type { Opened } from "../api";
import type { BodyProps } from "./Frame";

type Judged = { slug: string; title: string; level: string | null; level_rank: number; at: string | null };

/** The level each tracker was last judged at, one row for each. */
export function LevelsBody({ component, open }: BodyProps) {
  const { levels } = component.data as { trackers: Opened[]; levels: Judged[] };
  return (
    <ul className="rows">
      {levels.map((judged) => (
        <li key={judged.slug} className={`lvl-${judged.level_rank}`}>
          <button className="level-row" onClick={() => open(judged.slug)}>
            <span dir="auto">{judged.title}</span>
            <span className="level">{judged.level ?? "unjudged"}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
