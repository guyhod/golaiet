import { describe, expect, it } from "vitest";
import type { Series } from "../api";
import { barsOption, cellText, changeOf, lineOption, written } from "./option";

const palette = { text: "#fff", muted: "#888", line: "#333", panel: "#111", level: "#2563eb" };
const series = (slug: string, ...values: number[]): Series => {
  const points = values.map((value, day) => ({ at: `2026-10-0${day + 1}T09:00:00Z`, value }));
  return { slug, title: slug.toUpperCase(), unit: "ILS", points, latest: points[points.length - 1] ?? null };
};

describe("written", () => {
  it("keeps what a number needs and no more", () => {
    expect([written(12345), written(3.6789, "ILS"), written(0.012345), written(0), written(-2.5)]).toEqual(["12,345", "3.68 ILS", "0.0123", "0", "-2.5"]);
  });
});

describe("changeOf", () => {
  it("runs from the first point in the window to the latest", () => {
    expect(changeOf(series("rate", 3.6, 3.9, 3.7))).toEqual({ by: 0.1, since: "2026-10-01T09:00:00Z" });
  });
  it("says nothing on one point or none", () => {
    expect(changeOf(series("rate", 3.6))).toBeNull();
    expect(changeOf(series("rate"))).toBeNull();
  });
});

type Line = { name: string; data: unknown[]; showSymbol: boolean; lineStyle: { color: string } };

describe("lineOption", () => {
  it("draws a line for each tracker in the fixed colours", () => {
    const lines = lineOption([series("a", 1, 2), series("b", 5)], palette, ["#one", "#two"]).series as Line[];
    expect(lines.map((line) => [line.name, line.lineStyle.color])).toEqual([["A", "#one"], ["B", "#two"]]);
    expect(lines[0].data).toEqual([["2026-10-01T09:00:00Z", 1], ["2026-10-02T09:00:00Z", 2]]);
  });
  it("shows a single point as a dot", () => {
    const lines = lineOption([series("a", 1, 2), series("b", 5)], palette, ["#one", "#two"]).series as Line[];
    expect(lines.map((line) => line.showSymbol)).toEqual([false, true]);
  });
});

describe("barsOption", () => {
  it("puts the largest last, which the chart draws on top, and leaves out a tracker without a value", () => {
    const option = barsOption([series("a", 5), series("b"), series("c", 2)], palette, "#one");
    expect((option.yAxis as { data: string[] }).data).toEqual(["C", "A"]);
    expect((option.series as { data: number[] }[])[0].data).toEqual([2, 5]);
  });
});

describe("cellText", () => {
  it("writes a cell by what it holds, and a dash for nothing", () => {
    const when = (iso: string) => `at ${iso}`;
    expect([cellText(1234.567, "number", when), cellText(null, "number", when), cellText("2026-10-01", "time", when), cellText(true, "bool", when), cellText("<b>x</b>", "text", when)])
      .toEqual(["1,234.57", "—", "at 2026-10-01", "yes", "<b>x</b>"]);
  });
});
