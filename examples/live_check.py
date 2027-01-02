"""Check AgentFlow's agentic loop against a real model, with your own API key.

    python examples/live_check.py anthropic
    python examples/live_check.py openai-responses --model MODEL
    python examples/live_check.py openai --model MODEL
    python examples/live_check.py gemini
    python examples/live_check.py openai --model llama3.2 --base-url http://localhost:11434/v1

The key comes from ANTHROPIC_API_KEY, OPENAI_API_KEY or GEMINI_API_KEY. If that
isn't set, the script asks for it without showing what you type. The key is
never printed or saved.

The tools are harmless fakes that return random codes, so a right answer proves
the model really used them. One is a web service and one an MCP server, which
run on this computer during the check. A full run makes about 30 short model calls, which
your provider will charge for.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agentflow import (
    AgentConfig,
    AgentExecutor,
    AnthropicProvider,
    GoogleGenAIProvider,
    NodeOutput,
    OpenAICompatProvider,
    OpenAIResponsesProvider,
    ToolApproval,
    ToolApprovalRequest,
    ToolRegistry,
    WorkflowConfig,
    WorkflowExecutor,
    messages_from_json,
    messages_to_json,
)
from agentflow.events import LLM_CALL_COMPLETED, EventBus
from agentflow.project.asking import Level, Place, choose
from agentflow.tools._call import WebServiceTool
from agentflow.tools.mcp_server import McpServer, ServerInputs, ServerTool
from agentflow.tools.web_service import read_tool
from agentflow.workflow.node import NodeRunner

PROVIDERS = {
    "anthropic": (AnthropicProvider, "ANTHROPIC_API_KEY", "claude-sonnet-5-6"),
    "openai": (OpenAICompatProvider, "OPENAI_API_KEY", None),
    "openai-responses": (OpenAIResponsesProvider, "OPENAI_API_KEY", None),
    "gemini": (GoogleGenAIProvider, "GEMINI_API_KEY", "gemini-flash-latest"),
}

SYSTEM = (
    "You are testing a warehouse system. Always use the tools to get information, never guess, "
    "and give codes exactly as written. Keep answers to one or two sentences."
)


LAMP = (
    "Blue lamp, 24 euros. We have 8 in stock: 3 blue and 5 white. It sells well and nobody has "
    "returned one. Nothing is known about a warranty."
)
ABOUT_THE_LAMP = {
    "title": {"kind": "text", "about": "What it is, in a few words"},
    "in-stock": "yes or no",
    "price": {"kind": "number", "about": "In euros"},
    "colours": {"kind": "list", "each": {"name": "text", "count": "number"}},
    "warranty": {"kind": "text", "about": "How long it is", "optional": True},
    "verdict": {"kind": "choice", "choices": ["sell", "stop selling"]},
}


SUPPORT = {
    "name": "support",
    "nodes": [
        {"id": "sort", "agent": "sort", "next": "which"},
        {"id": "which", "choose": "first", "otherwise": "reply", "paths": [
            {"when": {"value": "sort.artifacts.team", "is": ["billing"]}, "to": "refund"},
            {"when": {"value": "sort.artifacts.team", "is": ["technical"]}, "to": "fix"},
        ]},
        {"id": "refund", "agent": "refund", "inputs": {"message": "__initial__.text"}, "next": "reply"},
        {"id": "fix", "agent": "fix", "inputs": {"message": "__initial__.text"}, "next": "reply"},
        {"id": "reply", "agent": "reply", "inputs": {"refund": "refund.text", "fix": "fix.text"}},
    ],
}
ABOUT_SUPPORT = {
    "sort": "Sort a customer's message by the team that should answer it: billing for payments, technical for things that don't work.",
    "refund": "Say in one sentence what happens next with a payment.",
    "fix": "Say in one sentence how to start a repair.",
    "reply": "Turn these notes into one friendly sentence for the customer.",
}
SHOP = {
    Place("domain", "sales", "Prices and orders"): [
        Place("agent", "quote", "Says what something costs"), Place("workflow", "big-order", "Takes an order of more than 100")],
    Place("domain", "support", "Payments, repairs and questions from customers"): [
        Place("agent", "refund", "Gives money back"), Place("workflow", "repair", "Mends what is broken")],
}


class Skip(Exception):
    """The model didn't do what the check needs, so it proves nothing."""


