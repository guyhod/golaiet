// What the components that draw numbers compute before drawing: pure, so Vitest covers it.
import type { Point, Series } from "../api";
import type { ChartOption, Palette } from "../chart";

/** A value as a component writes it: whole numbers in full, fractions to two places, small ones to three digits. */
export function written(value: number, unit = ""): string {
  const number = value !== 0 && Math.abs(value) < 1
    ? value.toLocaleString("en-US", { maximumSignificantDigits: 3 })
    : value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return unit ? `${number} ${unit}` : number;
}

/** How far the latest value is from the first one in the window; null before there are two. */
export function changeOf(series: Series): { by: number; since: string } | null {
  const [first] = series.points;
  if (!first?.at || !series.latest || series.points.length < 2) return null;
  // Rounded: 3.7 - 3.6 is 0.10000000000000009 to the machine.
  return { by: Number((series.latest.value - first.value).toPrecision(10)), since: first.at };
}

const tooltip = (palette: Palette) => ({ backgroundColor: palette.panel, borderColor: palette.line, textStyle: { color: palette.text } });
const pair = (point: Point) => [point.at, point.value];

/** A line for each name, in the order given; one point alone is drawn as a dot, since it makes no line. */
export function lineOption(series: Series[], palette: Palette, colours: string[]): ChartOption {
  const unit = series[0]?.unit ?? "";
  return {
    animation: false,
    grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", ...tooltip(palette), valueFormatter: (value: unknown) => (typeof value === "number" ? written(value, unit) : "—") },
    xAxis: { type: "time", axisLine: { lineStyle: { color: palette.line } }, axisLabel: { color: palette.muted, hideOverlap: true }, splitLine: { show: false } },
    yAxis: { type: "value", scale: true, splitNumber: 4, axisLabel: { color: palette.muted }, splitLine: { lineStyle: { color: palette.line } } },
    series: series.map((each, place) => ({
      type: "line", name: each.title, data: each.points.map(pair), showSymbol: each.points.length === 1, symbol: "circle", symbolSize: 8,
      lineStyle: { color: colours[place], width: 2 }, itemStyle: { color: colours[place] },
    })),
  };
}

/** The latest value of each name, the largest on top; a name with none is left out. One colour: the names tell them apart. */
export function barsOption(series: Series[], palette: Palette, colour: string): ChartOption {
  const valued = series.filter((each) => each.latest !== null).sort((a, b) => a.latest!.value - b.latest!.value);
  const unit = series[0]?.unit ?? "";
  return {
    animation: false,
    grid: { left: 8, right: 72, top: 8, bottom: 8, containLabel: true },
    tooltip: { trigger: "item", ...tooltip(palette), valueFormatter: (value: unknown) => (typeof value === "number" ? written(value, unit) : "—") },
    xAxis: { type: "value", show: false },
    yAxis: { type: "category", data: valued.map((each) => each.title), axisTick: { show: false }, axisLine: { lineStyle: { color: palette.line } },
      axisLabel: { color: palette.text, width: 140, overflow: "truncate" } },
    series: [{
      type: "bar", barMaxWidth: 24, itemStyle: { color: colour, borderRadius: [0, 4, 4, 0] }, data: valued.map((each) => each.latest!.value),
      label: { show: true, position: "right", color: palette.text, formatter: ({ value }: { value: number }) => written(value) },
    }],
  };
}

/** Tall enough for its bars. */
export function barsHeight(series: Series[]): string {
  return `${Math.max(4, series.filter((each) => each.latest !== null).length * 2.2 + 1)}rem`;
}

/** A cell of a table as it is written on the screen; a link is drawn by the table itself. */
export function cellText(cell: unknown, type: string, when: (iso: string) => string): string {
  if (cell === null || cell === undefined || cell === "") return "—";
  if (type === "time") return when(String(cell));
  if (typeof cell === "number") return written(cell);
  if (typeof cell === "boolean") return cell ? "yes" : "no";
  return String(cell);
}

/** Which way a text runs, by its first letter: Hebrew and Arabic from the right. */
export function directionOf(text: string): "rtl" | "ltr" {
  const [letter] = text.match(/\p{L}/u) ?? [""];
  return /[\u0590-\u08ff]/.test(letter) ? "rtl" : "ltr";
}
