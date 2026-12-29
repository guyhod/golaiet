import { useEffect, useState } from "react";
import { watchFocus, formatWhen } from "./api";
import type { Alert, Focus, Health, Page as PageRows, Tracker } from "./api";
import { dataStamped, usePolled } from "./polled";
import { Module } from "./Module";
import { arrival } from "./pushed";
import { Globe } from "./views/Globe";
import { Life, type Pushed } from "./views/life/Life";
import { News } from "./views/News";
import { Overview } from "./views/Overview";
import { Page, type Pointed } from "./views/Page";
import { Stocks } from "./views/Stocks";
import { viewFor } from "./views";

/** The bar has the fixed screens first (the globe, which is the default, the stocks, the news room, the admin's
 *  life and the list of tiles) and after them the pages that were added in a conversation, which are rows: each
 *  is drawn from its components. A country tracker opens on the globe and a practice or a campaign on the Life
 *  screen, their kinds' views; any other tracker opens in its own view as a module over the screen. A
 *  focus event from a conversation opens either, or moves to a screen, or to a page and to one component on it,
 *  and so does a click. A focus on nothing closes what is open and returns to the first screen.
 *
 *  At /life the app is the wall: the Life screen alone, with no bar to leave it by. A focus pushed about
 *  anything else is ignored there, so a question about a stock never takes the wall away; one on nothing
 *  closes the drawer. */
export type Open = { slug: string; view: string; params: Record<string, unknown> } | null;
type Screen = "globe" | "stocks" | "news" | "life" | "list";
type Shown = { screen: Screen } | { page: string };
const SCREENS: [Screen, string][] = [["globe", "Globe"], ["stocks", "Stocks"], ["news", "News"], ["life", "Life"], ["list", "List"]];
// The pages fill as a conversation adds to them, so they are read more often than the other screens.
const PAGES_REFRESH_MS = 15_000;
const LIFE_VIEW = "campaign_map";
const NO_FOCUS_VIEW = "overview";
const isScreen = (view: string): view is Screen => SCREENS.some(([choice]) => choice === view);
const WALL = window.location.pathname.replace(/\/$/, "") === "/life";
const FIRST_SCREEN: Screen = WALL ? "life" : "globe";

const ALERT_BANNER_HOURS = 24;

