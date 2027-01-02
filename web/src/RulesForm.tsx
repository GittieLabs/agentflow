/** Rules that send a message somewhere by its words. */
import { useRef, useState } from "react";
import type { Rule } from "./api";
import type { Editing } from "./edit";
import { Notes, ownProblems } from "./Field";
import { moved, useListFocus } from "./focus";
import { alsoFits, isPlain, wordsIn } from "./rules";

const NOBODY = "direct"; // What files call it

export function RulesForm({ editing, places }: { editing: Editing; places: string[] }) {
  const rows = (editing.values.rules ?? []) as Rule[];
  const locked = editing.opened!.locked.rules;
  const { list, otherwise, changed } = useListFocus<HTMLOListElement, HTMLButtonElement>();
  const [said, setSaid] = useState("");
  const set = (rules: Rule[]) => editing.set({ rules });
  const about = (setting: string) => ownProblems(editing).filter((problem) => problem.setting === setting);
  const called = (row: Rule) => (row.words.length ? `“${row.words.join(", ")}”` : row.written ?? "");
  const move = (from: number, by: number) => {
    set(moved(rows, from, from + by));
    setSaid(`${called(rows[from]!) || "It"} is now rule ${from + by + 1}.`);
    changed(by < 0 ? "up" : "down", from + by);
  };
  const remove = (index: number) => {
    set(rows.filter((_, at) => at !== index));
    setSaid(called(rows[index]!) ? `The rule for ${called(rows[index]!)} is removed.` : "The rule is removed.");
    changed("removed", index);
  };
  const add = () => {
    set([...rows, { was: null, words: [], goes_to: "", written: null }]);
    setSaid("");
    changed("added", rows.length);
  };
  return (
    <fieldset aria-describedby="notes-rules">
      <legend>Rules</legend>
      <p className="quiet">They look for words in the message, before any model is asked. The first that fits wins. Capitals don't matter.</p>
      <ol className="paths" ref={list} aria-label="Rules">
        {rows.map((row, index) => (
          <li key={index}>
            <OneRule
              row={row} index={index} last={rows.length - 1} places={places} about={(part) => about(`rules.${index}${part}`)}
              set={(next) => set(rows.map((each, at) => (at === index ? next : each)))} onMove={(by) => move(index, by)} onRemove={() => remove(index)}
            />
          </li>
        ))}
      </ol>
      <p role="status" className={said ? "quiet" : "announce"}>{said}</p>
      <Notes id="notes-rules" locked={locked} problems={about("rules")} />
      {!locked && <button type="button" ref={otherwise} onClick={add}>Add a rule</button>}
    </fieldset>
  );
}

interface RuleProps {
  row: Rule;
  index: number;
  last: number;
  places: string[];
  about: (part: string) => ReturnType<typeof ownProblems>;
  set: (row: Rule) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}

function OneRule({ row, index, last, places, about, set, onMove, onRemove }: RuleProps) {
  const number = index + 1;
  const id = `rule-${index}`;
  const typed = useRef(""); // As it was typed, such as a comma with nothing after it yet
  const text = JSON.stringify(wordsIn(typed.current)) === JSON.stringify(row.words) ? typed.current : row.words.join(", ");
  const [wrongWords, wrongPlace] = [about(".words"), about(".goes_to")];
  const isWrong = (problems: typeof wrongWords) => problems.some(({ severity }) => severity === "error") || undefined;
  const plain = isPlain(row);
  return (
    <fieldset className="path">
      <legend>Rule {number}</legend>
      <span className="move">
        {last > 0 && (
          <>
            <button type="button" aria-label={`Move rule ${number} up`} disabled={index === 0} onClick={() => onMove(-1)}>↑</button>
            <button type="button" aria-label={`Move rule ${number} down`} disabled={index === last} onClick={() => onMove(1)}>↓</button>
          </>
        )}
        <button type="button" className="remove" aria-label={`Remove rule ${number}`} onClick={onRemove}>Remove</button>
      </span>
      {plain ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-words`}>If the message contains</label>
            <input
              id={`${id}-words`} autoComplete="off" value={text} placeholder="Such as refund, money back" aria-describedby={`notes-${id}-words`} aria-invalid={isWrong(wrongWords)}
              onChange={({ target }) => {
                typed.current = target.value;
                set({ ...row, words: wordsIn(target.value) });
              }}
            />
            <Notes id={`notes-${id}-words`} hint={`Put commas between words. Any of them is enough. ${alsoFits(row.words)}`.trim()} problems={wrongWords} />
          </div>
          <div className="field">
            <label htmlFor={`${id}-to`}>goes to</label>
            <select
              id={`${id}-to`} value={row.goes_to} aria-describedby={`notes-${id}-to`} aria-invalid={isWrong(wrongPlace)}
              onChange={({ target }) => set({ ...row, goes_to: target.value })}
            >
              {!row.goes_to && <option value="">Choose one</option>}
              {places.map((name) => <option key={name}>{name}</option>)}
              {row.goes_to && !places.includes(row.goes_to) && <option value={row.goes_to}>{row.goes_to === NOBODY ? "Nobody" : `${row.goes_to}, which isn't here`}</option>}
            </select>
            <Notes id={`notes-${id}-to`} problems={wrongPlace} />
          </div>
        </>
      ) : (
        <div>
          <pre>{row.written ?? row.words.join(" or ")}</pre>
          <p>goes to {row.goes_to === NOBODY ? "nobody" : row.goes_to}</p>
          <p className="quiet">{row.written !== null ? "This rule was written by hand. You can move or remove it here." : "A word here has a comma in it, so it can only be changed in the file."}</p>
          <Notes id={`notes-${id}-hand`} problems={[...wrongWords, ...wrongPlace]} />
        </div>
      )}
      <Notes id={`notes-${id}`} problems={about("")} />
    </fieldset>
  );
}
