# Roadmap: everything a workflow can do, in the browser

**Status:** Keith chose drawing before routing, so the order below stands. Each release still needs its own design
and approval.

**Goal:** a technical person who doesn't write Python can build, understand and run any workflow AgentFlow
supports. The page gains features in an order where each release is useful alone and nothing is built twice.

## Where things stand

| Ability | Engine | See it | Edit it |
|---|---|---|---|
| Steps, branches, joins | Yes. A join waits for every step before it | Yes | 0.18.0, in forms |
| Inputs: outputs, named results, fixed text | Yes | 0.19.0, in the diagram | 0.18.0 |
| Repeat for each item | Yes, one item at a time | 0.19.0, with the list's name | 0.18.0 |
| Run steps in turn, or `parallel` | Yes | 0.19.0 | 0.18.0 |
| `async` steps | Yes | 0.19.0 | 0.19.0 |
| Stop or carry on after a failure | Yes | No | 0.18.0 |
| Approve a tool | Yes | Yes | 0.17.0, on the agent |
| Draw steps and connections | Not needed | | No |
| Agents that return lists or named values | No. Only Python functions can | | |
| Choose a path (routing) | **Not inside a workflow.** Rules and a model can choose an agent for a message, but only from Python | | |
| Pause for a person | Only to approve a tool | | |
| Retry, or a time limit for a step | No. Agents have a time limit | | |
| Repeat several items at once | No | | |
| A workflow as a step | No. `callable` is read but does nothing | | |
| Start from a schedule, web request or API | No. `trigger` is read but does nothing | | |
| Sessions and memory | From Python. Project runs start afresh each time | | |

So the page is close to covering today's engine. Most of this roadmap is the engine and the page growing together.

## What "parallel" means today

Measured with four steps. `quick` (0.1 s) and `slow` (0.6 s) can both start at once, `after` needs only `quick`,
and `join` needs `slow` and `after`. This is when each started:

| Mode | quick | slow | after | join |
|---|---|---|---|---|
| `sync` | 0.0 | 0.1 | 0.7 | 0.8 |
| `parallel` | 0.0 | 0.0 | **0.6** | 0.7 |
| `async` | 0.0 | 0.0 | **0.1** | 0.6 |

With `parallel`, one slow branch holds up the next step of every other branch. With `async`, each step starts as
soon as the steps before it finish, and joins still wait. `async` is what people expect "parallel" to mean. It is not
"start it and forget it": the run doesn't end until it is done.

**Proposal:** the page offers two choices, **In turn** and **As soon as it's ready** (`async`). Files with `parallel`
keep it, and the page explains it. The engine doesn't change.

## How the diagram shows it

| Idea | Shown as |
|---|---|
| What kind of step it is | A symbol and word: agent, Python function, later choice, person, workflow |
| Order | A line |
| Passing data | The same line with a label: the name of what is passed. Order without data is a thin, dashed line |
| Data from a step further back | A faint line, shown when either step is selected |
| Starts as soon as it's ready | No mark, as the usual case. **In turn** steps are numbered in their order |
| Join | "Waits for 3" where lines meet |
| Repeat | A stacked box: "For each of `items`" |
| Choice | One labelled line for each answer. In a run, paths not taken are grey and say "Not chosen" |
| Time | After a run, a second view with a bar for each step, so waiting is visible |

Words always accompany colour and line style.

## The canvas, and what other apps use

Checked in their source on 31 December 2026:

| App | Diagram library | Licence |
|---|---|---|
| Langflow | `@xyflow/react` | MIT |
| Dify | `reactflow`, its older name | Its own, based on Apache 2.0 |
| Activepieces | `@xyflow/react` | Mixed |
| Sim | `@xyflow/react` | Apache 2.0 |
| n8n | `@xyflow/vue`, the same library for Vue | Sustainable Use: not for selling or paid distribution |
| Flowise | `reactflow` | Mixed. Archived in 2026 |

AgentFlow already uses `@xyflow/react` (MIT), so the library isn't the limit: most of its features are turned off. Three
options:

1. **Turn on more of the library we have (recommended).** Files stay the source of truth, and the forms, checks and
   versions from 0.17.0 and 0.18.0 keep working.
2. **Embed or fork another app.** Each has its own workflow format and engine, so AgentFlow's files would have to be
   translated both ways, and some licences limit what can be done.
3. **Export to another app.** Could be useful later for moving a workflow, but it isn't a way to edit one.

Canvas controls come in 0.19.0, because reading a large workflow needs them before drawing does. 0.18.0 already limits
dragging to the diagram and lets it be made taller.

## Releases

Each needs its own short design and plan.

### 0.19.0: See what really happens
Diagram marks for data, order, joins, repeats and timing. A time view for runs. Select a line in a run to read what
was passed along it. Edit `async` with the two choices above.
Canvas controls: zoom, show all, fill the window, and an overview map for large workflows.
**Why first:** no engine changes, completes today's engine, and settles how things look before they can be drawn.

### 0.20.0: Draw it
Drag from one step to another to connect them, drop a line to remove it, add a step from a palette or from **+** on a
line, and undo. Connecting also passes the output, and the line's form says what is passed. The layout stays automatic,
so files need no positions. Everything still works from the keyboard and the forms.
**Why second:** it edits the same changes that 0.18.0 already sends, so the risk is only in the page.

### 0.21.0: Name what comes out
An agent can declare what it returns: text, a choice from a list, yes or no, a number, or a list. Later steps choose from
those names instead of typing them. Python functions can declare theirs too.
**Why before routing:** choosing a path by searching an agent's prose is unreliable. It also lets a non-developer
make a list to repeat over, which needs Python today.

### 0.22.0: Choose a path
A choice step sends the run down one path or several, by rules on named values, or by asking a model. There is always an
"otherwise" path. A join waits only for paths that were taken.
**Hardest engine work here:** skipped steps, what a join receives when a path wasn't taken, and checks that find a source
that may not exist.

### 0.23.0: Wait, and recover
A step that waits for a person to approve, choose or type something. Retries and time limits for steps. Repeat several
items at once, with a limit. Waiting for days needs runs that survive a restart, which has to be designed first.

### 0.24.0: Reuse and start by itself
Use a workflow as a step (`callable`). Start from an API call or web request, then a schedule (`trigger`). Needs access
keys that aren't a person's sign-in link.

### Later: conversations
Sessions, memory, and routing messages between agents and workflows (`router.prompt.md`, domains). These are about an
application, not one workflow, so they need their own page and design.

## When something counts as covered

All of these, for each ability: the engine does it, the diagram shows it, it can be edited by mouse and by keyboard, a
run shows what it did, `agentflow check` explains mistakes in it, and the guide describes it. The table above is updated
with each release. An ability the page doesn't know is always kept in the file and shown, never dropped.

## Decisions needed

1. **Layout:** automatic only, or saved positions. Saved positions need a second file beside each workflow.
2. **Timing:** two choices in the page, as above, or all three of the engine's modes.