export function App() {
  const polledHealth = usePolled<Health>("/api/health");
  const polledTrackers = usePolled<Tracker[]>("/api/trackers");
  const polledAlerts = usePolled<Alert[]>("/api/alerts?limit=5");
  const health = polledHealth.data;
  const trackers = polledTrackers.data ?? [];
  const alerts = polledAlerts.data ?? [];
  const refreshedAt = polledTrackers.at;
  const [focus, setFocus] = useState<Focus | null>(null);
  // Read again at once on every focus: what a conversation has just added is what it then points at.
  const polledPages = usePolled<PageRows[]>(WALL ? null : "/api/pages", PAGES_REFRESH_MS, focus?.set_at);
  const pages = polledPages.data ?? [];
  const error = polledHealth.error ?? polledTrackers.error ?? polledAlerts.error ?? polledPages.error;
  const [open, setOpen] = useState<Open>(null);
  const [shown, setShown] = useState<Shown>({ screen: FIRST_SCREEN });
  const [picked, setPicked] = useState<string | null>(null);
  const [inCountry, setInCountry] = useState<Record<string, unknown>>({});   // what a focus points at in the country's record
  const [pointed, setPointed] = useState<Pointed | null>(null);   // the component a focus points at, on its page
  const [enlarged, setEnlarged] = useState<string | null>(null);
  const [pushedLife, setPushedLife] = useState<Pushed | null>(null);

  const show = (slug: string, view: string, params: Record<string, unknown>) => {
    if (WALL) {
      return;
    } else if (view === "globe") {
      setShown({ screen: "globe" });
      setPicked(slug);
      setInCountry(params);
      setOpen(null);
      setEnlarged(null);
    } else {
      setOpen({ slug, view, params });
      setEnlarged(null);
    }
  };

  useEffect(
    () => {
      let first = true;
      return watchFocus((pushed) => {
        const onLoad = first;
        first = false;
        const arrived = arrival(pushed.set_at);
        if (arrived === "repeat") return;   // whatever was closed or opened by hand since then stands
        setFocus(pushed);
        if (pushed.tracker && pushed.view === LIFE_VIEW) {
          if (arrived === "old") return;
          setShown({ screen: "life" });
          setPushedLife({ slug: pushed.tracker, params: pushed.view_params, at: pushed.set_at });
          setOpen(null);
        } else if (pushed.tracker) {
          show(pushed.tracker, pushed.view, pushed.view_params);
        } else {
          // Nothing is in focus on load: the app opened on that screen, and a tab may have been clicked since.
          if (onLoad && !pushed.page && pushed.view === NO_FOCUS_VIEW) return;
          const to: Shown | null = pushed.page ? { page: pushed.page }
            : pushed.view === NO_FOCUS_VIEW ? { screen: FIRST_SCREEN }
            : isScreen(pushed.view) ? { screen: pushed.view } : null;
          if (!to || arrived === "old") return;
          if (WALL && !("screen" in to && to.screen === "life")) return;
          // A screen is shown as it is when its tab is opened: what lay over it or was opened in it is closed.
          setShown(to);
          setPushedLife({ slug: null, params: {}, at: pushed.set_at });
          setPicked(null);
          setInCountry({});
          setOpen(null);
          setPointed(pushed.component ? { component: pushed.component, params: pushed.view_params, at: pushed.set_at } : null);
          setEnlarged(pushed.component && pushed.view_params.enlarge === true ? pushed.component : null);
        }
      }, dataStamped);
    },
    [],
  );

  const recentAlert = alerts.find(
    (alert) => Date.now() - new Date(alert.created_at).getTime() < ALERT_BANNER_HOURS * 3600_000,
  );
  const view = open ? viewFor(open.view) : null;
  const screen = "screen" in shown ? shown.screen : null;
  const page = "page" in shown ? pages.find((candidate) => candidate.slug === shown.page) : null;
  const go = (to: Shown) => {
    setShown(to);
    setPushedLife(null);
    setPointed(null);
    setEnlarged(null);
  };

  const banners = (
    <>
      {health?.status === "stale" && (
        <div className="banner stale">
          No heartbeat since {formatWhen(health.last_heartbeat)}. The scheduler is not running; what you see may be old.
        </div>
      )}
      {error && <div className="banner stale">Cannot reach the API: {error}</div>}
    </>
  );
  if (WALL) {
    return (
      <div className="app">
        {banners}
        <Life wall pushed={pushedLife} />
      </div>
    );
  }

  return (
    <div className="app">
      <header className="bar">
        <button className="brand" onClick={() => setOpen(null)}>
          Golaiet
        </button>
        <nav className="tabs" role="tablist" aria-label="screen">
          {SCREENS.map(([choice, word]) => (
            <button key={choice} role="tab" aria-selected={screen === choice} className={screen === choice ? "on" : ""} onClick={() => go({ screen: choice })}>
              {word}
            </button>
          ))}
          {pages.map((each) => (
            <button key={each.slug} role="tab" aria-selected={page === each} className={page === each ? "on" : ""} dir="auto" onClick={() => go({ page: each.slug })}>
              {each.title}
            </button>
          ))}
        </nav>
        <span className="muted">
          {health ? `heartbeat ${formatWhen(health.last_heartbeat)}` : "connecting…"}
          {refreshedAt ? ` · screen ${formatWhen(refreshedAt.toISOString())}` : ""}
        </span>
        <a className="admin-link muted" href="/admin/">Admin</a>
        {focus?.note && (open || pointed || enlarged) && <span className="note">{focus.note}</span>}
      </header>

      {banners}
      {recentAlert && (
        <div className={`banner alert lvl-${levelRankOf(trackers, recentAlert)}`}>
          🔔 {recentAlert.text} <span className="muted">· {formatWhen(recentAlert.created_at)}</span>
        </div>
      )}

      {screen === "globe" ? (
        <main className="full"><Globe shown={picked} params={inCountry} onShow={(slug) => { setPicked(slug); setInCountry({}); }} /></main>
      ) : screen === "stocks" ? (
        <main><Stocks trackers={trackers} onOpen={(tracker) => show(tracker.slug, tracker.view, {})} /></main>
      ) : screen === "news" ? (
        <main><News trackers={trackers} /></main>
      ) : screen === "life" ? (
        <Life wall={false} pushed={pushedLife} />
      ) : screen === "list" ? (
        // Life trackers have their own screen; as tiles they would bury the list under stations.
        <main><Overview trackers={trackers.filter((tracker) => tracker.view !== LIFE_VIEW)} onOpen={(tracker) => show(tracker.slug, tracker.view, {})} /></main>
      ) : page ? (
        <main><Page page={page} pointed={pointed} enlarged={enlarged} onEnlarge={setEnlarged} onOpen={(tracker) => show(tracker.slug, tracker.view, {})} /></main>
      ) : (
        <p className="empty">{polledPages.data ? "This page is no longer on the dashboard." : "Loading the page…"}</p>
      )}

      {open && view && (
        <Module wide={view.wide} onClose={() => setOpen(null)}>
          <view.component slug={open.slug} params={open.params} onClose={() => setOpen(null)} />
        </Module>
      )}
    </div>
  );
}

function levelRankOf(trackers: Tracker[], alert: Alert): number {
  const tracker = trackers.find((candidate) => candidate.slug === alert.tracker);
  return tracker?.level_rank ?? 1;
}
