import { expect, test } from "@playwright/test";

// The dashboard's login is the admin site's: a stranger is sent there and comes back to the address he asked for.
// The user is made by `make e2e`. The browser's cookies are kept for the scenarios.
test("a stranger is sent to the login and returns to the dashboard signed in", async ({ page }) => {
  await page.goto("/life");
  await expect(page).toHaveURL(/\/admin\/login\/\?next=%2Flife$/);
  await page.getByLabel("Username").fill("viewer");
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.locator(".errornote")).toBeVisible();
  await page.getByLabel("Username").fill("viewer");
  await page.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "");
  const stream = page.waitForResponse("**/api/focus/stream");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/life$/);
  expect((await stream).status()).toBe(200);
  await expect(page.locator(".bar")).toContainText("screen");   // the time of the last read: the trackers were answered
  await page.context().storageState({ path: "test-results/.signed-in.json" });
});
