import { expect, test } from "@playwright/test";

test("shows the exported forecast, recorded events and finished comparison", async ({
  page,
}, testInfo) => {
  await page.goto("/en/clubs/northbridge");
  await page
    .getByRole("region", { name: "Past results" })
    .getByRole("link")
    .click();
  await expect(page).toHaveURL(/\/en\/matches\/match-example-13$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Northbridge FC vs Harbour Athletic",
  );
  await expect(
    page.getByRole("region", { name: "Outcome probabilities" }),
  ).toContainText("55%");
  await expect(
    page.getByRole("region", { name: "Prediction vs actual" }),
  ).toContainText("Exact score");
  await expect(
    page.getByRole("img", { name: "Formation for Northbridge FC" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Starting lineups" }),
  ).toContainText("Probable");
  await expect(
    page.getByRole("region", { name: "Starting lineups" }),
  ).toContainText("Form 6.7");
  const timeline = page.getByRole("region", { name: "Match timeline" });
  await expect(timeline).toContainText("Yellow card");
  await expect(timeline).toContainText("Goal · Noah Voss");
  await expect(timeline).toContainText("Substitution");
  await expect(timeline).toContainText("Predicted goal · Noah Voss");
  const xg = page.getByRole("region", { name: "Expected goals" });
  await expect(xg).toContainText("1.62");
  await expect(xg.getByText("Not available", { exact: true })).toHaveCount(3);
  await expect(
    page.getByRole("region", { name: "Player availability" }),
  ).toContainText("Estimated");
  await expect(
    page.getByRole("region", { name: "Why this prediction" }),
  ).toContainText("Home defensive form");

  await page.screenshot({
    path: testInfo.outputPath("match-desktop-dark.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
  await page.screenshot({
    path: testInfo.outputPath("match-desktop-light.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: testInfo.outputPath("match-mobile-light.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.screenshot({
    path: testInfo.outputPath("match-mobile-dark.png"),
    fullPage: true,
  });
});

test("uses the Kazakh forecast and unavailable labels", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/kk/matches/match-example-13");
  await expect(
    page.getByRole("region", { name: "Болжамның негізі" }),
  ).toContainText("қорғаныс көрсеткіші");
  await expect(
    page.getByRole("region", { name: "Күтілетін голдар" }),
  ).toContainText("Қолжетімсіз");
  await expect(page.locator("time").first()).toBeVisible();
  await page.getByRole("button", { name: "Түс режимін ауыстыру" }).click();
  expect(errors).toEqual([]);
});

test("opens a scheduled match from the home-page preview", async ({ page }) => {
  await page.goto("/en");
  await page
    .getByRole("region", { name: "Next up" })
    .getByRole("link")
    .first()
    .click();
  await expect(page).toHaveURL(/\/matches\/match-example-14$/);
  await expect(page.locator(".match-score")).toContainText("1–2");
  await expect(page.locator(".match-score")).toContainText("Predicted score");
  await expect(
    page.getByRole("region", { name: "Prediction vs actual" }),
  ).toHaveCount(0);
});
