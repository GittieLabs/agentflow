/** The form for a workflow: its diagram, its steps, and the one being edited. */
import { useEffect, useRef, useState } from "react";
import { AddStep } from "./AddStep";
import { addChoice } from "./choice";
import type { Choices, Problem, StepChanges, StepValues, Target } from "./api";
import { OtherSettings } from "./AgentFields";
import type { Editing, Turn } from "./edit";
import { mistakesIn, ownProblems, Notes, TextField } from "./Field";
import { whatChanged, whatHappened } from "./history";
import type { Drawing } from "./drawing";
import { useFill } from "./fill";
import { asStep, marks } from "./flow";
import { Graph, Marks, type Shown } from "./Graph";
import { LinePanel } from "./LinePanel";
import { findFlaws } from "./Sources";
import { canNotReceive, isUsed, StepForm } from "./StepForm";
import { addStep, applyChanges, changesFrom, connect, disconnect, gone, lostSources, removeStep, whyNot, type Does, type EditedStep, type Place } from "./steps";

/** The problems of one step, by its name. Names can contain full stops, so the longest that fits is meant. */
function byStep(problems: Problem[], steps: EditedStep[]): Map<string, Problem[]> {
  const found = new Map<string, Problem[]>(steps.map(({ id }) => [id, []]));
  for (const problem of problems) {
    const fits = steps.map(({ id }) => id)
      .filter((id) => `${problem.setting}.`.startsWith(`nodes.${id}.`)).sort((a, b) => b.length - a.length);
    if (fits[0] !== undefined) found.get(fits[0])!.push(problem);
  }
  return found;
}

/** What the last change did, for the diagram. */
interface Last {
  said: string;
  again: number;
  fresh?: readonly [string, string];
  held?: string;
}

interface Props {
  editing: Editing;
  choices: Choices;
  /** For their descriptions. */
  agents: Target[];
}

