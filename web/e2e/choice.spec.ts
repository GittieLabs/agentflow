import { expect, test, type Locator, type Page } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { tabTo } from "./keys";

const fileOf = (path: string) => join(process.env.E2E_FOLDER!, "context", path);
const workflow = (name: string) => fileOf(`workflows/${name}.workflow.md`);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const graph = (page: Page) => page.getByRole("group", { name: /^Diagram/ });
const line = (page: Page, from: string, to: string) => graph(page).locator(`.react-flow__edge[data-id='["${from}","${to}"]']`);
const steps = (page: Page) => page.getByRole("list", { name: "Steps" });
const pick = (page: Page, name: string) => steps(page).getByRole("button", { name: new RegExp(`^${name} `) });
const review = (page: Page) => page.getByRole("region", { name: "What will change" });
const path = (page: Page, number: number) => page.getByRole("group", { name: `Path ${number}`, exact: true });
const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);

const SUPPORT = `---
name: NAME
nodes:
  - {id: sort, agent: AGENT, next: which}
  - id: which
    choose: first  # Only one
    paths:
      # Money first
      - when: {value: sort.artifacts.team, is: [billing]}  # What they paid
        to: refund
      # Then repairs
      - when:
          value: sort.artifacts.team
          is: [technical]  # Broken things
        to: fix
    otherwise: reply  # Anything else
  - {id: refund, agent: answerer, inputs: {message: __initial__.text}, next: reply}
  - {id: fix, agent: answerer, inputs: {message: __initial__.text}, next: reply}
  - {id: reply, agent: answerer, inputs: {money: refund.text, repair: fix.text}}
  - {id: extra, agent: answerer, inputs: {}}
---
`;
const make = (name: string, text = SUPPORT, agent = "sorter") => writeFileSync(workflow(name), text.replace("NAME", name).replace("AGENT", agent));

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

for (const width of [1280, 390]) {
  test(`with only the keyboard, ${width} wide: make a choice, and see two runs take different paths`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 844 });
    const [agent, name] = [`sort${width}`, `Choosing ${width}`];
    const press = async (target: Locator, key = "Enter") => {
      await tabTo(page, target);
      await page.keyboard.press(key);
    };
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
    const field = (label: string) => page.getByLabel(label, { exact: true });
    const save = async () => {
      await press(button(page, "Review and save"));
      await press(review(page).getByRole("button", { name: "Save" }));
    };

    // What the choice goes by
    await page.goto("/#/new/agent");
    await write(field("Name"), agent);
    await write(page.getByLabel("Instructions"), "sorter");
    await tabTo(page, page.getByRole("radio", { name: "Text, as it writes it" }));
    await page.keyboard.press("ArrowDown");
    await page.keyboard.type("team");
    await choose(page.getByRole("group", { name: "team", exact: true }).getByLabel("Kind", { exact: true }), "One of a list");
    await write(page.getByRole("group", { name: "team", exact: true }).getByLabel("Choices, one on each line"), "billing");
    await page.keyboard.press("Enter");
    await page.keyboard.type("technical");
    await save();
    await expect(page).toHaveURL(new RegExp(`#/agent/${agent}$`));

    await page.goto("/#/new/workflow");
    await write(field("Name"), name);
    await write(field("Step name"), "sort");
    await choose(field("What it does"), agent);
    await press(button(page, "Add a step to follow this"));
    await page.keyboard.type("choose");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await expect(field("Step name")).toBeFocused();
    await write(field("Step name"), "which");
    await press(button(page, "Add a path for each answer of team"));
    await expect(path(page, 2).getByLabel("technical")).toBeChecked();
    for (const [step, number] of [["refund", 1], ["fix", 2]] as const) {
      await expect(path(page, number).getByText("Choose where this path goes.")).toBeVisible();
      await press(button(page, "Add a step for the next path"));
      await page.keyboard.type("answerer");
      await page.keyboard.press("ArrowDown");
      await page.keyboard.press("Enter");
      await expect(field("Step name")).toBeFocused();
      await write(field("Step name"), step);
      await expect(page.getByLabel("Comes from").locator("option:checked")).toHaveText("The run's message");
      await press(pick(page, "which"));
      await expect(path(page, number).getByLabel("Goes to").locator("option:checked")).toHaveText(step);
    }
    await choose(page.getByRole("group", { name: "Otherwise" }).getByLabel("Goes to"), "Nothing more");
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await save();
    await expect(page).toHaveURL(/#\/workflow\/Choosing/);
    expect(readFileSync(workflow(`choosing-${width}`), "utf8")).toMatch(/otherwise: \[\]/);

    for (const [message, took, left] of [["I was charged twice", "billing", "fix"], ["It is broken", "technical", "refund"]] as const) {
      await page.goto(`/#/workflow/${encodeURIComponent(name)}`);
      await write(field("Message"), message);
      await press(button(page, "Run"));
      await expect(page.getByRole("region", { name: "Answer" })).toContainText(`Finished: ${message}`, { timeout: 15_000 });
      await expect(pick(page, "which")).toContainText(`Took ${took}`);
      await expect(pick(page, left)).toContainText("Not chosen");
      await expect(line(page, "which", left)).toHaveClass(/left/);
      await expect(page.getByText("1 step wasn't on the chosen path.")).toBeVisible();
      await press(pick(page, "which"));
      await expect(page.getByRole("region", { name: "which", exact: true })).toContainText(`Took ${took}: team was ${took}.`);
      expect(await sideways(page)).toBeLessThanOrEqual(0);
    }
  });
}

