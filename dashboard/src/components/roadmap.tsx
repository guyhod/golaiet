import { useEffect, useRef } from "react";
import { StationMap } from "../stations/StationMap";
import type { Roadmap } from "../stations/types";
import type { BodyProps } from "./Frame";

type Lane = Pick<Roadmap, "id" | "title" | "tracks" | "burning" | "focus">;

/** One roadmap on the map that the Life screen draws too, which has one size: where the component is narrower it
 *  scrolls sideways. A click on a station or on the title opens the roadmap. A focus marks the roadmap's title, or
 *  one of its stations, which is then scrolled into sight inside the component. */
export function RoadmapBody({ component, open, pointed }: BodyProps) {
  const { lane } = component.data as { lane: Lane };
  const box = useRef<HTMLDivElement>(null);
  const station = typeof pointed.station === "string" ? pointed.station : undefined;
  // `pointed` is a new object for every focus, so a second one on the same station scrolls again.
  useEffect(() => {
    const marked = station && box.current?.querySelector("[aria-current]");
    if (!marked || !box.current) return;
    const [at, seen] = [marked.getBoundingClientRect(), box.current.getBoundingClientRect()];
    box.current.scrollBy({ left: at.left + at.width / 2 - seen.left - seen.width / 2, top: at.top + at.height / 2 - seen.top - seen.height / 2, behavior: "smooth" });
  }, [station && pointed]);
  if (!lane.tracks.some((track) => track.stations?.length)) return <p className="muted small">This roadmap has no stations yet.</p>;
  return (
    <div ref={box} style={{ overflow: "auto", minHeight: 0 }} tabIndex={0} role="group" aria-label={`Stations of ${lane.title}`}>
      <StationMap lanes={[{ ...lane, short: lane.title, _wide: true, _meta: "" }]} onSelect={open(lane.id)}
        selected={station || pointed.tracker === lane.id ? { roadmap: lane.id, station } : null} />
    </div>
  );
}
