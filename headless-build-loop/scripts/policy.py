"""What a builder may do. One declarative policy, applied to every tool call by the hook."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
# Config/.ENV and config/.env are one file there, so they have to be one name to the policy.
CASELESS = sys.platform in ("win32", "darwin")
GATE_SERVER = "loopgate"
ALLOW, DENY, UNKNOWN = "allow", "deny", "unknown"

WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
               "NotebookEdit": "notebook_path"}
READ_TOOLS = {"Read": "file_path", "Glob": "path", "Grep": "path", "LS": "path"}
# They change nothing outside the session.
FREE_TOOLS = {"ToolSearch", "TodoWrite", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList"}

READERS = {"ls", "cat", "head", "tail", "grep", "rg", "find", "wc"}
GIT_READERS = {"status", "diff", "log", "show"}
OPERATORS = set(";&|<>()`\n\r")
EXPANDS = set("~$*?[{")
# Options that write a file or start a program. Git accepts any unique beginning of a name.
UNSAFE_OPTIONS = {"git": ("--ou", "--ext", "--textc"), "rg": ("--pre", "--hostname-bin"),
                  "find": ("-exec", "-ok", "-delete", "-fprint", "-fls")}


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


def _real(path: str, cwd: Path) -> Path:
    if WINDOWS:  # Git Bash writes C:\x as /c/x
        path = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:/", path)
    raw = Path(path)
    return Path(os.path.realpath(raw if raw.is_absolute() else cwd / raw))


def rel_in_project(project: Path, p: str | None, cwd: Path | None = None) -> str | None:
    """Project-relative posix path, or None when it escapes the project."""
    try:
        rel = _real(p or ".", cwd or project).relative_to(os.path.realpath(project)).as_posix()
    except ValueError:
        return None
    return None if WINDOWS and ":" in rel else rel  # `.env::$DATA` is another name for `.env`


def words(cmd: str) -> tuple[list[str], str | None]:
    """The words of a simple shell command, and why it is not one: an operator or an expansion."""
    out, cur, quote, i = [], None, None, 0
    while i < len(cmd):
        c = cmd[i]
        if quote == "'":
            if c == "'":
                quote = None
            else:
                cur += c
        elif quote == '"':
            if c == '"':
                quote = None
            elif c in "$`":
                return out, f"`{c}` is expanded by the shell; use single quotes"
            elif c == "\\" and cmd[i + 1:i + 2] in ('"', "\\", "$", "`"):
                i += 1
                cur += cmd[i]
            else:
                cur += c
        elif c in "'\"":
            quote, cur = c, cur or ""
        elif c in " \t":
            if cur is not None:
                out.append(cur)
            cur = None
        elif c in OPERATORS:
            return out, "it holds a pipe, redirect or other shell operator"
        elif c in EXPANDS and not (c == "~" and cur and cur[-1] not in ":="):  # HEAD~1 stays as it is
            return out, f"`{c}` is expanded by the shell; quote it, or use the Glob or Grep tool"
        elif c == "\\":
            i += 1
            cur = (cur or "") + cmd[i:i + 1]
        else:
            cur = (cur or "") + c
        i += 1
    if quote:
        return out, "a quote is not closed"
    return out + ([cur] if cur is not None else []), None


class Policy:
    """decide() -> (ALLOW | DENY | UNKNOWN, reason). UNKNOWN is refused too, but the person hears of it."""

    def __init__(self, root: Path, perms: dict):
        self.root = Path(root)
        self.write = list(perms.get("write_paths") or [])
        self.read_deny = list(perms.get("deny_paths") or [])
        self.protected = list(perms.get("protected_paths") or [])
        self.read_roots = list(perms.get("read_roots") or [])
        cmds = perms.get("commands") or {}
        self.cmd_allow = list(cmds.get("allow") or [])
        self.cmd_deny = list(cmds.get("deny") or [])
        self.tools = set(perms.get("allow_tools") or [])
        self.web = bool(perms.get("web"))

    def to_json(self) -> dict:
        return {"root": str(self.root), "write_paths": self.write, "deny_paths": self.read_deny,
                "protected_paths": self.protected, "read_roots": self.read_roots,
                "commands": {"allow": self.cmd_allow, "deny": self.cmd_deny},
                "allow_tools": sorted(self.tools), "web": self.web}

    @classmethod
    def load(cls, path: Path) -> "Policy":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(Path(data["root"]), data)

    def decide(self, tool: str, inp: dict, cwd: Path | None = None) -> tuple[str, str]:
        inp, cwd = inp or {}, cwd or self.root
        if tool.startswith(f"mcp__{GATE_SERVER}__"):
            return ALLOW, "loop gate tool"
        if tool in WRITE_TOOLS:
            rel = rel_in_project(self.root, inp.get(WRITE_TOOLS[tool]), cwd)
            if rel is None:
                return DENY, "path is outside the project"
            if glob_match(rel, self.read_deny + self.protected):
                return DENY, f"{rel} is protected (deny_paths/protected_paths)"
            if glob_match(rel, self.write):
                return ALLOW, f"{rel} matches write_paths"
            return DENY, f"{rel} is not in write_paths"
        if tool in READ_TOOLS:
            names = [inp.get(READ_TOOLS[tool])]
            pattern = str(inp.get("pattern" if tool == "Glob" else "glob") or "")
            if pattern and (".." in pattern or Path(pattern).is_absolute() or pattern[0] in "/~"):
                return DENY, "the pattern leaves the project"
            if pattern:
                names.append(str(cwd / (inp.get("path") or "") / pattern.replace("*", "_").replace("?", "_")))
            for name in names:
                reason = self._unreadable(name, cwd)
                if reason:
                    return DENY, reason
            return ALLOW, "read inside project"
        if tool == "Bash":
            return self._bash(str(inp.get("command", "")).strip(), cwd)
        if tool in {"WebFetch", "WebSearch"}:
            return (ALLOW, "web enabled") if self.web else (DENY, "web access is off (permissions.web)")
        if tool in FREE_TOOLS or tool in self.tools:
            return ALLOW, "allow_tools"
        return UNKNOWN, f"tool {tool} is not covered by the policy"

    def _unreadable(self, name: str | None, cwd: Path) -> str | None:
        rel = rel_in_project(self.root, name, cwd)
        if rel is None:
            real = _real(name or ".", cwd)
            if any(real.is_relative_to(os.path.realpath(r)) for r in self.read_roots):
                return None
            return f"{name} is outside the project"
        return f"{rel} is in deny_paths" if glob_match(rel, self.read_deny) else None

    def _bash(self, cmd: str, cwd: Path) -> tuple[str, str]:
        if not cmd:
            return DENY, "empty command"
        parts, problem = words(cmd)
        plain = " ".join(parts)
        for pat in self.cmd_deny:
            if fnmatch.fnmatchcase(cmd, pat) or fnmatch.fnmatchcase(plain, pat):
                return DENY, f"matches deny pattern {pat!r}"
        if cmd in self.cmd_allow:  # exactly as the person wrote it, whatever it holds
            return ALLOW, "listed literally"
        if parts and parts[0] in READERS | {"git"}:
            verdict = self._reader(parts, problem, cwd)
            if verdict:
                return verdict
        if _compound(cmd):
            return DENY, ("compound command, pipe or redirect - only allowed when listed "
                          "literally in permissions.commands.allow")
        for pat in self.cmd_allow:
            if fnmatch.fnmatchcase(cmd, pat):
                return ALLOW, f"matches allow pattern {pat!r}"
        return UNKNOWN, "command is not in permissions.commands.allow"

    def _reader(self, parts: list[str], problem: str | None, cwd: Path) -> tuple[str, str] | None:
        """Judge a command that only reads; None for a git command that does more."""
        tool, args = parts[0], parts[1:]
        if tool == "git":
            while args and args[0] in ("--no-pager", "-P"):
                args = args[1:]
            if args and args[0].startswith("-"):
                return DENY, f"git option {args[0]} before the subcommand"
            if not args or args[0] not in GIT_READERS:
                return None
            args = args[1:]
        if problem:
            return DENY, problem
        for a in args:
            if a.startswith(UNSAFE_OPTIONS.get(tool, ("\0",))):
                return DENY, f"{tool} option {a.split('=')[0]} writes a file or starts a program"
        for name in _paths(tool, args):
            reason = self._unreadable(name, cwd)
            if reason:
                return DENY, reason
        return ALLOW, "only reads inside the project"


def _paths(tool: str, args: list[str]) -> list[str]:
    """Every word that may name a file. Judging a word too many only refuses; one too few leaks."""
    skip_pattern = tool in ("grep", "rg") and not any(
        a.startswith(("--reg", "--fi")) or re.match(r"-[A-Za-z0-9]*[ef]", a) for a in args)
    out = []
    for before, a in zip([""] + args, args):
        if skip_pattern and a.isdigit() and re.fullmatch(r"-[A-Za-z]*[ABCm]", before):
            continue  # the number of lines; the pattern is still to come
        if a.startswith("-") and a != "-":
            if "=" in a:
                out.append(a.split("=", 1)[1])
            elif not a.startswith("--") and (("/" in a) or ("\\" in a) or ".." in a):
                out.append(a[2:])  # -f/etc/passwd
        elif skip_pattern:
            skip_pattern = False
        else:
            # HEAD:path, :(glob)path and -L 1,3:path
            out.append(re.split(r"[:)]", a)[-1] if tool == "git" and ":" in a else a)
    return [p for p in out if p]


def _compound(cmd: str) -> bool:
    return bool(re.search(r"[;&|<>`\n]|\$\(", cmd))


def read_rules_for_cli(perms: dict) -> list[str]:
    """deny_paths as rules of Claude Code itself: a second net under the hook, also for its searches."""
    return [f"Read({pat})" if pat.startswith(("/", "./", "**")) else f"Read(./{pat})"
            for pat in perms.get("deny_paths") or []]


def hook_settings(command: list[str], timeout_s: int = 60) -> dict:
    """Settings for `claude --settings`. A hook that crashes or hangs blocks the call."""
    return {"disableAllHooks": False, "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": " ".join(f'"{c}"' for c in command).replace("\\", "/"),
         "timeout": timeout_s, "onFailure": "block"}]}]}}
