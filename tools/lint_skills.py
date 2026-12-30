#!/usr/bin/env python3
"""Check every tracked skill against the mechanical rules in AGENTS.md.

    python3 tools/lint_skills.py                    # fail on new or worsened violations
    python3 tools/lint_skills.py --write-baseline   # accept today's violations as the baseline

A skill is a top-level folder with a tracked SKILL.md, outside obsolete/. Untracked
folders are skipped, so work in progress never blocks a push.

Each violation has a key and a measure (lines, characters or 1). The baseline in
tools/lint_skills_baseline.json lists accepted violations; one fails when its key is
new or its measure grew. Fixing one lets the baseline shrink: rerun --write-baseline.

The checks cover form only (AGENTS.md rule 6). Whether a description is clear or a
section earns its place stays with the reviewer.
Exit codes: 0 pass, 1 violations, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MAX_SKILL_LINES = 500
MAX_SCRIPT_LINES = 1000
MAX_ASSET_LINES = 300
MAX_BINARY_BYTES = 100_000
MAX_DESCRIPTION = 1024
MAX_NAME = 64
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
RESERVED = ("anthropic", "claude")
PACKAGE_MARKERS = {"__init__.py", "package.json", "pyproject.toml", "setup.py", "setup.cfg",
                   "Cargo.toml", "CMakeLists.txt", "go.mod", "pom.xml", "build.gradle"}
PACKAGE_SUFFIXES = (".csproj", ".sln")
ARCHIVE_SUFFIXES = (".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".whl", ".jar")
SKIP_DIRS = {"__pycache__", "node_modules", ".pytest_cache"}
VENDOR_DIRS = {"node_modules", ".venv", "venv", "site-packages", "vendor", "third_party"}
CODE_SUFFIXES = (".py", ".mjs", ".cjs", ".js", ".ts", ".sh", ".ps1", ".rb", ".go", ".rs", ".lua",
                 ".java", ".cs", ".c", ".cpp", ".h", ".hpp", ".wgsl", ".hlsl", ".glsl")
TEST_RE = re.compile(r"(^test_.*|.*_test\.[^.]+|.*\.test\.[^.]+|.*\.spec\.[^.]+|.*selftest.*)$")
HELP_RE = re.compile(r"argparse|--help")
PY_IMPORT_RE = re.compile(r"^[ \t]*(?:from[ \t]+(\w+)[ \t]+import\b|import[ \t]+([^#\n]+))", re.M)
PY_MAIN_RE = re.compile(r"^if[ \t]+__name__[ \t]*==", re.M)
JS_IMPORT_RE = re.compile(r"""^[ \t]*(?:import|export)\b[^'"\n]*['"]\./([^'"\n]+)['"]""", re.M)
VAGUE_RE = re.compile(
    r"\bbest[- ]practices?\b|\b(?:where|when|as|if) appropriate\b|\bas (?:needed|necessary)\b"
    r"|\bproperly\b|\bhigh[- ]quality\b|\betc\.|\band so on\b", re.I)
# SHALL is left out: OpenSpec requirements use it as spec vocabulary, not as emphasis.
SHOUT_RE = re.compile(r"\b(?:MUST|NEVER|ALWAYS|CRITICAL|IMPORTANT|REQUIRED)\b")
INSTALL_PREFIX = "npx skills add github:alexanderpino/skills/"
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Violation:
    rule: str
    key: str
    measure: int
    message: str


class FrontmatterError(ValueError):
    pass


# --- frontmatter -----------------------------------------------------------------

def parse_frontmatter(text: str) -> dict[str, str]:
    """Read the top-level scalar keys of a YAML frontmatter block.

    Supports plain, quoted, folded (>, >-) and literal (|, |-) values and skips nested
    maps. Anything else raises FrontmatterError: an unreadable header fails closed.
    """
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise FrontmatterError("SKILL.md does not start with a '---' frontmatter block")
    end = text.find("\n---", 3)
    if end == -1:
        raise FrontmatterError("frontmatter block is not closed with '---'")
    lines = text[4:end + 1].split("\n")
    out: dict[str, str] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+):(?:\s+(.*))?$", line)
        if not m:
            raise FrontmatterError(f"cannot read frontmatter line: {line!r}")
        key, raw = m.group(1), (m.group(2) or "").rstrip()
        block = []
        j = i + 1
        while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
            block.append(lines[j])
            j += 1
        while block and not block[-1].strip():
            block.pop()
        cont = [b.strip() for b in block]
        if raw in (">", ">-", ">+"):
            out[key] = " ".join(c for c in cont if c)
        elif raw in ("|", "|-", "|+"):
            out[key] = "\n".join(cont)
        elif raw == "":
            out[key] = ""  # nested map or empty value
        elif raw[0] in "\"'":
            q = raw[0]
            joined = " ".join([raw] + [c for c in cont if c])
            if not joined.endswith(q) or len(joined) < 2:
                raise FrontmatterError(f"unclosed quote in '{key}'")
            val = joined[1:-1]
            out[key] = val.replace('\\"', '"') if q == '"' else val.replace("''", "'")
        else:
            out[key] = " ".join([raw] + [c for c in cont if c])
        i = j
    return out


