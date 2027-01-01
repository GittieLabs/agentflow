# Using a Project in Your Browser

`agentflow serve` opens a [project](projects.md) in your browser. You can start workflows and agents, watch
each step, approve tools, stop a run, and read past ones.

![A run waiting for a person to approve an email](../images/browser-approval.png)

The page doesn't edit your agents or workflows. Change their files, and it updates by itself.

## Starting it

=== "Without Docker"

    ```bash
    pip install "gittielabs-agentflow[serve,anthropic]"
    cd my-project
    agentflow serve
    ```

    If port 8400 is in use, choose another with `--port`.

=== "With Docker"

    Put your API key in `.env`, then:

    ```bash
    cd my-project
    docker compose up --build
    ```

    `agentflow init` creates the files this needs. To add them to a project you already have, run
    `agentflow init --docker` in its folder. It never overwrites files.

    To use another port, set `AGENTFLOW_PORT` in `.env`.

Open the link that it shows. The link signs you in, and that browser stays signed in for this project. If
you run Docker in the background with `--detach`, `docker compose logs` shows the link.

Press Ctrl-C to stop. Runs that haven't finished are saved as interrupted, and tools waiting for approval
don't run.

## Runs

Choose a workflow or agent, fill in the message, and press **Run**. If the project has mistakes, the page
shows them, with how to correct them, instead of the button.

While it runs, each step shows whether it's waiting, running or done. Select a step to see its input, what
the model said, the tools it used, and its output. Closing the page doesn't stop the run.

Answers and outputs are shown with their Markdown formatting. **Show original** under an answer shows the text
as the model wrote it. Images aren't loaded, because a model could use an image's address to send private
information to another website. Links show which website they go to.

- **Stop** ends a run. A tool that is already running may still finish.
- **Run again** fills in the form with the same message, so you can change it first.
- Up to 10 runs can be going at once.
- **Past runs** lists the newest 50, including any started with `agentflow run`. You can watch those here
  too, but approve and stop them in their terminal. Older runs stay in `.agentflow/runs/`.

## How things are set up

Below the form, **How it's set up** shows the agent or workflow as its files are now, and names the file to
edit.

- **An agent** shows its model, its instructions, the shared text added to them, its tools and its limits.
  Tools that need your approval say so, and shared text that is only used for some messages shows its
  condition.
- **A workflow** shows each step: its agent or Python function, what it receives, whether it repeats, and
  what comes next.

In a run, each step links to its agent. A run doesn't keep the setup it used, so if you have edited the files
since, this shows your edited version.

API keys from `.env` are hidden if they appear in these files.

## Approving tools

When an agent wants to use a tool that [needs approval](projects.md#asking-before-a-tool-runs), the run waits
and the page shows the tool and its complete inputs. **Allow** runs it. **Deny** lets you give a reason,
which the agent sees.

A model chooses the inputs, so read them before you allow them. Invisible characters, and ones that change
the direction of text, are shown as codes such as `\u202e`, because they can disguise what an input says.

While the tab is in the background, its title shows when an approval is waiting, within about 15 seconds
(browsers may slow this to a minute).

There's no time limit. If you have the page open in two tabs, the first answer counts.

## After changing files

| Change | What to do |
|---|---|
| Agents, workflows, shared text, `agentflow.yaml` | Nothing. The next run uses them |
| Python files or `.env` | Restart. The page reminds you |
| A new version of AgentFlow | `pip install --upgrade gittielabs-agentflow`, or `docker compose build --no-cache`. Then start it again |
| `requirements.txt` | `pip install -r requirements.txt`, or `docker compose up --build` |

With Docker, "restart" means Ctrl-C and `docker compose up`.

## More about Docker

- The container can read your project, including `.env`, but can only write to `.agentflow/`. A tool that
  saves files elsewhere needs its own entry under `volumes` in `compose.yaml`.
- Your project and keys aren't copied into the image.
- To reach a program on your own computer, such as a local model, use `host.docker.internal` instead of
  `localhost`: `base_url: http://host.docker.internal:11434/v1`.
- On Linux, files are written by user 1000. If `id -u` or `id -g` shows another number, set `AGENTFLOW_UID`
  and `AGENTFLOW_GID` in `.env`.

## Who can use it

The page can run your tools and spend money on your API keys, so it's only available on your own computer,
to someone with the link.

- The link contains a token, stored in `.agentflow/token`. To replace it, which signs everyone out, delete
  that file and restart.
- Anyone who gets the link, or can read your files, can use the page. That includes other programs you
  run.
- Everyone who signs in can do everything. There are no separate accounts.

To use a project that is running on another computer, connect to it with SSH, then open the link as usual:

```bash
ssh -L 8400:127.0.0.1:8400 my-server
```

You can instead put it behind a web server that provides HTTPS, and start it with the name people will
use: `agentflow serve --allow-host agents.example.com`. The web server must pass on the original `Host`
header, and must not delay the response, because the page is updated through one that stays open.

Don't use `--host 0.0.0.0` on a shared network without HTTPS. The token would be sent unencrypted.
