/** What a line between two steps passes. It takes the place of the step's form. */
import { useEffect, useRef } from "react";
import type { Choices } from "./api";
import { labelsOf } from "./choice";
import { asStep, carried, flawsIn, inFull, OUTPUT } from "./flow";
import { listIn, resultsOf } from "./giving";
import { findFlaws, ResultName } from "./Sources";
import { Group, Radio } from "./StepForm";
import { inWords, pass, type EditedStep } from "./steps";

interface Props {
  from: string;
  to: string;
  steps: EditedStep[];
  choices: Choices;
  /** Why what the second step receives can't be changed here, and why the line can't. */
  lockedInputs?: string;
  lockedLine?: string;
  /** The step whose form comes back. */
  back?: string;
  /** Whether the keyboard focus goes here, as it does when this wasn't opened in the diagram. */
  takesFocus: boolean;
  onChange: (steps: EditedStep[]) => void;
  onAdd: () => void;
  onRemove: () => void;
  onOpen: (id: string) => void;
  onClose: () => void;
}

const called = (names: string[], flaws?: Record<string, string>) => names.map((name) => (name === OUTPUT ? "its output" : inFull(name, flaws)));

/** When a line from a choice is taken, or null if it comes from another step. */
const takenFor = (steps: EditedStep[], from: string, to: string) => {
  const choice = steps.find(({ id }) => id === from)?.choice;
  return choice ? labelsOf(choice).find((line) => line.to === to)?.label ?? "" : null;
};

/** What a line passes, in a few words. */
export function passes(steps: EditedStep[], choices: Choices, from: string, to: string): string {
  const taken = takenFor(steps, from, to);
  if (taken !== null) return taken === "otherwise" ? "taken otherwise" : `taken for ${taken}`;
  const following = asStep(steps.find(({ id }) => id === to)!, findFlaws(steps, choices));
  const carries = carried(from, following)!;
  return carries.length ? `passes ${called(carries, flawsIn(from, following)).join(", ")}` : "only sets the order";
}

export function LinePanel({ from, to, steps, choices, lockedInputs, lockedLine, back, takesFocus, onChange, onAdd, onRemove, onOpen, onClose }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (takesFocus) heading.current!.focus();
  }, [takesFocus, from, to]);
  const taken = takenFor(steps, from, to);
  const { inputs, repeats, choice } = steps.find(({ id }) => id === to)!;
  const parts = inputs.filter(({ step }) => step === from);
  const [part] = parts;
  const name = part && listIn(from, part.value);
  const isOutput = part?.value === `${from}.text`;
  const list = repeats?.step === from ? listIn(from, repeats.value) ?? repeats.value : null;
  // The form for the second step has room for everything
  const isMore = parts.length > 1 || list !== null || (part && !isOutput && (name == null || name.includes(".")));
  const source = steps.find(({ id }) => id === from);
  const { known, certain } = resultsOf(source, choices);
  const set = (what: Parameters<typeof pass>[3]) => onChange(pass(steps, from, to, what));
  return (
    <section className="detail step-form" aria-labelledby="line-heading">
      <h4 id="line-heading" ref={heading} tabIndex={-1}>From {from} to {to}</h4>
      {taken !== null && (
        <Group legend="When it is taken" id="passes">
          <p className="lines">{taken}</p>
          <p className="quiet">A choice passes nothing on. {choice ? "" : `What ${to} receives is chosen there.`}</p>
          <button type="button" onClick={() => onOpen(from)}>Change how {from} chooses</button>
        </Group>
      )}
      {taken === null && choice && <p>A choice receives nothing. Its rules look at earlier steps.</p>}
      {taken === null && !choice && <Group legend="What it passes" id="passes" locked={lockedInputs}>
        {isMore ? (
          <>
            {list !== null && <p>{to} repeats for each item in {list}.</p>}
            {part && <p>{to} receives {inWords(called(parts.map(({ value }) => (value === `${from}.text` ? OUTPUT : listIn(from, value) ?? value))))}.</p>}
            <button type="button" onClick={() => onOpen(to)}>Change what {to} receives</button>
          </>
        ) : (
          <div className="choices">
            <Radio name="passes" label="Its output" checked={isOutput} disabled={!!lockedInputs} onChange={() => set("output")} />
            {(name != null || known.length > 0 || !certain) && (
              <Radio name="passes" label="A named result" checked={name != null} disabled={!!lockedInputs} onChange={() => set({ result: known[0]?.name ?? "" })} />
            )}
            {name != null && (
              <div className="field">
                <ResultName
                  id="passes-result" label="Name of the result" notes="notes-step-passes" value={name} locked={!!lockedInputs} {...{ source, steps, choices }}
                  onChange={(result) => set({ result })}
                />
              </div>
            )}
            <Radio name="passes" label="Nothing. It only sets the order." checked={!part} disabled={!!lockedInputs} onChange={() => set("nothing")} />
          </div>
        )}
      </Group>}
      <Group id="line" locked={lockedLine}>
        <div className="buttons">
          <button type="button" disabled={!!lockedLine} onClick={onAdd}>Add a step here</button>
          <button type="button" disabled={!!lockedLine} onClick={onRemove}>Remove this connection</button>
        </div>
      </Group>
      {back !== undefined && <button type="button" className="plain" onClick={onClose}>Back to {back}</button>}
    </section>
  );
}
