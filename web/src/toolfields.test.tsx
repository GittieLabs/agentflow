import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { serve } from "./testing";

const FILE = "context/tools/get_forecast.tool.md";
const PROJECT = {
  name: "Helper", workflows: [], agents: [], problems: [], tool_labels: {}, restart_needed: [], editing: null, texts: [], deleted: [],
  tools: [{
    name: "get_forecast", label: "Weather forecast", description: "", kind: "web", used_by: [], asks: true, address: "get_forecast", file: FILE,
    same_name: [], problems: [], git: null,
  }],
};
const input = (name: string, changes: object = {}) => ({
  name, kind: "text", about: "", choices: [] as string[], optional: false, each: null, was: name as string | null, to: null as string | null, sent_as: null as string | null, ...changes,
});
const fresh = (name: string, changes: object = {}) => input(name, { was: null, ...changes });
const VALUES = {
  name: "get_forecast", label: "Weather forecast", body: "The forecast.", method: "GET", address: "https://api.example/v1/{city}",
  inputs: [input("city"), input("days", { kind: "number", optional: true })],
  always: [{ place: "query", name: "units", value: "metric" }],
  keys: [{ variable: "WEATHER_API_KEY", place: "header", name: "X-Api-Key", before: "" }],
  take: [{ name: "temperature", from: "current.temp_c", each: null }], approval: true,
};
type Problem = { severity: string; message: string; file: string | null; setting: string | null; fix: string | null };
const mistake = (setting: string, message: string): Problem => ({ severity: "error", message, file: FILE, setting, fix: null });
const preview = (changes: object = {}) => ({
  name: "get_forecast", files: [{ file: FILE, was: null, lines: [] }], problems: [] as Problem[], blocked: false, tries: [], says: [], ...changes });

const open = async (values: object | null = VALUES, shown: object = {}, found: object = {}) => {
  history.replaceState(null, "", values ? "/#/edit/tool/get_forecast" : "/#/new/tool/web");
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/edit/open": { body: {
      kind: "tool", name: values ? "get_forecast" : "", file: values ? FILE : null, hash: values ? "h" : null, values: values ?? {},
      same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [], ...found,
    } },
    "POST /api/edit/preview": { body: preview(shown) },
  });
  render(<App />);
  await screen.findByLabelText("What it's called");
  return made;
};
type Made = ReturnType<typeof serve>;
const changes = (made: Made) => made.filter(([, path]) => path === "/api/edit/preview").map(([, , body]) => (body as any).changes);
const sends = (made: Made, wanted: object) => waitFor(() => expect(changes(made).at(-1)).toEqual(wanted));
const everything = (made: Made) => JSON.stringify(made) + JSON.stringify({ ...sessionStorage });
const group = (name: string) => screen.getByRole("group", { name });
const row = (where: string, name: string) => within(group(where)).getByRole("group", { name });
const field = (label: string, where: HTMLElement = document.body) => within(where).getByLabelText<HTMLInputElement>(label);
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const paste = async (element: HTMLElement, text: string) => {
  await userEvent.click(element);
  await userEvent.paste(text);
};
afterEach(() => sessionStorage.clear());

test("the fields, in order", async () => {
  await open();
  const names = [...document.querySelector("form")!.children]
    .map((each) => each.contains(document.getElementById("field-address")) ? "Address" : each.querySelector("legend, label, summary")!.textContent!.trim());
  expect(names).toEqual([
    "What it's called", "Agents know it as", "What it does", "Address", "What it needs", "Always send", "Key", "Gives back", "Ask before each use", "More",
  ]);
  expect(screen.getAllByRole("button", { name: "Try it" })).toHaveLength(1); // Only the one that calls the service. Runs are for agents and workflows
});

test("what agents know it as follows its label until someone changes it", async () => {
  const made = await open(null);
  type(field("What it's called"), "Weather forecast");
  expect(field("Agents know it as").value).toBe("weather_forecast");
  await sends(made, { label: "Weather forecast", name: "weather_forecast" });
  type(field("Agents know it as"), "forecast");
  type(field("What it's called"), "Weather");
  expect(field("Agents know it as").value).toBe("forecast");
});

