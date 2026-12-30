#!/usr/bin/env python3
"""loopgate: a minimal stdio MCP server for an unattended builder.

Tools
  approve     - Claude Code --permission-prompt-tool. Decides from the round's policy file;
                anything the policy does not cover is refused and filed in the inbox.
  ask_person  - non-blocking question: filed in the inbox, the builder continues with its default.

Stdlib only. Newline-delimited JSON-RPC 2.0 over stdin/stdout.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loopcore import Inbox, Policy, journal  # noqa: E402

PROTOCOL = "2025-06-18"

TOOLS = [
    {
        "name": "approve",
        "description": "Permission gate for the unattended builder. Not for direct use.",
        "inputSchema": {
            "type": "object",
            "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                           "tool_use_id": {"type": "string"}},
            "required": ["tool_name", "input"],
        },
    },
    {
        "name": "ask_person",
        "description": (
            "File a question for the person. Nobody answers during this run: the question is "
            "recorded and you must continue with `default`. Use only for decisions that are "
            "genuinely the person's (scope, product behaviour, irreversible choices). Not for "
            "anything you can decide from the spec, the code or a sensible convention."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "default": {"type": "string", "description": "What you will do meanwhile."},
                "options": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["question", "default"],
        },
    },
]


class Gate:
    def __init__(self, project: Path, policy_file: Path, item: str, round_no: int):
        self.project = project
        self.item = item
        self.round = round_no
        perms = json.loads(policy_file.read_text(encoding="utf-8"))
        self.policy = Policy(project, perms)
        self.inbox = Inbox(project)

    def approve(self, args: dict) -> dict:
        tool = str(args.get("tool_name", ""))
        inp = args.get("input") or {}
        verdict, reason = self.policy.decide(tool, inp)
        journal(self.project, "permission", item=self.item, round=self.round, tool=tool,
                verdict=verdict, reason=reason, input=_short(inp))
        if verdict == "allow":
            return {"behavior": "allow", "updatedInput": inp}
        if verdict == "unknown":
            qid = self.inbox.add("permission", self.item, self.round,
                                 f"Builder wanted {tool}: {_short(inp)} - {reason}. "
                                 "Add it to autoloop.yaml permissions if it should be allowed.")
            reason += f" (filed as {qid}; refused for this run)"
        return {"behavior": "deny",
                "message": f"Refused: {reason}. Do not retry it this round; take another route "
                           "within the policy or record the gap in DECISIONS.md."}

    def ask(self, args: dict) -> str:
        q = str(args.get("question", "")).strip()
        default = str(args.get("default", "")).strip()
        if not q or not default:
            raise ValueError("ask_person needs both `question` and `default`")
        qid = self.inbox.add("question", self.item, self.round, q, default, list(args.get("options") or []))
        journal(self.project, "question", item=self.item, round=self.round, id=qid, question=q, default=default)
        return (f"Filed as {qid}. Nobody will answer during this run. Continue now with your "
                f"default ({default}) and add a line to DECISIONS.md: '{qid}: assumed {default}'. "
                "If the person answers, the answer arrives in a later round.")


def _short(obj, n: int = 300) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "..."


def handle(gate: Gate, msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:  # notification
        return None
    try:
        if method == "initialize":
            ver = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
            result = {"protocolVersion": ver, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "loopgate", "version": "1.0.0"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            name, args = params.get("name"), params.get("arguments") or {}
            if name == "approve":
                text = json.dumps(gate.approve(args))
            elif name == "ask_person":
                text = gate.ask(args)
            else:
                return _err(mid, -32602, f"unknown tool {name}")
            result = {"content": [{"type": "text", "text": text}]}
        else:
            return _err(mid, -32601, f"method not found: {method}")
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except ValueError as exc:
        return {"jsonrpc": "2.0", "id": mid,
                "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True}}
    except Exception as exc:  # never crash the builder's MCP link
        return _err(mid, -32603, f"{type(exc).__name__}: {exc}")


def _err(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", required=True)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--item", default="*")
    ap.add_argument("--round", type=int, default=0)
    a = ap.parse_args(argv)
    gate = Gate(Path(a.project).resolve(), Path(a.policy), a.item, a.round)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = _err(None, -32700, "parse error")
        else:
            out = handle(gate, msg)
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
