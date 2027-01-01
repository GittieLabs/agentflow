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
  test(`with only the keyboard, ${width} wide: say what an agent gives back, and use it`, async ({ page }) => {
    test.setTimeout(120_000);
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

    // ── A workflow that uses it ──
    const [workflow, file] = [`Sections ${width}`, `workflows/sections-${width}.workflow.md`];
    const review = page.getByRole("region", { name: "What will change" });
    const shot = async (name: string) => {
      expect(await sideways(page)).toBeLessThanOrEqual(0);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}-${width}.png`, fullPage: true });
    };
    await page.goto("/#/new/workflow");
    await write(page.getByLabel("Name", { exact: true }), workflow);
    await write(page.getByLabel("Step name"), "plan");
    await choose(page.getByLabel("What it does"), agent);
    await press(button(page, "Add a step to follow this"));
    await page.keyboard.type("spare");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Step name")).toBeFocused();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("write");
    await press(page.getByLabel("Repeat for each item in a list"), "Space");
    await expect(page.getByLabel("Name of the list").locator("option")).toHaveText(["sections (List)"]);
    await press(button(page, "Add another source"));
    await choose(page.getByLabel("Part 2 comes from"), "A named result of plan");
    await choose(page.getByLabel("Name of the result"), "verdict (One of a list)");
    await expect(button(page, "From plan: passes verdict, sections")).toBeVisible();
    await shot("choosing");
    await press(button(page, "Review and save"));
    await press(review.getByRole("button", { name: "Save" }));
    await expect(page).toHaveURL(new RegExp(`#/workflow/Sections%20${width}$`));
    expect(readFileSync(fileOf(file), "utf8")).toMatch(/foreach: plan\.artifacts\.sections[^]*verdict/);

    // ── Run it, and read what was passed ──
    const readRun = async (list: string) => {
      await write(page.getByLabel("Message"), "tea");
      await press(button(page, "Run"));
      await expect(page.locator(".run > header")).toContainText("Completed", { timeout: 15_000 });
      await press(page.getByRole("list", { name: "Steps" }).getByRole("button", { name: /^plan / }));
      const detail = page.getByRole("region", { name: "plan", exact: true });
      const items = detail.locator(".results ol > li");
      await expect(items).toHaveCount(2);
      await expect(items.nth(0)).toContainText("The first heading <b>here</b>");
      await expect(items.nth(0)).toContainText("120");
      await expect(items.nth(1)).toContainText("The second heading <b>here</b>");
      await expect(items.nth(1)).toContainText("Left out");
      await expect(detail.getByText("Output", { exact: true })).toBeVisible();
      await shot(`run-${list}`);
      await press(page.getByRole("list", { name: "Steps" }).getByRole("button", { name: /^write / }));
      await press(page.getByRole("list", { name: "Received" }).getByRole("button", { name: `plan: verdict, ${list}` }));
      const passed = page.getByRole("region", { name: "From plan to write" });
      await expect(passed).toContainText(`write repeated for each of 2 ${list}.`);
      await expect(passed).toContainText("plan passed verdict to write.");
      await expect(passed.locator(".results ol > li")).toHaveCount(2);
      await shot(`passed-${list}`);
    };
    await readRun("sections");

    // ── Call the list something else ──
    await page.goto(`/#/edit/agent/${agent}`);
    await write(at("sections", "Name"), "parts");
    await press(button(page, "Review and save"));
    await expect(review).toContainText(`context/${file}`);
    await shot("renaming");
    await press(review.getByRole("button", { name: "Save" }));
    await expect(page).toHaveURL(new RegExp(`#/agent/${agent}$`));
    expect(readFileSync(fileOf(file), "utf8")).toContain("foreach: plan.artifacts.parts");
    await page.goto(`/#/workflow/Sections%20${width}`);
    await readRun("parts");
  });
}
