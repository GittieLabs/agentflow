import { useState, type FormEvent } from "react";
import { asApiError, call } from "./api";

/** Find the token in the link the terminal shows. */
export const tokenIn = (text: string) => /#token=([\w-]+)/.exec(text)?.[1];

export function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await call("/api/session", { token: tokenIn(text) ?? text.trim() });
      onSignedIn();
    } catch (error) {
      setProblem(asApiError(error).message);
    }
  };
  return (
    <main className="center">
      <form className="sign-in" onSubmit={submit}>
        <h1>Sign in</h1>
        <p>Open the link shown in the terminal where AgentFlow is running, or paste it here.</p>
        <label htmlFor="token">Link or token</label>
        <input id="token" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false} />
        {problem && <p role="alert" className="notice bad">{problem}</p>}
        <button className="primary">Sign in</button>
        <p className="quiet">With Docker, <code>docker compose logs</code> shows the link.</p>
      </form>
    </main>
  );
}
