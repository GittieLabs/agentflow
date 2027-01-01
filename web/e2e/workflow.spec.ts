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
  for (let press = 0; press < 300; press++) {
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
  /** Add a step that runs an agent, and name it. */
  const add = async (opener: string, agent: string, name: string) => {
    await press(button(page, opener));
    await expect(page.getByRole("main").getByRole("searchbox")).toBeFocused();
    await page.keyboard.type(agent);
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await expect(page.getByLabel("Step name")).toBeFocused();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type(name);
  };
  const tick = (label: string) => press(page.getByLabel(label, { exact: true }), "Space");

  await press(page.getByRole("link", { name: "New workflow" }));
  await write("Name", "Keys");
  await write("Step name", "cut");
  await choose("What it does", "Split");
  await add("Add a step to follow this", "writer", "each");
  await tick("Repeat for each item in a list");
  await write("Name of the list", "items");
  await add("Add a step to follow this", "spare", "facts");
  await press(steps(page).getByRole("button", { name: /^each / }));
  await add("Add another step to follow this", "spare", "style");
  await add("Add a step to follow this", "spare", "join");
  await press(steps(page).getByRole("button", { name: /^facts / }));
  await tick("join");
  await press(steps(page).getByRole("button", { name: /^join / }));
  await expect(page.getByLabel("Part 2 comes from").locator("option:checked")).toHaveText("The output of facts");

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
  await button(page, "Decide later").click();
  await page.getByLabel("What it does").selectOption({ label: "spare" });
  const inserted = await save();
  expect(inserted).toContain("next: step-1");
  expect(inserted).toContain("next: edit");
  expect(inserted).toContain("# Keep this");

  await pick(page, "edit");
  await expect(page.getByLabel("Comes from").locator("option:checked")).toHaveText("The output of step-1");
  await pick(page, "step-1");
  await page.getByLabel("Step name").fill("check");
  const renamed = await save();
  expect(renamed).toContain("check.text");
  expect(renamed).not.toContain("step-1");

  await pick(page, "check");
  await button(page, "Delete step").click();
  await button(page, "Delete check").click();
  await pick(page, "edit");
  await expect(page.getByLabel("Comes from").locator("option:checked")).toHaveText("The output of draft");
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

test("the diagram is drawn in its place from the start", async ({ page }) => {
  await page.addInitScript(() => {
    const seen = new Set<number>();
    Object.assign(window, { seen });
    const look = () => {
      const graph = document.querySelector(".graph");
      const box = graph?.querySelector("button.step");
      if (box) seen.add(Math.round(box.getBoundingClientRect().y - graph!.getBoundingClientRect().y));
      requestAnimationFrame(look);
    };
    look();
  });
  await page.goto("/#/edit/workflow/Article");
  await page.reload();
  await expect(page.locator(".graph button.step").first()).toBeVisible();
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => [...(window as unknown as { seen: Set<number> }).seen])).toHaveLength(1);
});

test("the diagram can't be dragged out of sight, and can be made taller", async ({ page }) => {
  // Its own file, as a test that saves the same one would make a message appear here
  writeFileSync(fileOf("dragged"), "---\nname: Dragged\nnodes:\n  - {id: draft, agent: writer, next: edit}\n  - {id: edit, agent: writer}\n---\n");
  await page.goto("/#/edit/workflow/Dragged");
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
  }
  const frame = (await graph.boundingBox())!;

  await drag({ x: frame.x + frame.width - 4, y: frame.y + frame.height - 4 }, { x: 0, y: 120 });
  await expect.poll(async () => (await graph.boundingBox())!.height).toBeGreaterThan(frame.height + 80);
  const tall = (await graph.boundingBox())!.height;
  await page.getByRole("button", { name: /^Add a step after/ }).first().click();
  await button(page, "Decide later").click();
  await expect(graph.getByRole("button")).toHaveCount(await steps(page).getByRole("listitem").count());
  expect((await graph.boundingBox())!.height).toBe(tall); // Their size is kept
});