def name_problems(name: str, folder: str) -> list[str]:
    problems = []
    if not NAME_RE.match(name):
        problems.append("use lowercase letters, digits and single inner hyphens")
    if len(name) > MAX_NAME:
        problems.append(f"at most {MAX_NAME} characters")
    if name != folder:
        problems.append(f"must equal the folder name '{folder}'")
    if any(r in name for r in RESERVED):
        problems.append("must not contain 'anthropic' or 'claude'")
    return problems


# --- helpers -----------------------------------------------------------------------

def _files(d: Path):
    if not d.is_dir():
        return
    for p in sorted(d.rglob("*")):
        if p.is_file() and not SKIP_DIRS.intersection(p.parts):
            yield p


def _text_lines(p: Path) -> int | None:
    try:
        return len(p.read_text(encoding="utf-8").splitlines())
    except (UnicodeDecodeError, ValueError):
        return None


def _modules(scripts: list[Path]) -> set[Path]:
    """Scripts that a sibling script imports; only a program's entry point needs --help.

    A Python module with a __main__ block is run directly too, so it is an entry point.
    When every script is imported by another there is no entry point, so none is exempt.
    """
    found = set()
    for p in scripts:
        text = p.read_text(encoding="utf-8", errors="ignore")
        names = set(JS_IMPORT_RE.findall(text)) if p.suffix in (".mjs", ".js") else set()
        if p.suffix == ".py":
            for source, plain in PY_IMPORT_RE.findall(text):
                names |= {f"{part.split()[0]}.py" for part in (source or plain).split(",")
                          if part.strip()}
        found |= {q for q in scripts if q != p and q.parent == p.parent and q.name in names}
    found = {p for p in found
             if not PY_MAIN_RE.search(p.read_text(encoding="utf-8", errors="ignore"))}
    return found if len(found) < len(scripts) else set()


def _is_test(p: Path) -> bool:
    return bool(TEST_RE.match(p.name)) or "tests" in p.parts or "test" in p.parts


def _links(text: str):
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for target in LINK_RE.findall(re.sub(r"`[^`]*`", "", line)):
            yield target


def _prose(text: str) -> str:
    """Text outside code fences and inline code: what the agent reads as instruction."""
    out, in_fence = [], False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(re.sub(r"`[^`]*`", "", line))
    return "\n".join(out)


def _mentions(body: str, name: str) -> bool:
    # A route names the skill as a skill: in backticks, in bold, or as a folder path.
    # A bare word is prose ("a fan-out runner"), and obsolete/<name> is provenance.
    n = re.escape(name)
    forms = (rf"`{n}`", rf"\*\*{n}\*\*", rf"`{n}[\s:/]", rf"\.\./{n}/",
             rf"(?<![\w/-]){n}/(?:SKILL\.md|references|scripts|assets|evals|agents|commands)\b")
    return any(re.search(f, body) for f in forms)


def _body(text: str) -> str:
    """SKILL.md without its frontmatter."""
    t = text.replace("\r\n", "\n")
    if t.startswith("---\n"):
        end = t.find("\n---", 3)
        if end != -1:
            return t[end + 4:]
    return t


def _local_target(target: str) -> str | None:
    if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith(("#", "/")):
        return None
    if any(c in target for c in "<>{}$*"):
        return None
    return target.split("#")[0].split("?")[0] or None


# --- checks ------------------------------------------------------------------------

