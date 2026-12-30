import { expect, test } from "@playwright/test";

// The dashboard's pages at the screen: a page opened in a conversation is a tab, components are put on it,
// moved, resized and removed, and a focus lands on one of them. All with no reload.
const TELEGRAM = process.env.E2E_TELEGRAM_URL ?? "http://127.0.0.1:8081";
const WALL = { width: 1920, height: 1080 };
const PHONE = { width: 390, height: 844 };

async function outbound(): Promise<{ text: string }[]> {
  return (await fetch(`${TELEGRAM}/test/outbound`)).json();
}

async function say(text: string): Promise<string> {
  const before = (await outbound()).length;
  await fetch(`${TELEGRAM}/test/inbound`, { method: "POST", body: JSON.stringify({ text }) });
  await expect.poll(async () => (await outbound()).length, { timeout: 60_000 }).toBeGreaterThan(before);
  return (await outbound())[before].text;
}

test.describe.configure({ mode: "serial" });

test("a page opened in chat is a tab in the bar", async ({ page }) => {
  // Whatever an earlier scenario left open on the screen is closed first.
  expect(await say("Show everything")).toBe("Showing everything.");
  await page.goto("/");
  await expect(page.getByRole("tab", { name: "Life" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "Market" })).toHaveCount(0);
  expect(await say("Page Market")).toBe("Market is a page.");
  await expect(page.getByRole("tab", { name: "Market" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("main, .empty")).toContainText(["Nothing on this page yet"]);
});

test("components are put on a page, moved to another, resized and removed", async ({ page }, testInfo) => {
  await page.goto("/");
  expect(await say("Follow Copper price in USD: 4.25")).toBe("Following Copper price.");
  expect(await say("Component Copper now: number of Copper price on Market")).toBe("Copper now is on Market.");
  await expect(page.getByRole("tab", { name: "Market" })).toHaveAttribute("aria-selected", "true");
  const now = page.getByRole("region", { name: "Copper now" });
  await expect(now).toContainText("4.25");
  await expect(now).toContainText("USD");

  expect(await say("Component Copper line: line of Copper price on Market")).toBe("Copper line is on Market.");
  const line = page.getByRole("region", { name: "Copper line" });
  await expect(line.locator("canvas")).toBeVisible();
  await expect(line).toHaveAttribute("aria-current", "true");
  await expect(now).not.toHaveAttribute("aria-current");

  expect(await say("Widen component Copper line to 3")).toBe("Copper line is 3 columns wide.");
  await expect(line).toHaveClass(/w-3/);
  await page.setViewportSize(WALL);
  await page.screenshot({ path: testInfo.outputPath("page-wall.png") });
  await page.setViewportSize(PHONE);
  await expect(line).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("page-phone.png"), fullPage: true });
  await page.setViewportSize({ width: 1280, height: 720 });

  expect(await say("Page Metals")).toBe("Metals is a page.");
  await expect(page.getByRole("tab", { name: "Metals" })).toHaveAttribute("aria-selected", "true");
  expect(await say("Move component Copper line to Metals")).toBe("Copper line is on Metals.");
  await expect(line.locator("canvas")).toBeVisible();
  await page.getByRole("tab", { name: "Market" }).click();
  await expect(now).toBeVisible();
  await expect(line).toHaveCount(0);

  // A page that holds a component is not removed; an empty one is, and its tab goes with it.
  expect(await say("Remove page Metals")).toContain("page 'metals' holds 1 components (copper-line)");
  expect(await say("Remove component Copper line")).toBe("Copper line is off its page.");
  expect(await say("Remove page Metals")).toBe("The page Metals is gone.");
  await expect(page.getByRole("tab", { name: "Metals" })).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByRole("tab", { name: "Market" })).toHaveAttribute("aria-selected", "true");
});

test("a table of every stock grows by itself, and written values say when they were written", async ({ page }, testInfo) => {
  await page.goto("/");
  expect(await say("Track AAA, good below 50")).toBe("Tracking AAA, good below 50.");
  expect(await say("Table My stocks: every stock on Market")).toBe("My stocks is on Market.");
  expect(await say("Written Ideas: Kiln 3.5, Loom 12 on Market")).toBe("Ideas is on Market.");
  expect(await say("Show component My stocks")).toBe("My stocks is on screen.");
  const table = page.getByRole("region", { name: "My stocks" });
  await expect(table.getByRole("row", { name: /AAA/ })).toBeVisible();
  await expect(table.getByRole("row", { name: /BBB/ })).toHaveCount(0);
  const ideas = page.getByRole("region", { name: "Ideas" });
  await expect(ideas.getByRole("row", { name: /Loom/ })).toContainText("12");
  await expect(ideas).toContainText(/Written by Golaiet on .*\d{4}/);

  // Nothing touches the component: a new stock is a new row because the query names the kind.
  expect(await say("Track BBB, good below 20")).toBe("Tracking BBB, good below 20.");
  await expect(table.getByRole("row", { name: /BBB/ })).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: testInfo.outputPath("table.png") });
  await table.getByRole("button", { name: "BBB" }).click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: "BBB" })).toBeVisible();
});

