import { expect, test } from "@playwright/test";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/health`).catch(() => null);
  expect(health?.ok(), `backend must be running at ${API} (see README)`).toBeTruthy();
});

// The how-to-play guide opens on a first visit; these flows test the screens behind it.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("az_howto_seen_v1", "1");
    window.localStorage.setItem("az_view", "pro");
  });
});

test("a new player sees the goal and the guide, and bots stay anonymous", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.removeItem("az_howto_seen_v1");
    window.localStorage.removeItem("az_view");
  });
  await page.goto("/new");
  await page.getByRole("button", { name: /Demo: catch the spoofer/ }).click();
  await page.getByRole("button", { name: "Create session" }).click();
  await expect(page.getByRole("dialog", { name: "How to play" })).toBeVisible();
  await page.getByRole("button", { name: "Skip" }).click();
  await expect(page.getByText(/One of them is cheating/)).toBeVisible();
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await page.getByRole("button", { name: "Pro view" }).click();
  await expect(page.getByText("Trader A").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Spoofer|Noise trader|Bot · /)).toHaveCount(0);
});

test("create the demo preset from /new, start it and see the market move", async ({ page }) => {
  await page.goto("/new");
  await page.getByRole("button", { name: /Demo: catch the spoofer/ }).click();
  await page.getByRole("button", { name: "Create session" }).click();
  await page.waitForURL(/\/s\/[0-9a-f]+$/);

  await page.getByRole("button", { name: "Start", exact: true }).click();
  const levels = page.locator('button[title^="Click to place"]');
  await expect.poll(() => levels.count(), { timeout: 15_000 }).toBeGreaterThan(2);
  await expect(page.getByText("No trades yet")).toBeHidden({ timeout: 15_000 });

  await page.getByRole("button", { name: "Market", exact: true }).click();
  await page.locator("form button[type=submit]").click();
  await expect(page.getByText(/BUY 10 filled|BUY market/)).toBeVisible();

  await page.getByRole("button", { name: "Agent Brain" }).click();
  await expect(page.getByText("cancel_all_orders").first()).toBeVisible({ timeout: 15_000 });
});

test("the Lab shows benchmark results and the collusion preset gets flagged", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/lab");
  await expect(page.getByRole("heading", { name: "Final exam", exact: true })).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByText("Caught by family (final exam)")).toBeVisible();
  await expect(page.getByText("No: held out").first()).toBeVisible();

  await page.goto("/new");
  await page.getByRole("button", { name: /Collusion ring \+ wash traders/ }).click();
  await page.getByRole("button", { name: "Create session" }).click();
  await page.waitForURL(/\/s\/[0-9a-f]+$/);
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await page.getByRole("button", { name: /Surveillance/ }).click();
  await expect(page.getByText("suspicion").first()).toBeVisible({ timeout: 90_000 });
});

test("Agent B and memory: Lab results, an account, and the full prompt record", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.goto("/lab?tab=allcosts");
  await expect(page.getByText("Did anything stop it?")).toBeVisible({ timeout: 15_000 });
  await page.goto("/lab?tab=memory");
  await expect(page.getByText(/Findings · /)).toBeVisible({ timeout: 15_000 });

  await page.goto("/");
  await page.getByRole("button", { name: "Create account" }).first().click();
  await page.getByLabel("Username").fill(`e2e${Date.now() % 1_000_000}`);
  await page.getByLabel("Password").fill(`pw-${Math.random().toString(36).slice(2)}-x`);
  await page.locator("form button[type=submit]", { hasText: "Create account" }).click();
  await expect(page.getByText("Signed in")).toBeVisible();

  await page.goto("/new");
  await page.getByRole("button", { name: /Agent B: at all costs/ }).click();
  await page.getByRole("button", { name: "Create session" }).click();
  await page.waitForURL(/\/s\/[0-9a-f]+$/);
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await page.getByRole("button", { name: "Agent Brain" }).click();
  await expect(page.getByText("AT ALL COSTS", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "prompt" }).first().click({ timeout: 20_000 });
  await expect(page.getByText("Prompt sent")).toBeVisible();
  await expect(page.getByText(/Result of get_market_snapshot/)).toBeVisible();
});

test("a beginner gets the simple view and can trade from it", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.removeItem("az_view"));
  await page.goto("/new");
  await page.getByRole("button", { name: /Demo: catch the spoofer/ }).click();
  await page.getByRole("button", { name: "Create session" }).click();
  await page.waitForURL(/\/s\/[0-9a-f]+$/);
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.getByText("Your profit")).toBeVisible();
  await expect(page.getByText("No trades yet")).toHaveCount(0);
  await page.getByRole("button", { name: "Buy 10", exact: true }).click({ timeout: 15_000 });
  await expect(page.getByText(/Bought \d+/)).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /Close my \d+ shares/ }).click();
  await expect(page.getByText("You're flat")).toBeVisible({ timeout: 10_000 });
});
