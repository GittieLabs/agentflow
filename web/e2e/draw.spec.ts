import { expect, test, type CDPSession, type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

const fileOf = (name: string) => join(process.env.E2E_FOLDER!, "context/workflows", `${name}.workflow.md`);
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const graph = (page: Page) => page.getByRole("group", { name: /^Diagram/ });
const said = (page: Page) => page.locator(".said");
const box = (page: Page, name: string) => graph(page).locator(`.react-flow__node[data-id="${name}"] .step`);
const dot = (page: Page, name: string) => graph(page).locator(`.react-flow__node[data-id="${name}"] .dot`);
const line = (page: Page, from: string, to: string) => graph(page).locator(`.react-flow__edge[data-id='["${from}","${to}"]']`);
const undo = (page: Page) => page.getByRole("button", { name: /^Undo/ });

interface Point { x: number; y: number }
const middle = async (target: ReturnType<typeof box>): Promise<Point> => {
  const { x, y, width, height } = (await target.boundingBox())!;
  return { x: x + width / 2, y: y + height / 2 };
};
/** A place in the diagram with nothing in it. */
const empty = async (page: Page): Promise<Point> => {
  const { x, y, width } = (await graph(page).boundingBox())!;
  return { x: x + width - 40, y: y + 8 };
};

/** draft leads to facts. join is on its own. */
async function open(page: Page, name: string, lines = [
  "{id: draft, agent: writer, next: facts}", "{id: facts, agent: writer, inputs: {message: draft.text}}", "{id: join, agent: writer, inputs: {}}",
]) {
  writeFileSync(fileOf(name), `---\nname: ${name}\nnodes:\n${lines.map((each) => `  - ${each}`).join("\n")}\n---\n`);
  await page.goto("/#token=browser-test-token");
  await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
  await page.goto(`/#/edit/workflow/${name}`);
  await expect(graph(page).getByRole("button")).toHaveCount(lines.length);
  await graph(page).scrollIntoViewIfNeeded();
}

for (const kind of ["mouse", "touch"] as const) {
  test.describe(`with ${kind === "mouse" ? "a mouse" : "a finger"}`, () => {
    test.use({ hasTouch: kind === "touch" });
    let fingers: CDPSession;
    test.beforeEach(async ({ page }) => { fingers = await page.context().newCDPSession(page); });
    const touch = (type: string, ...points: Point[]) => fingers.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: points });

    const down = (page: Page, at: Point) => (kind === "mouse" ? page.mouse.move(at.x, at.y).then(() => page.mouse.down()) : touch("touchStart", at));
    const go = async (page: Page, from: Point, to: Point) => {
      for (let part = 1; part <= 6; part++) {
        const at = { x: from.x + ((to.x - from.x) * part) / 6, y: from.y + ((to.y - from.y) * part) / 6 };
        await (kind === "mouse" ? page.mouse.move(at.x, at.y) : touch("touchMove", at));
      }
    };
    const up = (page: Page) => (kind === "mouse" ? page.mouse.up() : touch("touchEnd"));
    const drag = async (page: Page, from: Point, to: Point) => {
      await down(page, from);
      await go(page, from, to);
      await up(page);
    };
    const press = (page: Page, at: Point) => (kind === "mouse" ? page.mouse.click(at.x, at.y) : page.touchscreen.tap(at.x, at.y));
    const idle = (page: Page) => expect(graph(page).locator(".connecting, .faded")).toHaveCount(0);

    test("drag from a step to another to connect them", async ({ page }) => {
      await open(page, `drag-${kind}`);
      const from = await middle(dot(page, "draft"));
      await down(page, from);
      await go(page, from, await middle(box(page, "join")));
      await expect(box(page, "facts")).toHaveClass(/faded/);
      await expect(box(page, "join")).not.toHaveClass(/faded/);
      await up(page);
      await expect(line(page, "draft", "join")).toHaveClass(/new/);
      await expect(said(page)).toHaveText("join now receives the output of draft.");
      await idle(page);
      await button(page, "Undo: connect draft to join").click();
      await expect(line(page, "draft", "join")).toHaveCount(0);
    });

    test("or press one and then the other", async ({ page }) => {
      await open(page, `press-${kind}`);
      await press(page, await middle(dot(page, "facts")));
      await expect(said(page)).toHaveText("Press the step that comes after facts. To stop, press an empty place.");
      await expect(box(page, "draft")).toHaveClass(/faded/);
      await press(page, await middle(box(page, "join")));
      await expect(said(page)).toHaveText("join now receives the output of facts.");
      await idle(page);
      await press(page, await middle(box(page, "join"))); // Steps can be chosen again
      await expect(page.getByLabel("Step name")).toHaveValue("join");
    });

    test("a connection that can't be made says why", async ({ page }) => {
      await open(page, `refused-${kind}`);
      await drag(page, await middle(dot(page, "facts")), await middle(box(page, "draft")));
      await expect(said(page)).toHaveText("draft already leads to facts, so facts can't lead back to draft.");
      await press(page, await middle(dot(page, "draft")));
      await press(page, await middle(box(page, "facts")));
      await expect(said(page)).toHaveText("draft already leads to facts.");
      await drag(page, await middle(dot(page, "draft")), await middle(box(page, "draft"))); // Changed their mind
      await expect(page.getByRole("searchbox")).toHaveCount(0);
      await idle(page);
      await expect(undo(page)).toHaveAttribute("aria-disabled", "true");
    });

    test("letting go in an empty place adds a step there", async ({ page }) => {
      await open(page, `empty-${kind}`);
      await drag(page, await middle(dot(page, "draft")), await empty(page));
      await expect(page.getByRole("region", { name: "Add a step after draft" })).toBeVisible();
      await page.getByRole("list", { name: "What it can do" }).getByRole("button", { name: /^spare/ }).click();
      await expect(line(page, "draft", "spare")).toHaveCount(1);
      await expect(line(page, "draft", "facts")).toHaveCount(1); // Beside what followed it
    });

    test("nothing happens if it's given up", async ({ page }) => {
      await open(page, `given-up-${kind}`);
      await button(page, "Fill the window").click();
      const from = await middle(dot(page, "draft"));
      const target = await middle(box(page, "join"));
      await down(page, from);
      await go(page, from, target);
      await page.keyboard.press("Escape");
      await idle(page);
      await up(page);
      await press(page, await middle(dot(page, "draft")));
      await expect(box(page, "facts")).toHaveClass(/faded/);
      await page.keyboard.press("Escape");
      await idle(page);
      await press(page, await middle(dot(page, "draft")));
      await expect(box(page, "facts")).toHaveClass(/faded/);
      await press(page, await empty(page));
      await idle(page);
      await expect(button(page, "Leave the full window")).toBeVisible();
      await drag(page, await middle(dot(page, "draft")), { x: from.x, y: -30 }); // Outside the window
      await idle(page);
      if (kind === "touch") {
        await touch("touchStart", from);
        await go(page, from, target);
        await touch("touchStart", target, { x: target.x, y: target.y + 20 });
        await touch("touchEnd");
        await idle(page);
        await touch("touchStart", from);
        await go(page, from, target);
        await touch("touchCancel"); // As when a call comes in
        await idle(page);
      }
      await expect(page.getByRole("searchbox")).toHaveCount(0);
      await expect(undo(page)).toHaveAttribute("aria-disabled", "true");
      await expect(graph(page).locator(".react-flow__edge")).toHaveCount(1);
      // And it still works afterwards
      await drag(page, await middle(dot(page, "draft")), await middle(box(page, "join")));
      await expect(line(page, "draft", "join")).toHaveCount(1);
    });
  });
}