test("with a mouse: add a choice on a line, draw a path from it, and undo both", async ({ page }) => {
  make("mouse-choice", "---\nname: NAME\nnodes:\n  - {id: sort, agent: sorter, next: reply}\n  - {id: reply, agent: answerer, inputs: {message: sort.text}}\n  - {id: extra, agent: answerer, inputs: {}}\n---\n");
  const before = readFileSync(workflow("mouse-choice"), "utf8");
  await page.goto("/#/edit/workflow/mouse-choice");
  await graph(page).scrollIntoViewIfNeeded();
  await graph(page).getByTitle("Add a step between sort and reply").click();
  await page.getByRole("button", { name: /^Choose a path/ }).click();
  await expect(page.getByLabel("Step name")).toHaveValue("choice");
  await expect(page.getByRole("group", { name: "Otherwise" }).getByLabel("Goes to")).toHaveValue("reply");
  await path(page, 1).getByLabel("billing").check();

  await graph(page).scrollIntoViewIfNeeded();
  const centre = async (target: Locator) => {
    const { x, y, width, height } = (await target.boundingBox())!;
    return [x + width / 2, y + height / 2] as const;
  };
  const node = (id: string) => graph(page).locator(`.react-flow__node[data-id="${id}"]`);
  await page.mouse.move(...await centre(node("choice").locator(".dot")));
  await page.mouse.down();
  await page.mouse.move(...await centre(node("extra")), { steps: 6 });
  await page.mouse.up();
  await expect(page.locator(".said")).toHaveText("choice now has a path to extra.");
  await expect(page.getByLabel("Step name")).toHaveValue("choice");
  await expect(path(page, 1).getByLabel("Goes to")).toHaveValue("extra");
  await expect(path(page, 1).getByLabel("Look at")).toBeFocused();
  await expect(path(page, 1).getByLabel("Look at")).toBeInViewport();
  await expect(line(page, "choice", "extra")).toHaveCount(1);

  while (await page.getByRole("button", { name: /^Undo:/ }).count()) await page.getByRole("button", { name: /^Undo:/ }).click();
  await expect(pick(page, "choice")).toHaveCount(0);
  await expect(page.getByText("No changes yet.")).toBeVisible();
  expect(readFileSync(workflow("mouse-choice"), "utf8")).toBe(before);
});

test.describe("by touch", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test("open a line from a choice, and change its rule", async ({ page }) => {
    make("touch-choice");
    await page.goto("/#/edit/workflow/touch-choice");
    await button(page, "Show all").tap();
    await graph(page).scrollIntoViewIfNeeded();
    await page.waitForTimeout(300); // Showing all of it moves the lines
    const { x, y } = await line(page, "which", "refund").locator(".react-flow__edge-path").evaluate((element) => {
      const drawn = element as SVGPathElement;
      const point = drawn.getPointAtLength(drawn.getTotalLength() * 0.9).matrixTransform(drawn.getScreenCTM()!);
      return { x: point.x, y: point.y };
    });
    await page.touchscreen.tap(x, y);
    const panel = page.getByRole("region", { name: "From which to refund" });
    await expect(panel).toContainText("billing");
    await panel.getByRole("button", { name: "Change how which chooses" }).tap();
    await path(page, 1).getByLabel("other").tap();
    await expect(graph(page).locator(".line-label", { hasText: "billing or other" })).toHaveCount(1);
  });
});

