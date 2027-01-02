# Changelog

All notable changes to AgentFlow are documented here.

## 0.26.0

See [Asking the Project](guides/asking.md).

Asking has been tried with a real model from Anthropic (`claude-sonnet-5-6`), using `examples/live_check.py`: three clear messages went to the right
places. It hasn't been tried with other providers yet.

### Added

- **Ask the project.** Send a message without choosing an agent. It goes to the right domain, and then to an agent or workflow in it, which runs. The
  run shows where it went and why.
- **See where it goes** only chooses, and shows the path in words and on a diagram. Nothing runs.
- **Make domains without code.** A domain says what belongs together, such as sales or support. Each has a page and a form.
- **Rules by words.** "If the message contains refund, goes to refund." They win over the model and cost nothing.
- **Shared text for a domain,** given to everything that runs because a message came through it.
- **Group by domain** in the sidebar.
- `agentflow ask` and `agentflow ask --where` in the terminal, and `project.ask()` and `project.where()` in Python.
- `agentflow check` finds mistakes in domains and in `context/router.prompt.md`. The event `place_chosen`.

### Changed

- Renaming an agent or workflow changes the domains and rules that name it. Deleting one says which use it.
- Projects with domain files are checked for mistakes in them, so `agentflow check` can now find some. They never stop a workflow or agent
  that you run by itself.

`DomainRouter` and `RouterEngine` in Python work as before. 0.25.0 opens a project that uses this, and its runs, but can't ask.

## 0.25.0

