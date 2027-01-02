/** Asking the project on the page. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { FakeEventSource, named, serve } from "./testing";

const member = (kind: string, name: string) => ({ kind, name });
const graph = [{ id: "a", agent: "refund", handler: null, repeats: false, next: [] }];
const target = (name: string, variables: string[] = [], kind: "agents" | "workflows" = "agents") => ({ ...named(name, kind), description: `Does ${name}`, variables, graph, problems: [] });
const domain = (name: string, members: object[]) => ({
  name, description: `About ${name}`, address: name, file: `context/domains/${name}.domain.md`, same_name: [], problems: [], members, otherwise: null, git: null });
const PROJECT = {
  name: "Shop", problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, deleted: [], tools: [], servers: [], texts: [],
  agents: [target("refund"), target("answer"), target("quote", ["currency"])], workflows: [target("repair", [], "workflows")],
  domains: [domain("sales", [member("agent", "quote")]), domain("support", [member("agent", "refund"), member("workflow", "repair")])],
  asking: { problems: [] as object[], otherwise: member("agent", "answer"), has_router: true, file: "context/router.prompt.md", git: null },
};
const ASKED = [{ kind: "domain", name: "support", how: "rule", why: "The message contains “charge”" }, { kind: "agent", name: "refund", how: "model", why: "They want <b>money</b>." }];
const WHERE = { steps: ASKED, to: member("agent", "refund"), needs: [] as string[], tokens: {}, problem: null as string | null };
const RUN = {
  id: "1", kind: "agent", target: "refund", message: "A charge", variables: {}, status: "completed", started_at: "2027-01-01T00:00:00Z", updated_at: "", finished_at: "2027-01-01T00:00:10Z",
  tokens: {}, answer: "Sorry!", error: null as string | null, graph, asked: ASKED as object[] | null, needs: [] as string[],
  steps: { a: { status: "completed", input: "", output: "Sorry!", error: null, iterations: 0, tokens: {} } } as object,
};
const open = async (at = "#/ask", project: object = {}, answers: Parameters<typeof serve>[0] = {}) => {
  history.replaceState(null, "", `/${at}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/where": { body: WHERE }, "POST /api/runs": { status: 201, body: { id: "1" } }, ...answers });
  render(<App />);
  await screen.findByRole("navigation");
  return made;
};
const watch = async (run: object = {}) => {
  await open("#/run/1");
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  const send = (run: object) => act(() => FakeEventSource.open[0]!.send("state", { run: { ...RUN, ...run }, approvals: [], mine: true }));
  send(run);
  return send;
};
const sent = (made: ReturnType<typeof serve>, wanted: string) => made.filter(([method, path]) => `${method} ${path}` === wanted).map(([, , body]) => body as any);
const main = () => within(document.querySelector("main")!);
const press = async (name: string | RegExp) => userEvent.click(await main().findByRole("button", { name }));
const type = async (words: string) => userEvent.type(await screen.findByLabelText("Message"), words);
const went = async (name: string) => [...(await main().findByRole("list", { name })).children].map(({ textContent }) => textContent);
const PATH = ["Went to supportThe message contains “charge”", "Then to refundIt said: “They want <b>money</b>.”"];
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

test("asking starts one run, even when pressed twice", async () => {
  const made = await open();
  await type("A charge");
  const button = main().getByRole("button", { name: "Ask" });
  await Promise.all([userEvent.click(button), userEvent.click(button)]);
  await waitFor(() => expect(location.hash).toBe("#/run/1"));
  expect(sent(made, "POST /api/runs")).toEqual([{ kind: "ask", message: "A charge", variables: {} }]);
});

test("a run that couldn't start says why", async () => {
  await open("#/ask", {}, { "POST /api/runs": { status: 409, body: { message: "10 runs are already going." } } });
  await type("x");
  await press("Ask");
  await main().findByText("10 runs are already going.");
  expect((main().getByRole("button", { name: "Ask" }) as HTMLButtonElement).disabled).toBe(false);
});

test("seeing where it goes, in words, in the diagram and in the list", async () => {
  const made = await open();
  await type("A charge");
  await press("See where it goes");
  expect(await went("Where it goes")).toEqual(PATH);
  expect(sent(made, "POST /api/where")).toEqual([{ message: "A charge" }]);
  expect(sent(made, "POST /api/runs")).toEqual([]);
  const box = (name: string) => main().getByRole("button", { name: new RegExp(`^${name}`) }).textContent;
  expect(box("refund")).toBe("refundChosenAgent");
  expect(box("sales")).toBe("salesNot chosenDomain");
  const list = main().getByRole("list", { name: "Places" });
  expect(within(list).getByRole("link", { name: "refund" }).closest("li")!.textContent).toContain("Chosen");
  expect(list.textContent).toContain("Does repair");
});

test("a second try replaces the first, and an older answer is marked", async () => {
  await open("#/ask", {}, { "POST /api/where": ({ message }) => ({ body: message === "A charge" ? WHERE : { ...WHERE, steps: [{ kind: "agent", name: "answer", how: "nothing fits", why: "" }], to: member("agent", "answer") } }) });
  await type("A charge");
  await press("See where it goes");
  await went("Where it goes");
  await type("s");
  await main().findByText(/before you changed it/);
  await press("See where it goes");
  await waitFor(async () => expect(await went("Where it goes")).toEqual(["Went to answerNothing else fitted."]));
  expect(main().queryByText(/before you changed it/)).toBeNull();
});

test("pressing a box opens its page", async () => {
  await open();
  fireEvent.click(await main().findByRole("button", { name: /^refund/ })); // Without styles, the diagram seems to ignore the pointer
  expect(location.hash).toBe("#/agent/refund");
});

test("values that it lacks, and nobody", async () => {
  await open("#/ask", {}, { "POST /api/where": ({ message }) => ({ body: message === "a" ? { ...WHERE, needs: ["currency"] } : { ...WHERE, steps: [], to: null, problem: "The model couldn't be asked: no" } }) });
  await type("a");
  await press("See where it goes");
  await main().findByText("To run, it also needs currency.");
  await type("b");
  await press("See where it goes");
  await main().findByText("The model couldn't be asked: no");
});

test("what stops it is said, with where to correct it", async () => {
  const problem = (severity: string, message: string, file: string) => ({ severity, message, file, setting: null, fix: null });
  await open("#/ask", { asking: { ...PROJECT.asking, problems: [
    problem("error", "This domain has nothing in it.", "context/domains/sales.domain.md"), problem("warning", "No description.", "context/router.prompt.md")] } });
  await main().findByText("This domain has nothing in it.");
  expect(main().queryByRole("button", { name: "Ask" })).toBeNull();
  expect(main().queryByRole("button", { name: "See where it goes" })).toBeNull();
  expect(main().getByRole("link", { name: "Edit sales" }).getAttribute("href")).toBe("#/edit/domain/sales");
  expect(main().getByText("No description.")).toBeTruthy();
});

test("without a domain it says how to make one", async () => {
  await open("#/ask", { domains: [], asking: null });
  await main().findByText(/no domains yet/i);
  expect(main().getByRole("link", { name: "New domain" }).getAttribute("href")).toBe("#/new/domain");
});

test("changing where messages go", async () => {
  await open();
  expect((await main().findByRole("link", { name: "Edit" })).getAttribute("href")).toBe("#/edit/router/router");
  expect(main().getByRole("button", { name: "Earlier versions" })).toBeTruthy();
});

test("before there is anything that says where messages go", async () => {
  await open("#/ask", { asking: { ...PROJECT.asking, otherwise: null, has_router: false } });
  expect((await main().findByRole("link", { name: "Set where messages go" })).getAttribute("href")).toBe("#/new/router");
  expect(main().queryByRole("button", { name: "Earlier versions" })).toBeNull();
});

// ── Runs ─────────────────────────────────────────────────────────────────────

test("a run that is choosing, and then runs", async () => {
  const send = await watch({ kind: "ask", target: "", status: "running", finished_at: null, answer: "", graph: [], steps: {}, asked: [] });
  await main().findByRole("heading", { name: "Ask" });
  main().getByText("Choosing…");
  main().getByText("A charge");
  expect(main().queryByRole("list", { name: "Steps" })).toBeNull();
  send({ kind: "ask", target: "", status: "running", finished_at: null, answer: "", graph: [], steps: {}, asked: [ASKED[0]] });
  expect(await went("How it was chosen")).toEqual([PATH[0]]);
  main().getByText("Choosing…");
  send({});
  await main().findByRole("heading", { name: "refund" });
  expect(await went("How it was chosen")).toEqual(PATH);
  expect(main().queryByText("Choosing…")).toBeNull();
  expect(document.querySelector("main b")).toBeNull();
});

test("running it again asks again", async () => {
  await watch();
  await press("Run again");
  expect(location.hash).toBe("#/ask");
  expect(((await screen.findByLabelText("Message")) as HTMLTextAreaElement).value).toBe("A charge");
});

test("a run that found nobody can be asked again", async () => {
  await watch({ kind: "ask", target: "", status: "failed", error: "Nothing here answers this message.", answer: "", graph: [], steps: {}, asked: [{ kind: null, name: null, how: "nothing fits", why: "" }] });
  await main().findByText("Nothing here answers this message.");
  await press("Run again");
  expect(location.hash).toBe("#/ask");
});

test("values that were missing are filled in where the message was asked, so its domain's text still applies", async () => {
  await watch({ target: "quote", status: "failed", error: "To run 'quote', fill in: currency.", needs: ["currency"], answer: "", steps: {}, graph: [] });
  await press("Fill these in");
  expect(location.hash).toBe("#/ask");
  expect(((await screen.findByLabelText("Message")) as HTMLTextAreaElement).value).toBe("A charge");
  expect((screen.getByLabelText("currency") as HTMLInputElement).value).toBe("");
});

test("values go along with a message", async () => {
  const made = await open("#/ask", {}, { "POST /api/where": { body: { ...WHERE, needs: ["currency"] } } });
  await type("A charge");
  expect(screen.queryByLabelText("currency")).toBeNull();
  await press("See where it goes");
  await userEvent.type(await screen.findByLabelText("currency"), "euros");
  await press("Ask");
  await waitFor(() => expect(sent(made, "POST /api/runs")).toEqual([{ kind: "ask", message: "A charge", variables: { currency: "euros" } }]));
});

test("asking again keeps the values", async () => {
  await watch({ variables: { currency: "euros" } });
  await press("Run again");
  expect(((await screen.findByLabelText("currency")) as HTMLInputElement).value).toBe("euros");
});
