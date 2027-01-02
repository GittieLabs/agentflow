/** Making and changing domains, and where messages go. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { rebaseList, rebaseRules } from "./rules";
import { named, serve } from "./testing";

const FILE = "context/domains/support.domain.md";
const member = (kind: string, name: string) => ({ kind, name });
const rule = (words: string[], goes_to: string, was: number | null = null, written: string | null = null) => ({ was, words, goes_to, written });
const target = (name: string, description = "") => ({ ...named(name), description, variables: [], graph: [{ id: name }], problems: [] });
const domain = (name: string, members: object[], more = {}) => ({
  name, description: `About ${name}`, address: name, file: `context/domains/${name}.domain.md`, same_name: [], problems: [], members, otherwise: null, git: null, ...more });
const STYLE = { name: "shared/style.context.md", label: "style", used_by: [], editable: true, file: "context/shared/style.context.md" };
const PROJECT = {
  name: "Shop", problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, deleted: [], tools: [], servers: [], texts: [STYLE],
  agents: [target("refund", "Gives money back"), target("answer")],
  workflows: [{ ...target("repair", "Mends things"), ...named("repair", "workflows") }],
  domains: [domain("sales", [member("agent", "answer")]), domain("support", [member("agent", "refund"), member("workflow", "repair")], { git: { state: "changed", commit: "a1b2c3d", committed_at: null } })],
  asking: { problems: [], otherwise: member("agent", "answer"), has_router: true, git: null },
};
const CHOICES = {
  providers: [], models: { google: ["gemini-x"] }, tools: [], texts: [STYLE], defaults: { provider: "google", model: "gemini-x" }, agents: ["answer", "refund"],
  handlers: [], results: {}, workflows: ["repair"], domains: ["sales", "support"],
};
const DOMAIN = {
  kind: "domain", name: "support", file: FILE, hash: "h", others: { routerTemperature: 0.5 }, problems: [] as object[], locked: {}, unreadable: null, used_by: [], same_name: [],
  values: {
    name: "support", description: "Payments and repairs", members: [member("agent", "refund"), member("workflow", "repair")], context_files: ["shared/style.context.md"],
    rules: [rule(["refund", "money back"], "refund", 0), rule(["broken"], "repair", 1), rule([], "refund", 2, "channel == 'voice'")], fallback: "answer", body: "Be quick." },
};
const ROUTER = {
  ...DOMAIN, kind: "router", name: "router", file: "context/router.prompt.md", others: {}, values: { rules: [rule(["price"], "sales", 0)], fallback: "answer", ask_a_model: true, body: "" } };
const NEW = { ...DOMAIN, name: "", file: null, hash: null, others: {}, values: {} };

const open = (at: string, opened: object = DOMAIN, { project = {}, preview = {}, answers = {} }: { project?: object; preview?: object; answers?: Parameters<typeof serve>[0] } = {}) => {
  history.replaceState(null, "", `/${at}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/edit/choices": { body: CHOICES }, "GET /api/config/domain/support": { body: DOMAIN }, "POST /api/edit/open": { body: opened },
    "POST /api/edit/preview": { body: { name: "support", files: [{ file: FILE, was: null, lines: [] }], problems: [], blocked: false, tries: [], asks: true, ...preview } },
    ...answers,
  });
  return { made, ...render(<App />) };
};
type Made = ReturnType<typeof serve>;
const sent = (made: Made, wanted: string) => made.filter(([, path]) => path === wanted).map(([, , body]) => body as any);
const changes = async (made: Made, wanted: object) => waitFor(() => expect(sent(made, "/api/edit/preview").at(-1)?.changes).toEqual(wanted));
const main = () => document.querySelector("main")!;
const group = async (name: string | RegExp) => within((await within(main()).findAllByRole("group", { name })).find(({ tagName }) => tagName === "FIELDSET")!); // Lists have groups too
const rules = () => within(screen.getByRole("list", { name: "Rules" })).getAllByRole("listitem");
const options = (select: HTMLElement) => [...select.querySelectorAll("option")].map(({ textContent }) => textContent);
const press = async (name: string | RegExp) => userEvent.click(await screen.findByRole("button", { name }));
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

// ── A domain ─────────────────────────────────────────────────────────────────

test("making a domain", async () => {
  const { made } = open("#/new/domain", NEW);
  await screen.findByLabelText("What is it for?");
  expect(screen.getByRole("heading", { name: "New domain" })).toBeTruthy();
  await userEvent.type(screen.getByLabelText("Name"), "support");
  await userEvent.type(screen.getByLabelText("What is it for?"), "Payments");
  const agents = await group("Agents");
  expect(agents.getAllByRole("listitem").map(({ textContent }) => textContent)).toEqual(["answerNo description", "refundGives money back"]);
  await userEvent.click(agents.getByRole("checkbox", { name: "refund" }));
  await userEvent.click((await group("Workflows")).getByRole("checkbox", { name: "repair" }));
  await userEvent.click((await group("Shared text")).getByRole("checkbox", { name: "style" }));
  const nobody = screen.getByLabelText("If nothing fits");
  expect(options(nobody)[0]).toMatch(/^Nobody/);
  await userEvent.selectOptions(nobody, "answer");
  await changes(made, {
    name: "support", description: "Payments", members: [member("agent", "refund"), member("workflow", "repair")],
    context_files: ["shared/style.context.md"], fallback: "answer" });
  await userEvent.selectOptions(nobody, "");
  await waitFor(() => expect(sent(made, "/api/edit/preview").at(-1).changes).not.toHaveProperty("fallback"));
});

test("members keep their order, and those that are missing can be taken out", async () => {
  const values = { ...DOMAIN.values, members: [member("agent", "gone"), member("agent", "refund")] };
  const { made } = open("#/edit/domain/support", { ...DOMAIN, values });
  await screen.findByRole("list", { name: "Rules" });
  const agents = await group("Agents");
  expect(agents.getAllByRole("listitem").map(({ textContent }) => textContent)).toContain("goneThis doesn't exist.");
  await userEvent.click(agents.getByRole("checkbox", { name: "answer" }));
  await changes(made, { members: [member("agent", "gone"), member("agent", "refund"), member("agent", "answer")] });
  await userEvent.click(agents.getByRole("checkbox", { name: "gone" }));
  await changes(made, { members: [member("agent", "refund"), member("agent", "answer")] });
});

test("where messages go has rules to domains, and can ask a model", async () => {
  const { made } = open("#/edit/router/router", ROUTER);
  await screen.findByRole("list", { name: "Rules" });
  expect(screen.getByRole("heading", { name: "Where messages go" })).toBeTruthy();
  expect(screen.queryByLabelText("Name")).toBeNull();
  const [first] = rules();
  expect(options(within(first!).getByLabelText("goes to"))).toEqual(["sales", "support"]);
  expect((within(first!).getByLabelText("If the message contains") as HTMLInputElement).value).toBe("price");
  expect(screen.getByLabelText("Instructions for the model")).toBeTruthy();
  await userEvent.click(screen.getByRole("checkbox", { name: "If no rule fits, ask a model" }));
  await changes(made, { ask_a_model: false });
  expect(screen.queryByLabelText("Model that chooses")).toBeNull();
});

test("where messages go, before its file exists", async () => {
  const { made } = open("#/new/router", { ...NEW, kind: "router" });
  await screen.findByRole("list", { name: "Rules" });
  expect((screen.getByRole("checkbox", { name: "If no rule fits, ask a model" }) as HTMLInputElement).checked).toBe(true);
  await press("Add a rule");
  await userEvent.type(screen.getByLabelText("If the message contains"), "price, offer");
  await userEvent.selectOptions(screen.getByLabelText("goes to"), "sales");
  await changes(made, { rules: [rule(["price", "offer"], "sales")] });
});

// ── Rules ────────────────────────────────────────────────────────────────────

test("a short word also fits longer ones", async () => {
  open("#/edit/domain/support");
  await screen.findByRole("list", { name: "Rules" });
  const words = within(rules()[0]!).getByLabelText("If the message contains");
  expect(rules()[0]!.textContent).not.toContain("This also fits");
  await userEvent.clear(words);
  await userEvent.type(words, "help");
  expect(rules()[0]!.textContent).toContain("This also fits “helpful”. Use longer words if that's too much.");
  await userEvent.clear(words);
  await userEvent.type(words, "big cat, owl");
  expect(rules()[0]!.textContent).toContain("This also fits longer words with “owl” in them.");
});

test("a rule that the form can't show is kept, moved and removed", async () => {
  const { made } = open("#/edit/domain/support");
  await screen.findByRole("list", { name: "Rules" });
  const last = within(rules()[2]!);
  expect(rules()[2]!.textContent).toContain("channel == 'voice'");
  expect(rules()[2]!.textContent).toContain("This rule was written by hand.");
  expect(last.queryByRole("textbox")).toBeNull();
  await userEvent.click(last.getByRole("button", { name: "Move rule 3 up" }));
  await changes(made, { rules: [DOMAIN.values.rules[0], DOMAIN.values.rules[2], DOMAIN.values.rules[1]] });
  await press("Remove rule 2");
  await changes(made, { rules: [DOMAIN.values.rules[0], DOMAIN.values.rules[1]] });
});

test("words with a comma in them aren't taken apart", async () => {
  open("#/edit/domain/support", { ...DOMAIN, values: { ...DOMAIN.values, rules: [rule(["well, no"], "refund", 0)] } });
  await screen.findByRole("list", { name: "Rules" });
  expect(rules()[0]!.textContent).toContain("well, no");
  expect(within(rules()[0]!).queryByRole("textbox")).toBeNull();
});

test("rules with the keyboard only", async () => {
  const { made } = open("#/edit/domain/support", { ...DOMAIN, values: { ...DOMAIN.values, rules: [] } });
  const add = await screen.findByRole("button", { name: "Add a rule" });
  add.focus();
  await userEvent.keyboard("{Enter}");
  expect(document.activeElement).toBe(screen.getByLabelText("If the message contains"));
  await userEvent.keyboard("refund");
  screen.getByRole("button", { name: "Add a rule" }).focus();
  await userEvent.keyboard("{Enter}");
  expect(document.activeElement).toBe(screen.getAllByLabelText("If the message contains")[1]);
  await userEvent.keyboard("broken");
  screen.getByRole("button", { name: "Move rule 2 up" }).focus();
  await userEvent.keyboard("{Enter}");
  await changes(made, { rules: [rule(["broken"], ""), rule(["refund"], "")] });
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Move rule 1 down" })); // It can't go further up
  expect(main().textContent).toContain("“broken” is now rule 1.");
  screen.getByRole("button", { name: "Remove rule 1" }).focus();
  await userEvent.keyboard("{Enter}");
  await changes(made, { rules: [rule(["refund"], "")] });
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Remove rule 1" }));
  expect(main().textContent).toContain("The rule for “broken” is removed.");
  await userEvent.keyboard("{Enter}");
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add a rule" }));
});

test("mistakes are beside their rule", async () => {
  const problem = (setting: string, message: string, severity = "error") => ({ severity, message, file: FILE, setting, fix: null });
  open("#/edit/domain/support", DOMAIN, { preview: { blocked: true, problems: [
    problem("rules.1.words", "“A” is here twice."), problem("rules.1.goes_to", "Choose where it goes."), problem("rules.2", "It is skipped.", "warning"),
    problem("members", "This is chosen twice."), problem("rules", "They are odd.")] } });
  await screen.findByText("“A” is here twice.");
  expect(rules()[1]!.textContent).toContain("“A” is here twice.");
  expect(rules()[1]!.textContent).toContain("Choose where it goes.");
  expect(rules()[2]!.textContent).toContain("It is skipped.");
  expect(rules()[0]!.textContent).not.toContain("is here twice");
  expect(within(rules()[1]!).getByLabelText("If the message contains").getAttribute("aria-invalid")).toBe("true");
  for (const words of ["“A” is here twice.", "This is chosen twice.", "They are odd.", "It is skipped."]) expect(screen.getAllByText(words)).toHaveLength(1);
  expect(screen.queryByRole("list", { name: "Problems" })).toBeNull();
});

test("rules that can't be read are left for the file", async () => {
  open("#/edit/domain/support", { ...DOMAIN, values: { ...DOMAIN.values, rules: [] }, locked: { rules: "This can only be changed in the file." } });
  await screen.findByText("This can only be changed in the file.");
  expect(screen.queryByRole("button", { name: "Add a rule" })).toBeNull();
});

test("what was typed is there after loading the page again", async () => {
  const { unmount } = open("#/edit/domain/support");
  await screen.findByRole("list", { name: "Rules" });
  await userEvent.type(within(rules()[1]!).getByLabelText("If the message contains"), ", late");
  unmount();
  open("#/edit/domain/support");
  await screen.findByRole("list", { name: "Rules" });
  expect((within(rules()[1]!).getByLabelText("If the message contains") as HTMLInputElement).value).toBe("broken, late");
});

test("changes to rules are moved to a newer file", async () => {
  let hash = "h";
  let now: object = DOMAIN;
  const { made } = open("#/edit/domain/support", DOMAIN, { answers: {
    "POST /api/edit/open": () => ({ body: now }),
    "POST /api/edit/preview": ({ hash: sentHash }) => (sentHash === hash ? { body: { name: "support", files: [], problems: [], blocked: false, tries: [] } } : { status: 409, body: { message: "Changed" } }),
  } });
  await screen.findByRole("list", { name: "Rules" });
  hash = "h2"; // Someone else put a rule before the others
  now = { ...DOMAIN, hash, values: { ...DOMAIN.values, rules: [rule(["late"], "repair", 0), ...DOMAIN.values.rules.map((each) => ({ ...each, was: each.was! + 1 }))] } };
  await userEvent.type(within(rules()[1]!).getByLabelText("If the message contains"), ", torn");
  await press("Apply my changes to the new version");
  await changes(made, { rules: [rule(["late"], "repair", 0), rule(["refund", "money back"], "refund", 1), rule(["broken", "torn"], "repair", 2), rule([], "refund", 3, "channel == 'voice'")] });
});

test("what someone else put in a domain stays when changes are moved", async () => {
  let hash = "h";
  let now: object = DOMAIN;
  const { made } = open("#/edit/domain/support", DOMAIN, { answers: {
    "POST /api/edit/open": () => ({ body: now }),
    "POST /api/edit/preview": ({ hash: sentHash }) => (sentHash === hash ? { body: { name: "support", files: [], problems: [], blocked: false, tries: [] } } : { status: 409, body: { message: "Changed" } }),
  } });
  await screen.findByRole("list", { name: "Rules" });
  hash = "h2";
  now = { ...DOMAIN, hash, values: { ...DOMAIN.values, members: [member("agent", "refund"), member("workflow", "repair"), member("agent", "plan")] } };
  await userEvent.click(screen.getByRole("checkbox", { name: /^answer/ }));
  await press("Apply my changes to the new version");
  await changes(made, { members: [member("agent", "refund"), member("workflow", "repair"), member("agent", "plan"), member("agent", "answer")] });
});

test("moving a list to a newer file", () => {
  expect(rebaseList(["a", "c"], ["a", "b"], ["a", "b", "d"])).toEqual(["a", "d", "c"]);
  expect(rebaseList(["b", "a"], ["a", "b"], ["a", "b"])).toEqual(["b", "a"]); // Only the order is mine
  expect(rebaseList(["a", "b", "c"], ["a", "b"], ["b", "c"])).toEqual(["b", "c"]); // They took a out, and added c too
  expect(rebaseList(["a"], undefined, ["b"])).toEqual(["b", "a"]);
});

test("where messages go, made by someone else meanwhile", async () => {
  let there = false;
  const { made } = open("#/new/router", NEW, { answers: {
    "POST /api/edit/open": ({ start }) => ((start as any).source === "file" ? { body: { ...ROUTER, hash: "r" } } : there ? { status: 409, body: { message: "Changed" } } : { body: { ...NEW, kind: "router" } }),
    "POST /api/edit/preview": ({ hash, start }) => (!there || (hash === "r" && (start as any).source === "file") ? { body: { name: "router", files: [], problems: [], blocked: false, tries: [] } } : { status: 409, body: { message: "Changed" } }),
  } });
  await userEvent.click(await screen.findByRole("button", { name: "Add a rule" }));
  there = true;
  await userEvent.type(within(rules()[0]!).getByLabelText("If the message contains"), "money");
  await press("Apply my changes to the new version");
  await waitFor(() => expect(rules()).toHaveLength(2));
  const last = sent(made, "/api/edit/preview").at(-1);
  await waitFor(() => expect(sent(made, "/api/edit/preview").at(-1)).toMatchObject({ hash: "r", start: { source: "file", name: "router" } }));
  expect(last).toBeTruthy();
});

test("the address for new, when messages already go somewhere", async () => {
  open("#/new/router", ROUTER, { answers: {
    "POST /api/edit/open": ({ start }) => ((start as any).source === "file" ? { body: { ...ROUTER, hash: "r" } } : { status: 409, body: { message: "Changed" } }) } });
  await waitFor(() => expect(rules()).toHaveLength(1));
  expect((within(rules()[0]!).getByLabelText("If the message contains") as HTMLInputElement).value).toBe("price");
});

test("without domains, where messages go is a form", async () => {
  open("#/agent/answer", DOMAIN, { project: { domains: [], asking: null }, answers: {
    "POST /api/edit/open": { body: { ...DOMAIN, kind: "agent", name: "answer", values: { name: "answer" }, used_by: [{ kind: "router", name: "router", file: "context/router.prompt.md" }] } } } });
  await press("Delete");
  expect((await screen.findByRole("link", { name: "Where messages go" })).getAttribute("href")).toBe("#/edit/router/router");
});

test("moving rules to a newer file", () => {
  const [a, b, c] = [rule(["a"], "x", 0), rule(["b"], "x", 1), rule([], "x", 2, "by hand")];
  const at = (one: object, was: number | null) => ({ ...one, was });
  // Someone else took out the first and last, and mine is in another order with a change
  expect(rebaseRules([at(c, 2), { ...b, words: ["b", "B2"] }, a] as any, [a, b, c], [at(b, 0) as any])).toEqual([{ ...b, was: 0, words: ["b", "B2"] }]);
  expect(rebaseRules([{ ...a, goes_to: "y" }, b], [a, b], [at(b, 0) as any])).toEqual([{ ...a, goes_to: "y", was: null }, at(b, 0)]);
  // What I took out stays out, and what they added last is last
  expect(rebaseRules([b], [a, b], [a, b, rule(["new"], "x", 2)])).toEqual([b, rule(["new"], "x", 2)]);
  // Two that are alike are two
  expect(rebaseRules([a, at(a, 1) as any, rule(["z"], "x")], [a, at(a, 1) as any], [a, at(a, 1) as any])).toEqual([a, at(a, 1), rule(["z"], "x")]);
});

// ── Trying it ────────────────────────────────────────────────────────────────

test("see where a message goes with changes that aren't saved", async () => {
  const where = {
    steps: [{ kind: "domain", name: "support", how: "rule", why: "The message contains “charge”" }, { kind: "agent", name: "refund", how: "model", why: "They want <b>money</b>." }],
    to: member("agent", "refund"), needs: [], tokens: {}, problem: null };
  const { made } = open("#/edit/domain/support", DOMAIN, { answers: { "POST /api/where": { body: where } } });
  await screen.findByRole("list", { name: "Rules" });
  await userEvent.type(screen.getByLabelText("What is it for?"), "!");
  await waitFor(() => expect((screen.getByRole("button", { name: "See where it goes" }) as HTMLButtonElement).disabled).toBe(false));
  expect(screen.queryByRole("button", { name: "Try it" })).toBeNull();
  await press("See where it goes");
  await userEvent.type(screen.getByLabelText("Message"), "A charge");
  await press("Choose");
  const went = await screen.findByRole("list", { name: "Where it goes" });
  expect([...went.children].map(({ textContent }) => textContent)).toEqual([
    "Went to supportThe message contains “charge”", "Then to refundIt said: “They want <b>money</b>.”"]);
  expect(sent(made, "/api/where")[0]).toMatchObject({ message: "A charge", edit: { kind: "domain", changes: { description: "Payments and repairs!" } } });
});

test("why it can't be tried", async () => {
  open("#/edit/domain/support", DOMAIN, { preview: { asks: false } });
  await screen.findByText(/This can't be tried until/);
  expect((screen.getByRole("button", { name: "See where it goes" }) as HTMLButtonElement).disabled).toBe(true);
});

// ── Its page ─────────────────────────────────────────────────────────────────

test("a domain's page", async () => {
  open("#/domain/support");
  await screen.findByText("channel == 'voice'");
  const text = main().textContent;
  for (const words of ["support", "Payments and repairs", "Changed since a1b2c3d", FILE, "Be quick.", "refund or money back", "The project's own model", "If nothing fits"]) expect(text).toContain(words);
  const links = [...within(main()).getByRole("list", { name: "What belongs to it" }).querySelectorAll("a")].map((each) => each.getAttribute("href"));
  expect(links).toEqual(["#/agent/refund", "#/workflow/repair"]);
  expect(within(main()).getByRole("link", { name: "style" }).getAttribute("href")).toBe("#/text/shared%2Fstyle.context.md");
  expect(screen.getByRole("link", { name: "Edit" }).getAttribute("href")).toBe("#/edit/domain/support");
  expect(screen.getByRole("button", { name: "Earlier versions" })).toBeTruthy();
});

test("a domain that isn't there, or has the name of another", async () => {
  const { unmount } = open("#/domain/nothing");
  await screen.findByRole("heading", { name: "There is no domain called “nothing”" });
  unmount();
  open("#/domain/support", DOMAIN, { project: { domains: [{ ...PROJECT.domains[1], same_name: ["context/domains/b.domain.md"] }] } });
  await screen.findByRole("heading", { name: "Two files use this name" });
});

test("an agent's page lists its domains, and where it is the last resort", async () => {
  open("#/agent/answer");
  const users = await screen.findByRole("list", { name: "Used by" });
  expect([...users.querySelectorAll("a")].map((each) => [each.textContent, each.getAttribute("href")])).toEqual([["sales", "#/domain/sales"], ["Where messages go", "#/ask"]]);
});
