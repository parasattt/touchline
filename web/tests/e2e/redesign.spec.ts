import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import kk from "../../messages/kk.json" with { type: "json" };
import ru from "../../messages/ru.json" with { type: "json" };

const routes = [
  "",
  "/predictions",
  "/clubs/northbridge",
  "/leagues/PL",
  "/matches/match-example-13",
  "/matches/match-example-14",
  "/accuracy",
  "/about-the-model",
];

test.use({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });

for (const locale of ["en", "kk", "ru"]) {
  for (const theme of ["dark", "light"]) {
    test(`390 px ${locale} ${theme} routes fit the viewport and pass axe`, async ({
      page,
    }) => {
      test.setTimeout(120_000);
      await page.addInitScript(
        (value) => localStorage.setItem("theme", value),
        theme,
      );
      for (const route of routes) {
        await test.step(route || "home", async () => {
          await page.goto(`/${locale}${route}`);
          await expect(page.locator("html")).toHaveClass(theme);
          await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
          const layout = await page.evaluate(async () => {
            await document.fonts.ready;
            const { documentElement } = document;
            const viewport = documentElement.clientWidth;
            const main = document.querySelector("main")!;
            return {
              viewport,
              pageWidth: documentElement.scrollWidth,
              bodyWidth: document.body.scrollWidth,
              mainWidth: main.clientWidth,
              mainContentWidth: main.scrollWidth,
            };
          });
          expect(layout.viewport).toBe(390);
          expect(layout.pageWidth).toBe(layout.viewport);
          expect(layout.bodyWidth).toBe(layout.viewport);
          expect(layout.mainContentWidth).toBe(layout.mainWidth);

          if (locale === "ru" && route === "/matches/match-example-13") {
            const notice = page.getByText(ru.Model.illustrative, {
              exact: true,
            });
            await expect(notice).toBeVisible();
            expect(
              await notice.evaluate((node) => node.scrollWidth),
            ).toBeLessThanOrEqual(
              await notice.evaluate((node) => node.clientWidth),
            );
          }

          const { violations } = await new AxeBuilder({ page }).analyze();
          expect(
            violations
              .filter(
                ({ impact }) => impact === "serious" || impact === "critical",
              )
              .map(({ id, nodes }) => ({
                id,
                elements: nodes.map(({ target }) => target),
              })),
          ).toEqual([]);
        });
      }
    });
  }
}

test("Kazakh extended Cyrillic renders in both self-hosted fonts", async ({
  page,
}) => {
  await page.goto("/kk");
  const missing = await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = 64;
    canvas.height = 64;
    const ctx = canvas.getContext("2d")!;
    const glyphs = "ӘҒҚҢӨҰҮҺІәғқңөұүһі";
    const style = getComputedStyle(document.body);

    function pixels(glyph: string, stack: string) {
      ctx.clearRect(0, 0, 64, 64);
      ctx.font = `600 40px ${stack}`;
      ctx.fillText(glyph, 2, 47);
      return canvas.toDataURL();
    }

    const unmatched = [];
    for (const type of ["display", "ui"]) {
      const families = [
        `--type-${type}-cyrillic`,
        `--type-${type}-cyrillic-ext`,
      ]
        .map((token) => style.getPropertyValue(token).trim())
        .join(", ");
      const faces = await document.fonts.load(`600 40px ${families}`, glyphs);
      if (faces.length !== 2) unmatched.push(`${type} subsets`);

      const stack = `${families}, monospace`;
      for (const glyph of glyphs) {
        if (pixels(glyph, stack) === pixels(glyph, "monospace"))
          unmatched.push(`${type} ${glyph}`);
      }
      // Prove the comparison can detect fallback for text outside these subsets.
      if (pixels("A", stack) !== pixels("A", "monospace"))
        unmatched.push(`${type} fallback control`);
    }
    return unmatched;
  });
  expect(missing).toEqual([]);
});

test("Kazakh mobile search links to the hub and opens a forecast", async ({
  page,
}) => {
  await page.goto("/kk");
  await page.getByRole("button", { name: kk.Nav.search, exact: true }).click();
  const palette = page.getByRole("dialog", { name: kk.SearchPalette.title });
  await palette
    .getByRole("link", { name: kk.SearchPalette.predictionsLink })
    .click();
  await expect(page).toHaveURL("/kk/predictions");
  await page
    .getByRole("link", { name: /harbour athletic.*northbridge fc/i })
    .click();
  await expect(page).toHaveURL("/kk/matches/match-example-14");
});