test("the diagram moves when a connection is dragged to its edge", async ({ page }) => {
  const lines = Array.from({ length: 12 }, (_, n) => `{id: s${n + 1}, agent: writer${n < 11 ? `, next: s${n + 2}` : ""}}`);
  await open(page, "edges", lines);
  const frame = (await graph(page).boundingBox())!;
  const from = await middle(dot(page, "s1"));
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(frame.x + frame.width - 8, from.y + 5, { steps: 6 });
  let place = "";
  await expect.poll(async () => { // Until it has stopped
    const now = JSON.stringify(await middle(box(page, "s12")));
    const same = now === place;
    place = now;
    return same;
  }, { intervals: [200], timeout: 10_000 }).toBe(true);
  const to = await middle(box(page, "s12"));
  await page.mouse.move(to.x - 5, to.y, { steps: 3 });
  await page.mouse.up();
  await expect(line(page, "s1", "s12")).toHaveCount(1);
});

test("dots are large enough to press or aren't there, and the keyboard passes them by", async ({ page }) => {
  await open(page, "sizes");
  const small = async () => {
    const all = await dot(page, "draft").filter({ visible: true }).all();
    const sizes = await Promise.all(all.map(async (each) => (await each.boundingBox())!.width));
    return sizes.filter((size) => size < 24);
  };
  let shown = 0;
  for (let press = 0; press < 8; press++) {
    expect(await small()).toEqual([]);
    await button(page, "Zoom out").click();
    shown += await dot(page, "draft").isVisible() ? 1 : 0;
  }
  expect(shown).toBeGreaterThan(0);
  await expect(dot(page, "draft")).toBeHidden();
  for (let press = 0; press < 12; press++) await button(page, "Zoom in").click();
  expect(await small()).toEqual([]);
  expect(await dot(page, "draft").evaluate((element) => element.tabIndex)).toBe(-1);
  await page.goto("/#/workflow/sizes"); // Only for reading
  await expect(graph(page)).toBeVisible();
  await expect(graph(page).locator(".dot")).toHaveCount(0);
});

