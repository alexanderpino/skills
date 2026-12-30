"""Shared core for headless-build-loop: config, permission policy, inbox, journal, snapshots.

Stdlib only, except PyYAML for reading autoloop.yaml.
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procs  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - reported by load_config
    yaml = None

CONFIG_NAME = "autoloop.yaml"
STATE_DIR = ".autoloop"
SEVERITIES = ("high", "medium", "low")
ADVISOR_WHEN = {"plan", "stuck", "every_round"}
PROMPT_FILE = "{prompt_file}"
SHELL_META = re.compile(r"[;&|<>`\n]|\$\(")
SHELL_WORD = re.compile(r"&&?|\|\|?|;|\d?>>?.*|<.*")  # an operator that stands by itself
SKIP_DIRS = {".git", ".autoloop", "node_modules", "target", "build", "dist",
             "__pycache__", ".venv", "venv", ".idea", ".vs", "bin", "obj"}

DEFAULTS: dict = {
    "rounds": {"max": 6, "stall_after": 2, "timeout_s": 3600},
    "builder": {
        "command": ["claude"],
        "model": None,
        "max_budget_usd": None,
        "resume": True,
        "extra_args": [],
    },
    "permissions": {
        "write_paths": ["src/**"],
        "deny_paths": [".git/**", ".autoloop/**", "**/.env", "**/*.pem", "**/*.key",
                       "autoloop.yaml"],
        "commands": {"allow": [], "deny": ["rm -rf*", "git push*", "git reset*",
                                           "curl*", "wget*", "sudo*"]},
        "allow_tools": ["TodoWrite"],
        "web": False,
    },
    "plans": [],
    "roadmap": {"order": [], "depends_on": {}},
    "tracking_dir": "autoloop-plans",
    "frameworks": {
        "openspec": {
            "validate": "openspec validate {name} --strict --no-interactive",
            "finalize": "openspec archive {name} --yes",
        },
        "speckit": {"validate": None, "finalize": None},
    },
    "advisors": [],
    "validators": [],
    "critics": [],
    "git": {"commit_per_item": False},
}


# --------------------------------------------------------------------------- config

def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(project: Path) -> dict:
    path = project / CONFIG_NAME
    if not path.exists():
        raise SystemExit(f"{path} not found - run `autoloop.py init` first")
    if yaml is None:
        raise SystemExit("PyYAML is required: start the loop with `uv run --script autoloop.py`")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise SystemExit(f"{path} must contain a mapping")
    return deep_merge(DEFAULTS, raw)


def as_argv(cmd) -> list[str]:
    return procs.split_command(cmd)


def _model_of(argv: list[str]) -> str | None:
    for i, a in enumerate(argv):
        if a == "--model" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--model="):
            return a.split("=", 1)[1]
    return None


def check_config(cfg: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Errors stop a run; warnings are printed."""
    errors: list[str] = []
    warnings: list[str] = []

    if not cfg.get("plans") and not cfg.get("goal"):
        errors.append("no work: set `plans:` (openspec, speckit, stories, checklist, freeform) or `goal:`")
    for i, p in enumerate(cfg.get("plans") or []):
        t = (p or {}).get("type")
        if t not in {"openspec", "speckit", "stories", "checklist", "freeform"}:
            errors.append(f"plans[{i}]: unknown type {t!r}")
        if t in {"stories", "checklist", "freeform"} and not p.get("file"):
            errors.append(f"plans[{i}] ({t}): `file` is required")

    if not cfg.get("validators"):
        errors.append("at least one validator is required - the mechanical gate is not optional")
    for i, v in enumerate(cfg.get("validators") or []):
        if not v.get("name") or not v.get("run"):
            errors.append(f"validators[{i}]: needs `name` and `run`")

    builder_argv = as_argv(cfg["builder"]["command"])
    builder_bin = Path(builder_argv[0]).name if builder_argv else ""
    builder_model = cfg["builder"].get("model")
    if not cfg.get("critics"):
        warnings.append("no critics configured: nothing judges the work beyond the validators")
    for i, c in enumerate(cfg.get("critics") or []):
        if not c.get("name") or not c.get("command") or not c.get("focus"):
            errors.append(f"critics[{i}]: needs `name`, `command` and `focus`")
            continue
        argv = as_argv(c["command"])
        bad = set(c.get("blocking", ["high", "medium"])) - set(SEVERITIES)
        if bad:
            errors.append(f"critics[{i}] {c['name']}: unknown blocking severities {sorted(bad)}")
        if argv and Path(argv[0]).name == builder_bin and _model_of(argv) in (None, builder_model):
            warnings.append(
                f"critic {c['name']!r} runs the same CLI and model as the builder - "
                "correlated errors; use another model (codex, gemini, or --model)")
    for i, a in enumerate(cfg.get("advisors") or []):
        if not a.get("name") or not a.get("command"):
            errors.append(f"advisors[{i}]: needs `name` and `command`")
        bad = set(a.get("when", ["plan"])) - ADVISOR_WHEN
        if bad:
            errors.append(f"advisors[{i}]: unknown `when` values {sorted(bad)} (use {sorted(ADVISOR_WHEN)})")

    for role in ("critics", "advisors"):
        for i, c in enumerate(cfg.get(role) or []):
            way = c.get("prompt", "stdin")
            if way not in ("stdin", "file"):
                errors.append(f"{role}[{i}]: `prompt` is stdin or file, not {way!r}")
            elif way == "file" and PROMPT_FILE not in " ".join(as_argv(c.get("command"))):
                errors.append(f"{role}[{i}]: `prompt: file` needs {PROMPT_FILE} in the command")

    r = cfg["rounds"]
    if not isinstance(r.get("max"), int) or r["max"] < 1:
        errors.append("rounds.max must be an integer >= 1")

    for kind in {(p or {}).get("type") for p in cfg.get("plans") or []} & {"openspec", "speckit"}:
        for hook in ("validate", "finalize"):
            cmd = (cfg.get("frameworks", {}).get(kind) or {}).get(hook)
            if any(SHELL_WORD.fullmatch(word) for word in as_argv(cmd)):
                errors.append(f"frameworks.{kind}.{hook} runs without a shell, so it cannot hold "
                              "`&&`, pipes or redirects; put them in a script")
            if cmd and not procs.find_program(as_argv(cmd)[0]):
                warnings.append(f"frameworks.{kind}.{hook} needs `{as_argv(cmd)[0]}`, not on PATH - "
                                "items of this kind cannot pass or finalize")
    for tool_cmd in [builder_argv] + [as_argv(c.get("command")) for c in cfg.get("critics") or []] \
            + [as_argv(a.get("command")) for a in cfg.get("advisors") or []]:
        if tool_cmd and not procs.find_program(tool_cmd[0]):
            warnings.append(f"command not found on PATH: {tool_cmd[0]}")
    return errors, warnings


