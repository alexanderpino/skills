#!/usr/bin/env python3
"""validate_skills.py — mechanical guard for the engine-architect + engine-builder skills.

Stdlib only. Every check prints PASS/FAIL with evidence; the exit code is the number of failed
checks (capped at 1), so CI can gate on it.

    python3 validate_skills.py            # static checks + CLI --help + unittest suites + template compiles
    python3 validate_skills.py --full     # also: init a scratch engine repo, build M0, run verify.py
    python3 validate_skills.py --json     # machine-readable result list

Checks (see VERIFICATION_REPORT.md for what each one protects):
  1 line budgets              7 blueprint structure + required tokens (anti-degradation)
  2 required files            8 harvested must-survive tokens in scaffolds
  3 skill-relative paths      9 CLI --help for every subcommand
  4 placeholders              10 unittest suites
  5 vendor/skill neutrality   11 scaffold compiles (g++/clang++ -fsyntax-only, py_compile, selftests)
  6 schemas identical + valid 12 catalog coverage + validity      13 (--full) M0 end-to-end
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCH = ROOT / "engine-architect"
BUILD = ROOT / "engine-builder"
SKILLS = (ARCH, BUILD)

BLUEPRINTS = [
    "core-memory-and-cpp23", "jobs-and-threading", "world-ecs-and-lwc", "hal-rhi-and-shaders",
    "frame-graph-and-gpu-driven", "rendering-2d-and-3d", "math-physics-and-determinism",
    "input-haptics-and-xr", "networking-and-multiplayer", "navigation-ai-and-crowds",
    "animation-2d-and-3d", "audio-and-spatial-dsp", "ui-text-and-hud", "assets-providers-and-cooker",
    "gameplay-scripting-and-editor", "verification-profiling-and-ci",
]
ARCH_GUIDES = [
    "genre-inference-matrix", "decision-matrices-and-fallbacks", "evolutionary-seams-and-m0",
    "capability-and-skill-discovery", "co-architect-protocol", "brownfield-adoption",
    "host-framework-cooperation", "extend-and-escalation", "reference-architecture",
]
BUILDER_GUIDES = ["sprint-loop-protocol", "verification-gates", "brownfield-execution", "host-cooperation"]
SCHEMAS = ["profile", "host-capabilities", "host-conventions", "content-providers", "milestones",
           "asset-request-brief"]

REQUIRED_FILES = (
    [ARCH / "SKILL.md", BUILD / "SKILL.md",
     ARCH / "scripts/architect_ctl.py", ARCH / "scripts/tests/test_architect_ctl.py",
     BUILD / "scripts/builder_ctl.py", BUILD / "scripts/tests/test_builder_ctl.py",
     ARCH / "assets/templates/adr-template.md", ARCH / "assets/templates/progress-template.md",
     ARCH / "assets/catalog/engine-reference-architecture.json", ARCH / "assets/catalog/catalog.schema.json",
     BUILD / "assets/templates/asset-request-brief.example.json"]
    + [ARCH / f"references/{g}.md" for g in ARCH_GUIDES]
    + [BUILD / f"references/{g}.md" for g in BUILDER_GUIDES]
    + [BUILD / f"references/blueprints/{b}.md" for b in BLUEPRINTS]
    + [s / f"assets/schemas/{n}.schema.json" for s in SKILLS for n in SCHEMAS]
    + [BUILD / "assets/cpp" / f for f in ["module_template.h", "module_template.cpp", "linear_allocator.h",
                                         "tlsf_allocator.h", "handle_pool.h", "job_system.h",
                                         "shader_interop.h", "c_abi_bridge.h"]]
    + [BUILD / "assets/shaders" / f for f in ["bindless_template.hlsl", "bindless_template.slang",
                                             "hzb_reduce.hlsl"]]
    + [BUILD / "assets/csharp/EditorBridge.cs", BUILD / "assets/python/asset_cooker.py"]
    + [ARCH / "assets/m0_skeleton" / f for f in [
        "CMakeLists.txt", "CMakePresets.json", "vcpkg.json", "cmake/EngineLayering.cmake",
        "cmake/EngineWarnings.cmake", "cmake/EngineSanitizers.cmake", "scripts/verify.py",
        "tools/validators/asset_lint.py", "tools/validators/layering_lint.py",
        "tools/asset-pipeline/procedural_assets.py", "game/src/main.cpp",
        "tests/harness/engine_test.h", "tests/golden/m0_reference.ppm", "tests/golden/thresholds.json",
        "tests/replays/smoke.input"]]
)

# Anti-degradation: tokens that must survive in each blueprint (case-insensitive substring).
BLUEPRINT_TOKENS = {
    "core-memory-and-cpp23": ["Persistent", "Frame", "Scratch", "TLSF", "HOT_PATH_SCOPE", "Handle<", "StrongID<",
        "std::expected", "DEV_ASSERT", "SHIP_ASSERT", "FATAL_ASSERT", "__cpp_lib_stacktrace", "__cpp_impl_reflection",
        "__cpp_contracts", "__cpp_lib_senders", "std::shared_ptr", "std::pmr", "concept"],
    "jobs-and-threading": ["Chase-Lev", "hardware_destructive_interference_size", "128", "Wait()", "continuation",
        "single-thread", "I/O", "Vyukov", "fiber", "memory_order_seq_cst", "TSAN"],
    "world-ecs-and-lwc": ["16 KB", "archetype", "sparse", "ECB", "Changed<", "generation", "WorldPosition",
        "camera-relative", "float32", "double", "EnTT", "Flecs", "streaming"],
    "hal-rhi-and-shaders": ["static_assert", "offsetof", "16-byte", "bool", "float3", "-Zpr", "SM 6.6",
        "ResourceDescriptorHeap", "NonUniformResourceIndex", "SDL_GPU", "Slang", "DXC", "SPIR-V", "Agility SDK", "capabilit"],
    "frame-graph-and-gpu-driven": ["Setup", "Compile", "Execute", "aliasing barrier", "timeline", "monotonic", "readers",
        "writers", "ExecuteIndirect", "HZB", "min-reduced", "Reverse-Z", "two-phase", "Work Graphs", "FRAMES_IN_FLIGHT"],
    "rendering-2d-and-3d": ["Reverse-Z 4-step", "GREATER_EQUAL", "0.0", "Forward+", "froxel", "sprite", "tilemap",
        "visibility buffer", "AgX", "CSM", "1D shadow", "pbr_math", "OpenPBR 1.1"],
    "math-physics-and-determinism": ["-ffp-contract=off", "/fp:strict", "FMA", "accumulator", "Box2D", "Jolt",
        "CROSS_PLATFORM_DETERMINISTIC", "xxhash3", "PRNG", "BVH", "fixed-point", "CCD"],
    "input-haptics-and-xr": ["OpenXR 1.1", "xrWaitFrame", "xrBeginFrame", "xrEndFrame", "multiview", "MSAA", "VRS",
        "TBDR", "late-latch", "20 ms", "NullXRBackend", "Pose6DoF", "InputSnapshot", "haptic", "XR_MND_headless"],
    "networking-and-multiplayer": ["rollback", "133.33", "snapshot", "prediction", "lag compensation", "interest",
        "hysteresis", "quantiz", "DTLS", "server-authoritative", "desync", "lockstep"],
    "navigation-ai-and-crowds": ["A*", "flow field", "ORCA", "Recast", "Detour", "behavior tree", "utility",
        "integration field", "spatial hash", "tiled"],
    "animation-2d-and-3d": ["two-bone", "FABRIK", "dual-quaternion", "ACL", "smallest-three", "LBS", "motion matching",
        "blend tree", "64-thread", "flipbook"],
    "audio-and-spatial-dsp": ["DSP", "miniaudio", "voice stealing", "de-click", "HRTF", "ambisonic", "occlusion",
        "sidechain", "ducking", "lock-free"],
    "ui-text-and-hud": ["Dear ImGui", "UTF-8", "SDF", "MSDF", "DPI", "paper-white", "HDR", "gamepad", "focus",
        "diegetic", "safe area"],
    "assets-providers-and-cooker": ["Asset Request Brief", "procedural_fallback", "asset_lint", "glTF 2.0",
        "OpenPBR 1.1", "BLAKE3", "KTX2", "BC7", "ASTC", "meshoptimizer", "DirectStorage", "hot-reload", "MikkTSpace",
        "sRGB", "Linear", "agent_role"],
    "gameplay-scripting-and-editor": ['extern "C"', "noexcept", "ENGINE_API", "ComponentTraits", "CompoundCommand",
        "undo", "ImGuizmo", "GUID", "prefab", "save-game", "migration", "SafeHandle"],
    "verification-profiling-and-ci": ["lavapipe", "WARP", "VK_LAYER_KHRONOS_validation", "ID3D12InfoQueue", "SSIM",
        "FLIP", "ASAN", "UBSAN", "TSAN", "suppression", "Tracy", "PIX", "FRAMES_IN_FLIGHT", "Mann-Whitney U",
        "NullXRBackend", "SYNCHRONIZATION_VALIDATION"],
}
BLUEPRINT_HEADINGS = ["## Decision summary", "## Forbidden in this domain", "## Fallback ladder",
                      "## Milestone acceptance", "## Host cooperation", "## Sources"]

# Harvested scaffolds: invariants from the legacy parts bin that must survive (ARCHITECTURE_PLAN.md §4).
SCAFFOLD_TOKENS = {
    BUILD / "assets/cpp/shader_interop.h": ["static_assert", "offsetof", "bool", "float3", "16", "Zpr"],
    BUILD / "assets/shaders/bindless_template.hlsl": ["ResourceDescriptorHeap", "NonUniformResourceIndex"],
    BUILD / "assets/shaders/hzb_reduce.hlsl": ["min"],
    BUILD / "assets/cpp/c_abi_bridge.h": ['extern "C"', "noexcept", "ENGINE_API"],
    BUILD / "assets/csharp/EditorBridge.cs": ["SafeHandle", "CompoundCommand"],
    BUILD / "assets/cpp/linear_allocator.h": ["ScopedMarker"],
    BUILD / "assets/cpp/job_system.h": ["memory_order_seq_cst", "steal"],
    BUILD / "assets/cpp/handle_pool.h": ["generation"],
    BUILD / "assets/cpp/tlsf_allocator.h": ["fl", "sl"],
    BUILD / "assets/python/asset_cooker.py": ["blake3"],
    ARCH / "assets/m0_skeleton/engine/core/include/engine/core/assert.h": ["DEV_ASSERT", "SHIP_ASSERT", "FATAL_ASSERT"],
    ARCH / "assets/m0_skeleton/cmake/EngineWarnings.cmake": ["-ffp-contract=off", "/fp:strict", "-Werror", "/WX"],
}

# Content tools must never be named (vendor neutrality). Engine runtime libraries are fine.
VENDOR_DENY = ["blender", "substance", "blockbench", "material maker", "artcraft", "texturecraft",
               "materialcraft", "soundcraft", "aseprite", "houdini", "3ds max", "zbrush", "photoshop",
               "krita", "audacity", r"\bmaya\b"]
# Other skills in this repository and host frameworks must not be named inside the two skills.
OTHER_NAMES = ["physically-based-rendering", "principal-architect", "game-engine-guru", r"\bgaia\b",
               "gauntlet-loop", "mission-control", "story-refinery", "reasoning-matrix", "book-writer",
               "openspec-roadmap", "terrain-architect", "terrain-renderer", "`fan-out`",
               "game studios", r"\bccgs\b", "nebulaengine"]
PLACEHOLDERS = [r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b", r"(?<!ADR-)\bXXX\b", r"\bomitted\b", r"//\s*\.\.\.\s*$",
                r"rest of (the )?(code|implementation)"]
TEXT_EXT = {".md", ".py", ".h", ".hpp", ".cpp", ".hlsl", ".slang", ".cs", ".json", ".cmake", ".txt", ".input",
            ".yaml", ".yml", ".tidy"}
# Target-repo paths are allowed in prose even though they share a prefix with skill folders.
TARGET_PATH_PREFIXES = ("assets/raw", "assets/cooked", "scripts/verify.py", "scripts/engine_verify.py")
SCHEMA_KEYWORDS = {"$schema", "$id", "title", "description", "type", "enum", "const", "required", "properties",
                   "additionalProperties", "items", "minItems", "maxItems", "uniqueItems", "minimum", "maximum",
                   "minLength", "pattern", "$ref", "$defs"}

RESULTS: list[dict] = []


def record(name: str, ok: bool, detail: str = "", items: list[str] | None = None) -> bool:
    RESULTS.append({"check": name, "ok": ok, "detail": detail, "items": items or []})
    return ok


def skill_files(exts: set[str] | None = None) -> list[Path]:
    out = []
    for skill in SKILLS:
        for p in sorted(skill.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and (exts is None or p.suffix in exts or p.name in exts):
                out.append(p)
    return out


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def lines(p: Path) -> int:
    return len(p.read_text(encoding="utf-8").splitlines())


# 1 ------------------------------------------------------------------------------------------------
def check_line_budgets() -> None:
    bad = []
    for s in SKILLS:
        n = lines(s / "SKILL.md") if (s / "SKILL.md").exists() else -1
        if not 0 < n <= 120:
            bad.append(f"{rel(s / 'SKILL.md')}: {n} (want ≤120)")
    for f in sorted((ARCH / "references").glob("*.md")) + sorted((BUILD / "references").glob("*.md")):
        n = lines(f)
        if not 80 <= n <= 170:
            bad.append(f"{rel(f)}: {n} (want 80–170)")
    for f in sorted((BUILD / "references/blueprints").glob("*.md")):
        n = lines(f)
        if not 200 <= n <= 450:
            bad.append(f"{rel(f)}: {n} (want 200–450)")
    record("1 line budgets", not bad, f"{len(bad)} out of budget", bad)


# 2 ------------------------------------------------------------------------------------------------
def check_required_files() -> None:
    missing = [rel(p) for p in REQUIRED_FILES if not p.is_file()]
    extra_bp = sorted(p.stem for p in (BUILD / "references/blueprints").glob("*.md") if p.stem not in BLUEPRINTS)
    items = missing + [f"unexpected blueprint {e}" for e in extra_bp]
    record("2 required files", not items, f"{len(REQUIRED_FILES)} required", items)


# 3 ------------------------------------------------------------------------------------------------
PATH_RE = re.compile(r"`((?:references|assets|scripts)/[A-Za-z0-9_./{},\-]+)`")


def expand_braces(s: str) -> list[str]:
    m = re.search(r"\{([^{}]+)\}", s)
    if not m:
        return [s]
    return [x for alt in m.group(1).split(",") for x in expand_braces(s[:m.start()] + alt + s[m.end():])]


def check_paths() -> None:
    bad = []
    for skill in SKILLS:
        for md in sorted(skill.rglob("*.md")):
            if "m0_skeleton" in md.parts:
                continue  # the skeleton's README talks about the TARGET repo
            for m in PATH_RE.finditer(md.read_text(encoding="utf-8")):
                raw = m.group(1).rstrip(".,")
                if raw.startswith(TARGET_PATH_PREFIXES) or "<" in raw or "*" in raw:
                    continue
                for cand in expand_braces(raw):
                    cand = cand.rstrip("/")
                    if not (skill / cand).exists():
                        bad.append(f"{rel(md)}: `{cand}`")
    record("3 skill-relative paths resolve", not bad, f"{len(bad)} broken", bad)


# 4 ------------------------------------------------------------------------------------------------
def check_placeholders() -> None:
    bad = []
    pats = [re.compile(p, re.M) for p in PLACEHOLDERS]
    for f in skill_files(TEXT_EXT | {".gitignore", ".clang-tidy"}):
        text = f.read_text(encoding="utf-8", errors="replace")
        for p in pats:
            for m in p.finditer(text):
                ln = text.count("\n", 0, m.start()) + 1
                bad.append(f"{rel(f)}:{ln}: {m.group(0)!r}")
    record("4 no placeholders", not bad, f"{len(bad)} hits", bad)


# 5 ------------------------------------------------------------------------------------------------
def check_neutrality() -> None:
    bad = []
    deny = [(p, "vendor") for p in VENDOR_DENY] + [(p, "name") for p in OTHER_NAMES]
    for f in skill_files(TEXT_EXT):
        text = f.read_text(encoding="utf-8", errors="replace").lower()
        for pat, kind in deny:
            rx = pat if "\\" in pat else re.escape(pat)  # regexes carry \b; everything else is literal
            for m in re.finditer(rx, text):
                ln = text.count("\n", 0, m.start()) + 1
                bad.append(f"{rel(f)}:{ln}: {kind} '{m.group(0)}'")
    record("5 vendor + skill neutrality", not bad, f"{len(bad)} hits", bad)


# 6 ------------------------------------------------------------------------------------------------
def _walk_keywords(node, path, bad, file):
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in SCHEMA_KEYWORDS:
                bad.append(f"{file}: unsupported keyword '{k}' at {path or '/'}")
            if k in ("properties", "$defs"):
                for name, sub in v.items():
                    _walk_keywords(sub, f"{path}/{k}/{name}", bad, file)
            elif k in ("items", "additionalProperties") and isinstance(v, dict):
                _walk_keywords(v, f"{path}/{k}", bad, file)


def check_schemas() -> None:
    bad = []
    for n in SCHEMAS:
        a, b = ARCH / f"assets/schemas/{n}.schema.json", BUILD / f"assets/schemas/{n}.schema.json"
        if not (a.exists() and b.exists()):
            bad.append(f"{n}: missing copy")
            continue
        if a.read_bytes() != b.read_bytes():
            bad.append(f"{n}: copies differ between skills")
        try:
            _walk_keywords(json.loads(a.read_text()), "", bad, rel(a))
        except json.JSONDecodeError as e:
            bad.append(f"{rel(a)}: {e}")
    cat = ARCH / "assets/catalog/catalog.schema.json"
    if cat.exists():
        _walk_keywords(json.loads(cat.read_text()), "", bad, rel(cat))
    ctl = load_ctl(ARCH / "scripts/architect_ctl.py", "architect_ctl")
    ex = BUILD / "assets/templates/asset-request-brief.example.json"
    if ctl and ex.exists():
        errs = schema_errors(ctl, BUILD / "assets/schemas/asset-request-brief.schema.json", json.loads(ex.read_text()))
        bad += [f"{rel(ex)}: {e}" for e in errs]
    record("6 schemas identical, restricted keywords, example valid", not bad, "", bad)


def load_ctl(path: Path, name: str):
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    except Exception as e:  # report, do not crash the validator
        record(f"import {name}", False, repr(e))
        return None
    return mod


def schema_errors(ctl, schema_path: Path, doc) -> list[str]:
    """Use the skill's own validator (whatever its public name is) so the validator is tested too."""
    for fn in ("validate_schema", "validate_against_schema", "schema_validate", "validate_instance"):
        if hasattr(ctl, fn):
            schema = json.loads(schema_path.read_text())
            try:
                res = getattr(ctl, fn)(doc, schema)
            except TypeError:
                res = getattr(ctl, fn)(schema, doc)
            return [str(r) for r in (res or [])]
    return [f"no schema validator function found in {ctl.__name__}"]


