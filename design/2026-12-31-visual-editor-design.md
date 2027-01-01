# AgentFlow: visual editor (stage C)

Status: waiting for approval. Builds on
[the project and browser runner](2026-12-31-project-runner-and-browser-design.md).

## Intent

A technical non-developer can create and change agents and workflows on the page, try them, and watch them
run, without opening a file or learning YAML. A developer still writes the tools, and can keep editing the
same files by hand.

**Goals**
- Create, change, copy, rename and delete agents, shared text and workflows.
- Try a change before saving it.
- Leave everything in a file that wasn't edited exactly as it was, including comments.
- Explain every mistake beside the field that caused it, without mentioning YAML.

**Not included:** writing tools, handlers or `project.py`; editing `agentflow.yaml` or API keys; separate
accounts; two people editing together; git commits from the page; cloud hosting (stage D); having a model
write agents.

**It has failed if** saving loses something a developer wrote, if the page can remove a safeguard set in a
tool's code, or if people need help reading an error.

## Approaches

| Option | Trade-off |
|---|---|
| **Diagram plus forms (chosen by Keith)** | Select a step in the diagram, edit it in a form. Less freeform |
| Drag and connect | A line doesn't say what a step receives, so forms are needed too, and files have nowhere to store positions |
| Forms only | Quickest, but branches are hard to follow |

For saving, three ways were considered:

| Option | Trade-off |
|---|---|
| **Replace only the edited setting's text (chosen)** | More code, but nothing else can change |
| Rewrite the file with a YAML library that keeps comments | It changed the indentation of lines nobody had edited |
| Store page edits separately | Two sources of truth |

The chosen way was tried in memory on 174 real config files. All 1,336 single-setting edits changed only that
setting. It uses PyYAML, which AgentFlow already needs.

## Releases

1. **0.17.0: agents and shared text**, with saving, trying, earlier versions and Docker access. Also the fix
   for step names, and the Dockerfile asking for at least the version that created it.
2. **0.18.0: workflows**, using the same parts.

Each gets its own plan, and is useful alone.

## Editing an agent

**How it's set up** gains an **Edit** button, and the lists gain **New agent** and **New workflow**.

| Field | Control |
|---|---|
| Name | Text. Letters, numbers, spaces, `-` and `_`, up to 60 characters |
| Description | Text |
| Instructions | Large text box, with a formatted preview |
| Model | Project default, or a provider and a model name. Models already used in the project are suggested. Providers without a key or package are listed but can't be chosen, and say why |
| Tools | Checkboxes with labels and descriptions |
| Needs approval | A switch for each chosen tool. On and locked, with the reason, if the tool's code requires it |
| Shared text | Checklist, with up and down buttons for the order |
| Limits | Longest reply, rounds of tool use, total tokens, time. Empty means the default, which is shown |

Settings without a field (`temperature`, `parallel_tool_calls`, `params`) are shown, read-only, and kept.

**Shared text** has a name and a text box, and lists the agents that use it. Its name is its file name, so it
can't contain spaces. New ones go in `context/shared/`; a folder is shown only for text kept elsewhere. Files
that choose other files by condition (`type: profile`) can be picked but not edited.

**Files with mistakes can be opened.** The checker leaves them out today, so the editor reads settings more
leniently: a bad value appears in its field with the error beside it. If the settings can't be read at all, the
page shows the error and the text, and offers earlier versions.

## Editing a workflow (0.18.0)

```
 [draft] ──── [review] ──── [+ Add step]
 ┌ review ─────────────────────────────┐
 │ Does       [Agent ▾] [reviewer ▾]   │
 │ Receives   [output of draft ▾]      │
 │ Then       [nothing ▾]              │
 │ If it fails  ( ) carry on (•) stop  │
 │ [Delete step]                       │
 └─────────────────────────────────────┘
 [Try it]  [Save]  [Discard]
```

- The diagram arranges itself. Selecting a step opens its form. Everything in the diagram can also be done
  from the list of steps, with a keyboard.
- **Does:** an agent, or a handler chosen by its label.
- **Receives:** the run's message (first steps only), the output of an earlier step, a named result of one, or
  fixed text. Repeated steps can also use the current item and the results so far. More than one source makes
  named parts. Only steps that always finish earlier are offered. A source the form doesn't recognise is shown
  as written, and kept.
- **Fixed text that looks like a reference**, such as `example.com`, can't be saved, because a run would look for
  a step called `example`. The page suggests putting it in a sentence. The file format doesn't change.
- **Then:** any steps that wouldn't create a loop. A step can lead to several.
- **Repeat for each item:** an earlier step and the name of the list it makes. The name is typed, because a
  handler's code decides it. Names seen in past runs are suggested. Turning this on sets **Receives** to the
  current item.
- **Run at the same time as other steps** is a switch for `mode: parallel`. An existing `async` is kept.
- Adding a step after another connects them and uses the earlier output. Inserting between two reconnects both.
- Deleting a step connects its neighbours. Steps that used its output are marked as needing a new source, and
  the workflow can't be saved until they have one.
- Renaming a step updates every reference to it in the workflow. If a later step is a handler, renaming or
  deleting warns first, because its Python may look the step up by name.

## Trying and saving