test("the name of an existing tool doesn't follow", async () => {
  const made = await open();
  type(field("What it's called"), "Weather");
  await sends(made, { label: "Weather" });
  expect(field("Agents know it as").value).toBe("get_forecast");
});

test("an input in the address can be added from there", async () => {
  const made = await open(null);
  type(field("Address"), "https://api.example/{city}");
  await press("Add city as an input");
  const city = row("What it needs", "city");
  expect(document.activeElement).toBe(field("Name", city));
  expect(city.textContent).toContain("Goes in the address");
  expect(within(city).queryByLabelText("Goes")).toBeNull();
  expect(screen.queryByRole("button", { name: "Add city as an input" })).toBeNull();
  await sends(made, { address: "https://api.example/{city}", inputs: [fresh("city")] });
});

test("where other inputs go depends on the method, and can be chosen", async () => {
  const made = await open();
  const days = () => row("What it needs", "days");
  expect(days().textContent).toContain("Goes after the ?");
  await userEvent.selectOptions(field("Method"), "POST");
  const goes = () => field("Goes", days()) as unknown as HTMLSelectElement;
  expect(goes().selectedOptions[0]!.textContent).toBe("in the message sent");
  await userEvent.selectOptions(goes(), "after the ?");
  type(field("Name at the service", days()), "day_count");
  await sends(made, { method: "POST", inputs: [VALUES.inputs[0], { ...VALUES.inputs[1], to: "query", sent_as: "day_count" }] });
  await userEvent.selectOptions(goes(), "in the message sent");
  type(field("Name at the service", days()), "");
  await sends(made, { method: "POST" });
});

test("a place that the method doesn't have can be corrected", async () => {
  const made = await open({ ...VALUES, inputs: [input("days", { to: "body" })] });
  await userEvent.selectOptions(field("Goes", row("What it needs", "days")), "after the ?");
  await sends(made, { inputs: [input("days")] });
});

test("what comes after the ? in a pasted address is moved, and a key is not kept", async () => {
  const made = await open(null);
  await paste(field("Address"), "https://x.example/{id}?units=metric&key=hush-hush&q={words}");
  expect(field("Address").value).toBe("https://x.example/{id}");
  expect(field("Name", row("Always send", "units")).value).toBe("units");
  expect(field("Value", row("Always send", "units")).value).toBe("metric");
  const key = row("Key", "key 1");
  expect(field("Its name there", key).value).toBe("key");
  expect(field("Variable", key).value).toBe("");
  const said = screen.getByText("The key in this address wasn't kept. Put it in .env, and its variable's name here.");
  expect(said.closest("[role=status]")).toBeTruthy();
  await sends(made, {
    address: "https://x.example/{id}", always: [{ place: "query", name: "units", value: "metric" }],
    keys: [{ variable: "", place: "query", name: "key", before: "" }], inputs: [fresh("words", { to: "query", sent_as: "q" })],
  });
  expect(everything(made)).not.toContain("hush");
});

test("a key that is typed after the ? isn't sent or kept either", async () => {
  const made = await open(null);
  await userEvent.type(field("Address"), "https://x.example/a?token=hush");
  expect(field("Address").value).toBe("https://x.example/a?token=hush");
  await sends(made, { address: "https://x.example/a" });
  await userEvent.tab();
  expect(field("Address").value).toBe("https://x.example/a");
  await waitFor(() => expect(changes(made).at(-1).keys).toEqual([{ variable: "", place: "query", name: "token", before: "" }]));
  expect(everything(made)).not.toContain("hush");
});

test("always sending something, also numbers in a message", async () => {
  const made = await open({ ...VALUES, always: [] });
  await userEvent.selectOptions(field("Method"), "POST");
  await press("Add something to send");
  const first = () => within(group("Always send")).getAllByRole("group")[0]!;
  expect(document.activeElement).toBe(field("Name", first()));
  type(field("Name", first()), "limit");
  type(field("Value", first()), "5");
  await sends(made, { method: "POST", always: [{ place: "query", name: "limit", value: "5" }] });
  await userEvent.selectOptions(field("Goes", first()), "in the message sent");
  await sends(made, { method: "POST", always: [{ place: "body", name: "limit", value: 5 }] });
  expect(first().textContent).toContain('This is sent as a number. To send it as text, write "5", with the quotes.');
  await userEvent.selectOptions(field("Goes", first()), "as a header");
  await sends(made, { method: "POST", always: [{ place: "header", name: "limit", value: "5" }] });
  await press("Remove limit");
  await sends(made, { method: "POST" });
});

