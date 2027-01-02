/** What the server sends, and how to ask it. Kept the same as src/agentflow/server/. */

export type Kind = "workflow" | "agent";
export type RunStatus =
  | "running" | "completed" | "completed_with_errors" | "failed" | "cancelled" | "interrupted";

export interface Problem {
  severity: "error" | "warning";
  message: string;
  file: string | null;
  setting: string | null;
  fix: string | null;
}

export interface Step {
  id: string;
  agent: string | null;
  handler: string | null;
  repeats: boolean;
  next: string[];
  /** These are missing from runs saved before 0.19.0. */
  when?: When;
  inputs?: (From & { name: string })[];
  repeats_for?: From | null;
  /** How a choice is made, and what each line from it says. Null or missing for other steps. */
  choice?: { take: Choice["take"]; lines: { to: string; label: string }[] } | null;
  /** Shown in place of its id and what it does, when it isn't a step but a place for a message. */
  title?: string;
  note?: string;
}

/** One at a time with others like it, as soon as it's ready, or together with a group. */
export type When = "turn" | "ready" | "group";

/** Where something comes from. The step is null for fixed text, and the artifact for its output. */
export interface From {
  step: string | null;
  artifact: string | null;
  /** While editing: what is wrong with it, such as "doesn't exist". */
  flaw?: string;
}

export interface Target {
  name: string;
  description: string;
  variables: string[];
  /** Empty if its file can't be used. */
  graph: Step[];
  /** Those that matter to it. */
  problems: Problem[];
  /** Its name, or its file if others have the same name. */
  address: string;
  file: string;
  /** The other files that use its name. */
  same_name: string[];
  git?: GitFile | null;
}

/** Where a file stands in Git. Missing if Git doesn't say. */
export interface GitFile {
  state: "committed" | "changed" | "new" | "ignored";
  /** The last that changed it, shortened. Null if it isn't known. */
  commit: string | null;
  committed_at: string | null;
}

export interface ToCommit {
  files: [string, "changed" | "new" | "deleted"][];
  /** None during a merge. */
  commands: string[];
  merging: boolean;
}

export interface Project {
  name: string;
  workflows: Target[];
  agents: Target[];
  tools: ToolTarget[];
  servers: ServerTarget[];
  domains: DomainTarget[];
  /** Whether a message can be sent to the project itself. Null without domains. */
  asking: { problems: Problem[]; otherwise: Member | null; has_router: boolean; /** Of what says where messages go. */ file: string | null; git?: GitFile | null } | null;
  problems: Problem[];
  texts: TextTarget[];
  /** The last version of everything that was deleted, newest first. */
  deleted: Version[];
  /** Why nothing can be changed here, or null if it can. */
  editing: "read-only" | "no permission" | "no permission in Docker" | null;
  tool_labels: Record<string, string>;
  restart_needed: string[];
  to_commit?: ToCommit | null;
  /** This is a repository, but Git isn't installed in the container, or on this computer. */
  git_missing?: "docker" | "here" | null;
}

export interface Member {
  kind: Kind;
  name: string;
}

/** What belongs together, and can be chosen for a message. */
export interface DomainTarget {
  name: string;
  description: string;
  address: string;
  file: string;
  same_name: string[];
  problems: Problem[];
  /** Those that exist. */
  members: Member[];
  /** Who answers if nothing in it fits, if it says so itself. */
  otherwise: Member | null;
  git?: GitFile | null;
}

/** One choice: a domain, or what is in it. The name is null if nobody answers. */
export interface Asked {
  kind: Kind | "domain" | null;
  name: string | null;
  how: "rule" | "model" | "only one" | "nothing fits";
  /** What the message contains, or what a model said. */
  why: string;
}

/** Where a message would go. */
export interface Where {
  steps: Asked[];
  to: Member | null;
  /** Values that it lacks. */
  needs: string[];
  tokens: Record<string, number>;
  /** Why nothing would run. */
  problem: string | null;
}

/** A rule in a form. */
export interface Rule {
  /** Its place in the file, or null if it is new. */
  was: number | null;
  words: string[];
  goes_to: string;
  /** How it is written, if the form can't show it. */
  written: string | null;
}

