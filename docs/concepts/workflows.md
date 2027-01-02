# Workflows

Workflows in AgentFlow are directed acyclic graphs (DAGs) of agent nodes. Each node executes an agent and can pass its output to downstream nodes. Nodes support sync, parallel, and async execution modes.

## Defining a Workflow

Workflows are defined in `*.workflow.md` files with YAML front-matter:

```markdown
---
name: research_pipeline
trigger: api
nodes:
  - id: research
    agent: researcher
    next: [summarize, analyze]
  - id: summarize
    agent: summarizer
    mode: parallel
    inputs:
      message: "research.text"
  - id: analyze
    agent: analyzer
    mode: parallel
    inputs:
      message: "research.text"
  - id: format
    agent: formatter
    inputs:
      summary: "summarize.text"
      analysis: "analyze.text"
---

Research pipeline with parallel processing.
```

## Workflow Configuration

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | `str` | *required* | Unique workflow identifier |
| `description` | `str` | `""` | Human-readable description |
| `trigger` | `str` | `"manual"` | `manual`, `api`, `cron`, `webhook` |
| `callable` | `bool` | `false` | Can be invoked by the orchestration layer |
| `nodes` | `list[Node]` | `[]` | Ordered list of DAG nodes |

## Node Configuration

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `id` | `str` | *required* | Unique node ID within the workflow |
| `agent` | `str` | *required\** | Name of the agent to execute |
| `handler` | `str` | `null` | Registered Python function name (alternative to `agent`) |
| `next` | `str \| list[str] \| null` | `null` | Downstream node(s) |
| `mode` | `str` | `"sync"` | [Execution mode](#execution-modes): `sync`, `parallel`, `async` |
| `onError` | `str` | `"continue"` | Failure handling: `continue`, `abort` |
| `inputs` | `dict[str, str]` | `{}` | Input mappings from upstream outputs |
| `foreach` | `str` | `null` | Dotted ref to a list artifact — runs the node once per item |
| `choose`, `paths`, `otherwise` | | | Make the node [a choice](#choosing-a-path), which has no `agent`, `handler`, `next`, `inputs` or `foreach` |

\* One of `agent`, `handler` and `choose` is required, and only one.

## Execution Modes

### Sync (default)

Nodes execute one at a time, in the order defined by the DAG:

```yaml
nodes:
  - id: step1
    agent: agent_a
    next: step2
  - id: step2
    agent: agent_b
```

### Parallel

Nodes marked as `parallel` that are ready at the same moment run together, as a group:

```yaml
nodes:
  - id: research
    agent: researcher
    next: [branch_a, branch_b]
  - id: branch_a
    agent: analyzer
    mode: parallel
    inputs:
      message: "research.text"
  - id: branch_b
    agent: summarizer
    mode: parallel
    inputs:
      message: "research.text"
```

Both `branch_a` and `branch_b` start as soon as `research` completes. Nothing else that becomes ready starts until the
whole group has finished.

### Async

An `async` node starts as soon as the nodes before it have finished, and doesn't hold up any others. Nodes that it leads
to still wait for it:

```yaml
nodes:
  - id: main_task
    agent: worker
    next: [notify, continue]
  - id: notify
    agent: notifier
    mode: async
  - id: continue
    agent: next_worker
```

`continue` doesn't wait for `notify` — only for `main_task`, its actual
dependency. `run()` still waits for `notify` to finish (and captures its
result and any error) before returning, even though nothing in the DAG
depends on it; it just doesn't block sibling nodes along the way.

### Mixing modes

`sync` and `parallel` nodes hold up everything that becomes ready while they run, including `async` nodes. Here,
`after` needs only `quick`:

```yaml
nodes:
  - {id: start, agent: planner, next: [quick, slow]}
  - {id: quick, agent: a, mode: async, inputs: {message: start.text}, next: after}
  - {id: slow, agent: b, inputs: {message: start.text}}  # No mode, so it's sync
  - {id: after, agent: c, mode: async, inputs: {message: quick.text}}
```

If `quick` takes 0.1 seconds and `slow` takes 0.6, `after` starts after 0.6 seconds. With `mode: async` on `slow` too, it
starts after 0.1. So for the most overlap, make every node on both branches `async`, and use `sync` only for nodes that
must not run at the same time, such as two that change the same file.

## Error Handling

By default, a node that raises doesn't abort the workflow — its failure is
captured into that node's own `NodeOutput` (`text` describing the error,
`metadata={"error": True}`) and the rest of the DAG keeps running. This is
what lets a pipeline degrade gracefully instead of an unrelated node's bug
taking down an otherwise-successful run. It also means a downstream handler
reading a node's output needs to check `metadata.get("error")` rather than
assuming a result implies success.

Set `onError: abort` on a specific node to opt out of that for failures that
should actually stop the workflow:

```yaml
nodes:
  - id: validate_input
    agent: validator
    onError: abort
  - id: process
    agent: worker
```

When `validate_input` raises, `WorkflowExecutor.run()` raises
`WorkflowNodeError` instead of returning — `process` never runs. The
original exception is available as `WorkflowNodeError.original` (also set
as `__cause__`), and `WorkflowNodeError.node_id` names the node that failed.
This applies uniformly across `sync`, `parallel`, `async`, and `foreach`
nodes.

## Input Mappings

The `inputs` field controls what each node receives as its message.  There are three distinct patterns, applied in priority order.

### Pattern 1 — Single message (`message` key)

Route one upstream output directly as the message.  Use this for most linear
pipeline steps where the node has a single predecessor.

```yaml
- id: summarize
  agent: summarizer
  inputs:
    message: "research.text"      # passes research node's text output
```

### Pattern 2 — Named inputs (any keys except `message`)

When a node needs output from **multiple** upstream nodes, use named keys.
Each key is resolved in YAML-definition order and delivered as a labeled
section:

```yaml
- id: report
  agent: report_writer
  inputs:
    analysis: "analyze.text"
    summary: "summarize.text"
```

The agent receives a single message containing both inputs, clearly labeled:

```
[analysis]
<content from analyze node>

[summary]
<content from summarize node>
```

Write the agent's system prompt to reference these sections by label name —
for example: *"You receive two labeled sections: [analysis] and [summary]..."*

> **Important:** the `message` key takes priority.  If `message` is present,
> all other keys in the same `inputs` block are ignored.  Never mix `message`
> with named keys in the same node.

### Pattern 3 — No inputs defined

The node receives the workflow's initial message.  Use this only for the
**first nodes** in a pipeline.  If there are several, each one receives it.  Non-entry nodes with no `inputs` defined will
receive an empty message.

Any node can also take the workflow's initial message as `__initial__.text`, such as `message: "__initial__.text"`.

```yaml
- id: research        # entry node — receives the initial workflow message
  agent: researcher
  next: [analyze, summarize]
```

### Reference syntax

Input values use dot notation to reference prior node outputs:

```yaml
inputs:
  data: "research.text"            # text output from the 'research' node
  leads: "extract.artifacts.leads" # named artifact from the 'extract' node
```

Supported reference forms:

- `<node_id>.text` — the node's full text response
- `<node_id>.artifacts.<key>` — a named artifact produced by the node
- `__initial__.text` — the message that the workflow was started with

The `node_id` can be **any previously completed node**, not just a direct DAG
predecessor.  The executor passes all completed outputs to each node, so you
can reference a grandparent or sibling node directly.  That said, always add
the corresponding DAG edge (`next:` entry) so the execution order is
guaranteed.

An input can also be plain text, such as
`task: "Compare these. Then summarize."`, which reaches the agent unchanged.

> **Important:** a single word with a full stop inside it, such as
> `report.pdf` or `https://example.com`, is still read as a reference and
> reaches the agent blank. So is text with `.text` or `.artifacts` straight
> after its first word or words. `agentflow check` reports both. Before
> 0.14.0, any text containing a full stop reached the agent blank.

## Code Handler Nodes

Handler nodes run a registered Python function instead of an LLM call. Use them for deterministic processing steps — data transformation, validation, formatting — where an LLM is unnecessary.

### Defining a handler node

Set `handler: <name>` on the node instead of `agent: <name>`:

```yaml
nodes:
  - id: extract
    agent: extractor
    next: [normalize]
  - id: normalize
    handler: normalize_text
    inputs:
      message: "extract.text"
    next: [report]
  - id: report
    agent: reporter
    inputs:
      message: "normalize.text"
```

### Implementing a handler function

A handler is an async function with signature `(message: str, prior_outputs: dict) -> NodeOutput`:

```python
from agentflow.types import NodeOutput

async def normalize_text(message: str, prior_outputs: dict) -> NodeOutput:
    cleaned = message.strip().lower()
    return NodeOutput(
        node_id="normalize",
        agent_id="normalize_text",
        text=cleaned,
    )
```

### Registering handlers with WorkflowExecutor

Pass a `handlers` dict to `WorkflowExecutor`:

```python
executor = WorkflowExecutor(
    config=wf_config,
    runner_factory=runner_factory,
    handlers={"normalize_text": normalize_text},
)
```

Handler nodes support all the same `inputs` patterns as agent nodes, including named inputs with labeled sections.

Handler nodes emit a `HANDLER_RESULT` event after execution so observers (e.g. asset collectors) can react to handler outputs the same way they react to `TOOL_RESULT` events.

## Foreach Iteration

A node with `foreach` set runs its body once per item in a list artifact from a prior node. Results are collected into `artifacts["results"]` on the node's output. This is heavily utilized when parsing batched data like lists of contracts, lists of candidates to review, or parallel document summaries.

### Defining a foreach node

```yaml
nodes:
  - id: extract
    handler: produce_list
    next: [process]
  - id: process
    agent: item_processor
    foreach: "extract.artifacts.items"
```

### Loop variables

Each iteration receives these variables injected into its message:

| Variable | Description |
|----------|-------------|
| `loop_item` | The current item value |
| `loop_index` | Zero-based iteration index |
| `loop_total` | Total number of items |
| `loop_prior_results` | Results accumulated so far in this foreach run |

### Combining handler and foreach

A handler node can also use `foreach` — the handler function is called once per item:

```yaml
- id: batch_transform
  handler: transform_item
  foreach: "source.artifacts.items"
```

```python
async def transform_item(message: str, prior_outputs: dict) -> NodeOutput:
    # message contains the loop variables for this iteration
    return NodeOutput(node_id="batch_transform", agent_id="transform_item", text=message.upper())
```

If the foreach reference resolves to `None` or an empty list, the node is skipped and returns an empty result rather than raising an error.

For a comprehensive real-world example, see the [Foreach Iteration Guide](../guides/foreach-workflow.md).

## Choosing a path

A node with `choose` sends the run one way or another, by what earlier nodes gave back. It uses no model. To let a model decide, put an
agent before it that [returns](../api/config.md#returns) one of a list, as `sort` does here:

```markdown
---
name: Support
nodes:
  - id: sort
    agent: sort
    next: which_team
  - id: which_team
    choose: first              # or every
    paths:
      - when:
          value: sort.artifacts.team
          is: [billing]
        to: refund
      - name: Large or urgent
        when:
          - value: sort.artifacts.amount
            above: 100
        to: [look_up, tell_sam]
    otherwise: reply           # or [], which ends it there
  - id: refund
    agent: refund
    inputs: {message: __initial__.text}
    next: reply
  - id: look_up
    agent: look_up
    inputs: {message: __initial__.text}
    next: reply
  - id: tell_sam
    handler: tell_sam
  - id: reply
    agent: reply
    inputs: {asked: __initial__.text, refund: refund.text, found: look_up.text}
---
```

- **`choose: first`** takes the first path that fits, in order. **`every`** takes each path that fits.
- **`when`** is a rule or a list of rules, and all of them have to fit. **`to`** is one node or several, or `[]` for none.
- **`otherwise`** is where to go if no path fits. It always has to be given.
- **`name`** is what the page writes on the path's line. Without one, it writes the rule.

Each rule has a `value`, written as in `inputs`, and one test:

| Test | Fits if the value |
|---|---|
| `is`, `is_not` | Is one of these, or none of them. For text, capitals and spaces around it don't matter |
| `above`, `at_least`, `below`, `at_most` | Is a number like that |
| `contains` | Is text with this somewhere in it, whatever its capitals. `refund` also fits "not a refund" |
| `has_items` | Is a list with items, or without any for `has_items: no` |
| `left_out: yes` | Was left out, or its node wasn't on the chosen path. No other test fits then |

### Which nodes run

A node runs if **at least one line into it was taken**. It waits until each node before it has finished, or is known not to run. So a node
after two paths waits only for those that were taken, and a node that only follows from a path that wasn't chosen doesn't run. A node that an ordinary
line also leads to always runs.

- With several named inputs, the node gets those from nodes that ran. The others are left out, with their labels.
- If everything that it takes from other nodes is missing, the node fails, and says which node wasn't on the chosen path.
- A Python function that reads all earlier outputs also finds each choice there, with a text such as "Took billing", but no nodes that didn't run.
- `run()` returns only the nodes that ran. The result's `skipped` has the names of the others.

If a choice can't be made, the run stops with a `WorkflowNodeError`, whatever `onError` says. That happens if the node it looks at failed, if a
result that wasn't promised is missing, or if a value doesn't suit the test, such as text for `above`. `otherwise` is for
answers that fit no path, not for missing ones. 0.24.0 and earlier refuse a workflow that has a choice.

`agentflow check` finds rules that can't fit, paths that are never taken, and nodes that take something from a node that doesn't always run.

## WorkflowDAG

`WorkflowDAG` validates and provides traversal over the node graph:

```python
from agentflow import WorkflowDAG, ConfigLoader

loader = ConfigLoader("./context")
loader.load()
config, _ = loader.get_workflow("research_pipeline")

dag = WorkflowDAG(config)
entry = dag.entry_node()  # First node in the workflow
```

## WorkflowExecutor

`WorkflowExecutor` runs a complete workflow from start to finish:

```python
from agentflow import (
    WorkflowExecutor, ConfigLoader, AnthropicProvider,
    ToolRegistry, SessionManager, FileSystemStorage, EventBus,
)

loader = ConfigLoader("./context")
loader.load()

executor = WorkflowExecutor(
    loader=loader,
    llm=AnthropicProvider(),
    tools=ToolRegistry(),
    sessions=SessionManager(FileSystemStorage("./data")),
    storage=FileSystemStorage("./data"),
    events=EventBus(),
)

outputs = await executor.run(
    message="Research quantum computing advances",
    session_id="session-123",
)

for output in outputs:
    print(f"Node: {output.node_id}")
    print(f"Agent: {output.agent_id}")
    print(f"Text: {output.text[:200]}")
```

`outputs` is a list of `NodeOutput` objects, one per node executed.

## NodeRunner

`NodeRunner` handles execution of a single node. It:

1. Loads the agent configuration
2. Assembles the context (system prompt + shared context files + upstream summaries)
3. Runs the agent with the tool loop
4. Writes scratchpad and summary files
5. Returns a `NodeOutput`

## Events

Workflow execution emits events through the `EventBus`:

| Event | When |
|-------|------|
| `WORKFLOW_STARTED` | Workflow execution begins |
| `WORKFLOW_COMPLETED` | Workflow execution finishes |
| `NODE_STARTED` | A node begins execution |
| `NODE_COMPLETED` | A node finishes execution |

## Orchestration vs Static Workflows

For complex tasks that require dynamic planning, the orchestration layer builds on workflows. While `WorkflowDAG` operates on a predefined graph (e.g. static, repeated operational tasks like generic resume digestion), orchestration makes sense when the tasks are highly variable. You might need to select from a suite of tools, retrieve dynamic context iteratively, and spawn arbitrary agents.

The orchestration layer introduces:
- `ComplexityClassifier` -- determines whether a request needs a single agent or a multi-step dynamic plan
- `Plan` / `PlanStep` -- typed representations of multi-step execution plans created by an autonomous planner
- `DAGExecutor` -- executes plans by resolving inter-step dependencies and running independent steps concurrently

```python
from agentflow import ComplexityClassifier, DAGExecutor

classifier = ComplexityClassifier(llm=provider)  # any LLMProvider

if await classifier.classify(message) == "COMPLEX":
    plan = await make_plan(message)  # your planner agent; returns a Plan
    result = await DAGExecutor().execute(plan, runner=run_workflow)
```

`run_workflow` is your own async function. It takes a workflow name and a message, and returns the
result text. `classify()` returns `"SIMPLE"` or `"COMPLEX"`, and falls back to `"SIMPLE"` with a
logged warning if the model call fails.
