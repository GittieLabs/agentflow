import { expect, test as base, type Page } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

/** A signed-in page. Fails if anything is blocked, breaks, or is asked of another website. */
const test = base.extend<{ page: Page }>({
  page: async ({ page, baseURL }, use) => {
    const wrong: string[] = [];
    page.on("console", (message) => message.type() === "error" && wrong.push(message.text()));
    page.on("pageerror", (error) => wrong.push(String(error)));
    page.on("request", (request) => {
      if (!request.url().startsWith(baseURL!)) wrong.push(`Asked for ${request.url()}`);
    });
    await page.goto("/#token=browser-test-token");
    await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
    await use(page);
    expect(wrong).toEqual([]);
  },
});

async function start(page: Page, name: string, message: string, values: Record<string, string> = {}) {
  await page.getByRole("navigation").getByRole("link", { name, exact: true }).click();
  await page.getByLabel("Message").fill(message);
  for (const [key, value] of Object.entries(values)) await page.getByLabel(key, { exact: true }).fill(value);
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await page.waitForURL(/#\/run\//);
}
const answer = (page: Page) => page.getByRole("region", { name: "Answer" });
const graphStep = (page: Page, name: string | RegExp) => page.locator(".graph").getByRole("button", { name });

test("start a workflow, watch it and read the answer", async ({ page }) => {
  await start(page, "Article", "tea", { topic: "history" });
  await expect(page).toHaveURL(/#\/run\//);
  await expect(graphStep(page, /draft/)).toContainText("Running");
  await expect(graphStep(page, /edit/)).toContainText("Waiting");
  await expect(answer(page)).toContainText("Final article.");
  await expect(answer(page)).toContainText("<b>Not bold</b> [Image not shown]");
  await expect(graphStep(page, /edit/)).toContainText("Done");
  await graphStep(page, /draft/).click();
  const detail = page.getByRole("region", { name: "draft" });
  await expect(detail).toContainText("Search documents");
  await expect(detail).toContainText("The person wants facts.");
});

test("two approvals at once: allow one and deny the other", async ({ page }) => {
  await start(page, "Send the news", "go");
  await expect(page.getByRole("article")).toHaveCount(2);
  await expect(page).toHaveTitle(/^\(2\) Approval needed/);
  await expect(page.getByRole("article").first()).toContainText("the report is ready.\\u202e");
  const customers = page.getByRole("article").filter({ hasText: "in the step customers" });
  const partners = page.getByRole("article").filter({ hasText: "in the step partners" });
  await customers.getByRole("button", { name: "Allow" }).click();
  await expect(customers).toHaveCount(0);
  await partners.getByRole("button", { name: "Deny" }).click();
  await partners.getByLabel(/Reason/).fill("not yet");
  await partners.getByRole("button", { name: "Deny" }).click();
  await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();
  await graphStep(page, /partners/).click();
  await expect(page.getByRole("region", { name: "partners" })).toContainText("You denied this: not yet");
  await graphStep(page, /customers/).click();
  await expect(page.getByRole("region", { name: "customers" })).toContainText("Sent to team@example.com");
});

test("two tabs answer the same approval", async ({ page, context }) => {
  await start(page, "sender", "go");
  const other = await context.newPage();
  await other.goto(page.url());
  await expect(other.getByRole("button", { name: "Allow" })).toBeVisible();
  const id = page.url().split("/").at(-1);
  await other.route(`**/api/runs/${id}/stream*`, (route) => route.abort()); // It hasn't heard yet
  await page.getByRole("button", { name: "Allow" }).click();
  await expect(answer(page)).toBeVisible();
  const reply = await other.evaluate(async (run) => (await fetch(`/api/runs/${run}/approvals/x`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: '{"approved": true}',
  })).status, id);
  expect(reply).toBe(409);
});

test("stop a run, and reload while one is going", async ({ page }) => {
  await start(page, "Article", "slow", { topic: "x" });
  await expect(graphStep(page, /edit/)).toContainText("Running");
  await page.reload();
  await graphStep(page, /draft/).click();
  const tools = page.getByRole("region", { name: "draft" }).locator(".tool");
  await expect(tools).toHaveCount(1);
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.locator(".run > header")).toContainText("Stopped");
  await expect(graphStep(page, /edit/)).toContainText("Stopped");
});

