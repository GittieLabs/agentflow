import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { GitState } from "./GitState";
import { named, serve } from "./testing";

const AT = "2026-12-14T12:00:00+00:00";
const git = (state: string, commit: string | null = "a1b2c3d") => ({ state, commit, committed_at: commit && AT }) as never;
const agent = (name: string, changes: object = {}) => ({
  ...named(name), description: "", variables: [], problems: [] as object[], graph: [{ id: name, agent: name, handler: null, repeats: false, next: [] }], ...changes,
});
const PROBLEM = { severity: "error", message: "The agent 'writer' is also defined elsewhere.", file: null, setting: "name", fix: null };
const [ONE, TWO, THREE] = ["context/agents/one.prompt.md", "context/agents/two.prompt.md", "context/agents/three.prompt.md"] as const;
const shared = (file: string, others: string[]) => agent("writer", { address: file, file, same_name: others, problems: [PROBLEM] });
const PAIR = [shared(ONE, [TWO]), shared(TWO, [ONE])];
const PROJECT = {
  name: "Helper", problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, deleted: [], texts: [],
  workflows: [{ ...agent("writer"), ...named("article", "workflows") }], agents: PAIR as object[],
};
const OPENED = {
  kind: "agent", name: "writer", file: TWO, hash: "h1", others: {}, problems: [], locked: {}, unreadable: null,
  values: { name: "writer", body: "Hi" }, used_by: [{ kind: "workflow", name: "article", file: "a.md" }], same_name: [ONE],
};
const config = (file: string) => ({ body: {
  name: "writer", description: "", file, instructions: "Hi", provider: "google", model: "g", model_from: null, tools: [], context: [],
  settings: {}, chosen: [] } });
const at = (page: string, name: string) => `#/${page}/${encodeURIComponent(name)}`;
const open = (address: string, project = {}, answers: Parameters<typeof serve>[0] = {}) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/edit/open": { body: OPENED }, "POST /api/edit/delete": { status: 204 },
    "GET /api/edit/choices": { body: { providers: [], models: {}, tools: [], texts: [], defaults: {}, agents: [], handlers: [] } },
    ...Object.fromEntries([ONE, TWO, "writer"].map((each) => [`GET /api/config/agent/${encodeURIComponent(each)}`, config(each)])),
    ...answers,
  });
  render(<App />);
  return made;
};
const main = () => within(screen.getByRole("main"));

afterEach(() => sessionStorage.clear());

test.each([
  [git("committed"), "Committed in a1b2c3d, Dec 14, 2026."], [git("committed", null), "Committed."],
  [git("changed"), "Changed since a1b2c3d, Dec 14, 2026."], [git("changed", null), "Changed since it was committed."],
  [git("new", null), "Not in Git yet."], [git("ignored", null), "Git ignores this file."], [null, ""], [undefined, ""],
])("where a file stands: %j", (state, said) => {
  const { container } = render(<GitState git={state} />);
  expect(container.textContent).toBe(said);
});

test("an agent's page says where its file stands", async () => {
  open("#/agent/writer", { agents: [agent("writer", { git: git("changed") })] });
  expect((await screen.findByText(/This comes from/)).textContent).toBe("This comes from writer. Changed since a1b2c3d, Dec 14, 2026.");
});

test("shared text says where it is too", async () => {
  const text = { name: "shared/style.context.md", label: "style", used_by: [], editable: true, file: "context/shared/style.context.md", git: git("new", null) };
  open(at("text", text.name), { texts: [text] }, { "POST /api/edit/open": { body: { ...OPENED, kind: "text", values: { body: "Be brief" } } } });
  expect((await screen.findByText(/This comes from/)).textContent).toBe("This comes from context/shared/style.context.md. Not in Git yet.");
});

