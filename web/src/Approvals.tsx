import { useState } from "react";
import { asApiError, call, runPath, type Approval } from "./api";
import { asText, visible } from "./text";

export function Approvals({ runId, approvals }: { runId: string; approvals: Approval[] }) {
  return (
    <div className={approvals.length ? "approvals" : "announce"}>
      <p role="status" className="announce">
        {approvals.length > 0 && `${approvals.length} waiting for your approval`}
      </p>
      {approvals.map((approval) => <Request key={approval.id} runId={runId} approval={approval} />)}
    </div>
  );
}

function Request({ runId, approval }: { runId: string; approval: Approval }) {
  const [denying, setDenying] = useState(false);
  const [reason, setReason] = useState("");
  const [sent, setSent] = useState(false);
  const [problem, setProblem] = useState("");

  const answer = async (approved: boolean) => {
    setSent(true);
    setProblem("");
    try {
      await call(runPath(runId, `approvals/${approval.id}`), { approved, reason: approved ? "" : reason });
    } catch (error) {
      const { status, message } = asApiError(error);
      setProblem(message);
      if (status !== 409) setSent(false); // It is still waiting, so let them try again
    }
  };
  const input = approval.input;
  const fields = input && typeof input === "object" && !Array.isArray(input) ? Object.entries(input) : null;
  return (
    <article aria-label={`${approval.label} needs your approval`}>
      <h3>{visible(approval.label)} <code>{visible(approval.tool)}</code></h3>
      <p>{approval.agent} wants to use this{approval.node && ` in the step ${approval.node}`}.</p>
      {approval.calls && <p>It calls <code>{visible(approval.calls)}</code></p>}
      {fields?.length === 0 && <p className="quiet">It takes no details.</p>}
      {fields ? (
        <dl>
          {fields.map(([name, value]) => (
            <div key={name}><dt>{visible(name)}</dt><dd>{visible(asText(value))}</dd></div>
          ))}
        </dl>
      ) : <pre>{visible(asText(input))}</pre>}
      {denying && (
        <p className="reason">
          <label htmlFor={`reason-${approval.id}`}>Reason, which the agent will see (optional)</label>
          <input id={`reason-${approval.id}`} autoFocus value={reason} onChange={(e) => setReason(e.target.value)} />
        </p>
      )}
      <p className="buttons">
        <button className="primary" disabled={sent} onClick={() => answer(true)}>Allow</button>
        <button disabled={sent} onClick={() => (denying ? answer(false) : setDenying(true))}>Deny</button>
        {denying && !sent && <button className="plain" onClick={() => setDenying(false)}>Cancel</button>}
      </p>
      {problem && <p role="alert">{problem}</p>}
    </article>
  );
}
