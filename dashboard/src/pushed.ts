// The focus stream sends the current focus on every connect, not only when it changes: a page load,
// a reconnect after the Mac slept. A focus is one event (the row's set_at names it), and one that was
// already acted on is not acted on again, or a drawer opened days ago would reopen on every load of the wall.

const KEY = "golaiet.focus.handled";
let handled: string | null = null;

type Store = Pick<Storage, "getItem" | "setItem">;

function browserStore(): Store | null {
  try {
    return window.localStorage;
  } catch {
    return null; // a private window: remembered for this load only
  }
}

/** What a focus set at `setAt` is to this load of the dashboard:
 *  "repeat": this load has acted on it, and the stream only connected again;
 *  "old": the first focus of this load, and an earlier load in this browser has acted on it;
 *  "new": anything else. The browser's store is asked only about the first focus of a load: windows of one
 *  browser share it, and one of them acting on a new focus must not keep the others where they are. */
export function arrival(setAt: string, store: Store | null = browserStore()): "new" | "old" | "repeat" {
  if (handled === setAt) return "repeat";
  const old = handled === null && store?.getItem(KEY) === setAt;
  handled = setAt;
  store?.setItem(KEY, setAt);
  return old ? "old" : "new";
}