# 7 ------------------------------------------------------------------------------------------------
def check_blueprints() -> None:
    bad = []
    for bp, toks in BLUEPRINT_TOKENS.items():
        f = BUILD / f"references/blueprints/{bp}.md"
        if not f.exists():
            bad.append(f"{bp}: missing")
            continue
        text = f.read_text(encoding="utf-8")
        low = text.lower()
        miss = [t for t in toks if t.lower() not in low]
        if miss:
            bad.append(f"{bp}: missing tokens {miss}")
        pos, order_ok = -1, True
        for h in BLUEPRINT_HEADINGS:
            i = text.find(h)
            if i < 0:
                bad.append(f"{bp}: missing heading '{h}'")
                order_ok = False
            elif i < pos:
                order_ok = False
            pos = max(pos, i)
        if not order_ok:
            bad.append(f"{bp}: mandatory headings out of order")
        if not re.search(r"^## 1\.", text, re.M):
            bad.append(f"{bp}: no numbered domain sections")
    record("7 blueprint structure + required tokens", not bad, f"{len(BLUEPRINT_TOKENS)} blueprints", bad)


# 8 ------------------------------------------------------------------------------------------------
def check_scaffold_tokens() -> None:
    bad = []
    for f, toks in SCAFFOLD_TOKENS.items():
        if not f.exists():
            bad.append(f"{rel(f)}: missing")
            continue
        text = f.read_text(encoding="utf-8")
        miss = [t for t in toks if t not in text]
        if miss:
            bad.append(f"{rel(f)}: missing {miss}")
    record("8 harvested invariants in scaffolds", not bad, "", bad)


