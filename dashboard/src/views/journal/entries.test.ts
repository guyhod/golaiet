import { expect, it } from "vitest";
import type { Observation, Tracker } from "../../api";
import { cellsOf, columnsOf } from "./entries";

const sleep = { subject: { fields: [{ name: "hours", type: "number", label: "שעות", unit: "h" }, { name: "dream", type: "text" }, { name: "alarm", type: "bool" }] } } as unknown as Tracker;
const entry = (payload: Record<string, unknown>) => ({ payload }) as Observation;

it("heads a column by its label and unit, and by its name without a label", () => {
  expect(columnsOf(sleep).map((column) => column.heading)).toEqual(["שעות (h)", "dream", "alarm"]);
});

it("shows a value that was not told as a dash, and zero and no as what they are", () => {
  const columns = columnsOf(sleep);
  expect(cellsOf(entry({ hours: 6.5, replaces: 4 }), columns)).toEqual(["6.5", "—", "—"]);
  expect(cellsOf(entry({ hours: 0, dream: "a boat", alarm: false }), columns)).toEqual(["0", "a boat", "no"]);
});
