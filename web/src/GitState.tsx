import type { GitFile } from "./api";

export const onDay = (time: string) => new Date(time).toLocaleDateString("en-US", { dateStyle: "medium" });

/** A commit and its day, as in "a1b2c3d, Dec 14, 2026". */
export const Commit = ({ commit, committed_at }: Pick<GitFile, "commit" | "committed_at">) =>
  <><code>{commit}</code>{committed_at && `, ${onDay(committed_at)}`}</>;

/** A sentence about where a file stands in Git. Nothing if Git doesn't say. */
export function GitState({ git }: { git?: GitFile | null }) {
  if (!git) return null;
  if (git.state === "new") return <span>Not in Git yet.</span>;
  if (git.state === "ignored") return <span>Git ignores this file.</span>;
  const done = git.state === "committed";
  if (!git.commit) return <span>{done ? "Committed." : "Changed since it was committed."}</span>;
  return <span>{done ? "Committed in " : "Changed since "}<Commit {...git} />.</span>;
}

/** Where something is, and where that file stands. */
export const FromFile = ({ file, git }: { file: string; git?: GitFile | null }) =>
  <p className="from">This comes from <code>{file}</code>. <GitState git={git} /></p>;
