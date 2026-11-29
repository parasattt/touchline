import { expect, test } from "@playwright/test";

test.use({ timezoneId: "Asia/Almaty" });

test("opens a club from search and shows local kickoff and UTC", async ({
  page,
}, testInfo) => {
  await page.goto("/en");
  const search = page.getByRole("combobox", { name: "Find a club" });
  await search.fill("NFC");
  await search.press("ArrowDown");
  await search.press("Enter");
  await expect(page).toHaveURL(/\/en\/clubs\/northbridge$/);
  await expect(
    page.getByRole("heading", { name: "Northbridge FC", level: 1 }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "League standing" }),
  ).toContainText("22");
  await expect(page.getByRole("region", { name: "Last five" })).toContainText(
    "W",
  );

  const upcoming = page.getByRole("region", {
    name: "Upcoming league fixtures",
  });
  const upcomingCard = upcoming.getByRole("link", {
    name: /harbour athletic.*northbridge fc/i,
  });
  await expect(upcomingCard).toContainText("Most likely score · 14% chance");
  await expect(upcomingCard).toContainText("Medium · 62%");
  const time = upcomingCard.locator("time");
  await expect(time).toContainText(/Dec 3.*1:00.*AM/);

  await expect(
    page.getByRole("region", { name: "Past results" }),
  ).toContainText("2–1");
  await page.getByRole("heading", { level: 1 }).click();
  await page.screenshot({
    path: testInfo.outputPath("club-desktop-dark.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
  await page.screenshot({
    path: testInfo.outputPath("club-desktop-light.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(mobileOverflow).toBeLessThanOrEqual(1);
  await page.screenshot({
    path: testInfo.outputPath("club-mobile-light.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.screenshot({
    path: testInfo.outputPath("club-mobile-dark.png"),
    fullPage: true,
  });

  // Direct click from Club prediction card -> Match page
  await upcomingCard.click();
  await expect(page).toHaveURL(/\/en\/matches\/match-example-14$/);
});

test("shows localized missing data for an indexed club without a profile export", async ({
  page,
}) => {
  await page.goto("/ru/clubs/harbour-athletic");
  await expect(
    page.getByRole("heading", { name: "Harbour Athletic", level: 1 }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Положение в лиге" }),
  ).toContainText("Недоступно");
  await expect(
    page.getByRole("region", { name: "Предстоящие матчи лиги" }),
  ).toContainText("Нет данных");
});
