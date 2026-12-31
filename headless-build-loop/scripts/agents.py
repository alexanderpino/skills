"""Prompts for builders, critics and advisors, and the arguments of the builder's call."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import config as cf
import failures as fl
import loopcore as lc
import plans as pl
import policy as po
import review as rv

HERE = Path(__file__).resolve().parent
ADVICE_CHARS = 6000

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


def item_brief(item: pl.WorkItem) -> str:
    lines = [f"Work item: {item.id} ({item.kind}) - {item.title}"]
    if item.body:
        lines.append(f"\nDescription:\n{item.body}")
    for title, rows in (("Acceptance criteria", item.acceptance), ("Must not / out of scope", item.constraints),
                        ("Notes", item.notes)):
        if rows:
            lines.append(f"\n{title}:\n" + "\n".join(f"- {r}" for r in rows))
    return "\n".join(lines)


# --------------------------------------------------------------------------- builder

def builder_policy(cfg: dict, item: pl.WorkItem, wt: Path, phase: str, temp: Path) -> po.Policy:
    perms = json.loads(json.dumps(cfg["permissions"]))
    plan = [*item.context_files, *([item.tasks_file] if item.tasks_file else [])]
    protected = list(perms["protected_paths"])
    if phase == "prepare":
        write = list(item.prepare_outputs)
    elif phase == "revise":
        write = plan
    else:
        write = perms["write_paths"] + ([item.tasks_file] if item.tasks_file else [])
        protected += [p for p in item.context_files if p != item.tasks_file]
    # The builder may always run the validators exactly as the person wrote them.
    perms["commands"]["allow"] = list(perms["commands"].get("allow") or []) + validator_commands(cfg)
    perms.update(write_paths=write + [cf.decisions_file(cfg, item.name)], protected_paths=protected, read_roots=[str(temp)])
    return po.Policy(wt, perms)


def validator_commands(cfg: dict) -> list[str]:
    return [v["run"] if v.get("cwd", ".") in (".", "") else f"cd {v['cwd']} && {v['run']}"
            for v in cfg["validators"]]


def builder_rules(cfg: dict, item: pl.WorkItem, policy: po.Policy, phase: str) -> str:
    allow = ", ".join(f"`{c}`" for c in policy.cmd_allow) or "(none)"
    if phase in ("build", "fix"):
        task = (f"- When a task is finished and works, change its `- [ ]` to `- [x]` in {item.tasks_file}"
                + (f" (section '{item.section}')" if item.section else "") + ". Tick only tasks that this round lists, and "
                "verify each first. When no allowed command can show that a part works, check it by reading the code, tick "
                "the task, and write in the decisions file what was not run: critics see that. Leave a task open only when "
                "its work is not finished. Never reword, move, add or delete a task.")
    else:
        task = "- This round only works on the plan; do not write product code."
    return "\n".join([
        "You are running unattended inside headless-build-loop. Nobody watches this run.",
        "- Never stop to ask. AskUserQuestion is unavailable. For a decision that is genuinely the "
        "person's, call mcp__loopgate__ask_person with a concrete default, then carry on with that default.",
        "- Decide everything else yourself from the spec, the code and sensible convention.",
        f"- Record every assumption, default or deviation as one line in {cf.decisions_file(cfg, item.name)}.",
        f"- You may write only to: {', '.join(policy.write)}." + ("" if phase == "revise" else " The plan documents are "
                                                                 "read-only, except for ticks in the task list."),
        f"- Commands run from the project root. Reading and searching inside the project is allowed; besides that only "
        f"these run: {allow}. Compound commands, pipes and redirects are refused unless listed literally. Never start "
        "servers or watchers.",
        "- A refused action is final for this round: take another route or record the gap.",
        "- Commands may write temporary files to $TMPDIR. Do not write there yourself, and do not commit: the loop does.",
        "- Advice from advisors is input, not orders. Follow it or record why not.",
        task,
        "- Before you stop, run what you can of the validators: "
        + (" and ".join(f"`{c}`" for c in validator_commands(cfg)) or "(none)") + ".",
        "- The next round starts in a new session. Leave what it has to know with mcp__loopgate__leave_note.",
        "- Stop when the round's work is done. Your summary is not shown to reviewers; the files are.",
    ])


def builder_prompt(cfg: dict, item: pl.WorkItem, phase: str, *, round_no: int = 1, tasks: pl.TaskList | None = None,
                   group: int | None = None, handover: str = "", feedback: str = "", advice: str = "",
                   answers: list[dict] = (), interrupted: bool = False) -> str:
    parts = [item_brief(item), f"\nPhase: {phase}. Round {round_no}."]
    if interrupted:
        parts.append("The previous session of this round was cut off. Files may be half finished; look at `git status` "
                     "and `git diff` first.")
    if item.context_files:
        parts.append("\nPlan documents (read them): " + ", ".join(item.context_files))
    if phase == "prepare":
        parts.append("\nTask: " + PREPARE_GUIDE.get(item.kind, PREPARE_GUIDE["freeform"]).format(
            tasks=item.tasks_file, outputs=" and ".join(item.prepare_outputs)))
        names = ", ".join(f"`{n}`" for n in cfg["task_commands"] or {})
        parts.append("Mark a task that only the person can do, such as judging a picture, right after its number: "
                     "`- [ ] 3.2 [person] <task>`." + (f" The loop itself can run these commands, as `[loop:<name>]` in "
                                                       f"the same place: {names}." if names else ""))
    elif phase == "revise":
        parts.append("\nTask: revise the plan documents so that every point below is dealt with. Change nothing else.")
    elif phase == "fix":
        parts.append("\nTask: every task is done, but the points below have to be fixed. Change only what they need, and "
                     "change no ticks.")
    else:
        title = tasks.groups[group] or "the task list"
        parts.append(f"\nTask: finish and verify these tasks of {title!r} in {item.tasks_file}, and nothing else:\n"
                     + "\n".join(f"- [ ] {t.text}" for t in tasks.open_in(group)))
    if handover:
        parts.append("\n## Handover\n" + handover)
    if advice:
        parts.append("\n## Advice (input, not orders)\n" + advice)
    if answers:
        parts.append("\n## Answers from the person (these override earlier defaults)\n" + "\n".join(
            f"- {a['id']}: {a['text']} -> {a['answer']}" for a in answers))
    if feedback:
        parts.append("\n## Unresolved - deal with these first\n" + feedback)
    return "\n".join(parts)


def builder_argv(cfg: dict, item: pl.WorkItem, policy: po.Policy, phase: str, project: Path, log: Path, step: str) -> list[str]:
    """Write the files that the call needs next to its log, and return its arguments."""
    files = {n: Path(f"{log}.{n}") for n in ("policy.json", "mcp.json", "settings.json", "rules.md", "note.md", "writes")}
    lc.write_json_atomic(files["policy.json"], policy.to_json())
    common = ["--state", str(project), "--item", item.id, "--step", step]
    lc.write_json_atomic(files["mcp.json"], {"mcpServers": {po.GATE_SERVER: {
        "command": sys.executable, "args": [str(HERE / "gate_mcp.py"), *common, "--note", str(files["note.md"])]}}})
    lc.write_json_atomic(files["settings.json"], po.hook_settings(
        [sys.executable, str(HERE / "policy_hook.py"), "--policy", str(files["policy.json"]), *common,
         "--writes", str(files["writes"])]))
    files["rules.md"].write_text(builder_rules(cfg, item, policy, phase), encoding="utf-8")
    b = cfg["builder"]
    # The policy judges Bash commands; on Windows a second shell would only collect refusals.
    no_shell = [] if "PowerShell" in policy.tools else ["PowerShell"]
    out = cf.argv(b["command"]) + [
        "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "manual",
        "--settings", str(files["settings.json"]), "--mcp-config", str(files["mcp.json"]), "--strict-mcp-config",
        "--permission-prompt-tool", f"mcp__{po.GATE_SERVER}__approve",
        "--allowedTools", f"mcp__{po.GATE_SERVER}__ask_person,mcp__{po.GATE_SERVER}__leave_note",
        "--disallowedTools", "AskUserQuestion", *no_shell, *po.read_rules_for_cli(cfg["permissions"]),
        "--append-system-prompt-file", str(files["rules.md"])]
    for flag, key in (("--model", "model"), ("--effort", "effort"), ("--autocompact", "autocompact"),
                      ("--max-budget-usd", "max_budget_usd")):
        if b.get(key):
            out += [flag, str(b[key])]
    return out + [str(a) for a in b.get("extra_args") or []]


# --------------------------------------------------------------------------- critics and advisors

def critic_prompt(critic: dict, item: pl.WorkItem, kind: str, packet: rv.Packet, k: int, open_: dict[str, dict],
                  facts: str) -> str:
    what = "plan, before anything is built" if kind == "plan" else "change"
    n = len(packet.parts)
    earlier = ""
    if open_:
        rows = "\n".join(f"- {i} [{f['severity']}] {f['title']}" + (f" at {f['where']}" if f["where"] else "")
                         + (f"\n  evidence: {f['evidence']}" if f["evidence"] else "") for i, f in open_.items())
        earlier = ("\n# Your open findings from earlier\nSay for each in `earlier` whether it is now `resolved`, still "
                   "`open`, or `withdrawn` because it was wrong. Judge by what you see here and in the files. Leave out "
                   f"what this part says nothing about; it then stays open.\n{rows}\n")
    score = ' "score": 0 to 10 for the plan as a whole,' if kind == "plan" else ""
    return f"""You are the {critic['name']} critic. Focus: {critic['focus']}

