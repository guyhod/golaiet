import { useMemo } from "react";
import { BarChart, LineChart } from "echarts/charts";
import type { Series, Widget } from "../api";
import { formatDay, formatWhen, hostOf } from "../api";
import { Chart, echarts, paletteOf, seriesColours } from "../chart";
import { Module } from "../Module";
import { usePolled } from "../polled";
import { barsHeight, barsOption, changeOf, lineOption, written } from "./board/option";

echarts.use([BarChart, LineChart]);

// The board fills as a conversation adds to it, so it is read more often than the other screens.
const REFRESH_MS = 15_000;

type OnOpen = (tracker: { slug: string; view: string }) => void;
type BodyProps = { widget: Widget; open: (slug: string) => void };

/** The widgets asked for in a conversation, in their order. A click on a tracker's name or figure opens the tracker,
 *  and one on a widget's title enlarges the widget; so does a focus from a conversation (`shown`). */
export function Board({ shown, onShow, onOpen }: { shown: string | null; onShow: (slug: string | null) => void; onOpen: OnOpen }) {
  const { data: widgets, error } = usePolled<Widget[]>("/api/widgets", REFRESH_MS);
  if (!widgets) return <p className="empty">{error ? `Cannot load the board: ${error}` : "Loading the board…"}</p>;
  if (!widgets.length) return <p className="empty">No widgets yet. Ask Golaiet for one, for example “add a widget with the dollar rate”.</p>;
  const enlarged = widgets.find((widget) => widget.slug === shown);
  return (
    <>
      <div className="board">
        {widgets.map((widget) => (
          <section key={widget.slug} className={widget.wide ? "widget wide" : "widget"} aria-label={widget.title}>
            <h2 dir="auto"><button onClick={() => onShow(widget.slug)}>{widget.title}</button></h2>
            <Body widget={widget} onOpen={onOpen} />
          </section>
        ))}
      </div>
      {enlarged && (
        <Module wide={false} onClose={() => onShow(null)}>
          <div className="widget enlarged">
            <div className="feed-head">
              <h1 dir="auto">{enlarged.title}</h1>
              <button className="close" onClick={() => onShow(null)} aria-label="close">×</button>
            </div>
            <Body widget={enlarged} onOpen={onOpen} />
          </div>
        </Module>
      )}
    </>
  );
}

function Body({ widget, onOpen }: { widget: Widget; onOpen: OnOpen }) {
  const Drawn = BODIES[widget.kind];
  const open = (slug: string) => {
    const tracker = widget.trackers.find((candidate) => candidate.slug === slug);
    if (tracker) onOpen(tracker);
  };
  return <Drawn widget={widget} open={open} />;
}

const Nothing = () => <p className="muted small">Nothing recorded yet. It fills after the tracker's next run.</p>;

function NumberBody({ widget, open }: BodyProps) {
  const [series] = widget.series;
  if (!series?.latest) return <Nothing />;
  const change = changeOf(series);
  return (
    <button className="headline" onClick={() => open(series.slug)}>
      <div><span className="figure">{written(series.latest.value)}</span> <span className="muted" dir="auto">{series.unit}</span></div>
      {change && (
        <div className="small">
          {change.by === 0 ? "unchanged" : `${change.by > 0 ? "▲ +" : "▼ "}${written(change.by)}`} <span className="muted">since {formatDay(change.since)}</span>
        </div>
      )}
      <div className="muted small">{formatWhen(series.latest.at)}</div>
    </button>
  );
}

function LineBody({ widget, open }: BodyProps) {
  const colours = useMemo(seriesColours, []);
  const option = useMemo(() => lineOption(widget.series, paletteOf(-1), colours), [widget.series, colours]);
  if (!widget.series.some((series) => series.latest)) return <Nothing />;
  return (
    <>
      <ul className="key">
        {widget.series.map((series, place) => (
          <li key={series.slug}>
            <button onClick={() => open(series.slug)}>
              <span className="swatch" style={{ background: colours[place] }} />
              <span dir="auto">{series.title}</span>
              <span className="muted">{series.latest ? written(series.latest.value, series.unit) : "—"}</span>
            </button>
          </li>
        ))}
      </ul>
      {widget.series.some((series) => series.points.length)
        ? <Chart className="chart" option={option} />
        : <p className="muted small">Nothing recorded in the last {widget.options.days} days.</p>}
    </>
  );
}

function BarsBody({ widget }: BodyProps) {
  const option = useMemo(() => barsOption(widget.series, paletteOf(-1), seriesColours()[0]), [widget.series]);
  const valued: Series[] = widget.series.filter((series) => series.latest);
  if (!valued.length) return <Nothing />;
  return (
    <>
      {valued[0].unit && <span className="muted small" dir="auto">{valued[0].unit}</span>}
      <div style={{ height: barsHeight(widget.series), display: "flex" }}><Chart className="bars" option={option} /></div>
    </>
  );
}

function LevelsBody({ widget, open }: BodyProps) {
  return (
    <ul className="rows">
      {widget.levels.map((judged) => (
        <li key={judged.slug} className={`lvl-${judged.level_rank}`}>
          <button className="level-row" onClick={() => open(judged.slug)}>
            <span dir="auto">{judged.title}</span>
            <span className="level">{judged.level ?? "unjudged"}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function ListBody({ widget, open }: BodyProps) {
  if (!widget.news.length) return <Nothing />;
  return (
    <ul className="rows">
      {widget.news.map((item) => (
        <li key={item.id}>
          <p dir="auto">{item.summary}</p>
          <div className="muted small">
            {formatDay(item.observed_at)}
            {item.source_url && <> · <a href={item.source_url} target="_blank" rel="noreferrer">{hostOf(item.source_url)}</a></>}
            {widget.trackers.length > 1 && <> · <button onClick={() => open(item.slug)} dir="auto">{item.title}</button></>}
          </div>
        </li>
      ))}
    </ul>
  );
}

const BODIES = { number: NumberBody, line: LineBody, bars: BarsBody, levels: LevelsBody, list: ListBody };