test("a key has the name of a variable", async () => {
  const made = await open({ ...VALUES, keys: [] });
  await press("Add a key");
  const key = () => within(group("Key")).getAllByRole("group")[0]!;
  type(field("Variable", key()), "MY_KEY");
  expect([...document.querySelectorAll(`#${field("Its name there", key()).getAttribute("list")} option`)].map((each) => each.getAttribute("value")))
    .toEqual(["Authorization", "X-Api-Key"]);
  type(field("Its name there", key()), "Authorization");
  expect(field("Text before it", key()).value).toBe("Bearer ");
  await sends(made, { keys: [{ variable: "MY_KEY", place: "header", name: "Authorization", before: "Bearer " }] });
  type(field("Text before it", key()), "");
  await userEvent.selectOptions(field("Goes", key()), "after the ?");
  expect(within(key()).queryByLabelText("Text before it")).toBeNull();
  await sends(made, { keys: [{ variable: "MY_KEY", place: "query", name: "Authorization", before: "" }] });
});

test("a key itself is refused in its field, and isn't sent or kept", async () => {
  const made = await open({ ...VALUES, keys: [] });
  await press("Add a key");
  const variable = () => field("Variable", within(group("Key")).getAllByRole("group")[0]!);
  await paste(variable(), "sk-hush-hush-hush");
  expect(variable().getAttribute("aria-invalid")).toBe("true");
  expect(group("Key").textContent).toContain("Write a variable's name, such as WEATHER_API_KEY, and not the key itself.");
  await sends(made, { keys: [{ variable: "", place: "header", name: "", before: "" }] });
  expect(everything(made)).not.toContain("hush");
  type(variable(), "GOOD_KEY");
  expect(variable().getAttribute("aria-invalid")).toBeNull();
  await sends(made, { keys: [{ variable: "GOOD_KEY", place: "header", name: "", before: "" }] });
});

test("the whole answer or parts of it, going back and forth", async () => {
  const made = await open();
  const radio = (name: string) => within(group("Gives back")).getByRole<HTMLInputElement>("radio", { name });
  expect(radio("Parts of it").checked).toBe(true);
  await userEvent.click(radio("The whole answer"));
  await sends(made, { take: null });
  await userEvent.click(radio("Parts of it"));
  await sends(made, {});
  await press("Add a part");
  type(field("Name", row("Gives back", "part 2")), "articles");
  type(field("Where it is in the answer", row("Gives back", "articles")), "data.results");
  await userEvent.selectOptions(field("Take", row("Gives back", "articles")), "parts of each item in a list");
  const inner = () => row("Gives back", "part 1 in articles");
  type(field("Name", inner()), "title");
  type(field("Where it is in an item", row("Gives back", "title in articles")), "headline");
  await sends(made, { take: [VALUES.take[0], { name: "articles", from: "data.results", each: [{ name: "title", from: "headline" }] }] });
  await userEvent.selectOptions(field("Take", row("Gives back", "articles")), "all of it");
  await sends(made, { take: [VALUES.take[0], { name: "articles", from: "data.results", each: null }] });
  await userEvent.selectOptions(field("Take", row("Gives back", "articles")), "parts of each item in a list");
  await sends(made, { take: [VALUES.take[0], { name: "articles", from: "data.results", each: [{ name: "title", from: "headline" }] }] });
  await press("Remove articles");
  await press("Remove temperature");
  expect(radio("The whole answer").checked).toBe(true);
  await sends(made, { take: null });
});

test("asking, the time limit and how a message is sent", async () => {
  const made = await open(null);
  const ask = field("Ask before each use");
  expect(ask.checked).toBe(true);
  await userEvent.click(ask);
  await userEvent.selectOptions(field("Method"), "POST");
  type(field("Time limit, in seconds"), "60");
  await userEvent.selectOptions(field("Send as"), "A form");
  await sends(made, { approval: false, method: "POST", seconds: 60, send: "form" });
  await userEvent.selectOptions(field("Send as"), "JSON");
  await userEvent.selectOptions(field("Method"), "GET");
  await userEvent.click(ask);
  type(field("Time limit, in seconds"), "");
  expect(screen.queryByLabelText("Send as")).toBeNull();
  await waitFor(() => expect(changes(made).at(-1).approval).toBe(true));
});

