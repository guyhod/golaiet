import { CampaignMap } from "../stations/CampaignMap";
import type { Campaign } from "../stations/types";
import type { BodyProps } from "./Frame";

type Lane = Pick<Campaign, "id" | "title" | "tracks" | "burning" | "focus">;

/** One campaign on the map that the Life screen draws too, which has one size: where the component is narrower it scrolls sideways.
 *  A click on a station or on the title opens the campaign, and a focus marks its title. */
export function CampaignmapBody({ component, open, pointed }: BodyProps) {
  const { lane } = component.data as { lane: Lane };
  if (!lane.tracks.some((track) => track.stations?.length)) return <p className="muted small">This campaign has no stations yet.</p>;
  return (
    <div style={{ overflow: "auto", minHeight: 0 }} tabIndex={0} role="group" aria-label={`Stations of ${lane.title}`}>
      <CampaignMap lanes={[{ ...lane, short: lane.title, _wide: true, _meta: "" }]} onSelect={open(lane.id)} selected={pointed.tracker === lane.id ? { campaign: lane.id } : null} />
    </div>
  );
}
