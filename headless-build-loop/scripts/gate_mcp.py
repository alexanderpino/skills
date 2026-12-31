#!/usr/bin/env python3
"""loopgate: a minimal stdio MCP server for an unattended builder.

Tools
  approve     - Claude Code --permission-prompt-tool. The loop's hook has already decided every
                call, so a request that still arrives comes from somebody else who wants a person:
                a hook or ask rule of the project, or Claude Code itself. It is always refused.
  ask_person  - non-blocking question: filed in the inbox, the builder continues with its default.
  leave_note  - what the next round's fresh session should know.

Stdlib only. Newline-delimited JSON-RPC 2.0 over stdin/stdout.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loopcore import Inbox, journal, short, write_text_atomic  # noqa: E402

PROTOCOL = "2025-06-18"
NOTE_CHARS = 4000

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
    {
        "name": "leave_note",
        "description": (
            f"Leave a note of at most {NOTE_CHARS} characters for the next round, which starts in a new "
            "session and knows nothing of this one: what you tried, what did not work and where to look. "
            "Not what the diff or the task list already shows. A later note replaces an earlier one."),
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
]


class Gate:
    def __init__(self, project: Path, item: str, step: str, note: Path | None = None):
        self.project, self.item, self.step, self.note = project, item, step, note
        self.inbox = Inbox(project)

    def approve(self, args: dict) -> dict:
        tool, shown = str(args.get("tool_name", "")), short(args.get("input") or {})
        journal(self.project, "refused", item=self.item, step=self.step, tool=tool, input=shown,
                reason="a permission request that expects a person")
        qid = self.inbox.once(f"{self.item} asks {tool} {shown}", "permission", self.item, self.step,
                              f"Something outside the loop asked for a person before {tool}: {shown}. That is a "
                              "hook or an ask rule of the project, or a path that Claude Code protects. The loop "
                              "never answers in your place; change that rule if the call should run unattended.")
        return {"behavior": "deny",
                "message": f"Refused: this call needs a person, and nobody is here (filed as {qid}). Do not "
                           "retry it; take another route or record the gap in the decisions file."}

    def leave_note(self, args: dict) -> str:
        text = str(args.get("text", "")).strip()
        if len(text) > NOTE_CHARS:
            raise ValueError(f"the note has {len(text)} characters; the limit is {NOTE_CHARS}. Leave a shorter one")
        if self.note is None:
            raise ValueError("this step keeps no notes")
        write_text_atomic(self.note, text)
        return "Kept for the next round."

    def ask(self, args: dict) -> str:
        q = str(args.get("question", "")).strip()
        default = str(args.get("default", "")).strip()
        if not q or not default:
            raise ValueError("ask_person needs both `question` and `default`")
        qid = self.inbox.add("question", self.item, self.step, q, default, list(args.get("options") or []))
        journal(self.project, "question", item=self.item, step=self.step, id=qid, question=q, default=default)
        return (f"Filed as {qid}. Nobody will answer during this run. Continue now with your "
                f"default ({default}) and add a line to the decisions file: '{qid}: assumed {default}'. "
                "If the person answers, the answer arrives in a later round.")


def handle(gate: Gate, msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:  # notification
        return None
    try:
        if method == "initialize":
            ver = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
            result = {"protocolVersion": ver, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "loopgate", "version": "2.0.0"}}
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
            elif name == "leave_note":
                text = gate.leave_note(args)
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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", required=True, help="the project that holds .autoloop/")
    ap.add_argument("--item", default="*")
    ap.add_argument("--step", default="")
    ap.add_argument("--note", help="file for leave_note")
    a = ap.parse_args(argv)
    gate = Gate(Path(a.state).resolve(), a.item, a.step, Path(a.note) if a.note else None)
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