for (const width of [1280, 390]) {
  test(`look around a large workflow with the keyboard, ${width} wide`, async ({ page }) => {
    test.setTimeout(60_000); // Tab is pressed hundreds of times
    await page.setViewportSize({ width, height: 844 });
    const many = Array.from({ length: 12 }, (_, n) => (
      `  - {id: s${n + 1}, agent: writer, next: [${[2 * n + 2, 2 * n + 3].filter((k) => k <= 12).map((k) => `s${k}`).join(", ")}]}`));
    writeFileSync(fileOf(`many${width}`), `---\nname: Many ${width}\nnodes:\n${many.join("\n")}\n---\n`);
    await page.goto(`/#/edit/workflow/Many%20${width}`);
    const graph = page.getByRole("group", { name: /^Diagram/ });
    const boxes = graph.getByRole("button");
    await expect(boxes).toHaveCount(12);
    const first = async () => (await boxes.first().boundingBox())!;
    const visible = async () => {
      const frame = (await graph.boundingBox())!;
      const all = await Promise.all((await boxes.all()).map(async (box) => (await box.boundingBox())!));
      return all.filter((box) => box.x >= frame.x && box.x + box.width <= frame.x + frame.width + 1
        && box.y >= frame.y && box.y + box.height <= frame.y + frame.height + 1).length;
    };
    const press = async (name: string) => {
      await tabTo(page, button(page, name));
      await page.keyboard.press("Enter");
    };
    const start = await first();
    await press("Zoom in");
    await expect.poll(async () => (await first()).width).toBeGreaterThan(start.width * 1.2);
    await expect(page.locator(".map svg")).toBeVisible();
    await press("Show all");
    await expect.poll(visible).toBe(12);
    await expect(page.locator(".map")).toHaveCount(0);

    for (let n = 0; n < 4; n++) await press("Zoom in");
    await tabTo(page, graph);
    const before = await first();
    await page.keyboard.press("ArrowRight");
    await expect.poll(async () => Math.round(before.x - (await first()).x)).toBe(40);
    for (let n = 0; n < 60; n++) await page.keyboard.press("ArrowRight");
    const last = (await boxes.last().boundingBox())!;
    const frame = (await graph.boundingBox())!;
    expect(Math.abs(last.x + last.width - frame.x - frame.width)).toBeLessThan(frame.width);

    const size = await graph.boundingBox();
    await press("Fill the window");
    await expect.poll(async () => (await graph.boundingBox())!.height).toBeGreaterThan(844 * (width > 760 ? 0.75 : 0.35));
    await expect(page.getByLabel("Step name")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(button(page, "Fill the window")).toBeFocused();
    await expect.poll(async () => (await graph.boundingBox())!.height).toBe(size!.height);
  });
}

test("with only the keyboard: change when a step runs, run it, and see what held up the join", async ({ page }) => {
  test.setTimeout(60_000);
  writeFileSync(fileOf("journey"), `---
name: Journey
nodes:
  - {id: plan, agent: writer, next: [quick, send]}
  - {id: quick, agent: writer, mode: async, inputs: {message: plan.text}, next: join}
  - {id: send, agent: sender, mode: async, inputs: {message: plan.text}, next: join}
  - {id: join, agent: writer, inputs: {first: quick.text, second: send.text}}
---
`);
  await page.goto("/#/edit/workflow/Journey");
  const press = async (target: Locator, key = "Enter") => {
    await tabTo(page, target);
    await page.keyboard.press(key);
  };
  await press(steps(page).getByRole("button", { name: /^quick / }));
  await tabTo(page, page.getByRole("radio", { name: "As soon as it's ready" }));
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("radio", { name: "In turn" })).toBeChecked();
  await expect(steps(page).getByRole("button", { name: /^quick / })).toContainText("In turn");
  await press(button(page, "Review and save"));
  await expect(review(page)).toBeVisible();
  await press(button(page, "Save"));
  await expect.poll(() => readFileSync(fileOf("journey"), "utf8")).toContain(
    "{id: quick, agent: writer, inputs: {message: plan.text}, next: join}");

  await page.goto("/#/workflow/Journey");
  await tabTo(page, page.getByLabel("Message"));
  await page.keyboard.type("go");
  await press(button(page, "Run"));
  await expect(steps(page).getByRole("button", { name: /^quick / })).toContainText("Done");
  await expect(steps(page).getByRole("button", { name: /^join / })).toContainText("Waiting");
  await press(button(page, "Allow"));
  await expect(page.locator(".run > header")).toContainText("Completed");

  const times = page.getByRole("list", { name: "When each step ran" });
  const ended = async (name: string) => {
    const [, start, took] = (await times.getByRole("button", { name: new RegExp(`^${name},`) }).getAttribute("aria-label"))!
      .match(/started after ([\d.]+)s, took ([\d.]+)s/)!;
    return Number(start) + Number(took);
  };
  expect(await ended("send")).toBeGreaterThan(await ended("quick")); // The join waited for this one
  await press(times.getByRole("button", { name: /^join,/ }));
  await press(button(page, "send: its output"));
  const panel = page.getByRole("region", { name: "From send to join" });
  await expect(panel).toContainText("send passed its output to join.");
  await press(panel.getByRole("button", { name: "Close" }));
  await expect(button(page, "send: its output")).toBeFocused();
});
