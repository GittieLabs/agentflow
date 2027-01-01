import { expect, test, type Locator, type Page } from "@playwright/test";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const fileOf = (name: string) => join(process.env.E2E_FOLDER!, "context/workflows", `${name}.workflow.md`);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const steps = (page: Page) => page.getByRole("list", { name: "Steps" });
const pick = (page: Page, name: string) => steps(page).getByRole("button", { name: new RegExp(`^${name} `) }).click();
const review = (page: Page) => page.getByRole("region", { name: "What will change" });

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

/** Press Tab until something has the focus, as someone without a mouse would. */
async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let press = 0; press < 150; press++) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`The keyboard can't reach ${target}`);
}

test("build, try, save and run a workflow with only the keyboard", async ({ page }) => {
  test.setTimeout(60_000);
  const press = async (target: Locator, key = "Enter") => {
    await tabTo(page, target);
    await page.keyboard.press(key);
  };
  const write = async (label: string, text: string) => {
    await tabTo(page, page.getByLabel(label, { exact: true }));
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type(text);
  };
  /** Choose from a list by typing, as the browser allows. */
  const choose = async (label: string, words: string) => {
    const list = page.getByLabel(label, { exact: true });
    await tabTo(page, list);
    await page.keyboard.type(words);
    await expect(list.locator("option:checked")).toHaveText(words);
  };
  const tick = (label: string) => press(page.getByLabel(label, { exact: true }), "Space");

  await press(page.getByRole("link", { name: "New workflow" }));
  await write("Name", "Keys");
  await write("Step name", "cut");
  await choose("What it does", "Split");
  await press(button(page, "Add a step to follow this"));
  await expect(page.getByLabel("Step name")).toBeFocused();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("each");
  await choose("What it does", "writer");
  await tick("Repeat for each item in a list");
  await write("Name of the list", "items");
  await press(button(page, "Add a step to follow this"));
  await write("Step name", "facts");
  await choose("What it does", "spare");
  await press(steps(page).getByRole("button", { name: /^each / }));
  await press(button(page, "Add another step to follow this"));
  await write("Step name", "style");
  await choose("What it does", "spare");
  await press(button(page, "Add a step to follow this"));
  await write("Step name", "join");
  await choose("What it does", "spare");
  await press(steps(page).getByRole("button", { name: /^facts / }));
  await tick("join");
  await press(steps(page).getByRole("button", { name: /^join / }));
  await press(button(page, "Add another source"));
  await choose("Part 2 comes from", "The output of facts");

  await expect(button(page, "Try it")).toBeEnabled();
  await press(button(page, "Try it"));
  await write("Message", "tea");
  await press(button(page, "Run without saving"));
  await expect(page.getByText("Tried, not saved")).toBeVisible();
  await expect(page.getByRole("region", { name: "Answer" })).toContainText("Finished:", { timeout: 15_000 });
  expect(existsSync(fileOf("keys"))).toBe(false);

  await page.goto("/#/new/workflow");
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Keys");
  await press(button(page, "Review and save"));
  await press(review(page).getByRole("button", { name: "Save" }));
  await expect(page).toHaveURL(/#\/workflow\/Keys$/);
  const text = readFileSync(fileOf("keys"), "utf8");
  expect(text).toMatch(/foreach: cut\.artifacts\.items/);
  expect(text).toMatch(/facts: facts\.text/);

  await write("Message", "cake");
  await press(button(page, "Run"));
  await expect(page.getByRole("region", { name: "Answer" })).toContainText("Finished:", { timeout: 15_000 });
});

test("insert a step, rename it and delete it", async ({ page }) => {
  const save = async () => {
    await button(page, "Review and save").click();
    await review(page).getByRole("button", { name: "Save" }).click();
    await expect(page).toHaveURL(/#\/workflow\/Inserting$/);
    const text = readFileSync(fileOf("inserting"), "utf8");
    await page.goto("/#/edit/workflow/Inserting");
    return text;
  };
  const before = readFileSync(fileOf("inserting"), "utf8");
  await page.goto("/#/edit/workflow/Inserting");
  await button(page, "Add a step after draft").click();
  await page.getByLabel("What it does").selectOption({ label: "spare" });
  const inserted = await save();
  expect(inserted).toContain("next: step-1");
  expect(inserted).toContain("next: edit");
  expect(inserted).toContain("# Keep this");

  await pick(page, "edit");
  await page.getByLabel("Comes from").selectOption({ label: "The output of step-1" });
  await pick(page, "step-1");
  await page.getByLabel("Step name").fill("check");
  const renamed = await save();
  expect(renamed).toContain("check.text");
  expect(renamed).not.toContain("step-1");

  await pick(page, "check");
  await button(page, "Delete step").click();
  await button(page, "Delete check").click();
  await expect(steps(page).getByText("Needs a new source")).toBeVisible();
  await expect(button(page, "Review and save")).toBeDisabled();
  await pick(page, "edit");
  await expect(page.getByText("This used the output of check, which isn't in this workflow any more.")).toBeVisible();
  await page.getByLabel("Comes from").selectOption({ label: "The output of draft" });
  expect(await save()).toBe(before);
});

test("changes to steps can be put onto a file that was changed elsewhere", async ({ page }) => {
  await page.goto("/#/edit/workflow/Shared");
  await pick(page, "edit");
  await page.getByLabel("Stop the run").check();
  await expect(button(page, "Review and save")).toBeEnabled();
  writeFileSync(fileOf("shared"), readFileSync(fileOf("shared"), "utf8").replace("agent: writer", "agent: spare"));
  await button(page, "Review and save").click();
  await review(page).getByRole("button", { name: "Save" }).click();
  await button(page, "Apply my changes to the new version").click();
  await pick(page, "draft");
  await expect(page.getByLabel("What it does").locator("option:checked")).toHaveText("spare");
  await button(page, "Review and save").click();
  await review(page).getByRole("button", { name: "Save" }).click();
  await expect(page).toHaveURL(/#\/workflow\/Shared$/);
  const text = readFileSync(fileOf("shared"), "utf8");
  expect(text).toContain("agent: spare");
  expect(text).toContain("on_error: abort");
});

test("the diagram can't be dragged out of sight, and can be made taller", async ({ page }) => {
  await page.goto("/#/edit/workflow/Inserting");
  const graph = page.locator(".graph");
  const box = graph.getByRole("button").first();
  await expect(box).toBeVisible();
  const drag = async (from: { x: number; y: number }, by: { x: number; y: number }) => {
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x + by.x, from.y + by.y, { steps: 8 });
    await page.mouse.up();
  };
  /** Where the first step is in the diagram, whatever else on the page moves. */
  const place = async () => {
    const [outer, inner] = [(await graph.boundingBox())!, (await box.boundingBox())!];
    return { x: inner.x - outer.x, y: inner.y - outer.y, outer };
  };
  const before = await place();
  for (const by of [{ x: -900, y: 0 }, { x: 0, y: 500 }, { x: 0, y: -500 }, { x: 900, y: 0 }]) {
    const { outer } = await place();
    await drag({ x: outer.x + outer.width - 30, y: outer.y + 4 }, by);
    const after = await place();
    expect(Math.abs(after.x - before.x), `dragged by ${by.x}, ${by.y}`).toBeLessThan(3);
    expect(Math.abs(after.y - before.y), `dragged by ${by.x}, ${by.y}`).toBeLessThan(3);
    if (process.env.WHY) console.log(JSON.stringify([by, before, after]));
  }
  const frame = (await graph.boundingBox())!;

  await drag({ x: frame.x + frame.width - 4, y: frame.y + frame.height - 4 }, { x: 0, y: 120 });
  await expect.poll(async () => (await graph.boundingBox())!.height).toBeGreaterThan(frame.height + 80);
  const tall = (await graph.boundingBox())!.height;
  await page.getByRole("button", { name: /^Add a step after/ }).first().click();
  await expect(graph.getByRole("button")).toHaveCount(await steps(page).getByRole("listitem").count());
  expect((await graph.boundingBox())!.height).toBe(tall); // Their size is kept
});
