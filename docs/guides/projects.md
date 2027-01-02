# Projects and the Command Line

A project is a folder of config files and Python tools. The `agentflow` command checks it and runs it,
so you don't have to write code that loads files, connects to a model and registers tools.

```bash
pip install "gittielabs-agentflow[anthropic]"
export ANTHROPIC_API_KEY="sk-ant-..."

agentflow init my-project
cd my-project
agentflow check
agentflow run article "The history of tea"
```

`init` uses the provider whose key is set. To choose one yourself, add `--provider` with `anthropic`,
`openai`, `openai-responses` or `google`. The two OpenAI providers also need `--model`. It never
overwrites files.

To do the same in your browser, see [Using a Project in Your Browser](browser.md).

## What's in a project

```
my-project/
  agentflow.yaml              settings for the whole project
  .env                        your API keys (never commit this)
  requirements.txt            Python packages your tools need
  Dockerfile, compose.yaml    for running it in Docker (optional)
  tools/
    text.py                   functions agents can call
  context/
    agents/                   one file per agent
    shared/                   text that agents have in common
    workflows/                one file per workflow
    domains/                  one file per domain, if you have any
    router.prompt.md          where messages go first
  .agentflow/runs/            history, created when you run something
```

Agents, workflows and shared text work as described in [Context Files](../concepts/context-files.md) and
[Workflows](../concepts/workflows.md). Domains and the router are for [asking the project](asking.md). Memory files
aren't used when running a project.

## Settings

```yaml
name: My project
provider: anthropic
model: claude-sonnet-5-6

context: context              # optional: another folder for agents and workflows
providers:                    # optional: other services
  local:
    type: openai
    base_url: http://localhost:11434/v1
    api_key_env: LOCAL_API_KEY

servers:                      # optional: programs that offer tools
  files:
    command: uvx
    args: [example-files-server==1.4.0, ./documents]
    env: [FILES_TOKEN]
```

