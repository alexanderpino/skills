#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["PyYAML==6.0.5"]
# ///
"""headless-build-loop orchestrator.

Takes a roadmap of work items from any plan form (OpenSpec, Spec Kit, user stories,
checklists, freeform plans) and brings each to completion unattended:

  advisors (advice, never decisions) -> builder (headless `claude -p`)
  -> validators (mechanical hard gate) -> critics (other model, sealed review)
  -> next round with the findings, until done, stalled or out of rounds.

Usage: autoloop.py {init,check,plan,run,status,inbox,answer,report} [--project DIR]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loopcore as lc  # noqa: E402
import plans as pl  # noqa: E402
import procs  # noqa: E402

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SUCCESS = {"done", "skipped_complete"}
FAILED = {"stalled", "max_rounds", "builder_error", "finalize_failed", "prepare_failed", "blocked"}
DOC_BUDGET = 40000
FRAMEWORK_TIMEOUT_S = 600
EXIT_STOPPED = 130


# =========================================================================== state

def load_state(project: Path) -> dict:
    p = lc.state_dir(project) / "state.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"items": {}}


def save_state(project: Path, state: dict) -> None:
    lc.write_json_atomic(lc.state_dir(project) / "state.json", state)


def item_state(state: dict, item_id: str) -> dict:
    return state["items"].setdefault(item_id, {
        "status": "pending", "rounds": 0, "prepare_rounds": 0, "session_id": None,
        "stall": 0, "last_fp": None, "stuck_fp": None, "stuck_pending": False,
        "planned": False, "builder_errors": 0, "cost_usd": 0.0, "history": []})


# =========================================================================== processes

def call_tool(project: Path, role: dict, prompt: str, timeout: int, log: Path) -> dict:
    """Run a critic or advisor. Its prompt goes in on stdin, or as a file named in the command."""
    argv = lc.as_argv(role["command"])
    if role.get("prompt", "stdin") == "file":
        prompt_file = log.with_name(log.name + ".prompt.md")
        prompt_file.parent.mkdir(parents=True, exist_ok=True)
        prompt_file.write_text(prompt, encoding="utf-8")
        argv = [a.replace(lc.PROMPT_FILE, str(prompt_file)) for a in argv]
        prompt = None
    return procs.run(argv, prompt, project, timeout, log)


def run_framework(project: Path, cmd, item: pl.WorkItem, log: Path) -> dict:
    """Run a framework command. Without a shell, because the item's name comes from a plan."""
    argv = [a.replace("{name}", item.name).replace("{id}", item.id) for a in lc.as_argv(cmd)]
    return procs.run(argv, None, project, FRAMEWORK_TIMEOUT_S, log)


# =========================================================================== documents

def read_docs(project: Path, item: pl.WorkItem, budget: int = DOC_BUDGET) -> str:
    parts, used = [], 0
    files = list(item.context_files)
    if item.tasks_file and item.tasks_file not in files and (project / item.tasks_file).exists():
        files.append(item.tasks_file)
    for rel in files:
        p = project / rel
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if item.section and rel == item.tasks_file:
            text = f"## {item.section}\n" + "\n".join(pl.section_lines(text, item.section))
        block = f"### {rel}\n{text}\n"
        if used + len(block) > budget:
            block = f"### {rel}\n{text[: max(0, budget - used - 200)]}\n... (truncated)\n"
        parts.append(block)
        used += len(block)
        if used >= budget:
            break
    return "\n".join(parts)


def item_brief(item: pl.WorkItem) -> str:
    lines = [f"Work item: {item.id} ({item.kind}) - {item.title}"]
    if item.body:
        lines.append(f"\nDescription:\n{item.body}")
    if item.acceptance:
        lines.append("\nAcceptance criteria:\n" + "\n".join(f"- {a}" for a in item.acceptance))
    if item.constraints:
        lines.append("\nMust not / out of scope:\n" + "\n".join(f"- {c}" for c in item.constraints))
    if item.notes:
        lines.append("\nNotes:\n" + "\n".join(f"- {n}" for n in item.notes))
    return "\n".join(lines)


# =========================================================================== prompts

