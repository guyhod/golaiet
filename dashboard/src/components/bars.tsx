import { useMemo } from "react";
import { BarChart } from "echarts/charts";
import type { Series } from "../api";
import { Chart, echarts, paletteOf, seriesColours } from "../chart";
import type { BodyProps } from "./Frame";
import { barsHeight, barsOption } from "./option";

echarts.use([BarChart]);

/** One value for each name side by side, the largest on top. */
export function BarsBody({ component }: BodyProps) {
  const { series, left_out } = component.data as { series: Series[]; left_out: number };
  const option = useMemo(() => barsOption(series, paletteOf(-1), seriesColours()[0]), [series]);
  const unit = series[0]?.unit;
  return (
    <>
      {unit && <span className="muted small" dir="auto">{unit}</span>}
      <div style={{ flex: "none", height: barsHeight(series), display: "flex" }}><Chart className="bars" option={option} /></div>
      {left_out > 0 && <p className="muted small">and {left_out} smaller, not drawn</p>}
    </>
  );
}
