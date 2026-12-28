import type { BodyProps } from "./Frame";

type Judged = { slug: string | null; title: string; level: string | null; level_rank: number; at: string | null };

/** A level for each name, one row each, coloured by how hot it is; a focus marks one tracker's row. */
export function LevelsBody({ component, open, pointed }: BodyProps) {
  const { levels } = component.data as { levels: Judged[] };
  return (
    <ul className="rows">
      {levels.map((judged, place) => {
        const onOpen = open(judged.slug);
        const row = (
          <>
            <span dir="auto">{judged.title}</span>
            <span className="level">{judged.level ?? "unjudged"}</span>
          </>
        );
        return (
          <li key={judged.slug ?? place} className={`lvl-${judged.level_rank}`} aria-current={judged.slug && pointed.tracker === judged.slug ? "true" : undefined}>
            {onOpen ? <button className="level-row" onClick={onOpen}>{row}</button> : <div className="level-row">{row}</div>}
          </li>
        );
      })}
    </ul>
  );
}
