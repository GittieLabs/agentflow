# AgentFlow: publishing, provider fixes, agentic loop, and visual interface scope

Status: approved by Keith on 2026-12-30. The OpenAI reasoning fix and Responses API provider were added
the same day at his request.

## Intent

Keep releasing AgentFlow to PyPI as an individual, at no cost. Make its features work with any
provider. Give agents a dependable loop for taking turns calling functions. Work out what a visual
interface would take before building one.

**Not included:** moving the GitHub repo, renaming the package, building the visual interface,
agents calling other agents, and streaming.

## 1. Publishing

**Decided by Keith:** keep the name `gittielabs-agentflow`, keep the repo at `GittieLabs/agentflow`,
and publish as an individual.

**Current state, checked 2026-12-30:**
- PyPI lists no organization for the project. The sole owner is the user `keithelliott`.
- 0.12.0 was published from this repo on 2026-09-04 through trusted publishing, with no stored token.
- A GitHub organization and a PyPI organization are separate things.
- PyPI charges company organizations $5 per member per month. Community organizations are free.
  Source: https://docs.pypi.org/organization-accounts/pricing-and-payments/

**Approaches**

| Option | Trade-off |
|---|---|
| **Individual owner, existing release workflow (chosen)** | Free, with no migration |
| Paid PyPI organization | $5 per member per month for team features a single owner doesn't need |
| Upload by hand with the token in `~/.pypirc` | Works without GitHub, but relies on a long-lived token; fallback only |

**Changes**
- Set the package author to Keith Elliott, with no email unless Keith supplies one.
- Leave the package name, links and release workflow alone.
- Release 0.12.1 with the provider fixes. This also confirms that publishing still works.
- If PyPI rejects the upload, check the project's trusted publisher settings before using the token.

Pushing a version tag publishes immediately, so each tag needs Keith's explicit go-ahead.

## 2. Provider fixes (0.12.1)

These come before the loop because the loop depends on them.

**Complexity classifier**
- Accept any provider: `ComplexityClassifier(llm=provider)`, as the docs already show.
- Keep `api_key=` and `model=` working, routed through `AnthropicProvider`. That also fixes newer
  Anthropic SDKs, where the `temperature` argument currently causes every call to fail.
- Replace the old default model, and allow enough output tokens for models that think first.
- Still return "SIMPLE" on failure, with a logged warning.
- Correct the docs example: `classify()` returns a string, not a plan, and `DAGExecutor` takes its
  runner in `execute()`, not its constructor.

**Tool calls**
- Run returned tool calls even when the server labels the response `stop`.
- Report truncated responses as `max_tokens`, and never run tool calls from one.
- Return malformed tool arguments to the model as an error. Today they become `{}` and the tool runs.

**OpenAI reasoning models**
- They reject `max_tokens`, and often `temperature`. Adjust and retry when the API says so.

**Tests:** fix the two S3 tests that fail when `boto3` is installed. Their fake error class is
removed before the test body runs. The storage code is not at fault.

## 3. Agentic loop (0.13.0)

**Approaches**

| Option | Trade-off |
|---|---|
| **Extend `AgentExecutor` (recommended)** | Workflows get it automatically; existing behavior must be protected |
| Separate `AgentLoop` class | Isolated, but creates two loops to maintain and needs new workflow wiring |
| Use a vendor's agent SDK | Less code, but ties the loop to one provider |

**Agent settings**

| Setting | Default | Effect |
|---|---|---|
| `max_tool_rounds` | 6 (existing) | Maximum rounds of tool calls |
| `max_total_tokens` | none | Token limit across the run |
| `max_seconds` | none | Time limit for the run |
| `parallel_tool_calls` | `false` | Run calls from the same turn together |
| `require_approval` | empty | Tools that need approval before running |

Parallel calls are opt-in because tools with side effects may depend on order.

**Behavior**
- **Limits:** checked between steps, so a running tool is not interrupted. The final answer can take
  a run slightly over its token or time limit.
- **Final answer:** at a limit, make one more model call asking for an answer from the results so
  far. If that yields no text, use today's raw-results fallback. `exhausted_rounds` stays, and a new
  `stop_reason` says which limit was reached.