export function WorkflowFields({ editing, choices, agents }: Props) {
  const base = (editing.opened!.values.steps ?? []) as StepValues[];
  const changes = (editing.edit.changes.steps ?? null) as StepChanges | null;
  const steps = applyChanges(base, changes);
  const [selected, choose] = useState(steps[0]?.id);
  const [adding, setAdding] = useState<Place | null>(null);
  const lineOpener = useRef<{ element: Element | null; words: string }>({ element: null, words: "" });
  const [last, setLast] = useState<Last>({ said: "", again: 0 });
  const [line, setLine] = useState<{ from: string; to: string; inDiagram: boolean } | null>(null);
  const [asking, setAsking] = useState(false);
  const opener = useRef<{ element: Element | null; words: string }>({ element: null, words: "" });
  const [startAt, setStartAt] = useState<{ path: number } | null>(null);
  const setSelected = (id: string | undefined) => {
    choose(id);
    setStartAt(null);
    setAdding(null);
    setLine(null);
    setAsking(false);
  };
  const chooseStep = (id: string) => {
    setSelected(id);
    wasChosen.current = true;
  };
  const [focus, setFocus] = useState<"heading" | "name" | "list" | "opener" | "diagram" | "kept" | null>(null);
  const list = useRef<HTMLOListElement>(null);
  const look = useRef<HTMLDivElement>(null);
  const missing = gone(base, changes);
  const fill = useFill(look, editing.conflict || missing.length > 0);
  const shownIndex = Math.max(0, steps.findIndex(({ id }) => id === selected));
  const step = steps[shownIndex];

  // Whether someone chose the step or line that is shown. If not, the Delete key leaves it alone
  const wasChosen = useRef(true);
  useEffect(() => {
    // "kept" is for a button that may have been made again elsewhere
    if (focus === "list" || (focus === "kept" && document.activeElement === document.body)) {
      (list.current?.querySelector<HTMLElement>("[aria-pressed=true]") ?? look.current?.querySelector<HTMLElement>(".step-list button"))?.focus();
    }
    if (focus === "diagram") look.current?.querySelector<HTMLElement>(".graph")?.focus({ preventScroll: true });
    if (focus === "heading") document.getElementById("step-heading")?.focus();
    if (focus === "opener") {
      // A button of the form that the list replaced has been made again
      const { element, words } = opener.current;
      const again = element?.isConnected && element !== document.body ? element : [...look.current!.querySelectorAll("button")].find((each) => each.textContent === words);
      // Or it was the diagram, which has nothing that takes the focus
      ((again ?? look.current!.querySelector(".graph")) as HTMLElement | null)?.focus();
    }
    if (focus === "name") document.getElementById("step-id")?.focus();
    setFocus(null);
  }, [focus]);

  const turn = (to: Turn | null, word: "Undone" | "Redone") => {
    if (!to) return;
    to.run();
    const { line } = whatChanged({ steps }, { steps: to.steps });
    setLast((last) => ({ said: `${word}: ${to.did}.`, fresh: line, held: to.step ?? step?.id, again: last.again + 1 }));
    setSelected(to.step ?? selected);
    wasChosen.current = false;
    if (document.activeElement !== document.body) setFocus("kept");
  };
  useUndoKeys(() => turn(editing.undo, "Undone"), () => turn(editing.redo, "Redone"));
  const undoing = (["undo", "redo"] as const).map((which) => {
    const [to, word] = [editing[which], which === "undo" ? "Undo" : "Redo"];
    const does = to ? `${word}: ${to.did}` : `Nothing to ${which}`;
    // Not disabled, as the last press would take the keyboard focus away
    return (
      <button key={which} type="button" aria-disabled={!to} aria-label={to ? does : word} title={does} onClick={() => turn(to, which === "undo" ? "Undone" : "Redone")}>
        {word}
      </button>
    );
  });

  const problems = byStep(mistakesIn(editing, "nodes"), steps);
  const inSteps = new Set([...problems.values()].flat());
  const overall = ownProblems(editing).filter(({ setting }) => setting === "steps" || setting?.startsWith("nodes"))
    .filter((problem) => !inSteps.has(problem));
  const mark = (id: string) => (
    lostSources(steps, id).length ? "Needs a new source"
      : problems.get(id)!.some(({ severity }) => severity === "error") ? "Has a mistake" : ""
  );
  const shown: Record<string, Shown> = Object.fromEntries(
    steps.filter(({ id }) => mark(id)).map(({ id }) => [id, { state: "failed", words: mark(id) }]));

  const plain = steps.map((each) => asStep(each, findFlaws(steps, choices)));
  const locked = editing.opened!.locked.steps;
  const lockedIn = (id: string, setting: string): string | undefined => editing.opened!.locked[`steps.${steps.find((each) => each.id === id)!.was}.${setting}`];
  const lockedLine = (id: string) => lockedIn(id, "next") ?? lockedIn(id, "choice");
  const fixed = canNotReceive(steps, editing.opened!.locked);
  /** `held` is the step to keep where it is, if it isn't the chosen one. */
  const change = (next: EditedStep[], held = step?.id) => {
    setLast((last) => ({ ...last, said: whatHappened(steps, next), fresh: whatChanged({ steps }, { steps: next }).line, held }));
    editing.set({ steps: changesFrom(base, next) });
  };
  const opened = () => {
    const element = document.activeElement;
    return { element, words: element?.textContent ?? "" };
  };
  const openAdd = (place: Place) => {
    opener.current = opened();
    setAdding({ ...place, branch: place.branch && !!steps.find(({ id }) => id === place.after)?.next.length });
    fill.bring();
  };
  const drawing: Drawing = {
    whyNot: (from, to) => whyNot(steps, from, to),
    canStart: (id) => !lockedLine(id),
    onConnect: (from, to) => {
      wasChosen.current = false; // Not the line that it looks like
      const next = connect(steps, from, to, !fixed.includes(to));
      const choice = next.find(({ id }) => id === from)!.choice;
      change(next, choice ? from : to);
      if (!choice) return;
      setSelected(from);
      setStartAt({ path: choice.paths.findIndex((path) => path.to?.includes(to)) });
      fill.bring();
    },
    onAdd: openAdd,
    onDelete: () => {
      if (place) return;
      const why = shownLine && lockedLine(shownLine.from);
      if (!wasChosen.current) drawing.onSay("To delete something else, choose its step or line first.");
      else if (why) drawing.onSay(`This connection can't be removed here. ${why}`);
      else if (shownLine) removeLine();
      else if (step && isUsed(steps, step.id)) setAsking(true);
      else if (step) remove();
    },
    onSay: (said) => setLast((last) => ({ ...last, said })),
  };
  const place = adding && [adding.after, adding.before].every((id) => id == null || steps.some((each) => each.id === id)) ? adding : null;
  const shownLine = line && steps.find(({ id }) => id === line.from)?.next.includes(line.to) && steps.some(({ id }) => id === line.to) ? line : null;
  const openLine = (from: string, to: string, inDiagram: boolean) => {
    lineOpener.current = opened();
    setAdding(null);
    setAsking(false);
    wasChosen.current = true;
    setLine({ from, to, inDiagram });
    if (inDiagram) fill.bring();
  };
  const removeLine = () => {
    const { from, to, inDiagram } = shownLine!;
    change(disconnect(steps, from, to, !fixed.includes(to)), to);
    setSelected(to);
    wasChosen.current = false;
    setFocus(inDiagram ? "diagram" : "heading");
  };
  const remove = () => {
    const near = (steps[shownIndex - 1] ?? steps[shownIndex + 1])?.id;
    change(removeStep(steps, step!.id, fixed), near);
    setSelected(near);
    wasChosen.current = false;
    setFocus("list");
  };
  const add = (does?: Does) => {
    const { steps: next, added } = does && "choice" in does ? addChoice(steps, place!, choices) : addStep(steps, place!, does, fixed);
    change(next, place!.after ?? undefined);
    setSelected(added);
    setFocus("name");
  };
  const notes = String(editing.values.body ?? "").trim();
  return (
    <>
      <TextField editing={editing} field="name" label="Name" />
      <TextField editing={editing} field="description" label="Description" hint="Shown where people choose what to run. In a domain, a model reads it too." />
      <section aria-labelledby="steps" className="workflow">
        <h3 id="steps">Steps</h3>
        {missing.length > 0 && (
          <div className="notice bad" role="alert">
            <p>Someone else removed {missing.join(" and ")}, so your changes to it can't be kept.</p>
            <button type="button" onClick={() => change(steps)}>Continue without them</button>
          </div>
        )}
        {(locked || !steps.length) && <div className="buttons small">{undoing}<p className="said" role="status">{last.said}</p></div>}
        <Notes id="notes-steps" locked={locked} problems={missing.length || locked ? [] : overall} />
        {!locked && (
          <div ref={look} className="look">
            {steps.length > 0 && (
              <Graph
                steps={plain}
                shown={shown} selected={shownLine ? undefined : step?.id}
                selectedLine={shownLine && [shownLine.from, shownLine.to]} onSelectLine={(from, to) => openLine(from, to, true)} chosenStep={step?.id} fill={fill} buttons={undoing} {...last} drawing={drawing}
                onSelect={(id) => { chooseStep(id); fill.bring(); }}
              />
            )}
            <div className="steps">
              <div className="step-list">
                <button type="button" className="plain" onClick={() => openAdd({ after: null })}>
                  {steps.length ? "Add a step before these" : "Add the first step"}
                </button>
                <ol ref={list} aria-label="Steps">
                  {steps.map(({ id, agent, handler, choice }) => (
                    <li key={id}>
                      <button
                        type="button" aria-pressed={id === step?.id && !shownLine}
                        onClick={() => { chooseStep(id); setFocus("heading"); }}
                      >
                        {id} <span className="state">{mark(id)
                          ? <span className="state failed">{mark(id)}</span>
                          : choice ? "Choice" : agent ?? choices.handlers.find(({ name }) => name === handler)?.label ?? handler}</span>
                        <Marks of={marks(plain, id)} />
                      </button>
                      <button type="button" className="plain" aria-label={`Add a step after ${id}`} onClick={() => openAdd({ after: id })}>
                        Add after
                      </button>
                    </li>
                  ))}
                </ol>
              </div>
              {place && (
                <AddStep
                  place={place} handlers={choices.handlers}
                  agents={choices.agents.map((name) => ({ name, description: agents.find((agent) => agent.name === name)?.description ?? "" }))}
                  onChoose={add} onClose={() => { setAdding(null); setFocus("opener"); }}
                />
              )}
              {shownLine && !place && (
                <LinePanel
                  from={shownLine.from} to={shownLine.to} {...{ steps, choices }} back={step?.id} takesFocus={!shownLine.inDiagram}
                  lockedInputs={lockedIn(shownLine.to, "inputs")} lockedLine={lockedLine(shownLine.from)}
                  onChange={(next) => change(next, shownLine.to)} onAdd={() => openAdd({ after: shownLine.from, before: shownLine.to })}
                  onRemove={removeLine} onOpen={(id) => { chooseStep(id); setFocus("heading"); }}
                  onClose={() => { opener.current = lineOpener.current; setLine(null); setFocus("opener"); }}
                />
              )}
              {step && !place && !shownLine && (
                <StepForm
                  key={`${step.was ?? "new"} ${step.was === null ? shownIndex : ""}`} // Not its name, which can be typed here
                  step={step} steps={steps} choices={choices} problems={problems.get(step.id)!}
                  locked={editing.opened!.locked}
                  grouped={base.some(({ id, when }) => id === step.was && when === "group")}
                  onChange={(next) => change(next)} onRenamed={setSelected} onAddAfter={(how) => openAdd({ after: step.id, branch: how === "branch" })}
                  startAt={startAt} asking={asking} onAsk={setAsking} onDelete={remove} onOpenLine={(from, to) => openLine(from, to, false)}
                />
              )}
            </div>
          </div>
        )}
      </section>
      <OtherSettings values={editing.opened!.others} />
      {notes && (
        <details>
          <summary>Notes in the file</summary>
          <p className="quiet">Runs don't use these. To change them, edit the file.</p>
          <pre>{notes}</pre>
        </details>
      )}
    </>
  );
}

const TYPED = "textarea, select, input:not([type=checkbox], [type=radio], [type=button])";

/** Ctrl or Cmd with Z, unless the browser has text of its own to undo. */
function useUndoKeys(undo: () => void, redo: () => void) {
  const latest = useRef({ undo, redo });
  latest.current = { undo, redo };
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "z" || !(event.ctrlKey || event.metaKey) || event.altKey) return;
      if (event.target instanceof Element && event.target.matches(TYPED)) return;
      event.preventDefault();
      latest.current[event.shiftKey ? "redo" : "undo"]();
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, []);
}