# --------------------------------------------------------------------------- paths

# Config/.ENV and config/.env are one file there, so they have to be one name to the policy.
CASELESS = sys.platform in ("win32", "darwin")


def glob_match(rel: str, patterns) -> bool:
    """fnmatch with `**/` also matching zero directories. `*` crosses `/`."""
    if CASELESS:
        rel = rel.lower()
    for pat in patterns or []:
        if CASELESS:
            pat = pat.lower()
        if fnmatch.fnmatchcase(rel, pat):
            return True
        if pat.startswith("**/") and fnmatch.fnmatchcase(rel, pat[3:]):
            return True
        if pat.endswith("/**") and rel == pat[:-3]:
            return True
    return False


def rel_in_project(project: Path, p: str | None) -> str | None:
    """Project-relative posix path, or None when it escapes the project."""
    if p is None or p == "":
        return "."
    raw = Path(p)
    full = raw if raw.is_absolute() else project / raw
    real = Path(os.path.realpath(full))
    root = Path(os.path.realpath(project))
    try:
        rel = real.relative_to(root)
    except ValueError:
        return None
    return rel.as_posix() or "."


# --------------------------------------------------------------------------- policy

WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
               "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path", "Glob": "path", "Grep": "path", "LS": "path"}
GATE_SERVER = "loopgate"


class Policy:
    """Declarative permission policy. decide() -> ('allow'|'deny'|'unknown', reason)."""

    def __init__(self, project: Path, perms: dict):
        self.project = project
        self.write = list(perms.get("write_paths") or [])
        self.read_deny = list(perms.get("deny_paths") or [])
        self.write_deny = list(perms.get("deny_paths") or []) + list(perms.get("protected_paths") or [])
        cmds = perms.get("commands") or {}
        self.cmd_allow = list(cmds.get("allow") or [])
        self.cmd_deny = list(cmds.get("deny") or [])
        self.tools = set(perms.get("allow_tools") or [])
        self.web = bool(perms.get("web"))

    def to_json(self) -> dict:
        return {"write_paths": self.write, "deny_paths": self.read_deny,
                "protected_paths": [p for p in self.write_deny if p not in self.read_deny],
                "commands": {"allow": self.cmd_allow, "deny": self.cmd_deny},
                "allow_tools": sorted(self.tools), "web": self.web}

    def decide(self, tool: str, inp: dict) -> tuple[str, str]:
        inp = inp or {}
        if tool.startswith(f"mcp__{GATE_SERVER}__"):
            return "allow", "loop gate tool"
        if tool in WRITE_TOOLS:
            rel = rel_in_project(self.project, inp.get(WRITE_TOOLS[tool]))
            if rel is None:
                return "deny", "path is outside the project"
            if glob_match(rel, self.write_deny):
                return "deny", f"{rel} is protected (deny_paths/protected_paths)"
            if glob_match(rel, self.write):
                return "allow", f"{rel} matches write_paths"
            return "deny", f"{rel} is not in write_paths"
        if tool in READ_TOOLS:
            rel = rel_in_project(self.project, inp.get(READ_TOOLS[tool]))
            if rel is None:
                return "deny", "path is outside the project"
            if glob_match(rel, self.read_deny):
                return "deny", f"{rel} is in deny_paths"
            return "allow", "read inside project"
        if tool == "Bash":
            return self._bash(str(inp.get("command", "")).strip())
        if tool in {"WebFetch", "WebSearch"}:
            return ("allow", "web enabled") if self.web else ("deny", "web access is off (permissions.web)")
        if tool in self.tools:
            return "allow", "allow_tools"
        return "unknown", f"tool {tool} is not covered by the policy"

    def _bash(self, cmd: str) -> tuple[str, str]:
        if not cmd:
            return "deny", "empty command"
        for pat in self.cmd_deny:
            if fnmatch.fnmatchcase(cmd, pat):
                return "deny", f"matches deny pattern {pat!r}"
        if SHELL_META.search(cmd):
            # compound commands and redirects only when listed literally
            if cmd in self.cmd_allow:
                return "allow", "listed literally"
            return "deny", ("compound command, pipe or redirect - only allowed when listed "
                            "literally in permissions.commands.allow")
        for pat in self.cmd_allow:
            if fnmatch.fnmatchcase(cmd, pat):
                return "allow", f"matches allow pattern {pat!r}"
        return "unknown", "command is not in permissions.commands.allow"


