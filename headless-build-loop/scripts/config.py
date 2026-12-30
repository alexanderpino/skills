"""autoloop.yaml: defaults, and every check that can be made before anything runs."""
from __future__ import annotations

import copy
import re
import subprocess
from pathlib import Path

import gitwork as gw
import plans as pl
import procs
import review as rv
from policy import glob_match, rel_in_project

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - reported by load
    yaml = None

CONFIG_NAME = "autoloop.yaml"
ADVISOR_WHEN = {"plan", "stuck", "every_round"}
PLAN_TYPES = {"openspec", "speckit", "stories", "checklist", "freeform"}
VALIDATOR_AT = ("round", "end", "finalize")
PROMPT_FILE = "{prompt_file}"
SHELL_WORD = re.compile(r"&&?|\|\|?|;|\d?>>?.*|<.*")  # an operator that stands by itself
MIN_CLAUDE = (2, 1, 295)   # hooks with onFailure
MIN_AUTOCOMPACT = 100000

DEFAULTS: dict = {
    "goal": None,
    "plans": [],
    "roadmap": {"order": [], "depends_on": {}},
    "tracking_dir": "autoloop-plans",
    "decisions_file": "decisions/{name}.md",
    "frameworks": {
        "openspec": {"validate": "openspec validate {name} --strict --no-interactive",
                     "finalize": "openspec archive {name} --yes", "finalize_paths": ["openspec/**"]},
        "speckit": {"validate": None, "finalize": None, "finalize_paths": ["specs/**"]},
    },
    "task_commands": {},
    "rounds": {"max": 6, "max_fix": 3, "stall_after": 2, "timeout_s": 3600},
    "builder": {"provider": "anthropic", "command": ["claude"], "model": None, "effort": None,
                "autocompact": 120000, "max_budget_usd": None, "extra_args": []},
    "permissions": {
        "write_paths": ["src/**"], "generated_paths": [], "protected_paths": [],
        "deny_paths": [".git/**", ".autoloop/**", "**/.env", "**/*.pem", "**/*.key", "autoloop.yaml"],
        "commands": {"allow": [], "deny": ["rm -rf*", "git push*", "git reset*", "curl*", "wget*", "sudo*"]},
        "allow_tools": [], "web": False},
    "approval": {"plan": "ask", "pass_score": 9, "max_rounds": 3},
    "review": {
        "part_chars": 60000, "max_errors": 2, "exclude": [], "rules": [],
        "levels": {"light": {"critics": 1}, "normal": {"critics": 1}, "heavy": {"critics": 1}}},
    "advisors": [],
    "validators": [],
    "critics": [],
    "workspace": {"root": None, "branch": "autoloop/{name}", "base": None, "setup": [], "remove": "done",
                  "commit_message": "{title} - {group}"},
    "integrate": None,
    "cleanup": {"after_item": [], "after_run": []},
    "limits": {"max_open_items": 3, "max_wait_hours": 12, "min_free_gb": 10, "keep_logs_days": 30,
               "temp_root": None, "docker_disk_warn_gb": None},
}
INTEGRATE = {"refresh": None, "commands": [], "wait_patterns": [], "max_syncs": 3, "timeout_s": 14400}
FREE_KEYS = {"task_commands", "goal", "depends_on"}  # the project chooses the names in these
REMOVED = {
    ("builder", "resume"): "rounds always start in a new session; use `leave_note` and the handover",
    ("git", "commit_per_item"): "every task group is committed on the item's own branch; see `workspace`",
}


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def parse(text: str) -> dict:
    if yaml is None:
        raise SystemExit("PyYAML is required: start the loop with `uv run --script autoloop.py`")
    raw = yaml.safe_load(text) or {}
    if not isinstance(raw, dict):
        raise SystemExit(f"{CONFIG_NAME} must contain a mapping")
    cfg = merge(DEFAULTS, raw)
    if cfg["integrate"]:
        cfg["integrate"] = merge(INTEGRATE, cfg["integrate"])
    return cfg


def load(project: Path) -> dict:
    path = project / CONFIG_NAME
    if not path.exists():
        raise SystemExit(f"{path} not found - run `autoloop.py init` first")
    return parse(path.read_text(encoding="utf-8"))


def command_list(cmd) -> list:
    """One command or a list of commands. A list always holds commands, never the words of one."""
    return [] if not cmd else cmd if isinstance(cmd, list) else [cmd]


def argv(cmd) -> list[str]:
    return procs.split_command(cmd)


def model_of(role: dict) -> str | None:
    if role.get("model"):
        return str(role["model"])
    words = argv(role.get("command"))
    for i, a in enumerate(words):
        if a in ("--model", "-m") and i + 1 < len(words):
            return words[i + 1]
        if a.startswith("--model="):
            return a.split("=", 1)[1]
    return None


