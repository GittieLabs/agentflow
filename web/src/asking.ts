/** Where a message goes: in words, and as a diagram. */
import type { Asked, Project, Step } from "./api";
import type { Shown } from "./Graph";

/** Say where each choice led, and how it was made. */
export function wordsFor(asked: Asked[]): { went: string; to: string | null; said: string }[] {
  return asked.map(({ name, how, why }, index) => {
    const reason = why && `It said: “${why}”`;
    return {
      went: name === null ? "Nobody answers" : index ? "Then to" : "Went to", to: name,
      said: how === "rule" ? why : how === "only one" ? "The only one here"
        : how === "nothing fits" ? [name === null ? "Nothing fits." : "Nothing else fitted.", reason].filter(Boolean).join(" ") : reason,
    };
  });
}

// ── The diagram ──────────────────────────────────────────────────────────────

/** Nothing in a project can be called these. */
export const MESSAGE = " message";
const NOTHING = " nothing";
export const KIND_WORDS = { agent: "Agent", workflow: "Workflow", domain: "Domain" };

/** A box of the diagram, and the page it opens. */
export interface PlaceStep extends Step {
  title: string;
  note: string;
  leads: { kind: "agent" | "workflow" | "domain"; name: string } | null;
}

/** Everywhere that a message can go. */
export function stepsOf({ domains, asking }: Pick<Project, "domains" | "asking">): PlaceStep[] {
  const box = (id: string, title: string, note: string, leads: PlaceStep["leads"], next: string[] = []): PlaceStep =>
    ({ id, title, note, leads, next, agent: null, handler: null, repeats: false });
  const nothing = (id: string, otherwise: PlaceStep["leads"]) => box(id, "Nothing fits", otherwise ? `Goes to ${otherwise.name}` : "Nobody answers", otherwise);
  const inDomains = domains.flatMap(({ name, address, members, otherwise }) => {
    const places = members.map((member, index) => {
      const twice = members.findIndex((each) => each.name === member.name) < index; // An agent and a workflow
      return box(`${address}/${member.name}${twice ? " " : ""}`, member.name, KIND_WORDS[member.kind], member);
    });
    const isMember = otherwise && members.some((each) => each.kind === otherwise.kind && each.name === otherwise.name);
    const own = otherwise && !isMember ? [nothing(`${address}/${NOTHING}`, otherwise)] : [];
    const last = otherwise ? own.map(({ id }) => id) : [NOTHING];
    return [box(address, name, KIND_WORDS.domain, { kind: "domain", name: address }, [...places.map(({ id }) => id), ...last]), ...places, ...own];
  });
  return [
    box(MESSAGE, "A message", "", null, [...domains.map(({ address }) => address), NOTHING]), ...inDomains, nothing(NOTHING, asking?.otherwise ?? null)];
}

/** Which places a message went through. */
export function shownFor(steps: PlaceStep[], asked: Asked[]): Record<string, Shown> {
  const path = [MESSAGE];
  for (const { kind, name } of asked) {
    const from = steps.find(({ id }) => id === path.at(-1))!;
    const after = from.next.map((id) => steps.find((step) => step.id === id)!);
    const to = after.find(({ id, leads }) => !id.endsWith(NOTHING) && leads?.kind === kind && leads?.name === name)
      ?? (kind === "domain" ? undefined : after.find(({ id }) => id.endsWith(NOTHING)));
    if (!to) break; // It has changed since
    path.push(to.id);
  }
  return Object.fromEntries(steps.map(({ id }) => {
    const at = path.indexOf(id);
    return [id, at < 0 ? { state: "not_chosen", words: "Not chosen" } : { state: "completed", words: "Chosen", to: path.slice(at + 1, at + 2) }];
  }));
}
