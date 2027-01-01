import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { serve } from "./testing";

const FILE = "context/tools/get_forecast.tool.md";
const TARGET = {
  name: "get_forecast", label: "Weather forecast", description: "", kind: "web", used_by: [], asks: true, address: "get_forecast", file: FILE,
  same_name: [], problems: [], git: null,
};
const input = (name: string, changes: object = {}) => ({ name, kind: "text", about: "", choices: [], optional: false, each: null, to: "query", sent_as: null, ...changes });
const INPUTS = [
  input("city", { about: "The town" }), input("days", { kind: "number", optional: true }), input("how", { kind: "choice", choices: ["fast", "slow"] }),
  input("exact", { kind: "yes or no", optional: true }), input("tags", { kind: "list" }), input("other", { kind: null, optional: true }),
];
const page = (changes: object = {}) => ({
  target: TARGET, inputs: INPUTS, calls: "GET https://api.example/", service: "api.example", always: [], keys: [], gives_back: null, form: {}, ...changes });
const ANSWER = { current: { temp_c: 21, text: "<b>Sunny</b>" }, rows: [{ title: "one" }, { title: "two" }] };
const called = (changes: object = {}) => ({ status: 200, seconds: 0.412, answer: ANSWER, text: "temp_c: 21", failed: false, cut: 0, ...changes });
type Answers = Parameters<typeof serve>[0];
const PROJECT = { name: "Helper", workflows: [], agents: [], problems: [], tool_labels: {}, restart_needed: [], editing: null, texts: [], deleted: [], tools: [TARGET] };
const show = async (details: object = page(), answers: Answers = {}, project: object = {}) => {
  history.replaceState(null, "", "/#/tool/get_forecast");
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/config/tool/get_forecast": { body: details }, "POST /api/tools/try": { body: called() }, ...answers,
  });
  render(<App />);
  await screen.findByRole("region", { name: "Try it" });
  return made;
};
const VALUES = { name: "get_forecast", label: "Weather forecast", body: "Text.", method: "GET", address: "https://api.example/{city}", inputs: [{ ...input("city"), to: null, was: "city" }], approval: true };
const edit = async (values: object = {}, answers: Answers = {}, found: object = {}) => {
  history.replaceState(null, "", "/#/edit/tool/get_forecast");
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/edit/open": { body: { kind: "tool", name: "get_forecast", file: FILE, hash: "h", values: { ...VALUES, ...values }, same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [], ...found } },
    "POST /api/edit/preview": { body: { name: "get_forecast", files: [], problems: [], blocked: false, tries: [], says: [] } },
    "POST /api/tools/try": { body: called() }, ...answers,
  });
  render(<App />);
  await screen.findByRole("region", { name: "Try it" });
  return made;
};
const area = () => screen.getByRole("region", { name: "Try it" });
const field = (label: string) => within(area()).getByLabelText<HTMLInputElement>(label);
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const go = () => within(area()).getByRole<HTMLButtonElement>("button", { name: /^Try it$|^Trying/ });
const tries = (made: ReturnType<typeof serve>) => made.filter(([, path]) => path === "/api/tools/try").map(([, , body]) => body as any);
const button = (name: string) => within(area()).getByRole<HTMLButtonElement>("button", { name });
const later = () => {
  let answer!: (reply: { status?: number; body?: unknown }) => void;
  const held = new Promise<{ status?: number; body?: unknown }>((done) => { answer = done; });
  return { held, answer };
};
/** Hold the reply to a try until the test gives it. */
const hold = () => {
  const { held, answer } = later();
  const before = globalThis.fetch;
  globalThis.fetch = (async (path: string, options: RequestInit) => {
    if (path !== "/api/tools/try") return before(path, options);
    await before(path, options);
    const { status = 200, body } = await held;
    return new Response(JSON.stringify(body), { status });
  }) as typeof fetch;
  return async (body: unknown, status = 200) => { await act(async () => { answer({ body, status }); await held; }); };
};
afterEach(() => sessionStorage.clear());

