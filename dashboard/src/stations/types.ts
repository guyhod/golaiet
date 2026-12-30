// What the station map draws: a campaign's tracks and the stations along them, as the API gives them.

export type StationState = "passed" | "current" | "ahead" | "proposed" | "decision" | "ref";

export interface Station {
  id: string;
  label: string;
  state: StationState;
  date?: string;
  check?: string;
  note?: string;
  rank?: number;
  burning?: boolean;
  burning_why?: string;
  burning_title?: string;
  focus?: boolean;
  focus_why?: string;
  focus_title?: string;
  options?: string[];
  requires?: string[];
  join?: "or" | "and";
  join_next?: "or" | "and";
  ref?: string; // "campaignId.stationId"
}

export interface Track {
  caption?: string;
  mini?: boolean;
  stations?: Station[];
}

export interface Campaign {
  id: string;
  title: string;
  short: string;
  check?: string;
  target_by?: string;
  note?: string;
  focus?: boolean;
  focus_rank?: number;
  focus_why?: string;
  burning?: boolean;
  burning_since?: string;
  burning_why?: string;
  layout?: "wide" | "card";
  path?: string;
  tracks: Track[];
  _wide: boolean;
  _meta: string;
}
