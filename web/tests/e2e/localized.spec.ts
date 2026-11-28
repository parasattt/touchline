import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import en from "../../messages/en.json" with { type: "json" };
import kk from "../../messages/kk.json" with { type: "json" };
import ru from "../../messages/ru.json" with { type: "json" };

async function audit(page: Page) {
  await expect(page).toHaveTitle("Touchline");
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

for (const [locale, copy] of Object.entries({ en, kk, ru })) {
  test(`navigates and audits the core pages in ${locale}`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto(`/${locale}`);
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      copy.Shell.title,
    );

    await test.step("Search", async () => {
      await expect(
        page.getByRole("button", { name: copy.Shell.theme }),
      ).toBeEnabled();
      const input = page.getByRole("combobox", { name: copy.Home.search });
      await input.fill("NFC");
      await input.press("ArrowDown");
      await expect(page.getByRole("listbox")).toBeVisible();
      await expect(page.getByRole("option", { selected: true })).toContainText(
        "Northbridge",
      );
      await audit(page);
      await input.press("Enter");
    });

    await test.step("Club", async () => {
      await expect(page).toHaveURL(`/${locale}/clubs/northbridge`);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(
        "Northbridge FC",
      );
      await audit(page);
      await page
        .getByRole("region", { name: copy.Club.results })
        .getByRole("link")
        .click();
    });

    await test.step("Match", async () => {
      await expect(page).toHaveURL(`/${locale}/matches/match-example-13`);
      await expect(
        page.getByRole("region", { name: copy.Match.why }),
      ).toBeVisible();
      await audit(page);
      await page.getByRole("link", { name: copy.Leagues.PL }).click();
    });

    await test.step("History", async () => {
      await expect(page).toHaveURL(`/${locale}/leagues/PL`);
      const season = page.getByRole("combobox", { name: copy.History.season });
      await season.selectOption("2014-2015");
      await page.getByRole("button", { name: copy.History.show }).click();
      await expect(
        page.getByRole("region", { name: copy.History.fixtures }),
      ).toContainText("Old Town FC");
      await audit(page);
      await page
        .getByRole("contentinfo")
        .getByRole("link", { name: copy.Shell.accuracy })
        .click();
    });

    await test.step("Accuracy", async () => {
      await expect(page).toHaveURL(`/${locale}/accuracy`);
      await expect(
        page.getByRole("region", { name: copy.Accuracy.ledger }),
      ).toContainText("Northbridge");
      await audit(page);
    });
  });
}
