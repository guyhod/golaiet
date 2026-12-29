// The focus stream sends the current focus on every connect, not only when it changes: a page load,
// a reconnect after the Mac slept. A focus is one event (the row's set_at names it), and one that was
// already acted on is not acted on again, or a drawer opened days ago would reopen on every load.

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

/** Whether the focus set at `setAt` is still to be acted on: not when this load has done so and the stream only
 *  connected again, nor when it is the first focus of this load and an earlier one has. The browser's store is
 *  asked only about the first focus of a load: windows of one browser share it, and one of them acting on a new
 *  focus must not keep the others where they are. */
export function isNew(setAt: string, store: Store | null = browserStore()): boolean {
  if (handled === setAt) return false;
  const old = handled === null && store?.getItem(KEY) === setAt;
  handled = setAt;
  store?.setItem(KEY, setAt);
  return !old;
}
