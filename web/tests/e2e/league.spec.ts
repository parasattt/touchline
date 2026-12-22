import { expect, test } from "@playwright/test";

test("browses seasons and links to archived matches and clubs", async ({
  page,
}, testInfo) => {
  await page.goto("/en");
  await page
    .getByRole("region", { name: "Leagues" })
    .getByRole("link", { name: "Premier League" })
    .click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Premier League",
  );
  await expect(page.getByRole("combobox", { name: "Season" })).toHaveValue(
    "2026-2027",
  );
  await expect(page.getByRole("combobox", { name: "Matchweek" })).toHaveValue(
    "13",
  );
  await page.getByRole("combobox", { name: "Matchweek" }).selectOption("14");
  await page.getByRole("button", { name: "Show fixtures" }).click();
  await expect(
    page.getByRole("region", { name: "Fixtures and results" }),
  ).toContainText("Scheduled");
  await page
    .getByRole("combobox", { name: "Season" })
    .selectOption("2014-2015");
  await page.getByRole("button", { name: "Show fixtures" }).click();
  await expect(page).toHaveURL(/season=2014-2015/);
  await expect(page.getByRole("combobox", { name: "Matchweek" })).toHaveValue(
    "1",
  );
  const standings = page.getByRole("region", {
    name: "Results-based standings",
  });
  await expect(
    standings.getByRole("row").filter({ hasText: "Northbridge FC" }),
  ).toContainText("3");
  await expect(
    standings.getByRole("row").filter({ hasText: "Old Town FC" }),
  ).toContainText("0");

  await page.screenshot({
    path: testInfo.outputPath("league-desktop-dark.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
  await page.screenshot({
    path: testInfo.outputPath("league-desktop-light.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(mobileOverflow).toBeLessThanOrEqual(1);
  await page.screenshot({
    path: testInfo.outputPath("league-mobile-light.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.screenshot({
    path: testInfo.outputPath("league-mobile-dark.png"),
    fullPage: true,
  });

  const matches = page.getByRole("region", { name: "Fixtures and results" });
  // Clicking directly on a club name in the fixtures list must open the match page, not the club page
  await matches.getByText("Old Town FC", { exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Northbridge FC vs Old Town FC",
  );
  await expect(page.locator(".match-score")).toContainText("2–1");
  await page.getByRole("link", { name: "Old Town FC" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Old Town FC",
  );
  await expect(
    page.getByRole("region", { name: "League standing" }),
  ).toContainText("Not available");
});

test("shows localized empty archive states", async ({ page }) => {
  await page.goto("/ru/leagues/FL1");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Лига 1");
  await expect(
    page.getByRole("region", { name: "Матчи и результаты" }),
  ).toContainText("Нет матчей");
});
