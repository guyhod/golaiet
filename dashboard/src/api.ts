// What /api returns, and how the app reads it. The dashboard decides nothing:
// it draws what the database says.

export type Assessment = {
  id: number;
  at: string;
  state: { level?: string; score?: number; [field: string]: unknown };
  reason: string;
  evidence_ids: number[];
};

export type Observation = {
  id: number;
  observed_at: string;
  source_url: string;
  summary: string;
  payload: Record<string, unknown>;
};

export type Tracker = {
  slug: string;
  title: string;
  kind: string;
  status: "active" | "paused" | "archived";
  view: string;
  subject: Record<string, unknown>;
  observations: number;
  latest_observation_at: string | null;
  level: string | null;
  level_rank: number;
  latest_assessment: Assessment | null;
};

export type TrackerDetail = Tracker & {
  brief: string;
  recent_assessments: Assessment[];
  recent_observations: Observation[];
};

export type PricePoint = { at: string; price: number };

export type Point = { at: string | null; value: number };

/** One name's number on a component: its latest value, and its points. `slug` is the tracker it opens, when it is one's. */
export type Series = { slug: string | null; title: string; unit: string; latest: Point | null; points: Point[] };

/** One thing on a page, as the server hands it over ready to draw. `data` is in the shape of its type, which the
 *  file of that type under components/ reads; `empty` says that its source holds no rows yet, and
 *  `error` that this row cannot be drawn. */
export type Component = {
  slug: string;
  title: string;
  type: string;
  width: number;
  height: "auto" | "small" | "medium" | "large" | "full";
  data: unknown;
  /** The trackers that a click in it can open. */
  trackers: Opened[];
  empty: boolean;
  error: string | null;
  /** When the values were written, for a component that Golaiet filled by hand. */
  written_at: string | null;
  /** Trackers that its source names and that no longer exist. */
  missing: string[];
  /** The source held more rows than its limit. */
  more: boolean;
};

/** A tab that was added to the dashboard, with its components in their order. */
export type Page = { slug: string; title: string; components: Component[] };

/** What opening a tracker from a component takes: the tracker's name and its view. */
export type Opened = { slug: string; view: string };

export type Alert = {
  id: number;
  /** null: about the dashboard itself. */
  tracker: string | null;
  level: string;
  text: string;
  created_at: string;
  delivered_at: string | null;
};

export type Focus = {
  tracker: string | null;
  component: string | null;
  page: string | null;
  view: string;
  view_params: Record<string, unknown>;
  note: string;
  set_at: string;
};

export type Health = {
  status: "ok" | "stale";
  last_heartbeat: string | null;
  telegram_configured: boolean;
  trackers: number;
};

/** The admin site's login page, which returns to `from` after it. */
export const loginPath = (from: string): string => `/admin/login/?next=${encodeURIComponent(from)}`;

/** Read one endpoint. Nobody is signed in (401): the browser leaves for the login, and the read never answers,
 *  so that no error is drawn on the way out. */
export async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (response.status === 401) {
    window.location.assign(loginPath(window.location.pathname + window.location.search));
    return new Promise<T>(() => {});
  }
  if (response.status === 403) throw new Error("this user may not view trackers; the permission is given in the admin site");
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json() as Promise<T>;
}

/** The value Django sets beside the login and wants back with every change, so that no other site can send one. */
export const csrfToken = (cookies: string): string => cookies.match(/(?:^|;\s*)csrftoken=([^;]*)/)?.[1] ?? "";

/** Mark a task as done, or as open again. What goes wrong is said in the server's words. */
export async function tickTask(component: string, task: number, done: boolean): Promise<void> {
  const response = await fetch(`/api/components/${component}/tasks/${task}`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken(document.cookie) }, body: JSON.stringify({ done }),
  });
  if (response.status === 401) {
    window.location.assign(loginPath(window.location.pathname + window.location.search));
    return new Promise<void>(() => {});
  }
  if (response.ok) return;
  const { detail } = await response.json().catch(() => ({ detail: null }));
  throw new Error(typeof detail === "string" ? detail : `the server answered ${response.status}`);
}

/** A tracker's address, with the observation a focus points at returned whatever its age. */
export function trackerPath(slug: string, query: string, params: Record<string, unknown>): string {
  return `/api/trackers/${slug}?${query}${typeof params.observation === "number" ? `&including=${params.observation}` : ""}`;
}

/** Hold the focus stream open; the browser's EventSource reconnects on its own. onData is given the stamp of
 *  what is recorded, on connect and whenever it changes. */
export function watchFocus(onFocus: (focus: Focus) => void, onData: (stamp: string) => void): () => void {
  const source = new EventSource("/api/focus/stream");
  source.addEventListener("focus", (event) => onFocus(JSON.parse((event as MessageEvent).data)));
  source.addEventListener("data", (event) => onData((event as MessageEvent).data));
  return () => source.close();
}

export function formatWhen(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return date.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function formatDay(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** An address as a link to click, or null when it is not an https one: a row's text is never an address that the
 *  browser follows as it is written. */
export function linkOf(url: string): string | null {
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** The glyph for a judgment's trend word: up, down, or level. */
export function arrowOf(trend: string): string {
  return trend === "improving" ? "▲" : trend === "worsening" ? "▼" : "●";
}
