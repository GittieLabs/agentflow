# Using a Project in Your Browser

`agentflow serve` opens a [project](projects.md) in your browser. You can start workflows and agents, watch
each step, approve tools, stop a run, and read past ones. You can also create and change agents and
workflows.

![A run waiting for a person to approve an email](../images/browser-approval.png)

If you change the files yourself, the page updates by itself.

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

## Finding things

The sidebar lists workflows, agents, shared text and past runs. Each section shows how many it has. Press its
name to close or open it, and your browser remembers that for this project.

![The sidebar, with how many there are of each, and what each one is for](../images/browser-sidebar.png)

Under each name is its description. Its file is there too if it has no description, or if another has the same
name. In a longer list, **Find** searches names, descriptions and files.

With [domains](asking.md), **Group by domain** lists agents and workflows under the domains they belong to.

### Two files with the same name

A step that uses `writer` has to mean one agent, so two files can't share that name. Both are listed, with
**Has a mistake**, and nothing that uses the name can run. Open either one, then choose **Rename this one** or
**Delete this one**. The page says which file will be used after that.

## Runs

Choose a workflow or agent, fill in the message, and press **Run**. If something it uses has a mistake, the
page shows it, with how to correct it, instead of the button. Mistakes elsewhere don't stop it.

If you don't know which one to run, [ask the project](asking.md).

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

## Reading a workflow

The same diagram is shown before a run, during one, and while editing.

![Five steps. The list that the first makes is used by a repeated step, and another step waits for two](../images/browser-diagram.png)

| You see | What it means |
|---|---|
| A thick line | The next step receives this step's output |
| A name on a line | The next step receives the result with that name, and not only the output |
| A dotted line with "then" | The next step starts afterwards, but receives nothing from this one |
| A thin line | The step that you selected also receives something from a step further back |
| Waits for 2 | Two steps lead here, and it starts when both have finished |
| For each of items | It runs once for each item in the list called `items` |
| +1 more source | It also receives something from a step that has no line to it. Select it to see which |
| In turn | It doesn't run at the same time as others that say this |

A Python function can also read any earlier step, which no line can show.

- **Zoom in**, **Zoom out** and **Show all** change how much you see. Drag the background, or press the arrow keys when
  the diagram has the focus, to move it. A small map appears when part of it is out of view.
- Drag the bottom right corner to make it taller, or press **Fill the window**. Escape leaves the full window.

### In a run

**When each step ran** has a bar for each step, so you can see which ran together and which one the others waited for.
Striped parts are time spent waiting for a person's approval. Select a bar to open its step.

![A bar for each of the five steps. Two start together, and the last is mostly waiting for approval](../images/browser-times.png)

