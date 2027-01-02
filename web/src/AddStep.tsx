/** Choosing what a new step does. It takes the place of the step's form. */
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import type { Choices } from "./api";
import type { Does, Place } from "./steps";

interface Props {
  place: Place;
  agents: { name: string; description: string }[];
  handlers: Choices["handlers"];
  /** Without anything, this is decided later. */
  onChoose: (does?: Does) => void;
  onClose: () => void;
}

interface Option {
  key: string;
  label: string;
  description: string;
  does: Does;
}

const titleFor = ({ after, before, branch }: Place) =>
  (after === null ? "Add a step at the start" : before !== undefined ? `Add a step between ${after} and ${before}` : `Add ${branch ? "another" : "a"} step after ${after}`);

export function AddStep({ place, agents, handlers, onChoose, onClose }: Props) {
  const [search, setSearch] = useState("");
  const panel = useRef<HTMLElement>(null);
  const id = useId();
  const title = titleFor(place);
  useEffect(() => (panel.current!.querySelector("input") ?? panel.current!.querySelector("h4"))!.focus(), [title]);

  const options: Option[] = [
    { key: "choice", label: "Choose a path", description: "Send the run one way or another, by what an earlier step found.", does: { choice: true } },
    ...agents.map(({ name, description }) => ({ key: `agent ${name}`, label: name, description, does: { agent: name } })),
    ...handlers.map(({ name, label, description }) => ({ key: `handler ${name}`, label, description, does: { handler: name } })),
  ];
  const words = search.trim().toLowerCase();
  const [called, about] = [({ label }: Option) => label, ({ description }: Option) => description]
    .map((of) => options.filter((option) => of(option).toLowerCase().includes(words)));
  const found = [...new Set([...called!, ...about!])]; // Names first

  const press = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape") {
      event.preventDefault(); // So that it doesn't leave the full window too
      onClose();
    }
    const by = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
    if (!by) return;
    const stops = [...panel.current!.querySelectorAll<HTMLElement>("input, li button")];
    const at = stops.indexOf(event.target as HTMLElement);
    if (at < 0) return;
    event.preventDefault();
    stops[at + by]?.focus();
  };
  return (
    <section ref={panel} className="detail step-form add-step" aria-labelledby={id} onKeyDown={press}>
      <h4 id={id} tabIndex={-1}>{title}</h4>
      {options.length === 1 && <p>Make an agent first, as steps choose from them. <a href="#/new/agent">New agent</a></p>}
      {options.length > 1 && (
        <div className="field">
          <label htmlFor={`${id}search`}>Find an agent or a Python function</label>
          <input id={`${id}search`} type="search" autoComplete="off" value={search} onChange={({ target }) => setSearch(target.value)} />
        </div>
      )}
      <p role="status" className={found.length ? "announce" : undefined}>{found.length ? "" : "Nothing matches."}</p>
      <ul aria-label="What it can do">
        {found.map(({ key, label, description, does }) => (
          <li key={key}>
            <button type="button" onClick={() => onChoose(does)}>
              <span className="choice-name">{label}</span>{" "}
              {description && <span className="quiet">{description}</span>}
            </button>
          </li>
        ))}
      </ul>
      <div className="buttons">
        <button type="button" onClick={() => onChoose()}>Decide later</button>
        <button type="button" className="plain" onClick={onClose}>Don't add a step</button>
      </div>
    </section>
  );
}
