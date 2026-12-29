import { beforeEach, expect, it, vi } from "vitest";

function store(kept: Record<string, string> = {}) {
  return { getItem: (key: string) => kept[key] ?? null, setItem: (key: string, value: string) => void (kept[key] = value) };
}

/** The module as a fresh load of the dashboard has it. */
async function load() {
  vi.resetModules();
  return (await import("./pushed")).isNew;
}

let isNew: Awaited<ReturnType<typeof load>>;
beforeEach(async () => { isNew = await load(); });

it("a pushed focus is acted on once, across reconnects and reloads", async () => {
  const kept = store();
  expect(isNew("2031-03-08T08:22:00Z", kept)).toBe(true);
  expect(isNew("2031-03-08T08:22:00Z", kept)).toBe(false);
  // A reload: the page's own memory is gone, the browser's is not.
  isNew = await load();
  expect(isNew("2031-03-08T08:22:00Z", kept)).toBe(false);
  expect(isNew("2031-03-08T08:22:00Z", kept)).toBe(false);
  expect(isNew("2031-03-09T10:00:00Z", kept)).toBe(true);
});

it("every open window acts on a new focus, whichever is first", async () => {
  const kept = store();
  const other = await load();
  isNew("2031-03-08T08:22:00Z", kept);
  other("2031-03-08T08:22:00Z", kept);
  expect(isNew("2031-03-09T10:00:00Z", kept)).toBe(true);
  expect(other("2031-03-09T10:00:00Z", kept)).toBe(true);
});

it("with nowhere to keep it, a focus is still acted on once per load", () => {
  expect(isNew("2031-03-10T10:00:00Z", null)).toBe(true);
  expect(isNew("2031-03-10T10:00:00Z", null)).toBe(false);
});
