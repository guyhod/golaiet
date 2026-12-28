import { formatDay } from "../api";
import { Name, type BodyProps } from "./Frame";
import { Link } from "./Link";

type Item = { id: number | null; slug: string | null; title: string; at: string | null; url: string; text: string };

/** Texts one under the other, each with its day, its source and whom it is about; a focus marks one of them. */
export function ListBody({ component, open, pointed }: BodyProps) {
  const { items } = component.data as { items: Item[] };
  return (
    <ul className="rows">
      {items.map((item, place) => (
        <li key={item.id ?? place} aria-current={(item.id !== null && pointed.observation === item.id) || (item.slug && pointed.tracker === item.slug) ? "true" : undefined}>
          <p dir="auto">{item.text}</p>
          <div className="muted small parts">
            {item.at && <span>{formatDay(item.at)}</span>}
            {item.url && <Link url={item.url} />}
            {item.title && <Name onOpen={open(item.slug)}>{item.title}</Name>}
          </div>
        </li>
      ))}
    </ul>
  );
}
