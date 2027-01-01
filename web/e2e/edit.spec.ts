import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const fileOf = (path: string) => join(process.env.E2E_FOLDER!, "context", path);
const agentFile = (name: string) => fileOf(`agents/${name}.prompt.md`);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const inSidebar = (page: Page, name: string) =>
  page.getByRole("navigation").getByRole("link", { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
});

test("change an agent, look at the change, save it, and go back", async ({ page }) => {
  const before = readFileSync(agentFile("poet"), "utf8");
  await inSidebar(page, "poet").click();
  await page.getByRole("link", { name: "Edit", exact: true }).click();
  await page.getByLabel("Description").fill("Writes short poems");
  await page.getByRole("button", { name: "Move facts up" }).click();
  await button(page, "Review and save").click();
  const review = page.getByRole("region", { name: "What will change" });
  await expect(review.locator("ins").filter({ hasText: "Writes short poems" })).toBeInViewport();
  expect(readFileSync(agentFile("poet"), "utf8")).toBe(before);
  await button(page, "Save").click();
  await expect(page).toHaveURL(/#\/agent\/poet$/);
  await expect(page.getByRole("main").getByText("Writes short poems")).toBeVisible();
  const after = readFileSync(agentFile("poet"), "utf8");
  expect(after).toContain("# Keep this short");
  expect(after.indexOf("facts")).toBeLessThan(after.indexOf("tone"));

  await button(page, "Earlier versions").click();
  await page.getByRole("link", { name: /^Restore the version/ }).first().click();
  await expect(page.getByLabel("Description")).toHaveValue("Writes poems");
  await button(page, "Review and save").click();
  await button(page, "Save").click();
  await expect(page).toHaveURL(/#\/agent\/poet$/);
  expect(readFileSync(agentFile("poet"), "utf8")).toBe(before);
});

test("make an agent, try it unsaved, save it, delete it and restore it", async ({ page }) => {
  await inSidebar(page, "New agent").click();
  await page.getByLabel("Name", { exact: true }).fill("helper");
  await page.getByLabel("Instructions").fill("sender {{subject}}"); // The pretend model then sends an email
  await page.getByLabel("Send email", { exact: true }).check();
  await expect(page.getByLabel("Ask before using Send email")).toBeDisabled();
  await button(page, "Try it").click();
  const panel = page.getByRole("region", { name: "Try it" });
  await panel.getByLabel("Message").fill("tea");
  await panel.getByLabel("subject").fill("drinks");
  await button(page, "Run without saving").click();
  await expect(page.getByText("Tried, not saved")).toBeVisible();
  await button(page, "Allow").click();
  await expect(page.getByRole("region", { name: "Answer" })).toContainText("Finished: tea");
  expect(existsSync(agentFile("helper"))).toBe(false);

  await page.goto("/#/new/agent");
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("helper");
  await button(page, "Review and save").click();
  await button(page, "Save").click();
  await expect(page).toHaveURL(/#\/agent\/helper$/);
  expect(existsSync(agentFile("helper"))).toBe(true);

  await button(page, "Delete").click();
  await button(page, "Delete helper").click();
  await expect(inSidebar(page, "helper")).toHaveCount(0);
  expect(existsSync(agentFile("helper"))).toBe(false);
  await page.getByText("Deleted", { exact: true }).click();
  await inSidebar(page, "Restore helper").click();
  await button(page, "Review and save").click();
  await button(page, "Save").click();
  await expect(inSidebar(page, "helper")).toBeVisible();
  expect(readFileSync(agentFile("helper"), "utf8")).toContain("sender {{subject}}");
});

test("renaming an agent changes the workflow that uses it", async ({ page }) => {
  await page.goto("/#/edit/agent/namer");
  await page.getByLabel("Name", { exact: true }).fill("labeller");
  await button(page, "Review and save").click();
  await expect(page.getByRole("region", { name: "What will change" })).toContainText("naming.workflow.md");
  await button(page, "Save").click();
  await expect(page).toHaveURL(/#\/agent\/labeller$/);
  expect(readFileSync(fileOf("workflows/naming.workflow.md"), "utf8")).toContain("agent: labeller}  # Kept");
  expect(readFileSync(agentFile("namer"), "utf8")).toContain("name: labeller"); // Its file stays where it is
});

test("a file changed elsewhere isn't overwritten", async ({ page }) => {
  await page.goto("/#/edit/agent/spare");
  await page.getByLabel("Description").fill("Mine");
  await expect(button(page, "Review and save")).toBeEnabled();
  writeFileSync(agentFile("spare"), "---\nname: spare\nmax_tokens: 77\n---\nspare");
  await button(page, "Review and save").click();
  await button(page, "Save").click();
  await expect(page.getByRole("alert")).toContainText("Someone else has changed this file");
  expect(readFileSync(agentFile("spare"), "utf8")).not.toContain("Mine");
  await button(page, "Apply my changes to the new version").click();
  await expect(page.getByLabel("Longest reply, in tokens")).toHaveValue("77");
  await button(page, "Review and save").click();
  await button(page, "Save").click();
  await expect(page).toHaveURL(/#\/agent\/spare$/);
  const text = readFileSync(agentFile("spare"), "utf8");
  expect(text).toContain("Mine");
  expect(text).toContain("max_tokens: 77");
});