/** A tool of any kind, and who uses it. */
export interface ToolTarget {
  name: string;
  label: string;
  description: string;
  /** The last is added by project.py. */
  kind: ToolKind;
  used_by: string[];
  /** Whether it asks before each use, whichever agent uses it. */
  asks: boolean;
  address: string;
  /** Empty if nobody knows. */
  file: string;
  same_name: string[];
  problems: Problem[];
  git?: GitFile | null;
}

export type ToolKind = "python" | "web" | "project" | "server";

/** An MCP server, and who uses its tools. */
export interface ServerTarget {
  name: string;
  label: string;
  kind: "address" | "program";
  /** Its address, or its exact command. Empty if its file has a mistake. */
  place: string;
  address: string;
  file: string;
  /** The names of those that were chosen. */
  tools: string[];
  used_by: string[];
  same_name: string[];
  problems: Problem[];
  git?: GitFile | null;
}

/** Everything there is to know about a server without connecting to it. */
export interface ServerPage {
  target: ServerTarget;
  keys: KeyRow[];
  notes: string;
  tools: { name: string; label: string; /** What the server calls it. */ tool: string; asks: boolean; used_by: string[]; address: string }[];
  /** What to run, or a line of the Dockerfile as it should be, if a package is missing. */
  install: string | null;
}

/** A key by its variable, and where it goes. */
export interface KeyRow {
  variable: string;
  place: "header" | "query" | "program";
  name: string;
  /** Null if it is set. */
  problem: string | null;
}

/** A tool that a server has now, beside what was accepted of it. */
export interface SeenTool {
  tool: string;
  title: string;
  about: string;
  inputs: ToolInput[];
  /** The inputs, in the server's own words. */
  form: Record<string, unknown>;
  /** What the server claims, such as "only reads". */
  says: string[];
  name: string;
  state: "new" | "same" | "changed" | "unusable";
  /** What was accepted, if it has changed. */
  before: { about: string; inputs: ToolInput[]; form: Record<string, unknown> } | null;
  warning: string | null;
}

export interface Looked {
  tools: SeenTool[];
  /** The names of chosen ones that the server no longer has. */
  gone: string[];
  /** Why nothing could be seen. */
  problem: string | null;
}

/** One of a server's tools in its form. Without words and inputs, those that were accepted stay. */
export interface ChosenTool {
  tool: string;
  /** Its name in the project, or null if it is new. */
  was: string | null;
  name: string;
  label: string;
  about: string | null;
  inputs: Record<string, unknown> | null;
}

/** Everything there is to know about a tool. */
export interface ToolPage {
  target: ToolTarget;
  /** Null if nobody can tell. */
  inputs: ToolInput[] | null;
  calls: string | null;
  service: string | null;
  always: { place: "query" | "header" | "body"; name: string; value: string }[];
  keys: KeyRow[];
  /** Null for the whole answer. */
  gives_back: TakenPart[] | null;
  /** What it needs, as a model is told. */
  form: Record<string, unknown> | null;
  /** The one it is from. */
  server?: { name: string; label: string; address: string } | null;
}

export interface ToolInput extends Omit<ResultPart, "kind"> {
  /** Null for a type that has no field. */
  kind: ResultKind | null;
  each?: ResultPart[] | null;
  to?: "address" | "query" | "body" | null;
  sent_as?: string | null;
}

/** What is taken from a service's answer, and where it is. The name is empty if it is the only one. */
export interface TakenPart {
  name: string;
  from: string;
  each: { name: string; from: string }[] | null;
}

export type ResultKind = "text" | "choice" | "yes or no" | "number" | "list";

/** A named part of each item in a list. */
export interface ResultPart {
  name: string;
  kind: ResultKind;
  about: string;
  choices: string[];
  optional: boolean;
}

/** Something that an agent or a function gives back. */
export interface ResultConfig extends ResultPart {
  /** The parts of each item in a list, or null if each is text. */
  each: ResultPart[] | null;
}

/** The same in the form, with its name in the file, or null if it is new. */
export interface ResultValues extends ResultConfig {
  was: string | null;
}