See [Choosing a path](guides/browser.md#choosing-a-path).

Choices have been tried with a real model from Anthropic (`claude-sonnet-5-6`), using `examples/live_check.py`. They haven't been tried
with other providers yet.

### Added

- **Choose a path.** A new kind of step sends the run one way or another, by what earlier steps found. It uses no model. Add it with **+**, like any
  other step, or write it [in the file](concepts/workflows.md#choosing-a-path).
- **Rules from lists, without code.** They suit what they look at: one of a list, yes or no, a number, a list, or text. **Add a path for each answer**
  fills in a whole choice at once.
- **Runs show the path they took, and why.** Steps on other paths say "Not chosen", don't run and cost nothing.
- **Every step can use the run's message,** not only the first ones.
- `agentflow check` finds rules that can't fit, paths that are never taken, and steps that take something from one that doesn't always run.
- The events `path_chosen` and `node_skipped`.

### Changed

- Deleting or disconnecting a step keeps comments in more places in the file.

0.24.0 and earlier refuse a workflow that has a choice, so everyone who runs one needs 0.25.0. Workflows without one run as before, unless an
ordinary step has a setting called `paths` or `otherwise`. That was a warning, and is now a mistake.

## 0.24.0

See [Connecting MCP Servers](guides/servers.md).

Tools from MCP servers have been tried with a real model from Anthropic (`claude-sonnet-5-6`), using `examples/live_check.py`. They haven't been tried
with other providers yet.

### Added

- **Tools from MCP servers, without code.** Add a server by its address, look at its tools, and choose the ones that agents can use. This needs
  the new `mcp` extra, which new Docker projects have.
- **Servers in the sidebar.** Each has a page with where it is, its keys, and its tools with who uses them.
- **A tool that its server changed isn't used** until someone accepts the change. The page shows what it said before and what it says now.
- **Servers that are programs,** set under `servers` in `agentflow.yaml`. The page shows the exact command, and can't add or change one.
- **Keys stay in `.env`.** A server gets only the ones that are named for it, and they are removed from what it answers.
- `agentflow check` finds mistakes in servers and their tools, without connecting to one or starting one.

### Changed

- **New tool** in the page first asks for the kind: a web service or an MCP server.
- In a project, text in `context/tools/` whose name ends in `.server.md` is now read as a server.

0.23.0 and earlier can't read a project that uses them, so everyone who runs one needs 0.24.0. For an existing Docker project, a server's page shows the line
of the `Dockerfile` to change.

## 0.23.0

See [Connecting Web Services](guides/tools.md).

Web service tools have been tried with a real model from Anthropic (`claude-sonnet-5-6`), using `examples/live_check.py`. They haven't been tried
with one from OpenAI, Gemini or a compatible server yet.

### Added

- **Tools in the sidebar.** Each has a page with what it needs, what it gives back, whether it asks first, and which agents use it.
- **Make a tool that calls a web service, without code.** Paste its address, try it, and choose the parts of its answer that the model reads.
  Every agent can use it.
- **Keys stay in `.env`.** A tool names the variable. The key is removed from what the service answers before the model reads it.
- **Try a tool** without an agent, also before saving it. Python tools can be tried too.
- **Renaming a tool** changes the agents that use it. One that is in use can't be deleted. Earlier versions and **What to commit** include tools.
- `agentflow check` finds mistakes in `context/tools/*.tool.md`, without calling anything.

### Changed

- A new web service tool asks before each use, and approvals show the address that it calls.
- In a project, text in `context/tools/` whose name ends in `.tool.md` is now read as a tool. Earlier versions ignored it.

0.22.0 and earlier ignore these files and refuse to run an agent that lists one, so everyone who runs a project that uses them needs 0.23.0.

## 0.22.0

See [What an agent gives back](guides/browser.md#what-an-agent-gives-back) and
[Plan, then write each section](guides/browser.md#plan-then-write-each-section).

Named results have been tried with a real model from Anthropic (`claude-sonnet-5-6`), using `examples/live_check.py`. They haven't been tried
with one from OpenAI, Gemini or a compatible server yet.

### Added

- **Agents can give back named results:** text, one of a list of choices, yes or no, a number, or a list, whose items can have
  parts of their own. Set them in the page under **Gives back**, or with `returns` in the agent's file.
- **Every answer is checked.** AgentFlow asks the provider to hold the answer to that form where it can. If the
  answer doesn't fit, the model is told why and asked once more. If it is wrong again, the step fails and says why.
- **Later steps choose from those names** instead of typing them. A name that doesn't exist is a mistake, in the page and in `agentflow check`.
- **Repeat a step for a list that an agent made.** Before, only a Python function or another repeated step could make one.
- **Runs keep named results.** Each step shows them by name, and a line shows the values that it passed.
- **Python functions can say what they give back** too, with `@handler(returns={...})`.
- From Python, `NodeOutput.returns` has the names that were promised, and their values are in `artifacts`. A provider of your own can take the form
  as [`answer_form`](guides/custom-provider.md#named-results).

### Changed

- Renaming a result changes the steps that use it. One that is in use can't be removed in the page until they use something else.
- `agentflow check` warns about a step that takes a named result from an agent that only gives back text. That has always been empty.
- On a phone, **Past runs** no longer opens by itself while you are looking at something else. Its heading still says when a run is waiting.

0.21.0 and earlier ignore `returns`, so everyone who runs a project that uses it needs 0.22.0.

## 0.21.0

See [Finding things](guides/browser.md#finding-things) and [What to commit](guides/browser.md#what-to-commit).

### Added

- **Sections in the sidebar** for workflows, agents, shared text and past runs. Each shows how many it has, and can be closed.
- **What each one is for**, under its name. Its file is shown if another has the same name.
- **Find**, in longer lists, by name, description or file.
- **Where each file stands in Git:** the commit it is in, whether it has changed since, or that it isn't in Git yet.
- **What to commit:** the files that aren't committed, and the command to copy. The page itself never commits.
- **Versions used** in each run: its files, and the commit each was in. They are in `run.json` too.

### Changed

- **Two files with the same name are both listed**, and you can open, rename or delete either one in the page. Before, only
  one was listed. Nothing that uses the name can run until it's settled, as before.
- New Docker projects include Git, which makes the image about 108 MB larger. For a project that you already have, see
  [More about Docker](guides/browser.md#more-about-docker).

## 0.20.0

See [Editing workflows](guides/browser.md#editing-workflows).

### Added

- **Draw a workflow.** Drag from one step to another to connect them, with a mouse or a finger, or press one and then the
  other. Steps that can't come next are faded, and the page says why.
- **Add a step from the diagram**, with the **+** on a line or beside a step. A list shows what it can do, with descriptions and a
  search.
- **Press a line** while editing to choose what it passes, add a step there or remove it. Each step's form lists its
  connections too.
- **Undo and redo** every change to a workflow since you opened it.
- A message says what each change did. The step you are working on stays where it is in the diagram.

### Changed

- **Connecting steps passes the output.** Before, ticking a step under **Then** only set the order. To do that now, press the line
  and choose **Nothing. It only sets the order.**
- **Adding a step between two** gives the second the new step's output in place of the earlier one's. Before, it kept
  the earlier one's.
- **Deleting a step** gives the steps straight after it the output of those before it. Before, they needed a new source.
- The buttons that add a step open a list. Choose **Decide later** for an empty step, as before.

Nothing changes in workflows that you already have, or in how they run.

## 0.19.0

See [Reading a workflow](guides/browser.md#reading-a-workflow).

### Added

- **The diagram shows what really happens.** Lines say whether they pass an output, a named result or only set the
  order. Steps say what they are, how many steps they wait for, and what they repeat for.
- **When each step ran** shows a run's steps as bars, including the time spent waiting for approval. This also works for
  runs from earlier versions.
- **See what was passed between steps.** Press a line in a run, or choose a source under **Received** in a step.
- **Choose when a step runs**: as soon as it's ready, or in turn. Before, `mode: async` could only be set by hand.
  The page says which steps could hold up another.
- Zoom, show all of a diagram, move it with the arrow keys, or let it fill the window. A small map shows where you
  are in a large one.
- Runs record where each step's inputs come from, as `inputs`, `when` and `repeats_for` in the `graph` of `run.json`.
  The `tool_approval` event has `waited`, in seconds.

### Changed

- New steps added in the browser run as soon as they're ready. Steps that you already have don't change.
- When steps run together and one fails, its `error` event is now sent at once, not after the others have finished.
  For a repeated step with `onError: abort`, it has the original error's message, as for other steps.
- The hints beside tick boxes and choices are read out by screen readers.

### Fixed

- Diagrams no longer jump into place as they appear.
- Lines no longer disappear for a moment each time a run is updated.

## 0.18.0

See [Editing workflows](guides/browser.md#editing-workflows).

### Added

- **Create and change workflows in the browser**, with a diagram and a form for each step: what it runs, what it
  receives, what comes next, whether it repeats, and what happens if it fails. Adding, renaming and deleting
  steps keeps the others connected. As for agents, you can try changes before saving them, and restore earlier
  versions.
- An agent's page lists the workflows that use it.
- Runs now record the names of the lists that each step makes, as `lists` in `run.json`. The page suggests
  them when you choose what a step repeats for.
- From Python: `Project.editor` also changes workflows.

### Changed

- `agentflow check` explains mistakes in workflows in plainer words.
- A diagram can be made taller, and can no longer be dragged out of sight.

## 0.17.0

See [Editing agents](guides/browser.md#editing-agents).

### Added

- **Create and change agents and shared text in the browser.** The form shows mistakes as you type, **Try it**
  runs a change without saving it, and you see every line that will change before you save. Comments and other
  settings in the files stay as they are.
- Rename, copy and delete them. Renaming also changes the workflows that use an agent.
- **Earlier versions** of what you change or delete in the browser are kept, so you can restore them.
- `agentflow serve --read-only` turns editing off.
- From Python: `Project.editor` makes the same changes, and `Project.start(..., edit=...)` tries one.

### Changed

- **A mistake now only stops the runs that use it.** Before, a mistake in any agent or workflow stopped every
  run. `agentflow check` still reports them all.
- `Project.describe()` also lists agents and workflows that can't be used, with their problems and no steps.
- Names of agents and steps that would lead to a file outside the project or the run's folder are refused.
- In Docker, new projects let the container change the folder with your agents, so your tools can change those
  files too. Existing projects stay as they are. To edit them in the browser,
  [add a line to `compose.yaml`](guides/browser.md#more-about-docker).

## 0.16.0

### Added

- **The browser page shows how agents and workflows are set up:** an agent's model, instructions, shared text,
  tools and limits, and what each step of a workflow receives and does next. Steps in a run link to their
  agent. See the [browser guide](guides/browser.md#how-things-are-set-up).
- From Python, `Project.details(kind, name)` returns the same.

## 0.15.0

See the [Using a Project in Your Browser](guides/browser.md) guide.

### Added

- **`agentflow serve`** opens a project in your browser, to start runs, watch each step, approve or deny
  tools, stop runs and read past ones. It needs the new `serve` extra.
- **Docker.** `agentflow init` also creates a `Dockerfile` and `compose.yaml`, so `docker compose up --build`
  runs the project. `agentflow init --docker` adds them to an existing project.
- From Python: `Project.describe()` lists what a project can run, and `run.record` has a run's
  progress so far.
- Saved runs include their workflow's steps, so they look the same after the workflow changes.

- Tool events have a unique `call`, which tells apart calls when a model uses the same `id` twice.

### Changed

- The `all` extra includes `serve`.

## 0.14.0

See the [Projects and the Command Line](guides/projects.md) guide.

### Added

- **An `agentflow` command.** `init` creates a working project, `check` finds mistakes without calling a
  model, and `run` runs a workflow or one agent, asks for approvals, and keeps a history of runs.
- **`Project`** does the same from Python.
- **`@tool` and `@handler`** turn functions into tools and workflow handlers. `@tool` works out the input
  schema, checks inputs, and can require approval.
- **More data in events:** which agent and step a tool call belongs to, step inputs, model replies,
  thinking text and token usage, and each `foreach` repetition's input and output.
  `events.ALL_EVENTS` lists every type.
- `NodeOutput.iterations` has each repetition of a `foreach` step. The step's metadata now has their
  combined `total_usage` and `tool_calls`.
- AgentFlow now depends on `python-dotenv`.

### Changed

- **`LoggingEventHandler` logs more,** because it logs all event data. That now includes model replies
  and step inputs. Check this if your logs are shared.
- Langfuse traces now show the names of tools. Step inputs are not sent.
- **Agents may receive instructions they never saw before,** because of the first fix below. Look for
  workflow inputs that contain sentences, and check that you still want them. They can change an
  agent's answers and use more tokens.

### Fixed

- **Plain text with a full stop in it reaches the agent.** A step input such as
  `task: "Compare these. Then summarize."` was read as a reference to a step's output and arrived
  blank. References such as `research.text` work as before. See
  [Reference syntax](concepts/workflows.md#reference-syntax).
- **Every starting step gets the initial message.** With several, only the first to run did.
- **A failed `foreach` step is reported as failed,** with an `ERROR` event and `error` in
  `NODE_COMPLETED`.
- **Cancelling a workflow stops its `mode: async` steps.** They previously carried on.
- **Waiting for approval no longer uses up `max_seconds`.**

## 0.13.0

See the [Agentic Loop](guides/agentic-loop.md) guide.

### Added

- **`OpenAIResponsesProvider`** for OpenAI's Responses API. Some OpenAI models can only call functions
  while reasoning through it. Responses are not stored by OpenAI unless you ask.
- **Token and time limits for a run:** `max_total_tokens` and `max_seconds`.
- **Tool approval.** List tools in `require_approval` and pass `approve_tool` to `AgentExecutor`.
- **`parallel_tool_calls`** runs tools requested together at the same time. Off by default.
- **Conversations can be saved and continued,** on the same provider or another, with
  `NodeOutput.messages`, `messages_to_json()` and `messages_from_json()`.
- `metadata["total_usage"]`, `TOOL_APPROVAL` and `LOOP_LIMIT_REACHED` events, an `id` on tool events,
  `AgentResponse.replay` and `ToolResult.name`.

### Changed

- **An agent that reaches `max_tool_rounds` now answers from the results it has.** It previously
  returned the raw tool results joined together. This takes one more model call, `metadata["rounds"]`
  counts it, and `metadata["stop_reason"]` is `"max_tool_rounds"`.
- **Agents can only run tools they were offered.** A model could previously run any registered tool by
  name, even one outside the agent's `tools` list. Custom dispatchers must return a tool from
  `list_tools()` for it to run.
- Claude's cached tokens are reported in `usage` as `cache_read_input_tokens` and
  `cache_creation_input_tokens`.
- **Gemini tool calls have unique IDs.** `ToolCall.id` was the tool's name, which repeats. Use
  `ToolCall.name` for the name.
- Routing with a model allows 1,024 output tokens instead of 50, so reasoning models can answer.

### Fixed

- **Claude's thinking is sent back during tool loops,** including redacted thinking, as Claude requires.
- **OpenAI models that reject `temperature` without an error code** now get the same retry as others.

## 0.12.1

### Fixed

- **`ComplexityClassifier` works with any provider.** Pass `llm=provider`, as the docs already
  showed. It previously called Anthropic directly, so without that package, or with an Anthropic SDK
  that removed `temperature`, it labelled every request that needed the model `SIMPLE`. The
  `api_key=`/`model=` form still works, and its default model is now `claude-haiku-5-5`.
- **Tool calls run on OpenAI-compatible servers that label them `stop`.** They were previously
  ignored and the agent returned an empty answer.
- **OpenAI reasoning models work.** They reject `max_tokens`, and often `temperature`, both of which
  were always sent. The provider now retries with `max_completion_tokens`, or without `temperature`,
  when the API reports either as unsupported, and remembers that for later calls. Other servers get
  the same request as before. You can also set `max_completion_tokens` through `params`.
- **Malformed tool arguments are returned to the model as an error.** They previously became `{}`
  and the tool ran anyway. `ToolCall` has a new optional `error` field for this.
- **Truncated responses report `stop_reason="max_tokens"` on every provider,** and tool calls in
  them never run. They were previously reported as `end_turn` or `tool_use`.
- **Install hints name `gittielabs-agentflow`.** Error messages said `pip install agentflow[...]`,
  which is an unrelated package.

### Added

- `NodeOutput.metadata["stop_reason"]` on normal completion, so callers can detect a cut-off answer.

### Changed

- The package author is now Keith Elliott. The package name and repository are unchanged.

## 0.12.0

### Added

- **`parse_json_response()`** -- reads the JSON value out of a model response that was supposed to
  be JSON and very nearly is. A model told to "return a JSON array and nothing else" complies
  almost every time; the remainder is not random noise but a small set of recognisable shapes, and
  a caller doing plain `json.loads` fails on all of them:

    - the value wrapped in a markdown fence, despite being asked not to
    - a sentence of preamble before it, or a summary after it
    - a **self-correction** -- a malformed first attempt, a line of prose noticing the mistake, and
      then the correct value

  The last of those is what prompted this. Captured verbatim from a live extraction run against a
  real datasheet:

  ```
  ["Figure 13-1 shows a typical application circuit...","page":8]

  Wait, must output JSON array only.

  [{"quote":"Figure 13-1 shows a typical application circuit...","page":8}]
  ```

  The correct answer is right there and `json.loads` cannot reach it. Where several candidates
  parse, the **last** one wins, because that is the direction a self-correcting model moves in --
  it writes forwards and does not revise what it has already written.

  An optional `expect=` type (typically `list`) skips candidates of the wrong type, so a schema
  example in a model's preamble cannot stand in for the array that follows it.

  **Invalid JSON is never repaired.** A response with a brace missing raises rather than being
  patched into something plausible; recovering from that belongs to the caller, which can retry the
  call. Relatedly, a **truncated** array fails rather than returning the complete objects that
  survived inside it -- returning those would hand back a plausible short result with no sign that
  anything was lost, which for extracted citations is the worst available outcome.

- **`JSONResponseError`**, raised by the above, carrying the offending response as `response_text`.
  `json.JSONDecodeError` on its own reports something like `Expecting ',' delimiter: line 1 column
  9` -- which tells you a response was malformed and nothing whatsoever about how. These failures
  are intermittent, so there is frequently no second chance to look.

## 0.11.1

### Fixed

- **`temperature` is no longer sent to Anthropic SDKs that removed it.** The `anthropic` 1.x line
  dropped `temperature` from `messages.create`. Sending it raises a plain `TypeError`
  **client-side, before any network call**, which the existing `BadRequestError` retry cannot
  catch -- so **every** chat with a non-1.0 temperature failed outright against `anthropic>=1.0`.
  Since `AgentConfig.temperature` defaults to `0.7`, that was most calls.

  The provider now checks whether the installed SDK's `messages.create` accepts `temperature` and
  omits it when it does not. Resolved by introspection rather than a version comparison: the
  parameter's presence is what actually matters, and a version check would need updating for every
  future SDK release -- the same trap the model-name suffix convention fell into. When the callable
  cannot be introspected it is treated as accepting `temperature`, so an unreadable SDK behaves
  exactly as it did before rather than silently dropping a caller's parameter.

  Found while diagnosing a downstream suite that passed only because it ran against an older SDK on
  a different interpreter -- the failure was invisible on `anthropic` 0.121.0 and total on 1.2.0.

## 0.11.0

### Added

- **`params` on `LLMProvider.chat()`** -- a dict forwarded **verbatim** to the underlying vendor
  SDK call, implemented on all three real providers plus `MockLLMProvider`. Vendors add parameters
  faster than any framework can name them, and predicting which model supports which is not a
  problem AgentFlow can win. The caller chooses and owns correctness: a parameter a model ignores
  is the caller's business, not an AgentFlow error.

  ```python
  await provider.chat(messages, params={"reasoning_effort": "high"})
  ```

- **`AgentConfig.params`** -- the same dict, declarable per agent in `*.prompt.md` front matter and
  forwarded by `AgentExecutor`. Declared at the agent level because that is where the model is
  chosen, so a parameter and the model it applies to stay together.

- **A reserved-key refusal.** `params` may not contain a key AgentFlow itself sets -- `model`,
  `messages`, `system`, `tools` and friends. Those change *what* is asked rather than *how*, and a
  passthrough that could silently redirect a call to a different model is worse than no passthrough.
  `ValueError` names every offending key at once rather than only the first. Bare `**kwargs` was
  considered and rejected for exactly this: it makes a misspelled known argument stop being an
  error and quietly become a vendor argument.

### Removed

- **BREAKING: the `-low`/`-medium`/`-high` model-name suffix convention.** Anthropic and Gemini
  reasoning effort was previously selected by decorating the model name and parsing it back off
  with `rsplit("-", 1)`. That is gone. It silently truncated any legitimate model whose real name
  ended in one of those three words and misread the tail as an effort level, with nothing in the
  response to say so; it was invisible to callers; and it had no equivalent on `openai_compat`, so
  the same request meant different things depending on which provider served it.

  **Migration:** restore the model name to its real value and pass the effort through `params`.

  ```python
  # before
  AgentConfig(name="a", model="claude-sonnet-5-high")

  # after
  AgentConfig(
      name="a",
      model="claude-sonnet-5",
      params={"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}},
  )
  ```

  Anthropic's rule that `temperature` must be absent whenever thinking is active is preserved, and
  now keys off `params` rather than off a parsed model name.

## 0.10.0

### Added

- **`NodeOutput.metadata["tool_calls"]` on `AgentExecutor.run()`.** Every tool call made during a
  run — across all tool-use rounds, on both the normal-completion and exhausted-tool-rounds return
  paths — is now included as `[{"name": str, "input": dict, "result": str, "is_error": bool}, ...]`.
  Previously the only way to observe an agent's tool calls was subscribing an `EventBus` to
  `TOOL_CALLED`/`TOOL_RESULT` before calling `run()`; that's still supported, but callers who just
  want "what tools did this run use and what did they return" no longer need to set up event
  plumbing for it.
- **`onError: abort` on workflow nodes.** By default, a node that raises still doesn't abort its
  workflow — the failure is captured into that node's `NodeOutput` (`metadata={"error": True}`)
  and the DAG keeps running, same as before. Set `onError: abort` on a specific node to opt out of
  that: its exception now propagates out of `WorkflowExecutor.run()` as `WorkflowNodeError`
  (carrying `.node_id` and `.original`) instead of being swallowed. Applies uniformly across
  `sync`, `parallel`, `async`, and `foreach` nodes.

### Fixed

- **`mode: async` now actually does what the docs always said it did.** Nodes marked `mode: async`
  were accepted by the workflow schema but silently executed identically to `sync` — only
  `parallel` was ever branched on in `WorkflowExecutor`. Async nodes are now genuinely
  fire-and-forget: dispatched without the wave loop waiting on them, so a sibling with no
  dependency on the async node doesn't get blocked behind it. `WorkflowExecutor.run()` still waits
  for and captures every async node's result (or error) before returning, so nothing is silently
  dropped even when nothing in the DAG depends on it.
- **`WorkflowNode.mode` and the new `onError` field are now validated.** A typo like
  `mode: asnyc` used to be silently accepted and treated as `sync`; it's now a `ValueError` at
  config-parse time. Same for an unrecognized `onError` value.
- **`RuleEvaluator` conditions fail loudly on unrecognized syntax instead of silently evaluating
  false.** A condition matching none of the supported patterns — e.g. a typo, or (previously)
  a double-quoted string literal — used to return `False` and let the caller fall through to the
  next rule or the router's fallback target, indistinguishable from a legitimate non-match. It now
  raises `RuleConditionError`. Also: string literals accept double quotes as well as single quotes
  (`area == "schematic"`, not just `area == 'schematic'`) — previously only single quotes worked
  for `==`, `!=`, and `'substring' in field`; `field in [...]` already accepted either.

## 0.9.0

### Changed

- **Relicensed from MIT to Apache License 2.0.** Releases 0.8.2 and earlier remain available
  under the MIT License; those rights are not revoked by this change. See
  [LICENSE](https://github.com/GittieLabs/agentflow/blob/main/LICENSE) and
  [NOTICE](https://github.com/GittieLabs/agentflow/blob/main/NOTICE).

## 0.8.2

### Fixed

- **`AnthropicProvider` support for Claude's newest reasoning model lines (first hit: `claude-sonnet-5`).** These models reject an explicit `temperature` outright ("`temperature` is deprecated for this model") and use a newer adaptive-thinking + effort interface (`thinking: {"type": "adaptive"}` + `output_config: {"effort": ...}`) instead of the older, fixed `budget_tokens` one. `chat()` now: (1) recognizes a `-low`/`-medium`/`-high` model-name suffix to opt into adaptive thinking at that effort level, mirroring `GoogleGenAIProvider`'s identical convention for Gemini thinking models rather than inventing a second, different one; (2) retries once without `temperature` on the specific "temperature is deprecated" 400, rather than hardcoding a model-name allowlist that would need updating for every future release.
- **Stale default models.** `AnthropicProvider`'s default is now `claude-sonnet-5` (was `claude-sonnet-4-6`). `GoogleGenAIProvider`'s default is now `gemini-flash-latest` (was `gemini-2.5-flash-preview`, which 404s — it no longer exists on Google's real model list). `gemini-flash-latest` is Google's own stable rolling alias, chosen over a dated snapshot so this default doesn't itself go stale the same way.

## 0.7.4

### Added

- **`HANDLER_RESULT` event from code handler nodes.** Handler nodes (registered Python functions) now emit a `HANDLER_RESULT` event after execution, carrying the full `NodeOutput` (text, artifacts, metadata). Observers — such as asset collectors — can react to handler outputs the same way they react to `TOOL_RESULT` events from agent nodes, without parsing text.

## 0.7.3

### Added

- **`raw_result` in `TOOL_RESULT` for local tools.** `LocalToolDispatcher` now parses JSON results and sets `last_raw_tool_result` (the same `ContextVar` used by `HTTPToolDispatcher`). `TOOL_RESULT` events for locally dispatched tools now include `raw_result` with the structured dict output, enabling asset collectors to capture document URLs and other structured data from local tools.

## 0.7.2

### Added

- **Enriched `TOOL_RESULT` events.** `HTTPToolDispatcher` stashes the pre-formatted tool result dict in an asyncio-safe `ContextVar`. `AgentExecutor` reads it and includes `input`, `result` (formatted string), and `raw_result` (raw dict) in every `TOOL_RESULT` event. Downstream consumers can now capture structured tool output at call time without regex-parsing the agent's final response.

## 0.7.1

### Fixed

- **Langfuse SDK compatibility.** `LangfuseEventHandler` now wraps `resource_attributes` initialization in a `try/except TypeError`. Langfuse SDK 4.0.x does not support the `resource_attributes` parameter; older SDK versions skip it gracefully rather than raising at startup.

## 0.7.0

### Added

- **Langfuse session and trace context.** New `set_trace_context()` method on `LangfuseEventHandler` lets callers inject per-request conversation context — `session_id`, `trace_name`, `user_id`, `tags`, and `metadata` — before each workflow execution. Context is consumed once when `WORKFLOW_STARTED` fires, then cleared.
- **`resource_attributes` parameter.** `LangfuseEventHandler.__init__` now accepts `resource_attributes: dict[str, str]` for attaching static service metadata (e.g. `service.name`, `service.version`) to the Langfuse client instance.
- **`DOMAIN_ROUTED` span.** `LangfuseEventHandler` now handles the `DOMAIN_ROUTED` event, recording the routing decision as a child span on the root trace with `domain`, `target`, `confidence`, and `router` metadata.

## 0.6.0

### Added

- **Code handler nodes.** Workflow nodes can now specify `handler: <name>` instead of `agent: <name>`. Handlers are registered Python async functions (`async def fn(message: str, prior_outputs: dict) -> NodeOutput`) passed to `WorkflowExecutor(handlers={...})`. Use handler nodes for deterministic processing steps that don't need an LLM call.

  ```yaml
  nodes:
    - id: transform
      handler: normalize_text
      inputs:
        message: "extract.text"
  ```

  ```python
  async def normalize_text(message: str, prior_outputs: dict) -> NodeOutput:
      return NodeOutput(node_id="transform", agent_id="normalize_text", text=message.lower())

  executor = WorkflowExecutor(
      config=wf_config,
      runner_factory=runner_factory,
      handlers={"normalize_text": normalize_text},
  )
  ```

- **Foreach iteration.** Workflow nodes can specify `foreach: <dotted-ref>` pointing to a list artifact from a prior node. The node body executes once per item; each iteration receives `loop_item`, `loop_index`, `loop_total`, and `loop_prior_results` injected into the message. Results are collected into `artifacts["results"]` on the synthetic `__loop__` output.

  ```yaml
  nodes:
    - id: extract
      handler: extract_items
      next: [process]
    - id: process
      agent: item_processor
      foreach: "extract.artifacts.items"
  ```

  Handler nodes and foreach can be combined: a handler node with `foreach` iterates the handler function over the list.

- **`HANDLER_RESULT` event constant.** Importable from `agentflow`.

## 0.5.2

### Changed

- **Named inputs deliver labeled sections to agents.** When a workflow node
  defines `inputs` with keys other than `message`, each key is now resolved
  in YAML-definition order and delivered as a labeled `[key]\nvalue` section.
  Previously, non-`message` keys were processed through `_predecessors()` and
  concatenated without labels in non-deterministic (set iteration) order.

  Before (0.5.1 behavior — unlabeled, unordered):

  ```
  ## Section 1
  Body text.

  # Outline content
  ```

  After (0.5.2 behavior — labeled, definition order):

  ```
  [outline]
  # Outline content

  [sections]
  ## Section 1
  Body text.
  ```

  **Migration:** Agent system prompts that receive named inputs should be
  updated to reference the labeled sections by key name.  The `message` key
  pattern is unchanged.

### Fixed

- `NodeRunner._predecessors()` renamed to `_input_node_ids()` with corrected
  docstring.  The method is used only for scratchpad context filtering; it is
  no longer involved in message resolution.

### Added

- Four new tests covering named inputs: labeled section format, definition
  order preservation, missing upstream node handling, and end-to-end workflow
  integration.

## 0.5.1

### Fixed

- Release workflow: no longer fails if a GitHub release already exists for
  the current tag.

## 0.5.0 (alpha)

### Breaking Changes

- **VectorMemory is now embedding-agnostic.** The constructor requires `embed_fn` (an async `str -> list[float]` callable) and `embedding_dim` instead of using a hardcoded embedding model. This decouples VectorMemory from any specific embedding provider.

### Changed

- Migrated embedding from deprecated `text-embedding-004` to `gemini-embedding-001` in examples and tests.

## 0.4.0 (alpha)

### Added

- **Hierarchical domain routing.** New `DomainRouter` class implements two-tier routing: a top-level router classifies messages into domains, then per-domain routers pick specific agents or workflows.
- New `DomainConfig` schema for `*.domain.md` files.
- `ConfigLoader` now scans `context/domains/` for domain definitions.
- `DOMAIN_ROUTED` event constant for domain routing telemetry.
- `RoutingResult` now includes a `domain` field.

## 0.3.3

### Fixed

- Subdirectory context loading: `ConfigLoader` now correctly loads `*.context.md` files from arbitrary subdirectories (not just `shared/`).

## 0.3.0

### Added

- Context profiles (`*.context.md` with `type: profile`) for conditional context loading.
- `ContextProfile` and `ConditionalInclude` schemas.
- `ConfigLoader.get_profile()` and `ConfigLoader.is_profile()` methods.
- Shared context files loaded from all subdirectories, not just `agents/`.

## 0.2.0

### Added

- `WorkflowExecutor` with DAG-based execution.
- `NodeRunner` for per-node agent execution.
- `Scratchpad` for per-node working memory and summaries.
- `ArtifactStore` for named artifact storage.
- `MultiUserHistory` and `HistoryPersistence` for multi-user session support.
- `FileMemory` and `VectorMemory` backends.
- `MemoryManager` for coordinating memory operations.
- `ComplexityClassifier`, `DAGExecutor`, `Plan`, `PlanStep` orchestration primitives.
- `LangfuseEventHandler` for Langfuse telemetry integration.
- `GoogleGenAIProvider` for Google Gemini models.

## 0.1.0

### Added

- Initial release.
- `ConfigLoader` with `.prompt.md`, `.workflow.md`, `.context.md` parsing.
- `RouterEngine` with YAML rules and LLM fallback.
- `RuleEvaluator` for Python expression-based routing rules.
- `AgentExecutor` with tool loop support.
- `ContextAssembler` and `PromptTemplate`.
- `EventBus` pub/sub event system.
- `ToolRegistry`, `LocalToolDispatcher`, `HTTPToolDispatcher`.
- `AnthropicProvider`, `OpenAICompatProvider`, `MockLLMProvider`.
- `FileSystemStorage`, `InMemoryStorage`, `S3Storage` backends.
- `SessionManager` and `Session`.
- Core types: `Message`, `AgentResponse`, `ToolCall`, `ToolResult`, `NodeOutput`.
- Protocols: `LLMProvider`, `StorageBackend`, `ToolDispatcher`, `MemoryStore`, `EventHandler`.
