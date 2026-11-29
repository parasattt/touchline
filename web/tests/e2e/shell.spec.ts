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
      caret: "initial",
    });

    await page.getByRole("button", { name: "Switch color theme" }).click();
    await expect(page.locator("html")).toHaveClass(/light/);
    await page.screenshot({
      path: testInfo.outputPath(`${name}-light.png`),
      fullPage: true,
      caret: "initial",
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

test("opens and dismisses the club search list by keyboard", async ({
  page,
}) => {
  await page.goto("/en");
  const search = page.getByRole("combobox", { name: "Find a club" });
  await search.fill("NFC");
  const option = page.getByRole("option", { name: /northbridge fc/i });
  await expect(option).toBeVisible();
  await search.press("ArrowDown");
  await expect(option).toHaveAttribute("aria-selected", "true");
  await expect(search).toBeFocused();
  await search.press("Escape");
  await expect(search).toHaveAttribute("aria-expanded", "false");
  await search.fill("No matching club");
  await expect(
    page.getByRole("status").filter({ hasText: "No clubs found." }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Leagues" }).getByRole("link"),
  ).toHaveCount(5);
  await expect(
    page
      .getByRole("region", { name: "Next up" })
      .getByRole("link", { name: /harbour.+northbridge/i }),
  ).toContainText("Most likely score");
  await expect(
    page.getByRole("region", { name: "Honest accuracy, published upfront" }),
  ).toContainText("50%");
  await expect(
    page.getByRole("region", { name: "How Touchline works" }),
  ).toBeVisible();
});
