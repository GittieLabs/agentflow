/** What a step receives as lines to it come and go, and what its parts are called. */
import type { Source } from "./api";
import { ITEM, output, RUN, SO_FAR, theRunsMessage } from "./steps";

const MESSAGE = "message"; // The name of a source that is all that a step receives

const named = (from: string) => (from === RUN ? "request" : from === ITEM ? "item" : from === SO_FAR ? "so-far" : from);

/** What a part is called until someone gives it a name. */
export function nameFor(source: Source, others: Source[]): string {
  const name = source.step === null ? "text" : named(source.step);
  const taken = others.map((other) => other.name);
  for (let number = 1; ; number++) {
    const tried = number > 1 ? `${name}-${number}` : name;
    if (!taken.includes(tried)) return tried;
  }
}

/** Whether someone gave it its name. */
export const isGiven = ({ step, name }: Source) =>
  ![name, name.replace(/-\d+$/, "")].includes(named(step ?? "text"));

/** Whether it is all that a step passes on. */
const isWhole = ({ step, value }: Source, from: string) => step === from && (value === `${from}.text` || (from === RUN && !value));

/** Give parts without a name one, or make the only one the message. */
function nameAll(inputs: Source[]): Source[] {
  const [only, ...rest] = inputs;
  if (!only) return [];
  if (!rest.length) {
    if (only.name && only.name !== MESSAGE && isGiven(only)) return inputs;
    return [only.step === RUN && isWhole(only, RUN) ? theRunsMessage : { ...only, name: MESSAGE }];
  }
  const done = inputs.map((each) => (each.name === MESSAGE ? { ...each, name: "" } : each));
  done.forEach((each, index) => {
    if (!each.name) done[index] = { ...each, name: nameFor(each, done) };
  });
  return done;
}

/** The output of another step is passed to it. If it is a first step with the run's message, this takes its place. */
export function receive(inputs: Source[], from: string, first = true): Source[] {
  if (inputs.some(({ step }) => step === from)) return inputs;
  if (first && inputs.some((each) => isWhole(each, RUN))) return swap(inputs, RUN, [from]);
  return nameAll([...inputs, output(from, "")]);
}

export function stopReceiving(inputs: Source[], from: string): Source[] {
  const left = inputs.filter(({ step }) => step !== from);
  return left.length === inputs.length ? inputs : nameAll(left);
}

/** Put the outputs of some steps where that of another was. */
export function swap(inputs: Source[], from: string, to: string[]): Source[] {
  if (!inputs.some((each) => isWhole(each, from))) return inputs;
  const others = inputs.filter((each) => !isWhole(each, from));
  const fresh = to.filter((id) => !others.some((each) => isWhole(each, id)));
  return nameAll(inputs.flatMap((each) => (
    isWhole(each, from) ? fresh.map((id, index) => output(id, index === 0 && isGiven(each) ? each.name : "")) : [each])));
}
