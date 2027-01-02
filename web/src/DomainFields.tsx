/** The forms for a domain, and for where messages go first. */
import type { Choices, Member, Project } from "./api";
import { Body, OtherSettings, SharedText } from "./AgentFields";
import type { Editing } from "./edit";
import { controlFor, Field, fieldId, TextField } from "./Field";
import { RulesForm } from "./RulesForm";

interface Props {
  editing: Editing;
  choices: Choices;
  project: Project;
}

export function DomainFields({ editing, choices, project }: Props) {
  const isDomain = editing.kind === "domain";
  const members = (editing.values.members ?? []) as Member[];
  const places = isDomain ? [...new Set(members.map(({ name }) => name))] : choices.domains ?? [];
  const asks = isDomain || editing.values.ask_a_model !== false;
  return (
    <>
      {isDomain ? (
        <>
          <TextField editing={editing} field="name" label="Name" />
          <TextField editing={editing} field="description" label="What is it for?" hint="A model reads this to choose, so say which messages belong here." />
          <Members editing={editing} choices={choices} project={project} members={members} />
          <SharedText editing={editing} choices={choices} about="Given to everything that runs because a message came through this domain, in this order." />
        </>
      ) : <p>This is the first choice, between your domains. What is in a domain is then chosen on that domain's own page.</p>}
      <RulesForm editing={editing} places={places} />
      {!isDomain && (
        <Field editing={editing} field="ask_a_model">
          <label className="tick">
            <input
              {...controlFor(editing, "ask_a_model")} type="checkbox" checked={asks} disabled={"ask_a_model" in editing.opened!.locked}
              onChange={() => editing.set({ ask_a_model: !asks })}
            />
            If no rule fits, ask a model
          </label>
        </Field>
      )}
      {asks && <ModelThatChooses editing={editing} choices={choices} />}
      <IfNothingFits editing={editing} choices={choices} project={project} />
      {(asks || !!editing.values.body) && (
        <Body editing={editing} label="Instructions for the model" hint="It is given each name and description already, so this can stay empty." />
      )}
      <OtherSettings values={editing.opened!.others} />
    </>
  );
}

// ── What belongs to it ───────────────────────────────────────────────────────

function Members({ editing, choices, project, members }: Props & { members: Member[] }) {
  const known = { agent: choices.agents, workflow: choices.workflows ?? [] };
  const list = (kind: Member["kind"], title: string) => {
    const about = kind === "agent" ? project.agents : project.workflows;
    const chosen = members.filter((each) => each.kind === kind).map(({ name }) => name);
    const names = [...known[kind], ...new Set(chosen.filter((name) => !known[kind].includes(name)))];
    const toggle = (name: string) => {
      const next = chosen.includes(name) ? members.filter((each) => each.kind !== kind || each.name !== name) : [...members, { kind, name }];
      editing.set({ members: [...next.filter((each) => each.kind === "agent"), ...next.filter((each) => each.kind === "workflow")] });
    };
    return (
      <fieldset>
        <legend>{title}</legend>
        {!names.length && <p className="quiet">There are none yet.</p>}
        <ul className="choices">
          {names.map((name) => (
            <li key={name}>
              <label>
                <input type="checkbox" checked={chosen.includes(name)} disabled={"members" in editing.opened!.locked} aria-label={name} onChange={() => toggle(name)} />
                <span>
                  <strong>{name}</strong>
                  <span className="lines">{!known[kind].includes(name) ? "This doesn't exist." : about.find((each) => each.name === name)?.description || "No description"}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
    );
  };
  return (
    <Field editing={editing} field="members">
      <h3>What belongs to it</h3>
      <p className="quiet">Anyone who can send a message can reach these. One can be in several domains.</p>
      {list("agent", "Agents")}
      {list("workflow", "Workflows")}
    </Field>
  );
}

// ── How it chooses ───────────────────────────────────────────────────────────

function IfNothingFits({ editing, choices, project }: Props) {
  const value = String(editing.values.fallback ?? "");
  const above = editing.kind === "domain" ? project.asking?.otherwise?.name : undefined;
  const groups = [["Agents", choices.agents], ["Workflows", choices.workflows ?? []]] as const;
  const hint = value ? undefined : above ? `Then ${above} answers, as “Where messages go” says.` : "Then the run ends, and says that nothing here answers the message.";
  return (
    <Field editing={editing} field="fallback" hint={hint}>
      <label htmlFor={fieldId("fallback")}>If nothing fits</label>
      <select
        {...controlFor(editing, "fallback")} value={value} disabled={"fallback" in editing.opened!.locked}
        onChange={({ target }) => editing.set({ fallback: target.value || null })}
      >
        <option value="">{above ? "Nobody in this domain" : "Nobody"}</option>
        {groups.map(([title, names]) => names.length > 0 && (
          <optgroup key={title} label={title}>{names.map((name) => <option key={name}>{name}</option>)}</optgroup>
        ))}
        {value && !groups.some(([, names]) => names.includes(value)) && <option value={value}>{value}, which doesn't exist</option>}
      </select>
    </Field>
  );
}

function ModelThatChooses({ editing, choices: { defaults, models } }: Pick<Props, "editing" | "choices">) {
  return (
    <>
      <TextField
        editing={editing} field="router_model" label="Model that chooses" list="choosing-models"
        placeholder={defaults.model ? `${defaults.model} (default)` : undefined} hint="A small, quick one is often enough."
      />
      <datalist id="choosing-models">{(models[String(defaults.provider ?? "")] ?? []).map((name) => <option key={name} value={name} />)}</datalist>
    </>
  );
}
