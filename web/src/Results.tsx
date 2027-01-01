/** What a step gave back, by name. The values come from a model, so they are only ever shown as text or Markdown. */
import { useEffect, useRef, useState } from "react";
import type { ResultValue } from "./api";
import { Markdown } from "./Markdown";

const AT_ONCE = 50;

interface Props {
  results: ResultValue[];
  /** Whether this has a heading of its own, above those of the results. */
  titled?: boolean;
}

export function Results({ results, titled = false }: Props) {
  const Name = titled ? "h5" : "h4";
  return (
    <div className="results">
      {titled && <h4>Results</h4>}
      {results.map(({ name, value }) => (
        <div key={name}>
          <Name>{name}</Name>
          <Value value={value} />
        </div>
      ))}
    </div>
  );
}

function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <p className="quiet">Left out</p>;
  if (typeof value === "boolean") return <p>{value ? "Yes" : "No"}</p>;
  if (Array.isArray(value)) return value.length ? <Items items={value} /> : <p className="quiet">An empty list</p>;
  if (typeof value === "object") {
    return (
      <dl>
        {Object.entries(value).map(([name, part]) => <div key={name}><dt>{name}</dt><dd><Value value={part} /></dd></div>)}
      </dl>
    );
  }
  const text = String(value);
  if (!text.trim()) return <p className="quiet">Empty</p>;
  return typeof value === "string" ? <Markdown text={text} /> : <p>{text}</p>;
}

function Items({ items }: { items: unknown[] }) {
  const [shown, setShown] = useState(AT_ONCE);
  const list = useRef<HTMLOListElement>(null);
  const left = items.length - shown;
  useEffect(() => {
    // Reading goes on with the first of those that were added
    if (shown > AT_ONCE) (list.current!.children[shown - AT_ONCE] as HTMLElement).focus();
  }, [shown]);
  return (
    <>
      <ol ref={list}>
        {items.slice(0, shown).map((item, index) => <li key={index} tabIndex={-1}><Value value={item} /></li>)}
      </ol>
      {left > 0 && (
        <button type="button" className="plain" onClick={() => setShown(shown + AT_ONCE)}>
          {left > AT_ONCE ? `Show ${AT_ONCE} more of ${left}` : `Show the last ${left}`}
        </button>
      )}
    </>
  );
}
