import { expect, test, type Locator, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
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

for (const width of WIDTHS) {
  test(`with only the keyboard, ${width} wide: make a tool`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.setViewportSize({ width, height: 844 });
    const main = page.getByRole("main");
    const button = (name: string) => main.getByRole("button", { name, exact: true });
    const row = (name: string) => main.getByRole("group", { name, exact: true });
    const write = async (target: Locator, text: string) => {
      await tabTo(page, target);
      await page.keyboard.press("ControlOrMeta+a");
      await page.keyboard.type(text);
    };
    const choose = async (list: Locator, words: string) => {
      await tabTo(page, list);
      await page.keyboard.type(words);
      await expect(list.locator("option:checked")).toHaveText(words);
    };
    await page.goto("/#/new/tool");
    await write(main.getByLabel("What it's called"), `Forecast ${width}`);
    await expect(main.getByLabel("Agents know it as")).toHaveValue(`forecast_${width}`);
    await write(main.getByLabel("What it does"), "The forecast for a city, up to 7 days ahead.");
    await write(main.getByLabel("Address", { exact: true }), "https://api.weather.example/v1/{city}/forecast?units=metric&key=hush-hush");
    await press(page, button("Add city as an input"));
    await expect(main.getByLabel("Address", { exact: true })).toHaveValue("https://api.weather.example/v1/{city}/forecast");
    await expect(main).toContainText("The key in this address wasn't kept.");
    await write(row("city").getByLabel("What it is"), "The town, in English");
    await press(page, button("Add an input"));
    await page.keyboard.type("days");
    await choose(row("days").getByLabel("Kind"), "Number");
    await press(page, row("days").getByLabel("Can be left out"), "Space");
    await write(row("key 1").getByLabel("Variable"), "WEATHER_API_KEY");
    await choose(row("WEATHER_API_KEY").getByLabel("Goes"), "as a header");
    await write(row("WEATHER_API_KEY").getByLabel("Its name there"), "X-Api-Key");
    await tabTo(page, main.getByRole("radio", { name: "The whole answer" }));
    await page.keyboard.press("ArrowDown");
    await expect(row("part 1").getByLabel("Name")).toBeFocused();
    await page.keyboard.type("temperature");
    await write(row("temperature").getByLabel("Where it is in the answer"), "current.temp_c");
    await press(page, button("Add a part"));
    await page.keyboard.type("summary");
    await write(row("summary").getByLabel("Where it is in the answer"), "current.condition.text");
    await fits(page);
    await shot(page, `tool-form-${width}`);
    await press(page, button("Review and save"));
    const review = page.getByRole("region", { name: "What will change" });
    await expect(review.getByRole("list", { name: "Before you save" })).toHaveText("Sends WEATHER_API_KEY to api.weather.example.");
    await fits(page);
    await shot(page, `tool-review-${width}`);
    await press(page, review.getByRole("button", { name: "Save" }));
    await expect(page).toHaveURL(new RegExp(`#/tool/forecast_${width}$`));
    await expect(main.getByRole("heading", { name: `Forecast ${width}` })).toBeVisible();
    expect(readFileSync(join(process.env.E2E_FOLDER!, `context/tools/forecast_${width}.tool.md`), "utf8")).toBe(`---
name: forecast_${width}
label: Forecast ${width}
method: GET
address: https://api.weather.example/v1/{city}/forecast
inputs:
  city:
    kind: text
    about: The town, in English
  days:
    kind: number
    optional: true
always:
  query:
    units: metric
keys:
  - variable: WEATHER_API_KEY
    header: X-Api-Key
take:
  temperature: current.temp_c
  summary: current.condition.text
approval: true
---

The forecast for a city, up to 7 days ahead.
`);
  });
}
