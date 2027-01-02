import { expect, test, type Page } from "@playwright/test";
import { tabTo } from "./keys";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const box = (page: Page, name: string) => page.getByRole("group", { name: /^Diagram/ }).getByRole("button", { name: new RegExp(`^${name}`) });
const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
const PICTURES = process.env.E2E_PICTURES;

test.beforeEach(async ({ page }) => {
  await page.goto("http://127.0.0.1:8457/#token=browser-test-token");
  await expect(page.getByRole("navigation")).toBeVisible();
});

for (const width of [1280, 390]) {
  test(`with only the keyboard, ${width} wide: see where a message goes, then ask`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("http://127.0.0.1:8457/#/ask");
    const message = page.getByRole("textbox", { name: "Message" });
    await tabTo(page, message);
    await page.keyboard.type("I want my money back");
    await tabTo(page, button(page, "See where it goes"));
    await page.keyboard.press("Enter");
    const path = page.getByRole("list", { name: "Where it goes" });
    await expect(path.getByRole("listitem")).toHaveText([/^Went to support.*“It says <b>back<\/b>\.”/, /^Then to refund/]);
    await expect(box(page, "refund")).toContainText("Chosen");
    await expect(box(page, "sales")).toContainText("Not chosen");
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    if (PICTURES) await page.screenshot({ path: `${PICTURES}/where-${width}.png`, fullPage: true });
    await tabTo(page, button(page, "Ask"));
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "refund", level: 2 })).toBeVisible();
    await expect(page.getByRole("list", { name: "How it was chosen" }).getByRole("listitem")).toHaveCount(2);
    await expect(page.getByText("Finished: I want my money back").first()).toBeVisible();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    if (PICTURES) await page.screenshot({ path: `${PICTURES}/run-${width}.png`, fullPage: true });
    await tabTo(page, button(page, "Run again"));
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "Ask", level: 2 })).toBeVisible();
    await expect(message).toHaveValue("I want my money back");
  });
}

test("filling in what was missing", async ({ page }) => {
  await page.goto("http://127.0.0.1:8457/#/ask");
  await page.getByRole("textbox", { name: "Message" }).fill("What does it cost?");
  await button(page, "See where it goes").click();
  await expect(page.getByText("To run, it also needs currency.")).toBeVisible();
  await button(page, "Ask").click();
  await button(page, "Fill these in").click();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue("What does it cost?");
  await page.getByLabel("currency").fill("euros");
  await button(page, "Run").click();
  await expect(page.getByText("Finished: What does it cost?").first()).toBeVisible();
});

test("pressing a place opens it, by mouse", async ({ page }) => {
  await page.goto("http://127.0.0.1:8457/#/ask");
  await box(page, "refund").click();
  await expect(page.getByRole("heading", { name: "refund", level: 2 })).toBeVisible();
});

test("grouping the sidebar by domain", async ({ page }) => {
  const nav = page.getByRole("navigation");
  await nav.getByRole("checkbox", { name: "Group by domain" }).press("Space");
  await expect(nav.getByRole("list", { name: "support" }).getByRole("link")).toHaveText(["support", "refund", "answer", "repair"]);
  await nav.getByRole("link", { name: "plan" }).click();
  await page.reload();
  await expect(nav.getByRole("list", { name: "In no domain" }).getByRole("link")).toHaveText(["plan", "New workflow", "New agent", "New domain"]);
  if (PICTURES) await page.screenshot({ path: `${PICTURES}/grouped.png`, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("http://127.0.0.1:8457/#/");
  await page.reload();
  expect(await sideways(page)).toBeLessThanOrEqual(0);
  if (PICTURES) await page.screenshot({ path: `${PICTURES}/grouped-390.png`, fullPage: true });
});
