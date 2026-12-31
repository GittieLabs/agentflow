# AgentFlow: project runner (A) and browser runner (B)

**Date:** 2026-12-31
**Status:** approved by Keith on 2026-12-31

## Intent

Let a developer run an AgentFlow project from a folder without writing wiring code, then run it and
watch it in a browser, using Docker. This leads to stage C: a technical non-developer building and
configuring agents in the browser and watching them run.

Four existing applications each hand-write the same wiring between config files, models and tools. That
code is what stage A replaces for new projects.

**Goals**
- `agentflow run` works on a folder of config files and Python tools.
- Mistakes are reported before a run, in words that don't require reading Python.
- `docker compose up` gives a browser page to start runs, watch them, approve tools and see past runs.
- Nothing in A or B has to be redone for C.

**Not included:** editing in the browser (C), cloud hosting and multiple users (D), scheduled or webhook
runs, message routing (`router.prompt.md`, `*.domain.md`), long-term memory (`*.memory.md`), continuing a
finished run, and moving existing applications to the runner.

**It has failed if** a project still needs wiring code for ordinary tools, a mistyped safety setting
goes unnoticed, or the browser shows something different from what ran.

## Approaches

| Option | Trade-off |
|---|---|
| **Tools folder plus optional setup file (Keith's choice)** | Little to write, and tools can be listed automatically; needs naming rules |
| One Python file per project | Most flexible, but every project keeps wiring code |
| Separate tool server | Best isolation, but two services to run and debug |

Decided by Keith: tools folder; Docker, with no desktop app; A and B first, then C.
Everything else below is a proposed default.

## The project folder

```
my-project/
  agentflow.yaml          project settings
  context/                agents/, workflows/, shared/ (today's format, unchanged)
  tools/                  Python files containing tools and handlers
  project.py              optional: shared setup, such as a database connection
  requirements.txt        Python packages the tools need
  Dockerfile, compose.yaml
  .env                    API keys, ignored by git
  .agentflow/             run history and login token, ignored by git
```

`agentflow.yaml`:

```yaml
name: Research helper
context: context            # optional; any path, so a project can keep its existing folder
provider: google            # used by agents that don't choose their own
model: gemini-2.5-pro
providers:                  # optional; extra or self-hosted services
  local:
    type: openai
    base_url: http://host.docker.internal:11434/v1
    api_key_env: LOCAL_API_KEY
```

**Providers.** Built-in names are `anthropic`, `openai`, `openai-responses` and `google`. Keys come from
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `GEMINI_API_KEY`. A `providers` entry has a `type` (one of the
built-in names), and optionally a `base_url` (OpenAI types only) and the *name* of the variable holding
its key. A key written in the file is an error. A local service that needs no key can omit `api_key_env`.
The command line also reads the project's `.env`; a variable already set in the environment wins.

**Choosing a model.** An agent that names neither provider nor model uses the project's. One that names
only a model uses the project's provider. One that names only a provider uses the project's model if the
provider is the same; otherwise it is an error. If nothing names a model, that is an error too: the
runner never falls back to Claude silently, as the config schema does today.

## Tools and handlers

```python
from typing import Annotated
from agentflow import tool

@tool(label="Search documents")
async def search_documents(
    query: Annotated[str, "What to look for"],
    limit: Annotated[int, "Most results to return"] = 20,
) -> str:
    """Search the document library."""
```

- The tool's name is the function name. The description is the docstring. The inputs come from the type
  hints. `label` is the name people see, and defaults to a readable form of the function name.
- Inputs are checked before the function runs. A mismatch goes back to the model as a tool error.
- Functions may be `async` or ordinary; ordinary ones run in a thread so they don't block other work. A
  return value that isn't text is converted to JSON.
- `@tool(needs_approval=True)` always asks a person first. Config files can add approval for other tools
  with `require_approval`, but can't remove this one. In C, a non-developer therefore can't switch off a
  safeguard the developer set.
- `@handler` marks a function for a workflow's `handler` steps. It takes the arguments handlers take
  today and may return `NodeOutput` or plain text.
- Every `tools/*.py` file is loaded except those starting with `_`, which are for shared code. The
  project folder is importable, so tools can use `from tools._client import ...`. Two tools, or two
  handlers, with the same name are an error.
- An agent is offered only the tools it lists. **An agent that lists none gets none.** (The core library
  offers such an agent every tool; that stays as it is for existing applications.)

`project.py`, if present, defines one function:

```python
@asynccontextmanager
async def setup(project):
    db = await connect()
    project.add_tools(existing_registry)   # any ToolRegistry or other dispatcher
    project.add_handler("save", save)
    yield
    await db.close()
```

Code before `yield` runs once at startup, and code after it at shutdown. `agentflow check` doesn't run it
unless asked with `--setup`, because it may connect to real systems; without it, a tool or
handler missing from the folder is a warning, "not found in tools/; may come from project.py". In a
project with no `project.py`, or with `--setup`, it is an error. `run` always runs setup first, so there
it is always an error.

## Stage A: command line

| Command | What it does |
|---|---|
| `agentflow init FOLDER` | Create a small working example with one tool and one two-step workflow. Never overwrites files. |
| `agentflow check` | Report problems without calling a model |
| `agentflow run WORKFLOW "message"` | Run a workflow, showing progress; the answer goes to standard output and progress to standard error |
| `agentflow run --agent NAME "message"` | Run one agent by itself |

`--project FOLDER` selects a folder other than the current one. `run --var key=value` fills in
`{{key}}` in prompts. `{{date}}` is always available. The same features are available from Python through
a `Project` class, which the command line and the server both use.

**Checks.** `run` performs the same checks and refuses to start if there are errors.

- *Errors:* unreadable files; invalid values; a misspelled known setting, such as `maxTokens` or
  `require_aproval`, with the right spelling suggested; duplicate agent, workflow or step names; steps
  using missing agents, handlers or steps; unknown tools or context files; no model chosen; a tool file
  that fails to load; a missing vendor package.
- *Warnings:* unrecognised settings that don't resemble a known one; `tool_definitions` entries and
  router, domain or memory files, which the runner doesn't use; `{{names}}` nothing fills in.
- A missing API key is an error for `run` and a warning for `check`, so checks work in CI.

Each problem has a severity, file, setting, plain-language message and suggested fix, as structured data.
The browser shows the same ones, and C will show them next to the field being edited. The core loader is
unchanged, so existing applications don't start failing.

**Approvals.** `run` shows the tool and its inputs and asks yes or no, one request at a time. If there is
no terminal to ask in, the call is denied and the output says so.

**Outcome.** A run ends as `completed`, `completed_with_errors` (a step failed and the workflow carried
on, which is today's default), `failed`, `cancelled` or `interrupted`. Only `completed` exits with 0.
The answer is the text of the final step, or of each final step with a heading if there are several.

**Run history.** Each run is a folder, `.agentflow/runs/<id>/`:
- `run.json`: what was run, the message and variables, status, times, tokens used, and each step's
  output and conversation
- `events.jsonl`: numbered events, appended as they happen

The command line and the server share this history. A running process updates a time in `run.json` every
few seconds, and a run counts as `interrupted` only once that is more than a minute old. A server starting
up therefore doesn't disturb a command-line run in progress.

Plain files need no database, work with a mounted folder, and can be read by hand. They contain prompts
and tool data, so the folder is ignored by git and readable only by its owner. Nothing deletes old runs
automatically; deleting a run's folder removes it.

## Changes to the core library

These were found by reading and testing the current code. Items 1-4 only add information.

*What the browser and run history need*
1. Tool call, result and approval events don't say which agent or step they belong to, so parallel steps
   can't be told apart. Add `agent`, `node` and `session_id`. Leave the general `error` event as it is
   for tools: the Langfuse handler treats an `error` with a `node` as the whole step failing. Consumers
   use `is_error` on the tool result instead.
2. Model-call events don't include the reply. Add its text, and any readable thinking text, for every
   provider that returns it. The existing `thinking` event, sent only for Gemini, stays as it is.
3. Repeated steps keep only each repetition's text. Also keep each one's conversation, tool calls and
   tokens, and include the tokens in the step's total.
4. Step-started events don't include the step's input. Add it.

*Fixes*
5. When a workflow has several starting steps, only the first to run gets the user's message; the others
   can get empty text. Give it to every starting step.
6. A repeated step that fails is announced as completed with no error. Send an `error` event, and mark
   failure on the completed event.
7. Cancelling a workflow leaves its `mode: async` steps running. Cancel them too.
8. Waiting for a person's approval uses up `max_seconds`. Don't count that time.

None of the four existing applications has a workflow with several starting steps, so fix 5 doesn't
change them.

**Context files.** The core assembler reads these from session storage and doesn't expand profiles, so the
runner resolves them itself and adds them to the prompt, with `{{names}}` filled in. Conditions such as
`'blog' in message` see the user's original message, not the step's input, plus any `--var` values.

The runner writes step summaries to session storage as the existing applications do, so later steps see
earlier summaries. Session data lives inside the run's folder.

## Stage B: browser runner

`agentflow serve` (installed with the `serve` extra) runs one server for one project.

**What you see**

```
+----------------+-----------------------------------------------------+
| Research helper| Weekly report                running  0:42  8.1k tok |
|                |                                              [Stop]  |
| Workflows      |   research  -->  analyse  -->  write                 |
|  Weekly report |     done         running      waiting                |
|  Fact check    |                                                      |
| Agents         | > analyse                                            |
|  Researcher    |   Search documents  "Q4 results"        done  1.2s   |
|                |   Send email   to: team@example.com                  |
| Past runs      |     Needs your approval      [Allow]  [Deny...]      |
|  Today 09:14   |                                                      |
+----------------+-----------------------------------------------------+
```

- **Start:** pick a workflow or agent, read its description, type a message, fill in any other
  `{{names}}` its prompts use, and run it. Problems appear in place of the Run button.
- **Watch:** the workflow as a graph with each step's state. Selecting a step shows its input, output,
  tool calls and any readable thinking text the model returns. Repeated (`foreach`) steps show "3 of 8". Text
  appears when each model call finishes, not word by word.
- **Approve:** requests from every running step are listed, with the inputs in full. Deny can include a
  reason, which the model sees. A request waits until it is answered or the run is stopped.
- **Stop:** cancels the run. A tool already running in a thread can't be interrupted, and the page says so.
- **Past runs:** the same view, from saved files, and "Run again" with the same message and variables.
- Several runs can go at once.

**Reconnecting.** Runs belong to the server, not the page, so closing the tab changes nothing. Progress is
sent as server-sent events numbered as in `events.jsonl`; a page that reconnects asks for everything
after the last number it saw. Runs left unfinished when
the server stops become `interrupted`. They are not resumed, because repeating a tool call could repeat its effect.

**Changes on disk.** Config files are read again for each run, so an edit applies to the next one, and a
run always uses the version it started with. Python changes need a restart, and the page says when a tool
file has changed.

**Interface technology.** React and TypeScript, with React Flow for the graph, because C needs a graph
editor and B's read-only graph then becomes the start of it. The release workflow builds it into the
Python package, so users never need Node. The server is Starlette with uvicorn.

## Docker

`agentflow init` writes a short `Dockerfile` that starts from `python:3.12-slim`, installs AgentFlow and
`requirements.txt`, and runs as a non-root user. There is no AgentFlow image to publish or keep updated.
Packages are installed when the image is built, so adding one means `docker compose up --build`.

`compose.yaml` publishes the port to `127.0.0.1` only, passes in `.env`, and mounts the project folder
read-only except for `.agentflow/`, because B never edits project files. C will need write access to
`context/`.

This works on Linux as well as Docker Desktop. The container runs as user and group 1000 unless `.env`
says otherwise, so files in `.agentflow/` belong to the developer. `init` creates that folder with its own
`.gitignore`, which is committed, so the folder exists after a fresh clone and Docker doesn't create it
as root.

`agentflow init --docker` adds the Docker files to an existing project.

## Security

- **A login token is always required.** Inside a container the server can't tell whether its port is
  open only to this computer, so it can't safely skip login "when local". The token is created on first
  start and saved in `.agentflow/`. The start-up message prints a link that signs the browser in, so in
  normal use nobody types it. This replaces the scope document's "login only when exposed".
- Requests from other websites are refused, so a page open in another tab can't start a run or approve a
  tool. Only `localhost` and `127.0.0.1` are accepted as host names unless the developer adds one.
- API keys stay in the server's environment. The browser learns only whether a needed key is set. Key
  values from the environment are removed from saved runs and errors if they appear there.
- Tools run with the container's permissions. The token protects access; it does not isolate tools.

## Leading to C

A and B provide labels and descriptions for tools, structured problems, safeguards that config can't
remove, a graph view, and running a single agent. C adds editing. It will need to save files without
losing comments or reordering settings, which the current parser's writer does; that isn't solved here.

## Testing

- **A:** unit tests for each check and for tool schemas; example projects run with the mock provider,
  including failure, cancellation, approval and repeated steps. The generated example is checked and run
  in CI with the mock provider.
- **B:** server tests for reconnecting, simultaneous approvals, stopping, restart, refused origins and
  missing tokens; browser tests of start, watch, approve, stop and past runs; a CI job that builds the
  Docker image and runs the example.
- Before each release, `agentflow check` is run by hand against the four existing applications' config
  folders, using a temporary `agentflow.yaml` that points at each. They are private, so nothing from them goes into this repository.
- One live run per provider before release, where Keith has a key.

## Releases

1. **0.14.0:** core library changes and stage A. Useful without the browser.
2. **0.15.0:** stage B and Docker.

Each gets its own plan. C gets its own design after B has been used.

## Left to the builder

Module layout, HTTP endpoints, event batching, visual styling, the number of simultaneous runs allowed,
and how ordinary functions are given a thread.