PREPARE_GUIDE = {
    "openspec": ("Write {tasks} for this OpenSpec change, following OpenSpec conventions: "
                 "numbered groups `## 1. <group>` with `- [ ] 1.1 <task>` lines. Derive it only from "
                 "proposal, design and delta specs; cover every requirement and scenario."),
    "speckit": ("Write {outputs} for this Spec Kit feature, following Spec Kit conventions. "
                "tasks.md: phases Setup, Foundational, one phase per user story in priority order, "
                "Polish; each line `- [ ] T001 [P] [US1] <description with file path>` ([P] only "
                "when parallel-safe). Derive it only from the spec (and plan if present)."),
    "story": ("Write {tasks}: first one checkbox per acceptance criterion, prefixed `AC:`, then "
              "the implementation tasks, each `- [ ] <task>`. Respect the must-not list."),
    "freeform": ("Decompose the plan into {tasks}: ordered milestones as `## <milestone>` with "
                 "`- [ ] <verifiable task>` lines. Every task must be checkable by a test, a "
                 "command or an inspectable file."),
}


def builder_rules(cfg: dict, item: pl.WorkItem, policy: lc.Policy, phase: str) -> str:
    vals = " and ".join(f"`{c}`" for c in validator_commands(cfg)) or "(none)"
    allow = ", ".join(f"`{c}`" for c in policy.cmd_allow) or "(none)"
    decisions = cfg.get("decisions_file", "DECISIONS.md")
    return "\n".join([
        "You are running unattended inside headless-build-loop. Nobody watches this run.",
        "- Never stop to ask. AskUserQuestion is unavailable. For a decision that is genuinely the "
        "person's, call mcp__loopgate__ask_person with a concrete default, then carry on with that default.",
        "- Decide everything else yourself from the spec, the code and sensible convention.",
        f"- Record every assumption, default or deviation as one line in {decisions}.",
        f"- You may write only to: {', '.join(policy.write)}. The plan documents are read-only, "
        "except ticking checkboxes in the tasks file.",
        f"- Commands run from the project root; only these run: {allow}. Compound commands, pipes "
        "and redirects are refused unless listed literally. Never start servers or watchers.",
        "- A refused action is final for this round: take another route or record the gap.",
        "- Advice from advisors is input, not orders. Follow it or record why not.",
        (f"- When a task is finished and works, change its `- [ ]` to `- [x]` in {item.tasks_file}"
         + (f" (section '{item.section}')" if item.section else "") + ". Tick nothing you did not verify.")
        if phase == "build" else "- This round only prepares the plan; do not write product code.",
        f"- Before you stop, run what you can of the validators: {vals}.",
        "- Stop when the round's work is done. Your summary is not shown to reviewers; the files are.",
    ])


def builder_prompt(project: Path, cfg: dict, item: pl.WorkItem, phase: str, n: int, maxn: int,
                   advice: str, feedback: str, answers: list[dict]) -> str:
    parts = [item_brief(item), f"\nRound {n} of at most {maxn} for this item. Phase: {phase}."]
    if item.context_files:
        parts.append("\nPlan documents (read them): " + ", ".join(item.context_files))
    if phase == "prepare":
        guide = PREPARE_GUIDE.get(item.kind, PREPARE_GUIDE["freeform"])
        parts.append("\nTask: " + guide.format(tasks=item.tasks_file,
                                                outputs=" and ".join(item.prepare_outputs)))
    else:
        done, total, open_ = pl.task_status(project, item)
        parts.append(f"\nTask: implement the item until every task in {item.tasks_file} is done and "
                     f"verified ({done}/{total} done now).")
        if open_:
            parts.append("Open tasks:\n" + "\n".join(f"- [ ] {t}" for t in open_[:60]))
    if advice:
        parts.append("\n## Advice (input, not orders)\n" + advice)
    if answers:
        parts.append("\n## Answers from the person (these override your earlier defaults)\n" + "\n".join(
            f"- {a['id']}: {a['text']} -> {a['answer']}" for a in answers))
    if feedback:
        parts.append("\n## What the previous round left unresolved - fix these first\n" + feedback)
    return "\n".join(parts)


def critic_prompt(critic: dict, item: pl.WorkItem, docs: str, changes: str, validators: list[dict],
                  task_line: str) -> str:
    vsum = "\n".join(f"- {v['name']}: {'pass' if v['ok'] else 'FAIL'}" for v in validators)
    return f"""You are the {critic['name']} critic. Focus: {critic['focus']}

You review work you did not write. You see the plan, the acceptance criteria and the changed
files - not the builder's reasoning, by design. Judge only within your focus. Report real
problems with evidence (file and line, or a quote); no taste or style remarks outside your focus.
Anything listed under "must not" that the work does anyway is a high finding.

{item_brief(item)}

Task status: {task_line}
Validators (mechanical, already run):
{vsum}

# Plan documents
{docs}

# Changed files since this item started
{changes}

Answer with exactly one fenced json block and nothing after it:
```json
{{"verdict": "pass" or "fail",
  "findings": [{{"severity": "high|medium|low", "title": "short", "where": "file:line",
                "evidence": "what you saw", "fix": "what would resolve it"}}]}}
```
"""


