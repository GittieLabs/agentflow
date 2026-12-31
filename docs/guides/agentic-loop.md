# Agentic Loop

`AgentExecutor` lets an agent take turns with its tools: the model asks for a tool, AgentFlow runs it,
and the model sees the result and decides what to do next. This continues until the model answers or
the run reaches a limit. It works the same way with every provider, alone or inside a workflow.

This guide builds an agent that can look up an order freely but needs a person's approval to refund it.

```python
import asyncio
import os

from agentflow import (
    AgentConfig,
    AgentExecutor,
    AnthropicProvider,
    ToolApproval,
    ToolApprovalRequest,
    ToolRegistry,
    messages_from_json,
    messages_to_json,
)


async def get_order(order_id: str) -> str:
    return f"Order {order_id}: one lamp, $40, arrived broken"


async def refund(order_id: str) -> str:
    return f"Refunded order {order_id}"


ORDER_ID = {
    "type": "object",
    "properties": {"order_id": {"type": "string"}},
    "required": ["order_id"],
}

tools = ToolRegistry()
tools.add_tool("get_order", get_order, "Look up an order", ORDER_ID)
tools.add_tool("refund", refund, "Refund an order in full", ORDER_ID)


async def ask_person(request: ToolApprovalRequest) -> ToolApproval:
    question = f"Allow {request.call.name}({request.call.input})? [y/N] "
    answer = await asyncio.to_thread(input, question)
    if answer.strip().lower() == "y":
        return ToolApproval(True)
    return ToolApproval(False, "A person said no")


agent = AgentExecutor(
    AgentConfig(
        name="support",
        max_tool_rounds=8,
        max_total_tokens=50_000,
        max_seconds=120,
        require_approval=["refund"],
    ),
    "You help customers with their orders.",
    AnthropicProvider(api_key=os.environ["ANTHROPIC_API_KEY"], model="claude-sonnet-5-6"),
    tools,
    approve_tool=ask_person,
)


async def main() -> None:
    first = await agent.run("My lamp from order 17 arrived broken. Please refund it.")
    print(first.text)

    # Save the conversation anywhere that stores text, then continue it later.
    saved = messages_to_json(first.messages)
    second = await agent.run("When will I get the money?", history=messages_from_json(saved))
    print(second.text)


asyncio.run(main())
```

The same settings work in an agent's `.prompt.md` file. Pass `approve_tool` where your application
creates the `AgentExecutor`.

## Limits

| Setting | Default | Stops the loop when |
|---------|---------|---------------------|
| `max_tool_rounds` | `6` | the model has been called this many times |
| `max_total_tokens` | none | input, output, thinking and cached tokens add up to this |
| `max_seconds` | none | the run has taken this long |

At a limit, AgentFlow asks the model once more, to answer from the results so far. If that fails, the
run returns the raw tool results. `metadata["stop_reason"]` names the limit, so you can tell a
complete answer from a partial one.

Limits are checked between steps. A model or tool call that is already running isn't interrupted, and
the final answer is an extra call, so a run can go somewhat past a limit. To cap a slow tool, set a
timeout inside it. `max_total_tokens` has no effect if your provider doesn't report token usage;
AgentFlow logs a warning when that happens.

## Approval

Tools listed in `require_approval` run only when `approve_tool` returns `True` or `ToolApproval(True)`.
Anything else is a denial, including an exception. The model is told about the denial, with your
reason if you gave one, and carries on.

- Creating an executor that sets `require_approval` without `approve_tool` raises `ValueError`.
- A name in `require_approval` that isn't a registered tool raises `ValueError` when the run starts.
- Time spent waiting for a person doesn't count toward `max_seconds`.
- A pending approval doesn't survive a restart. If your application stops while waiting, start the
  run again.

An agent can only run tools it was offered: those its dispatcher lists, narrowed to the config's
`tools` if set. A call to any other name is refused. The approver gets a copy of the call, so to
change what a tool does, deny the call and say why.

If a custom dispatcher's definitions have no readable `name`, AgentFlow can't make that check. It
refuses those tools when `tools` or `require_approval` is set, and otherwise lets them run.

## Parallel tool calls

Models can ask for several tools at once. By default they run one at a time, in order. Set
`parallel_tool_calls: true` to run them together when none depends on another. Results keep the
model's order. Approvals are still asked one at a time, before any tool in that turn starts.

## What a run returns

`NodeOutput.text` is the answer, and `NodeOutput.messages` is the whole conversation, including any
`history` you passed in. `NodeOutput.metadata` contains:

| Key | Value |
|-----|-------|
| `stop_reason` | `"end_turn"`, `"max_tokens"` for a cut-off answer, or the limit that was reached |
| `rounds` | Number of model calls |
| `tool_calls` | Each call's name, input, result and whether it failed |
| `total_usage` | Tokens for the whole run |
| `usage` | Tokens for the last model call only |
| `exhausted_rounds` | `True` if `max_tool_rounds` was reached |

## Saving and resuming

`messages_to_json()` and `messages_from_json()` keep everything needed to continue, including the
reasoning that some models must have sent back to them. A saved conversation can also continue on
another provider or model. Text, tool calls and results carry over; reasoning doesn't, because it is
private to the model that wrote it.

Claude's thinking is sent back during a tool loop, as Claude requires, but not in later turns.

Saved conversations contain your users' messages and your tools' results, so store them as carefully
as that data.
