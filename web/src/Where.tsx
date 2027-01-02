/** Seeing where a message goes, without running anything. */
import { useRef, useState, type FormEvent } from "react";
import { asApiError, call, type ApiError, type Asked, type Edit, type Where } from "./api";
import { ProblemList } from "./App";
import { wordsFor } from "./asking";
import { addressOf } from "./Manage";
import { inWords } from "./steps";

/** Each choice, and why it was made. */
export function Went({ asked, label = "Where it goes" }: { asked: Asked[]; label?: string }) {
  return (
    <ol className="went" aria-label={label}>
      {wordsFor(asked).map(({ went, to, said }, index) => {
        const { kind } = asked[index]!;
        return (
          <li key={index}>
            <p>{went}{to !== null && <> {kind ? <a href={addressOf(kind, to)}>{to}</a> : to}</>}</p>
            {said && <p className="quiet">{said}</p>}
          </li>
        );
      })}
    </ol>
  );
}

/** Asks where messages go. Only the last answer counts. */
export function useWhere() {
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<{ of: string; where: Where } | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const last = useRef(0);
  const look = async (message: string, edit?: Edit) => {
    const mine = ++last.current;
    setBusy(true);
    setProblem(null);
    try {
      const where = await call<Where>("/api/where", { message, edit });
      if (mine === last.current) setFound({ of: keyOf(message, edit), where });
    } catch (error) {
      if (mine !== last.current) return;
      setFound(null);
      setProblem(asApiError(error));
    } finally {
      if (mine === last.current) setBusy(false);
    }
  };
  return { busy, found, problem, look };
}

export const keyOf = (message: string, edit?: Edit) => JSON.stringify([message, edit]);

/** What was found, and whether it is still for what is in the form. */
export function Found({ looking: { busy, found, problem }, of }: { looking: ReturnType<typeof useWhere>; of: string }) {
  const where = found?.where;
  return (
    <div className="found" role="status" aria-busy={busy}>
      {busy && <p>Choosing…</p>}
      {problem && <div className="notice bad"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
      {!busy && where && (
        <>
          {found.of !== of && <p className="notice">This is for what was here before you changed it.</p>}
          {where.steps.length > 0 && <Went asked={where.steps} />}
          {where.problem && <p className="notice bad">{where.problem}</p>}
          {!where.problem && where.needs.length > 0 && <p>To run, it also needs {inWords(where.needs)}.</p>}
        </>
      )}
    </div>
  );
}

/** Tries a message with changes that haven't been saved. */
export function WhereForm({ edit }: { edit: Edit }) {
  const [message, setMessage] = useState("");
  const looking = useWhere();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!looking.busy) void looking.look(message, edit);
  };
  return (
    <form className="start" onSubmit={submit}>
      <p>This uses your changes without saving them. It only chooses, so nothing runs.</p>
      <div>
        <label htmlFor="try-message">Message</label>
        <textarea id="try-message" rows={3} required value={message} onChange={({ target }) => setMessage(target.value)} />
      </div>
      <button className="primary" disabled={looking.busy}>Choose</button>
      <Found looking={looking} of={keyOf(message, edit)} />
    </form>
  );
}
