import { expect, test } from "@playwright/test";

// A widget asked for in a conversation is drawn on the board, with no reload, and one taken off is gone.
const TELEGRAM = process.env.E2E_TELEGRAM_URL ?? "http://127.0.0.1:8081";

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

test("a widget asked for in chat is drawn on the board, and removed from it", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("tab", { name: "Globe" })).toHaveAttribute("aria-selected", "true");
  expect(await say("Follow Copper price in USD: 4.25")).toBe("Following Copper price.");
  expect(await say("Widget Copper now: number of Copper price")).toBe("Copper now is on the board.");
  await expect(page.getByRole("tab", { name: "Board" })).toHaveAttribute("aria-selected", "true");
  const widget = page.getByRole("region", { name: "Copper now" });
  await expect(widget).toContainText("4.25");
  await expect(widget).toContainText("USD");

  expect(await say("Widget Copper line: line of Copper price")).toBe("Copper line is on the board.");
  await expect(page.getByRole("region", { name: "Copper line" }).locator("canvas")).toBeVisible();

  expect(await say("Remove widget Copper line")).toBe("Copper line is off the board.");
  await expect(page.getByRole("region", { name: "Copper line" })).toHaveCount(0, { timeout: 30_000 });
  await expect(widget).toBeVisible();
});

test("the screen moves by itself to one widget, then to one finding inside a tracker", async ({ page }) => {
  await page.goto("/");
  expect(await say("Show widget Copper now")).toBe("Copper now is on screen.");
  await expect(page.getByRole("dialog")).toContainText("4.25");
  expect(await say("Show latest Copper price")).toBe("The latest on Copper price is on screen.");
  await expect(page.getByRole("dialog").locator("[aria-current=true]")).toContainText("The latest on Copper price.");
  // The next files start from a screen that nothing was pushed to.
  expect(await say("Show everything")).toBe("Showing everything.");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