The programs under `servers` are explained in [A server that is a program](servers.md#a-server-that-is-a-program).

`provider` and `model` are for agents that don't name their own. An agent that names only a model uses
the project's provider. An agent that names a different provider must also name a model. If nothing says
which model to use, that's an error. AgentFlow doesn't pick one for you.

Keys come from `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `GEMINI_API_KEY`, either in `.env` or already set
in your environment, which wins. For your own services, `api_key_env` is the *name* of the variable
holding the key. Leave it out if the service doesn't need one. Your OpenAI key is never sent to a
`base_url` unless you name its variable.

## Tools

Mark a function with `@tool` in any file in `tools/`, and list its name in an agent's `tools`:

```python
from typing import Annotated

from agentflow import tool


@tool(label="Search documents")
async def search_documents(
    query: Annotated[str, "What to look for"],
    limit: Annotated[int, "Most results to return"] = 20,
) -> str:
    """Search the document library."""
    ...
```

```markdown
---
name: researcher
tools: [search_documents]
---
```

- The model sees the function's name, its docstring, and its inputs from the type hints. People see
  `label`.
- Inputs are checked before your function runs. If they don't fit, the model is told why.
- Functions can be `async` or ordinary. Ordinary ones run in a thread, so they don't hold up other steps.
  One still running when you stop the program is cut off.
- Return text, or anything that can be converted to JSON.
- An agent gets only the tools it lists. **An agent that lists none gets none.** This is different from
  using `AgentExecutor` yourself, where it gets all of them.
- Files that start with `_` aren't searched for tools. Use them for shared code, with
  `from tools._client import connect`.
- With the `agentflow` command, tools can read keys from `.env` with `os.environ`. From Python, load them
  yourself first, with `dotenv.load_dotenv("my-project/.env")`.

To call a web service without writing a function, [make a tool for it](tools.md) in `context/tools/`. To use tools that someone else offers, [connect an
MCP server](servers.md).

`@handler` marks a function for a workflow's `handler` steps. It takes the message and earlier outputs,
and returns text, a `NodeOutput`, or nothing:

```python
from agentflow import handler


@handler
def tidy(message, prior_outputs):
    return message.strip()
```

A function can also say which named results it gives back. People then choose them in the page, and `agentflow check` finds steps
that use a name that doesn't exist. Return a dict with exactly those names:

```python
from typing import Annotated, TypedDict


class Order(TypedDict):
    customer: str
    total: float


@handler(returns={"orders": list[Order], "warning": Annotated[str | None, "Only if some are missing"]})
def read_orders(message, prior_outputs):
    return {"orders": [{"customer": "Ada", "total": 12.5}], "warning": None}
```

- Types can be `str`, `int`, `float`, `bool`, `Literal["a", "b"]`, `list[str]`, or a list of a `TypedDict`. Add `| None` for one that can be left out.
- The values are checked. If one is missing or has the wrong type, the step fails and says why.
- To set the step's output yourself, return a `NodeOutput` with the values in `artifacts`.

Agents have the same in their files. See [Agent Config](../api/config.md#returns):

```yaml
returns:
  title: text
  sections:
    kind: list
    each: {heading: text, words: number}
```

Your functions read both from earlier steps, such as `prior_outputs["plan"].artifacts["title"]`. Renaming a result in the page
changes the workflows that use it, but not your code.

## Asking before a tool runs

```python
@tool(label="Send email", needs_approval=True)
def send_email(to: str, body: str) -> str:
    """Send an email."""
```

`agentflow run` shows the tool and its complete inputs, and runs it only if you answer `y` or `yes`. If
there's no terminal to ask in, such as in a scheduled job, the tool is denied and the agent is told.

An agent's `require_approval` setting can add approval for other tools. It can't remove it from a tool
that has `needs_approval=True`.

## Checking a project

`agentflow check` reports problems without calling a model:

```
error    context/agents/writer.prompt.md  (maxTokens)
         'maxTokens' isn't a setting, so it would be ignored.
         Did you mean 'max_tokens'?

1 error
```

It finds misspelled settings, missing agents, tools, steps and files, tools that don't load, steps that
would get no input, choices that can't work, domains and rules that lead nowhere, and `{{names}}` that nothing fills in. It exits with 1 if there are errors, so you can
use it in CI. A missing API key is only a warning there. `agentflow run` makes the same checks. It
doesn't start if there is an error in `agentflow.yaml`, in the Python files, or in anything the run uses.

## Running

```bash
agentflow run article "The history of tea"
agentflow run --agent writer "The history of tea"
agentflow run article "The history of tea" --var tone=formal --project ../other-project
```

- `--agent` runs one agent by itself.
- `--var` fills in `{{tone}}` in prompts and shared text. `{{date}}` is always today's date.
- The answer goes to standard output and everything else to standard error, so
  `agentflow run ... > answer.md` saves just the answer.
- If a workflow has several final steps, each one's answer has a heading.
- If it [chooses a path](../concepts/workflows.md#choosing-a-path), it prints which one it took and why. The answer comes from the last steps that ran.

| Exit code | Meaning |
|---|---|
| 0 | Completed |
| 1 | Failed, or completed with a step that failed, or `project.py` failed while closing |
| 2 | Didn't start, because of a mistake in the project or the command |
| 130 | Stopped with Ctrl-C |

### Asking

`agentflow ask "I was charged twice"` chooses the agent or workflow that suits a message, and runs it. `agentflow ask --where` only chooses. The project needs at least
one domain. See [Asking the Project](asking.md).

## Run history

Each run is saved in `.agentflow/runs/`, in a folder of its own:

- `run.json` has the message, answer, status, tokens used, and each step's input, output and conversation.
- `events.jsonl` has everything that happened, in order.

In a Git repository, `run.json` also lists the files that the run used and the commit each was in.

These contain your prompts and whatever your tools returned. They are readable only by you and ignored by
git. API keys are replaced with `[hidden]`: the ones your providers use, and variables whose names end in
`_KEY`, `_TOKEN`, `_SECRET` or `_PASSWORD`. Other private information is not hidden. Nothing is deleted
automatically. To remove a run, delete its folder.

## Connecting to other systems

If your tools need something opened first, such as a database, add `project.py`:

```python
from contextlib import asynccontextmanager


@asynccontextmanager
async def setup(project):
    db = await connect()
    project.add_tools(existing_registry)    # a ToolRegistry, or any other dispatcher
    project.add_handler("save", db.save)
    yield
    await db.close()
```

The part before `yield` runs before the first run, and the rest when the program ends, even after an
error. `agentflow check` doesn't run it, because it may connect to real systems, so tools it adds are
reported as warnings. To include it, use `agentflow check --setup`.

## From Python

```python
import asyncio

from agentflow import Project


async def main():
    async with Project("my-project") as project:
        run = await project.start("article", "The history of tea")
        record = await run.wait()
        print(record.status, record.answer)


asyncio.run(main())
```

`start` also takes `kind="agent"`, `variables`, `approve` (as in
[Agentic Loop](agentic-loop.md)) and `on_event`, which is called with each event after it's saved. It
raises `ProjectError` if something the run uses has errors. `run.cancel()` stops a run, and `project.runs` reads
earlier ones. `ask` and `where` are in [Asking the Project](asking.md#from-python).

Config files are read again for each run. Python files and `.env` are read once, when you create the
`Project`. Python loads each project's files as modules called `tools` and `project`, replacing any others with
those names. If your own program has modules with those names, run the project in a separate process.