test("there is a field for each input, by its kind", async () => {
  const made = await show();
  expect(area().textContent).toContain("This calls api.example for real.");
  expect(area().textContent).not.toContain("It may change something there.");
  expect(field("city").required).toBe(true);
  expect(area().textContent).toContain("The town");
  expect(field("days").required).toBe(false);
  expect(within(field("how")).getAllByRole("option").map((each) => each.textContent)).toEqual(["Choose", "fast", "slow"]);
  expect(within(field("exact")).getAllByRole("option").map((each) => each.textContent)).toEqual(["Left out", "Yes", "No"]);
  expect(area().textContent).toContain("Write this as JSON.");
  type(field("city"), "Ghent");
  type(field("days"), "3");
  await userEvent.selectOptions(field("how"), "slow");
  await userEvent.selectOptions(field("exact"), "No");
  type(field("tags"), "one\n\n two");
  type(field("other"), '{"a": [1]}');
  await userEvent.click(go());
  await screen.findByText("It answered in 0.4 seconds.");
  expect(tries(made)).toEqual([{ name: "get_forecast", inputs: { city: "Ghent", days: 3, how: "slow", exact: false, tags: ["one", "two"], other: { a: [1] } } }]);
});

test("what is left out isn't sent, and what isn't JSON is said before anything is", async () => {
  const made = await show(page({ inputs: [input("days", { kind: "number", optional: true }), input("other", { kind: null, optional: true })] }));
  await userEvent.click(go());
  await screen.findByText("It answered in 0.4 seconds.");
  expect(tries(made)).toEqual([{ name: "get_forecast", inputs: {} }]);
  type(field("other"), "{");
  await userEvent.click(go());
  expect(field("other").getAttribute("aria-invalid")).toBe("true");
  expect(document.activeElement).toBe(field("other"));
  expect(tries(made)).toHaveLength(1);
});

test("a method that can change something says so", async () => {
  await show(page({ calls: "POST https://api.example/" }));
  expect(area().textContent).toContain("This calls api.example for real. It may change something there.");
});

test("a Python tool runs for real, and has no answer of its own", async () => {
  await show(page({ target: { ...TARGET, kind: "python" }, calls: null, service: null, inputs: [] }),
    { "POST /api/tools/try": { body: called({ status: null, answer: null, text: "Done." }) } }, { tools: [{ ...TARGET, kind: "python" }] });
  expect(area().textContent).toContain("This runs it for real.");
  await userEvent.click(go());
  expect((await within(area()).findByRole("region", { name: "What the model reads" })).textContent).toContain("Done.");
  expect(within(area()).queryByRole("region", { name: "The whole answer" })).toBeNull();
});

