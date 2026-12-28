import { useEffect, useMemo, useRef, useState } from "react";
import type { Map as MapLibreMap, MapLayerMouseEvent } from "maplibre-gl";
import type { Tracker, TrackerDetail } from "../api";
import { arrowOf, formatWhen, hostOf, trackerPath } from "../api";
import { usePolled } from "../polled";
import { boundsOfCountry } from "./globe/countries";
import { useScrolledTo } from "./Observations";
import { countryState, HEAT_RANK, LEGEND, LENSES, lensRanks, TREND_LEGEND, type Lens } from "./country";
import { createMap, fillLayerId, fitWorld, flyToCountry, paint, select, type ColourBy } from "./globe/createMap";

const COLOUR_BY: [ColourBy, string][] = [["level", "hottest lens"], ["score", "peace score"], ["trend", "trend"]];

/** The globe painted by every country tracker's level, with the record of the country picked on it, by a
 *  click or by the screen, beside it. params: the lens or the source a focus points at in that record. */
export function Globe({ shown, params, onShow }: { shown: string | null; params: Record<string, unknown>; onShow: (slug: string | null) => void }) {
  const polledTrackers = usePolled<Tracker[]>("/api/trackers");
  const countries = useMemo(() => (polledTrackers.data ?? []).filter((tracker) => tracker.kind === "country_risk"), [polledTrackers.data]);
  // The drawer lists sources; the desk's digests have none and belong to the News screen.
  const polledDetail = usePolled<TrackerDetail>(shown ? trackerPath(shown, "limit=100&sourced=true", params) : null);
  const detail = polledDetail.data;
  const error = polledDetail.error ?? polledTrackers.error;
  const containerRef = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const [colourBy, setColourBy] = useState<ColourBy>("level");
  const byNumeric = useMemo(
    () => new Map(countries.map((country) => [String(country.subject.numeric), country])),
    [countries],
  );
  const byNumericRef = useRef(byNumeric);
  byNumericRef.current = byNumeric;

  useEffect(() => {
    const created = createMap(containerRef.current!);
    created.once("load", () => setMap(created));
    const onResize = () => fitWorld(created);
    created.on("resize", onResize);
    return () => { created.remove(); setMap(null); };
  }, []);

  useEffect(() => {
    if (!map) return;
    paint(map, countries.map((country) => ({
      numeric: String(country.subject.numeric), level_rank: country.level_rank,
      peace_score: countryState(country)?.peace_score ?? null,
      trend: countryState(country)?.trend ?? null,
      lens_ranks: lensRanks(country),
    })), colourBy);
  }, [map, countries, colourBy]);

  useEffect(() => {
    if (!map) return;
    const onClick = (event: MapLayerMouseEvent) => {
      const numeric = event.features?.[0]?.properties.numeric;
      const tracker = typeof numeric === "string" ? byNumericRef.current.get(numeric) : undefined;
      if (tracker) onShow(tracker.slug);
    };
    const onMove = (event: MapLayerMouseEvent) => {
      const numeric = event.features?.[0]?.properties.numeric;
      map.getCanvas().style.cursor = typeof numeric === "string" && byNumericRef.current.has(numeric) ? "pointer" : "";
    };
    map.on("click", fillLayerId, onClick);
    map.on("mousemove", fillLayerId, onMove);
    return () => { map.off("click", fillLayerId, onClick); map.off("mousemove", fillLayerId, onMove); };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    if (!detail) {
      select(map, null);
      return;
    }
    const numeric = String(detail.subject.numeric);
    select(map, numeric);
    const bounds = boundsOfCountry(numeric);
    if (bounds) flyToCountry(map, bounds);
  }, [map, detail]);

  // The globe is coloured by the lens in question, so the country is seen beside the others on it.
  useEffect(() => {
    if (typeof params.lens === "string") setColourBy(`lens:${params.lens}`);
  }, [params]);
  const source = useScrolledTo<HTMLLIElement>(detail ? params.observation : null);

  const state = detail ? countryState(detail) : undefined;

  return (
    <div className="globe">
      <div className="globe-map">
        <div ref={containerRef} className="globe-canvas" />
        <div className="legend">
          <div className="colour-by" role="radiogroup" aria-label="colour by">
            {COLOUR_BY.map(([choice, word]) => (
              <button key={choice} role="radio" aria-checked={colourBy === choice} className={colourBy === choice ? "on" : ""} onClick={() => setColourBy(choice)}>
                {word}
              </button>
            ))}
          </div>
          <div className="colour-by" role="radiogroup" aria-label="colour by lens">
            {LENSES.map(([key, word]) => (
              <button key={key} role="radio" aria-checked={colourBy === `lens:${key}`} className={colourBy === `lens:${key}` ? "on" : ""} onClick={() => setColourBy(`lens:${key}`)}>
                {word}
              </button>
            ))}
          </div>
          {colourBy === "level" || colourBy.startsWith("lens:") ? (
            <ul>
              {LEGEND.map(([rank, word, meaning]) => (
                <li key={word} className={`lvl-${rank}`}><span className="swatch" />{word} <span className="muted">{meaning}</span></li>
              ))}
            </ul>
          ) : colourBy === "trend" ? (
            <ul>
              {TREND_LEGEND.map(([word, meaning]) => (
                <li key={word} className={`trend-${word}`}><span className="swatch" />{word} <span className="muted">{meaning}</span></li>
              ))}
            </ul>
          ) : (
            <div className="score-scale">
              <div className="score-gradient" />
              <div className="score-ends muted"><span>0 · at war</span><span>50</span><span>100 · at peace</span></div>
              <div className="muted">how peaceful the country is as a whole, judged with the conflicts</div>
            </div>
          )}
        </div>
      </div>
      <aside className="record">
        {shown ? (
          <div className="feed-head">
            <h1>{detail?.title ?? shown}</h1>
            <span className={`level lvl-${detail?.level_rank ?? -1}`}>{detail?.level ?? "unjudged"}</span>
            <button className="close" onClick={() => onShow(null)} aria-label="close">×</button>
          </div>
        ) : (
          <p className="muted">Click a country for its record.</p>
        )}
        {error && <p className="empty">{error}</p>}
        {detail && !state && <p className="muted">No judgment yet; the first research run writes one.</p>}
        {detail && state && (
          <>
            <section className="score">
              <div className="score-head">
                <div><span className="section-label">Peace score</span><div className="score-value">{state.peace_score}<span className="muted">/100</span></div></div>
                {state.trend && (
                  <span className={`trend trend-${state.trend}`}>
                    {arrowOf(state.trend)} {state.trend}
                    {state.peace_score_change ? ` (${state.peace_score_change > 0 ? "+" : ""}${state.peace_score_change})` : ""}
                  </span>
                )}
              </div>
              <div className="score-bar"><div style={{ width: `${state.peace_score}%` }} /></div>
              <p>{state.peace_score_reason}</p>
              <div className="muted small">judged {formatWhen(detail.latest_assessment!.at)}</div>
            </section>
            <section><span className="section-label">Overview</span><p>{state.overview}</p></section>
            <section><span className="section-label">Outlook · 12–24 months</span><p>{state.outlook}</p></section>
            <section>
              <span className="section-label">Lenses</span>
              {state.lenses
                ? LENSES.map(([key, word]) => state.lenses![key] && <LensCard key={`${key}:${params.lens === key}`} word={word} lens={state.lenses![key]} shown={params.lens === key} />)
                : <p className="muted">Judged before the lenses; the next run fills them.</p>}
            </section>
            <section>
              <span className="section-label">Sources · {detail.recent_observations.length}</span>
              <ul className="sources">
                {detail.recent_observations.map((observation) => (
                  <li key={observation.id} ref={observation.id === params.observation ? source : undefined} aria-current={observation.id === params.observation || undefined}>
                    <a href={observation.source_url} target="_blank" rel="noreferrer">{String(observation.payload.title ?? hostOf(observation.source_url))}</a>
                    <span className="muted small"> {hostOf(observation.source_url)} · {formatWhen(observation.observed_at)}</span>
                  </li>
                ))}
              </ul>
            </section>
          </>
        )}
      </aside>
    </div>
  );
}

function LensCard({ word, lens, shown }: { word: string; lens: Lens; shown: boolean }) {
  const [open, setOpen] = useState(shown);
  const card = useScrolledTo<HTMLElement>(shown || null);
  return (
    <article ref={card} aria-current={shown || undefined} className={`lens lvl-${HEAT_RANK[lens.heat] ?? -1}`}>
      <button className="lens-title" onClick={() => setOpen(!open)}>{word}</button>
      <div className="small">
        <span className="level">{lens.heat}</span>
        {lens.latest_event && <> · latest event {lens.latest_event}</>}
        {lens.held_until && <span className="muted"> · held until {lens.held_until}</span>}
        {lens.muslim_share != null && <> · Muslims {lens.muslim_share}% of the population</>}
      </div>
      <p className="small">{lens.summary}</p>
      {open && (
        <div className="lens-detail small">
          <p>{lens.detail}</p>
          <ul className="sources">
            {lens.source_urls.map((url) => <li key={url}><a href={url} target="_blank" rel="noreferrer">{hostOf(url)}</a></li>)}
          </ul>
        </div>
      )}
    </article>
  );
}