export interface NamedResult {
  name: string;
  kind: ResultKind;
  /** The answers it can have, if it is one of a list. */
  choices?: string[];
}

/** What one gave back in a run. Null if it was left out. */
export interface ResultValue {
  name: string;
  value: unknown;
}

export interface AgentConfig {
  name: string;
  description: string;
  file: string;
  instructions: string;
  provider: string | null;
  model: string | null;
  model_from: string | null;
  tools: { name: string; label: string; description: string; needs_approval: boolean; found: boolean }[];
  context: { name: string; file: string; text: string | null; when: string | null }[];
  settings: Record<string, unknown>;
  /** Settings the file gives. The others are defaults. */
  chosen: string[];
  /** Empty if it gives back text. */
  results: ResultConfig[];
}

export interface Source {
  name: string;
  value: string;
  /** Null if the value is plain text. */
  step: string | null;
  artifact: string | null;
}

export interface StepConfig {
  id: string;
  agent: string | null;
  handler: string | null;
  label: string;
  description: string;
  inputs: Source[];
  repeats: Source | null;
  next: string[];
  mode: string;
  stops_run: boolean;
  /** Null if nobody can tell. */
  results: ResultConfig[] | null;
  /** How a choice is made, with its rules in words. */
  choice?: { take: Choice["take"]; otherwise: string[]; paths: { label: string; to: string[]; rules: string[] }[] } | null;
}

export interface WorkflowConfig {
  name: string;
  description: string;
  file: string;
  steps: StepConfig[];
}

export interface RunSummary {
  id: string;
  /** "ask" until it has chosen what answers. Its target is then empty. */
  kind: Kind | "ask";
  target: string;
  message: string;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  /** Whether it tried changes that hadn't been saved. */
  unsaved?: boolean;
  waiting: number;
}

export interface StepRecord {
  status: "running" | "completed" | "failed" | "cancelled" | "not_chosen";
  /** For a choice: the paths it took, or none if no path fitted, the steps those lead to, and why. */
  chose?: { paths: string[]; to: string[]; why: string };
  input: string;
  output: string;
  error: string | null;
  /** How many repetitions have ended. */
  iterations: number;
  tokens: Record<string, number>;
  /** Missing from runs saved before 0.22.0. Empty if nothing was promised, or the step failed. */
  results?: ResultValue[];
}

export interface Run extends Omit<RunSummary, "waiting"> {
  updated_at: string;
  variables: Record<string, string>;
  tokens: Record<string, number>;
  answer: string;
  error: string | null;
  steps: Record<string, StepRecord>;
  graph: Step[];
  /** Missing from runs saved before 0.21.0, and empty without Git. */
  files?: FileUsed[];
  /** Where its message went, if it began by choosing. Missing before 0.26.0. */
  asked?: Asked[] | null;
  /** Values that it lacked. */
  needs?: string[];
}

/** Which version of a file a run used. */
export interface FileUsed {
  file: string;
  kind: EditKind | "settings";
  name: string;
  /** Whether it is only used on a condition. */
  maybe: boolean;
  state: GitFile["state"] | "unsaved" | null;
  commit: string | null;
  committed_at: string | null;
}

export interface Approval {
  id: string;
  tool: string;
  label: string;
  agent: string;
  node: string | null;
  input: unknown;
  /** What a web service tool calls. */
  calls?: string | null;
  asked_at: string;
}

export interface RunState {
  run: Run;
  approvals: Approval[];
  /** Whether this server is running it, so it can be stopped here. */
  mine: boolean;
}

/** What to run, before it is started. */
export interface Draft {
  kind: Kind | "ask";
  target: string;
  message: string;
  variables: Record<string, string>;
  /** Values to fill in. */
  needs?: string[];
}

export type EditKind = "agent" | "text" | "workflow" | "tool" | "server" | "domain" | "router";

/** One step of a workflow, as its form shows it. */
export interface StepValues {
  id: string;
  agent: string | null;
  handler: string | null;
  inputs: Source[];
  repeats: Source | null;
  next: string[];
  when: When;
  stops_run: boolean;
  /** Settings that have no field. */
  others: Values;
  /** Null for steps that do something. Changes kept by 0.24.0 don't have it. */
  choice?: Choice | null;
}