test("an answer is shown as text, and nothing can be chosen on a tool's page", async () => {
  await show(page({ inputs: [] }), { "POST /api/tools/try": { body: called({ cut: 1200, text: "temp_c: 21\n\n[1,200 more characters aren't shown]" }) } });
  await userEvent.click(go());
  const whole = await within(area()).findByRole("region", { name: "The whole answer" });
  expect(whole.textContent).toContain("<b>Sunny</b>");
  expect(whole.querySelector("b")).toBeNull();
  expect(within(whole).queryAllByRole("button")).toEqual([]);
  expect(within(area()).getByRole("region", { name: "What the model reads" }).textContent).toMatch(/temp_c: 21\s*\[1,200 more characters/);
});

test("it can't be pressed twice, and an answer to something older says so", async () => {
  const made = await show(page({ inputs: [input("city")] }));
  const answer = hold();
  type(field("city"), "Ghent");
  await userEvent.click(go());
  expect(go().getAttribute("aria-disabled")).toBe("true");
  await userEvent.click(go());
  expect(tries(made)).toHaveLength(1);
  type(field("city"), "Bruges");
  await answer(called());
  expect(await within(area()).findByText("From before your last change.")).toBeTruthy();
  type(field("city"), "Ghent");
  expect(within(area()).queryByText("From before your last change.")).toBeNull();
});

test("leaving the page drops the answer", async () => {
  await show(page({ inputs: [] }));
  const answer = hold();
  await userEvent.click(go());
  act(() => { location.hash = "#/commit"; });
  await screen.findByRole("heading", { name: "What to commit" });
  await answer(called());
  expect(screen.queryByText(/It answered in/)).toBeNull();
});

test("a failure says why, with the answer if there was one", async () => {
  await show(page({ inputs: [] }), { "POST /api/tools/try": { body: called({ failed: true, text: "The answer has no `a.b`." }) } });
  await userEvent.click(go());
  expect(await within(area()).findByText("It didn't work. That took 0.4 seconds.")).toBeTruthy();
  expect(area().textContent).toContain("The answer has no `a.b`.");
  expect(within(area()).getByRole("region", { name: "The whole answer" })).toBeTruthy();
});

test("a refused try says why, and can be tried again", async () => {
  await edit({}, { "POST /api/tools/try": { status: 422, body: { message: "Correct these first.", problems: [{ severity: "error", message: "No service.", file: FILE, setting: "address", fix: null }] } } });
  type(field("city"), "Ghent");
  await userEvent.click(go());
  const alert = await within(area()).findByRole("alert");
  expect(alert.textContent).toContain("Correct these first.");
  expect(alert.textContent).toContain("No service.");
  expect(go().getAttribute("aria-disabled")).not.toBe("true");
});

test("trying what isn't saved, and choosing what to give back", async () => {
  const made = await edit();
  const form = document.querySelector("form")!;
  fireEvent.change(within(form).getByLabelText("What it does"), { target: { value: "New." } });
  type(field("city"), "Ghent");
  await userEvent.click(go());
  await screen.findByText("It answered in 0.4 seconds.");
  expect(tries(made)[0]).toMatchObject({ inputs: { city: "Ghent" }, edit: { kind: "tool", changes: { body: "New." } } });
  await userEvent.click(button("Give back temp_c"));
  expect(within(area()).getByText("Added temp_c")).toBeTruthy();
  const back = button("Stop giving back temp_c");
  expect(document.activeElement).toBe(back);
  expect(within(form).getByRole("group", { name: "temp_c" })).toBeTruthy();
  expect(within(area()).queryByText("From before your last change.")).toBeNull();
  expect(area().textContent).toContain("You have changed what it gives back. Try it again to see what the model reads now.");
  await userEvent.click(button("Give back title"));
  await waitFor(() => expect(made.filter(([, path]) => path === "/api/edit/preview").map(([, , body]) => (body as any).changes.take).at(-1)).toEqual([
    { name: "temp_c", from: "current.temp_c", each: null }, { name: "rows", from: "rows", each: [{ name: "title", from: "title" }] }]));
  await userEvent.click(button("Stop giving back temp_c"));
  expect(within(area()).getByText("Removed temp_c")).toBeTruthy();
  expect(document.activeElement).toBe(button("Give back temp_c"));
});

test("parts that are half filled in don't stop a try", async () => {
  const made = await edit({ take: [{ name: "a", from: "b", each: null }] });
  await userEvent.click(screen.getByRole("button", { name: "Add a part" }));
  type(field("city"), "Ghent");
  await userEvent.click(go());
  await screen.findByText("It answered in 0.4 seconds.");
  expect(tries(made)[0].edit.changes.take).toBeUndefined();
});

test("nothing can be chosen if the file has to be changed for it", async () => {
  await edit({ take: [] }, {}, { locked: { take: "This has to be changed in the file." } });
  type(field("city"), "Ghent");
  await userEvent.click(go());
  const whole = await within(area()).findByRole("region", { name: "The whole answer" });
  expect(within(whole).queryAllByRole("button")).toEqual([]);
});

test("a tool with a mistake in its file, or one that shares its name, can't be tried", async () => {
  history.replaceState(null, "", "/#/tool/get_forecast");
  const problem = { severity: "error", message: "No.", file: FILE, setting: null, fix: null };
  serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, tools: [{ ...TARGET, problems: [problem] }] } }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/config/tool/get_forecast": { body: page({ calls: null }) },
  });
  render(<App />);
  await screen.findByRole("heading", { name: "How it's set up" });
  expect(screen.queryByRole("region", { name: "Try it" })).toBeNull();
});