To read what one step passed to another, press the line between them, or open the second step and choose a source under
**Received**. For a [named result](#what-an-agent-gives-back), you see its value, or each item if the next step repeated for a list.

A step that gives back named results shows them under **Results**, each with its name. **Output** has all of them as one text.

Python functions that don't say what they give back, and runs from before 0.22.0, don't have named results here, so you see what
the next step was given. Runs from before 0.19.0 show their times, but not what was passed.

## Editing agents

Choose an agent and press **Edit**, or choose **New agent**. The form has the agent's name, description,
instructions, model, tools, shared text and limits. Mistakes appear beside their field as you type.

- **Try it** runs the agent with your changes, without saving them. Tools run for real, so a tool that sends
  an email will send it. In the list of past runs, these say "not saved".
- **Review and save** shows each line that will change in each file. Nothing is written until you press
  **Save**.
- **Tools** are Python functions, or [web services that you connect here](tools.md). You choose which ones an agent can use, and whether a person
  has to approve each use. Approval that is set on the tool itself can't be turned off for one agent.
- **Renaming** an agent also changes the workflows that use it. An agent that is in use can't be deleted.

**Shared text** works the same way. Its page lists the agents that use it. To try a change to it, choose one
of those agents.

### What an agent gives back

An agent usually gives back text. Choose **Named results** under **Gives back** when later steps need parts of its answer, such as a
list to repeat for.

![An agent that gives back a title, and a list of sections with a heading and what to cover](../images/browser-results.png)

| Kind | What the model has to give | Example |
|---|---|---|
| Text | Any text, with Markdown if you like | The title |
| One of a list | Exactly one of your choices | `publish` or `rewrite` |
| Yes or no | One of the two | Is it ready? |
| Number | A number, with or without decimals | How many words |
| List | Any number of items. Each is text, or has named parts of the other kinds | The sections, each with a heading |

- **What it is** tells the model what you want there. It is worth writing when the name doesn't say enough.
- **The order matters.** The model makes them in this order. If you want it to think before it decides, put its reasons
  above its decision.
- **Can be left out** is for something that may not exist, such as a warning. Otherwise a model has to give something, and
  may make it up. A step that receives one that was left out gets nothing in its place.
- **Names** have up to 60 letters without accents, numbers, `-` and `_`.
- The form replaces the agent's usual answer. If it should also write an article, add a Text result for it.

You don't need to describe the form in the instructions. AgentFlow does that, and asks the provider to hold the model to it where it
can. Either way, it checks the answer. If something is missing or wrong, the model is told what, and asked once more. If it is wrong
again, the step fails and says why, so a later step never gets a wrong kind of value. An answer that is cut off fails at once: raise
**Longest reply**.

**Renaming a result** changes the steps that use it, and the review shows those workflows too. It doesn't change Python
code, so ask a developer if a function reads it by name. **Removing** one that steps use isn't possible until they use something else.

**Keep private information out of names, choices and descriptions.** Providers can keep the form for a day or so to answer faster, separately
from your messages.

## Tools

**Tools** in the sidebar lists every tool. Each one's page says what it needs, what it gives back, whether it asks first and which
agents use it, and lets you try it. To make one that calls a web service, see [Connecting Web Services](tools.md). One written in Python
is changed in its file.

## Editing workflows

A workflow is a list of steps. Each runs an agent or a Python function, and can pass its output on. Choose a
workflow and press **Edit**, or choose **New workflow**. Make the agents first, as steps choose from them.

![Drawing a line from one step to another](../images/browser-drawing.png)

- **Add a step** with a **+** in the diagram. On a line, the step goes between the two. Beside a step, it goes after it, next to
  anything that already follows. Choose what it does from the list, or **Decide later**.
- **Connect two steps** by dragging from the dot on the first to anywhere on the second. Or press the dot and then the second
  step. Steps that can't come next are faded. Let go in an empty place to add a new step there.
- **Change or remove a connection** by pressing its line.
- **Undo** and **Redo** say what they will do. Ctrl+Z works too, or Cmd+Z on a Mac, unless you are typing in a field. Press
  Shift with it to redo. What you can undo is forgotten when you save or reload the page.

The dots and **+** buttons are hidden when the diagram is too small to press them. Press **Zoom in** to see them. The
steps are always arranged for you, and a message under the diagram says what happened when you add, delete or connect steps.

### Connecting steps

A connection also passes the first step's output to the second, which makes it part of what that step
receives:

| The second step received | After connecting, it receives |
|---|---|
| Nothing, or the run's message | The first step's output |
| Something else | Both, as parts named after the steps they come from |
| Something from the first step already | The same as before |

Press the line to choose what it passes: the output, a named result, or nothing, so that it only sets the order. Removing a
connection also removes what it passed.

When you add a step between two others, the second receives the new step's output in place of the earlier one's. Deleting a
step works the other way round: those straight after it receive the output of those before it. Any other step that used it, or
that used a named result or a list from it, says **Needs a new source**, and the workflow can't be saved until you choose one.

### With the keyboard

Everything in the diagram can be done without it:

- **Add after** in the list of steps adds a step between that one and what follows it. **Add another step to follow this**, in a
  step's form, starts a branch.
- **Then** in a step's form connects it to the steps that you tick.
- **Connections** in a step's form opens each of its lines.
- **Delete** removes the step or line that you chose, when the diagram has the focus.

### What a step does

Select a step in the diagram or in the list to change it.

- **What it does** is the agent or Python function that the step runs. Python functions come from the
  project's `tools/` folder.
- **Then** chooses the steps that come next. With several, the workflow branches. A step that several others
  lead to waits for all of them.
- **If it fails**, a step can stop the run, or carry on. If it carries on, later steps receive the error message
  as though it were its output. New steps stop the run.
- **When it runs** matters if other steps could run at the same time. See [When steps run](#when-steps-run).

Renaming a step also changes the steps that use it. Python functions can look up steps by name, so the page warns
you if one runs later.

**Try it**, **Review and save**, copying and deleting work as they do for agents.

### When steps run

Steps on different branches can run at the same time. **When it runs** decides whether they do:

| Choice | What happens |
|---|---|
| As soon as it's ready | The step starts when those leading to it have finished, whatever else is running. New steps use this |
| In turn | The step never runs at the same time as another step that runs in turn. Choose it for steps that change the same thing, such as one file |
| With its group | The step starts with the others that are ready, and nothing that follows starts until they have all finished. You only see this if the file already has it |

A step that runs in turn can also hold up others. Say that a first step leads to `quick`, which takes 0.1 seconds, and to
`slow`, which takes 0.6, and that `after` follows `quick`:

| `slow` runs | `after` starts |
|---|---|
| As soon as it's ready | After 0.1 seconds, when `quick` has finished |
| In turn | After 0.6 seconds, although it doesn't use anything from `slow` |

When that can happen, the page names the steps, and a button changes them all.

### What a step receives

| Choice | What the step is given |
|---|---|
| The run's message | What the person typed to start the run |
| The output of a step | That step's whole answer. Only steps that have always finished by then are listed |
| A named result of a step | One part of what the step gives back, which you choose from a list. Only steps that have some are offered. For a Python function that doesn't say what it gives back, type the name that its developer tells you |
| Fixed text | The same text each time |
| The current item | In a repeated step, the item of the list that it is working on |
| The results so far | In a repeated step, the answers for the items before this one |
| Nothing | Nothing. A Python function can still look at earlier steps, but an agent gets an empty message |

**Add another source** gives a step several parts. Each has a name, which the agent sees with it, so choose names
that say what the part is.

### Repeating a step

**Repeat for each item in a list** runs a step once for each item. Choose the step that makes the list, and the
list. An agent or a Python function can make one. If the step that you choose doesn't, the page links to its agent, where you can add
one. For a Python function that doesn't say what it gives back, you type the name, and the page suggests those from past runs.

A repeated step makes a list too, called `results`, so another step can repeat for each of its answers.

### Plan, then write each section

A model writes a better long text in parts. This workflow plans an article and then writes its sections one by one, without
any code.

1. Choose **New agent**, and call it `planner`. Instructions: "Plan an article about the topic you are given."
2. Under **Gives back**, choose **Named results**. Call the first `title`.
3. Press **Add a result**. Call it `sections`, and choose **List** as its kind. Under **Each item is**, choose **Several named parts**. Call the
   first part `heading`. Press **Add a part**, and call that one `covers`, with "What to say in it" under **What it is**. Save the agent.
4. Make a second agent, `section-writer`. Instructions: "Write the section you are given, in about 150 words. Start with its heading."
   Leave **Gives back** as text, and save.
5. Choose **New workflow**. Its first step runs `planner`. Call it `plan`.
6. Press **Add a step to follow this**, choose `section-writer`, and call the step `write`.
7. Tick **Repeat for each item in a list**. The page chooses `sections` from `plan`, as that is its only list.
8. To tell each section which article it belongs to, press **Add another source**, choose **A named result of plan**, and then `title`.
9. Press **Review and save**, and run it with a topic as the message.

In the run, select `plan` to read the title and each section's plan. Select `write` to read each section. The answer has all of them, in
order.

### Choosing a path

A choice sends the run one way or another, by what earlier steps found. This workflow reads a customer's message, and then answers questions
about money and about repairs in different ways.

1. Choose **New agent**, and call it `sort`. Instructions: "Decide which team should answer this message."
2. Under **Gives back**, choose **Named results**. Call the first `team`, and choose **One of a list** as its kind. Write `billing`, `technical` and
   `other` under **Choices**, one on each line. Save the agent.
3. Make three more agents: `refund`, which answers questions about payments, `look-up`, which helps with repairs, and `reply`, whose instructions
   are "Write a friendly reply to the customer, using any notes you get."
4. Choose **New workflow**. Its first step runs `sort`. Call the step `sort` too.
5. Press **Add a step to follow this**, and choose **Choose a path**. Call the step `which-team`.
6. Press **Add a path for each answer of team**. There is now a path for each of the three.
7. Press **Add a step for the next path**, and choose `refund`. It goes on the first path, and receives the run's message. Select `which-team` in the
   list of steps again, and do the same for `look-up` and then for `reply`.
8. Select `which-team`. Under **Otherwise**, choose `reply` at **Goes to**.
9. Select `refund`, and tick `reply` under **Then**. Do the same for `look-up`. `reply` now receives three parts: the run's message, and what each of the
   two gave back. It gets only those of steps that ran.
10. Press **Review and save**, and run it with "I was charged twice" as the message. Then try "My lamp is broken".

![A run that took the path for repairs](../images/browser-choice.png)

In the run, the choice says which path it took and why. Steps and lines on the others are grey and dashed, and say **Not chosen**. They cost
nothing.

A choice uses no model. An agent before it decides, as `sort` does here, so you can read and try its instructions by themselves.

**Take** is either the first path that fits, in order, or every path that fits. The arrows move a path up or down. Each path has one rule or
more, and all of them have to fit:

| What it looks at | The rule can say |
|---|---|
| One of a list | That it is, or isn't, one of the answers you tick |
| Yes or no | Which it is |
| A number | That it is this number, or above, at least, below or at most this number |
| A list | That it has items, or none |
| Text, a whole output or the run's message | That it is exactly this, or contains it. Capitals don't matter |
| Anything | That it was left out, or that its step wasn't on the chosen path |

Be careful with **contains**: "refund" also fits "This is not a refund". A named result is safer.

Paths can lead to the same step, and a path can lead to several. A step that follows from two paths runs once, after those that were taken, and
receives only what those gave back. To draw a path, drag from the choice's dot to a step. Its form then opens, for you to fill in the rule.

Deleting a choice connects the steps around it directly, so all of them will run.

## Saving changes

Saving changes only the settings that you changed. Comments, and settings that the form doesn't show, stay as
they are. The exception is a list written over several lines inside `[ ]`: changing it removes the comments
inside it.

Unsaved changes stay in the browser tab, even if you reload the page. If someone changes the file while you
are editing, nothing is overwritten: you choose whether to apply your changes to the new version.

### What to commit

If your project is in a Git repository, each agent, workflow, domain and shared text says where its file stands:

| The page says | What it means |
|---|---|
| Committed in `a1b2c3d`, Dec 14, 2026 | The file is the same as in that commit, the last one that changed it |
| Changed since `a1b2c3d`, Dec 14, 2026 | It has changes that aren't committed |
| Not in Git yet | It has never been committed |
| Git ignores this file | `.gitignore` leaves it out |

When something isn't committed, the sidebar shows how many files there are. Press that to see them, with the
command that commits them and nothing else. This includes Python files in `tools/` and `agentflow.yaml`.

The page only reads Git. It never commits or changes your repository. If Git isn't installed, the page says how to
add it.

### Earlier versions

Each time you save, rename or delete something here, the page keeps the version before it, up to 20 for each.
**Earlier versions** lists them, and **Deleted** in the sidebar lists what was deleted. Restoring one opens it
as a change that you can look at, try and save. They are in `.agentflow/versions/`, which isn't in Git.
Changes made outside the page aren't kept there.

### What has to be edited by hand

- `agentflow.yaml` and Python files.
- The notes below a workflow's settings. The page shows them, but can't change them.
- A workflow in which two steps have the same name.
- Settings that the form lists under **Other settings**.
- Text that contains one of your API keys. The page hides the key, so it can't show the text for editing.
- Files that use YAML features that can't be changed safely, such as anchors. The page says so.

### Turning editing off

`agentflow serve --read-only` turns off editing and trying changes. People can still run what is there.

## How things are set up

Below the form, **How it's set up** shows the agent or workflow as its files are now, and names its file.

- **An agent** shows its model, its instructions, the shared text added to them, its tools and its limits.
  Tools that need your approval say so, and shared text that is only used for some messages shows its
  condition.
- **A workflow** shows each step: its agent or Python function, what it receives, whether it repeats, and
  what comes next.

In a run, each step links to its agent. A run doesn't keep the setup it used, so if you have edited the files
since, this shows your edited version.

**Versions used**, at the end of a run, lists the files it used and the commit each was in, so that you can trace
a result to a version. If a file had changes that weren't committed, it says so, because that commit isn't exactly
what ran. Runs from before 0.21.0 don't have this.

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
| Agents, workflows, shared text, web service tools, `agentflow.yaml` | Nothing. The next run uses them |
| Python files or `.env` | Restart. The page reminds you |
| A new version of AgentFlow | `pip install --upgrade gittielabs-agentflow`, or `docker compose build --no-cache`. Then start it again |
| `requirements.txt` | `pip install -r requirements.txt`, or `docker compose up --build` |

With Docker, "restart" means Ctrl-C and `docker compose up`.

## More about Docker

- The container can read your project, including `.env`, but can only write to `.agentflow/` and the folder
  with your agents. A tool that saves files elsewhere needs its own entry under `volumes` in `compose.yaml`.
- Projects created before 0.17.0 can't be edited until you add this line under `volumes` in `compose.yaml`,
  and run `docker compose up` again:

    ```yaml
          - ./context:/project/context
    ```

    If `context` in `agentflow.yaml` names another folder, use that.
- Projects created before 0.21.0 don't have Git in their image, so the page can't say what to commit. To add it,
  put this line in your `Dockerfile`, above `COPY requirements.txt`, and run `docker compose up --build`:

    ```dockerfile
    RUN apt-get update && apt-get install --yes --no-install-recommends git && rm -rf /var/lib/apt/lists/*
    ```

- If your project is a folder inside a larger repository, the container can't see that repository, so the page says
  nothing about Git. Without Docker, it does.
- Being able to edit agents in the page means that your tools can change those files too. To prevent that,
  remove the line.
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
- Everyone who signs in can do everything, including changing agents. There are no separate accounts.

To use a project that is running on another computer, connect to it with SSH, then open the link as usual:

```bash
ssh -L 8400:127.0.0.1:8400 my-server
```

You can instead put it behind a web server that provides HTTPS, and start it with the name people will
use: `agentflow serve --allow-host agents.example.com`. The web server must pass on the original `Host`
header, and must not delay the response, because the page is updated through one that stays open.

Don't use `--host 0.0.0.0` on a shared network without HTTPS. The token would be sent unencrypted.
