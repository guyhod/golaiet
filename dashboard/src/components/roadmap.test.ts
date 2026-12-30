import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import type { Component } from "../api";
import type { Track } from "../stations/types";
import { RoadmapBody } from "./roadmap";

const tracks: Track[] = [
  { caption: "Hull", stations: [{ id: "paint", label: "Paint it", state: "passed", date: "2031-03-04" }] },
  { caption: "Sails", stations: [
    { id: "sew", label: "Sew the sail", state: "current" },
    { id: "route", label: "Pick a route", state: "decision", rank: 2, options: ["North", "South"], requires: ["paint", "pack"] },
    { id: "setup", label: "Set up", state: "ahead", rank: 3 },
  ] },
  { caption: "Crew", stations: [{ id: "pack", label: "Pack", state: "ahead" }] },
];

function drawn(given: Track[], pointed = {}): string {
  const component: Component = {
    slug: "map", title: "Map", type: "roadmap", width: 4, height: "auto", trackers: [{ slug: "boat", view: "campaign_map" }], empty: false,
    error: null, written_at: null, missing: [], more: false, data: { lane: { id: "boat", title: "Boat", tracks: given, burning: false, focus: false } },
  };
  return renderToStaticMarkup(createElement(RoadmapBody, { component, open: () => vi.fn(), pointed }));
}
const dashed = (html: string) => (html.match(/<path[^>]*stroke-dasharray/g) ?? []).length;

it("draws every station, and a line into the decision from each track it requires", () => {
  const html = drawn(tracks);
  for (const words of ["Paint it", "Sew the sail", "Pick a route", "Set up", "Pack", "North · South", "HULL", "SAILS", "CREW"]) expect(html).toContain(words);
  expect(html.match(/<path/g)).toHaveLength(2);
  expect(dashed(html)).toBe(0);
});

it("dashes the lines when one of the required stations is enough", () => {
  const either = tracks.map((track) => ({ ...track, stations: track.stations?.map((station) => (station.id === "route" ? { ...station, join: "or" as const } : station)) }));
  expect(dashed(drawn(either))).toBe(2);
});

it("marks the campaign that a focus points at", () => {
  const mark = 'stroke-dasharray="3 3"';
  expect(drawn(tracks)).not.toContain(mark);
  expect(drawn(tracks, { tracker: "boat" })).toContain(mark);
  expect(drawn(tracks, { tracker: "boat" })).not.toContain("aria-current");
});

it("marks the one station that a focus points at, and not the campaign", () => {
  const html = drawn(tracks, { station: "route" });
  expect(html.match(/aria-current="true"/g)).toHaveLength(1);
  expect(html.split('aria-current="true"')[1]).toMatch(/^[^>]*>.*?Pick a route/);
  expect(html).not.toContain('stroke-dasharray="3 3"');
  expect(drawn(tracks, { station: "gone" })).not.toContain("aria-current");
});

it("marks a station of a small row too", () => {
  const gate: Track = { caption: "Gate", mini: true, stations: [{ id: "ask", label: "Ask the harbour", state: "ahead" }] };
  expect(drawn([...tracks, gate], { station: "ask" })).toMatch(/<circle[^>]*aria-current="true"/);
});

it("says so when there are no stations", () => {
  expect(drawn([{ caption: "Hull" }])).toContain("no stations yet");
});