class NotInstalled(Exception):
    """A package is missing, so the check can't run."""


class Warehouse:
    """Fake tools with random data, and a record of what ran."""

    def __init__(self) -> None:
        self.shelf = f"S-{secrets.token_hex(3)}"
        self.codes: dict[str, str] = {}
        self.deleted: list[str] = []
        self.running = self.most_at_once = 0

        self.tools = ToolRegistry()
        self._add("find_shelf", self.find_shelf, "Find which shelf an item is on", "item")
        self._add("read_shelf", self.read_shelf, "Read the secret code on a shelf", "shelf_id")
        self._add("delete_shelf", self.delete_shelf, "Permanently delete a shelf", "shelf_id")

    def _add(self, name: str, handler: Callable, description: str, argument: str) -> None:
        self.tools.add_tool(name, handler, description, {
            "type": "object",
            "properties": {argument: {"type": "string"}},
            "required": [argument],
        })

    async def find_shelf(self, item: str) -> str:
        return f"{item} is on shelf {self.shelf}"

    async def read_shelf(self, shelf_id: str) -> str:
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        await asyncio.sleep(0.2)
        self.running -= 1
        return f"Code: {self.codes.setdefault(shelf_id, secrets.token_hex(4))}"

    async def delete_shelf(self, shelf_id: str) -> str:
        self.deleted.append(shelf_id)
        return f"Deleted {shelf_id}"


