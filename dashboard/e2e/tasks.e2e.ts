import { expect, test } from "@playwright/test";

// A task ticked on the screen: saved, so that it stands after the page is loaded again, and opened again by a second click.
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

test("a click ticks a task and a second one opens it again, and both are kept", async ({ page }) => {
  await page.goto("/");
  expect(await say("Page Errands")).toBe("Errands is a page.");
  expect(await say("Tasks Boat work: Sand the hull, Buy paint on Errands")).toBe("Boat work is on Errands.");
  const list = page.getByRole("region", { name: "Boat work" });
  const paint = list.getByRole("checkbox", { name: "Buy paint" });
  await expect(paint).not.toBeChecked({ timeout: 30_000 });

  for (const ticked of [true, false]) {
    const saved = page.waitForResponse((response) => response.url().includes("/tasks/"));
    await paint.click();
    expect((await saved).status()).toBe(200);
    await expect(paint).toBeChecked({ checked: ticked });
    await page.reload();
    await page.getByRole("tab", { name: "Errands" }).click();   // a load opens on the main screen
    await expect(paint).toBeChecked({ checked: ticked });
    await expect(list.getByRole("checkbox", { name: "Sand the hull" })).not.toBeChecked();
  }
  expect(await say("Show everything")).toBe("Showing everything.");
});