# --------------------------------------------------------------------------- checks

def check(cfg: dict) -> tuple[list[str], list[str]]:
    """(errors, warnings) that follow from the text alone. An error stops a run."""
    c = _Check(cfg)
    for part in (c.names, c.work, c.validators, c.agents, c.commands, c.levels, c.numbers, c.integrate):
        part()
    return c.errors, c.warnings


class _Check:
    def __init__(self, cfg: dict):
        self.cfg, self.errors, self.warnings = cfg, [], []

    def names(self) -> None:
        for (part, key), instead in REMOVED.items():
            if key in (self.cfg.get(part) or {}):
                self.errors.append(f"`{part}.{key}` no longer exists: {instead}")
        for i, c in enumerate(self.cfg["critics"] or []):
            if "on_error" in c:
                self.errors.append(f"critics[{i}].on_error no longer exists: a critic without a usable answer never "
                                   "counts as a pass; `review.max_errors` says how often it is asked")
        known = {**DEFAULTS, "integrate": INTEGRATE, "git": {"commit_per_item": 0}}

        def walk(have: dict, want: dict, at: str) -> None:
            for key, value in have.items():
                if key not in want:
                    if (at.rstrip("."), key) not in REMOVED:
                        self.warnings.append(f"unknown setting `{at}{key}`")
                elif isinstance(value, dict) and isinstance(want[key], dict) and key not in FREE_KEYS:
                    walk(value, want[key], f"{at}{key}.")

        walk(self.cfg, known, "")

    def work(self) -> None:
        if not self.cfg["plans"] and not self.cfg["goal"]:
            self.errors.append("no work: set `plans:` (openspec, speckit, stories, checklist, freeform) or `goal:`")
        for i, p in enumerate(self.cfg["plans"] or []):
            kind = (p or {}).get("type")
            if kind not in PLAN_TYPES:
                self.errors.append(f"plans[{i}]: unknown type {kind!r}")
            elif kind in {"stories", "checklist", "freeform"} and not p.get("file"):
                self.errors.append(f"plans[{i}] ({kind}): `file` is required")
        for i, name in enumerate(self.cfg["task_commands"] or {}):
            if not re.fullmatch(r"[A-Za-z0-9][\w-]*", str(name)):
                self.errors.append(f"task_commands: {name!r} cannot be a name in a `[loop:<name>]` marker")

    def validators(self) -> None:
        if not self.cfg["validators"]:
            self.errors.append("at least one validator is required - the mechanical gate is not optional")
        for i, v in enumerate(self.cfg["validators"] or []):
            if not v.get("name") or not v.get("run"):
                self.errors.append(f"validators[{i}]: needs `name` and `run`")
            if v.get("at", "round") not in VALIDATOR_AT:
                self.errors.append(f"validators[{i}]: `at` is one of {', '.join(VALIDATOR_AT)}, not {v['at']!r}")

    def agents(self) -> None:
        builder = self.cfg["builder"]
        first = argv(builder["command"])
        if builder["autocompact"] and int(builder["autocompact"]) < MIN_AUTOCOMPACT:
            self.errors.append(f"builder.autocompact must be at least {MIN_AUTOCOMPACT}")
        if not self.cfg["critics"]:
            self.warnings.append("no critics configured: nothing judges the work beyond the validators")
        for role in ("critics", "advisors"):
            seen = set()
            for i, c in enumerate(self.cfg[role] or []):
                at = f"{role}[{i}]"
                need = ("name", "command", "focus") if role == "critics" else ("name", "command")
                if any(not c.get(k) for k in need):
                    self.errors.append(f"{at}: needs " + ", ".join(f"`{k}`" for k in need))
                    continue
                if not c.get("provider"):
                    self.errors.append(f"{at} {c['name']}: needs `provider`, such as anthropic or google: calls to one "
                                       "provider wait together, and heavy reviews can ask for different ones")
                if c["name"] in seen:
                    self.errors.append(f"{at}: the name {c['name']!r} is used twice")
                seen.add(c["name"])
                words = argv(c["command"])
                if Path(words[0]).stem == "claude" and "stream-json" not in words and "--output-format=stream-json" not in words:
                    self.warnings.append(f"{at} {c['name']}: without `--output-format stream-json --verbose` the loop cannot tell a "
                                         "usage limit of Claude from failed work")
                way = c.get("prompt", "stdin")
                if way not in ("stdin", "file"):
                    self.errors.append(f"{at}: `prompt` is stdin or file, not {way!r}")
                elif way == "file" and PROMPT_FILE not in " ".join(words):
                    self.errors.append(f"{at}: `prompt: file` needs {PROMPT_FILE} in the command")
                for key in ("wait_patterns", "person_patterns"):
                    for p in c.get(key) or []:
                        self._pattern(f"{at}.{key}", p)
                if role == "advisors":
                    bad = set(c.get("when", ["plan"])) - ADVISOR_WHEN
                    if bad:
                        self.errors.append(f"{at}: unknown `when` values {sorted(bad)} (use {sorted(ADVISOR_WHEN)})")
                    continue
                bad = set(c.get("blocking", ["high", "medium"])) - set(rv.SEVERITIES)
                if bad:
                    self.errors.append(f"{at} {c['name']}: unknown blocking severities {sorted(bad)}")
                if Path(words[0]).name == Path(first[0]).name and model_of(c) in (None, model_of(builder)):
                    self.warnings.append(f"critic {c['name']!r} runs the same CLI and model as the builder - correlated "
                                         "errors; use another model (codex, gemini, or --model)")

    def _pattern(self, at: str, p: str) -> None:
        try:
            re.compile(p)
        except re.error as exc:
            self.errors.append(f"{at}: {p!r} is not a pattern: {exc}")

    def commands(self) -> None:
        cfg = self.cfg
        used = {(p or {}).get("type") for p in cfg["plans"] or []} & {"openspec", "speckit"}
        without_shell = [(f"frameworks.{k}.{h}", c) for k in used for h in ("validate", "finalize")
                         for c in command_list(cfg["frameworks"][k].get(h))]
        if cfg["integrate"]:
            without_shell += [("integrate.refresh", c) for c in command_list(cfg["integrate"]["refresh"])]
            without_shell += [("integrate.commands", c) for c in command_list(cfg["integrate"]["commands"])]
        for at, cmd in without_shell:
            if not argv(cmd):
                self.errors.append(f"{at} holds an empty command")
            elif any(SHELL_WORD.fullmatch(w) for w in argv(cmd)):
                self.errors.append(f"{at} runs without a shell, so it cannot hold `&&`, pipes or redirects; put them "
                                   "in a script")
            elif not procs.find_program(argv(cmd)[0]):
                self.warnings.append(f"{at} needs `{argv(cmd)[0]}`, which is not on PATH")
        for role in [cfg["builder"], *(cfg["critics"] or []), *(cfg["advisors"] or [])]:
            words = argv(role.get("command"))
            if words and not procs.find_program(words[0]):
                self.warnings.append(f"command not found on PATH: {words[0]}")

    def levels(self) -> None:
        cfg = self.cfg
        mode = cfg["approval"]["plan"]
        if mode not in ("ask", "critic", "auto"):
            self.errors.append(f"approval.plan is ask, critic or auto, not {mode!r}")
        if mode == "critic" and not cfg["critics"]:
            self.errors.append("approval.plan: critic needs at least one critic")
        for i, r in enumerate(cfg["review"]["rules"] or []):
            if r.get("level") not in rv.LEVELS:
                self.errors.append(f"review.rules[{i}]: `level` is one of {', '.join(rv.LEVELS)}")
            unknown = set(r) - {"level", "paths", "min_lines", "max_lines", "min_files", "max_files"}
            if unknown or len(r) < 2:
                self.errors.append(f"review.rules[{i}]: needs conditions out of paths, min_lines, max_lines, min_files, max_files")
        usable = [c for c in cfg["critics"] or [] if c.get("provider")]
        for name in rv.LEVELS:
            spec = cfg["review"]["levels"].get(name) or {}
            if not isinstance(spec.get("critics"), int) or spec["critics"] < 1:
                self.errors.append(f"review.levels.{name}.critics must be a number of at least 1")
            elif usable and rv.choose(usable, spec) is None:
                other = " from different providers" if spec.get("distinct_providers") else ""
                self.errors.append(f"review.levels.{name} asks for {spec['critics']} critics{other}, and the config has fewer")

    def numbers(self) -> None:
        for at, low in (("rounds.max", 1), ("rounds.max_fix", 0), ("rounds.stall_after", 1), ("rounds.timeout_s", 1),
                        ("approval.max_rounds", 1), ("review.max_errors", 1), ("review.part_chars", 2000), ("limits.max_open_items", 1),
                        ("limits.max_wait_hours", 0), ("limits.min_free_gb", 0), ("limits.keep_logs_days", 1)):
            part, key = at.split(".")
            value = self.cfg[part][key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < low:
                self.errors.append(f"{at} must be a number of at least {low}")
        if self.cfg["workspace"]["remove"] not in ("done", "merged", "never"):
            self.errors.append("workspace.remove is done, merged or never")

    def integrate(self) -> None:
        it = self.cfg["integrate"]
        if not it:
            return
        if not command_list(it["commands"]):
            self.errors.append("integrate.commands is empty")
        if not it["refresh"]:
            self.errors.append("integrate.refresh is required: the loop has to see the merge in the base")
        if not self.cfg["workspace"]["base"]:
            self.errors.append("integrate needs an explicit workspace.base, such as origin/main")
        if not self.cfg["critics"]:
            self.errors.append("integrate needs at least one critic: nothing else judges what is merged unattended")
        for p in it["wait_patterns"] or []:
            self._pattern("integrate.wait_patterns", p)


def check_project(project: Path, cfg: dict, items: list) -> tuple[list[str], list[str]]:
    """Checks that need the repository, the plans or the installed tools."""
    problem = gw.problem(project)
    if problem:
        return [problem], []
    errors, warnings = pl.unsafe_names(items), []
    names: dict[str, str] = {}
    for i in items:
        b = branch_name(cfg, i)
        if names.setdefault(b.lower(), i.id) != i.id:
            errors.append(f"{names[b.lower()]} and {i.id} would both use the branch {b}; put {{kind}} in workspace.branch")
        if not errors and subprocess.run(["git", "check-ref-format", "--branch", b], capture_output=True).returncode:
            errors.append(f"workspace.branch gives {b!r}, which is no branch name")
        path = project / i.tasks_file if i.tasks_file else None
        if path and path.exists():
            tasks = pl.read_tasks(path.read_text(encoding="utf-8"), i.section)
            errors += [f"{i.id}: {p}" for p in tasks.unknown_commands(cfg["task_commands"] or {})]
    base = cfg["workspace"]["base"]
    if base and gw.resolve(project, base) is None:
        errors.append(f"workspace.base {base!r} is no known branch or commit")
    if cfg["integrate"] and base:
        folder = gw.branch_checked_out(project, base)
        if folder:
            errors.append(f"integrate: workspace.base {base!r} is checked out in {folder}; use a remote-tracking branch "
                          "such as origin/main, or the merge would change that folder")
    errors += _writable_scripts(project, cfg)
    errors += _claude_version(cfg)
    warnings += _order_by_accident(cfg, items)
    return errors, warnings


def _writable_scripts(project: Path, cfg: dict) -> list[str]:
    perms = cfg["permissions"]
    cmds = [("integrate", c) for c in command_list((cfg["integrate"] or {}).get("commands"))]
    cmds += [("integrate", c) for c in command_list((cfg["integrate"] or {}).get("refresh"))]
    if cfg["integrate"]:
        cmds += [(f"frameworks.{k}.finalize", c) for k in ("openspec", "speckit")
                 for c in command_list(cfg["frameworks"][k].get("finalize"))]
    out = []
    for at, cmd in cmds:
        for word in argv(cmd):
            rel = rel_in_project(project, word)
            if rel is None or not (project / rel).is_file():
                continue
            if glob_match(rel, perms["write_paths"]) and not glob_match(rel, perms["deny_paths"] + perms["protected_paths"]):
                out.append(f"{at} runs {rel}, which a builder may write; add it to permissions.protected_paths")
    return out


def _claude_version(cfg: dict) -> list[str]:
    words = argv(cfg["builder"]["command"])
    program = procs.find_program(words[0])
    if Path(words[0]).stem != "claude" or not program:
        return []
    try:
        text = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ["`claude --version` gives no answer"]
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not m:
        return ["`claude --version` shows no version; check that Claude Code is installed and works"]
    if tuple(map(int, m.groups())) < MIN_CLAUDE:
        return [f"Claude Code {m.group(0)} is too old: {'.'.join(map(str, MIN_CLAUDE))} or later is needed, because in an "
                "older version a policy check that breaks lets the call through"]
    return []


def _order_by_accident(cfg: dict, items: list) -> list[str]:
    ordered = {str(r).split("/")[-1] for r in cfg["roadmap"].get("order") or []}
    out = []
    for kind in dict.fromkeys(i.kind for i in items):
        free = [i for i in items if i.kind == kind and i.name not in ordered and not i.depends_on
                and not any(i.id in o.depends_on for o in items)]
        if len(free) > 1 and kind in ("openspec", "speckit"):
            out.append(f"{len(free)} {kind} items have neither an order nor dependencies, so they are taken "
                       "alphabetically; set roadmap.order when the order matters")
    return out


def decisions_file(cfg: dict, name: str) -> str:
    """One file per item by default: items that add to the same one conflict when they are merged."""
    return cfg["decisions_file"].replace("{name}", name)


def branch_name(cfg: dict, item) -> str:
    return cfg["workspace"]["branch"].replace("{name}", item.name).replace("{kind}", item.kind)