# 9 ------------------------------------------------------------------------------------------------
def parser_choices(script: Path) -> list[str]:
    code = ("import importlib.util,sys,argparse,json;"
            "s=importlib.util.spec_from_file_location('m',sys.argv[1]);m=importlib.util.module_from_spec(s);"
            "sys.modules['m']=m;s.loader.exec_module(m);b=getattr(m,'build_parser',None);"
            "p=b() if b else None;"
            "a=[x for x in (p._actions if p else []) if isinstance(x,argparse._SubParsersAction)];"
            "print(json.dumps(list(a[0].choices) if a else []))")
    r = subprocess.run([sys.executable, "-c", code, str(script)], capture_output=True, text=True, timeout=60)
    try:
        return json.loads(r.stdout.strip() or "[]")
    except ValueError:
        return []


def subcommands(script: Path) -> list[str]:
    """Subcommand names: argparse introspection via build_parser() when present, else AST add_parser calls."""
    names = parser_choices(script)
    if names:
        return names
    tree = ast.parse(script.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_parser" and node.args:
            a0 = node.args[0]
            if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                names.append(a0.value)
    return names


def check_cli() -> None:
    bad, ran = [], 0
    expected = {
        ARCH / "scripts/architect_ctl.py": ["probe-host", "discover-host", "discover-providers", "infer", "init",
                                            "adopt", "validate", "new-adr", "extend", "escalate", "gen-verify",
                                            "record-m0"],
        BUILD / "scripts/builder_ctl.py": ["status", "next", "preflight", "start", "record-pass", "record-fail",
                                           "brief", "log", "validate"],
    }
    for script, want in expected.items():
        if not script.exists():
            bad.append(f"{rel(script)} missing")
            continue
        have = subcommands(script)
        for w in want:
            if w not in have:
                bad.append(f"{rel(script)}: subcommand '{w}' not defined")
        for cmd in [[]] + [[s] for s in have]:
            r = subprocess.run([sys.executable, str(script), *cmd, "--help"], capture_output=True, text=True,
                               timeout=60)
            ran += 1
            if r.returncode != 0:
                bad.append(f"{rel(script)} {' '.join(cmd)} --help → exit {r.returncode}: {r.stderr.strip()[:160]}")
        imports = stdlib_violations(script)
        bad += [f"{rel(script)}: non-stdlib import '{i}'" for i in imports]
    record("9 CLI --help (every subcommand) + stdlib-only", not bad, f"{ran} invocations", bad)


def stdlib_violations(script: Path) -> list[str]:
    tree = ast.parse(script.read_text(encoding="utf-8"))
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            mods.add(n.module.split(".")[0])
    std = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
    return sorted(m for m in mods if std and m not in std)


# 10 -----------------------------------------------------------------------------------------------
def check_unittests() -> None:
    bad, summary = [], []
    for tests in (ARCH / "scripts/tests", BUILD / "scripts/tests"):
        if not tests.exists():
            bad.append(f"{rel(tests)} missing")
            continue
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(tests), "-t", str(tests)],
                           capture_output=True, text=True, timeout=1800, cwd=str(tests))
        m = re.search(r"Ran (\d+) tests?", r.stderr)
        n = int(m.group(1)) if m else 0
        summary.append(f"{rel(tests)}: {n} tests, exit {r.returncode}")
        if r.returncode != 0 or n == 0:
            bad.append(f"{rel(tests)}: exit {r.returncode}, {n} tests\n{r.stderr[-1500:]}")
    record("10 unittest suites", not bad, "; ".join(summary), bad)


