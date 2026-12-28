import { useMemo } from "react";
import { LineChart } from "echarts/charts";
import type { Opened, Series } from "../api";
import { Chart, echarts, paletteOf, seriesColours } from "../chart";
import type { BodyProps } from "./Frame";
import { lineOption, written } from "./option";

echarts.use([LineChart]);

/** A value over time, a line for each tracker, under a key that names them and opens them. */
export function LineBody({ component, open }: BodyProps) {
  const { series } = component.data as { trackers: Opened[]; series: Series[] };
  const colours = useMemo(seriesColours, []);
  const option = useMemo(() => lineOption(series, paletteOf(-1), colours), [series, colours]);
  return (
    <>
      <ul className="key">
        {series.map((each, place) => (
          <li key={each.slug}>
            <button onClick={() => open(each.slug)}>
              <span className="swatch" style={{ background: colours[place] }} />
              <span dir="auto">{each.title}</span>
              <span className="muted">{each.latest ? written(each.latest.value, each.unit) : "—"}</span>
            </button>
          </li>
        ))}
      </ul>
      {series.some((each) => each.points.length)
        ? <Chart className="chart" option={option} />
        : <p className="muted small">Nothing recorded in the last {String(component.config.days)} days.</p>}
    </>
  );
}