test("one change keeps every comment, and says what it changes", async ({ page }) => {
  make("kept-comments");
  await page.goto("/#/edit/workflow/kept-comments");
  await pick(page, "which").click();
  await button(page, "Move path 2 up").click();
  await expect(page.getByText("technical is now path 1.")).toBeVisible();
  await expect(button(page, "Move path 1 down")).toBeFocused();
  await path(page, 2).getByLabel("Goes to").selectOption("extra");
  await button(page, "Review and save").click();
  await review(page).getByRole("button", { name: "Save" }).click();
  await expect(page).toHaveURL(/#\/workflow\/kept-comments$/);
  const text = readFileSync(workflow("kept-comments"), "utf8");
  for (const comment of ["Only one", "Money first", "What they paid", "Then repairs", "Broken things", "Anything else"]) expect(text).toContain(`# ${comment}`);
  expect(text.indexOf("technical")).toBeLessThan(text.indexOf("billing"));
  expect(text).toContain("to: extra");
});

test("taking away an answer that a rule uses shows the mistake before it's saved", async ({ page }) => {
  writeFileSync(fileOf("agents/teams.prompt.md"), "---\nname: teams\nreturns:\n  team: {kind: choice, choices: [billing, technical]}\n---\nsorter");
  make("lost-answer", SUPPORT, "teams");
  await page.goto("/#/edit/agent/teams");
  await page.getByLabel("Choices, one on each line").fill("billing\nrepairs");
  await expect(page.getByRole("list", { name: "Problems" })).toContainText("'technical' isn't one of the answers of 'team'.");
  await expect(page.getByRole("list", { name: "Problems" })).toContainText("lost-answer.workflow.md");
  await expect(button(page, "Review and save")).toBeDisabled();
});

test("the example in the guide, step by step", async ({ page }) => {
  test.setTimeout(60_000);
  const save = async () => {
    await button(page, "Review and save").click();
    await review(page).getByRole("button", { name: "Save" }).click();
  };
  const agent = async (name: string, instructions: string, more = async () => {}) => {
    await page.goto("/#/new/agent");
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByLabel("Instructions").fill(instructions);
    await more();
    await save();
    await expect(page).toHaveURL(new RegExp(`#/agent/${name}$`));
  };
  await agent("sort", "sorter: Decide which team should answer this message.", async () => {
    await page.getByRole("radio", { name: "Named results" }).check();
    const first = page.getByRole("group", { name: "Gives back" }).getByRole("listitem").first();
    await first.getByLabel("Name", { exact: true }).fill("team");
    await first.getByLabel("Kind", { exact: true }).selectOption({ label: "One of a list" });
    await first.getByLabel("Choices, one on each line").fill("billing\ntechnical\nother");
  });
  for (const name of ["refund", "look-up", "reply"]) await agent(name, "Answer this.");

  await page.goto("/#/new/workflow");
  await page.getByLabel("Name", { exact: true }).fill("Guide");
  await page.getByLabel("What it does").selectOption({ label: "sort" });
  await page.getByLabel("Step name").fill("sort");
  const add = async (name: string, next: string) => {
    await button(page, name).click();
    await page.getByRole("button", { name: new RegExp(`^${next}`) }).last().click();
  };
  await add("Add a step to follow this", "Choose a path");
  await page.getByLabel("Step name").fill("which-team");
  await button(page, "Add a path for each answer of team").click();
  for (const name of ["refund", "look-up", "reply"]) {
    await add("Add a step for the next path", name);
    await expect(page.getByLabel("Step name")).toHaveValue(name);
    await pick(page, "which-team").click();
  }
  await page.getByRole("group", { name: "Otherwise" }).getByLabel("Goes to").selectOption("reply");
  for (const name of ["refund", "look-up"]) {
    await pick(page, name).click();
    await page.getByRole("group", { name: "Then" }).getByLabel("reply").check();
  }
  await pick(page, "reply").click();
  await expect(page.getByLabel("Comes from")).toHaveCount(3);
  await expect(page.getByRole("list", { name: "Problems" })).toHaveCount(0);
  await save();
  await expect(page).toHaveURL(/#\/workflow\/Guide$/);
  for (const [message, left] of [["I was charged twice", "look-up"], ["My lamp is broken", "refund"]] as const) {
    await page.goto("/#/workflow/Guide");
    await page.getByLabel("Message", { exact: true }).fill(message);
    await button(page, "Run").click();
    await expect(page.getByText("1 step wasn't on the chosen path.")).toBeVisible({ timeout: 15_000 });
    await expect(pick(page, left)).toContainText("Not chosen");
    await expect(pick(page, "reply")).toContainText("Done");
  }
});