test("the last change to the dashboard is taken back in chat, and the screen follows", async ({ page }) => {
  await page.goto("/");
  await say("Show page Market");
  const region = (name: string) => page.getByRole("region", { name });
  await expect(region("Ideas")).toBeVisible();
  const names = () => page.getByRole("main").getByRole("region").evaluateAll((all) => all.map((each) => `${each.getAttribute("aria-label") ?? each.getAttribute("aria-labelledby")} ${each.className}`));
  const before = await names();
  expect(await say("Remove component Ideas")).toBe("Ideas is off its page.");
  await expect(region("Ideas")).toHaveCount(0, { timeout: 30_000 });
  expect(await say("Undo the dashboard")).toBe("The dashboard is as it was.");
  await expect(region("Ideas")).toContainText("12", { timeout: 30_000 });
  expect(await names()).toEqual(before);
});

test("a campaign's stations are drawn on a page, whole on a wall and scrolled inside the component on a phone", async ({ page }, testInfo) => {
  await page.setViewportSize(WALL);
  await page.goto("/");
  expect(await say("Voyage Island")).toBe("Island is a lane.");
  expect(await say("Map Island map: Island on Market")).toBe("Island map is on Market.");
  const map = page.getByRole("region", { name: "Island map" });
  for (const station of ["Sand it", "Paint it", "Sew them", "Pick a route", "Set up", "Pack food"]) await expect(map.locator("svg")).toContainText(station);
  await expect(map.locator("svg path")).toHaveCount(2);   // the decision's two requirements, from the tracks above and below it
  const stations = map.getByRole("group", { name: "Stations of Island" });
  const hidden = () => stations.evaluate((box) => box.scrollWidth - box.clientWidth);
  expect(await hidden()).toBe(0);
  await page.screenshot({ path: testInfo.outputPath("map-wall.png") });
  await page.setViewportSize(PHONE);
  await expect.poll(hidden).toBeGreaterThan(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  // A focus on one station marks it and brings it into sight inside the component; an unknown one is refused.
  const setup = map.locator("svg g[aria-current]");
  await expect(setup).toHaveCount(0);
  await expect(map.locator("svg g", { hasText: "Set up" }).last()).not.toBeInViewport();
  expect(await say("Point Island map at setup")).toBe("setup is on screen.");
  await expect(setup).toHaveText(/Set up/);
  await expect(setup).toBeInViewport({ ratio: 1 });
  expect(await say("Point Island map at nowhere")).toContain("'nowhere' is not a station that this component shows now");
  await expect(setup).toHaveText(/Set up/);
  await page.screenshot({ path: testInfo.outputPath("map-phone.png") });
  expect(await say("Point Island map at paint")).toBe("paint is on screen.");
  await expect(setup).toHaveText(/Paint it/);
  await map.locator("svg g").filter({ hasText: "Paint it" }).last().click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: "Island" })).toBeVisible();
});

test("the screen moves by itself to one component on its page, opens it large, then goes to one finding inside a tracker", async ({ page }) => {
  expect(await say("Show everything")).toBe("Showing everything.");
  await page.goto("/");
  await expect(page.getByRole("tab", { name: "Life" })).toHaveAttribute("aria-selected", "true");
  expect(await say("Show component Copper now")).toBe("Copper now is on screen.");
  await expect(page.getByRole("tab", { name: "Market" })).toHaveAttribute("aria-selected", "true");
  const now = page.getByRole("region", { name: "Copper now" });
  await expect(now).toHaveAttribute("aria-current", "true");
  await expect(now).toBeInViewport();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await say("Enlarge component Copper now")).toBe("Copper now is on screen.");
  await expect(page.getByRole("dialog")).toContainText("4.25");
  expect(await say("Show latest Copper price")).toBe("The latest on Copper price is on screen.");
  await expect(page.getByRole("dialog").locator("[aria-current=true]")).toContainText("The latest on Copper price.");
  expect(await say("Show page Market")).toBe("The page Market is on screen.");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(now).not.toHaveAttribute("aria-current");
  // The next files start from a screen that nothing was pushed to.
  expect(await say("Show everything")).toBe("Showing everything.");
});
