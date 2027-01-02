# Connecting MCP Servers

Many services have an **MCP server**: an address that says which tools it has and what each one needs. You choose the tools that your agents can
use. You don't describe them yourself, as you do for [a web service](tools.md).

Start the page first, as in [Using a Project in Your Browser](browser.md). AgentFlow needs one more package for this. New Docker projects have
it. In others, the server's page says what to install.

## Add a server by its address

The service's documentation has its address, which often ends in `/mcp`. This one is for Microsoft's documentation, and needs no key:

1. Choose **New tool** in the sidebar, then **An MCP server**.
2. **What it's called:** `Microsoft Learn`.
3. **Address:** paste `https://learn.microsoft.com/api/mcp`.
4. Press **Look at its tools**. This connects to the server, and uses none of them.
5. Read what each tool does, and tick the ones you want. Nothing is ticked for you.
6. Press **Review and save**, then **Save**.
7. Choose one of its tools, and try it under **Try it**. This really uses it.
8. Open an agent, press **Edit**, tick the tool under **Tools**, and save.

When you run that agent, it asks before it uses the tool. You see what it wants to send, and to which server.

Choose only the tools that the agent needs. Each one is sent to the model with every message, so many of them cost more and make it harder to
pick the right one.

### With a key

Put the key in the project's `.env` file, with a name you choose, and restart:

```bash
LIBRARY_TOKEN=the key they gave you
```

In the server's form, press **Add a key** and write `LIBRARY_TOKEN` under **Variable**. Most servers want it in the header `Authorization`, after
`Bearer ` with a space, so the form starts with those. Then press **Look again**.

The key itself is never in a file, on the page or in a run, and it is removed from what the server answers before the model reads it.

If the page says that the server needs a key and its documentation mentions only signing in, AgentFlow can't use it yet.

## When a server changes its tools

A server can change what a tool does at any time. What the model is told is what you accepted, and it stays that way:

- **The server now says something else about a tool.** AgentFlow notices when a run first uses it, and doesn't use it. The run says so.
- **To see what changed,** open the server's page and press **Look again**. It shows what you accepted beside what the server says now.
- **If it's still what you want,** press **Accept this change**, then review and save.
- **The server no longer has a tool.** The page says which. Take it off the agents that use it, then untick it.

New tools never appear by themselves.

## What you can change

The description and inputs of a tool are the server's words, so they can't be changed. On the tool's own page you can change:

- its name, which also changes the agents that use it
- which parts of its answer the model reads, after you try it
- whether it asks a person before each use
- its time limit, which is 30 seconds until you change it, and at most 300

Deleting a server deletes its tools too. Neither can be deleted while an agent uses them.

## Before you connect a server

- **Someone else wrote those tools.** A description could tell a model to do something you don't want, such as sending along what it knows. Read the
  descriptions before you accept them.
- **"The server says it only reads" is what the server says.** AgentFlow doesn't check it, and it never decides whether a tool asks first.
- **The model reads what the server answers,** and that text could try to mislead it. Keep approval on for an agent's other tools.
- **A try is real.** If the tool places an order, trying it places an order.

## A server that is a program

Some servers are programs that run on your computer. Since a command can do anything that you can, the page can't add or change one. Someone who can edit
`agentflow.yaml` writes it there:

```yaml
servers:
  files:                      # its name, which its tools start with
    command: uvx
    args: [example-files-server==1.4.0, ./documents]
    env: [FILES_TOKEN]
```

| Setting | What it is |
|---|---|
| `command` | The program. It runs in the project's folder |
| `args` | What it is started with |
| `env` | The names of variables in `.env` that it gets. It gets no others, except for basic ones of your computer's, such as `PATH` and `HOME` |

Restart, and the server is in the sidebar. Choose its tools in the page, as for any other.

- **Write an exact version,** as in `==1.4.0` or `@1.4.0`. Without one, a new version runs as soon as its maker publishes it.
- **It can read and change every file that AgentFlow can.** That includes `.env`, except in Docker, where only `context/` and the history can be changed.
  Use only programs that you would install yourself.
- Each run starts its own, when an agent first uses it, and stops it when the run ends. If it stops halfway, that run doesn't start it again.

### In Docker

The program runs in the container, so it has to be there.

- **Python:** add the server and its exact version to `requirements.txt`, run `docker compose up --build`, and use the command that its documentation gives after
  installing it. `uvx` isn't in the container.
- **Node:** the container has no Node. Add this to the `Dockerfile`, above the line that copies `requirements.txt`, with the server you want:

    ```dockerfile
    RUN apt-get update && apt-get install --yes --no-install-recommends nodejs npm && npm install --global example-server@1.4.0
    ```

- **At an address on your own computer:** use `http://host.docker.internal:8000/mcp`, not `localhost`. Some servers refuse a name they don't know, and
  have a setting for the names they accept.

## What isn't possible yet

| | |
|---|---|
| Servers that need you to sign in with an account | They have no key to put in `.env` |
| Tools that ask you something halfway | The tool fails, and the model is told |
| Pictures, sound and files in answers | The model is told that they were left out |
| The older kind of connection, often at an address that ends in `/sse` | Ask for an address that ends in `/mcp` |

[The limits for web services](tools.md#what-isnt-possible) are the same: answers up to 1 MB, no redirects, and a key only over `https` unless the server is on
this computer or a private network. Nothing is tried again by itself.

## The files

A server with an address is a file in `context/tools/`, and so is each tool that you chose. Commit them.

`context/tools/library.server.md`:

```markdown
---
name: library
label: City library
address: https://library.example/mcp
keys:
  - variable: LIBRARY_TOKEN
    header: Authorization
    before: "Bearer "
---
Notes for people. The model doesn't read them.
```

`context/tools/library_search_books.tool.md`:

```markdown
---
name: library_search_books
label: Search the catalog
server: library
tool: search_books
schema:
  type: object
  properties:
    query: {type: string}
  required: [query]
approval: true
---
Search the catalog by title or author.
```

`schema` and the text below the settings are what you accepted from the server. If you change them by hand, they no longer match and the tool isn't used. Look
at the server in the page instead. `take`, `approval` and `seconds` work [as in other tools](tools.md#the-file).

`agentflow check` finds mistakes in these files without connecting to a server or starting one.

**Everyone who runs the project needs 0.24.0,** and the `mcp` extra: `pip install "gittielabs-agentflow[mcp]"`.