def advisor_prompt(advisor: dict, item: pl.WorkItem, docs: str, reason: str, feedback: str,
                   changes: str) -> str:
    return f"""You are the {advisor['name']} advisor. Focus: {advisor.get('focus', 'approach and risks')}

You advise an unattended builder; you do not decide and you do not write code.
Reason for this consultation: {reason}

{item_brief(item)}

# Plan documents
{docs}

# Unresolved from the last round
{feedback or '(nothing - this is the start of the item)'}

# Changed files so far
{changes}

Give at most 12 concrete bullets: approach, order of work, risks, and - if the work is stuck -
what to do differently. No preamble.
"""


# =========================================================================== critics

def parse_critic(stdout: str) -> tuple[dict | None, str | None]:
    candidates = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", stdout, re.S)
    for raw in reversed(candidates):
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "verdict" in data:
                return _normalize(data), None
        except json.JSONDecodeError:
            continue
    dec = json.JSONDecoder()
    for i in [m.start() for m in re.finditer(r"\{", stdout)][::-1]:
        try:
            data, _ = dec.raw_decode(stdout[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "verdict" in data:
            return _normalize(data), None
    return None, "no JSON block with a verdict in the critic's output"


def _normalize(data: dict) -> dict:
    verdict = str(data.get("verdict", "")).lower()
    findings = []
    for f in data.get("findings") or []:
        if not isinstance(f, dict):
            continue
        sev = str(f.get("severity", "")).lower()
        findings.append({"severity": sev if sev in lc.SEVERITIES else "high",
                         "title": str(f.get("title") or "untitled finding"),
                         "where": str(f.get("where") or ""), "evidence": str(f.get("evidence") or ""),
                         "fix": str(f.get("fix") or "")})
    return {"verdict": verdict if verdict in ("pass", "fail") else "fail", "findings": findings}


def run_critic(project: Path, critic: dict, prompt: str, timeout: int, rdir: Path) -> dict:
    res = call_tool(project, critic, prompt, timeout, rdir / f"critic-{lc.safe_id(critic['name'])}")
    blocking = set(critic.get("blocking", ["high", "medium"]))
    out = {"name": critic["name"], "raw": res["stdout"], "stderr": lc.tail(res["stderr"], 2000)}
    if res["code"] != 0:
        out["error"] = f"exit {res['code']}: {lc.tail(res['stderr'], 500)}"
    else:
        parsed, err = parse_critic(res["stdout"])
        if err:
            out["error"] = err
        else:
            out.update(parsed)
    if "error" in out:
        out["blocking"] = critic.get("on_error", "block") == "block"
        out["findings"] = [{"severity": "high", "title": f"critic {critic['name']} unavailable",
                            "where": "", "evidence": out["error"], "fix": "check the critic command"}]
        out["verdict"] = "error"
        return out
    out["blocking_findings"] = [f for f in out["findings"] if f["severity"] in blocking]
    out["blocking"] = bool(out["blocking_findings"])
    return out


# =========================================================================== round pieces

def effective_policy(project: Path, cfg: dict, item: pl.WorkItem, phase: str) -> lc.Policy:
    perms = json.loads(json.dumps(cfg["permissions"]))
    decisions = cfg.get("decisions_file", "DECISIONS.md")
    protected = [c for c in item.context_files if c != item.tasks_file]
    if phase == "prepare":
        perms["write_paths"] = list(item.prepare_outputs) + [decisions]
    else:
        perms["write_paths"] = list(perms.get("write_paths") or []) + [decisions]
        if item.tasks_file:
            perms["write_paths"].append(item.tasks_file)
    perms["protected_paths"] = protected
    # The builder may always run the configured validators exactly as written (from the
    # project root), even when they contain `;` or `&&` - found in a real run.
    cmds = perms.setdefault("commands", {})
    cmds["allow"] = list(cmds.get("allow") or []) + validator_commands(cfg)
    return lc.Policy(project, perms)


def validator_commands(cfg: dict) -> list[str]:
    out = []
    for v in cfg.get("validators") or []:
        cwd = v.get("cwd", ".")
        out.append(v["run"] if cwd in (".", "") else f"cd {cwd} && {v['run']}")
    return out


def run_builder(project: Path, cfg: dict, item: pl.WorkItem, st: dict, rdir: Path, phase: str,
                prompt: str, policy: lc.Policy, n: int) -> dict:
    policy_file = rdir / "policy.json"
    lc.write_json_atomic(policy_file, policy.to_json())
    mcp = {"mcpServers": {lc.GATE_SERVER: {
        "command": sys.executable,
        "args": [str(HERE / "gate_mcp.py"), "--project", str(project), "--policy", str(policy_file),
                 "--item", item.id, "--round", str(n)]}}}
    mcp_file = rdir / "mcp.json"
    lc.write_json_atomic(mcp_file, mcp)
    rules_file = rdir / "rules.md"  # as an argument, a Windows launcher would mangle it
    rules_file.write_text(builder_rules(cfg, item, policy, phase), encoding="utf-8")
    b = cfg["builder"]
    argv = lc.as_argv(b["command"]) + [
        "-p", "--output-format", "stream-json", "--verbose",
        "--mcp-config", str(mcp_file), "--strict-mcp-config",
        "--permission-prompt-tool", f"mcp__{lc.GATE_SERVER}__approve",
        "--allowedTools", f"mcp__{lc.GATE_SERVER}__ask_person",
        "--disallowedTools", "AskUserQuestion", *lc.read_rules_for_cli(cfg["permissions"]),
        "--append-system-prompt-file", str(rules_file)]
    if b.get("model"):
        argv += ["--model", str(b["model"])]
    if b.get("max_budget_usd"):
        argv += ["--max-budget-usd", str(b["max_budget_usd"])]
    if b.get("resume", True) and st.get("session_id"):
        argv += ["--resume", st["session_id"]]
    argv += [str(a) for a in b.get("extra_args") or []]
    res = procs.run(argv, prompt, project, int(cfg["rounds"]["timeout_s"]), rdir / "builder")
    info = {"code": res["code"], "error": None, "cost_usd": 0.0}
    result_seen = False
    for line in res["stdout"].splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("session_id"):
            st["session_id"] = ev["session_id"]
        if ev.get("type") == "result":
            result_seen = True
            info["cost_usd"] = float(ev.get("total_cost_usd") or 0.0)
            if ev.get("is_error"):
                info["error"] = str(ev.get("result") or ev.get("subtype") or "builder reported an error")
    if res["code"] != 0 and not info["error"]:
        info["error"] = f"exit {res['code']}: {lc.tail(res['stderr'], 800)}"
    elif not result_seen and not info["error"]:
        info["error"] = "builder produced no result event"
    return info


def run_validators(project: Path, cfg: dict, item: pl.WorkItem, phase: str, rdir: Path) -> list[dict]:
    out = []
    if phase == "prepare":
        tasks = pl.parse_tasks((project / item.tasks_file).read_text(encoding="utf-8")) \
            if (project / item.tasks_file).exists() else []
        out.append({"name": "plan-prepared", "builtin": True, "ok": bool(tasks),
                    "output": f"{len(tasks)} tasks in {item.tasks_file}" if tasks
                    else f"{item.tasks_file} is missing or has no `- [ ]` tasks"})
    else:
        done, total, open_ = pl.task_status(project, item)
        ok = total > 0 and not open_
        msg = (f"{done}/{total} tasks done" if total else f"no tasks found in {item.tasks_file}")
        if open_:
            msg += "\nOpen:\n" + "\n".join(f"- [ ] {t}" for t in open_[:40])
        out.append({"name": "tasks-complete", "builtin": True, "ok": ok, "output": msg,
                    "open": open_})
    if item.validate_cmd:
        exe = lc.as_argv(item.validate_cmd)[0]
        if not procs.find_program(exe, project):
            out.append({"name": f"{item.kind}-validate", "builtin": True, "ok": False,
                        "output": f"`{exe}` not found on PATH - install it or set frameworks.{item.kind}.validate to null"})
        else:
            r = run_framework(project, item.validate_cmd, item, rdir / "framework-validate")
            out.append({"name": f"{item.kind}-validate", "builtin": True, "ok": r["code"] == 0,
                        "output": lc.tail(r["stdout"] + r["stderr"])})
    if phase == "build":
        for v in cfg["validators"]:
            cwd = project / v.get("cwd", ".")
            r = procs.run(v["run"], None, cwd, int(v.get("timeout", 900)),
                          rdir / f"validator-{lc.safe_id(v['name'])}", shell=True)
            out.append({"name": v["name"], "builtin": False, "ok": r["code"] == 0,
                        "output": lc.tail(r["stdout"] + "\n" + r["stderr"])})
    return out


def run_advisors(project: Path, cfg: dict, item: pl.WorkItem, reasons: set[str], docs: str,
                 feedback: str, changes: str, rdir: Path) -> str:
    chosen = [a for a in cfg.get("advisors") or [] if set(a.get("when", ["plan"])) & reasons]
    if not chosen:
        return ""
    reason_txt = ", ".join(sorted(reasons))
    texts = []

    def one(a):
        prompt = advisor_prompt(a, item, docs, reason_txt, feedback, changes)
        r = call_tool(project, a, prompt, int(a.get("timeout", 900)),
                      rdir / f"advisor-{lc.safe_id(a['name'])}")
        body = r["stdout"].strip() if r["code"] == 0 else f"(advisor failed: {lc.tail(r['stderr'], 300)})"
        return a["name"], body[:6000]

    with cf.ThreadPoolExecutor(max_workers=len(chosen)) as ex:
        for name, body in ex.map(one, chosen):
            texts.append(f"### {name}\n{body}")
    advice = "\n\n".join(texts)
    (rdir / "advice.md").write_text(advice, encoding="utf-8")
    lc.journal(project, "advice", item=item.id, advisors=[a["name"] for a in chosen], reasons=sorted(reasons))
    return advice


def refused_this_round(project: Path, item_id: str, n: int) -> list[str]:
    p = lc.state_dir(project) / "journal.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("event") == "permission" and ev.get("item") == item_id and ev.get("round") == n \
                and ev.get("verdict") != "allow":
            out.append(f"{ev['tool']} {ev.get('input', '')} -> {ev['reason']}")
    return out


def feedback_text(validators: list[dict], critics: list[dict], refused: list[str]) -> str:
    parts = []
    for v in validators:
        if not v["ok"]:
            parts.append(f"### Validator failed: {v['name']}\n```\n{v['output']}\n```")
    for c in critics:
        for f in c.get("findings", []):
            tag = "BLOCKING" if f in c.get("blocking_findings", []) or c.get("verdict") == "error" else "optional"
            parts.append(f"- [{tag}] [{c['name']}/{f['severity']}] {f['title']}"
                         + (f" at {f['where']}" if f["where"] else "")
                         + (f"\n  evidence: {f['evidence']}" if f["evidence"] else "")
                         + (f"\n  fix: {f['fix']}" if f["fix"] else ""))
    if refused:
        parts.append("### Refused actions (do not retry these)\n" + "\n".join(f"- {r}" for r in refused))
    return "\n".join(parts)


def fingerprint(validators: list[dict], critics: list[dict]) -> str:
    keys = []
    for v in validators:
        if not v["ok"]:
            keys.append(f"v:{v['name']}:" + "|".join(sorted(v.get("open", []))))
    for c in critics:
        for f in c.get("blocking_findings", []) if c.get("verdict") != "error" else c.get("findings", []):
            keys.append(f"c:{c['name']}:{re.sub(r'[^a-z0-9]+', ' ', f['title'].lower()).strip()}")
    return "\n".join(sorted(keys))


def git_commit(project: Path, item: pl.WorkItem) -> str:
    if not (project / ".git").exists():
        return "skipped (not a git repository)"
    subprocess.run(["git", "add", "-A"], cwd=project, capture_output=True)
    r = subprocess.run(["git", "commit", "-m", f"autoloop: {item.id} - {item.title}"],
                       cwd=project, capture_output=True, text=True)
    return "committed" if r.returncode == 0 else f"commit failed: {lc.tail(r.stderr + r.stdout, 300)}"


# =========================================================================== item loop

def run_item(project: Path, cfg: dict, item: pl.WorkItem, state: dict, max_rounds: int) -> str:
    st = item_state(state, item.id)
    sid = lc.safe_id(item.id)
    idir = lc.state_dir(project) / "items" / sid
    idir.mkdir(parents=True, exist_ok=True)
    base_file = idir / "baseline.json"
    if not base_file.exists():
        lc.write_json_atomic(base_file, lc.snapshot(project))
    baseline = json.loads(base_file.read_text(encoding="utf-8"))
    inbox = lc.Inbox(project)

    done, total, _ = pl.task_status(project, item)
    if st["rounds"] == 0 and total and done == total and item.skip_if_complete:
        st["status"] = "skipped_complete"
        lc.journal(project, "item_skipped", item=item.id, reason="all tasks already done")
        return st["status"]
    for note in item.notes:
        if not st.get("noted"):
            inbox.add("note", item.id, 0, note)
    st["noted"] = True

    st["status"] = "active"
    verify_first = bool(total and done == total and st["rounds"] == 0)
    feedback = st.get("feedback", "")
    timeout = int(cfg["rounds"]["timeout_s"])

    while True:
        phase = "prepare" if item.needs_prepare(project) else "build"
        if phase == "prepare":
            if st["prepare_rounds"] >= 2:
                st["status"] = "prepare_failed"
                break
            st["prepare_rounds"] += 1
            n = st["rounds"] + st["prepare_rounds"]
            label = f"prepare-{st['prepare_rounds']}"
        else:
            if st["rounds"] >= max_rounds:
                st["status"] = "max_rounds"
                break
            st["rounds"] += 1
            n = st["rounds"] + st["prepare_rounds"]
            label = f"round-{st['rounds']}"
        rdir = idir / label
        rdir.mkdir(parents=True, exist_ok=True)
        lc.journal(project, "round_start", item=item.id, round=n, phase=phase)

        docs = read_docs(project, item)
        changes = lc.changed_files_excerpt(project, lc.diff_snapshots(baseline, lc.snapshot(project)))
        reasons = {"every_round"}
        if not st["planned"]:
            reasons.add("plan")
            st["planned"] = True
        if st["stuck_pending"]:
            reasons.add("stuck")
            st["stuck_pending"] = False
        advice = run_advisors(project, cfg, item, reasons, docs, feedback, changes, rdir)

        answers = inbox.pending_answers(item.id)
        binfo = {"error": None, "cost_usd": 0.0}
        if verify_first and phase == "build":
            verify_first = False
            lc.journal(project, "verify_only", item=item.id, round=n)
        else:
            policy = effective_policy(project, cfg, item, phase)
            prompt = builder_prompt(project, cfg, item, phase, n, max_rounds, advice, feedback, answers)
            binfo = run_builder(project, cfg, item, st, rdir, phase, prompt, policy, n)
            if answers:
                inbox.consume([a["id"] for a in answers])
        st["cost_usd"] = round(st["cost_usd"] + binfo["cost_usd"], 4)
        if binfo["error"]:
            st["builder_errors"] += 1
            st["session_id"] = None if cfg["builder"].get("resume", True) else st["session_id"]
            lc.journal(project, "builder_error", item=item.id, round=n, error=binfo["error"][:500])
            if st["builder_errors"] >= 2:
                st["status"] = "builder_error"
                st["last_error"] = binfo["error"][:1000]
                break
        else:
            st["builder_errors"] = 0

        validators = run_validators(project, cfg, item, phase, rdir)
        critics: list[dict] = []
        diff = lc.diff_snapshots(baseline, lc.snapshot(project))
        if phase == "build" and all(v["ok"] for v in validators) and cfg.get("critics"):
            changes = lc.changed_files_excerpt(project, diff)
            d, t, _ = pl.task_status(project, item)
            docs = read_docs(project, item)
            task_line = f"{d}/{t} tasks ticked in {item.tasks_file}"
            with cf.ThreadPoolExecutor(max_workers=len(cfg["critics"])) as ex:
                futs = [ex.submit(run_critic, project, c,
                                  critic_prompt(c, item, docs, changes, validators, task_line),
                                  int(c.get("timeout", timeout)), rdir) for c in cfg["critics"]]
                critics = [f.result() for f in futs]
            for c in critics:
                (rdir / f"critic-{lc.safe_id(c['name'])}.json").write_text(
                    json.dumps({k: v for k, v in c.items() if k != "raw"}, indent=2), encoding="utf-8")
        lc.write_json_atomic(rdir / "validators.json", validators)

        refused = refused_this_round(project, item.id, n)
        feedback = feedback_text(validators, critics, refused)
        st["feedback"] = feedback
        (rdir / "feedback.md").write_text(feedback or "(clean)", encoding="utf-8")
        passed = all(v["ok"] for v in validators) and not any(c.get("blocking") for c in critics)
        st["history"].append({"round": n, "phase": phase, "validators_ok": all(v["ok"] for v in validators),
                              "critics": {c["name"]: c.get("verdict") for c in critics},
                              "changed": len(diff["added"]) + len(diff["modified"]) + len(diff["removed"])})
        lc.journal(project, "round_end", item=item.id, round=n, phase=phase, passed=passed)

        if phase == "prepare":
            st["planned"] = False  # advise again on the real build plan
            continue
        if passed:
            st["status"] = "done"
            break

        fp = fingerprint(validators, critics)
        st["stall"] = st["stall"] + 1 if fp and fp == st["last_fp"] else 0
        st["last_fp"] = fp
        if st["stall"] >= int(cfg["rounds"]["stall_after"]):
            has_stuck = any("stuck" in a.get("when", ["plan"]) for a in cfg.get("advisors") or [])
            if has_stuck and st["stuck_fp"] != fp:
                st["stuck_fp"] = fp
                st["stuck_pending"] = True
                lc.journal(project, "stuck", item=item.id, round=n)
            else:
                st["status"] = "stalled"
                break
        save_state(project, state)

    if st["status"] == "done" and item.finalize_cmd:
        r = run_framework(project, item.finalize_cmd, item, idir / "finalize")
        st["finalize"] = lc.tail(r["stdout"] + r["stderr"], 2000)
        if r["code"] != 0:
            st["status"] = "finalize_failed"
    if st["status"] == "done" and cfg.get("git", {}).get("commit_per_item"):
        st["git"] = git_commit(project, item)
    lc.journal(project, "item_end", item=item.id, status=st["status"], rounds=st["rounds"])
    save_state(project, state)
    return st["status"]


# =========================================================================== roadmap

def ordered_items(project: Path, cfg: dict, state: dict) -> list[pl.WorkItem]:
    finished = {k for k, v in state["items"].items() if v.get("status") in SUCCESS}
    return pl.order(pl.discover(project, cfg), cfg.get("roadmap") or {}, finished)


def name_errors(project: Path, cfg: dict) -> list[str]:
    return pl.unsafe_names(pl.discover(project, cfg))


def cmd_run(project: Path, args) -> int:
    cfg = lc.load_config(project)
    errors, warnings = lc.check_config(cfg)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    errors = errors or name_errors(project, cfg)
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 2
    state = load_state(project)
    if args.fresh:
        shutil.rmtree(lc.state_dir(project) / "items", ignore_errors=True)
        state = {"items": {}}
    items = ordered_items(project, cfg, state)
    if args.item:
        wanted = {pl.resolve_ref(r, items, "--item") for r in args.item}
        items = [i for i in items if i.id in wanted]
    if args.retry:
        for i in items:
            s = state["items"].get(i.id)
            if s and s["status"] in FAILED:
                s.update(status="pending", rounds=0, prepare_rounds=0, stall=0, last_fp=None,
                         stuck_fp=None, builder_errors=0)
    max_rounds = args.max_rounds or int(cfg["rounds"]["max"])
    if args.dry_run:
        for i in items:
            print(f"{i.id:40} deps={i.depends_on} prepare={i.needs_prepare(project)} "
                  f"status={state['items'].get(i.id, {}).get('status', 'pending')}")
        return 0
    lc.journal(project, "run_start", items=[i.id for i in items])
    for item in items:
        st = item_state(state, item.id)
        if st["status"] in SUCCESS or st["status"] in FAILED - {"blocked"}:
            continue
        bad = [d for d in item.depends_on
               if state["items"].get(d, {}).get("status") not in SUCCESS]
        if bad:
            st["status"] = "blocked"
            st["blocked_by"] = bad
            save_state(project, state)
            continue
        print(f"[{item.id}] start", flush=True)
        status = run_item(project, cfg, item, state, max_rounds)
        print(f"[{item.id}] {status} after {state['items'][item.id]['rounds']} round(s)", flush=True)
        save_state(project, state)
    write_report(project, cfg, state)
    print(f"report: {lc.state_dir(project) / 'REPORT.md'}")
    return 0 if all(state["items"].get(i.id, {}).get("status") in SUCCESS for i in items) else 1


def write_report(project: Path, cfg: dict, state: dict) -> None:
    lines = ["# headless-build-loop report", "", f"Generated {lc.now()}", "",
             "| Item | Status | Rounds | Cost (USD) | Note |", "|---|---|---|---|---|"]
    for iid, st in state["items"].items():
        note = ""
        if st.get("blocked_by"):
            note = "blocked by " + ", ".join(st["blocked_by"])
        elif st["status"] in FAILED and st.get("feedback"):
            note = st["feedback"].splitlines()[0][:120]
        elif st.get("last_error"):
            note = st["last_error"][:120]
        lines.append(f"| {iid} | {st['status']} | {st['rounds']} | {st['cost_usd']:.2f} | {note} |")
    open_q = [q for q in lc.Inbox(project).all() if q["status"] == "open"]
    if open_q:
        lines += ["", "## Open inbox items", "",
                  "Answer with `autoloop.py answer <id> \"...\"`; answers reach the builder in the next round.", ""]
        for q in open_q:
            d = f" (assumed: {q['default']})" if q.get("default") else ""
            lines.append(f"- {q['id']} [{q['kind']}, {q['item']}] {q['text']}{d}")
    (lc.state_dir(project) / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# =========================================================================== small commands

def cmd_init(project: Path, args) -> int:
    target = project / lc.CONFIG_NAME
    if target.exists() and not args.force:
        print(f"{target} exists (use --force to overwrite)")
    else:
        shutil.copyfile(SKILL / "templates" / "autoloop.yaml", target)
        print(f"wrote {target}")
    gi = project / ".gitignore"
    existing = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if ".autoloop/" not in existing.split():
        with open(gi, "a", encoding="utf-8") as fh:
            fh.write(("\n" if existing and not existing.endswith("\n") else "") + ".autoloop/\n")
        print("added .autoloop/ to .gitignore")
    lc.state_dir(project)
    return 0


def cmd_check(project: Path, args) -> int:
    cfg = lc.load_config(project)
    errors, warnings = lc.check_config(cfg)
    for w in warnings:
        print(f"warning: {w}")
    errors = errors or name_errors(project, cfg)
    for e in errors:
        print(f"error: {e}")
    if not errors:
        items = ordered_items(project, cfg, load_state(project))
        print(f"ok: {len(items)} work item(s)")
        for i in items:
            print(f"  {i.id}" + (f"  <- {', '.join(i.depends_on)}" if i.depends_on else ""))
    return 2 if errors else 0


def cmd_status(project: Path, args) -> int:
    state = load_state(project)
    if not state["items"]:
        print("no runs yet")
    for iid, st in state["items"].items():
        print(f"{iid:40} {st['status']:16} rounds={st['rounds']} cost=${st['cost_usd']:.2f}")
    open_q = [q for q in lc.Inbox(project).all() if q["status"] == "open"]
    if open_q:
        print(f"{len(open_q)} open inbox item(s): autoloop.py inbox")
    return 0


def cmd_inbox(project: Path, args) -> int:
    for q in lc.Inbox(project).all():
        if q["status"] == "open" or args.all:
            d = f"\n    assumed: {q['default']}" if q.get("default") else ""
            o = f"\n    options: {', '.join(q['options'])}" if q.get("options") else ""
            print(f"{q['id']} [{q['status']}] {q['kind']} {q['item']} r{q['round']}\n    {q['text']}{d}{o}")
    return 0


def cmd_answer(project: Path, args) -> int:
    lc.Inbox(project).answer(args.id, args.text)
    print(f"{args.id} answered; it reaches the builder in the next round of its item")
    return 0


def cmd_report(project: Path, args) -> int:
    write_report(project, lc.load_config(project), load_state(project))
    print((lc.state_dir(project) / "REPORT.md").read_text(encoding="utf-8"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Unattended plan-to-done build loop")
    ap.add_argument("--project", default=".", help="project root (default: cwd)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="write autoloop.yaml from the template")
    p.add_argument("--force", action="store_true")
    sub.add_parser("check", help="validate config and show the ordered roadmap")
    p = sub.add_parser("run", help="run the roadmap")
    p.add_argument("--item", action="append", help="only this item (repeatable)")
    p.add_argument("--max-rounds", type=int)
    p.add_argument("--retry", action="store_true", help="retry items that stalled/failed before")
    p.add_argument("--fresh", action="store_true", help="forget all item state")
    p.add_argument("--dry-run", action="store_true", help="show the order, run nothing")
    sub.add_parser("status")
    p = sub.add_parser("inbox")
    p.add_argument("--all", action="store_true")
    p = sub.add_parser("answer")
    p.add_argument("id")
    p.add_argument("text")
    sub.add_parser("report")
    args = ap.parse_args(argv)
    project = Path(args.project).resolve()
    return {"init": cmd_init, "check": cmd_check, "run": cmd_run, "status": cmd_status,
            "inbox": cmd_inbox, "answer": cmd_answer, "report": cmd_report}[args.cmd](project, args)


if __name__ == "__main__":
    procs.stop_on_signals()
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("stopped; run again to continue", file=sys.stderr)
        sys.exit(EXIT_STOPPED)