test("a failure says what went wrong", async ({ page }) => {
  await start(page, "Article", "fail", { topic: "x" });
  await expect(page.locator(".run > header")).toContainText("Completed with errors");
  await expect(page.getByText("The model is overloaded").first()).toBeVisible();
});

test("repeated steps count up", async ({ page }) => {
  await start(page, "Each one", "go");
  await expect(graphStep(page, /write/)).toContainText("2 of 3");
  await expect(graphStep(page, /write/)).toContainText("Done, 3 of 3");
  await graphStep(page, /write/).click();
  await expect(page.getByRole("heading", { name: "Item 3" })).toBeVisible();
});

test("a past run looks as it did, after its workflow has changed", async ({ page }) => {
  const file = join(process.env.E2E_FOLDER!, "context/workflows/changing.workflow.md");
  await start(page, "Changing", "tea", { topic: "history" });
  await expect(answer(page)).toBeVisible();
  const before = readFileSync(file, "utf8");
  try {
    writeFileSync(file, before.replace("{id: draft, agent: writer, next: edit}", "{id: draft, agent: writer, next: extra}\n  - {id: extra, agent: writer, inputs: {message: draft.text}, next: edit}"));
    await page.reload();
    await expect(graphStep(page, /./)).toHaveCount(2);
    await page.getByRole("button", { name: "Run again" }).click();
    await expect(page.getByLabel("Message")).toHaveValue("tea");
    await expect(page.getByLabel("topic")).toHaveValue("history");
    await expect(page.locator(".graph").getByText("extra")).toBeVisible();
  } finally {
    writeFileSync(file, before);
  }
});

test("see how things are set up, from a run to its agent", async ({ page }) => {
  const file = join(process.env.E2E_FOLDER!, "context/agents/writer.prompt.md");
  await start(page, "Article", "tea", { topic: "history" });
  await expect(answer(page)).toBeVisible();
  await graphStep(page, /draft/).click();
  await page.getByRole("link", { name: "How writer is set up now" }).click();
  const setup = page.getByRole("region", { name: "How it's set up" });
  await expect(setup).toContainText("pretend, from anthropic");
  await expect(setup.getByRole("list", { name: "Tools" })).toContainText("Search documents");
  const before = readFileSync(file, "utf8");
  try {
    writeFileSync(file, `${before}\n\nNever mention <b>coffee</b>.`);
    await expect(setup).toContainText("Never mention <b>coffee</b>.");
  } finally {
    writeFileSync(file, before);
  }
  await page.getByRole("navigation").getByRole("link", { name: "Each one", exact: true }).click();
  await expect(setup).toContainText("Repeats for each item in items from split");
});

test("many tabs on running runs all work", async ({ page, context }) => {
  await start(page, "Article", "slow", { topic: "x" });
  const tabs = [page];
  for (let count = 1; count < 8; count++) {
    // Chromium reports background tabs as visible under test, so say otherwise
    await tabs.at(-1)!.evaluate(() => {
      Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    const tab = await context.newPage();
    await tab.goto(page.url());
    await expect(graphStep(tab, /edit/)).toContainText("Running");
    tabs.push(tab);
  }
  await tabs.at(-1)!.getByRole("button", { name: "Stop" }).click();
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(page.locator(".run > header")).toContainText("Stopped");
});

test("a run with thousands of events stays quick", async ({ page }) => {
  await start(page, "Article", "busy", { topic: "x" });
  await expect(answer(page)).toBeVisible({ timeout: 15_000 });
  const took = await page.evaluate(async () => {
    const button = [...document.querySelectorAll<HTMLElement>(".steps > ol button")][0]!;
    const started = performance.now();
    button.click();
    await new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
    return performance.now() - started;
  });
  await expect(page.getByRole("button", { name: /Show earlier/ })).toBeVisible();
  expect(took).toBeLessThan(1000);
});

test("everything works with the keyboard, on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const reach = async (name: string | RegExp) => {
    for (let presses = 0; presses < 40; presses++) {
      const text = await page.evaluate(() => document.activeElement?.textContent?.trim() ?? "");
      if (typeof name === "string" ? text === name : name.test(text)) return;
      await page.keyboard.press("Tab");
    }
    throw new Error(`Couldn't reach ${name}`);
  };
  await page.reload(); // Lists are closed to begin with on a narrow screen
  await reach(/^Agents/);
  await page.keyboard.press("Enter");
  await reach("sender");
  await page.keyboard.press("Enter");
  await page.getByLabel("Message").focus();
  await page.keyboard.type("go");
  await reach("Run");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("article")).toBeVisible();
  await expect(page.getByRole("heading", { name: "sender", level: 2 })).toBeInViewport(); // Past the long list
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await reach("Allow");
  await page.keyboard.press("Enter");
  await expect(answer(page)).toBeVisible();
});

