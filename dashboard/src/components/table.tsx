import { formatWhen } from "../api";
import { Name, type BodyProps } from "./Frame";
import { Link } from "./Link";
import { cellText } from "./option";

type Data = {
  columns: { heading: string; type: string }[];
  rows: { id: number | null; slug: string | null; cells: unknown[] }[];
};

/** Whatever columns the source has, under their headings. The first cell of a row about a tracker opens it, and a
 *  focus marks a row. The first heading's language decides which way the whole table runs, so that a value stands
 *  under its heading whatever language it is in. */
export function TableBody({ component, open, pointed }: BodyProps) {
  const { columns, rows } = component.data as Data;
  return (
    <div className="table" dir="auto">
      <table>
        <thead>
          <tr>{columns.map((column, place) => <th key={place} className={column.type === "number" ? "number" : ""}>{column.heading}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, line) => (
            <tr key={row.id ?? line} aria-current={(row.id !== null && pointed.observation === row.id) || (row.slug && pointed.tracker === row.slug) ? "true" : undefined}>
              {row.cells.map((cell, place) => {
                const { type } = columns[place];
                if (type === "link" && cell) return <td key={place}><Link url={String(cell)} /></td>;
                const text = cellText(cell, type, formatWhen);
                return <td key={place} className={type === "number" ? "number" : ""}>{place === 0 ? <Name onOpen={open(row.slug)}><bdi>{text}</bdi></Name> : <bdi>{text}</bdi>}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
