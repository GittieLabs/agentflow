import { execFileSync } from "node:child_process";
import { expect, test as base, type Page } from "@playwright/test";

/** The large project, signed in. Fails if anything breaks, or is asked of another website. */
const test = base.extend<{ page: Page }>({
  baseURL: "http://127.0.0.1:8456",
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

const sidebar = (page: Page) => page.getByRole("navigation");
const section = (page: Page, name: string) => sidebar(page).locator("details").filter({ has: page.getByRole("heading", { name, level: 2 }) });
const noSideways = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
const shot = async (page: Page, name: string) => {
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
};
/** Press Tab until something with this name has the focus. */
async function reach(page: Page, name: string, most = 120) {
  for (let presses = 0; presses < most; presses++) {
    const now = await page.evaluate(() => {
      const on = document.activeElement as HTMLElement;
      return on.textContent?.trim() || (on as HTMLInputElement).labels?.[0]?.textContent;
    });
    if (now === name) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`Couldn't reach ${name}`);
}

for (const width of [1280, 390]) {
  test(`find an agent by what it does, with the keyboard, at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.reload();
    await expect(sidebar(page)).toBeVisible();
    await shot(page, `sidebar-${width}`);
    await reach(page, "Find");
    await page.keyboard.type("translates interv");
    await expect(sidebar(page).getByRole("status")).toHaveText("1 found");
    await noSideways(page);
    await shot(page, `found-${width}`);
    await reach(page, "translates-interviews");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "translates-interviews", level: 2 })).toBeInViewport();
    await noSideways(page);
  });

  test(`a section stays closed, and rows are large enough to touch, at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.reload();
    const agents = section(page, "Agents");
    await expect(agents).toContainText("41");
    const summary = agents.locator("summary");
    if (width < 760) {
      await expect(agents).not.toHaveAttribute("open");
      await summary.click();
    }
    await expect(sidebar(page).getByRole("link", { name: "plans-news" })).toBeVisible();
    await shot(page, `open-${width}`);
    const heights = await sidebar(page).locator("li, summary").evaluateAll((rows) =>
      rows.map((row) => row.getBoundingClientRect().height).filter((height) => height > 0));
    expect(Math.min(...heights)).toBeGreaterThanOrEqual(24);
    await noSideways(page);
    await summary.click();
    await expect(agents).toContainText("have mistakes");
    await page.reload();
    await expect(section(page, "Agents")).not.toHaveAttribute("open");
  });
}

// These change the project, so they take turns
test.describe.serial("changing it", () => {
  test("the whole of a row can be pressed, and says what isn't committed", async ({ page }) => {
    const row = (name: string) => sidebar(page).getByRole("listitem").filter({ has: page.getByRole("link", { name, exact: true }) });
    await expect(row("plain").first()).toContainText(/Changed since [0-9a-f]{7}/);
    await expect(row("new")).toContainText("Not in Git yet");
    await expect(row("other")).not.toContainText(/Git|Changed/);
    await row("new").click({ position: { x: 20, y: 45 } }); // On its description
    await expect(page).toHaveURL(/#\/agent\/new$/);
    await expect(page.getByRole("link", { name: "new", exact: true })).toHaveAttribute("aria-current", "page");
  });

  test("two agents with the same name: each opens, and renaming one lets the workflow run", async ({ page }) => {
    const link = (name: string) => sidebar(page).getByRole("link", { name, exact: true });
    const writers = sidebar(page).getByRole("listitem").filter({ has: page.getByRole("link", { name: /^Writer/ }) });
    await expect(writers).toHaveCount(2);
    await expect(writers.first()).toContainText("first-writer.prompt.md. Writes the news");
    await page.getByRole("link", { name: /^Uses Writer/ }).click();
    await expect(page.getByText("Correct the errors below to run this.")).toBeVisible();
    await writers.last().getByRole("link").click();
    await expect(page.getByRole("region", { name: "Two files use this name" })).toContainText("The other is context/agents/first-writer.prompt.md.");
    await expect(page.getByText("This comes from context/agents/second-writer.prompt.md.")).toBeVisible();
    await shot(page, "same-name");
    await page.getByRole("link", { name: "Rename this one" }).click();
    await expect(page.getByLabel("Name", { exact: true })).toBeFocused();
    await page.keyboard.type("Poet");
    await expect(page.getByText("Uses Writer uses 'Writer', which will now be the one in context/agents/first-writer.prompt.md.")).toBeVisible();
    await page.getByRole("button", { name: "Review and save" }).click();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page).toHaveURL(/#\/agent\/Poet$/);
    await link("Writer").click();
    await expect(page.getByRole("region", { name: "Two files use this name" })).toHaveCount(0);
    await link("Uses Writer").click();
    await expect(page.getByRole("heading", { name: "Uses Writer" })).toBeVisible();
    await page.getByLabel("Message").fill("tea");
    await page.getByRole("button", { name: "Run", exact: true }).click();
    await expect(page.getByRole("region", { name: "Answer" })).toBeVisible();
  });

  for (const [width, name] of [[1280, "saved"], [390, "copied"]] as const) {
    test(`save, and commit what the page says, with the keyboard, at ${width}`, async ({ page, context }) => {
      test.setTimeout(60_000);
      await context.grantPermissions(["clipboard-read", "clipboard-write"]);
      await page.setViewportSize({ width, height: 800 });
      await page.goto(`/#/edit/agent/${name}`);
      await page.reload();
      await expect(page.getByLabel("Description", { exact: true })).toBeVisible();
      await reach(page, "Description");
      await page.keyboard.type("Keeps things");
      await expect(page.getByRole("button", { name: "Review and save" })).toBeEnabled();
      await reach(page, "Review and save");
      await page.keyboard.press("Enter");
      await reach(page, "Save");
      await page.keyboard.press("Enter");
      await expect(page.getByText("Saved. It isn't committed yet.")).toBeVisible();
      await noSideways(page);
      await reach(page, "See what to commit");
      await page.keyboard.press("Enter");
      const files = page.getByRole("list", { name: "Files" });
      await expect(files).toContainText(`context/agents/${name}.prompt.md Changed`);
      await noSideways(page);
      await shot(page, `commit-${width}`);
      await reach(page, "Copy");
      await page.keyboard.press("Enter");
      await expect(page.getByText("Copied", { exact: true })).toBeVisible();
      const commands = await page.evaluate(() => navigator.clipboard.readText());
      execFileSync("bash", ["-ec", commands], { cwd: process.env.E2E_LARGE, stdio: "pipe" });
      await expect(page.getByText("Everything is committed.")).toBeVisible(); // Without loading the page again
      await expect(page.getByRole("link", { name: /to commit$/ })).toHaveCount(0);
    });
  }

  test("a run says which versions it used", async ({ page }) => {
    await page.getByRole("link", { name: "saved", exact: true }).click();
    await expect(page.getByRole("heading", { name: "saved", level: 2 })).toBeVisible();
    await page.getByLabel("Message").fill("tea");
    await page.getByRole("button", { name: "Run", exact: true }).click();
    await page.getByText("Versions used").click();
    await expect(page.getByText(/^context\/agents\/saved\.prompt\.md Committed in [0-9a-f]{7}, /)).toBeVisible();
    await shot(page, "versions-used");
  });
});
