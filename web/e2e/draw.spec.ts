import { expect, test, type CDPSession, type Page } from "@playwright/test";
import { readFileSync, writeFileSync } from "node:fs";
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
/** Filling the window moves everything in the diagram, a moment later. */
const still = async (page: Page) => {
  let before = "";
  await expect.poll(async () => {
    const was = before;
    before = JSON.stringify([await middle(dot(page, "draft")), await middle(box(page, "join"))]);
    return was === before;
  }, { intervals: [100] }).toBe(true);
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
    test.beforeEach(async ({ page }) => {
      fingers = await page.context().newCDPSession(page);
      await page.addInitScript(() => {
        const events: string[] = [];
        Object.assign(window, { events });
        for (const type of ["pointerdown", "pointerup", "pointercancel", "touchstart", "touchend", "touchcancel", "mousedown", "mouseup", "click", "dblclick", "contextmenu", "scroll"]) {
          addEventListener(type, (event) => {
            const on = event.target instanceof Element ? `${event.target.tagName} ${event.target.getAttribute("class")}` : "page";
            const { clientX, clientY } = event as MouseEvent;
            setTimeout(() => events.push(`${Math.round(event.timeStamp)} ${type} on ${on} at ${clientX},${clientY}${event.defaultPrevented ? ", prevented" : ""}`));
          }, true);
        }
      });
    });
    // Browsers differ in what they make of a touch, which a recording of the page doesn't show
    test.afterEach(async ({ page }, info) => {
      if (info.status === info.expectedStatus) return;
      const events = await page.evaluate(() => (window as unknown as { events: string[] }).events);
      console.log(`${info.title}:\n  ${events.join("\n  ")}`);
    });
    const touch = (type: string, ...points: Point[]) => fingers.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: points });

    const down = (page: Page, at: Point) => (kind === "mouse" ? page.mouse.move(at.x, at.y).then(() => page.mouse.down()) : touch("touchStart", at));
    const go = async (page: Page, from: Point, to: Point) => {
      for (let part = 1; part <= 6; part++) {
        const at = { x: from.x + ((to.x - from.x) * part) / 6, y: from.y + ((to.y - from.y) * part) / 6 };
        await (kind === "mouse" ? page.mouse.move(at.x, at.y) : touch("touchMove", at));
      }
    };
    const up = async (page: Page) => {
      if (kind === "mouse") return page.mouse.up();
      await page.waitForTimeout(100); // Resting on the step. After a swipe, Chromium on Linux ignores the next tap, on any page
      await touch("touchEnd");
    };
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
      await expect(said(page)).toHaveText(/^Press the step that comes after draft/);
      await press(page, await middle(box(page, "facts")));
      await expect(said(page)).toHaveText("draft already leads to facts.");
      await drag(page, await middle(dot(page, "draft")), await middle(box(page, "draft"))); // Changed their mind
      await expect(page.getByRole("main").getByRole("searchbox")).toHaveCount(0);
      await idle(page);
      await expect(undo(page)).toHaveAttribute("aria-disabled", "true");
    });

    test("letting go in an empty place adds a step there", async ({ page }) => {
      await open(page, `empty-${kind}`);
      await drag(page, await middle(dot(page, "draft")), await empty(page));
      await expect(page.getByRole("region", { name: "Add another step after draft" })).toBeVisible();
      await page.getByRole("list", { name: "What it can do" }).getByRole("button", { name: /^spare/ }).click();
      await expect(line(page, "draft", "spare")).toHaveCount(1);
      await expect(line(page, "draft", "facts")).toHaveCount(1); // Beside what followed it
    });

    test("nothing happens if it's given up", async ({ page }) => {
      await open(page, `given-up-${kind}`);
      await button(page, "Fill the window").click();
      await expect(button(page, "Leave the full window")).toBeVisible();
      await still(page);
      const from = await middle(dot(page, "draft"));
      const target = await middle(box(page, "join"));
      await down(page, from);
      await go(page, from, target);
      await expect(box(page, "facts")).toHaveClass(/faded/);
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
      await expect(page.getByRole("main").getByRole("searchbox")).toHaveCount(0);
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
      await press(page, await middle(graph(page).getByTitle("Add another step after draft")));
      await expect(page.getByRole("region", { name: "Add another step after draft" })).toBeVisible();
      await page.getByRole("list", { name: "What it can do" }).getByRole("button", { name: /^spare/ }).click();
      await expect(line(page, "draft", "facts")).toHaveCount(1); // Beside it, not before it
      await expect(line(page, "draft", "spare")).toHaveCount(1);
      await graph(page).evaluate((element) => element.scrollIntoView({ block: "center" })); // The form had the focus
      await press(page, await halfway(page, "draft", "facts"));
      await expect(page.getByRole("region", { name: "From draft to facts" })).toBeVisible();
      await expect(line(page, "draft", "facts")).toHaveClass(/chosen/);
      await button(page, "Remove this connection").click();
      await expect(line(page, "draft", "facts")).toHaveCount(0);
      await expect(graph(page)).toBeFocused();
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

test("a thin line can't be pressed while editing", async ({ page }) => {
  await open(page, "thin", ["{id: a, agent: writer, next: [b, d]}", "{id: b, agent: writer, inputs: {message: a.text}, next: c}",
    "{id: d, agent: writer, inputs: {message: a.text}, next: c}", "{id: c, agent: writer, inputs: {x: a.text, y: b.text}}"]);
  await box(page, "c").click();
  const thin = page.locator(".react-flow__edge.farther");
  await expect(thin).toHaveCount(1);
  await expect(thin.locator(".react-flow__edge-interaction")).toHaveCount(0);
  await expect(thin).toHaveCSS("pointer-events", "none");
});

for (const moved of [2, 6]) {
  test(`a press on a dot that moves by ${moved} pixels is still a press`, async ({ page }) => {
    await open(page, `shaky${moved}`);
    const { x, y } = await middle(dot(page, "draft"));
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + moved, y);
    await page.mouse.up();
    await expect(said(page)).toContainText("Press the step that comes after draft.");
  });
}

test("doing something else gives up a connection that was started", async ({ page }) => {
  await open(page, "elsewhere");
  const listed = page.getByRole("list", { name: "Steps" }).getByRole("button", { name: /^join / });
  for (const other of [listed, box(page, "draft"), page.getByLabel("Description")]) {
    await dot(page, "draft").click();
    await expect(graph(page)).toHaveClass(/connecting/);
    await other.click();
    await expect(graph(page)).not.toHaveClass(/connecting/);
  }
  await box(page, "join").click();
  await expect(line(page, "draft", "join")).toHaveCount(0);
});

/** Tab until something has the focus, as someone without a mouse would. */
async function tabTo(page: Page, target: ReturnType<typeof button>) {
  await expect(target).toBeVisible();
  for (let press = 0; press < 150; press++) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`The keyboard can't reach ${target}`);
}

