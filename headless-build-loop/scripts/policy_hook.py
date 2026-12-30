#!/usr/bin/env python3
"""PreToolUse hook of the unattended builder: applies the round's policy to every tool call.

It always decides, so no allow rule in the person's own Claude settings comes into play. Reads the
call as JSON on stdin. A crash blocks the call, because the loop registers it with onFailure: block.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import policy as po  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--state", required=True, help="the project that holds .autoloop/")
    ap.add_argument("--item", default="*")
    ap.add_argument("--step", default="")
    ap.add_argument("--writes", help="file that gets a line per file the builder may write")
    a = ap.parse_args(argv)
    call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    tool, inp = str(call.get("tool_name", "")), call.get("tool_input") or {}
    cwd = Path(call["cwd"]) if call.get("cwd") else None
    verdict, reason = po.Policy.load(Path(a.policy)).decide(tool, inp, cwd)
    if verdict != po.ALLOW:
        reason = _refused(a, tool, inp, verdict, reason)
    elif a.writes and tool in po.WRITE_TOOLS:
        with open(a.writes, "a", encoding="utf-8") as fh:
            fh.write(f"{inp.get(po.WRITE_TOOLS[tool])}\n")
    json.dump({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecisionReason": reason,
        "permissionDecision": "allow" if verdict == po.ALLOW else "deny"}}, sys.stdout)
    return 0


def _refused(a, tool: str, inp: dict, verdict: str, reason: str) -> str:
    import loopcore as lc  # only here: most calls are allowed, and each one waits for this process
    project, shown = Path(a.state), lc.short(inp)
    lc.journal(project, "refused", item=a.item, step=a.step, tool=tool, reason=reason, input=shown)
    if verdict == po.UNKNOWN:
        kind = f"Bash {str(inp.get('command', '')).split(' ')[0]}" if tool == "Bash" else tool
        qid = lc.Inbox(project).once(
            f"{a.item} {kind}", "permission", a.item, a.step,
            f"The builder wanted {tool}: {shown} - {reason}. Add it to autoloop.yaml `permissions` "
            "if it should be allowed.")
        reason += f" (filed as {qid})"
    return (f"Refused: {reason}. Do not retry it this round; take another route within the policy "
            "or record the gap in the decisions file.")


if __name__ == "__main__":
    sys.exit(main())
