import { expect, test, type Locator, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { tabTo } from "./keys";

const fileOf = (path: string) => join(process.env.E2E_FOLDER!, "context", path);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

/** What someone can do with the keyboard. */
function keyboard(page: Page) {
  const write = async (target: Locator, text: string) => {
    await tabTo(page, target);
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type(text);
  };
  return {
    write,
    press: async (target: Locator, key = "Enter") => {
      await tabTo(page, target);
      await page.keyboard.press(key);
    },
    /** Choose from a list by typing, as the browser allows. */
    choose: async (list: Locator, words: string) => {
      await tabTo(page, list);
      await page.keyboard.type(words);
      await expect(list.locator("option:checked")).toHaveText(words);
    },
  };
}

const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);

for (const width of [1280, 390]) {
  test(`with only the keyboard, ${width} wide: say what an agent gives back`, async ({ page }) => {
    test.setTimeout(60_000);
    await page.setViewportSize({ width, height: 844 });
    const { write, press, choose } = keyboard(page);
    const agent = `plan${width}`;
    await page.goto("/#/new/agent");
    await write(page.getByLabel("Name", { exact: true }), agent);
    await write(page.getByLabel("Instructions"), "plan");
    const all = page.getByRole("group", { name: "Gives back" });
    const at = (group: string, label: string) => all.getByRole("group", { name: group, exact: true }).getByLabel(label, { exact: true }).first();

    await tabTo(page, page.getByRole("radio", { name: "Text, as it writes it" }));
    await page.keyboard.press("ArrowDown");
    await expect(at("result 1", "Name")).toBeFocused();
    await page.keyboard.type("title");
    await write(at("title", "What it is"), "A short title");
    await press(button(page, "Add a result"));
    await page.keyboard.type("sections");
    await choose(at("sections", "Kind"), "List");
    await choose(at("sections", "Each item is"), "Several named parts");
    await write(at("part 1 in sections", "Name"), "heading");
    await press(button(page, "Add a part to sections"));
    await page.keyboard.type("words");
    await choose(at("words in sections", "Kind"), "Number");
    await press(at("words in sections", "Can be left out"), "Space");
    await press(button(page, "Add a result"));
    await page.keyboard.type("verdict");
    await choose(at("verdict", "Kind"), "One of a list");
    await write(at("verdict", "Choices, one on each line"), "ready");
    await page.keyboard.press("Enter");
    await page.keyboard.type("not yet");
    await press(button(page, "Move verdict up"));
    await expect(button(page, "Move verdict up")).toBeFocused();

    expect(await sideways(page)).toBeLessThanOrEqual(0);
    for (const control of await all.locator("input, select, textarea, button").all()) {
      const box = (await control.boundingBox())!;
      const size = (await control.evaluate((element: HTMLInputElement) => element.closest("label")?.getBoundingClientRect().height)) ?? box.height;
      expect(size).toBeGreaterThanOrEqual(24);
    }
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/returns-${width}.png`, fullPage: true });

    await press(button(page, "Review and save"));
    await expect(page.getByRole("region", { name: "What will change" })).toBeVisible();
    await press(button(page, "Save"));
    await expect(page.getByRole("list", { name: "Gives back" })).toContainText("Each item has: heading (Text), words (Number, can be left out)");
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/gives-back-${width}.png`, fullPage: true });
    expect(readFileSync(fileOf(`agents/${agent}.prompt.md`), "utf8")).toBe(`---
name: ${agent}
returns:
  title:
    kind: text
    about: A short title
  verdict:
    kind: choice
    choices: [ready, not yet]
  sections:
    kind: list
    each:
      heading: text
      words:
        kind: number
        optional: true
---

plan
`);
  });
}