/** draft, then facts and style at the same time, then join. */
const built = new Map<string, string>();
test.describe.serial("the same workflow, built three ways", () => {
  for (const way of ["mouse", "touch", "keyboard"] as const) {
    test.describe(way, () => {
      test.use({ hasTouch: way === "touch" });
      test(`with ${way}`, async ({ page }, { repeatEachIndex }) => {
        test.setTimeout(60_000);
        const called = `Built by ${way}${repeatEachIndex ? ` ${repeatEachIndex}` : ""}`;
        await page.goto("/#token=browser-test-token");
        await expect(page.getByRole("heading", { name: "Choose what to run" })).toBeVisible();
        await page.goto("/#/new/workflow");
        const keys = way === "keyboard";
        const at = async (target: ReturnType<typeof box>) => {
          // Only the page: the diagram puts itself back if it's scrolled inside
          await target.evaluate((element) => (element.closest(".graph") ?? element).scrollIntoView({ block: "center" }));
          return middle(target);
        };
        const press = async (target: ReturnType<typeof box>) => {
          await expect(target).toBeEnabled();
          if (keys) {
            await tabTo(page, target);
            await page.keyboard.press("Enter");
            return;
          }
          const { x, y } = await at(target);
          await (way === "mouse" ? page.mouse.click(x, y) : page.touchscreen.tap(x, y));
        };
        const write = async (label: string, text: string) => {
          const into = page.getByLabel(label, { exact: true });
          await (keys ? tabTo(page, into) : into.focus());
          await page.keyboard.press("ControlOrMeta+a");
          await page.keyboard.type(text);
        };
        /** From the list that is open now. */
        const choose = async (agent: string, name: string) => {
          await expect(page.getByRole("main").getByRole("searchbox")).toBeFocused();
          await page.keyboard.type(agent);
          await press(page.getByRole("list", { name: "What it can do" }).getByRole("button").first());
          await expect(page.getByLabel("Step name")).toBeFocused();
          await write("Step name", name);
        };
        const listed = (name: string) => page.getByRole("list", { name: "Steps" }).getByRole("button", { name: new RegExp(`^${name} `) });
        const plus = (name: string) => graph(page).getByTitle(new RegExp(`^Add (a|another) step after ${name}$`));

        await write("Name", called);
        await write("Step name", "draft");
        if (keys) {
          await tabTo(page, page.getByLabel("What it does"));
          await page.keyboard.type("writer");
        } else await page.getByLabel("What it does").selectOption({ label: "writer" });

        await press(keys ? button(page, "Add a step to follow this") : plus("draft"));
        await choose("spare", "facts");
        if (keys) {
          await press(listed("draft"));
          await press(button(page, "Add another step to follow this"));
        } else if (way === "mouse") {
          const from = await at(dot(page, "draft"));
          await page.mouse.move(from.x, from.y);
          await page.mouse.down();
          const to = await empty(page);
          await page.mouse.move(to.x, to.y, { steps: 6 });
          await page.mouse.up();
        } else await press(plus("draft"));
        await choose("spare", "style");
        if (keys) {
          await press(listed("facts"));
          await press(button(page, "Add a step to follow this"));
        } else await press(plus("facts"));
        await choose("editor", "join");
        if (keys) {
          await press(listed("style"));
          await tabTo(page, page.getByLabel("join", { exact: true }));
          await page.keyboard.press("Space");
        } else if (way === "mouse") {
          const from = await at(dot(page, "style"));
          const to = await middle(box(page, "join"));
          await page.mouse.move(from.x, from.y);
          await page.mouse.down();
          await page.mouse.move(to.x, to.y, { steps: 6 });
          await page.mouse.up();
        } else {
          await press(dot(page, "style"));
          await expect(said(page)).toHaveText(/^Press the step that comes after style/);
          await press(box(page, "join"));
        }
        await expect(said(page)).toHaveText("join now receives the output of facts and style.");

        await press(button(page, "Review and save"));
        await press(page.getByRole("region", { name: "What will change" }).getByRole("button", { name: "Save" }));
        await expect(page).toHaveURL(new RegExp(`#/workflow/${encodeURIComponent(called)}$`));
        const text = readFileSync(fileOf(called.toLowerCase().replaceAll(" ", "-")), "utf8").replace(called, "Built");
        for (const part of ["facts: facts.text", "style: style.text", "message: draft.text"]) expect(text).toContain(part);
        built.set(way, text);
        expect(text).toBe(built.get("mouse"));

        if (way !== "mouse") return;
        await page.getByLabel("Message").fill("tea");
        const topic = page.getByLabel("topic");
        if (await topic.count()) await topic.fill("tea");
        await button(page, "Run").click();
        await expect(page.getByRole("region", { name: "Answer" })).toContainText("Finished", { timeout: 15_000 });
        const id = page.url().split("/").at(-1)!;
        const { steps } = JSON.parse(readFileSync(join(process.env.E2E_FOLDER!, ".agentflow/runs", id, "run.json"), "utf8"));
        expect(steps.draft.input).toContain("tea");
        for (const [step, from] of [["facts", "draft"], ["style", "draft"], ["join", "facts"], ["join", "style"]] as const) {
          expect(steps[step].input, `${step} receives ${from}`).toContain(steps[from].output);
        }
      });
    });
  }
});

