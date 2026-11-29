import { expect, test } from "@playwright/test";

test("shows the complete fixture ledger and links to the match", async ({
  page,
}, testInfo) => {
  await page.goto("/en");
  const footer = page.getByRole("contentinfo");
  await expect(footer).toContainText("Not betting advice");
  await expect(footer).toContainText("football-data.co.uk");
  await expect(footer.getByRole("link")).toHaveCount(2);
  await footer.getByRole("link", { name: "Prediction accuracy" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Prediction accuracy",
  );
  await expect(page.getByText("100%", { exact: true })).toBeVisible();
  const ledger = page.getByRole("region", { name: "Evaluated predictions" });
  await expect(ledger.getByRole("listitem")).toHaveCount(1);
  await expect(ledger).toContainText("Brier score");
  await expect(ledger).toContainText("0.305");
  await expect(ledger).toContainText("55%");

  await page.screenshot({
    path: testInfo.outputPath("accuracy-desktop-dark.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/light/);
  await page.screenshot({
    path: testInfo.outputPath("accuracy-desktop-light.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: testInfo.outputPath("accuracy-mobile-light.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "Switch color theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.screenshot({
    path: testInfo.outputPath("accuracy-mobile-dark.png"),
    fullPage: true,
  });
  await ledger
    .getByRole("link", { name: "Northbridge FC vs Harbour Athletic" })
    .click();
  await expect(page).toHaveURL(/\/matches\/match-example-13$/);
});
