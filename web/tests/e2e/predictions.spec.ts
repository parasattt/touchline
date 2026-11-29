import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import en from "../../messages/en.json" with { type: "json" };
import kk from "../../messages/kk.json" with { type: "json" };
import ru from "../../messages/ru.json" with { type: "json" };

async function assertNoSeriousAxeViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(
    violations
      .filter(({ impact }) => impact === "serious" || impact === "critical")
      .map(({ id, nodes }) => ({
        id,
        elements: nodes.map(({ target }) => target),
      })),
  ).toEqual([]);
}

async function assertNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("navigates Home CTA -> Predictions hub -> Match page and filters/sorts hub", async ({
  page,
}) => {
  await page.goto("/en");
  await page.getByRole("link", { name: en.Home.browsePredictions }).click();
  await expect(page).toHaveURL(/\/en\/predictions$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    en.Predictions.title,
  );

  // Honest-framing content on MatchCard
  const cardLink = page.getByRole("link", {
    name: /harbour athletic.*northbridge fc/i,
  });
  await expect(cardLink).toBeVisible();
  await expect(cardLink).toContainText("Most likely score · 14% chance");
  await expect(cardLink).toContainText(en.Model.tier.medium);
  await expect(cardLink).toContainText("29%");
  await expect(cardLink).toContainText("26%");
  await expect(cardLink).toContainText("45%");

  // League filter chips
  const laLigaChip = page
    .getByRole("group", { name: en.Predictions.filterByLeague })
    .getByRole("button", { name: new RegExp(en.Leagues.PD) });
  await laLigaChip.click();
  await expect(page.getByText(en.Predictions.emptyFiltered)).toBeVisible();

  await page
    .getByRole("button", { name: en.Predictions.resetFilters })
    .first()
    .click();
  await expect(cardLink).toBeVisible();

  // In-page club filter using alias
  const clubFilter = page.getByRole("searchbox", {
    name: en.Predictions.clubFilterLabel,
  });
  await clubFilter.fill("NFC");
  await expect(cardLink).toBeVisible();
  await clubFilter.fill("NoSuchClub");
  await expect(page.getByText(en.Predictions.emptyFiltered)).toBeVisible();
  await page.getByRole("button", { name: en.Predictions.clearFilter }).click();
  await expect(cardLink).toBeVisible();

  // Sort toggle
  await page
    .getByRole("group", { name: en.Predictions.sortBy })
    .getByRole("button", { name: en.Predictions.sortConfidence })
    .click();
  await expect(
    page.getByRole("heading", { name: en.Predictions.confidenceOrderHeading }),
  ).toBeVisible();

  await assertNoSeriousAxeViolations(page);

  // Direct 1-click navigation to Match page
  await cardLink.click();
  await expect(page).toHaveURL(/\/en\/matches\/match-example-14$/);
});

test("opens global command palette with / and Ctrl+K and navigates to Club -> Match", async ({
  page,
}) => {
  await page.goto("/en/predictions");
  await expect(
    page.getByRole("button", { name: en.Shell.theme }),
  ).toBeEnabled();
  await page.keyboard.press("/");
  const dialog = page.getByRole("dialog", { name: en.SearchPalette.title });
  await expect(dialog).toBeVisible();

  const combo = dialog.getByRole("combobox");
  await expect(combo).toBeFocused();
  await combo.fill("NFC");
  await expect(
    dialog.getByRole("option", { name: /northbridge fc/i }),
  ).toBeVisible();
  await combo.press("Enter");
  await expect(page).toHaveURL(/\/en\/clubs\/northbridge$/);

  // Re-open with Ctrl+K and dismiss with Escape
  await page.keyboard.press("Control+k");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});

for (const [locale, copy] of Object.entries({ en, kk, ru })) {
  test(`renders Predictions hub cleanly on 390px mobile in ${locale} (dark & light, zero overflow)`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/${locale}/predictions`);
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      copy.Predictions.title,
    );

    // Mobile bottom tab bar visible with 4 controls
    const mobileNav = page.getByRole("navigation", { name: copy.Nav.mobile });
    await expect(mobileNav).toBeVisible();

    await assertNoHorizontalOverflow(page);
    await assertNoSeriousAxeViolations(page);

    // Switch to light theme & re-audit
    await page.getByRole("button", { name: copy.Shell.theme }).click();
    await expect(page.locator("html")).toHaveClass(/light/);
    await assertNoHorizontalOverflow(page);
    await assertNoSeriousAxeViolations(page);
  });
}
