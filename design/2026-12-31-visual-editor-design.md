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
| Model | Project default, or a provider from the project's list and a model name. Models already used in the project are suggested |
| Tools | Checkboxes with labels and descriptions |
| Needs approval | A switch for each chosen tool. On and locked, with the reason, if the tool's code requires it |
| Shared text | Checklist, with up and down buttons for the order |
| Limits | Longest reply, rounds of tool use, total tokens, time. Empty means the default, which is shown |

Settings without a field (`temperature`, `parallel_tool_calls`, `params`) are shown, read-only, and kept.

**Shared text** has a name and a text box, and lists the agents that use it. Files that choose other files by
condition (`type: profile`) can be picked but not edited.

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
- **Receives:** the run's message (first steps only), the output of an earlier step, or fixed text. More than
  one source makes named parts. Only steps that always finish earlier are offered.
- **Then:** any steps that wouldn't create a loop. A step can lead to several.
- **Repeat for each item:** an earlier step and the name of the list it makes. The name is typed, because a
  handler's code decides it. Names seen in past runs are suggested.
- **Run at the same time as other steps** is a switch for `mode: parallel`. An existing `async` is kept.
- Adding a step after another connects them and uses the earlier output. Inserting between two reconnects both.
- Deleting a step connects its neighbours. Steps that used its output are marked as needing a new source, and
  the workflow can't be saved until they have one.
- Renaming a step updates every reference to it in the workflow.

## Trying and saving

Edits stay in the browser tab, kept in its session storage so that a reload doesn't lose them. Leaving the
page with unsaved edits asks first.

- **Try it** runs the edited version without saving. It is an ordinary run, marked "Tried, not saved", and
  can use the other files as they are. Tools run for real, and the page says so beside the button. Approvals
  work as usual. "Run again" on such a run uses the saved version, and says so.
- **Save** first shows what will change in the file, as added and removed lines. The next run uses it. Runs
  already going are not affected.
- A change that adds an error can't be saved. Errors that were there already, or are in other files, don't
  stop someone saving an improvement.
- If the file changed since editing began, saving stops. The page shows the other version and offers to
  discard the edits, or to apply the edited fields to the newer file and check again.
- **Earlier versions:** each save, rename and delete first copies the old file to `.agentflow/versions/`. The
  page lists the last 20 for each file. Restoring one opens it as an unsaved edit. Deleted ones are listed
  under the sidebar.

**Renaming** an agent or shared text updates the workflows and agents that use it, and the preview lists every
file. **Deleting** something still in use isn't allowed; the page lists what uses it.

## How saving works

The server receives changed fields, never a file path or a whole file.

1. Find the file from the kind and name, using the same checker that finds problems. New files are named
   after the agent, such as `context/agents/news-writer.prompt.md`. An existing file is never replaced.
2. Compare the file's hash with the one sent when editing began.
3. Replace the text of each changed setting, using the positions PyYAML reports. Add new settings at the end
   of the settings block. Remove a setting with its own line. Replace the text below the settings as a whole.
4. Read the result back. Every setting that wasn't edited must be equal to before, and every edited one must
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
- **Step names:** `/`, `\` and `..` in step and workflow names become errors in `agentflow check`, and the code that
  writes a run's files refuses to leave its folder whatever the name. Applications that use the library
  directly keep working unless a name would escape.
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
- Refusals: changed files, hidden keys, anchors, links, names, missing permissions, and a failure halfway
  through a rename.
- In Chrome: create an agent, try it, approve a tool, save it, rename it, restore it; and in 0.18.0 build a
  workflow with a branch and a repeated step using only the keyboard.
- In Docker: saving works with the new mount, and is explained without it.
- **Before 0.18.0, someone who isn't a developer builds a two-step workflow without help.** This is the real
  test of the goal, and needs a person Keith chooses.

## Left to the builder

Endpoints, module layout, visual styling, how earlier versions are named, and wording.
