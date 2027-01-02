# Roadmap: everything a workflow can do, in the browser

**Status:** Keith chose drawing before routing. On 31 December 2026 Keith asked for tools, domains, Git versions and a
better sidebar too. They are placed below as a proposal, so releases after 0.20.0 have new numbers. Each release still
needs its own design and approval. 0.17.0 to 0.24.0 are published. On 1 January 2027
MCP servers moved from 0.23.0 to 0.24.0, and later releases down by one.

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
| Draw steps and connections | Not needed | | 0.20.0 |
| Agents that return lists or named values | Yes, since 0.22.0 | 0.22.0, in the diagram and in runs | 0.22.0, on the agent |
| Choose a path (routing) | **Not inside a workflow.** Rules and a model can choose an agent for a message, but only from Python | | |
| Pause for a person | Only to approve a tool | | |
| Retry, or a time limit for a step | No. Agents have a time limit | | |
| Repeat several items at once | No | | |
| A workflow as a step | No. `callable` is read but does nothing | | |
| Start from a schedule, web request or API | No. `trigger` is read but does nothing | | |
| Send a message to the right domain, then agent or workflow | Yes (`router.prompt.md`, `*.domain.md`), but only from Python. Project runs don't use it | No | No |
| Tools: Python functions | Yes, with `@tool` in `tools/`. Any agent can use them | 0.23.0, each with its own page | In Python |
| Tools: a web service | Yes, since 0.23.0, from a file in `context/tools/` | 0.23.0 | 0.23.0 |
| Tools: MCP servers | Yes, since 0.24.0, from a file in `context/tools/`, or a program in `agentflow.yaml` | 0.24.0 | 0.24.0. Programs only in the file |
| Which version of a file is in Git | Yes, read only | 0.21.0, with what to commit | |
| Two agents or workflows with one name | No. It is a mistake, and a project runs neither. From Python, only the last file is used | 0.21.0, both are listed | 0.21.0, to rename or delete one |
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
Drag from one step to another to connect them, press a line to change or remove it, add a step from **+** on a line or
beside a step, and undo. Connecting also passes the output, and the line's form says what is passed. The layout stays automatic,
so files need no positions. Everything still works from the keyboard and the forms.
**Why second:** it edits the same changes that 0.18.0 already sends, so the risk is only in the page.

### 0.21.0: Find your way, and know what to commit
**Sidebar.** Workflows, agents, shared text and past runs become sections that can be closed, with how many each has, and
stay as they were left. A search box finds by name, description or file once a list is long. Under each name is a short
line to tell similar ones apart: its description, or its file when two are alike.

**Same names.** When two files use one name, both are listed with their files and the mistake, instead of one hiding the
other. They still can't both be used: a step or router that says `writer` has to mean one agent. Domains (0.26.0) could
allow one `writer` in each domain, which is decided there.

**Git.** Every agent, workflow and shared text shows where it stands, in words with the short SHA:
"Committed in `a1b2c3d`", "Changed since `a1b2c3d`" or "Not in Git yet". The sidebar marks those that aren't committed, and after saving
the page says which files to commit, with the command to copy. A run keeps the SHA of each file that it used, and whether
it had changes, so a result can be traced to a version. The page only reads Git. It never commits. Without Git
it says nothing, so new Docker projects will include it. See the [design](2027-01-01-release-0.21.0-design.md).
**Why here:** no engine changes, it is small, and every later release adds more things to the lists.

### 0.22.0: Name what comes out
An agent can declare what it returns: text, a choice from a list, yes or no, a number, or a list. Later steps choose from
those names instead of typing them. Python functions can declare theirs too. See the
[design](2027-01-01-release-0.22.0-design.md).
**Why before tools and routing:** a tool's inputs and output are described the same way, and choosing a path by searching
an agent's prose is unreliable. It also lets a non-developer make a list to repeat over, which needs Python today.

### 0.23.0: Make and share tools
A Tools section beside agents. A tool is made once and any agent can use it, and each tool shows who uses it. Two kinds: a
**Python function**, which the page shows and can try but not edit, and a **web service**, which someone who doesn't write code
connects with an address, inputs, a key's name, and the parts of the answer to give back. New web service tools ask for approval
before each use until someone turns that off. See the [design](2027-01-01-release-0.23.0-design.md).
**Why here:** inputs are described as in 0.22.0, and a non-developer can't give an agent a new ability today.

### 0.24.0: Tools from MCP servers
An address, or a command to start a server. Its tools are then listed to choose from, and each works like the other tools. This
was part of 0.23.0, and was moved out because it has risks of its own: other people's tools, and commands that run on the computer.
In its [design](2027-01-01-release-0.24.0-design.md), only `agentflow.yaml` can have a command, a tool which its server changed stops until
someone has looked, and servers that need you to sign in with an account come later.

### 0.25.0: Choose a path
A choice step sends the run down one path or several, by rules on named values, or by asking a model. There is always an
"otherwise" path. A join waits only for paths that were taken. In its [design](2027-01-01-release-0.25.0-design.md), which
waits for approval, a model is asked by an ordinary agent before the choice, and every step can use the run's message.
**Hardest engine work here:** skipped steps, what a join receives when a path wasn't taken, and checks that find a source
that may not exist.

### 0.26.0: Separate into domains
A message goes to the right domain, such as sales or support, and then to an agent or workflow in it. The engine has both levels
already, so this brings them into projects: a page for each domain with its description, members and shared text, a diagram of
where messages can go, and a way to try a message and see what was chosen and why. "Ask the project" becomes a choice beside
running one agent. The sidebar can group by domain.
**Different from 0.25.0:** that chooses the next step inside one workflow. This chooses which workflow or agent answers.
**To decide in its design:** whether an agent can be in several domains, and whether two domains can each have an agent with the same
name.

### 0.27.0: Wait, and recover
A step that waits for a person to approve, choose or type something. Retries and time limits for steps. Repeat several
items at once, with a limit. Waiting for days needs runs that survive a restart, which has to be designed first.

### 0.28.0: Reuse and start by itself
Use a workflow as a step (`callable`). Start from an API call or web request, then a schedule (`trigger`). Needs access
keys that aren't a person's sign-in link.

### Later: conversations
Sessions and memory. These are about an application, not one workflow, so they need their own page and design.

## When something counts as covered

All of these, for each ability: the engine does it, the diagram shows it, it can be edited by mouse and by keyboard, a
run shows what it did, `agentflow check` explains mistakes in it, and the guide describes it. The table above is updated
with each release. An ability the page doesn't know is always kept in the file and shown, never dropped.

## Decisions needed

The first two were settled in 0.19.0 and 0.20.0: two choices, and automatic layout only.

1. **Layout:** automatic only, or saved positions. Saved positions need a second file beside each workflow.
2. **Timing:** two choices in the page, as above, or all three of the engine's modes.
3. **Order after 0.23.0:** as above, or domains sooner. They don't depend on anything before them.
