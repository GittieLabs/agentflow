import { expect, test, type Locator, type Page } from "@playwright/test";
import { tabTo } from "./keys";

const WIDTHS = [1280, 390];
const shot = async (page: Page, name: string) => {
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png`, fullPage: true });
};
/** Nothing is cut off sideways, and everything can be touched. */
async function fits(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  for (const control of await page.locator("main").locator("input, select, textarea, button, a.button, summary").all()) {
    if (!await control.isVisible()) continue;
    const size = await control.evaluate((element: HTMLInputElement) => (
      (element.type === "checkbox" || element.type === "radio" ? element.closest("label") : null) ?? element).getBoundingClientRect().height);
    expect(size).toBeGreaterThanOrEqual(24);
  }
}
const press = async (page: Page, target: Locator, key = "Enter") => {
  await tabTo(page, target);
  await page.keyboard.press(key);
};

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

for (const width of WIDTHS) {
  test(`with only the keyboard, ${width} wide: find a tool, and who uses it`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await tabTo(page, page.getByLabel("Find"));
    await page.keyboard.type("weather");
    await press(page, page.getByRole("link", { name: "Weather forecast" }));
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Weather forecast" })).toBeVisible();
    await expect(main).toContainText("WEATHER_API_KEY, as the header X-Api-Key");
    await expect(main).toContainText("It is set.");
    await expect(main).not.toContainText("pretend-weather-key");
    await fits(page);
    await shot(page, `tool-${width}`);
    await press(page, main.getByRole("link", { name: "forecaster" }));
    await expect(main.getByRole("heading", { name: "forecaster" })).toBeVisible();
    await fits(page);
    await press(page, main.getByRole("link", { name: "Search documents" }));
    await expect(main).toContainText("To change it, edit tools/work.py.");
    await shot(page, `python-tool-${width}`);
    await page.goBack();
    await press(page, main.getByRole("link", { name: "Edit" }));
    await expect(main.getByRole("link", { name: "About Weather forecast" })).toBeVisible();
    await fits(page);
  });
}