Edits stay in the browser tab, kept in its session storage so that a reload doesn't lose them. Leaving the
page with unsaved edits asks first.

- **Try it** runs the edited version without saving. It is an ordinary run, marked "Tried, not saved", and
  can use the other files as they are. Tools run for real, and the page says so beside the button. Approvals
  work as usual. "Run again" on such a run uses the saved version, and says so.
- **Save** first shows what will change in the file, as added and removed lines. The next run uses it. Runs
  already going are not affected.
- A change can't be saved if it leaves an error in a field that was edited, or causes one in another file.
  Other errors are shown but don't stop it, including ones that could only be found once the first was fixed.
  A missing API key is a warning when saving.
- **A mistake in one agent no longer stops the others.** Today any error in the project stops every run. Runs
  will be stopped only by errors in what they use, or in `agentflow.yaml`, `tools/` or `project.py`. This also
  applies to `agentflow run`. `agentflow check` still reports everything.
- If the file changed since editing began, saving stops. The page shows the other version and offers to
  discard the edits, or to apply the edited fields to the newer file and check again.
- **Earlier versions:** each save, rename and delete first copies the old file to `.agentflow/versions/`. The
  page lists the last 20 for each file. Restoring one opens the whole old file, comments and all, as an unsaved
  edit. Deleted ones are listed under the sidebar.
- **Copy** starts from the whole file in the same way, with a new name.

**Renaming** an agent or workflow changes its name setting, and its file stays where it is. Renaming shared text
moves its file, in the same folder, and its earlier versions follow. Both update everything that refers to the
old name, including `type: profile` files, and the preview lists every file. **Deleting** something still in use
isn't allowed; the page lists what uses it.

Files that AgentFlow projects don't use, but other applications may (`router.prompt.md`, `*.domain.md` and
`*.memory.md`), are never changed. If one mentions the name, renaming and deleting are refused, and the page names
the file.

## How saving works

The server receives changed fields and what to start from: the current file, an earlier version, or the file
being copied. It reads the starting text itself. The browser never sends a path or a whole file.

1. Find the file from the kind and name, including files with mistakes. New files are named
   after the agent, such as `context/agents/news-writer.prompt.md`. An existing file is never replaced.
2. Compare the file's hash with the one sent when editing began.
3. Replace the text of each changed setting, using the positions PyYAML reports. Add new settings at the end
   of the settings block. Remove a setting with its own line. Replace the text below the settings as a whole.
4. Read the result back. Every setting that wasn't edited must be equal to the starting text, and every edited one must
   have the value asked for. If not, nothing is saved and the page says to edit the file by hand.
5. Check the whole project with the new text in place, in memory or in a temporary copy.
6. Keep the earlier version, then write to a temporary file in the same folder and move it into place, with
   the original's permissions.

Files that use YAML anchors or aliases, or aren't UTF-8, are refused at step 3 with the same message. Line
endings are kept. A change to several files is checked as a whole first; if a write then fails, those already
written are put back.

Trying uses a temporary copy of the context folder with the edits applied, inside `.agentflow/`, deleted once
the run has loaded it.

## Safeguards

- Only files under the project's context folder can be written. Names can't contain path separators, and links
  that lead outside the folder are refused.
- **Hidden keys.** If a field contains an API key's value, the page shows a placeholder. Saving the
  placeholder would destroy the real text, so that field can't be edited, and the page says why. Values that
  contain a known key are refused.
- Approvals required in a tool's code are applied when running, whatever the config says. This is already so.
- **Names that could leave a run's folder**, such as `../x`, become errors in `agentflow check`, for agents,
  workflows and steps. The code that writes a run's files refuses them too. Other existing names, such as
  `team/writer`, keep working. Only names typed on the page follow the stricter rule above.
- Requests need the existing sign-in and same-site checks. `agentflow serve --read-only` turns editing off.

## Docker

New projects mount `context/` so that it can be written. `tools/`, `.env` and `agentflow.yaml` stay read-only, so
an agent's tools also gain the ability to change config files. The guide says so.

Existing projects need one more line in `compose.yaml`, because AgentFlow never overwrites it:

```yaml
      - ./context:/project/context
```

Until then, the page shows the setup read-only, with that line and how to restart. The same message, without
the Docker advice, appears whenever the folder can't be written.

## Testing

- Every kind of edit on files with comments, quotes, block text, both list styles and both line endings,
  comparing every other byte.
- The trial across real config files is repeated before each release, read-only.
- Opening and repairing files with each kind of mistake; restoring and copying files with comments and settings
  that have no field.
- One broken agent doesn't stop an unrelated one, from the page or the command line.
- Refusals: changed files, hidden keys, anchors, links, names, missing permissions, and a failure halfway
  through a rename.
- In Chrome: create an agent, try it, approve a tool, save it, rename it, restore it; and in 0.18.0 build a
  workflow with a branch and a repeated step using only the keyboard.
- In Docker: saving works with the new mount, and is explained without it.
- **Before 0.18.0, someone who isn't a developer builds a two-step workflow without help.** This is the real
  test of the goal, and needs a person Keith chooses.

## Left to the builder

Endpoints, module layout, visual styling, how earlier versions are named, and wording.
