// What the journal's view computes before drawing: pure, so Vitest covers it.
import type { Observation, Tracker } from "../../api";
import { cellText } from "../../components/option";

/** A field as the journal's subject names it; the server has checked it. */
type Field = { name: string; type: "number" | "text" | "bool" | "date"; label?: string; unit?: string };
export type Column = { name: string; heading: string; type: Field["type"] };

/** A column for each field of the journal, headed by its label and its unit. */
export function columnsOf(tracker: Tracker): Column[] {
  return (tracker.subject.fields as Field[]).map(({ name, type, label, unit }) => ({ name, type, heading: `${label ?? name}${unit ? ` (${unit})` : ""}` }));
}

/** What an entry holds under each column; a value that was not told is a dash. */
export function cellsOf(entry: Observation, columns: Column[]): string[] {
  return columns.map(({ name, type }) => cellText(entry.payload[name], type, String));
}