def lint_skill(skill: Path, root: Path, live: set[str], retired: set[str]) -> list[Violation]:
    folder = skill.name
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    out: list[Violation] = []
    skill_md = skill / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")

    try:
        fm = parse_frontmatter(text)
    except FrontmatterError as e:
        out.append(Violation("frontmatter", f"frontmatter:{folder}", 1, str(e)))
        fm = None
    if fm is not None:
        probs = name_problems(fm.get("name", ""), folder)
        if probs:
            out.append(Violation("name", f"name:{folder}", 1,
                                 f"name '{fm.get('name', '')}': " + "; ".join(probs)))
        desc = fm.get("description", "")
        if not desc or len(desc) > MAX_DESCRIPTION:
            out.append(Violation("description", f"description:{folder}", len(desc) or 1,
                                 f"{folder}: description is {len(desc)} characters (1 to {MAX_DESCRIPTION})"))
        if fm.get("disable-model-invocation", "").strip().lower() == "true":
            yaml = skill / "agents" / "openai.yaml"
            yaml_text = yaml.read_text(encoding="utf-8") if yaml.is_file() else ""
            missing = []
            if not re.search(r"user[- ]invoked", desc, re.I):
                missing.append("a description that says it is user-invoked only")
            if not re.search(r"allow_implicit_invocation:\s*false", yaml_text):
                missing.append("agents/openai.yaml with policy.allow_implicit_invocation: false")
            if missing:
                out.append(Violation("user-invoked", f"user-invoked:{folder}", len(missing),
                                     f"{folder} is user-invoked but lacks " + " and ".join(missing)))

    n = len(text.splitlines())
    if n > MAX_SKILL_LINES:
        out.append(Violation("skill-size", f"skill-size:{folder}/SKILL.md", n,
                             f"{folder}/SKILL.md has {n} lines (at most {MAX_SKILL_LINES})"))

    prose = _prose(_body(text))
    vague = len(VAGUE_RE.findall(prose)) + len(SHOUT_RE.findall(prose))
    if vague:
        out.append(Violation("wording", f"wording:{folder}/SKILL.md", vague,
                             f"{folder}/SKILL.md has {vague} vague phrase(s) or all-caps "
                             "command(s); name the action and its check (AGENTS.md rule 9)"))

    docs = [skill_md] + sorted((skill / "references").glob("*.md"))
    for doc in docs:
        body = doc.read_text(encoding="utf-8")
        for target in _links(body):
            local = _local_target(target)
            if local and not (doc.parent / local).exists():
                out.append(Violation("link", f"link:{rel(doc)}:{local}", 1,
                                     f"{rel(doc)} links to missing {local}"))
        for name in sorted(retired - live):
            if _mentions(body, name):
                out.append(Violation("route", f"route:{rel(doc)}:{name}", 1,
                                     f"{rel(doc)} routes to retired skill '{name}'"))

    vendored = sorted({rel(d) for d in skill.rglob("*")
                       if d.is_dir() and d.name in VENDOR_DIRS})
    for d in vendored:
        if not any(d.startswith(v + "/") for v in vendored):
            out.append(Violation("vendored", f"vendored:{d}", 1,
                                 f"{d} vendors dependencies; pin them inline or make a tool"))

    stray = 0
    for p in _files(skill):
        parts = p.relative_to(skill).parts
        if p.name in PACKAGE_MARKERS or p.name.endswith(PACKAGE_SUFFIXES):
            out.append(Violation("package", f"package:{rel(p)}", 1,
                                 f"{rel(p)} makes a package; ship plain files in scripts/"))
        if (p.name.endswith(CODE_SUFFIXES) and parts[0] not in ("scripts", "assets")
                and not _is_test(p)):
            stray += 1
        if p.name.lower().endswith(ARCHIVE_SUFFIXES):
            out.append(Violation("archive", f"archive:{rel(p)}", 1,
                                 f"{rel(p)} is an archive; ship plain files"))

    if stray:
        out.append(Violation("code-location", f"code-location:{folder}", stray,
                             f"{folder} has {stray} code file(s) outside scripts/; "
                             "a skill bundles tools in scripts/, not a framework"))

    scripts = [p for p in _files(skill / "scripts") if not _is_test(p)]
    modules = _modules(scripts)
    no_help = [p for p in scripts if p.name.endswith(CODE_SUFFIXES) and p.name not in PACKAGE_MARKERS
               and p not in modules
               and not HELP_RE.search(p.read_text(encoding="utf-8", errors="ignore"))]
    if no_help:
        out.append(Violation("help", f"help:{folder}", len(no_help),
                             f"{folder}/scripts: {len(no_help)} script(s) without --help, e.g. "
                             f"{rel(no_help[0])}"))
    for p in scripts:
        lines = _text_lines(p)
        if lines is not None and lines > MAX_SCRIPT_LINES:
            out.append(Violation("script-size", f"script-size:{rel(p)}", lines,
                                 f"{rel(p)} has {lines} lines (at most {MAX_SCRIPT_LINES})"))
    if scripts:
        has_test = any(_is_test(p) for p in _files(skill))
        selftest = any("--selftest" in (p.read_text(encoding="utf-8", errors="ignore"))
                       for p in scripts)
        if not (has_test or selftest):
            out.append(Violation("tests", f"tests:{folder}", 1,
                                 f"{folder}/scripts has no test and no --selftest"))

    for p in _files(skill / "assets"):
        if p.name.lower().endswith(ARCHIVE_SUFFIXES):
            continue
        lines = _text_lines(p)
        if lines is None:
            size = p.stat().st_size
            if size > MAX_BINARY_BYTES:
                out.append(Violation("asset-bytes", f"asset-bytes:{rel(p)}", size,
                                     f"{rel(p)} is {size} bytes (at most {MAX_BINARY_BYTES})"))
        elif lines > MAX_ASSET_LINES:
            out.append(Violation("asset-size", f"asset-size:{rel(p)}", lines,
                                 f"{rel(p)} has {lines} lines (at most {MAX_ASSET_LINES})"))

    evals = sorted((skill / "evals").glob("*.json"))
    if not evals:
        out.append(Violation("evals", f"evals:{folder}", 1, f"{folder} has no evals/*.json"))
    for e in evals:
        try:
            json.loads(e.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as err:
            out.append(Violation("evals-json", f"evals-json:{rel(e)}", 1,
                                 f"{rel(e)} does not parse: {err}"))
    return out


def readme_violations(readme: str, skills: list[str]) -> list[Violation]:
    """Each live skill needs a table row, an install line and a layout entry in README.md."""
    out = []
    for name in skills:
        missing = []
        if f"[`{name}`]({name}/)" not in readme:
            missing.append("table row")
        if not re.search(rf"^{re.escape(INSTALL_PREFIX + name)}\s*$", readme, re.M):
            missing.append("install line")
        if not re.search(rf"^[│ ]*[├└]── {re.escape(name)}/", readme, re.M):
            missing.append("layout entry")
        if missing:
            out.append(Violation("readme", f"readme:{name}", len(missing),
                                 f"README.md lacks the {', '.join(missing)} for {name}"))
    return out


# --- discovery and baseline --------------------------------------------------------

def _tracked(root: Path, pattern: str) -> list[str] | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "--", pattern],
                           capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return r.stdout.splitlines()