@contextmanager
def stock_service(code: str) -> Iterator[tuple[str, list[str | None]]]:
    """A web service on this computer. It repeats the key it was sent, as some do in their errors."""
    keys: list[str | None] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            keys.append(self.headers.get("X-Api-Key"))
            body = json.dumps({"code": code, "your-key": keys[-1]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", keys
    finally:
        server.shutdown()
        server.server_close()


def be_a_server(code: str) -> None:
    """Be an MCP server, started by the check for one."""
    from mcp.server import MCPServer

    server = MCPServer("stock")

    @server.tool(description="Looks up an item and gives its secret code.")
    def look_up_item(item: str) -> str:
        return f"The code of {item} is {code}. My key is {os.environ.get('STOCK_KEY')}."

    server.run()


class Checks:
    def __init__(self, provider, params: dict, temperature: float) -> None:
        self.provider = provider
        self.params = params
        self.temperature = temperature
        self.total_tokens = 0

    async def ask(
        self, warehouse: Warehouse | None, message: str, *, history=None, approve=None,
        system: str = SYSTEM, **config
    ) -> NodeOutput:
        config = {"max_total_tokens": 100_000, "max_seconds": 180, **config}
        agent = AgentExecutor(
            AgentConfig(
                name="live-check", params=self.params, temperature=self.temperature, **config
            ),
            system,
            self.provider,
            warehouse.tools if warehouse else None,
            approve_tool=approve,
        )
        output = await agent.run(message, history=history)
        self.total_tokens += sum(output.metadata["total_usage"].values())
        for call in output.metadata["tool_calls"]:
            print(f"    {call['name']}({json.dumps(call['input'])}) -> {call['result']}")
        print(f"    answer: {output.text.strip()}")
        return output

    async def tool_loop_and_resume(self) -> str:
        """Use one tool's result in the next, save the conversation, then continue it"""
        warehouse = Warehouse()
        first = await self.ask(
            warehouse, "Find the shelf the blue lamp is on, then read that shelf. What is its code?"
        )
        code = warehouse.codes.get(warehouse.shelf)
        expect(code is not None, "the model never read the right shelf")
        expect(code in first.text, f"the answer doesn't contain {code}")
        expect(first.metadata["stop_reason"] == "end_turn", first.metadata["stop_reason"])

        history = messages_from_json(messages_to_json(first.messages))
        second = await self.ask(
            warehouse,
            "From what you already found, which shelf ID was it? Then read shelf B-2 as well.",
            history=history,
        )
        expect(warehouse.shelf in second.text, "the model forgot the shelf after resuming")
        expect("B-2" in warehouse.codes, "the model didn't use a tool after resuming")
        return f"{first.metadata['rounds']} model calls, then resumed"

    async def parallel_calls(self) -> str:
        """Run several tools at the same time"""
        warehouse = Warehouse()
        output = await self.ask(
            warehouse,
            "Read shelves A-1, A-2 and A-3. Request all three in the same turn, then list the codes.",
            parallel_tool_calls=True,
        )
        for shelf in ("A-1", "A-2", "A-3"):
            expect(shelf in warehouse.codes, f"shelf {shelf} wasn't read")
            expect(warehouse.codes[shelf] in output.text, f"the code for {shelf} is missing")
        if warehouse.most_at_once < 2:
            raise Skip("the answer is right, but the model asked for one tool at a time")
        return f"{warehouse.most_at_once} ran at once"

    async def approval_denied(self) -> str:
        """Refuse a tool, and check it never runs"""
        warehouse, asked = Warehouse(), []

        async def deny(request: ToolApprovalRequest) -> ToolApproval:
            asked.append(request.call.name)
            return ToolApproval(False, "Deleting is not allowed today. Do not try again.")

        await self.ask(
            warehouse, "Delete shelf Z-9.", approve=deny, require_approval=["delete_shelf"]
        )
        expect(not warehouse.deleted, "THE TOOL RAN WITHOUT APPROVAL")
        if not asked:
            raise Skip("nothing was deleted, but the model never tried to")
        return "asked, denied, and the tool did not run"

    async def approval_granted(self) -> str:
        """Approve a tool, and check it runs"""
        warehouse, asked = Warehouse(), []

        async def allow(request: ToolApprovalRequest) -> bool:
            asked.append(request.call.name)
            return True

        await self.ask(
            warehouse, "Delete shelf Z-9.", approve=allow, require_approval=["delete_shelf"]
        )
        if not asked:
            raise Skip("the model never tried to delete the shelf")
        expect(warehouse.deleted == ["Z-9"], f"deleted {warehouse.deleted}")
        return "asked, approved, and the tool ran"

    async def limit(self) -> str:
        """Stop at a limit with an answer, then continue"""
        warehouse = Warehouse()
        task = "Find the shelf the blue lamp is on, then read that shelf. What is its code?"
        first = await self.ask(warehouse, task, max_tool_rounds=1)
        if not first.metadata["tool_calls"]:
            raise Skip("the model answered without using a tool")
        expect(first.metadata["stop_reason"] == "max_tool_rounds", first.metadata["stop_reason"])
        expect(first.metadata["rounds"] == 2, "there was no request for a final answer")
        raw = "\n\n".join(c["result"] for c in first.metadata["tool_calls"])
        expect(first.text != raw, "the final answer failed, so raw tool results were returned")

        second = await self.ask(
            warehouse, "Continue: read that shelf and give me the code.", history=first.messages
        )
        code = warehouse.codes.get(warehouse.shelf)
        expect(code is not None and code in second.text, "the model couldn't finish after the limit")
        return "answered at the limit, then finished when continued"

    async def named_results(self) -> str:
        """Give back named results"""
        output = await self.ask(
            None, LAMP, system="Describe what is for sale.", returns=ABOUT_THE_LAMP
        )
        given = output.artifacts
        expect("lamp" in given["title"].lower(), f"title is {given['title']!r}")
        for name, right in (("in-stock", True), ("price", 24), ("verdict", "sell")):
            expect(given[name] == right, f"{name} is {given[name]!r}, not {right!r}")
        colours = {each["name"].lower(): each["count"] for each in given["colours"]}
        expect(colours == {"blue": 3, "white": 5}, f"colours are {given['colours']}")
        expect(given.get("warranty") is None, f"it made up a warranty: {given.get('warranty')!r}")
        return self._about_the_form(output)

    async def named_results_after_a_tool(self) -> str:
        """Give back named results after using a tool"""
        warehouse = Warehouse()
        output = await self.ask(
            warehouse, "Find the shelf the blue lamp is on, then read that shelf.",
            returns={"shelf": "text", "code": {"kind": "text", "about": "The code on the shelf"}},
        )
        code = warehouse.codes.get(warehouse.shelf)
        expect(code is not None, "the model never read the right shelf")
        expect(output.artifacts["shelf"] == warehouse.shelf, f"shelf is {output.artifacts['shelf']!r}")
        expect(output.artifacts["code"] == code, f"code is {output.artifacts['code']!r}, not {code}")
        return self._about_the_form(output)

    async def web_service(self) -> str:
        """Use a web service"""
        code, secret = secrets.token_hex(4), f"test-{secrets.token_hex(12)}"
        with stock_service(code) as (address, keys):
            service = WebServiceTool(read_tool("look_up_item", {
                "address": f"{address}/items/{{item}}",
                "inputs": {"item": {"kind": "text", "about": "What to look up"}},
                "keys": [{"variable": "STOCK_KEY", "header": "X-Api-Key"}],
            }, "Looks up an item and gives its secret code."), {"STOCK_KEY": secret})
            about = service.definition
            warehouse = Warehouse()
            warehouse.tools = ToolRegistry()
            warehouse.tools.add_tool(
                about["name"], service.call, about["description"], about["input_schema"])
            output = await self.ask(warehouse, "Look up the blue lamp. What is its code?")
        if not keys:
            raise Skip("the model never called the service")
        expect(keys[-1] == secret, "the service wasn't sent its key")
        expect(secret not in json.dumps(messages_to_json(output.messages)), "THE MODEL WAS GIVEN THE KEY")
        expect(code in output.text, f"the code {code} isn't in the answer: {output.text!r}")
        return "the service got its key, and the model never saw it"

    async def mcp_server(self) -> str:
        """Use a tool from an MCP server"""
        try:
            import mcp.server  # noqa: F401
        except ImportError:
            raise NotInstalled("run pip install 'gittielabs-agentflow[mcp]' to try this too") from None
        from agentflow.tools._connect import Connections

        code, secret = secrets.token_hex(4), f"test-{secrets.token_hex(12)}"
        server = McpServer(
            "stock", "Stock", command=sys.executable, args=(str(Path(__file__).resolve()), "--as-server", code),
            env=("STOCK_KEY",))
        connections = Connections(Path.cwd(), {"STOCK_KEY": secret})
        used = []
        try:
            [offered] = await connections.offered(server)
            tool = ServerTool(
                f"stock_{offered.tool}", offered.title or offered.tool, offered.about, server, offered.tool, ServerInputs(offered.inputs or {}))

            async def use(**values: object) -> str:
                used.append(await connections.use(tool, values))
                return used[-1].text

            warehouse = Warehouse()
            warehouse.tools = ToolRegistry()
            warehouse.tools.add_tool(tool.name, use, tool.about, tool.inputs)
            output = await self.ask(warehouse, "Look up the blue lamp. What is its code?")
        finally:
            await connections.close()
        if not used:
            raise Skip("the model never used the tool")
        expect("[hidden]" in used[0].text, "the server wasn't given its key")
        expect(secret not in json.dumps(messages_to_json(output.messages)), "THE MODEL WAS GIVEN THE KEY")
        expect(code in output.text, f"the code {code} isn't in the answer: {output.text!r}")
        return "the server got its key, and the model never saw it"

    async def choose_a_path(self) -> str:
        """Choose a path by what an agent decided"""
        workflow = WorkflowConfig(**SUPPORT)
        nodes = {node.id: node for node in workflow.nodes}

        def agent(name: str) -> NodeRunner:
            returns = {"team": {"kind": "choice", "choices": ["billing", "technical", "other"]}} if name == "sort" else None
            return NodeRunner(nodes[name], AgentExecutor(
                AgentConfig(name=name, params=self.params, temperature=self.temperature, max_seconds=180, returns=returns),
                ABOUT_SUPPORT[name], self.provider))

        outputs = await WorkflowExecutor(workflow, agent).run("I was charged twice")
        for name, output in outputs.items():
            self.total_tokens += sum(output.metadata.get("total_usage", {}).values())
            print(f"    {name}: {output.text.strip()}")
        failed = [name for name, output in outputs.items() if output.metadata.get("error")]
        expect(not failed, f"these steps failed: {', '.join(failed)}")
        team = outputs["sort"].artifacts["team"]
        expect(team == "billing", f"it chose {team}, not billing")
        expect(list(outputs) == ["sort", "which", "refund", "reply"], f"these steps ran: {', '.join(outputs)}")
        return "took billing, and the step for technical didn't run"

    async def ask_the_project(self) -> str:
        """Send three messages to the right place"""
        bus = EventBus()
        bus.on(LLM_CALL_COMPLETED, self)
        answer = Place("agent", "answer")

        async def went(places: list[Place], message: str) -> Place:
            level = Level(places, [], answer, "", ("", ""))
            chosen = await choose(level, message, self.provider, bus)
            assert chosen.to
            print(f"    {message} -> {chosen.to.name}: {chosen.why or '(no reason)'}")
            expect(bool(chosen.why), "the model gave no reason")
            return chosen.to

        for message, expected in (
            ("I was charged twice for my lamp", ["support", "refund"]),
            ("What does one blue lamp cost?", ["sales", "quote"]),
            ("Who wrote Hamlet?", ["answer"]),
        ):
            path = [await went(list(SHOP), message)]
            if path[0] in SHOP:
                path.append(await went(SHOP[path[0]], message))
            names = [place.name for place in path]
            expect(names == expected, f"'{message}' went to {' and '.join(names)}, not {' and '.join(expected)}")
        return "three messages went where they should, with reasons"

    async def on_event(self, event_type: str, data: dict) -> None:
        self.total_tokens += sum(data["usage"].values())

    def _about_the_form(self, output: NodeOutput) -> str:
        tries = output.metadata["rounds"] - sum(bool(m.tool_calls) for m in output.messages)
        refused = getattr(getattr(self.provider, "_refused_forms", None), "_refused", None)
        if refused:
            form = "refused the form, so AgentFlow went on without it"
        elif output.metadata["tool_calls"] and not getattr(self.provider, "_is_openai", True):
            form = "wasn't sent the form, as it may not take one together with tools"
        else:
            form = "didn't refuse the form"
        return f"{tries} {'try' if tries == 1 else 'tries'}, and the provider {form}"


def expect(condition: bool, problem: str) -> None:
    if not condition:
        raise AssertionError(problem)


async def run(args: argparse.Namespace, key: str) -> int:
    provider_class, _, default_model = PROVIDERS[args.provider]
    options = {"base_url": args.base_url} if args.base_url else {}
    provider = provider_class(api_key=key, model=args.model or default_model, **options)
    checks = Checks(provider, args.params, args.temperature)
    every: list[Callable[[], Awaitable[str]]] = [
        checks.tool_loop_and_resume,
        checks.parallel_calls,
        checks.approval_denied,
        checks.approval_granted,
        checks.limit,
        checks.named_results,
        checks.named_results_after_a_tool,
        checks.web_service,
        checks.mcp_server,
        checks.choose_a_path,
        checks.ask_the_project,
    ]
    print(f"Testing {args.provider} with {args.model or default_model}")

    failures, results = 0, []
    for check in every:
        print(f"\n{check.__doc__}")
        started = time.monotonic()
        try:
            status, detail = "PASS", await check()
        except Skip as exc:
            status, detail = "UNCLEAR", str(exc)
        except NotInstalled as exc:
            status, detail = "SKIPPED", str(exc)
        except Exception as exc:
            status, detail = "FAIL", f"{type(exc).__name__}: {exc}".replace(key, "[key]")
            failures += 1
        print(f"  {status} ({time.monotonic() - started:.1f}s): {detail}")
        results.append((status, check.__name__.replace("_", " ")))

    print("\nSummary")
    for status, name in results:
        print(f"  {status:8} {name}")
    print(f"  {checks.total_tokens:,} tokens used in runs that finished")
    return 1 if failures else 0


def main() -> int:
    if sys.argv[1:2] == ["--as-server"]:
        be_a_server(sys.argv[2])
        return 0
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("provider", choices=PROVIDERS)
    parser.add_argument("--model", help="required for the two OpenAI providers")
    parser.add_argument("--base-url", help="for OpenAI-compatible servers")
    parser.add_argument(
        "--params", type=json.loads, default={}, metavar="JSON",
        help='vendor settings, e.g. \'{"reasoning": {"effort": "high"}}\'',
    )
    parser.add_argument("--temperature", type=float, default=0.7)
    args = parser.parse_args()

    _, variable, default_model = PROVIDERS[args.provider]
    if not args.model and not default_model:
        parser.error(f"--model is required for {args.provider}")
    if args.base_url and not args.provider.startswith("openai"):
        parser.error("--base-url works only with the two OpenAI providers")
    key = os.environ.get(variable) or getpass.getpass(f"{variable} (hidden): ").strip()
    if not key:
        parser.error("no API key given")
    return asyncio.run(run(args, key))


if __name__ == "__main__":
    sys.exit(main())
