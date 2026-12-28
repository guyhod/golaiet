import { useMemo } from "react";
import { BarChart } from "echarts/charts";
import type { Opened, Series } from "../api";
import { Chart, echarts, paletteOf, seriesColours } from "../chart";
import type { BodyProps } from "./Frame";
import { barsHeight, barsOption } from "./option";

echarts.use([BarChart]);

/** The latest value of several trackers side by side, the largest on top. */
export function BarsBody({ component }: BodyProps) {
  const { series } = component.data as { trackers: Opened[]; series: Series[] };
  const option = useMemo(() => barsOption(series, paletteOf(-1), seriesColours()[0]), [series]);
  const unit = series.find((each) => each.latest)?.unit;
  return (
    <>
      {unit && <span className="muted small" dir="auto">{unit}</span>}
      <div style={{ height: barsHeight(series), display: "flex" }}><Chart className="bars" option={option} /></div>
    </>
  );
}