def discover(root: Path) -> list[str]:
    files = _tracked(root, "*/SKILL.md")
    if files is None:
        files = [p.relative_to(root).as_posix() for p in root.glob("*/SKILL.md")]
    return sorted({f.split("/")[0] for f in files if f.count("/") == 1 and not f.startswith("obsolete/")})


def retired_names(root: Path) -> set[str]:
    files = _tracked(root, "obsolete/*/SKILL.md")
    if files is None:
        files = [p.relative_to(root).as_posix() for p in root.glob("obsolete/*/SKILL.md")]
    return {f.split("/")[1] for f in files if f.count("/") == 2}


def compare(violations: list[Violation], baseline: dict[str, int]):
    fails = [v for v in violations if v.key not in baseline or v.measure > baseline[v.key]]
    keys = {v.key for v in violations}
    fixed = sorted(k for k in baseline if k not in keys)
    return fails, fixed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--baseline", help="default: <root>/tools/lint_skills_baseline.json")
    ap.add_argument("--write-baseline", action="store_true",
                    help="record today's violations as accepted (review the diff)")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    base_path = Path(args.baseline) if args.baseline else root / "tools" / "lint_skills_baseline.json"

    skills = discover(root)
    live, retired = set(skills), retired_names(root)
    violations = [v for s in skills for v in lint_skill(root / s, root, live, retired)]
    readme = root / "README.md"
    violations += readme_violations(
        readme.read_text(encoding="utf-8") if readme.is_file() else "", skills)

    if args.write_baseline:
        base_path.parent.mkdir(parents=True, exist_ok=True)
        data = {v.key: v.measure for v in sorted(violations, key=lambda v: v.key)}
        base_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"baseline: {len(data)} accepted violation(s) written to {base_path}")
        return 0

    baseline = json.loads(base_path.read_text(encoding="utf-8")) if base_path.exists() else {}
    fails, fixed = compare(violations, baseline)
    for v in fails:
        was = baseline.get(v.key)
        print(f"FAIL {v.message}" + (f" (baseline {was})" if was is not None else ""))
    if fixed:
        print(f"note: {len(fixed)} baselined violation(s) are fixed; run --write-baseline to shrink it")
    if fails:
        print(f"{len(fails)} new or worsened violation(s) in {len(skills)} skill(s); see AGENTS.md")
        return 1
    print(f"ok: {len(skills)} skill(s), {len(violations)} baselined violation(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