test("undoing every kind of change leaves the file as it was", async ({ page }) => {
  const lines = [
    "{id: draft, agent: writer, next: [facts, style]}  # The start", "{id: facts, agent: writer, inputs: {message: draft.text}, next: join}",
    "{id: style, agent: outliner, inputs: {message: draft.text}, next: join}", '{id: join, agent: writer, inputs: {a: facts.text, b: "Be kind"}}',
  ];
  await open(page, "undone", lines);
  const before = readFileSync(fileOf("undone"), "utf8");
  const choose = (name: string) => page.getByRole("list", { name: "Steps" }).getByRole("button", { name: new RegExp(`^${name} `) }).click();
  await choose("join");
  await button(page, "From style: only sets the order").click();
  await page.getByLabel("Its output").check();
  await page.getByLabel("A named result").check();
  await page.getByLabel("Name of the result").selectOption("points (List)");
  await button(page, "Remove this connection").click();
  await page.getByRole("textbox", { name: "Text" }).fill("Be brief");
  await choose("facts");
  await page.getByLabel("Step name").fill("checks");
  await page.getByLabel("As soon as it's ready").check();
  await page.getByLabel("Stop the run").check();
  await button(page, "Delete step").click();
  await button(page, "Delete checks").click();
  await button(page, "Add a step after draft").click();
  await page.getByRole("list", { name: "What it can do" }).getByRole("button", { name: /^poet/ }).click();
  await page.getByLabel("Description").fill("New");
  await expect(button(page, "Review and save")).toBeEnabled();
  let undone = 0;
  for (; await undo(page).getAttribute("aria-disabled") !== "true"; undone++) await undo(page).click();
  expect(undone).toBe(11);
  await expect(page.getByText("No changes yet.")).toBeVisible();
  await expect(button(page, "Review and save")).toBeDisabled();
  expect(readFileSync(fileOf("undone"), "utf8")).toBe(before);
  await page.reload();
  await expect(page.getByText("No changes yet.")).toBeVisible(); // Nothing was kept in the tab either
});