test("what is important is said above Save", async () => {
  const says = ["Sends WEATHER_API_KEY to api.example.", "It will run without asking, for every agent that uses it."];
  await open(VALUES, { says });
  type(field("What it's called"), "Weather");
  await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Review and save" }).disabled).toBe(false), { timeout: 3000 });
  await press("Review and save");
  const review = screen.getByRole("region", { name: "What will change" });
  const said = within(review).getAllByRole("listitem");
  expect(said.map((each) => each.textContent)).toEqual(says);
  expect(said[1]!.compareDocumentPosition(within(review).getByRole("button", { name: "Save" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("mistakes are at their fields", async () => {
  await open({ ...VALUES, always: [...VALUES.always, { place: "query", name: "b", value: "c" }] }, { blocked: true, problems: [
    mistake("address", "No service."), mistake("inputs.1.kind", "Not this kind."), mistake("inputs.1", "It doesn't fit."), mistake("inputs.1.sent_as", "Not there."),
    mistake("inputs.1.to", "It can't go there."), mistake("always.1.value", "A key."), mistake("always.1", "Not that."), mistake("keys.0.variable", "It isn't set."), mistake("keys.0.before", "No text."),
    mistake("take.0.from", "Not a place."), mistake("take", "Choose."), mistake("approval", "Yes or no."), mistake("seconds", "Too long."), mistake("always.7.name", "Far away."),
  ] });
  await screen.findByText("No service.");
  const days = row("What it needs", "days");
  const wrong = (element: HTMLElement) => [element.getAttribute("aria-invalid"), document.getElementById(element.getAttribute("aria-describedby")!)!.textContent!.trim()];
  expect(wrong(field("Address"))[0]).toBe("true");
  expect(wrong(field("Address"))[1]).toContain("No service.");
  expect(wrong(field("Kind", days))).toEqual(["true", "Not this kind."]);
  expect(wrong(field("Name", days))).toEqual(["true", "It doesn't fit."]);
  expect(wrong(field("Name at the service", days))[1]).toContain("Not there.");
  expect(days.textContent).toContain("It can't go there.");
  expect(wrong(field("Name", row("What it needs", "city")))[0]).toBeNull();
  expect(wrong(field("Value", row("Always send", "b")))).toEqual(["true", "A key."]);
  expect(wrong(field("Name", row("Always send", "b")))).toEqual(["true", "Not that."]);
  expect(wrong(field("Variable", row("Key", "WEATHER_API_KEY")))).toEqual(["true", "It isn't set."]);
  expect(wrong(field("Text before it", row("Key", "WEATHER_API_KEY")))[1]).toContain("No text.");
  expect(wrong(field("Where it is in the answer", row("Gives back", "temperature")))).toEqual(["true", "Not a place."]);
  expect(group("Gives back").textContent).toContain("Choose.");
  expect(wrong(field("Ask before each use"))[1]).toContain("Yes or no.");
  expect(wrong(field("Time limit, in seconds"))[1]).toContain("Too long.");
  expect(field("Time limit, in seconds").closest("details")!.open).toBe(true);
  expect(group("Always send").textContent).toContain("Far away.");
  for (const message of ["No service.", "It doesn't fit.", "It can't go there.", "A key.", "Not a place.", "Choose.", "Far away."]) {
    expect(screen.getAllByText(message)).toHaveLength(1);
  }
});

test("what has to be changed in the file says so", async () => {
  const why = "This has to be changed in the file.";
  await open({ ...VALUES, always: [], take: [], keys: [], inputs: [] }, {}, { locked: { always: why, take: why, keys: why, inputs: why } });
  for (const name of ["Always send", "Gives back", "Key", "What it needs"]) {
    expect(group(name).textContent).toContain(why);
    expect(within(group(name)).queryAllByRole("button")).toEqual([]);
    expect(within(group(name)).queryAllByRole("radio")).toEqual([]);
  }
});