test("lines stay while a run goes on", async ({ page }) => {
  await page.addInitScript(() => {
    const counts: number[] = [];
    Object.assign(window, { counts });
    const look = () => {
      if (document.querySelector(".graph button.step")) counts.push(document.querySelectorAll(".graph .react-flow__edge-path").length);
      requestAnimationFrame(look);
    };
    look();
  });
  await page.reload();
  await start(page, "Each one", "one, two");
  await expect(page.locator(".run > header")).toContainText("Completed");
  const counts = await page.evaluate(() => (window as unknown as { counts: number[] }).counts);
  expect(counts.length).toBeGreaterThan(20);
  expect(new Set(counts.slice(2))).toEqual(new Set([2])); // The first frames may come before them
});

test("press a line to read what was passed along it", async ({ page }) => {
  await start(page, "Each one", "one, two");
  await expect(page.locator(".run > header")).toContainText("Completed");
  await expect(answer(page)).toBeVisible();
  for (const [from, to, text] of [
    ["split", "write", "Item 2"], ["write", "finish", "write passed its output to finish."],
  ] as const) {
    const step = graphStep(page, new RegExp(`^${from}`));
    await step.scrollIntoViewIfNeeded(); // What was passed is further down
    const box = (await step.boundingBox())!;
    await page.mouse.click(box.x + box.width + 12, box.y + box.height / 2 - 6); // Beside the line, which is thin
    await expect(page.getByRole("region", { name: `From ${from} to ${to}` })).toContainText(text);
  }
});

test("when each step ran: together, and then the one that waits for both", async ({ page }) => {
  const file = join(process.env.E2E_FOLDER!, "context/workflows/joining.workflow.md");
  writeFileSync(file, `---
name: Joining
nodes:
  - {id: one, agent: sender, mode: async, next: join}
  - {id: two, agent: writer, mode: async, next: join}
  - {id: join, agent: writer, inputs: {a: one.text, b: two.text}}
---
`);
  await page.reload();
  await start(page, "Joining", "go");
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "Allow" }).click();
  await expect(page.locator(".run > header")).toContainText("Completed");
  const times = page.getByRole("list", { name: "When each step ran" });
  const bar = async (name: string) => (await times.getByRole("button", { name: new RegExp(`^${name}, started`) }).locator(".ran").boundingBox())!;
  const [one, two, join_] = [await bar("one"), await bar("two"), await bar("join")];
  expect(one.x).toBeLessThan(two.x + two.width);
  expect(two.x).toBeLessThan(one.x + one.width);
  expect(join_.x).toBeGreaterThanOrEqual(Math.max(one.x + one.width, two.x + two.width) - 2);
  const row = (await times.getByRole("button", { name: /^join/ }).boundingBox())!;
  expect([join_.y > row.y, join_.y + join_.height < row.y + row.height]).toEqual([true, true]); // In its own row
  await expect(times.getByRole("button", { name: /^one, .* of which \d\.\ds waiting for approval$/ })).toBeVisible();
  await page.reload(); // It is worked out again from what was saved
  expect((await bar("one")).width).toBeCloseTo(one.width, 0);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/times.png`, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  if (process.env.SHOTS) await page.locator(".timeline").screenshot({ path: `${process.env.SHOTS}/times-phone.png` });
});
