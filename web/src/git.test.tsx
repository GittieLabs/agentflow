import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { GitState } from "./GitState";
import { FakeEventSource, named, serve } from "./testing";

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
  settings: {}, chosen: [], results: [] } });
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

test.each([
  ["settled", at("edit/agent", TWO), PAIR, "#/agent/writer", [agent("writer", { file: TWO })]],
  ["shared", "#/edit/agent/writer", [agent("writer", { file: TWO })], at("agent", TWO), PAIR],
])("unsaved changes are still there once the name is %s", async (_, edit, before, page, after) => {
  open(edit, { agents: before });
  await userEvent.type(await screen.findByRole("textbox", { name: "Description" }), "x");
  cleanup();
  open(page, { agents: after });
  await userEvent.click(await screen.findByRole("link", { name: "Continue editing" }));
  expect((await screen.findByRole<HTMLInputElement>("textbox", { name: "Description" })).value).toBe("x");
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

// ── What to commit ───────────────────────────────────────────────────────────

const WRITER = agent("writer", { file: ONE, git: git("changed") });
const COMMANDS = [`git add -- ${ONE} tools/new.py`, `git commit -m 'Update 3 files' -- ${ONE} context/agents/old.prompt.md tools/new.py`];
const WAITING = { files: [[ONE, "changed"], ["context/agents/old.prompt.md", "deleted"], ["tools/new.py", "new"]], commands: COMMANDS, merging: false };
const NOTHING = { files: [], commands: [], merging: false };
const sidebar = () => within(screen.getByRole("navigation"));

test("the sidebar says how many files there are to commit", async () => {
  open("", { to_commit: WAITING });
  expect((await screen.findByRole("link", { name: "3 files to commit" })).getAttribute("href")).toBe("#/commit");
});

test.each([[{ to_commit: NOTHING }], [{ to_commit: null }], [{}]])("nothing to say about committing: %j", async (project) => {
  open("", project);
  await screen.findByRole("heading", { name: "Choose what to run" });
  expect(sidebar().queryByText(/commit/)).toBeNull();
});

test("what to commit, with the command to copy", async () => {
  const user = userEvent.setup(); // Also stands in for the clipboard
  open("#/commit", { agents: [WRITER], to_commit: WAITING });
  const files = within(await screen.findByRole("list", { name: "Files" })).getAllByRole("listitem");
  expect(files.map(({ textContent }) => textContent)).toEqual([`${ONE} Changed`, "context/agents/old.prompt.md Deleted", "tools/new.py New"]);
  expect(within(files[0]!).getByRole("link").getAttribute("href")).toBe("#/agent/writer");
  expect(within(files[1]!).queryByRole("link")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Copy" }));
  expect(await screen.findByText("Copied")).toBeTruthy();
  expect(await navigator.clipboard.readText()).toBe(COMMANDS.join("\n"));
});

test("if the browser won't copy, the command is chosen instead", async () => {
  const user = userEvent.setup();
  open("#/commit", { to_commit: WAITING });
  await screen.findByRole("list", { name: "Files" });
  Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
  await user.click(screen.getByRole("button", { name: "Copy" }));
  expect(await screen.findByText(/^It's selected\./)).toBeTruthy();
  expect(String(getSelection())).toBe(COMMANDS.join("\n"));
});

test.each([
  [{ to_commit: { ...WAITING, commands: [], merging: true } }, /Finish the merge in Git first/],
  [{ to_commit: NOTHING }, /Everything is committed/],
  [{ to_commit: null }, /Git has nothing to say/],
  [{ git_missing: "here" }, /Git isn't installed on this computer/],
])("when there is no command: %j", async (project, said) => {
  open("#/commit", project);
  expect(await screen.findByText(said)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Copy" })).toBeNull();
});

test("without Git in the container, the page says which line to add", async () => {
  open("#/commit", { git_missing: "docker" });
  expect((await screen.findByRole("link", { name: "Git isn't installed here" })).getAttribute("href")).toBe("#/commit");
  expect(main().getByText(/^RUN apt-get update/)).toBeTruthy();
});

test.each([["changed", true], ["new", true], ["committed", false], ["ignored", false], [null, false]])(
  "after saving, with a file that is %s", async (state, said) => {
    open("#/edit/agent/writer", { agents: [{ ...WRITER, git: state && git(state) }] }, {
      "POST /api/edit/open": { body: { ...OPENED, file: ONE, same_name: [] } }, "POST /api/edit/save": { body: { name: "writer" } },
      "POST /api/edit/preview": { body: { name: "writer", files: [{ file: ONE, was: null, lines: [] }], problems: [], blocked: false, tries: [] } },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: "Description" }), "x");
    await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Review and save" }).disabled).toBe(false));
    await userEvent.click(screen.getByRole("button", { name: "Review and save" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText(/This comes from/);
    expect(!!screen.queryByText(/Saved\. It isn't committed yet\./)).toBe(said);
    if (!said) return;
    expect(screen.getByRole("link", { name: "See what to commit" }).getAttribute("href")).toBe("#/commit");
    await userEvent.click(sidebar().getByRole("link", { name: "article" }));
    await waitFor(() => expect(screen.queryByText(/isn't committed yet/)).toBeNull());
    await userEvent.click(sidebar().getByRole("link", { name: "writer" }));
    await screen.findByText(/This comes from/);
    expect(screen.queryByText(/isn't committed yet/)).toBeNull();
  });

// ── Versions used ────────────────────────────────────────────────────────────

const used = (file: string, state: string | null, changes: object = {}) => ({
  file, kind: "agent", name: file, maybe: false, state, commit: "a1b2c3d", committed_at: AT, ...changes });
const RUN = {
  id: "1", kind: "agent", target: "writer", message: "tea", variables: {}, status: "completed", started_at: AT, updated_at: AT, finished_at: AT,
  tokens: {}, answer: "", error: null, steps: {}, graph: [{ id: "writer", agent: "writer", handler: null, repeats: false, next: [] }],
};
const showRun = async (files?: object[]) => {
  open("#/run/1");
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  act(() => FakeEventSource.open[0]!.send("state", { run: { ...RUN, ...(files && { files }) }, approvals: [], mine: false }));
  await screen.findByRole("heading", { name: "writer", level: 2 });
};

test("a run says which versions it used", async () => {
  await showRun([
    used("a", "committed"), used("b", "changed"), used("c", "new", { commit: null }), used("d", "unsaved"), used("e", "ignored", { commit: null }),
    used("f", "committed", { maybe: true }), used("g", null, { commit: null }), used("h", "committed", { commit: null }),
  ]);
  const section = screen.getByRole("heading", { name: "Versions used" }).closest("details")!;
  expect(section.open).toBe(false);
  expect([...section.querySelectorAll("li")].map(({ textContent }) => textContent)).toEqual([
    "a Committed in a1b2c3d, Dec 14, 2026.",
    "b Changed since a1b2c3d, Dec 14, 2026, so that commit isn't exactly what ran.",
    "c Wasn't in Git.", "d Not saved.", "e Git ignored this file.",
    "f Could use. Committed in a1b2c3d, Dec 14, 2026.", "g ", "h Committed.",
  ]);
});

test.each([[undefined], [[]]])("a run from before, or without Git, says nothing: %j", async (files) => {
  await showRun(files);
  expect(screen.queryByText("Versions used")).toBeNull();
});
