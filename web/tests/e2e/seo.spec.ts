import { expect, test, type APIResponse } from "@playwright/test";

function expectPng(response: APIResponse, png: Buffer) {
  expect(response.ok()).toBeTruthy();
  expect(response.headers()["content-type"]).toBe("image/png");
  expect(response.headers()["cache-control"]).toMatch(/max-age=300/);
  expect(png.subarray(0, 8).toString("hex")).toBe("89504e470d0a1a0a");
  expect(png.readUInt32BE(16)).toBe(1200);
  expect(png.readUInt32BE(20)).toBe(630);
}

test("serves crawl metadata and the app manifest", async ({ request }) => {
  const [robots, sitemap, manifest] = await Promise.all([
    request.get("/robots.txt"),
    request.get("/sitemap.xml"),
    request.get("/manifest.webmanifest"),
  ]);
  expect(robots.ok()).toBeTruthy();
  expect(await robots.text()).toMatch(
    /Sitemap: https?:\/\/[^\n]+\/sitemap\.xml/,
  );
  expect(sitemap.ok()).toBeTruthy();
  const xml = await sitemap.text();
  expect(xml).toContain("/kk/predictions</loc>");
  expect(xml).toContain("/ru/clubs/northbridge</loc>");
  expect(xml).toContain("/en/matches/match-example-14</loc>");
  expect(xml).toContain('hreflang="x-default"');
  expect(manifest.ok()).toBeTruthy();
  expect(await manifest.json()).toMatchObject({
    name: "Touchline",
    background_color: "#080C14",
    theme_color: "#10B981",
  });
});

for (const locale of ["en", "kk", "ru"] as const) {
  test(`${locale} canonicals, alternates, and share cards`, async ({
    page,
    request,
  }) => {
    const match = `/${locale}/matches/match-example-14`;
    const club = `/${locale}/clubs/northbridge`;

    for (const path of [match, club]) {
      await page.goto(path);
      const canonical = await page
        .locator('link[rel="canonical"]')
        .getAttribute("href");
      expect(new URL(canonical!).pathname).toBe(path);
      for (const lang of ["en", "kk", "ru", "x-default"]) {
        const href = await page
          .locator(`link[rel="alternate"][hreflang="${lang}"]`)
          .getAttribute("href");
        expect(new URL(href!).pathname).toBe(
          path.replace(
            `/${locale}/`,
            `/${lang === "x-default" ? "en" : lang}/`,
          ),
        );
      }
      const og = await page
        .locator('meta[property="og:image"]')
        .getAttribute("content");
      const image = new URL(og!);
      expect(image.pathname).toBe(`${path}/opengraph-image`);
      await expect(page.locator('meta[name="twitter:card"]')).toHaveAttribute(
        "content",
        "summary_large_image",
      );

      const response = await request.get(image.pathname + image.search);
      expectPng(response, await response.body());

      if (path === match) {
        const jsonLd = await page
          .locator('script[type="application/ld+json"]')
          .textContent();
        expect(JSON.parse(jsonLd!)).toMatchObject({
          "@type": "SportsEvent",
          url: canonical,
        });
      }
    }
  });
}

test("renders the recorded score card for a finished match and 404s a missing match", async ({
  request,
}) => {
  const result = await request.get(
    "/en/matches/match-example-13/opengraph-image",
  );
  expectPng(result, await result.body());
  const missing = await request.get(
    "/en/matches/match-nonexistent/opengraph-image",
  );
  expect(missing.status()).toBe(404);
});
