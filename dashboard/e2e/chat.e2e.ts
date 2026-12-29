import { expect, test } from "@playwright/test";

// Phase 1's exit tests, repeatable: a message from Guy goes through the
// poller, the reply job, the (fake) CLI, the tool server, the database, the
// API and the stream, and the screen and Telegram show the result.
const TELEGRAM = process.env.E2E_TELEGRAM_URL ?? "http://127.0.0.1:8081";

type Sent = { chat_id: number | string; text: string };

async function outbound(): Promise<Sent[]> {
  return (await fetch(`${TELEGRAM}/test/outbound`)).json();
}

/** Send one message as Guy and return what the bot answered. */
async function say(text: string): Promise<string> {
  const before = (await outbound()).length;
  await fetch(`${TELEGRAM}/test/inbound`, { method: "POST", body: JSON.stringify({ text }) });
  await expect.poll(async () => (await outbound()).length, { timeout: 60_000 }).toBeGreaterThan(before);
  return (await outbound())[before].text;
}

test.describe.configure({ mode: "serial" });

test("track X in chat makes a tile on the screen", async ({ page }) => {
  expect(await say("Track VRAM supply weekly")).toBe("Tracking VRAM supply weekly.");
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await expect(page.getByRole("button", { name: /VRAM supply/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /VRAM supply/ })).toContainText("unjudged");
});

test("show me X opens it over the stream, show everything closes it", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await say("Show me VRAM supply")).toBe("VRAM supply is on screen.");
  await expect(page.getByRole("dialog").getByRole("heading", { name: "VRAM supply" })).toBeVisible();
  expect(await say("Show everything")).toBe("Showing everything.");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Globe" })).toHaveAttribute("aria-selected", "true");
});

test("a screen named in chat is shown in every open window, and closing returns to the main one", async ({ page, context }) => {
  const other = await context.newPage();   // the same browser: the two share what it remembers
  await page.goto("/");
  await other.goto("/");
  const on = (window: typeof page, name: string) =>
    expect(window.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");
  await on(page, "Globe");
  await on(other, "Globe");
  for (const [screen, tab] of [["news", "News"], ["stocks", "Stocks"]]) {
    expect(await say(`Show screen ${screen}`)).toBe(`The ${screen} is on screen.`);
    await on(page, tab);
    await on(other, tab);
  }
  expect(await say("Show everything")).toBe("Showing everything.");
  await on(page, "Globe");
  await on(other, "Globe");
});

test("a tab clicked before the stream answered stays, when nothing is in focus", async ({ page }) => {
  await page.route("**/api/focus/stream", async (route) => {
    await new Promise((later) => setTimeout(later, 1_500));
    await route.continue();
  });
  const answered = page.waitForResponse("**/api/focus/stream");
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await answered;
  await page.waitForTimeout(1_000);
  await expect(page.getByRole("tab", { name: "List" })).toHaveAttribute("aria-selected", "true");
});

test("what is recorded is on an open screen at once", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await expect(page.getByRole("button", { name: /VRAM supply/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Kiln news/ })).toHaveCount(0);
  expect(await say("Track Kiln news weekly")).toBe("Tracking Kiln news weekly.");
  // Well under the minute between two ordinary reads.
  await expect(page.getByRole("button", { name: /Kiln news/ })).toBeVisible({ timeout: 5_000 });
});

test("a level change reaches Telegram once and lands in the banner", async ({ page }) => {
  expect(await say("Mark VRAM supply elevated")).toBe("VRAM supply is now elevated.");
  await expect.poll(async () => (await outbound()).map((sent) => sent.text)).toContain(
    "🔔 VRAM supply: quiet → elevated. Marked by the end-to-end test.",
  );
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await expect(page.locator(".banner.alert")).toContainText("VRAM supply: quiet → elevated");
  await expect(page.getByRole("button", { name: /VRAM supply/ })).toContainText("elevated");

  // The same level again is not news: no second alert.
  expect(await say("Mark VRAM supply elevated")).toBe("VRAM supply is now elevated.");
  const alerts = (await outbound()).filter((sent) => sent.text.startsWith("🔔"));
  expect(alerts).toHaveLength(1);
});

test("track a stock with a line opens the price view", async ({ page }) => {
  expect(await say("Track CEG, good below 170")).toBe("Tracking CEG, good below 170.");
  await page.goto("/");
  await page.getByRole("tab", { name: "List" }).click();
  await expect(page.getByRole("button", { name: /CEG/ })).toBeVisible();
  expect(await say("Show me CEG")).toBe("CEG is on screen.");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "CEG" })).toBeVisible();
  await expect(dialog).toContainText("good below 170.00");
  await expect(dialog).toContainText("No ticks yet");
  await expect(dialog.locator(".chart canvas")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Stocks" }).click();
  await expect(page.locator(".stock")).toContainText(["CEG"]);
  await expect(page.locator(".stock")).toContainText("good below 170.00");
});