def read_rules_for_cli(perms: dict) -> list[str]:
    """Claude Code auto-allows reads inside cwd without asking the gate, so deny_paths
    are also passed as --disallowedTools Read(...) rules (best effort)."""
    rules = []
    for pat in perms.get("deny_paths") or []:
        rules.append(f"Read(./{pat})" if not pat.startswith(("/", "./", "**")) else f"Read({pat})")
    return rules


# --------------------------------------------------------------------------- journal / inbox

def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def state_dir(project: Path) -> Path:
    d = project / STATE_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def journal(project: Path, event: str, **fields) -> None:
    line = json.dumps({"ts": now(), "event": event, **fields}, ensure_ascii=False)
    with open(state_dir(project) / "journal.jsonl", "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class Inbox:
    """Non-blocking questions and permission requests. One JSON file per item."""

    def __init__(self, project: Path):
        self.dir = state_dir(project) / "inbox"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _next_path(self) -> tuple[str, Path]:
        n = 1 + max([int(p.stem[2:]) for p in self.dir.glob("Q-*.json") if p.stem[2:].isdigit()] or [0])
        while True:
            qid = f"Q-{n:04d}"
            path = self.dir / f"{qid}.json"
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return qid, path
            except FileExistsError:
                n += 1

    def add(self, kind: str, item: str, round_no: int, text: str, default: str | None = None,
            options: list[str] | None = None) -> str:
        qid, path = self._next_path()
        write_json_atomic(path, {"id": qid, "kind": kind, "item": item, "round": round_no,
                                 "text": text, "default": default, "options": options or [],
                                 "status": "open", "answer": None, "created": now()})
        return qid

    def all(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("Q-*.json")):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
        return out

    def answer(self, qid: str, text: str) -> None:
        path = self.dir / f"{qid}.json"
        if not path.exists():
            raise SystemExit(f"no inbox item {qid}")
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(status="answered", answer=text, answered=now())
        write_json_atomic(path, data)

    def pending_answers(self, item: str | None = None) -> list[dict]:
        return [q for q in self.all() if q["status"] == "answered"
                and (item is None or q["item"] in (item, "*"))]

    def consume(self, qids: list[str]) -> None:
        for qid in qids:
            path = self.dir / f"{qid}.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["status"] = "consumed"
            write_json_atomic(path, data)


# --------------------------------------------------------------------------- snapshots

def snapshot(project: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            p = Path(root) / f
            try:
                if p.stat().st_size > 2_000_000:
                    continue
                out[p.relative_to(project).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                continue
    return out


def diff_snapshots(before: dict, after: dict) -> dict[str, list[str]]:
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "modified": sorted(k for k in set(before) & set(after) if before[k] != after[k]),
    }


def changed_files_excerpt(project: Path, diff: dict, per_file: int = 6000, total: int = 60000) -> str:
    parts: list[str] = []
    used = 0
    for rel in diff["added"] + diff["modified"]:
        p = project / rel
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            parts.append(f"### {rel}\n(binary or unreadable)\n")
            continue
        cut = text[:per_file]
        note = "" if len(text) <= per_file else f"\n... ({len(text) - per_file} more chars)"
        block = f"### {rel}\n```\n{cut}{note}\n```\n"
        if used + len(block) > total:
            parts.append(f"### {rel}\n(omitted: excerpt budget reached)\n")
            continue
        parts.append(block)
        used += len(block)
    if diff["removed"]:
        parts.append("### removed\n" + "\n".join(f"- {r}" for r in diff["removed"]) + "\n")
    return "\n".join(parts) if parts else "(no file changes)"


def tail(text: str, n: int = 4000) -> str:
    text = text or ""
    return text if len(text) <= n else "...\n" + text[-n:]


def safe_id(item_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", item_id)