# 11 -----------------------------------------------------------------------------------------------
def check_compiles() -> None:
    bad, notes = [], []
    cpp = sorted((BUILD / "assets/cpp").glob("*.h")) + sorted((BUILD / "assets/cpp").glob("*.cpp"))
    flags = ["-std=c++23", "-fsyntax-only", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
    for cxx in ("g++", "clang++"):
        if not shutil.which(cxx):
            notes.append(f"{cxx} absent: not compiled")
            continue
        for f in cpp:
            r = subprocess.run([cxx, *flags, "-I", str(f.parent), "-x", "c++", str(f)], capture_output=True,
                               text=True, timeout=300)
            if r.returncode != 0:
                bad.append(f"{cxx} {rel(f)}:\n{r.stderr[:600]}")
        notes.append(f"{cxx}: {len(cpp)} files")
    py = sorted(BUILD.rglob("*.py")) + sorted(ARCH.rglob("*.py"))
    for f in py:
        if "__pycache__" in f.parts:
            continue
        r = subprocess.run([sys.executable, "-m", "py_compile", str(f)], capture_output=True, text=True)
        if r.returncode != 0:
            bad.append(f"py_compile {rel(f)}: {r.stderr[:300]}")
    selftests = [BUILD / "assets/python/asset_cooker.py",
                 ARCH / "assets/m0_skeleton/tools/validators/asset_lint.py"]
    for st in selftests:
        if st.exists():
            with tempfile.TemporaryDirectory() as td:
                r = subprocess.run([sys.executable, "-I", str(st), "--selftest"], capture_output=True, text=True,
                                   timeout=600, cwd=td)
            if r.returncode != 0:
                bad.append(f"{rel(st)} --selftest exit {r.returncode}: {(r.stdout + r.stderr)[-600:]}")
            else:
                notes.append(f"{st.name} --selftest ok")
    for tool in ("slangc", "dxc", "dotnet"):
        if not shutil.which(tool):
            notes.append(f"{tool} absent: shaders/C# not compiled by this check")
    for p in sorted(ARCH.rglob("__pycache__")) + sorted(BUILD.rglob("__pycache__")):
        shutil.rmtree(p, ignore_errors=True)
    record("11 scaffold compiles + selftests", not bad, "; ".join(notes), bad)


# 12 -----------------------------------------------------------------------------------------------
def check_catalog() -> None:
    bad = []
    cat_p = ARCH / "assets/catalog/engine-reference-architecture.json"
    sch_p = ARCH / "assets/catalog/catalog.schema.json"
    if not (cat_p.exists() and sch_p.exists()):
        record("12 reference-architecture catalog", False, "missing", [rel(cat_p)])
        return
    cat = json.loads(cat_p.read_text())
    ctl = load_ctl(ARCH / "scripts/architect_ctl.py", "architect_ctl")
    if ctl:
        bad += [f"schema: {e}" for e in schema_errors(ctl, sch_p, cat)]
    mods = {m["id"]: m for m in cat.get("modules", [])}
    used_bp = {m.get("blueprint") for m in mods.values()}
    bad += [f"blueprint '{b}' not mapped by any module" for b in BLUEPRINTS if b not in used_bp]
    for mid, m in mods.items():
        for d in m.get("depends_on", []):
            if d not in mods:
                bad.append(f"{mid}: depends_on unknown '{d}'")
            elif mods[d].get("layer_rank", 0) > m.get("layer_rank", 0):
                bad.append(f"{mid} (rank {m.get('layer_rank')}) depends on higher-rank {d} ({mods[d].get('layer_rank')})")
        r = m.get("research", {})
        if not r.get("verified_on") or not r.get("sources"):
            bad.append(f"{mid}: research.verified_on/sources missing")
    record("12 reference-architecture catalog", not bad, f"{len(mods)} modules", bad)


# 13 -----------------------------------------------------------------------------------------------
def check_full_m0() -> None:
    """Scratch repo → architect_ctl init → build M0 → verify.py --milestone M0 (the real handoff path)."""
    bad = []
    with tempfile.TemporaryDirectory(prefix="m0-full-") as td:
        repo = Path(td) / "engine"
        repo.mkdir()
        run = lambda *a, **k: subprocess.run(list(a), cwd=str(repo), capture_output=True, text=True, **k)
        run("git", "init", "-q")
        run("git", "config", "user.email", "validator@example.invalid")
        run("git", "config", "user.name", "validator")
        r = run(sys.executable, str(ARCH / "scripts/architect_ctl.py"), "init", "--root", ".", "--prompt",
                "Build an engine for a 2D bullet-hell roguelike", "--name", "BulletCore", timeout=900)
        if r.returncode != 0:
            bad.append(f"init exit {r.returncode}: {(r.stdout + r.stderr)[-800:]}")
        else:
            run("git", "add", "-A")
            run("git", "commit", "-qm", "init")
            v = run(sys.executable, "scripts/verify.py", "--milestone", "M0", timeout=3600)
            if v.returncode != 0:
                bad.append(f"verify.py M0 exit {v.returncode}: {(v.stdout + v.stderr)[-1500:]}")
            ev = repo / ".engine/evidence/M0.json"
            if ev.exists():
                RESULTS.append({"check": "13 evidence", "ok": True, "detail": ev.read_text()[:800], "items": []})
    record("13 (--full) init + build + verify M0", not bad, "", bad)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="also init + build + verify M0 in a scratch repo")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    ap.add_argument("--skip-tests", action="store_true", help="skip unittest suites and compiles (fast static run)")
    a = ap.parse_args()
    check_line_budgets(); check_required_files(); check_paths(); check_placeholders(); check_neutrality()
    check_schemas(); check_blueprints(); check_scaffold_tokens(); check_cli(); check_catalog()
    if not a.skip_tests:
        check_unittests(); check_compiles()
    if a.full:
        check_full_m0()
    failed = [r for r in RESULTS if not r["ok"]]
    if a.json:
        print(json.dumps(RESULTS, indent=2))
    else:
        for r in RESULTS:
            print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['check']}  {r['detail']}")
            for it in r["items"][:25]:
                print(f"      - {it}")
            if len(r["items"]) > 25:
                print(f"      … {len(r['items']) - 25} more")
        print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