for (const kind of ["mouse", "touch"] as const) {
  test.describe(`lines and plus buttons, ${kind}`, () => {
    test.use({ hasTouch: kind === "touch" });
    const press = async (page: Page, { x, y }: Point) => (kind === "mouse" ? page.mouse.click(x, y) : page.touchscreen.tap(x, y));
    const halfway = (page: Page, from: string, to: string) => line(page, from, to).locator("path").first().evaluate((path) => {
      const drawn = path as SVGPathElement;
      const at = drawn.getPointAtLength(drawn.getTotalLength() * 0.2).matrixTransform(drawn.getScreenCTM()!);
      return { x: at.x, y: at.y };
    });

    test("add on a line or after a step, and open a line", async ({ page }) => {
      await open(page, `plus-${kind}`);
      await press(page, await middle(graph(page).getByTitle("Add a step between draft and facts")));
      await expect(page.getByRole("region", { name: "Add a step between draft and facts" })).toBeVisible();
      await page.keyboard.press("Escape");
      await press(page, await middle(graph(page).getByTitle("Add a step after draft")));
      await page.getByRole("list", { name: "What it can do" }).getByRole("button", { name: /^spare/ }).click();
      await expect(line(page, "draft", "facts")).toHaveCount(1); // Beside it, not before it
      await expect(line(page, "draft", "spare")).toHaveCount(1);
      await graph(page).evaluate((element) => element.scrollIntoView({ block: "center" })); // The form had the focus
      await press(page, await halfway(page, "draft", "facts"));
      await expect(page.getByRole("region", { name: "From draft to facts" })).toBeVisible();
      await expect(line(page, "draft", "facts")).toHaveClass(/chosen/);
      await button(page, "Remove this connection").click();
      await expect(line(page, "draft", "facts")).toHaveCount(0);
    });
  });
}

test("the Delete key removes what is chosen, and asks if something uses it", async ({ page }) => {
  await open(page, "deleting");
  const at = (await graph(page).getByTitle("Add a step between draft and facts").boundingBox())!;
  const start = await middle(dot(page, "draft"));
  await page.mouse.click((start.x + 14 + at.x) / 2, start.y + 0);
  await expect(page.getByRole("region", { name: "From draft to facts" })).toBeVisible();
  await page.keyboard.press("Delete");
  await expect(line(page, "draft", "facts")).toHaveCount(0);
  await button(page, "Undo: remove the connection from draft to facts").click();
  await expect(line(page, "draft", "facts")).toHaveCount(1);

  await page.getByLabel("Step name").focus();
  await page.keyboard.press("End");
  await page.keyboard.press("Backspace"); // Only a letter
  await expect(graph(page).getByRole("button")).toHaveCount(3);
  await page.keyboard.type("s");

  await box(page, "join").click();
  await page.keyboard.press("Backspace");
  await expect(graph(page).getByRole("button")).toHaveCount(2); // Nothing used it
  await box(page, "draft").click();
  await page.keyboard.press("Delete");
  await expect(graph(page).getByRole("button")).toHaveCount(2);
  await expect(button(page, "Delete draft")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(graph(page).getByRole("button")).toHaveCount(1);
  await button(page, "Undo: delete draft").click();
  await expect(graph(page).getByRole("button")).toHaveCount(2);
});