You review a {what}. It is not your work. You see the plan, the acceptance criteria and the changes - not the
builder's reasoning, by design. Judge only within your focus. Report real problems with evidence (file and line, or
a quote); no taste or style remarks outside your focus. Anything listed under "must not" that the work does anyway
is a high finding. You may read other files in the current folder to check a suspicion; change nothing.

{item_brief(item)}

{facts}

# All files
{packet.files}
{earlier}
# Part {k + 1} of {n}
{packet.parts[k]}

Every part is reviewed; report only what you can see from here. Answer with exactly one fenced json block and
nothing after it:
```json
{{"verdict": "pass" or "fail",{score}
  "findings": [{{"severity": "high|medium|low", "title": "short", "where": "file:line",
                "evidence": "what you saw", "fix": "what would resolve it"}}],
  "earlier": [{{"id": "finding id", "status": "resolved|open|withdrawn"}}],
  "raise_to": null, or "normal" or "heavy" when this needs a deeper review than it seems}}
```
"""


def advisor_prompt(advisor: dict, item: pl.WorkItem, reason: str, feedback: str, tasks: str) -> str:
    return f"""You are the {advisor['name']} advisor. Focus: {advisor.get('focus', 'approach and risks')}

You advise an unattended builder; you do not decide and you do not write code.
Reason for this consultation: {reason}

