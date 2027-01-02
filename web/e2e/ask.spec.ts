import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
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
  await expect(page.getByRole("heading", { name: "Ask", level: 2 })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue("What does it cost?");
  await page.getByLabel("currency").fill("euros");
  await button(page, "Ask").click();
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

test.describe("from nothing", () => {
  test.describe.configure({ mode: "serial" }); // They share a project, and each begins without agents
  const AGENTS = { quote: "Says what something costs", refund: "Gives money back", repair: "Mends what is broken", answer: "Answers anything else" };
  const context = join(process.env.E2E_EMPTY!, "context");
  const at = (path: string) => `http://127.0.0.1:8458/#/${path}`;
  const review = (page: Page) => page.getByRole("region", { name: "What will change" });
  const went = (page: Page) => page.getByRole("list", { name: "Where it goes" }).getByRole("listitem");

  test.beforeEach(async ({ page }) => {
    for (const kind of ["agents", "domains", "router.prompt.md"]) rmSync(join(context, kind), { recursive: true, force: true }); // In the test's own new folder
    await page.goto("http://127.0.0.1:8458/#token=browser-test-token");
    await expect(page.getByRole("navigation")).toBeVisible();
  });

  for (const width of [1280, 390]) {
    test(`with only the keyboard, ${width} wide: make two domains, see where messages go, and add a rule`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize({ width, height: 844 });
      mkdirSync(join(context, "agents"), { recursive: true });
      for (const [name, about] of Object.entries(AGENTS)) writeFileSync(join(context, `agents/${name}.prompt.md`), `---\nname: ${name}\ndescription: ${about}\n---\nDo it.`);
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
        await expect(list).toHaveValue(words);
      };
      const save = async () => {
        await press(button(page, "Review and save"));
        await press(review(page).getByRole("button", { name: "Save" }));
      };
      const look = async (message: string) => {
        await page.goto(at("ask"));
        await write(page.getByRole("textbox", { name: "Message" }), message);
        await press(button(page, "See where it goes"));
      };
      for (const [name, about, members] of [["sales", "Prices and orders", ["quote"]], ["support", "Payments and repairs", ["answer", "refund", "repair"]]] as const) {
        await page.goto(at("new/domain"));
        await write(page.getByLabel("Name", { exact: true }), name);
        await write(page.getByLabel("What is it for?"), about);
        for (const member of members) await press(page.getByRole("checkbox", { name: member, exact: true }), "Space");
        expect(await sideways(page)).toBeLessThanOrEqual(0);
        await save();
        await expect(page).toHaveURL(new RegExp(`#/domain/${name}$`));
        expect(await sideways(page)).toBeLessThanOrEqual(0);
      }
      await page.goto(at("ask"));
      await press(page.getByRole("link", { name: "Set where messages go" }));
      await choose(page.getByLabel("If nothing fits"), "answer");
      await save();
      await expect(page.getByRole("heading", { name: "Ask", level: 2 })).toBeVisible();

      await look("What does a lamp cost?");
      await expect(went(page)).toHaveText([/^Went to sales/, /^Then to quoteThe only one here$/]);
      await look("My lamp is broken");
      await expect(went(page)).toHaveText([/^Went to support/, /^Then to repair/]);
      await look("Do you like the sea?");
      await expect(went(page)).toHaveText([/^Went to answerNothing else fitted/]);
      await expect(box(page, "Nothing fits")).toContainText("Chosen");

      await page.goto(at("edit/router/router"));
      await press(button(page, "Add a rule"));
      await page.keyboard.type("sea, beach");
      await choose(page.getByLabel("goes to"), "support");
      await save();
      await look("Do you like the sea?");
      await expect(went(page).first()).toHaveText("Went to supportThe message contains “sea”");
      await press(button(page, "Ask"));
      await expect(page.getByText("Finished: Do you like the sea?").first()).toBeVisible();
      const run = page.url();
      await page.goto(at(""));
      await page.goto(run);
      await expect(page.getByRole("list", { name: "How it was chosen" }).getByRole("listitem")).toHaveCount(2);
      if (width === 390) await page.getByRole("heading", { name: "Past runs" }).click();
      await press(page.getByRole("checkbox", { name: "Group by domain" }), "Space");
      await expect(page.getByRole("heading", { name: "sales", level: 2 })).toBeVisible();
      expect(await sideways(page)).toBeLessThanOrEqual(0);
    });
  }

  test("the example in the guide, step by step", async ({ page }) => {
    test.setTimeout(60_000);
    const save = async (address: RegExp) => {
      await button(page, "Review and save").click();
      await review(page).getByRole("button", { name: "Save" }).click();
      await expect(page).toHaveURL(address);
    };
    const nav = page.getByRole("navigation");
    for (const [name, about] of Object.entries(AGENTS)) {
      await nav.getByRole("link", { name: "New agent" }).click();
      await page.getByLabel("Name", { exact: true }).fill(name);
      await page.getByLabel("Description").fill(about);
      await page.getByLabel("Instructions").fill("Answer in two sentences.");
      await save(new RegExp(`#/agent/${name}$`));
    }
    const domain = async (name: string, about: string, members: string[], more = async () => {}) => {
      await page.getByLabel("Name", { exact: true }).fill(name);
      await page.getByLabel("What is it for?").fill(about);
      for (const member of members) await page.getByRole("checkbox", { name: member, exact: true }).check();
      await more();
      await save(new RegExp(`#/domain/${name}$`));
    };
    await nav.getByRole("heading", { name: "Domains" }).click();
    await nav.getByRole("link", { name: "New domain" }).click();
    await domain("sales", "Prices and orders", ["quote"]);
    await nav.getByRole("link", { name: "New domain" }).click();
    await domain("support", "Payments, repairs and questions from customers", ["refund", "repair", "answer"], async () => {
      await page.getByLabel("If nothing fits").selectOption("answer");
    });
    await nav.getByRole("link", { name: "Ask", exact: true }).click();
    await page.getByRole("link", { name: "Set where messages go" }).click();
    await page.getByLabel("If nothing fits").selectOption("answer");
    await save(/#\/ask$/);

    const message = page.getByRole("textbox", { name: "Message" });
    for (const [words, first, last] of [["What does a lamp cost?", "sales", "quote"], ["Do you like the sea?", "answer", null], ["I was charged twice", "support", "refund"]] as const) {
      await message.fill(words);
      await button(page, "See where it goes").click();
      await expect(went(page).first()).toContainText(`Went to ${first}`);
      if (last) await expect(went(page).nth(1)).toContainText(`Then to ${last}`);
    }
    await page.setViewportSize({ width: 1180, height: 1030 });
    if (PICTURES) await page.screenshot({ path: `${PICTURES}/browser-ask.png` });
    await box(page, "support").click();
    await page.getByRole("link", { name: "Edit", exact: true }).click();
    await button(page, "Add a rule").click();
    await page.getByLabel("If the message contains").fill("charged, refund");
    await page.getByLabel("goes to").selectOption("refund");
    await button(page, "See where it goes").click();
    await page.getByLabel("Message", { exact: true }).fill("I was charged twice");
    await button(page, "Choose").click();
    await expect(went(page).last()).toContainText("The message contains “charged”");
    await save(/#\/domain\/support$/);
    await nav.getByRole("link", { name: "Ask", exact: true }).click();
    await message.fill("I was charged twice");
    await button(page, "Ask").click();
    await expect(page.getByRole("heading", { name: "refund", level: 2 })).toBeVisible();
    await expect(page.getByText("The message contains “charged”")).toBeVisible();
  });
});
