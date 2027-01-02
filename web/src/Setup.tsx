import { useCallback, useState, type ReactNode } from "react";
import {
  asApiError, call, type AgentConfig, type GitFile, type Kind, type Project, type Source, type StepConfig, type WorkflowConfig,
} from "./api";
import { findAt } from "./find";
import { FromFile } from "./GitState";
import { usePolling } from "./live";
import { addressOf } from "./Manage";
import { Markdown } from "./Markdown";
import { GivesBack } from "./Returns";
import { asText } from "./text";

const agentAddress = (name: string) => `#/agent/${encodeURIComponent(name)}`;

interface Props {
  project: Project;
  kind: Kind;
  /** Its address. */
  name: string;
  git?: GitFile | null;
}

/** How an agent or workflow is set up, kept up to date. Give it a key, so that each one starts afresh. */
export function Setup({ project, kind, name, git }: Props) {
  const [config, setConfig] = useState<AgentConfig | WorkflowConfig | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(async () => {
    try {
      setConfig(await call(`/api/config/${kind}/${encodeURIComponent(name)}`));
      setProblem("");
    } catch (error) {
      setProblem(asApiError(error).message); // Only shown if there is nothing better to show
    }
  }, [kind, name]);
  usePolling(refresh, true);

  if (!config) return problem ? <p className="notice">How this is set up can't be shown. {problem}</p> : null;
  return (
    <section className="setup" aria-labelledby="setup">
      <header>
        <h3 id="setup">How it's set up</h3>
        <FromFile file={config.file} git={git} />
      </header>
      {"steps" in config ? <WorkflowSetup config={config} project={project} /> : <AgentSetup config={config} project={project} />}
    </section>
  );
}

