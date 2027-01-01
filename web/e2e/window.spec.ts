import { expect, test, type Page } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const fileOf = (name: string) => join(process.env.E2E_FOLDER!, "context/workflows", `${name}.workflow.md`);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const graph = (page: Page) => page.getByRole("group", { name: /^Diagram/ });
const box = async (page: Page, index = 0) => (await graph(page).getByRole("button").nth(index).boundingBox())!;

/** A workflow in which each step leads to the next. */
async function edit(page: Page, name: string, steps: number) {
  const lines = Array.from({ length: steps }, (_, n) => `  - {id: s${n + 1}, agent: writer${n + 1 < steps ? `, next: s${n + 2}` : ""}}`);
  writeFileSync(fileOf(name), `---\nname: ${name}\nnodes:\n${lines.join("\n")}\n---\n`);
  await page.goto(`/#/edit/workflow/${name}`);
  await expect(graph(page).getByRole("button")).toHaveCount(steps);
}

/** Wait until the diagram has stopped changing. */
async function settled(page: Page, index = 0) {
  let last = "";
  await expect.poll(async () => {
    const now = JSON.stringify(await box(page, index));
    const same = now === last;
    last = now;
    return same;
  }, { intervals: [150] }).toBe(true);
  return box(page, index);
}

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

test("each press of Zoom in makes it larger when the diagram fills the window", async ({ page }) => {
  await edit(page, "closer", 3);
  await button(page, "Fill the window").click();
  let { width } = await settled(page);
  for (let press = 0; press < 3; press++) {
    await button(page, "Zoom in").click();
    const next = await settled(page);
    expect(next.width).toBeGreaterThan(width * 1.15);
    width = next.width;
  }
});

test("the zoom and position stay when the page or the workflow changes, and a new step comes into view", async ({ page }) => {
  await edit(page, "staying", 6);
  for (let press = 0; press < 3; press++) await button(page, "Zoom in").click();
  await graph(page).focus();
  for (let press = 0; press < 5; press++) await page.keyboard.press("ArrowRight");
  const before = await settled(page);

  await page.setViewportSize({ width: 1265, height: 720 }); // As when a scrollbar appears
  const narrower = await settled(page);
  expect([narrower.x, narrower.width]).toEqual([before.x, before.width]);

  await button(page, "Add a step after s6").click();
  await button(page, "Decide later").click();
  const added = await settled(page, 6);
  const frame = (await graph(page).boundingBox())!;
  expect(added.width).toBeCloseTo(before.width, 0);
  expect(added.x).toBeGreaterThanOrEqual(frame.x);
  expect(added.x + added.width).toBeLessThanOrEqual(frame.x + frame.width + 1);
});

test("an approval can be answered while the diagram fills the window", async ({ page }) => {
  await page.goto("/#/workflow/Send%20the%20news");
  await page.getByLabel("Message").fill("go");
  await button(page, "Run").click();
  await button(page, "Fill the window").click();
  await expect(button(page, "Allow")).toHaveCount(2);
  await button(page, "Allow").first().click(); // Fails if something covers it
  await expect(button(page, "Allow")).toHaveCount(1);
  await button(page, "Allow").click();
  await expect(graph(page).getByText("Done")).toHaveCount(2);
});

test("someone else's change is seen while the diagram fills the window", async ({ page }) => {
  await edit(page, "conflicting", 2);
  await button(page, "Fill the window").click();
  await page.getByLabel("Step name").fill("mine");
  writeFileSync(fileOf("conflicting"), readFileSync(fileOf("conflicting"), "utf8").replace("agent: writer}", "agent: poet}"));
  await page.getByLabel("Step name").fill("mine2");
  await expect(button(page, "Discard my changes")).toBeInViewport();
  await expect(button(page, "Fill the window")).toHaveCount(1); // It has left the full window
  await expect(page.getByLabel("Step name")).toHaveValue("mine2");
});

for (const width of [1280, 390]) {
  test(`the chosen step is beside the diagram when it fills the window, ${width} wide`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await edit(page, `beside${width}`, 12);
    await button(page, "Fill the window").click();
    await expect(page.getByLabel("Step name")).toBeInViewport();
    await graph(page).getByRole("button").nth(1).click();
    await expect(page.getByLabel("Step name")).toHaveValue("s2");
    await expect(page.getByLabel("Step name")).toBeInViewport();

    await page.goto("/#/workflow/Each%20one");
    await page.getByLabel("Message").fill("go");
    await button(page, "Run").click();
    await expect(page.locator(".run > header")).toContainText("Completed");
    await button(page, "Fill the window").click();
    await graph(page).getByRole("button").first().click();
    await expect(page.getByRole("region", { name: "split", exact: true }).getByRole("heading").first()).toBeInViewport();
  });
}

test("what someone is working on stays where it is when the workflow changes", async ({ page }) => {
  const chain = (name: string, count: number) => Array.from({ length: count }, (_, n) => (
    `  - {id: ${name}${n + 1}, agent: writer${n + 1 < count ? `, next: ${name}${n + 2}` : ""}}`));
  writeFileSync(fileOf("still"), `---\nname: still\nnodes:\n${[...chain("s", 10), ...chain("t", 2)].join("\n")}\n---\n`);
  await page.goto("/#/edit/workflow/still");
  await expect(graph(page).getByRole("button")).toHaveCount(12);
  for (let press = 0; press < 3; press++) await button(page, "Zoom in").click();
  const list = page.getByRole("list", { name: "Steps" });
  const at = async (name: string) => {
    const index = (await graph(page).getByRole("button").allTextContents()).findIndex((text) => text.startsWith(`${name}Agent`));
    const [step, frame] = [await settled(page, index), (await graph(page).boundingBox())!];
    return { x: step.x - frame.x, y: step.y - frame.y, width: step.width };
  };
  /** The step moves in the diagram, but not on the screen. */
  const stays = async (name: string, change: () => Promise<void>) => {
    const [before, first] = [await at(name), await at("s1")];
    await change();
    const [after, then] = [await at(name), await at("s1")];
    expect(Math.abs(after.x - before.x), name).toBeLessThan(2);
    expect(Math.abs(after.y - before.y), name).toBeLessThan(2);
    expect(after.width).toBeCloseTo(before.width, 0);
    return Math.abs(then.x - first.x) + Math.abs(then.y - first.y);
  };
  await list.getByRole("button", { name: /^t2 / }).click();
  const moved = await stays("t2", () => page.getByRole("checkbox", { name: "s8", exact: true }).click());
  expect(moved).toBeGreaterThan(50); // Otherwise this would pass without doing anything
  await list.getByRole("button", { name: /^s5 / }).click();
  await stays("s5", async () => {
    await button(page, "Add a step after s5").click();
    await button(page, "Decide later").click();
  });
});