{item_brief(item)}

Plan documents, in the current folder: {', '.join(item.context_files) or '(none)'}

# Tasks of this round
{tasks}

# Unresolved from the last round
{feedback or '(nothing - this is the start)'}

Give at most 12 concrete bullets: approach, order of work, risks, and - if the work is stuck -
what to do differently. No preamble.
"""


def tool_argv(role: dict, prompt: str, log: Path) -> tuple[list[str], str | None]:
    """A critic's or advisor's arguments. The prompt goes in on stdin, or as a file named in the command."""
    words = cf.argv(role["command"])
    if role.get("prompt", "stdin") != "file":
        return words, prompt
    file = Path(f"{log}.prompt.md")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(prompt, encoding="utf-8")
    return [w.replace(cf.PROMPT_FILE, str(file)) for w in words], None


# --------------------------------------------------------------------------- outcome of a call

def answer_text(res: dict) -> str:
    """What the tool said: the result of a stream of events, or its plain output."""
    result = next((e for e in reversed(fl.events(res["stdout"])) if e["type"] == "result"), None)
    return str(result.get("result") or "") if result else res["stdout"]


def usage(res: dict) -> dict:
    """Tokens and cost; None is unknown, which is not the same as zero."""
    result = next((e for e in reversed(fl.events(res["stdout"])) if e["type"] == "result"), None) or {}
    u = result.get("usage") or {}
    known = [u[k] for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens") if u.get(k) is not None]
    return {"tokens_in": sum(known) if known else None, "tokens_out": u.get("output_tokens"),
            "cost_usd": result.get("total_cost_usd")}