export type Test = "is" | "is_not" | "above" | "at_least" | "below" | "at_most" | "contains" | "has_items" | "left_out";

export interface ChoiceRule {
  /** Its value is empty until something is chosen. */
  source: Source;
  test: Test | "";
  values: (string | number | boolean)[];
  /** Settings that nobody knows. They are kept. */
  others: Values;
}

export interface ChoicePath {
  name: string;
  when: ChoiceRule[];
  /** Null if it isn't decided, and empty if nothing more runs. */
  to: string[] | null;
  others: Values;
}

/** Where a run goes, by what earlier steps found. */
export interface Choice {
  take: "first" | "every";
  paths: ChoicePath[];
  otherwise: string[] | null;
}

/** Changes to a workflow's steps. Those in the file are known by the names they have there. */
export interface StepChanges {
  changed?: Record<string, Partial<StepValues>>;
  /** In order, each with the step before it, by its new name. */
  added?: (Partial<StepValues> & { id: string; after: string | null })[];
  removed?: string[];
}

/** Text that agents can share. */
export interface TextTarget {
  name: string;
  label: string;
  used_by: string[];
  editable: boolean;
  file: string;
  git?: GitFile | null;
}

export interface Version {
  id: string;
  kind: EditKind;
  name: string;
  saved_at: string;
  why: "edited" | "renamed" | "deleted";
}

export type EditStart =
  | { source: "new" } | { source: "file" | "copy"; name: string } | { source: "version"; version: string };

export type Values = Record<string, unknown>;

export interface Edit {
  kind: EditKind;
  start: EditStart;
  hash: string | null;
  changes: Values;
}

export interface Use {
  kind: EditKind;
  name: string;
  file: string;
}

export interface Editable {
  kind: EditKind;
  name: string;
  file: string | null;
  hash: string | null;
  values: Values;
  /** Settings that have no field. */
  others: Values;
  problems: Problem[];
  /** Fields that can't be edited, and why. */
  locked: Record<string, string>;
  /** The file's text, if its settings can't be read. */
  unreadable: string | null;
  used_by: Use[];
  /** The other files that use its name. */
  same_name: string[];
}

export interface Choices {
  providers: { name: string; why_not: string | null }[];
  models: Record<string, string[]>;
  tools: { name: string; label: string; description: string; kind: ToolKind; always_asks: boolean }[];
  texts: TextTarget[];
  defaults: Values;
  agents: string[];
  /** Python functions, with the names of the lists they have made in past runs. */
  handlers: {
    name: string; label: string; description: string; lists: string[];
    /** Null if it doesn't say what it gives back. */
    results: NamedResult[] | null;
  }[];
  /** What each agent gives back. Empty if that is text. */
  results: Record<string, NamedResult[]>;
  workflows?: string[];
  domains?: string[];
}

export interface Preview {
  name: string;
  files: { file: string; was: string | null; lines: ["same" | "added" | "removed" | "gap", string][] }[];
  problems: Problem[];
  blocked: boolean;
  /** What the edit can be tried with: agents, or the workflow. */
  tries: { name: string; variables: string[] }[];
  /** What to know before saving. */
  says?: string[];
  /** Whether it can be seen where a message goes with it. */
  asks?: boolean;
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly problems: Problem[] = []) {
    super(message);
  }
}

/** Send a request: a GET, or a POST if there is a body. */
export async function call<Reply = void>(path: string, body?: object): Promise<Reply> {
  let response: Response;
  try {
    response = await fetch(path, body && {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "The server can't be reached. Check that it is still running.");
  }
  const text = await response.text();
  let reply;
  try {
    reply = text ? JSON.parse(text) : undefined;
  } catch {
    throw new ApiError(response.status, "The server's answer couldn't be read.");
  }
  if (!response.ok) throw new ApiError(response.status, reply?.message ?? "That didn't work.", reply?.problems);
  return reply as Reply;
}

export const runPath = (id: string, action: string) => `/api/runs/${encodeURIComponent(id)}/${action}`;

export function asApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(0, "Something went wrong in the page.");
}
