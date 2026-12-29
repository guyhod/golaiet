import { expect, test } from "@playwright/test";

// A journal at the screen: fields that were defined in a conversation, entries told in it, a correction,
// and the average on a page. Invented content: hours of piano.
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

test("a journal takes the fields it was given, and a corrected entry counts once", async ({ page }, testInfo) => {
  expect(await say("Show everything")).toBe("Showing everything.");
  await page.goto("/");
  expect(await say("Journal Piano: hours in h")).toBe("Piano is a journal.");
  expect(await say("Enter Piano: hours 2")).toBe("Recorded Piano.");
  expect(await say("Enter Piano: minutes 30")).toContain("payload has unknown fields: minutes");
  expect(await say("Enter Piano: hours 7")).toBe("Recorded Piano.");
  expect(await say("Correct Piano: hours 1")).toBe("Corrected Piano.");

  expect(await say("Show me Piano")).toBe("Piano is on screen.");
  const journal = page.getByRole("dialog");
  await expect(journal.getByRole("columnheader", { name: "hours (h)" })).toBeVisible();
  await expect(journal.locator("tbody tr")).toHaveCount(2);
  await expect(journal).toContainText("Correct Piano: hours 1");
  await expect(journal).not.toContainText("hours 7");
  await page.screenshot({ path: testInfo.outputPath("journal.png") });

  expect(await say("Page Music")).toBe("Music is a page.");
  expect(await say("Average Piano: hours on Music")).toBe("Piano average is on Music.");
  await expect(page.getByRole("region", { name: "Piano average" })).toContainText("1.5", { timeout: 30_000 });
  expect(await say("Show everything")).toBe("Showing everything.");
});
