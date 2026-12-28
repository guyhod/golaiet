import { useMemo } from "react";
import { LineChart } from "echarts/charts";
import type { Series } from "../api";
import { Chart, echarts, paletteOf, seriesColours } from "../chart";
import { Name, type BodyProps } from "./Frame";
import { lineOption, written } from "./option";

echarts.use([LineChart]);

/** A value over time, a line for each name, under a key that names them and opens the ones that are trackers. */
export function LineBody({ component, open }: BodyProps) {
  const { series, left_out } = component.data as { series: Series[]; left_out: number };
  const colours = useMemo(seriesColours, []);
  const option = useMemo(() => lineOption(series, paletteOf(-1), colours), [series, colours]);
  return (
    <>
      <ul className="key">
        {series.map((each, place) => (
          <li key={`${each.slug} ${each.title}`}>
            <span className="swatch" style={{ background: colours[place] }} />
            <Name onOpen={open(each.slug)}>{each.title}</Name>
            <span className="muted">{each.latest ? written(each.latest.value, each.unit) : "—"}</span>
          </li>
        ))}
        {left_out > 0 && <li className="muted">and {left_out} more, not drawn</li>}
      </ul>
      <Chart className="chart" option={option} />
    </>
  );
}
