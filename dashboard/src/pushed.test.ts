import { beforeEach, expect, it, vi } from "vitest";

function store(kept: Record<string, string> = {}) {
  return { getItem: (key: string) => kept[key] ?? null, setItem: (key: string, value: string) => void (kept[key] = value) };
}

/** The module as a fresh load of the dashboard has it. */
async function load() {
  vi.resetModules();
  return (await import("./pushed")).arrival;
}

let arrival: Awaited<ReturnType<typeof load>>;
beforeEach(async () => { arrival = await load(); });

it("a pushed focus is acted on once, across reconnects and reloads", async () => {
  const kept = store();
  expect(arrival("2031-03-08T08:22:00Z", kept)).toBe("new");
  expect(arrival("2031-03-08T08:22:00Z", kept)).toBe("repeat");
  // A reload: the page's own memory is gone, the browser's is not.
  arrival = await load();
  expect(arrival("2031-03-08T08:22:00Z", kept)).toBe("old");
  expect(arrival("2031-03-08T08:22:00Z", kept)).toBe("repeat");
  expect(arrival("2031-03-09T10:00:00Z", kept)).toBe("new");
});

it("every open window acts on a new focus, whichever is first", async () => {
  const kept = store();
  const other = await load();
  arrival("2031-03-08T08:22:00Z", kept);
  other("2031-03-08T08:22:00Z", kept);
  expect(arrival("2031-03-09T10:00:00Z", kept)).toBe("new");
  expect(other("2031-03-09T10:00:00Z", kept)).toBe("new");
});

it("with nowhere to keep it, a focus is still acted on once per load", () => {
  expect(arrival("2031-03-10T10:00:00Z", null)).toBe("new");
  expect(arrival("2031-03-10T10:00:00Z", null)).toBe("repeat");
});
