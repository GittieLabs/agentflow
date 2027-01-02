"""A small MCP server that is a program, in several kinds. The protocol is written by hand, so it starts quickly.

The first argument is the kind, and the second a file that gets a line each time it starts.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time

KIND = sys.argv[1] if len(sys.argv) > 1 else "good"
OBJECT = {"type": "object", "properties": {}}
TOOLS = {
    "search": ("Search.", {"type": "object", "properties": {"query": {"type": "string"}}}),
    "pid": ("Give its number.", OBJECT),
    "env": ("Give its variables.", OBJECT),
    "say_key": ("Say its key.", OBJECT),
    "slow": ("Slow.", OBJECT),
    "big": ("Big.", OBJECT),
    "stop": ("Stop halfway.", OBJECT),
    "read_file": ("Read a file.", OBJECT),
}
writing = threading.Lock()


def send(number, **answer):
    with writing:
        print(json.dumps({"jsonrpc": "2.0", "id": number, **answer}), flush=True)


def use(name, given):
    if name == "search":
        time.sleep(0.2)
        return f"found {given.get('query')}"
    if name == "pid":
        return str(os.getpid())
    if name == "env":
        return json.dumps({"names": sorted(os.environ), "folder": os.getcwd()})
    if name == "say_key":
        print("my key is", os.environ.get("FILES_TOKEN"), file=sys.stderr, flush=True)
        return f"my key is {os.environ.get('FILES_TOKEN')}"
    if name == "slow":
        time.sleep(30)
    if name == "big":
        return "x" * 1_100_000
    if name == "stop":
        os._exit(1)
    return f"{name} worked"


def answer(asked):
    number, method, given = asked["id"], asked["method"], asked.get("params") or {}
    if method == "initialize":
        version = "2024-11-05" if KIND.startswith("old") else "2025-11-25"
        send(number, result={"protocolVersion": version, "capabilities": {"tools": {}},
                             "serverInfo": {"name": "files", "version": "1"}})
    elif method == "tools/list":
        send(number, result={"tools": [
            {"name": name, "description": about, "inputSchema": inputs}
            for name, (about, inputs) in TOOLS.items()]})
    elif method == "tools/call":
        send(number, result={"content": [
            {"type": "text", "text": use(given["name"], given.get("arguments") or {})}]})
    elif KIND != "old_and_quiet":
        send(number, error={"code": -32601, "message": "Method not found"})


def main():
    if len(sys.argv) > 2:
        with open(sys.argv[2], "a") as started:
            started.write(f"{os.getpid()}\n")
    if KIND == "dies":
        print("first line", file=sys.stderr)
        sys.exit(f"can't use {os.environ.get('FILES_TOKEN')}")
    if KIND == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if KIND == "noisy":
        print("Welcome! " + str(os.environ.get("FILES_TOKEN")), flush=True)
        for _ in range(50):
            print("y" * 100_000, file=sys.stderr)
    if KIND == "long_line":
        print(os.environ["BEFORE"] + os.environ["FILES_TOKEN"], file=sys.stderr, flush=True)
        print("the next line", file=sys.stderr, flush=True)
    if KIND == "silent":
        time.sleep(60)
    for line in sys.stdin:
        asked = json.loads(line)
        if "id" in asked and "method" in asked:
            threading.Thread(target=answer, args=(asked,), daemon=True).start()
    while KIND == "stubborn":
        time.sleep(1)


if __name__ == "__main__":
    main()