- **Approval:** the application supplies an async function that approves or denies a call. A denial
  goes back to the model as a tool error. Requiring approval without supplying the function fails at
  startup. Approval waits within the running process; it does not survive a restart.
- **Transcript:** each result includes its full message list. Passing it back as `history` resumes the
  conversation. Helpers convert it to and from JSON.
- **Reasoning replay:** providers save what they need to send a turn back, in a form that survives
  JSON conversion. It is used only by the same provider and model; anything else gets plain text and
  tool calls.
  - *Claude* requires its thinking blocks during a tool loop, and AgentFlow drops them today. Newer
    models can return an error if the system prompt changed since the thinking was written, and
    AgentFlow rebuilds that prompt on each run. So thinking is sent back only for the turn in progress.
  - *OpenAI Responses* requires reasoning items to be sent back with tool results.
  - *Gemini* already replays its raw response, but that is lost when a transcript is saved.
- **Tool allowlist:** if an agent lists its tools, a call to any other tool is refused. Today it runs.
- **Events:** add events for approvals and for reaching a limit.

**Done when**
- Tests cover each setting and behavior above, and existing agents behave the same except for the
  final answer at a limit.
- One shared set of loop tests passes for the Anthropic, OpenAI-compatible, OpenAI Responses and
  Gemini adapters.
- A workflow test runs a multi-round agent node.
- The docs include a guide with a working example.

### OpenAI Responses API provider

OpenAI's reasoning guide says Chat Completions doesn't support function calling with GPT-6 Astra or
GPT-6.1 Sol. Source: https://developers.openai.com/api/docs/guides/reasoning

| Option | Trade-off |
|---|---|
| **Separate `OpenAIResponsesProvider` (chosen)** | Clear choice of API; one more adapter to maintain |
| Switch the existing provider to Responses | Breaks Ollama, Groq and other compatible servers |
| Choose the API from the model name | Needs a list of models that goes out of date |

- Conversations stay on our side: requests set `store` to false and ask for encrypted reasoning.
  Callers can override both through `params`.
- Tools are sent as non-strict, so existing schemas keep working.
- Incomplete responses never run tools, and failed responses raise an error.

## 4. Visual interface (scope only)

**Approaches**

| Option | Trade-off |
|---|---|
| **One web app, shipped as a Docker image (chosen)** | Same image runs locally and in the cloud; needs Docker installed |
| Tauri desktop app | Ruled out: not needed, and must bundle Python |
| Hosted service first | Easy to share, but needs accounts, isolation and secret storage from the start |

**Shape:** a Docker image runs `agentflow serve`, a small Python server with a browser interface. The
project folder is mounted into the container. The existing Markdown config files remain the source of
truth, so they still work with git and a text editor.

**What is missing today**
- A project runner that builds providers, tools, agents and workflows from a folder. Applications
  currently write this themselves.
- Saving config files safely. The loader only reads them today.
- Run history, cancellation, and live progress in the browser. The existing events supply the data.

| Stage | Result | Main risk |
|---|---|---|
| A. Project runner and command line | Run a workflow from a folder | Defining how Python tools are found |
| B. Browser runner in Docker | Start runs, watch progress, approve tools, on your own machine | Reconnecting to a live run; installing the packages a project's tools need |
| C. Visual editor | Edit agents and workflow graphs | Preserving hand-written files |
| D. Cloud hosting | Run the same image on a server | Login, secrets and stored data |

**Who it is for:** A and B serve the developer. C is for a technical non-developer who builds and
configures agents and then watches them run. A and B come first, but must not make C harder: tools need
readable names and descriptions, and errors must make sense to someone who doesn't read Python.

**Limits:** tools and handlers stay in Python; the interface selects them. The documented local setup
publishes the container's port to `127.0.0.1` only; any other exposure requires login. API keys come
from the environment and are never written to config files. The interface is an optional install.

**Decision:** design and build A and B now, building up to C.

## Order

1. Release 0.12.1: author details and provider fixes.
2. Release 0.13.0: agentic loop and OpenAI Responses API provider.
3. Design stages A and B in their own document, then C.