function AgentSetup({ config, project }: { config: AgentConfig; project: Project }) {
  const { provider, model, model_from, instructions, tools, context, results } = config;
  return (
    <>
      <div>
        <h4>Model</h4>
        {model ? <p>{model}, from {provider}</p> : <p>No model is chosen.</p>}
        {model_from && model_from !== config.file && <p className="quiet">Set in {model_from}</p>}
      </div>
      <div>
        <h4>Instructions</h4>
        {instructions.trim() ? <Markdown text={instructions} original /> : <p>It has no instructions.</p>}
      </div>
      {results.length > 0 && (
        <div>
          <h4>Gives back</h4>
          <GivesBack results={results} />
        </div>
      )}
      {context.length > 0 && (
        <div>
          <h4>Shared text</h4>
          <p className="quiet">Added after the instructions, in this order.</p>
          <ul aria-label="Shared text">
            {context.map((part) => (
              <li key={part.name}>
                <details>
                  <summary>{part.name}</summary>
                  {part.text === null ? <p>This file can't be read.</p> : <Markdown text={part.text} original />}
                </details>
                {part.when && <p className="quiet">Only when <code>{part.when}</code></p>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <h4>Tools</h4>
        {!tools.length && <p>It can't use any tools.</p>}
        <ul aria-label="Tools">
          {tools.map((tool) => (
            <li key={tool.name}>
              <strong>{tool.found && findAt(project.tools, tool.name) ? <a href={addressOf("tool", tool.name)}>{tool.label}</a> : tool.label}</strong> {tool.label !== tool.name && <code>{tool.name}</code>}
              {tool.needs_approval && <span className="state held">Needs your approval</span>}
              {!tool.found && <span className="state failed">This tool doesn't exist</span>}
              {tool.description && <p className="lines">{tool.description}</p>}
            </li>
          ))}
        </ul>
      </div>
      <Limits config={config} />
    </>
  );
}

const count = (value: unknown) => Number(value).toLocaleString("en-US");

function Limits({ config: { settings, chosen } }: { config: AgentConfig }) {
  const row = (title: string, key: string, words: string) => (
    <div><dt>{title}</dt><dd>{words}{!chosen.includes(key) && " (default)"}</dd></div>
  );
  const orNone = (value: unknown, unit: string) => (value == null ? "No limit" : `${count(value)} ${unit}`);
  return (
    <div>
      <h4>Limits and options</h4>
      <dl>
        {row("Longest reply", "max_tokens", `${count(settings.max_tokens)} tokens`)}
        {row("Rounds of tool use", "max_tool_rounds", count(settings.max_tool_rounds))}
        {row("Total tokens", "max_total_tokens", orNone(settings.max_total_tokens, "tokens"))}
        {row("Time", "max_seconds", orNone(settings.max_seconds, "seconds"))}
        {row("Several tools at once", "parallel_tool_calls", settings.parallel_tool_calls ? "Yes" : "No")}
        {/* Some models don't use it, so the default could be wrong */}
        {chosen.includes("temperature") && row("Temperature", "temperature", String(settings.temperature))}
        {Object.keys(settings.params ?? {}).length > 0 && (
          <div><dt>Options for the model</dt><dd><pre>{asText(settings.params)}</pre></dd></div>
        )}
      </dl>
    </div>
  );
}

function WorkflowSetup({ config, project }: { config: WorkflowConfig; project: Project }) {
  return (
    <ol>
      {config.steps.map((step, index) => <StepSetup key={index} step={step} project={project} />)}
    </ol>
  );
}

function StepSetup({ step, project }: { step: StepConfig; project: Project }) {
  const known = project.agents.some((agent) => agent.name === step.agent);
  if (step.choice) return <ChoiceSetup id={step.id} choice={step.choice} />;
  return (
    <li>
      <h4>{step.id}</h4>
      {step.agent
        ? <p>Agent: {known ? <a href={agentAddress(step.agent)}>{step.agent}</a> : step.agent}</p>
        : <p>Python function: {step.label}{step.label !== step.handler && <> <code>{step.handler}</code></>}</p>}
      {step.description && <p className="quiet lines">{step.description}</p>}
      {step.repeats && <p>Repeats for each item in {origin(step.repeats)}</p>}
      <p>Receives {received(step.inputs)}</p>
      {!step.repeats && !!step.results?.length && <p>Gives back {inWords(step.results.map(({ name }) => name))}</p>}
      {step.next.length > 0 && <p>Then {inWords(step.next)}</p>}
      {step.mode !== "sync" && <p>Can run at the same time as other steps</p>}
      {step.stops_run && <p>If it fails, the run stops</p>}
    </li>
  );
}

function ChoiceSetup({ id, choice: { take, paths, otherwise } }: { id: string; choice: NonNullable<StepConfig["choice"]> }) {
  return (
    <li>
      <h4>{id}</h4>
      <p>Takes {take === "first" ? "the first path" : "every path"} that fits</p>
      <ul aria-label="Paths">
        {paths.map(({ label, to, rules }, index) => (
          <li key={index}>{label}: if {rules.join(" and ")}. {to.length ? `Goes to ${inWords(to)}.` : "Nothing more runs."}</li>
        ))}
        <li>Otherwise: {otherwise.length ? `goes to ${inWords(otherwise)}.` : "nothing more runs."}</li>
      </ul>
    </li>
  );
}

function received(inputs: Source[]): ReactNode {
  if (!inputs.length) return "an empty message";
  if (inputs.length === 1 && inputs[0]!.name === "message") return origin(inputs[0]!);
  return inWords(inputs.map((input) => `${input.name}: ${origin(input)}`), ", and ");
}

function origin({ value, step, artifact }: Source): string {
  if (step === null) return `“${value}”`;
  if (step === "__initial__") return "the run's message";
  if (step === "__loop_accumulator__") return "the results so far";
  const from = step === "__loop__" ? "the current item" : step;
  if (artifact) return `${artifact} from ${from}`;
  return step === "__loop__" ? from : `the output of ${from}`;
}

const inWords = (parts: string[], last = " and ") =>
  parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")}${last}${parts.at(-1)}`;

/** A link from a run, which doesn't keep the setup it used. */
export function SetupLink({ agent, project }: { agent: string | null; project: Project }) {
  if (!agent || !project.agents.some(({ name }) => name === agent)) return null;
  return <a href={agentAddress(agent)}>How {agent} is set up now</a>;
}
