#!/usr/bin/env python3
"""Layering and platform-isolation linter (stdlib only, Python >= 3.9).

Rules
  platform_ifdef_leak  A preprocessor conditional (#if/#ifdef/#ifndef/#elif) outside engine/platform/
                       tests an OS/compiler/architecture macro (_WIN32, __APPLE__, __linux__,
                       __ANDROID__, _MSC_VER, __clang__, __GNUC__, __x86_64__, __aarch64__, ...) or an
                       ENGINE_PAL_* macro. Platform differences belong behind engine_pal.
  upward_include       A file in module M includes <engine/N/...> where rank(N) > rank(M).
                       Ranks: platform 0, core 1, input/renderer/audio/xr 2, ecs/sim 3, game 4.
                       Extra modules: add {"module_ranks": {"jobs": 1}} to .engine/layering.json
                       (or pass --ranks FILE). Unknown modules are listed, never guessed.

Usage
  layering_lint.py [--root DIR] [--json] [--baseline FILE] [--ranks FILE]
  layering_lint.py --selftest
Ratchet mode (--baseline): the baseline JSON holds platform_ifdef_leaks / layering_violations
(top level, or under brownfield.baseline as in .engine/profile.json); counts may only go down.
Exit codes: 0 clean (or within baseline), 1 violations (or above baseline), 2 usage error.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

DEFAULT_RANKS = {
    "platform": 0,
    "core": 1,
    "input": 2,
    "renderer": 2,
    "audio": 2,
    "xr": 2,
    "ecs": 3,
    "sim": 3,
    "game": 4,
}

PLATFORM_MACROS = (
    "_WIN32", "_WIN64", "__APPLE__", "__MACH__", "__linux__", "__ANDROID__", "__EMSCRIPTEN__",
    "__FreeBSD__", "__unix__", "_MSC_VER", "__clang__", "__GNUC__", "__INTEL_COMPILER",
    "__x86_64__", "__i386__", "__aarch64__", "__arm__", "_M_X64", "_M_IX86", "_M_ARM64",
    "TARGET_OS_IPHONE", "TARGET_OS_OSX",
)
CONDITIONAL_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|elifdef|elifndef)\b(.*)$")
MACRO_RE = re.compile(r"\b(" + "|".join(re.escape(m) for m in PLATFORM_MACROS) + r"|ENGINE_PAL_[A-Z0-9_]+)\b")
INCLUDE_RE = re.compile(r'^\s*#\s*include\s*[<"]engine/([A-Za-z0-9_]+)/')
SOURCE_SUFFIXES = {".h", ".hh", ".hpp", ".hxx", ".inl", ".c", ".cc", ".cpp", ".cxx", ".ixx", ".cppm"}
SCAN_DIRS = ("engine", "game")


def module_of(rel: Path) -> str | None:
    parts = rel.parts
    if len(parts) >= 2 and parts[0] == "engine":
        return parts[1]
    if parts and parts[0] == "game":
        return "game"
    return None


def strip_line_comment(line: str) -> str:
    idx = line.find("//")
    return line if idx < 0 else line[:idx]


def load_ranks(root: Path, ranks_file: str | None) -> dict[str, int]:
    ranks = dict(DEFAULT_RANKS)
    candidates = [Path(ranks_file)] if ranks_file else [root / ".engine" / "layering.json"]
    for c in candidates:
        if c.is_file():
            data = json.loads(c.read_text(encoding="utf-8"))
            extra = data.get("module_ranks", {})
            for k, v in extra.items():
                if not isinstance(v, int) or v < 0:
                    raise ValueError(f"{c}: rank for {k!r} must be a non-negative integer")
                ranks[k] = v
        elif ranks_file:
            raise FileNotFoundError(f"--ranks file not found: {c}")
    return ranks


def scan(root: Path, ranks: dict[str, int]) -> dict:
    violations = []
    unknown: set[str] = set()
    files = 0
    for top in SCAN_DIRS:
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
                continue
            rel = path.relative_to(root)
            if "build" in rel.parts:
                continue
            files += 1
            module = module_of(rel)
            in_platform = module == "platform"
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as exc:
                violations.append({"file": rel.as_posix(), "line": 0, "rule": "unreadable", "message": str(exc)})
                continue
            in_block_comment = False
            for no, raw in enumerate(lines, start=1):
                line = raw
                if in_block_comment:
                    end = line.find("*/")
                    if end < 0:
                        continue
                    line = line[end + 2:]
                    in_block_comment = False
                start = line.find("/*")
                if start >= 0 and line.find("*/", start) < 0:
                    in_block_comment = True
                    line = line[:start]
                line = strip_line_comment(line)
                cond = CONDITIONAL_RE.match(line)
                if cond and not in_platform:
                    m = MACRO_RE.search(cond.group(2))
                    if m:
                        violations.append({
                            "file": rel.as_posix(), "line": no, "rule": "platform_ifdef_leak",
                            "message": f"platform macro {m.group(1)} tested outside engine/platform/; "
                                       f"use engine::pal constants (kOs/kArch/kCompiler) or add a pal function",
                        })
                inc = INCLUDE_RE.match(line)
                if inc and module is not None:
                    target = inc.group(1)
                    if target not in ranks:
                        unknown.add(target)
                        continue
                    if module not in ranks:
                        unknown.add(module)
                        continue
                    if ranks[target] > ranks[module]:
                        violations.append({
                            "file": rel.as_posix(), "line": no, "rule": "upward_include",
                            "message": f"module {module} (rank {ranks[module]}) includes engine/{target} "
                                       f"(rank {ranks[target]}); invert the dependency with an interface in the lower layer",
                        })
    leaks = sum(1 for v in violations if v["rule"] == "platform_ifdef_leak")
    upward = sum(1 for v in violations if v["rule"] == "upward_include")
    return {
        "root": str(root),
        "files_scanned": files,
        "platform_ifdef_leaks": leaks,
        "layering_violations": upward,
        "unknown_modules": sorted(unknown),
        "violations": violations,
    }


def read_baseline(path: Path) -> dict[str, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "brownfield" in data and isinstance(data["brownfield"], dict):
        data = data["brownfield"].get("baseline", {})
    elif "baseline" in data and isinstance(data["baseline"], dict):
        data = data["baseline"]
    return {k: int(data.get(k, 0)) for k in ("platform_ifdef_leaks", "layering_violations")}


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Engine layering / platform-isolation linter")
    ap.add_argument("--root", default=".", help="repository root (default: current directory)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--baseline", help="ratchet: fail only when counts exceed this baseline JSON")
    ap.add_argument("--ranks", help="JSON file with {\"module_ranks\": {...}} overrides")
    ap.add_argument("--selftest", action="store_true", help="run the built-in self test")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"layering_lint: root {root} is not a directory", file=sys.stderr)
        return 2
    try:
        ranks = load_ranks(root, args.ranks)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"layering_lint: {exc}", file=sys.stderr)
        return 2
    report = scan(root, ranks)
    status = 1 if report["violations"] else 0
    if args.baseline:
        try:
            base = read_baseline(Path(args.baseline))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"layering_lint: bad baseline: {exc}", file=sys.stderr)
            return 2
        report["baseline"] = base
        over = {k: report[k] for k in base if report[k] > base[k]}
        report["above_baseline"] = over
        status = 1 if over else 0
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for v in report["violations"]:
            print(f"{v['file']}:{v['line']}: {v['rule']}: {v['message']}")
        print(f"layering_lint: {report['files_scanned']} files, {report['platform_ifdef_leaks']} platform leak(s), "
              f"{report['layering_violations']} upward include(s)")
        if report["unknown_modules"]:
            print("layering_lint: modules without a rank (add to .engine/layering.json): "
                  + ", ".join(report["unknown_modules"]))
    return status


def selftest() -> int:
    failures = []

    def expect(cond: bool, what: str) -> None:
        if not cond:
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = {
            "engine/platform/src/ok.cpp": "#if defined(_WIN32)\n#endif\n",
            "engine/core/src/leak.cpp": "#ifdef _MSC_VER\n#endif\n#if ENGINE_PAL_OS_WINDOWS\n#endif\n",
            "engine/core/src/comment.cpp": "// #ifdef _WIN32 in a comment is fine\n/* #if __linux__\n */\n",
            "engine/core/src/up.cpp": "#include <engine/renderer/renderer.h>\n#include <engine/platform/file.h>\n",
            "engine/ecs/src/ok.cpp": "#include <engine/renderer/renderer.h>\n#include \"engine/core/result.h\"\n",
            "engine/sim/src/up.cpp": "#include <engine/game/x.h>\n",
            "engine/jobs/src/x.cpp": "#include <engine/core/result.h>\n",
            "game/src/main.cpp": "#include <engine/sim/extraction.h>\n#if defined(__clang__) || defined(__GNUC__)\n#endif\n",
            "tools/x.cpp": "#ifdef _WIN32\n#endif\n",
        }
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        report = scan(root, dict(DEFAULT_RANKS))
        expect(report["platform_ifdef_leaks"] == 3, f"expected 3 leaks, got {report['platform_ifdef_leaks']}")
        expect(report["layering_violations"] == 2, f"expected 2 upward includes, got {report['layering_violations']}")
        expect(report["unknown_modules"] == ["jobs"], f"unknown modules: {report['unknown_modules']}")
        (root / ".engine").mkdir()
        (root / ".engine" / "layering.json").write_text('{"module_ranks": {"jobs": 1}}', encoding="utf-8")
        expect(scan(root, load_ranks(root, None))["unknown_modules"] == [], "ranks override not applied")
        base = root / "baseline.json"
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            base.write_text(json.dumps({"brownfield": {"baseline": {"platform_ifdef_leaks": 3, "layering_violations": 2}}}))
            expect(run(["--root", str(root), "--baseline", str(base), "--json"]) == 0, "baseline equal must pass")
            base.write_text(json.dumps({"platform_ifdef_leaks": 2, "layering_violations": 2}))
            expect(run(["--root", str(root), "--baseline", str(base), "--json"]) == 1, "above baseline must fail")
            expect(run(["--root", str(root), "--json"]) == 1, "violations without baseline must fail")
            expect(run(["--root", str(root / "missing")]) == 2, "missing root must be a usage error")
    if failures:
        for f in failures:
            print(f"SELFTEST FAIL: {f}", file=sys.stderr)
        return 1
    print("layering_lint selftest: ok")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