test("one of two with the same name says so, and links to the other", async () => {
  const made = open(at("agent", TWO));
  const notice = await screen.findByRole("region", { name: "Two files use this name" });
  expect(notice.textContent).toContain(`Neither can run until one is renamed or deleted. The other is ${ONE}.`);
  expect(within(notice).getByRole("link", { name: ONE }).getAttribute("href")).toBe(at("agent", ONE));
  expect(within(notice).getByRole("link", { name: "Rename this one" }).getAttribute("href")).toBe(at("edit/agent", TWO));
  expect(main().getByRole("link", { name: "Edit" }).getAttribute("href")).toBe(at("edit/agent", TWO));
  await waitFor(() => expect(made.map(([, path]) => path)).toContain(`/api/config/agent/${encodeURIComponent(TWO)}`));
});

test("three with the same name", async () => {
  open(at("agent", TWO), { agents: [shared(ONE, [TWO, THREE]), shared(TWO, [ONE, THREE]), shared(THREE, [ONE, TWO])] });
  const notice = await screen.findByRole("region", { name: "3 files use this name" });
  expect(notice.textContent).toContain(`None can run until each has its own name. The others are ${ONE} and ${THREE}.`);
});

test("with editing off, the files are named without the buttons", async () => {
  open(at("agent", TWO), { editing: "read-only" });
  const notice = await screen.findByRole("region", { name: "Two files use this name" });
  expect(within(notice).getAllByRole("link")).toHaveLength(1);
  expect(within(notice).queryByRole("button")).toBeNull();
});

test("deleting one says what will be used instead, and then shows the other", async () => {
  const made = open(at("agent", TWO));
  await userEvent.click(await screen.findByRole("button", { name: "Delete this one" }));
  expect(await screen.findByText(`article will then use the one in ${ONE}.`)).toBeTruthy();
  expect(screen.queryByText(/can't be deleted/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Delete writer" }));
  await waitFor(() => expect(location.hash).toBe("#/agent/writer"));
  expect(made.find(([, path]) => path === "/api/edit/delete")![2]).toEqual({ kind: "agent", name: TWO, hash: "h1" });
});

test("deleting one of three says that the name is still shared", async () => {
  open(at("agent", TWO), { agents: [shared(ONE, [TWO, THREE]), shared(TWO, [ONE, THREE]), shared(THREE, [ONE, TWO])] },
    { "POST /api/edit/open": { body: { ...OPENED, same_name: [ONE, THREE] } } });
  await userEvent.click(await screen.findByRole("button", { name: "Delete this one" }));
  expect(await screen.findByText("2 files will still use this name, so article can't run.")).toBeTruthy();
});

test("renaming one starts at its name, and saving other changes stays with it", async () => {
  const preview = (name: string) => ({ body: { name, files: [{ file: TWO, was: null, lines: [] }], problems: [], blocked: false, tries: [] } });
  let name = "writer";
  open(at("edit/agent", TWO), {}, {
    "POST /api/edit/preview": () => preview(name), "POST /api/edit/save": () => ({ body: { name } }),
  });
  const box = await screen.findByRole<HTMLInputElement>("textbox", { name: "Name" });
  expect(screen.getByRole("heading", { name: "Edit writer" })).toBeTruthy();
  expect(document.activeElement).toBe(box);
  expect([box.selectionStart, box.selectionEnd]).toEqual([0, 6]);
  const save = async () => {
    await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Review and save" }).disabled).toBe(false));
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
  };
  await userEvent.type(screen.getByRole("textbox", { name: "Description" }), "x");
  await save();
  await waitFor(() => expect(location.hash).toBe(at("agent", TWO)));
  name = "author";
  location.hash = at("edit/agent", TWO);
  await userEvent.type(await screen.findByRole("textbox", { name: "Name" }), "author");
  await save();
  await waitFor(() => expect(location.hash).toBe("#/agent/author"));
});

test("an old link to a name that two files share shows one of them, and a file's link works once it's the only one", async () => {
  open("#/agent/writer");
  expect(await screen.findByRole("region", { name: "Two files use this name" })).toBeTruthy();
});

test("a file's link works once its name is its own", async () => {
  open(at("agent", TWO), { agents: [agent("writer", { file: TWO })] }, { "POST /api/runs": { body: { id: "r1" } } });
  expect(await screen.findByRole("heading", { name: "writer", level: 2 })).toBeTruthy();
  expect(main().getByRole("link", { name: "Edit" }).getAttribute("href")).toBe("#/edit/agent/writer");
});
