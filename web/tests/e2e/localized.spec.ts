import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import en from "../../messages/en.json" with { type: "json" };
import kk from "../../messages/kk.json" with { type: "json" };
import ru from "../../messages/ru.json" with { type: "json" };

async function audit(page: Page) {
  await expect(page).toHaveTitle(/^(?:.+ \| )?Touchline$/);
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
  test(`navigates and audits the core pages in ${locale}`, async ({
    page,
  }, testInfo) => {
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
      const reliability = page.getByRole("region", {
        name: copy.Model.reliability,
      });
      await expect(reliability).toContainText(copy.Model.tier.medium);
      await expect(reliability).toContainText(copy.Model.likelyScore);
      await expect(reliability).toContainText("55");
      await expect(reliability).toContainText("12");
      await expect(
        page.getByRole("region", { name: copy.Match.why }),
      ).toContainText(copy.Model.template);
      await expect(
        page.getByRole("region", { name: copy.Match.timeline }),
      ).toContainText(copy.Model.illustrative);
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

    await test.step("About the model", async () => {
      await page
        .getByRole("contentinfo")
        .getByRole("link", { name: copy.Model.title })
        .click();
      await expect(page).toHaveURL(`/${locale}/about-the-model`);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(
        copy.Model.title,
      );
      await expect(
        page.getByRole("region", { name: copy.Model.headline }),
      ).toContainText("50");
      await expect(
        page.getByRole("heading", { name: copy.Model.byLeague }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: copy.Model.calibration }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: copy.Model.scorers }),
      ).toBeVisible();
      await audit(page);
      if (locale === "en") {
        await page.screenshot({
          path: testInfo.outputPath("model-desktop-dark.png"),
          fullPage: true,
        });
        await page.getByRole("button", { name: copy.Shell.theme }).click();
        await expect(page.locator("html")).toHaveClass(/light/);
        await page.screenshot({
          path: testInfo.outputPath("model-desktop-light.png"),
          fullPage: true,
        });
      }
    });
  });
}

test.describe("light theme with reduced motion", () => {
  test.use({ reducedMotion: "reduce", viewport: { width: 390, height: 844 } });

  test("keeps keyboard access and passes the core page audits", async ({
    page,
  }, testInfo) => {
    test.setTimeout(90_000);
    await page.addInitScript(() => localStorage.setItem("theme", "light"));
    await page.goto("/en");
    const theme = page.getByRole("button", { name: en.Shell.theme });
    await expect(theme).toBeEnabled();
    await expect(theme).toHaveCSS("transition-property", "none");
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: en.Shell.skip })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("main")).toBeFocused();

    for (const path of [
      "/en",
      "/en/predictions",
      "/en/clubs/northbridge",
      "/en/matches/match-example-13",
      "/en/leagues/PL",
      "/en/accuracy",
      "/en/about-the-model",
    ]) {
      await test.step(path, async () => {
        await page.goto(path);
        await expect(page.locator("html")).toHaveClass(/light/);
        await audit(page);
      });
    }
    await page.screenshot({
      path: testInfo.outputPath("model-mobile-light.png"),
      fullPage: true,
    });
    await theme.click();
    await expect(page.locator("html")).toHaveClass(/dark/);
    await page.screenshot({
      path: testInfo.outputPath("model-mobile-dark.png"),
      fullPage: true,
    });
  });
});
