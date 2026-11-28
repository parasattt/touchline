import { expect, test } from "@playwright/test";

for (const { name, width, height } of [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
]) {
  test(`defaults to English and switches locale and theme on ${name}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    await expect(page).toHaveURL(/\/en$/);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(page.getByText("SAMPLE DATA", { exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "European league football",
    );
    await page.screenshot({
      path: testInfo.outputPath(`${name}-dark.png`),
      fullPage: true,
    });

    await page.getByRole("button", { name: "Switch color theme" }).click();
    await expect(page.locator("html")).toHaveClass(/light/);
    await page.screenshot({
      path: testInfo.outputPath(`${name}-light.png`),
      fullPage: true,
    });
    await page.getByRole("link", { name: "Қазақша" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "kk");
    await expect(page.locator("html")).toHaveClass(/light/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Еуропа лигаларындағы футбол",
    );

    await page.getByRole("link", { name: "Русский" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "ru");
    await expect(page.getByText("SAMPLE DATA", { exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Футбол европейских лиг",
    );
  });
}
